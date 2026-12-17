"""Procedural & file-backed SFX library for beat-synced sound design."""

from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path

from app.modules.video_rendering.captions import SAMPLE_RATE

SFX_NAMES = (
    "whoosh", "thud", "pop", "ding", "laugh", "step", "suspense", "success",
    "boing", "slide_whistle", "rimshot", "record_scratch", "sad_trombone", "crickets", "honk",
)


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


def _synth_comedy(name: str, rng: random.Random) -> list[float] | None:
    """Cartoon comedy cues, synthesised so they need no licence."""

    sr = SAMPLE_RATE
    if name == "boing":  # a spring: a pitch that wobbles and settles
        n, phase, out = int(sr * 0.55), 0.0, []
        for i in range(n):
            t = i / sr
            phase += 2 * math.pi * (180 + 140 * math.exp(-5 * t) * math.sin(2 * math.pi * 14 * t)) / sr
            out.append(math.sin(phase) * math.exp(-4.5 * t) * 0.8)
        return out
    if name == "slide_whistle":  # up, then down
        n, phase, out = int(sr * 0.7), 0.0, []
        for i in range(n):
            u = i / n
            phase += 2 * math.pi * (500 + 1100 * math.sin(math.pi * u)) / sr
            vib = 1 + 0.02 * math.sin(2 * math.pi * 6 * i / sr)
            out.append(math.sin(phase * vib) * math.sin(math.pi * u) ** 0.5 * 0.5)
        return out
    if name == "rimshot":  # ba-dum-tss: two tom hits and a cymbal
        out = []
        for start, freq in ((0.0, 190), (0.16, 140)):
            pad = int(sr * start) - len(out)
            out.extend([0.0] * max(0, pad))
            for i in range(int(sr * 0.14)):
                t = i / sr
                out.append(math.sin(2 * math.pi * freq * math.exp(-6 * t) * t * 2.2) * math.exp(-22 * t) * 0.8)
        prev = 0.0
        for i in range(int(sr * 0.5)):
            t = i / sr
            noise = rng.uniform(-1, 1)
            hp = noise - prev
            prev = noise
            out.append(hp * math.exp(-7 * t) * 0.35)
        return out
    if name == "record_scratch":  # filtered noise with a fast pitch sweep down and back
        n, out, prev = int(sr * 0.45), [], 0.0
        for i in range(n):
            u = i / n
            cut = 0.15 + 0.7 * abs(math.sin(math.pi * 2.2 * u))
            prev = prev + cut * (rng.uniform(-1, 1) - prev)
            tone = math.sin(2 * math.pi * (900 - 700 * u) * i / sr) * 0.3
            out.append((prev * 0.9 + tone) * math.sin(math.pi * u) ** 0.4 * 0.8)
        return out
    if name == "sad_trombone":  # wah wah wah waaah
        out, phase = [], 0.0
        for k, (freq, dur) in enumerate(((293.7, 0.32), (277.2, 0.32), (261.6, 0.32), (246.9, 0.95))):
            n = int(sr * dur)
            for i in range(n):
                t = i / sr
                vib = 1 + (0.03 * math.sin(2 * math.pi * 5.5 * t) if k == 3 else 0.0)
                phase += 2 * math.pi * freq * vib / sr
                wave_ = math.sin(phase) + 0.45 * math.sin(2 * phase) + 0.25 * math.sin(3 * phase)
                env = min(1.0, t / 0.04) * (1 - (i / n) ** 3)
                out.append(wave_ * env * 0.32)
        return out
    if name == "crickets":  # awkward silence: chirps in pairs
        out = []
        for chirp in range(6):
            gap = int(sr * (0.12 if chirp % 2 else 0.3))
            out.extend([0.0] * gap)
            for i in range(int(sr * 0.07)):
                t = i / sr
                out.append(math.sin(2 * math.pi * 4400 * t) * (0.5 + 0.5 * math.sin(2 * math.pi * 55 * t)) * math.sin(math.pi * t / 0.07) * 0.3)
        return out
    if name == "honk":  # a bike horn: a square-ish tone, two short honks
        out = []
        for _ in range(2):
            for i in range(int(sr * 0.16)):
                t = i / sr
                s = math.sin(2 * math.pi * 420 * t)
                out.append((1 if s > 0 else -1) * 0.25 * min(1.0, t / 0.01) * (1 - t / 0.16) + 0.2 * math.sin(2 * math.pi * 840 * t))
            out.extend([0.0] * int(sr * 0.07))
        return out
    return None


def _synth_sfx(name: str) -> list[float]:
    rng = random.Random(hash(name) & 0xFFFFFFFF)
    comedy = _synth_comedy(name, rng)
    if comedy is not None:
        return comedy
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
