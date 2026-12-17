"""Audio-driven per-frame lip synchronization analyzer using PCM WAV envelopes."""

from __future__ import annotations

import math
import struct
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

Viseme = Literal["closed", "small", "mid", "wide", "round", "smile", "teeth"]


@dataclass(frozen=True)
class LipFrame:
    openness: float  # 0.0 (closed) .. 1.0 (wide open)
    viseme: Viseme
    speaker: str | None = None  # who is speaking on this frame (None: narrator, silence or unknown)


def analyze_wav_lipsync(wav_path: Path | str | None, frames: int, fps: int) -> list[LipFrame]:
    """Extract smoothed per-frame mouth openness & viseme shapes from a beat WAV clip."""
    frames = max(1, int(frames))
    if not wav_path or not Path(wav_path).is_file():
        return _synthetic_lipsync(frames, fps)

    try:
        with wave.open(str(wav_path), "rb") as wf:
            channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            n_frames = wf.getnframes()
            raw = wf.readframes(n_frames)
    except Exception:
        return _synthetic_lipsync(frames, fps)

    if sampwidth != 2 or n_frames == 0 or framerate <= 0:
        return _synthetic_lipsync(frames, fps)

    total_samples = len(raw) // 2
    samples = struct.unpack(f"<{total_samples}h", raw)
    if channels > 1:
        samples = samples[::channels]

    samples_per_frame = max(1, int(framerate / max(1, fps)))
    energies: list[float] = []
    zcrs: list[float] = []
    for f in range(frames):
        start = f * samples_per_frame
        end = min(len(samples), start + samples_per_frame)
        if start >= len(samples) or end <= start:
            energies.append(0.0)
            zcrs.append(0.0)
            continue
        chunk = samples[start:end]
        # Stride down if chunk is large for fast CPU processing
        step = max(1, len(chunk) // 240)
        sub = chunk[::step]
        rms = math.sqrt(sum(s * s for s in sub) / max(1, len(sub))) / 32768.0
        crossings = sum(1 for a, b in zip(sub, sub[1:]) if (a >= 0) != (b >= 0)) / max(1, len(sub) - 1)
        energies.append(rms)
        zcrs.append(crossings)

    peak = max(energies) if energies else 0.0
    if peak < 1e-4:
        return [LipFrame(0.0, "closed") for _ in range(frames)]

    # Normalize & smooth across adjacent frames for fluid mouth articulation
    norm = [min(1.0, e / max(peak * 0.72, 1e-4)) for e in energies]
    result: list[LipFrame] = []
    prev = 0.0
    for idx, val in enumerate(norm):
        smoothed = prev * 0.35 + val * 0.65
        prev = smoothed
        if smoothed < 0.09:
            viseme: Viseme = "closed"
        elif smoothed < 0.28:
            viseme = "small"
        elif smoothed < 0.56:
            viseme = "round" if zcrs[idx] < 0.09 else "mid"
        else:
            viseme = "wide"
        result.append(LipFrame(round(smoothed, 3), viseme))
    return result


def _synthetic_lipsync(frames: int, fps: int) -> list[LipFrame]:
    """Smooth syllable-cadence fallback when no WAV file is supplied (e.g. direct unit tests)."""
    out: list[LipFrame] = []
    for f in range(frames):
        t = f / max(1, fps)
        wave_val = max(0.0, math.sin(t * 14.0) * 0.55 + math.sin(t * 23.0) * 0.3 + 0.25)
        if wave_val < 0.14:
            viseme: Viseme = "closed"
        elif wave_val < 0.38:
            viseme = "small"
        elif wave_val < 0.68:
            viseme = "mid"
        else:
            viseme = "wide"
        out.append(LipFrame(min(1.0, wave_val), viseme))
    return out


# ---- Speech-driven lip sync: who speaks when, and the mouth shape of each sound ------------------------------

_LABIAL = set("पफबभमpbm")  # lips meet
_TEETH = set("वfv") | {"फ़"}  # upper teeth on the lower lip
_ROUND = set("उऊओऔुूोौॉऑuowउ")
_WIDE = set("आाअaॅ")
_SMILE = set("इईएऐिीेैeiy")
_SKIP = set("्ंँः़ऽ")  # virama, nasal marks and nukta change no mouth shape
_CONSONANT = lambda ch: "\u0915" <= ch <= "\u0939" or ch in "क़ख़ग़ज़ड़ढ़फ़य़"  # noqa: E731
_MATRA = lambda ch: "\u093e" <= ch <= "\u094c"  # noqa: E731


def word_visemes(word: str) -> list[Viseme]:
    """Mouth shapes for one word, in order: "मम्मी" -> closed, smile; "बोटू" -> closed, round, round."""

    out: list[Viseme] = []
    chars = [ch for ch in word.lower() if ch.isalpha() or _MATRA(ch) or ch in _SKIP]
    for i, ch in enumerate(chars):
        if ch in _SKIP:
            continue
        nxt = chars[i + 1] if i + 1 < len(chars) else ""
        if ch in _LABIAL:
            out.append("closed")
        elif ch in _TEETH:
            out.append("teeth")
        elif ch in _ROUND:
            out.append("round")
        elif ch in _WIDE:
            out.append("wide")
        elif ch in _SMILE:
            out.append("smile")
        elif _CONSONANT(ch):
            # A consonant with no vowel sign carries the short "a" unless a virama or the word's end follows.
            if not nxt or nxt == "्" or _MATRA(nxt):
                out.append("small")
            else:
                out.append("mid")
        else:
            out.append("small")
    return out or ["mid"]


def speech_lipsync(base: list[LipFrame], segments: list[dict], words: list[dict], fps: int) -> list[LipFrame]:
    """Give each frame its speaker (from the voice segments) and a mouth shape from the words being said.

    base carries the loudness from the audio, which still decides how far the mouth opens; the words
    decide its shape, so "म" closes the lips and "ओ" rounds them even at the same loudness."""

    if not segments:
        return base
    shapes: list[tuple[float, float, Viseme]] = []
    for word in words or []:
        text, start, end = str(word.get("word") or ""), float(word.get("start", 0)), float(word.get("end", 0))
        visemes = word_visemes(text)
        if end <= start or not visemes:
            continue
        step = (end - start) / len(visemes)
        shapes.extend((start + k * step, start + (k + 1) * step, v) for k, v in enumerate(visemes))
    out: list[LipFrame] = []
    si = wi = 0
    ordered = sorted(segments, key=lambda seg: float(seg.get("start", 0)))
    for f, frame in enumerate(base):
        t = (f + 0.5) / max(1, fps)
        while si < len(ordered) and float(ordered[si].get("end", 0)) < t:
            si += 1
        seg = ordered[si] if si < len(ordered) and float(ordered[si].get("start", 0)) <= t else None
        speaker = str(seg.get("speaker") or "") if seg else ""
        speaker = None if speaker in ("", "narrator") else speaker
        while wi < len(shapes) and shapes[wi][1] < t:
            wi += 1
        shape = shapes[wi][2] if wi < len(shapes) and shapes[wi][0] <= t else None
        openness, viseme = frame.openness, frame.viseme
        if seg is None or openness < 0.09:
            out.append(LipFrame(openness if seg else 0.0, "closed", speaker))
            continue
        if shape == "closed":
            openness, viseme = 0.0, "closed"
        elif shape is not None:
            viseme = shape
            openness *= {"round": 0.75, "smile": 0.6, "teeth": 0.3, "small": 0.7}.get(shape, 1.0)
        out.append(LipFrame(round(openness, 3), viseme, speaker))
    return out
