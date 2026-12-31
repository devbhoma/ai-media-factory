"""The sound of a race: engines and tyres follow the same numbers as the picture; the music is our own, made here."""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, sosfilt

from app.modules.video_rendering.anime_race.voices import pcm

SR = 48000
rng = np.random.default_rng(7)
MADE_HERE = {"swoosh", "boom", "whoosh", "splash", "bubbles", "fire", "rumble", "clatter", "splats", "birds", "beep", "firework", "moo", "burp", "munch", "wind", "spooky", "backing", "snip", "robot"}  # not files, so they need no licence
EFFECTS = {"mountain": ("suspense", "slide_whistle"), "samosa": ("honk", "ding", "record_scratch", "crickets", "rimshot"), "desert": ("record_scratch", "thud", "slide_whistle", "rimshot"),
           "snow": ("ding", "thud", "crickets", "rimshot"), "jungle": ("ding", "record_scratch", "rimshot"), "moon": ("boing", "ding", "thud", "success", "slide_whistle", "crickets", "rimshot")}

def borrowed(race: str) -> list[str]:
    """The sound files that a race uses; everything else is calculated here and needs no licence."""

    if race in EFFECTS:
        return list(EFFECTS[race])
    from app.modules.video_rendering.anime_race import director

    return sorted({cue for beat in director.load(race)["beats"] for cue, *_ in beat.get("sounds", [])} - MADE_HERE)


# exhaust note: lowest and highest firing rate, how uneven, pipe resonances (Hz, width, strength)
PIPES = {"bike": (78, 330, .16, ((240, .5, 1.0), (720, .45, .95), (1700, .4, .8), (3600, .4, .45)), (0, 7, 14, 22, 31, 48.)),
         "truck": (22, 74, .34, ((70, .5, 1.4), (190, .45, 1.1), (460, .4, .6), (1200, .4, .25)), (0, 5, 10, 16, 23, 40.)),
         "auto": (26, 88, .38, ((110, .5, 1.3), (330, .45, 1.0), (820, .4, .8), (1900, .4, .5)), (0, 5, 10, 15, 21, 34.)),
         "tractor": (13, 34, .30, ((85, .5, 1.5), (240, .45, 1.1), (620, .4, .6), (1500, .4, .3)), (0, 6, 12, 18, 24, 34.)),
         "scooter": (44, 150, .24, ((130, .5, 1.1), (420, .45, 1.0), (1000, .4, .7), (2400, .4, .4)), (0, 60, 61, 62, 63, 64.)),
         "foodtruck": (22, 78, .34, ((75, .5, 1.4), (200, .45, 1.1), (480, .4, .6), (1200, .4, .25)), (0, 5, 10, 16, 23, 40.)),
         "van": (34, 104, .28, ((100, .5, 1.2), (300, .45, 1.0), (760, .4, .7), (1700, .4, .4)), (0, 6, 12, 18, 25, 42.)),
         "old": (15, 46, .36, ((90, .5, 1.5), (260, .45, 1.1), (640, .4, .6), (1500, .4, .3)), (0, 6, 12, 18, 25, 40.)),
         "offroad": (38, 118, .30, ((85, .5, 1.3), (260, .45, 1.0), (640, .4, .75), (1500, .4, .4)), (0, 6, 12, 18, 26, 44.))}
def band(x, lo=None, hi=None, order=2):
    kind, f = ("bandpass", [lo, hi]) if lo and hi else (("highpass", lo) if lo else ("lowpass", hi)); return sosfilt(butter(order, f, kind, fs=SR, output="sos"), x)
def put(mix, x, at, gain=1.0):
    i = int(at * SR); x = x[: max(0, len(mix) - i)]; mix[i:i + len(x)] += x * gain
def env(n, a, d): t = np.arange(n) / SR; return np.minimum(1, t / a) * np.exp(-t / d)
def note(m): return 440 * 2 ** ((m - 69) / 12)
def saw(f, n, spread=(0,)): t = np.arange(n) / SR; return sum(2 * ((f * (1 + s) * t + .37 * k) % 1) - 1 for k, s in enumerate(spread)) / len(spread)
def curve(rows, k, n): return np.interp(np.arange(n) / SR * 30, np.arange(len(rows)), [r[k] for r in rows] if k is not None else rows)
def engine(rows, rate, n, kind):
    """An exhaust note: one burst for every firing, each a little different, through the resonances of a pipe. Also returns the gear changes."""
    if kind in ("rover", "robot", "sub"): return hum(rows, rate, n)
    pipe = PIPES.get(kind)
    v, air, smoke, slow = curve(rows, 8, n), curve(rows, 12, n), curve(rows, 9, n), curve(rate, None, n); gears = np.array(pipe[4] if pipe else [0, 10, 18, 27, 36, 62.]); g = np.clip(np.searchsorted(gears, v, "right") - 1, 0, 4); rev = .40 + .60 * (v - gears[g]) / (gears[g + 1] - gears[g]); rev = np.where(v < 1, .16 + .62 * smoke, rev) + .22 * air + .16 * smoke * (v > 1)
    k = int(.045 * SR); rev = np.convolve(np.pad(rev, (k, k), "edge"), np.ones(k) / k, "same")[k:-k]; low, high = pipe[:2] if pipe else ((62, 205) if kind != "raja" else (44, 130)); f = (low + high * rev) * (.42 + .58 * slow); ph = np.cumsum(f) / SR; shot = ph.astype(int); u = ph - shot
    rough = pipe[2] if pipe else .22; size = 1 + rough * rng.standard_normal(shot[-1] + 2); size[::4] *= 1.25 if kind != "raja" else 1.6; size[2::8] *= .8 if kind != "raja" else .45; x = size[shot] * (np.exp(-u * 7) - .45 * np.exp(-u * 2.2)) + .10 * rng.standard_normal(n) * np.exp(-u * 4)
    out = band(x, 45, 260) * 1.2; 
    for c, q, a in pipe[3] if pipe else (((150, .5, 1.0), (430, .45, .85), (980, .4, .7), (2300, .4, .42)) if kind != "raja" else ((95, .5, 1.2), (300, .45, 1.0), (720, .4, .7), (1700, .4, .35))): out = out + a * band(x, c * (1 - q), c * (1 + q))
    whine = np.sin(2 * np.pi * np.cumsum(f * (34 if kind == "truck" else 7.3)) / SR) * (.05 if kind == "truck" else .035) * rev; out = np.tanh(out * (1.5 + 1.6 * rev)) * (.35 + .65 * rev) + whine; shifts = [int(i) for i in np.flatnonzero(np.diff(g) > 0)]; return band(out, 50, 7000), [i / SR for i in shifts if v[i] > 3]
def hum(rows, rate, n):
    """The moon rover: electric motors, no exhaust."""
    v, air, slow = curve(rows, 8, n), curve(rows, 12, n), curve(rate, None, n); f = (70 + 11 * v + 60 * air) * (.42 + .58 * slow); k = int(.06 * SR); f = np.convolve(np.pad(f, (k, k), "edge"), np.ones(k) / k, "same")[k:-k]; p = np.cumsum(f) / SR; level = .15 + .5 * np.clip(v / 14, 0, 1)
    return band(np.tanh(1.6 * (np.sin(2 * np.pi * p) + .5 * np.sin(4 * np.pi * p + np.sin(2 * np.pi * p * .5)) + .28 * np.sin(2 * np.pi * p * 6.02))), 60, 5200) * level * .8, []
def gravel(rows, rate, n, kind):
    """Loose ground under the wheels: grains in sand and mud, a long squeak on ice."""
    on = curve(rows, 9, n) * (1 - curve(rows, 12, n)) * np.clip(curve(rows, 8, n) / 14, 0, 1.3); grains = rng.standard_normal(n) * (rng.random(n) < .02) * 6
    x = {"village": (300, 3800), "desert": (400, 5200), "snow": (1500, 7500), "jungle": (160, 2200), "moon": (200, 1600), "kitchen": (500, 3000), "coast": (400, 5200), "volcano": (240, 3000), "sea": (120, 900), "haveli": (260, 3200), "roofs": (500, 4200)}[kind]; out = band(rng.standard_normal(n) * .45 + grains, *x)
    if kind == "snow": w = np.cumsum(rng.standard_normal(n)); w = band(w, 1, 6); w /= np.abs(w).max() + 1e-9; out = out * .7 + .35 * np.sin(2 * np.pi * np.cumsum(1500 + 420 * w) / SR) * np.clip(on * 1.6 - .5, 0, 1)
    return out * on
def splash(sec=1.5): n = int(sec * SR); t = np.arange(n) / SR; x = band(rng.standard_normal(n), 300, 6500) * np.minimum(1, t / .02) * np.exp(-t / .38) + band(rng.standard_normal(n), 60, 420) * np.exp(-t / .14) * 1.6; return x / np.abs(x).max()
def bubbles(sec=1.3):
    out = np.zeros(int(sec * SR))
    for _ in range(16): L = int(rng.uniform(.05, .12) * SR); t = np.arange(L) / SR; f = rng.uniform(170, 420); put(out, np.sin(2 * np.pi * (f * t + f * 4 * t ** 2)) * np.sin(np.pi * np.arange(L) / L), rng.uniform(0, sec - .14), rng.uniform(.3, .8))
    return out
def fire(sec=3.2): n = int(sec * SR); t = np.arange(n) / SR; w = band(rng.standard_normal(n), 1, 11); w /= np.abs(w).max(); return (np.tanh(1.8 * band(rng.standard_normal(n), 70, 1300)) * (1 + .6 * w) + band(rng.standard_normal(n) * (rng.random(n) < .004) * 12, 900, 8000) * .6) * np.minimum(1, t / .05) * np.clip((sec - t) / .25, 0, 1) * .7
def rumble(sec=2.6): n = int(sec * SR); t = np.arange(n) / SR; w = band(rng.standard_normal(n), 2, 9); w /= np.abs(w).max(); return np.tanh(3 * band(rng.standard_normal(n), 28, 170)) * (1 + .7 * w) * np.sin(np.pi * t / sec) ** .7 * .9 + band(rng.standard_normal(n), 500, 2500) * .12 * np.sin(np.pi * t / sec)
def tock(f): n = int(.09 * SR); t = np.arange(n) / SR; return (np.sin(2 * np.pi * f * t) + .6 * np.sin(2 * np.pi * f * 2.31 * t)) * np.exp(-t / .014)
def clatter(sec=1.4):  # eggs that knock against each other
    out = np.zeros(int(sec * SR))
    for _ in range(38): put(out, tock(rng.uniform(1300, 2600)), rng.random() ** 1.3 * (sec - .1), rng.uniform(.15, .5))
    return out
def splats(sec=1.7):
    out = np.zeros(int(sec * SR))
    for i in range(30): L = int(.16 * SR); t = np.arange(L) / SR; at = i * .022 * 1.6 + rng.uniform(0, .05); put(out, band(rng.standard_normal(L), 250, 2600) * np.exp(-t / .03) * (1 + np.sin(2 * np.pi * 60 * t)), at, rng.uniform(.4, .9)); put(out, tock(rng.uniform(1500, 2500)), at, .5)
    return out
def birds(sec=5):
    out = np.zeros(int(sec * SR))
    for _ in range(9):
        at, base = rng.uniform(0, sec - 1), rng.uniform(1900, 3400)
        for k in range(int(rng.integers(2, 6))): L = int(.11 * SR); u = np.arange(L) / L; put(out, np.sin(2 * np.pi * np.cumsum(base * (1 + .22 * np.sin(np.pi * u))) / SR) * np.sin(np.pi * u), at + k * .15, .3)
    return out
def hiss(): n = int(.34 * SR); t = np.arange(n) / SR; return band(rng.standard_normal(n), 2600, 9500) * np.exp(-t / .09) * (1 + .7 * np.sin(2 * np.pi * 34 * t) * np.exp(-t / .12)) * np.minimum(1, t / .004)
def bang(): n = int(.16 * SR); t = np.arange(n) / SR; return np.tanh(3 * band(rng.standard_normal(n), 90, 2600) * np.exp(-t / .022) * 2.4)
def crowd(n):
    out = np.zeros(n)
    for lo, hi, a in ((280, 620, 1.0), (700, 1300, .75), (1500, 2900, .4)):
        w = band(rng.standard_normal(n), .8, 7); w = 1 + .5 * w / (np.abs(w).max() + 1e-9) * 2; out += a * band(rng.standard_normal(n), lo, hi) * np.clip(w, .2, 2)
    t = np.arange(n) / SR
    for _ in range(int(n / SR * 7)):  # single voices and whistles
        L = int(rng.uniform(.25, .7) * SR); u = np.arange(L) / L; f0 = rng.uniform(260, 620); f = f0 * (1 + .35 * np.sin(np.pi * u) + .02 * np.sin(2 * np.pi * 6 * u * L / SR)); p = np.cumsum(f) / SR; v = sum(np.sin(2 * np.pi * p * h) / h ** .8 for h in range(1, 7)) if rng.random() < .8 else 3 * np.sin(2 * np.pi * np.cumsum(f * 5.2) / SR); put(out, band(v, 350, 4200) * np.sin(np.pi * u) ** .6, rng.uniform(0, n / SR - .8), .10)
    return out / np.abs(out).max()
def swoosh_by(sec=.9, f=210): n = int(sec * SR); t = np.arange(n) / SR - sec / 2; bend = 1 / (1 + .16 * np.tanh(t * 9)); p = np.cumsum(f * bend) / SR; return np.tanh(2 * sum(np.sin(2 * np.pi * p * h) / h for h in (1, 2, 3, 4, 6))) * np.exp(-(t / .2) ** 2) + band(rng.standard_normal(n), 300, 4000) * np.exp(-(t / .16) ** 2) * .5
def beep(): n = int(.2 * SR); t = np.arange(n) / SR; return np.tanh(1.6 * (np.sin(2 * np.pi * 640 * t) + .6 * np.sin(2 * np.pi * 810 * t) + .3 * np.sin(2 * np.pi * 1920 * t))) * np.minimum(1, t / .008) * np.clip((.2 - t) / .03, 0, 1)
def moo(sec=1.5):
    """A cow: a low buzzing voice that opens and closes its mouth."""
    n = int(sec * SR); t = np.arange(n) / SR; k = t / sec; f = 118 + 46 * np.sin(np.pi * np.clip(k * 1.15, 0, 1)) + 2.5 * np.sin(2 * np.pi * 5 * t)
    buzz = 2 * ((np.cumsum(f) / SR) % 1) - 1 + .05 * rng.standard_normal(n); low, high = band(buzz, 90, 420), band(buzz, 480, 1150)
    return np.tanh(1.7 * (low + .8 * high * np.clip(np.sin(np.pi * np.clip(k * 1.1 - .05, 0, 1)), 0, 1) ** 1.5)) * np.clip(t / .12, 0, 1) * np.clip((sec - t) / .35, 0, 1) * .55
def burp(sec=.85): n = int(sec * SR); t = np.arange(n) / SR; k = t / sec; f = 92 - 26 * k + 9 * np.sin(2 * np.pi * 23 * t) + 5 * band(rng.standard_normal(n), None, 40) * 8; b = 2 * ((np.cumsum(f) / SR) % 1) - 1; return np.tanh(2.2 * (band(b, 80, 520) + .7 * band(b, 520, 1300))) * np.sin(np.pi * np.clip(k, 0, 1)) ** .5 * .8
def munch(sec=1.8):
    """Somebody eats fast and with an open mouth."""
    out = np.zeros(int(sec * SR))
    for i in range(int(sec / .19)): L = int(.11 * SR); t = np.arange(L) / SR; put(out, band(rng.standard_normal(L) * (rng.random(L) < .25) * 2, 500, 5200) * np.exp(-t / .03) + band(rng.standard_normal(L), 120, 600) * np.exp(-t / .04), i * .19 + rng.uniform(0, .02), rng.uniform(.6, 1))
    return out
def wind(sec=3): n = int(sec * SR); t = np.arange(n) / SR; w = band(rng.standard_normal(n), .5, 3); w /= np.abs(w).max(); return (band(rng.standard_normal(n), 180, 900) * (1 + .7 * w) + band(rng.standard_normal(n), 900, 2600) * .3 * (1 + w)) * np.sin(np.pi * t / sec) ** .6
def spooky(sec=1.9): n = int(sec * SR); t = np.arange(n) / SR; f = 330 + 190 * np.sin(np.pi * t / sec) + 9 * np.sin(2 * np.pi * 5.5 * t); p = 2 * np.pi * np.cumsum(f) / SR; return (np.sin(p) + .25 * np.sin(2 * p) + .12 * np.sin(3 * p)) * np.sin(np.pi * t / sec) ** .8 * .45
def backing(sec=1.6): n = int(sec * SR); t = np.arange(n) / SR; return np.sin(2 * np.pi * 1050 * t) * ((t % .4) < .2) * .35
def snip(): n = int(.22 * SR); t = np.arange(n) / SR; return band(rng.standard_normal(n), 2500, 11000) * (np.exp(-t / .012) + 1.3 * np.exp(-np.clip(t - .07, 0, 1) / .016) * (t > .07))
def robot():
    out = np.zeros(int(.5 * SR))
    for i, f in enumerate((880, 1320, 990, 1760)): L = int(.09 * SR); t = np.arange(L) / SR; put(out, np.sign(np.sin(2 * np.pi * f * t)) * .22 * np.exp(-t / .07), i * .1)
    return out
def firework():
    """The whistle up, the bang and the crackle."""
    n = int(2.0 * SR); t = np.arange(n) / SR; up = np.sin(2 * np.pi * np.cumsum(900 + 1500 * np.clip(t / .5, 0, 1)) / SR) * np.clip(t / .1, 0, 1) * (t < .5) * .10; out = band(rng.standard_normal(n), 500, 5000) * .1 * (t < .5); u = t - .5
    out = out + up + np.where(u > 0, band(rng.standard_normal(n), 45, 700) * np.exp(-np.clip(u, 0, 9) / .16) * 1.6, 0); return out + band(rng.standard_normal(n) * (rng.random(n) < .003) * 14, 1500, 9000) * np.where(u > .15, np.exp(-np.clip(u, 0, 9) / .5), 0) * .8
def air_horn(): n = int(.75 * SR); t = np.arange(n) / SR; return np.tanh(2 * sum(saw(f, n, (0, .006)) for f in (466, 554, 698))) * np.minimum(1, t / .02) * np.clip((.75 - t) / .1, 0, 1)
def squeal(rows, rate, n):
    at = np.arange(n) / SR * 30; k = np.interp(at, np.arange(len(rows)), [r[9] * min(1, r[8] / 14 + .35) * (1 - r[12]) for r in rows]); slow = np.interp(at, np.arange(len(rate)), rate); w = np.cumsum(rng.standard_normal(n)); w = band(w, 1.5, 9); w /= np.abs(w).max() + 1e-9
    ph = np.cumsum((880 + 130 * w) * (.4 + .6 * slow)) / SR; tone = np.sin(2 * np.pi * ph) + .6 * np.sin(4 * np.pi * ph + .5) + .35 * np.sin(2 * np.pi * ph * 1.49); return k * (band(tone * (1 + .5 * band(rng.standard_normal(n), 40, 200) * 4), 500, 5000) * .5 + band(rng.standard_normal(n), 900, 5200) * .5)
def drums(n, bpm, kind):
    out = np.zeros(n); beat = 60 / bpm; m = int(.35 * SR); t = np.arange(m) / SR; kick = np.sin(2 * np.pi * (48 * t + 95 * .035 * (1 - np.exp(-t / .035)))) * np.exp(-t / .13); kick = np.tanh(kick * 2.4)
    clap = band(rng.standard_normal(m), 900, 7000) * (np.exp(-t / .07) + .6 * np.exp(-((t - .012) % .024) / .004) * (t < .05)); hat = band(rng.standard_normal(m), 7500) * np.exp(-t / .022); openh = band(rng.standard_normal(m), 7000) * np.exp(-t / .09); steps = int(n / SR / beat * 4)
    for i in range(steps):
        at = i * beat / 4; q = i % 16
        if kind == "euro": hits = (q % 4 == 0, q in (4, 12), q % 2 == 0, q % 4 == 2)
        else: hits = (q in (0, 3, 6, 10), q in (4, 12), True, q == 14)
        if hits[0]: put(out, kick, at, .95)
        if hits[1]: put(out, clap, at, .42)
        if hits[2]: put(out, hat, at, .16 if q % 4 else .1)
        if hits[3]: put(out, openh, at, .17)
    return out
def music(name, n):
    out = np.zeros(n); bpm = 158 if name == "mountain" else 142; beat = 60 / bpm; e = beat / 2
    if name == "mountain":  # bright and fast: Am F G Em, our own tune
        roots = [57, 53, 55, 52]; tune = [76, 0, 79, 76, 81, 0, 79, 76, 77, 0, 81, 77, 84, 83, 81, 0, 83, 0, 79, 83, 86, 0, 83, 79, 76, 79, 83, 0, 88, 86, 83, 80]; out += drums(n, bpm, "euro")
        for i in range(int(n / SR / e)):
            bar = i // 8; root = roots[bar % 4]; L = int(e * SR * .9); x = band(saw(note(root - 24 + (12 if i % 2 else 0)), L, (0, .004)), 45, 900) * env(L, .004, .16); put(out, x, i * e, .55); m = tune[i % 32]
            if m: L2 = int(e * SR * 1.5); put(out, band(saw(note(m), L2, (-.007, 0, .008)), 300, 6500) * env(L2, .006, .2), i * e, .30)
            if i % 8 in (0, 3, 6):
                minor = bar % 4 in (0, 3)
                for d in (0, 3 if minor else 4, 7, 12): L3 = int(e * SR * 1.6); put(out, band(saw(note(root + d), L3, (-.01, .01)), 250, 3800) * env(L3, .004, .15), i * e, .085)
    else:  # night drift: heavy bass and a bell tune of our own, E minor
        out += drums(n, bpm, "drift"); bell = [64, 0, 64, 67, 0, 64, 0, 71, 70, 0, 67, 0, 64, 62, 59, 0, 64, 0, 64, 67, 0, 71, 0, 74, 76, 0, 74, 71, 67, 0, 66, 62]; bass = [28, 28, 31, 26]
        for i in range(int(n / SR / e)):
            m = bell[i % 32]
            if m: L = int(.3 * SR); t = np.arange(L) / SR; f = note(m + 12); x = np.sign(np.sin(2 * np.pi * f * t)) + np.sign(np.sin(2 * np.pi * f * 1.503 * t)); put(out, np.tanh(band(x, 500, 5200) * np.exp(-t / .085) * 1.4), i * e, .24)
            if i % 8 in (0, 3, 5): L = int(beat * SR * 1.3); t = np.arange(L) / SR; f = note(bass[(i // 8) % 4] + 12); x = np.tanh(3.2 * np.sin(2 * np.pi * (f * t + .8 * (1 - np.exp(-t / .03))))) * np.minimum(1, t / .003) * np.exp(-t / .45); put(out, x, i * e, .5)
    return out
# our own tunes for the four places: speed, bass roots, the tune on eighth notes (0 = rest), its colour, chord steps, drums
TUNES = {
    "kitchen": (144, [48, 45, 41, 43], [72, 76, 79, 76, 74, 0, 77, 0, 76, 72, 69, 0, 72, 0, 76, 0, 77, 81, 84, 81, 79, 0, 77, 0, 79, 77, 74, 71, 72, 0, 0, 0], "marimba", (0, 4, 7), "gallop"),
    "coast": (132, [48, 53, 55, 48], [79, 0, 76, 79, 0, 81, 79, 76, 77, 0, 81, 84, 0, 81, 77, 0, 79, 0, 83, 86, 0, 83, 79, 77, 76, 79, 0, 76, 72, 0, 74, 0], "bell", (0, 4, 7), "toms"),
    "robot": (138, [40, 43, 38, 40], [64, 64, 0, 76, 0, 64, 71, 0, 67, 67, 0, 79, 0, 67, 74, 0, 62, 62, 0, 74, 0, 62, 69, 0, 64, 66, 67, 71, 74, 71, 67, 66], "glass", (0, 7, 12), "drift"),
    "volcano": (156, [45, 46, 45, 43], [69, 69, 70, 0, 69, 0, 76, 0, 77, 76, 74, 70, 69, 0, 0, 0, 81, 0, 79, 77, 76, 0, 74, 73, 74, 73, 70, 69, 67, 0, 69, 0], "pluck", (0, 7, 12), "euro"),
    "sea": (120, [45, 41, 48, 43], [76, 0, 81, 0, 84, 83, 81, 0, 77, 0, 81, 0, 84, 0, 81, 0, 79, 0, 84, 0, 88, 86, 84, 0, 83, 0, 79, 0, 74, 76, 79, 0], "glass", (0, 7, 12, 16), "toms"),
    "haveli": (126, [45, 44, 41, 40], [69, 0, 72, 0, 76, 0, 75, 76, 68, 0, 71, 0, 76, 0, 74, 0, 65, 0, 69, 0, 72, 71, 69, 0, 68, 69, 71, 72, 71, 0, 68, 0], "bell", (0, 3, 7), "drift"),
    "roofs": (148, [50, 55, 57, 50], [74, 78, 81, 0, 83, 81, 78, 81, 79, 0, 83, 86, 83, 0, 79, 0, 81, 85, 88, 0, 85, 81, 83, 81, 78, 0, 81, 78, 76, 74, 0, 74], "pluck", (0, 4, 7), "toms"),
    "newyear": (150, [45, 41, 48, 43], [69, 0, 72, 76, 0, 76, 74, 72, 69, 0, 72, 77, 0, 76, 74, 72, 79, 0, 76, 79, 81, 0, 79, 76, 74, 76, 74, 71, 74, 0, 76, 0], "bell", (0, 7, 12, 16), "euro"),
    "bazaar": (146, [50, 50, 48, 50], [74, 75, 78, 0, 79, 78, 75, 74, 81, 0, 79, 78, 79, 0, 78, 75, 72, 0, 74, 75, 78, 75, 74, 0, 74, 78, 81, 82, 81, 79, 78, 0], "pluck", (0, 4, 7), "gallop"),
    "village": (140, [48, 53, 55, 48], [72, 74, 76, 0, 79, 0, 76, 74, 77, 0, 81, 79, 77, 0, 74, 0, 79, 81, 83, 0, 79, 0, 76, 74, 76, 0, 74, 72, 74, 0, 67, 0], "marimba", (0, 4, 7), "toms"),
    "desert": (150, [52, 52, 53, 50], [76, 77, 80, 0, 81, 80, 77, 76, 77, 76, 74, 0, 72, 74, 76, 0, 81, 0, 80, 81, 83, 0, 81, 80, 77, 80, 77, 76, 74, 0, 76, 0], "pluck", (0, 4, 7), "gallop"),
    "snow": (148, [48, 45, 53, 55], [79, 0, 84, 83, 79, 0, 76, 0, 81, 0, 84, 81, 76, 0, 72, 0, 77, 81, 84, 0, 86, 84, 81, 0, 83, 0, 79, 83, 86, 0, 88, 0], "bell", (0, 4, 7), "euro"),
    "jungle": (136, [45, 48, 43, 45], [69, 72, 0, 74, 76, 0, 74, 72, 76, 79, 0, 76, 72, 0, 74, 0, 67, 0, 71, 74, 0, 76, 74, 71, 72, 0, 69, 72, 0, 74, 69, 0], "marimba", (0, 7, 12), "toms"),
    "moon": (118, [45, 41, 48, 43], [81, 88, 84, 88, 81, 88, 84, 88, 77, 84, 81, 84, 77, 84, 81, 84, 79, 88, 84, 88, 79, 88, 84, 88, 79, 86, 83, 86, 74, 83, 79, 83], "glass", (0, 7, 12, 16), "drift")}
def ring(f, L, colour):
    t = np.arange(L) / SR; tone = lambda *parts: sum(a * np.sin(2 * np.pi * f * h * t) * np.exp(-t / d) for h, a, d in parts)
    if colour == "pluck": return np.tanh(1.7 * band(saw(f, L, (0, .003)), 250, 5200) * (np.exp(-t / .09) + .25 * np.exp(-t / .3))) * np.minimum(1, t / .002)
    if colour == "bell": return tone((1, 1, .35), (2.76, .5, .16), (5.4, .25, .07), (2, .4, .25))
    if colour == "marimba": return tone((1, 1, .16), (3.93, .45, .05), (9.2, .15, .02)) * 1.25
    return tone((1, .8, .5), (2, .3, .35), (3.01, .15, .2)) * (1 + .25 * np.sin(2 * np.pi * 5.5 * t))
def tune(name, n):
    bpm, roots, lead, colour, chord, beat_kind = TUNES[name]; out = np.zeros(n); e = 30 / bpm
    if beat_kind in ("euro", "drift"): out += drums(n, bpm, beat_kind) * (.9 if beat_kind == "euro" else .7)
    else:
        m = int(.4 * SR); t = np.arange(m) / SR; hit = lambda f, d: np.tanh(2 * np.sin(2 * np.pi * (f * t + f * .5 * .03 * (1 - np.exp(-t / .03)))) * np.exp(-t / d)); low, mid, high = hit(62, .15), hit(128, .10), hit(205, .07); shake = band(rng.standard_normal(m), 6500) * np.exp(-t / .03)
        rows_ = ((0, 6, 8, 14), (3, 4, 11, 12), (2, 7, 10, 15)) if beat_kind == "toms" else ((0, 8), (3, 4, 7, 11, 12, 15), (6, 14))
        for i in range(int(n / SR / e * 2)):
            q = i % 16
            for x, on, gain in ((low, rows_[0], .95), (mid, rows_[1], .5), (high, rows_[2], .4)):
                if q in on: put(out, x, i * e / 2, gain)
            put(out, shake, i * e / 2, .2 if q % 4 == 2 else .09)
    for i in range(int(n / SR / e)):
        root = roots[i // 8 % 4]; L = int(e * SR * .95); put(out, np.tanh(2 * band(saw(note(root - 12 + (12 if i % 4 == 3 else 0)), L, (0, .004)), 45, 700)) * env(L, .004, .15), i * e, .42)
        if lead[i % 32]: put(out, ring(note(lead[i % 32]), int(.75 * SR), colour), i * e, .30 if colour != "pluck" else .36)
        if i % 8 in ((0, 3, 6) if name != "moon" else (0,)):
            for d in chord: L3 = int(e * SR * (1.5 if name != "moon" else 7)); put(out, band(saw(note(root + 12 + d), L3, (-.008, .008)), 250, 2600) * env(L3, .01 if name != "moon" else .3, .16 if name != "moon" else 1.2), i * e, .07)
    return out
def whoosh(sec, lo=300, hi=3800): n = int(sec * SR); t = np.arange(n) / n; return band(rng.standard_normal(n), lo, hi) * np.sin(np.pi * t) ** 2
def chime(): n = int(.3 * SR); t = np.arange(n) / SR; return (np.sin(2 * np.pi * 988 * t) * (t < .12) + np.sin(2 * np.pi * 1319 * t) * (t >= .12)) * np.exp(-((t % .12) / .09)) * .6
def boom(): n = int(1.1 * SR); t = np.arange(n) / SR; return np.tanh(2.6 * np.sin(2 * np.pi * (36 * t + 5 * (1 - np.exp(-t / .07)))) * np.exp(-t / .3)) + band(rng.standard_normal(n), 150, 3500) * np.exp(-t / .09) * .8
def mix(ffmpeg: str, p: dict, voices: Path, effect, out: Path) -> Path:
    """The raw sound of the race `p` (races.plan) as WAV. `effect` gives the file of a named sound effect."""

    global rng
    rng = np.random.default_rng(7)  # the same race always sounds the same
    name = p["name"]
    def load(cue): return pcm(ffmpeg, effect(cue))
    n = int(p["duration"] * SR); at = np.arange(n) / SR; rate = np.interp(at * 30, np.arange(len(p["rate"])), p["rate"]); fx = np.zeros(n); talk = np.zeros(n)
    for rows, livery in zip(p["cars"], p["liveries"]):
        lead, kind = "raja" not in livery or p["liveries"][0] == "raja", livery.split("-")[0]; note_, shifts = engine(rows, p["rate"], n, kind); fx += note_ * (.42 if lead else .2); fx += gravel(rows, p["rate"], n, p.get("surface", name)) * (.34 if lead else .2) if "world" in p and p.get("surface") != "asphalt" else squeal(rows, p["rate"], n) * (.30 if lead else .16); smoke = [r[9] for r in rows]
        for at_ in shifts:
            put(fx, hiss(), at_ + .02, .42 if lead else .2)
            if lead and kind != "truck": put(fx, bang(), at_ + .07, .5); put(fx, bang(), at_ + .16, .32)
        for i in range(1, len(smoke)):
            if "world" not in p and smoke[i - 1] > .5 >= smoke[i]: put(fx, bang(), i / 30 + .05, .45 if lead else .2); put(fx, bang(), i / 30 + .17, .3 if lead else .1)
    speed = curve(p["cars"][0], 8, n); fx += band(rng.standard_normal(n), 250, 2600) * (speed / 45) ** 2 * (.10 if name != "moon" else .02)
    for s in p["shots"][1:]: put(fx, whoosh(.32), s["start"] - .16, .22)
    for c in p["cutins"]: put(fx, whoosh(.26, 900, 7000), max(0, c["start"] - .05), .4)
    if name == "mountain":
        roar = crowd(n) * np.interp(at, [0, .8, 2.5, 4.6, 5.6, 8.2, 9.4, 11.8, 12.3, 14.7, 15.0, 16.6, 18.2, 19, 22.8], [.9, .55, .3, .35, .95, 1, .4, .35, .16, .22, 1.25, .8, .35, .12, .15]); fx += roar * .42; put(fx, air_horn(), 6.1, .16); put(fx, air_horn(), 15.15, .2); put(fx, swoosh_by(), .0, .35); put(fx, swoosh_by(1, 170), 6.2, .4)
        put(fx, boom(), 14.9, 1.0); put(fx, whoosh(2.6, 200, 1500), 12.15, .5); put(fx, load("suspense"), 18.4, .35); put(fx, load("slide_whistle"), 22.05, .5); stop = 17.2
    elif "world" in p:
        own = {"swoosh": swoosh_by, "boom": boom, "whoosh": lambda: whoosh(2, 200, 1800), "splash": splash, "bubbles": bubbles, "fire": fire, "rumble": rumble, "clatter": clatter, "splats": splats, "birds": birds, "beep": beep, "firework": firework, "moo": moo, "burp": burp, "munch": munch, "wind": wind, "spooky": spooky, "backing": backing, "snip": snip, "robot": robot}
        for cue, start, gain in p["sounds"]: put(fx, own[cue]() if cue in own else load(cue), start, gain)
        if p.get("fireworks"):
            for k in np.arange(p["fireworks"][0] - .4, p["fireworks"][1] - .5, .62): put(fx, firework(), max(0, k + rng.uniform(0, .25)), rng.uniform(.25, .6) if k < p["music"][-1] else rng.uniform(.08, .18))
        if p.get("cheer"): x, y = zip(*p["cheer"]); fx += crowd(n) * np.interp(at, x, y) * .4
    else:
        fx += band(rng.standard_normal(n), 1800, 9000) * .035; put(fx, load("honk"), 8.42, .6); put(fx, load("honk"), 9.35, .5); put(fx, swoosh_by(1.6, 90), 9.7, .8); put(fx, whoosh(1.5, 150, 1400), 9.6, .8); put(fx, load("ding"), 16.15, .5); put(fx, load("record_scratch"), 19.8, .7); put(fx, load("crickets"), 21.6, .25); put(fx, load("rimshot"), 23.75, .45); stop = 19.8
    for l in p["lines"]:
        if l["who"] == "gps": put(fx, chime(), l["start"] - .3, .35)
    m = tune(p.get("tune", name), n) if "world" in p else music(name, n); dull = band(m, None, 420) * 1.3; m = m * np.clip((rate - .45) / .5, 0, 1) + dull * (1 - np.clip((rate - .45) / .5, 0, 1)); m *= np.clip((stop - at) / (.35 if name == "mountain" else .02), 0, 1) if "world" not in p else sum(np.clip((at - a) / .02, 0, 1) * np.clip((b - at) / .03, 0, 1) for a, b in zip(p["music"][::2], p["music"][1::2])); beat_ = np.zeros(n)
    slow = np.flatnonzero(rate < .6)
    if len(slow):
        for k in np.arange(slow[0] / SR + .15, slow[-1] / SR - .1, .62): h = np.sin(2 * np.pi * 52 * np.arange(int(.2 * SR)) / SR) * np.exp(-np.arange(int(.2 * SR)) / SR / .06); put(beat_, h, k, .8); put(beat_, h, k + .17, .5)
    for l in p["lines"]: v = pcm(ffmpeg, voices / f"{l['id']}.wav"); v = band(v, 90); v = v / (np.sqrt(np.mean(v[np.abs(v) > .02] ** 2)) + 1e-9) * .19; put(talk, v, l["start"])
    loud = np.abs(talk); w = int(.12 * SR); loud = np.convolve(loud, np.ones(w) / w, "same"); duck = 1 - (.86 if "world" in p else .78) * np.clip(loud / .035, 0, 1); duck = np.convolve(duck, np.ones(w) / w, "same")
    bed = m * .13 + fx * .56 + beat_ * .5; clear = band(bed, 450, 3800); hush = 1 - duck; total = np.tanh((bed * duck - .5 * clear * duck * hush + talk * 1.8) * 1.05); total *= np.minimum(1, (n - np.arange(n)) / (.08 * SR)); left = total + band(m, 1500) * duck * .025; right = total - band(m, 1500) * duck * .025; x = np.stack([left, right], 1); wavfile.write(str(out), SR, (x / np.abs(x).max() * .9).astype(np.float32))
    return out
