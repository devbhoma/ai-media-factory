"""Procedural & file-backed SFX library for beat-synced sound design."""

from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path

from app.modules.video_rendering.captions import SAMPLE_RATE

SFX_NAMES = ("whoosh", "thud", "pop", "ding", "laugh", "step", "suspense", "success")


def _write_wav(path: Path, samples: list[float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        frames = bytearray()
        for value in samples:
            clamped = max(-1.0, min(1.0, value))
            frames.extend(struct.pack("<h", int(clamped * 32767)))
        handle.writeframes(bytes(frames))


def _synth_sfx(name: str) -> list[float]:
    rng = random.Random(hash(name) & 0xFFFFFFFF)
    if name == "whoosh":
        n = int(SAMPLE_RATE * 0.35)
        out = []
        prev = 0.0
        for i in range(n):
            t = i / n
            env = math.sin(math.pi * t) ** 1.5
            noise = rng.uniform(-1.0, 1.0)
            prev = 0.72 * prev + 0.28 * noise
            tone = 0.25 * math.sin(2 * math.pi * (220 + 600 * (1 - t)) * (i / SAMPLE_RATE))
            out.append((prev * 0.8 + tone) * env * 0.75)
        return out
    if name == "thud":
        n = int(SAMPLE_RATE * 0.22)
        return [
            math.sin(2 * math.pi * (140 * math.exp(-8 * (i / n))) * (i / SAMPLE_RATE))
            * math.exp(-10 * (i / n))
            * 0.9
            for i in range(n)
        ]
    if name == "pop":
        n = int(SAMPLE_RATE * 0.12)
        return [
            math.sin(2 * math.pi * (380 + 520 * (i / n)) * (i / SAMPLE_RATE))
            * math.exp(-12 * (i / n))
            * 0.8
            for i in range(n)
        ]
    if name == "ding":
        n = int(SAMPLE_RATE * 0.48)
        return [
            (
                0.7 * math.sin(2 * math.pi * 1046.5 * (i / SAMPLE_RATE))
                + 0.3 * math.sin(2 * math.pi * 2093.0 * (i / SAMPLE_RATE))
            )
            * math.exp(-5.5 * (i / n))
            * 0.7
            for i in range(n)
        ]
    if name == "success":
        n = int(SAMPLE_RATE * 0.55)
        notes = (523.25, 659.25, 783.99, 1046.5)
        out = []
        for i in range(n):
            idx = min(len(notes) - 1, int(4 * i / n))
            local_t = (4 * i / n) - idx
            env = math.exp(-4.0 * local_t)
            out.append(math.sin(2 * math.pi * notes[idx] * (i / SAMPLE_RATE)) * env * 0.65)
        return out
    if name == "step":
        n = int(SAMPLE_RATE * 0.09)
        return [
            (0.6 * math.sin(2 * math.pi * 160 * (i / SAMPLE_RATE)) + 0.4 * rng.uniform(-1, 1))
            * math.exp(-18 * (i / n))
            * 0.7
            for i in range(n)
        ]
    if name == "laugh":
        n = int(SAMPLE_RATE * 0.55)
        out = []
        for i in range(n):
            t = i / SAMPLE_RATE
            burst = max(0.0, math.sin(2 * math.pi * 7.5 * t)) ** 2
            freq = 420 + 90 * math.sin(2 * math.pi * 7.5 * t)
            out.append(math.sin(2 * math.pi * freq * t) * burst * math.exp(-2.2 * t) * 0.6)
        return out
    # suspense
    n = int(SAMPLE_RATE * 0.6)
    return [
        math.sin(2 * math.pi * (95 + 25 * (i / n)) * (i / SAMPLE_RATE))
        * math.sin(math.pi * (i / n))
        * 0.65
        for i in range(n)
    ]


def resolve_sfx_path(storage_root: Path, cue: str) -> Path:
    sfx_dir = storage_root / "sfx"
    name = cue if cue in SFX_NAMES else "pop"
    for ext in (".wav", ".mp3"):
        existing = sfx_dir / f"{name}{ext}"
        if existing.is_file():
            return existing
    target = sfx_dir / f"{name}.wav"
    _write_wav(target, _synth_sfx(name))
    return target
