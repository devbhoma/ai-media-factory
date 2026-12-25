"""The sound of the jungle band: every instrument is calculated here (numpy), so there are no samples and no licences.

One score, several mixes: MIXES lists them. A mix changes the instruments and the room, never the tune."""

from __future__ import annotations

import re
import subprocess
import wave
import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.modules.video_rendering.jungle_band.song import Song

RATE = 44100
LOUDNESS = -14.0


@dataclass(frozen=True)
class Mix:
    label: str
    xylo: str = "xylophone"       # xylophone, marimba, musicbox, double
    flute: str = "bansuri"        # bansuri, soft, ornament, ocarina, pair
    tuba: str = "tuba"            # tuba, round, big, toy
    drums: str = "skin"           # skin, soft, fair, big, toy
    extra: tuple = ()             # tanpura, ghungroo, shaker, backbeat
    room: float = 1.1             # seconds of echo
    wet: float = .55
    top: float = 16000            # nothing above this many Hz
    levels: tuple = ()            # ((instrument, factor), ...)


MIXES = {
    "classic": Mix("Test video sound"),
    "mitti": Mix("Warm and soft: wooden marimba, round tuba, airy bansuri", xylo="marimba", flute="soft", tuba="round",
                 drums="soft", room=1.5, wet=.7, top=7500, levels=(("xylo", 1.25), ("flute", 1.15), ("dholak", .8), ("tabla", .85))),
    "mela": Mix("Indian fair: tanpura, ghungroo, strong dholak, bansuri with ornaments", flute="ornament", drums="fair",
                extra=("tanpura", "ghungroo"), room=1.3, wet=.6, levels=(("dholak", .85), ("xylo", 1.05), ("flute", 1.2))),
    "party": Mix("Dance party: big bass, claps, shaker, two flutes", xylo="double", flute="pair", tuba="big", drums="big",
                 extra=("shaker", "backbeat"), room=.8, wet=.4, levels=(("dholak", .7), ("tuba", 1.05), ("xylo", 1.2), ("flute", 1.05))),
    "khilona": Mix("Toy box: music box, ocarina, small drums", xylo="musicbox", flute="ocarina", tuba="toy", drums="toy",
                   room=1.0, wet=.5, levels=(("xylo", 1.1), ("tuba", .9), ("dholak", .85))),
}


def hz(note: float) -> float:
    return 440 * 2 ** ((note - 69) / 12)


def _t(seconds: float):
    return np.arange(int(seconds * RATE)) / RATE


def _band(x, low: float, high: float):
    """Keeps low..high Hz, with soft edges."""

    f = np.fft.rfftfreq(len(x), 1 / RATE)
    keep = 1 / (1 + (low / np.maximum(f, 1e-6)) ** 4) / (1 + (f / high) ** 4)
    return np.fft.irfft(np.fft.rfft(x) * keep, len(x))


def _convolve(x, y):
    size = 1 << (len(x) + len(y) - 1).bit_length()
    return np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(y, size), size)[:len(x)]


class Player:
    def __init__(self, song: Song, mix: Mix):
        self.song, self.mix, self.rng = song, mix, np.random.default_rng(zlib.crc32(song.id.encode()))
        self.n = int((song.seconds + 2) * RATE)
        self.dry, self.wet, self.level = np.zeros((self.n, 2)), np.zeros(self.n), {name: dict(mix.levels).get(name, 1.0) * song.levels.get(name, 1.0) for name in {*dict(mix.levels), *song.levels}}
        self._kept: dict = {}

    # ---- building blocks
    def noise(self, seconds, low, high, decay):
        t = _t(seconds)
        return _band(self.rng.normal(size=len(t)), low, high) * np.exp(-t * decay)

    @staticmethod
    def modes(seconds, f, parts):
        t = _t(seconds)
        return sum(a * np.sin(2 * np.pi * f * r * t) * np.exp(-t * k) for r, a, k in parts)

    @staticmethod
    def fall(seconds, start, stop, speed, decay):
        t = _t(seconds)
        return np.sin(2 * np.pi * np.cumsum(stop + (start - stop) * np.exp(-t * speed)) / RATE) * np.exp(-t * decay)

    def string(self, f, seconds, bright=.5, keep=.996):
        """A plucked string: noise going round a loop that softens it (Karplus-Strong)."""

        size, total = int(RATE / f), int(seconds * RATE)
        loop = _band(self.rng.uniform(-1, 1, size), 20, 800 + 7000 * bright)
        out = np.zeros(total + size)
        out[:size] = loop / (np.abs(loop).max() or 1)
        for a in range(size, total, size):
            before = out[a - size:a]
            shifted = np.concatenate(([out[a - size - 1] if a > size else before[-1]], before[:-1]))
            out[a:a + size] = keep * .5 * (before + shifted)
        return out[:total]

    # ---- drums
    def dholak(self, hit, v):
        kind = self.mix.drums
        if hit == "S":
            return v * (self.fall(.4, 120, 58, 25, 10) + .3 * self.noise(.4, 150, 900, 40))
        if kind == "toy":
            f = 190 if hit == "L" else 420
            return v * (self.fall(.22, f * 1.25, f, 40, 20) + .25 * self.noise(.22, 900, 4000, 90)) * (.7 if hit == "L" else 1.1)
        if hit == "L":
            low = {"skin": 78, "soft": 74, "fair": 80, "big": 56}[kind]
            x = self.fall(.5, low * (1.9 if kind != "big" else 2.6), low, 22, 8 if kind != "big" else 6.5)
            x = x + {"skin": .35, "soft": .1, "fair": .45, "big": .55}[kind] * np.tanh(3 * x)
            if kind == "fair":  # the palm slides up the skin
                t = _t(.5)
                x = x + .5 * np.sin(2 * np.pi * np.cumsum(95 + 70 * np.clip((t - .06) / .14, 0, 1)) / RATE) * np.exp(-t * 11) * np.clip(t / .05, 0, 1)
            return v * (x + {"skin": .25, "soft": .1, "fair": .3, "big": .3}[kind] * self.noise(.5, 300, 1500, 90))
        snap = {"skin": .6, "soft": .22, "fair": .75, "big": .7}[kind]
        return v * (self.modes(.25, 330 if kind != "soft" else 290, [(1, .7, 22), (1.59, .5, 28), (2.14, .4, 34), (2.65, .25, 40), (3.6, .2, 50)])
                    + snap * self.noise(.25, 1500, 6000, 80))

    def tabla(self, hit, v):
        soft = self.mix.drums in ("soft", "toy")
        if hit == "R":
            return v * (self.modes(.7, hz(self.song.sa), [(1, .35, 9), (2, .6, 8), (3, .35, 10), (4, .2, 14), (5, .12, 18)])
                        + (.15 if soft else .45) * self.noise(.7, 2000, 8000, 130))
        t = _t(.55)
        x = np.sin(2 * np.pi * np.cumsum(88 + 45 * np.exp(-((t - .13) / .07) ** 2) + 40 * np.exp(-t * 60)) / RATE) * np.exp(-t * 6.5)
        return v * (x + (.1 if soft else .3) * np.tanh(3 * x) + .15 * self.noise(.55, 400, 1500, 120))

    # ---- tuned instruments
    def xylo(self, note, v):
        f, kind = hz(note), self.mix.xylo
        if kind == "marimba":
            return v * (self.modes(1.3, f / 2, [(1, .95, 4.2), (3.93, .16, 13), (9.6, .03, 35)]) + .3 * self.modes(1.3, f, [(1, .6, 6)])
                        + .05 * self.noise(1.3, 500, 2500, 120))
        if kind == "musicbox":
            return v * (self.modes(1.6, f, [(1, .7, 3.2), (2.0, .16, 5), (5.4, .13, 9), (8.9, .05, 16)]) + .06 * self.noise(1.6, 3000, 9000, 200))
        x = self.modes(.9, f, [(1, .8, 6.5), (4, .3, 16), (9.2, .1, 40)]) + .18 * self.noise(.9, 1500, 5000, 160)
        if kind == "double":
            x = x + .4 * self.modes(.9, f * 2, [(1, .8, 8), (4, .2, 20)])
        return v * x

    def tuba(self, note, seconds):
        t, f, kind = _t(seconds + .12), hz(note), self.mix.tuba
        phase = 2 * np.pi * np.cumsum(f * (1 - .03 * np.exp(-t * 45))) / RATE
        shape = np.minimum(1, t / .035) * np.clip((seconds + .12 - t) / .12, 0, 1) * (.75 + .25 * np.exp(-t * 7))
        low, more, count = {"tuba": (.35, .5, 10), "round": (.2, .28, 8), "big": (.42, .5, 12), "toy": (.5, .2, 5)}[kind]
        bright = low + more * np.exp(-t * 9)
        x = shape * sum(np.sin(k * phase) * bright ** (.55 * (k - 1)) / k ** .35 for k in range(1, count + 1)) * .42
        if kind == "big":
            x = np.tanh(1.6 * x + .5 * shape * np.sin(phase)) * .8
        return x

    def cymbal(self, v):
        return v * self.modes(1.2, 2350, [(1, .4, 5), (1.007, .4, 5), (1.52, .25, 7), (2.23, .2, 9), (2.76, .12, 12)])

    def effect(self, kind, v):
        """The small sounds of the places: (sound, loudness)."""

        if kind == "rain":  # v is its length: soft hiss and single drops
            t = _t(v)
            x = .1 * _band(self.rng.normal(size=len(t)), 1800, 7000)
            for at in self.rng.uniform(0, max(.1, v - .1), int(v * 16)):
                f, a = self.rng.uniform(1500, 3800), int(at * RATE)
                drop = self.fall(.05, f, f * 1.25, 60, 90) * self.rng.uniform(.1, .35)
                x[a:a + len(drop)] += drop[:len(x) - a]
            return x * np.clip(t / .4, 0, 1) * np.clip((v - t) / .6, 0, 1), .3
        if kind == "whistle":  # two short calls of a wooden train whistle
            out = np.zeros(int(1.15 * RATE))
            for start, long in ((0, .28), (.38, .7)):
                t = _t(long)
                x = sum(np.sin(2 * np.pi * hz(self.song.sa + 12 + note) * t) for note in (0, 4, 7)) / 3 + .1 * _band(self.rng.normal(size=len(t)), 800, 4000)
                a = int(start * RATE)
                out[a:a + len(x)] += x * np.clip(t / .04, 0, 1) * np.clip((long - t) / .12, 0, 1)
            return out, .2
        if kind == "steam":
            return self.noise(.16, 1200, 6000, 26) * v, .55
        if kind == "splash":
            return self.noise(.45, 500, 3800, 11) * v + .5 * self.fall(.45, 420, 900, 9, 12), .6
        t = _t(.45)  # boing
        return np.sin(2 * np.pi * np.cumsum(230 + 90 * np.sin(2 * np.pi * 11 * t) * np.exp(-t * 5)) / RATE) * np.exp(-t * 7), .35

    def clap(self):
        out = np.zeros(int(.26 * RATE))
        for later, level in ((0, .6), (.011, .7), (.023, 1), (.034, .6)):
            x, a = self.noise(.22, 900, 3800, 32) * level, int(later * RATE)
            out[a:a + len(x)] += x
        return out

    def flute(self, notes, *, up=12, shift=0.0):
        """One breath line: the notes glide into each other, with vibrato on the long ones."""

        kind, n = self.mix.flute, self.n
        f, amp, held, t = np.zeros(n), np.zeros(n), np.zeros(n), np.arange(n) / RATE
        for i, (at, seconds, pitch, *_) in enumerate(notes):
            a, b = int((at + shift) * RATE), min(n, int((at + shift + seconds) * RATE))
            u = np.arange(b - a) / RATE
            f[a:b] = hz(self.song.sa + up + pitch)
            if kind == "ornament" and seconds > .3:  # a quick touch of the note above, as bansuri players do
                f[a:b] = np.where(u < .07, hz(self.song.sa + up + pitch + 2), f[a:b])
            joined = i + 1 < len(notes) and notes[i + 1][0] - at - seconds < .01
            amp[a:b] = np.minimum(1, (u + .012) / (.05 if kind != "soft" else .08)) * (1 if joined else np.clip((seconds - u) / .12, 0, 1)) * (.88 if i % 2 else 1)
            held[a:b] = np.clip((u - .15) / .25, 0, 1)
        index = np.where(f > 0, np.arange(n), 0)
        np.maximum.accumulate(index, out=index)
        f = f[index]
        f[f == 0] = hz(self.song.sa + up)
        def smooth(x, seconds):
            window = np.hanning(int(seconds * RATE))
            return _same(x, window / window.sum())
        f, amp = np.exp(smooth(np.log(f), .09 if kind == "ornament" else .05)), smooth(amp, .018)
        f *= 1 + {"soft": .005, "ornament": .009, "ocarina": .004}.get(kind, .007) * held * np.sin(2 * np.pi * (4.6 if kind == "soft" else 5.4) * t)
        phase = 2 * np.pi * np.cumsum(f) / RATE
        parts = {"soft": (1, .16, .06, .01), "ocarina": (1, .05, .08, 0)}.get(kind, (1, .28, .13, .04))
        air = {"soft": .15, "ocarina": .03}.get(kind, .10)
        return amp * (sum(a * np.sin((k + 1) * phase) for k, a in enumerate(parts)) + air * _band(self.rng.normal(size=n), 1200, 5200))

    # ---- putting it together
    def put(self, x, at, gain, pan, send, jitter=.004):
        a = max(0, int((at + self.rng.uniform(0, jitter)) * RATE))
        x = x[:self.n - a] * gain
        self.dry[a:a + len(x), 0] += x * np.cos((pan + 1) * np.pi / 4)
        self.dry[a:a + len(x), 1] += x * np.sin((pan + 1) * np.pi / 4)
        self.wet[a:a + len(x)] += x * send

    def play(self):
        score, sa, level = self.song.score, self.song.sa, lambda name: self.level.get(name, 1.0)
        for at, hit, v in score["dholak"]:
            self.put(self.dholak(hit, v), at, {"L": .75, "R": .34, "S": .9}[hit] * level("dholak"), -.05, .12)
        for at, hit, v in score["tabla"]:
            self.put(self.tabla(hit, v), at, (.34 if hit == "R" else .42) * level("tabla"), -.4, .18)
        for at, _, note, v in score["xylo"]:
            self.put(self.xylo(sa + 12 + note, v), at, .4 * level("xylo"), .4, .3)
        for at, seconds, note in score["tuba"]:
            self.put(self.tuba(sa - 24 + note + (12 if self.mix.tuba == "toy" else 0), seconds), at, .36 * level("tuba"), -.25, .1)
        for at, _ in score["clap"]:
            for later, side in ((0, -.3), (.006, .3)):
                self.put(self.clap(), at + later, .85, side, .3)
        for at, v in score["cymbal"]:
            self.put(self.cymbal(v), at, .13, .35, .3)
        for at, kind, v in score.get("sfx", ()):
            x, gain = self.effect(kind, v)
            self.put(x, at, gain * 1.8 * level("sfx"), 0, .15, 0)
        if score["flute"]:
            self.put(self.flute(score["flute"]), 0, .27 * level("flute"), .2, .38, 0)
            if self.mix.flute == "pair":  # the second flute a sixth or so lower, always on a note of the same scale
                lower = [[at, s, _below(note), *rest] for at, s, note, *rest in score["flute"]]
                self.put(self.flute(lower, shift=.012), 0, .15 * level("flute"), -.3, .38, 0)
        self._extras()
        return self._master()

    def _extras(self):
        end, grid = self.song.end, [t for t in self.song.beats if t < self.song.end - 1e-6]
        longs = [b - a for a, b in zip(self.song.beats, self.song.beats[1:])]
        quiet = [(a, b) for a, b, _ in (*self.song.steps, *self.song.freezes)]
        free = lambda t: t < end and not any(a <= t < b for a, b in quiet)
        third = max(0, sorted(self.song.enters.values())[min(2, len(self.song.enters) - 1)] + .25)
        if "tanpura" in self.mix.extra:
            strings = {note: self.string(hz(self.song.sa + note), 3.2, .35, .9985) for note in (-5, 0, -12)}
            for k, at in enumerate(grid):
                if free(at):
                    self.put(strings[(-5, 0, 0, -12)[k % 4]], at, .30, (-.6, .6, .5, -.5)[k % 4], .5)
        if "ghungroo" in self.mix.extra:
            for k, at in enumerate(grid):
                t = at + longs[k] / 2
                if t >= third and free(t):
                    for _ in range(5):
                        f = self.rng.uniform(3800, 7200)
                        self.put(self.modes(.18, f, [(1, .5, 26), (1.34, .3, 34)]), t + self.rng.uniform(0, .03), .10, self.rng.uniform(-.5, .5), .2)
        if "shaker" in self.mix.extra:
            for k, t in ((n, at + n * longs[i] / 4) for i, at in enumerate(grid) for n in range(4)):
                if t >= third and free(t):
                    self.put(self.noise(.07, 5000, 11000, 60), t, (.42, .18, .32, .18)[k % 4], .55, .1)
        if "backbeat" in self.mix.extra:
            for at in grid[1::2]:
                if at >= third and free(at):
                    self.put(self.clap(), at, .42, 0, .3)

    def _master(self):
        t, sides = _t(self.mix.room), []
        for _ in range(2):
            echo = _band(self.rng.normal(size=len(t)), 250, 6500) * np.exp(-t * 6.8 / self.mix.room)
            echo[:int(.012 * RATE)] = 0
            sides.append(echo / np.sqrt((echo ** 2).sum()))
        out = self.dry + np.stack([_convolve(self.wet, echo) for echo in sides], 1) * self.mix.wet
        out = out[:int(self.song.seconds * RATE)]
        if self.mix.top < 16000:
            out = np.stack([_band(out[:, c], 25, self.mix.top) for c in range(2)], 1)
        out = np.tanh(out * 1.15)
        fade = int(.35 * RATE)
        out[-fade:] *= np.linspace(1, 0, fade)[:, None]
        return out / (np.abs(out).max() or 1) * .9


def _same(x, window):
    """np.convolve(..., "same"), fast for long sounds; the ends keep their value."""

    half = len(window) // 2
    padded = np.concatenate((np.full(half, x[0]), x, np.full(len(window), x[-1])))
    return _convolve(padded, window)[2 * half:2 * half + len(x)]


def _below(note: int) -> int:
    """The second note under this one in the song's five-note scale (Sa Re Ga Pa Dha)."""

    scale = [step + 12 * octave for octave in range(-2, 4) for step in (0, 2, 4, 7, 9)]
    lower = [step for step in scale if step < note]
    return lower[-2]


def measure(ffmpeg: str, path: Path) -> dict:
    """Loudness (LUFS) and true peak (dBFS) of a sound or video file."""

    said = subprocess.run([ffmpeg, "-nostats", "-i", str(path), "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"],
                          capture_output=True, text=True, timeout=600).stderr
    return {"loudness": float(re.findall(r"I:\s+(-?[\d.]+) LUFS", said)[-1]), "peak": float(re.findall(r"Peak:\s+(-?[\d.]+|-inf) dBFS", said)[-1])}


def write(ffmpeg: str, song: Song, mix: str, out: Path) -> Path:
    """The finished sound as WAV, at YouTube's loudness and without clipping."""

    if mix not in MIXES:
        raise ValueError(f"Unknown mix {mix}. There are: {', '.join(MIXES)}")
    raw = out.with_suffix(".raw.wav")
    samples = Player(song, MIXES[mix]).play()
    with wave.open(str(raw), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes((samples * 32767).astype("<i2").tobytes())
    try:
        gain = 0.0
        for attempt in range(3):  # the limiter takes a little away, so measure and correct
            subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(raw), "-af",
                            f"volume={gain:.2f}dB,aresample=192000,alimiter=limit=0.7:level=false:attack=1:release=40",
                            "-ar", "48000", str(out)], check=True, timeout=300)
            if attempt < 2:
                gain += LOUDNESS - measure(ffmpeg, out)["loudness"]
    finally:
        raw.unlink(missing_ok=True)
    return out
