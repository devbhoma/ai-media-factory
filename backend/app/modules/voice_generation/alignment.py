"""Word-level timings for spoken audio.

Whisper (mlx-whisper on Apple Silicon, faster-whisper elsewhere) gives real timings and a
transcript for later script-vs-audio checks. Without it, timings are estimated from word
length inside each spoken segment, which is close enough for caption chunking.
"""

from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass, field

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_LOCK = threading.Lock()
_MODELS: dict[str, object] = {}


@dataclass
class Alignment:
    words: list[dict] = field(default_factory=list)  # {"word", "start", "end"} seconds from the beat start
    engine: str = "estimate"
    transcript: str | None = None


def estimate_words(text: str, start: float, end: float) -> list[dict]:
    words = text.split()
    if not words or end <= start:
        return []
    weights = [len(w) + 1 for w in words]
    total = sum(weights)
    span = end - start
    out, cursor = [], start
    for word, weight in zip(words, weights):
        length = span * weight / total
        out.append({"word": word, "start": round(cursor, 3), "end": round(cursor + length, 3)})
        cursor += length
    return out


def _engine_choice(engine: str) -> str | None:
    if engine == "estimate":
        return None
    candidates = [engine] if engine in {"mlx", "faster_whisper"} else ["mlx", "faster_whisper"]
    for name in candidates:
        try:
            __import__("mlx_whisper" if name == "mlx" else "faster_whisper")
            return name
        except ImportError:
            continue
    return None


def _transcribe(engine: str, wav_path: str, language: str, settings) -> tuple[list[dict], str]:
    lang = "hi" if language.lower().startswith("hi") else "en"
    if engine == "mlx":
        # Keep Whisper downloads with the other models (the external SSD on the Mac mini).
        os.environ.setdefault("HF_HOME", str(settings.models_path / "huggingface"))
        import mlx_whisper

        repo = settings.whisper_model if "/" in settings.whisper_model else f"mlx-community/whisper-{settings.whisper_model}-mlx"
        result = mlx_whisper.transcribe(wav_path, path_or_hf_repo=repo, word_timestamps=True, language=lang)
        words = [
            {"word": w["word"].strip(), "start": float(w["start"]), "end": float(w["end"])}
            for seg in result.get("segments", []) for w in seg.get("words", [])
        ]
        return words, str(result.get("text") or "").strip()
    from faster_whisper import WhisperModel

    with _LOCK:
        model = _MODELS.get(settings.whisper_model)
        if model is None:
            model = WhisperModel(
                settings.whisper_model, device="cpu", compute_type="int8",
                download_root=str(settings.models_path / "whisper"),
            )
            _MODELS[settings.whisper_model] = model
    segments, _info = model.transcribe(wav_path, word_timestamps=True, language=lang)
    words, texts = [], []
    for seg in segments:
        texts.append(seg.text)
        for w in seg.words or []:
            words.append({"word": w.word.strip(), "start": float(w.start), "end": float(w.end)})
    return words, " ".join(t.strip() for t in texts).strip()


def align(wav_path: str, segments: list[dict], language: str, settings=None) -> Alignment:
    """segments: [{"text", "start", "end"}] in beat time. Returns script words with timings."""
    settings = settings or get_settings()
    estimated = [w for seg in segments for w in estimate_words(seg["text"], seg["start"], seg["end"])]
    engine = _engine_choice((settings.alignment_engine or "auto").lower())
    if engine is None:
        return Alignment(estimated, "estimate")
    try:
        heard, transcript = _transcribe(engine, wav_path, language, settings)
    except Exception as exc:  # a missing model download must never fail a render
        logger.warning("Word alignment with %s failed, using estimates: %s", engine, exc)
        return Alignment(estimated, "estimate")
    if not heard or not estimated:
        return Alignment(estimated, engine, transcript)
    # Map script words onto heard words by position: keeps the script's exact spelling for captions.
    n_script, n_heard = len(estimated), len(heard)
    timed = []
    for index, word in enumerate(estimated):
        h = heard[min(n_heard - 1, int(index * n_heard / n_script))]
        timed.append({"word": word["word"], "start": round(h["start"], 3), "end": round(h["end"], 3)})
    for prev, cur in zip(timed, timed[1:]):  # keep timings monotonic
        if cur["start"] < prev["start"]:
            cur["start"] = prev["start"]
        if cur["end"] < cur["start"]:
            cur["end"] = cur["start"]
    return Alignment(timed, engine, transcript)
