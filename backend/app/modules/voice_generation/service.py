import asyncio
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import httpx

from app.core.config import get_settings
from app.core.tenant import ai_settings

logger = logging.getLogger(__name__)

SPEEDS = {"slow": "130", "brisk": "160", "fast": "175"}
NEURAL_RATES = {"slow": "-10%", "brisk": "+8%", "fast": "+15%"}


class VoiceError(RuntimeError):
    pass


@dataclass(frozen=True)
class Prosody:
    """Per-line delivery. Percentages are relative to the voice's default."""

    rate_pct: int = 0
    pitch_pct: int = 0
    style: str = ""
    style_degree: float = 1.0

    @property
    def rate(self) -> str:
        return f"{self.rate_pct:+d}%"

    @property
    def pitch(self) -> str:
        return f"{self.pitch_pct:+d}%"


def synthesize(
    text: str,
    out_path: Path,
    voice: dict | None = None,
    provider: str = "auto",
    language: str = "en",
    *,
    voice_name: str | None = None,
    prosody: Prosody | None = None,
) -> tuple[str, float]:
    """Speak text into a WAV file. Returns (voice used, estimated cost in USD).

    Without voice_name/prosody this behaves exactly like the classic single-narrator path.
    """
    settings = ai_settings()
    voice = voice or {}
    speed = str(voice.get("speed") or "").lower()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    choice = provider or "auto"
    rate = prosody.rate if prosody else NEURAL_RATES.get(speed, "+0%")
    if choice == "azure":
        name = _azure_neural(text, out_path, settings, language, rate, voice_name=voice_name, prosody=prosody)
        return name, len(text) * settings.azure_speech_cost_per_million_chars / 1_000_000
    if choice == "kokoro":
        name = _kokoro(text, out_path, settings, language, voice_name, prosody)
        return name, 0.0
    if choice == "edge":
        name = voice_name or (settings.hindi_voice if language.lower().startswith("hi") else settings.azure_speech_en_voice)
        return _edge_or_offline(text, out_path, settings, name, rate, prosody, language), 0.0
    if choice == "hindi" or (choice == "auto" and language.lower().startswith("hi")):
        name = voice_name or settings.hindi_voice
        return _edge_or_offline(text, out_path, settings, name, rate, prosody, language), 0.0
    if choice in {"auto", "piper"} and settings.piper_model and shutil.which(settings.piper_bin):
        _piper(text, out_path, settings.piper_bin, settings.piper_model)
        return "piper", 0.0
    if choice in {"auto", "espeak"}:
        binary = settings.resolved_espeak
        if Path(binary).exists() or shutil.which(binary):
            _espeak(text, out_path, binary, SPEEDS.get(speed, "150"), settings, language)
            return "espeak-ng", 0.0
    raise VoiceError(
        "No voice is available. Hindi uses the neural narrator; English can use espeak-ng or Piper."
    )


def azure_ssml(text: str, name: str, rate: str, prosody: Prosody | None = None) -> str:
    locale = "-".join(name.split("-")[:2])
    attrs = f"rate={quoteattr(rate)}"
    if prosody and prosody.pitch_pct:
        attrs += f" pitch={quoteattr(prosody.pitch)}"
    body = f"<prosody {attrs}>{escape(text)}</prosody>"
    if prosody and prosody.style:
        degree = max(0.01, min(2.0, prosody.style_degree))
        # Voices without this style ignore it and speak normally.
        body = f"<mstts:express-as style={quoteattr(prosody.style)} styledegree={quoteattr(f'{degree:.2f}')}>{body}</mstts:express-as>"
    return (
        f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" '
        f'xmlns:mstts="https://www.w3.org/2001/mstts" xml:lang={quoteattr(locale)}>'
        f"<voice name={quoteattr(name)}>{body}</voice></speak>"
    )


def _azure_neural(
    text: str, out_path: Path, settings, language: str, rate: str, *, voice_name: str | None = None, prosody: Prosody | None = None
) -> str:
    region = settings.azure_speech_region.strip().lower()
    if not settings.azure_speech_key or not re.fullmatch(r"[a-z0-9]+", region):
        raise VoiceError("Set AZURE_SPEECH_KEY and AZURE_SPEECH_REGION before using Azure Speech")
    name = voice_name or (settings.azure_speech_hi_voice if language.startswith("hi") else settings.azure_speech_en_voice)
    ssml = azure_ssml(text, name, rate, prosody)
    response = httpx.post(
        f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1",
        headers={
            "Ocp-Apim-Subscription-Key": settings.azure_speech_key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm",
            "User-Agent": "AI Media Factory",
        },
        content=ssml.encode("utf-8"),
        timeout=30,
    )
    if response.status_code != 200:
        raise VoiceError(f"Azure Speech returned HTTP {response.status_code}")
    if not response.content.startswith(b"RIFF") or len(response.content) < 44:
        raise VoiceError("Azure Speech did not return a WAV file")
    out_path.write_bytes(response.content)
    return name


def _edge_neural(text: str, out_path: Path, settings, voice_name: str, rate: str, prosody: Prosody | None = None) -> None:
    import edge_tts

    spoken = out_path.with_suffix(".spoken.mp3")
    # edge-tts takes pitch in Hz; ~1.5 Hz per percent is close for typical speaking voices.
    pitch = f"{int(round((prosody.pitch_pct if prosody else 0) * 1.5)):+d}Hz"
    communicate = edge_tts.Communicate(text, voice_name, rate=rate, pitch=pitch)
    try:
        asyncio.run(communicate.save(str(spoken)))
        completed = subprocess.run(
            [settings.resolved_ffmpeg, "-y", "-i", str(spoken), "-c:a", "pcm_s16le", str(out_path)],
            capture_output=True,
            timeout=30,
            check=False,
        )
        if completed.returncode or not out_path.is_file():
            raise VoiceError("Could not decode the neural voice recording")
    finally:
        spoken.unlink(missing_ok=True)


FALLBACK_PREFIX = "kokoro-fallback:"


def kokoro_available(settings) -> bool:
    model_path, voices_path = kokoro_paths(settings)
    if not (model_path.is_file() and voices_path.is_file()):
        return False
    try:
        import kokoro_onnx  # noqa: F401
    except ImportError:
        return False
    return True


def _edge_or_offline(text: str, out_path: Path, settings, name: str, rate: str, prosody: Prosody | None, language: str) -> str:
    """The online Edge narrator; when it is down, the offline Kokoro voice (licensed for commercial use).

    The returned name starts with FALLBACK_PREFIX so the render can flag the episode for a listen."""

    for pause in (*EDGE_RETRY_PAUSES, None):  # the service drops single lines now and then
        try:
            _edge_neural(text, out_path, settings, name, rate, prosody)
            return name
        except Exception as exc:
            if pause is not None:
                logger.info("Edge voice failed; trying again in %s s", pause)
                time.sleep(pause)
                continue
            if not kokoro_available(settings):
                raise
            logger.warning("Edge voice failed (%s); using the offline Kokoro voice", exc)
    return FALLBACK_PREFIX + _kokoro(text, out_path, settings, language, _offline_voice(name, language), prosody)


EDGE_RETRY_PAUSES = (2, 6, 20)
# Microsoft's male voices the app casts (casting.py): their offline stand-in must be a man too.
_MALE_VOICES = ("Madhur", "Guy", "Davis", "Tony", "Prabhat", "Jason", "Brian", "Andrew", "William", "Hyunsu", "Manohar", "Sagar")


def _offline_voice(name: str, language: str) -> str | None:
    if not any(word in name for word in _MALE_VOICES):
        return None  # Kokoro's default is a woman
    return "hm_omega" if language.lower().startswith("hi") else "am_michael"


def _hindi_neural(text: str, out_path: Path, settings, rate: str) -> None:
    _edge_neural(text, out_path, settings, settings.hindi_voice, rate)


_KOKORO_LOCK = threading.Lock()
_KOKORO_MODELS: dict[tuple[str, str], object] = {}
KOKORO_DEFAULT_VOICE = {"en": "af_heart", "hi": "hf_alpha"}


def kokoro_paths(settings) -> tuple[Path, Path]:
    models = settings.models_path / "kokoro"
    model = Path(settings.kokoro_model) if settings.kokoro_model else next(
        (p for p in (models / "kokoro-v1.0.onnx", models / "kokoro-v1.0.int8.onnx") if p.is_file()),
        models / "kokoro-v1.0.onnx",
    )
    voices = Path(settings.kokoro_voices) if settings.kokoro_voices else models / "voices-v1.0.bin"
    return model, voices


def kokoro_available(settings=None) -> bool:
    settings = settings or get_settings()
    model, voices = kokoro_paths(settings)
    if not (model.is_file() and voices.is_file()):
        return False
    try:
        import kokoro_onnx  # noqa: F401
    except ImportError:
        return False
    return True


def _kokoro_model(settings):
    model_path, voices_path = kokoro_paths(settings)
    if not (model_path.is_file() and voices_path.is_file()):
        raise VoiceError(f"Kokoro model files are missing in {model_path.parent}. Run `make local-ai`.")
    try:
        from kokoro_onnx import Kokoro
    except ImportError as exc:
        raise VoiceError("Install local voice support with `make local-ai` (kokoro-onnx)") from exc
    key = (str(model_path), str(voices_path))
    with _KOKORO_LOCK:
        if key not in _KOKORO_MODELS:
            _KOKORO_MODELS[key] = Kokoro(str(model_path), str(voices_path))
        return _KOKORO_MODELS[key]


def _kokoro(text: str, out_path: Path, settings, language: str, voice_name: str | None, prosody: Prosody | None) -> str:
    import numpy as np

    hindi = language.lower().startswith("hi")
    model = _kokoro_model(settings)
    name = voice_name or KOKORO_DEFAULT_VOICE["hi" if hindi else "en"]
    if name not in model.get_voices():
        name = KOKORO_DEFAULT_VOICE["hi" if hindi else "en"]
    speed = max(0.7, min(1.45, 1.0 + (prosody.rate_pct if prosody else 0) / 100))
    lang = "hi" if hindi else ("en-gb" if name.startswith(("bf_", "bm_")) else "en-us")
    with _KOKORO_LOCK:  # onnxruntime sessions are shared; keep one synthesis at a time per process
        samples, sample_rate = model.create(text, voice=name, speed=speed, lang=lang)
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    with wave.open(str(out_path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm.tobytes())
    if prosody and prosody.pitch_pct:
        _shift_pitch(out_path, prosody.pitch_pct, sample_rate, settings)
    return f"kokoro:{name}"


def _shift_pitch(path: Path, pitch_pct: int, sample_rate: int, settings) -> None:
    """Kokoro has no pitch control: raise or lower the voice by `pitch_pct` %, keeping its length."""
    factor = 1 + max(-20, min(20, pitch_pct)) / 100
    shifted = path.with_name(path.stem + "-pitch.wav")
    command = [settings.resolved_ffmpeg, "-y", "-v", "error", "-i", str(path), "-af",
               f"asetrate={int(sample_rate * factor)},aresample={sample_rate},atempo={1 / factor:.4f}", str(shifted)]
    done = subprocess.run(command, capture_output=True, timeout=60, check=False)
    if done.returncode == 0 and shifted.is_file():
        shifted.replace(path)


def _espeak(text: str, out_path: Path, binary: str, rate: str, settings, language: str) -> None:
    command = [binary]
    if settings.resolved_espeak_data:
        command.extend(["--path", settings.resolved_espeak_data])
    command.extend(["--stdin", "-w", str(out_path), "-s", rate, "-v", "hi" if language.startswith("hi") else "en-us"])
    env = os.environ.copy()
    if settings.resolved_espeak_lib:
        current = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = (
            settings.resolved_espeak_lib + (":" + current if current else "")
        )
    completed = subprocess.run(
        command,
        input=text.encode(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        timeout=120,
        check=False,
    )
    if completed.returncode != 0 or not out_path.exists():
        detail = completed.stderr.decode(errors="replace")[-500:]
        raise VoiceError(detail or "espeak-ng failed")


def _piper(text: str, out_path: Path, binary: str, model: str) -> None:
    completed = subprocess.run(
        [binary, "--model", model, "--output_file", str(out_path)],
        input=text.encode(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=180,
        check=False,
    )
    if completed.returncode != 0 or not out_path.exists():
        detail = completed.stderr.decode(errors="replace")[-500:]
        raise VoiceError(detail or "piper failed")
