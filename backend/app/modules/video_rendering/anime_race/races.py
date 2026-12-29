"""How the cars move. One set of numbers drives the pictures and the engine sound."""
from __future__ import annotations

import math

import numpy as np
from scipy.ndimage import gaussian_filter1d

FPS, SUB = 30, 8
HZ = FPS * SUB

def keys(points, t, soft=0.12):
    x, y = zip(*points); v = np.interp(t, x, y)
    return gaussian_filter1d(v, soft * HZ, mode="nearest") if soft else v
def spring(target, stiff, damp, dt):
    out, p, v = np.zeros_like(target), target[0], 0.0
    for i, goal in enumerate(target):
        v += (stiff * (goal - p) - damp * v) * dt[i]; p += v * dt[i]; out[i] = p
    return out
def build_track(pieces):
    """pieces: (length m, turn in degrees (left is +), climb m). One point each metre."""
    head, x, y, z, rows = 0.0, 0.0, 0.0, 0.0, []
    for length, turn, climb in pieces:
        n = int(round(length)); u = (np.arange(n) + 0.5) / n
        w = np.clip(np.minimum(u, 1 - u) / 0.22, 0, 1); w = w * w * (3 - 2 * w); w /= w.sum() or 1
        c = np.sin(np.pi * u); c /= c.sum()
        for k in range(n):
            rows.append((x, y, z, head)); head += math.radians(turn) * w[k]; x += math.sin(head); z += math.cos(head); y += climb * c[k]
    return np.array(rows)
def at(track, s):
    s = np.clip(s, 0, len(track) - 1.001); i = s.astype(int); f = (s - i)[:, None]; return track[i] * (1 - f) + track[i + 1] * f
def car(track, t, dt, s, lat, slip, smoke, lift=None, pitch=None, roll=None, stiff=70):
    p = at(track, s); head = p[:, 3]; rate = np.maximum(dt * HZ, 1e-3)
    speed = np.gradient(s, 1 / HZ) / rate; accel = gaussian_filter1d(np.gradient(speed, 1 / HZ) / rate, 0.05 * HZ)
    turn = gaussian_filter1d(np.gradient(head, 1 / HZ) / rate, 0.06 * HZ); nose = spring(np.radians(slip), stiff, 11, dt)
    body_roll = spring(np.clip(turn * speed * 0.0042, -0.14, 0.14), 120, 9, dt); body_pitch = spring(np.clip(-accel * 0.0035, -0.07, 0.09), 120, 9, dt)
    slope = np.arctan2(np.gradient(p[:, 1]), np.maximum(np.abs(np.gradient(s)), 1e-6)) * (speed > 0.5)
    y = p[:, 1].copy(); air = np.zeros_like(y); bounce = np.zeros_like(y)
    if lift is not None:
        y += lift; air = (lift > 0.05).astype(float); hit = np.zeros_like(y); down = np.flatnonzero(np.diff(air) < 0)
        for k in down: hit[k:k + 14] = -1.6
        bounce = np.clip(spring(hit, 160, 9, dt), -0.2, 0.12)
    pit = -gaussian_filter1d(slope, 0.05 * HZ) + (pitch if pitch is not None else 0)
    x = p[:, 0] + np.cos(head) * lat; z = p[:, 2] - np.sin(head) * lat
    steer = np.clip(turn * 1.2 - nose * 0.75, -0.6, 0.6); wheel = np.cumsum(speed * dt) / 0.36
    m = np.stack([x, y, z, head + nose, pit, roll if roll is not None else np.zeros_like(y), wheel, steer, speed, smoke, bounce, head, air, body_pitch, body_roll], 1)[::SUB]
    return np.round(m, 4).tolist()
def say(voice, name, start):
    v = voice[name]
    return {"id": name, "who": v["who"], "start": start, "end": round(start + v["seconds"], 2), "mouth": v["mouth"]}

def mountain(voice):
    D = 22.8; t = np.arange(int(D * HZ)) / HZ; rate = keys([(0, 1), (12.1, 1), (12.3, .4), (14.7, .4), (14.95, 1), (20, 1)], t, .05); dt = rate / HZ
    v = keys([(0, 38), (4.1, 38), (5, 27), (8, 27), (9.2, 40), (12, 45), (15, 45), (15.4, 38), (17, 3), (17.25, 0), (20, 0)], t, .15); s = 140 + np.cumsum(v * dt)
    S = lambda x: float(s[int(x * HZ)]); g0, g1 = S(12.15), S(14.85); h0, h1 = S(4.7), S(8.35)
    track = build_track([(175, 0, 1), (h0 - 175 - 30, 22, 2), (30, -14, 0), (h1 - h0, 172, 5), (45, -12, 1), (g0 - h1 - 45, 0, 3), (g1 - g0, 0, 0), (70, 0, 0), (90, 25, -2), (160, -40, 0)])
    u = np.clip((s - g0) / (g1 - g0), 0, 1); lift = 4 * 5.2 * u * (1 - u); e = u * u * (3 - 2 * u)
    slip = keys([(0, 0), (4.3, 0), (4.7, -12), (5.2, 36), (7.7, 44), (8.4, -8), (8.9, 0), (15.05, 0), (15.6, 40), (17.2, 96), (20, 96)], t, .06)
    smoke = keys([(0, 0), (4.8, 0), (5.1, 1), (8.3, 1), (8.7, 0), (14.95, 0), (15.05, 1), (17.1, .8), (17.4, 0), (20, 0)], t, .03)
    kab = car(track, t, dt, s, keys([(0, -2), (4, -2.4), (5.4, 2.2), (7.6, 2.6), (9.5, .4), (15, 0), (17, 1.2), (20, 1.2)], t, .3), slip, smoke, lift, pitch=np.where(lift > .02, -.3 * np.cos(np.pi * u), 0) , roll=.32 * np.sin(2 * np.pi * e) * (u > 0) * (u < 1))
    gap = keys([(0, 9), (3, 9.5), (5, 6.5), (6.4, 2), (7.4, -4.5), (8.3, -9), (12, -20)], t, .3); sr = s + gap; i0 = int(12 * HZ); far = g0 - .35 - sr[i0]; w = np.clip((t[i0:] - 12) / 4.7, 0, 1)
    sr[i0:] = sr[i0] + far * (1 - (1 - w) ** 2.2); sr = gaussian_filter1d(sr, .1 * HZ, mode="nearest"); tip = np.clip((t - 16.7) / .5, 0, 1) * (.13 + .1 * np.sin((t - 16.7) * 3.6)) + .16 * np.clip((t - 22.1) / .5, 0, 1) ** 2
    raj = car(track, t, dt, sr, keys([(0, 1.6), (4, 1.4), (5.2, -1.6), (8, -2.8), (12, -1.8), (20, -1.2)], t, .3), keys([(0, 0), (4.6, 0), (5.3, 24), (8, 28), (8.7, 0), (14.6, 0), (15.2, 9), (16, -8), (16.6, 0), (20, 0)], t, .06),
              keys([(0, 0), (5.2, 0), (5.4, .6), (8.1, .6), (8.5, 0), (14.4, 0), (14.7, 1), (16.5, 1), (16.7, 0), (20, 0)], t, .03), pitch=tip, stiff=90)
    lines = [say(voice, "m0", .05), say(voice, "m1", 1.15), say(voice, "m2", 3.4), say(voice, "m3", 5.7), say(voice, "m4", 8.4), say(voice, "m5", 10.68), say(voice, "m6", 12.75), say(voice, "m7", 14.98), say(voice, "m8", 15.95), say(voice, "m9", 18.65), say(voice, "m10", 20.5)]
    shots = [
        dict(start=0, end=1.5, who=1, a=dict(p=[-1.6, .55, 7.5], l=[0, .9, 0], fov=62), b=dict(p=[1.8, .5, 4.6], l=[0, .95, -2], fov=68), shake=.05, roll=.10, lines=.7),
        dict(start=1.5, end=3.3, who=0, a=dict(p=[3.4, 1.7, -6.5], l=[-.4, 1.0, 8], fov=62), b=dict(p=[-1.4, 1.25, -5.0], l=[.6, 1.1, 9], fov=70), shake=.035, roll=-.05, lines=.35),
        dict(start=3.3, end=4.75, who=0, a=dict(p=[-3.4, .7, 4.4], l=[0, .75, .2], fov=56), b=dict(p=[-2.9, .5, 2.6], l=[0, .7, .3], fov=60), shake=.03, roll=-.09, lines=.45),
        dict(start=4.75, end=6.5, who=1, a=dict(p=[-1.0, 1.5, 7.6], l=[-1.3, .9, -2], fov=54), b=dict(p=[-2.6, 1.2, 7.4], l=[-2.0, .8, -.5], fov=60), shake=.03, roll=.08),
        dict(start=6.5, end=7.4, who=0, axis="car", a=dict(p=[-1.75, .42, -3.6], l=[-.5, .5, 1], fov=58), b=dict(p=[-1.65, .4, -3.1], l=[-.4, .55, 1.4], fov=62), shake=.045, roll=-.12, lines=.3),
        dict(start=7.4, end=8.35, who=0, a=dict(p=[-9, 12, -14], l=[-.8, 0, -2.5], fov=52), b=dict(p=[-6, 9.5, -17], l=[-.8, 0, -2], fov=54), shake=.01, roll=0),
        dict(start=8.35, end=10.6, who=1, a=dict(p=[1.5, 1.35, 4.4], l=[-.6, 1.05, 0], fov=52), b=dict(p=[.9, 1.2, 3.3], l=[-.35, 1.1, .4], fov=50), shake=.025, roll=.06),
        dict(start=10.6, end=12.12, who=0, a=dict(p=[1.6, 2.5, -7.0], l=[0, 1.2, 14], fov=60), b=dict(p=[.6, 1.5, -5.2], l=[0, 1.3, 14], fov=74), shake=.04, roll=.03, lines=.8),
        dict(start=12.12, end=13.6, who=0, a=dict(p=[-7.5, -1.4, 6.5], l=[0, 1.0, 0], fov=56), b=dict(p=[-6.8, -.6, 1.5], l=[0, .9, .2], fov=52), shake=0, roll=-.12),
        dict(start=13.6, end=14.86, who=0, a=dict(p=[-3.6, 1.0, 6.2], l=[0, .8, 0], fov=54), b=dict(p=[-1.2, .3, 5.6], l=[0, .8, 0], fov=60), shake=0, roll=.10, lines=.35),
        dict(start=14.86, end=15.95, who=0, fixed=15.3, a=dict(p=[-3.4, .5, 5], l=[0, .8, 0], fov=60), b=dict(p=[-3.4, .5, 5], l=[0, .8, 0], fov=52), shake=.07, roll=-.05),
        dict(start=15.95, end=18.55, who=1, a=dict(p=[-6.8, 2.0, 7.2], l=[0, .7, .5], fov=52), b=dict(p=[-5.6, 1.6, 6.2], l=[0, .8, .8], fov=48), shake=.012, roll=.05),
        dict(start=18.55, end=22.8, who=1, a=dict(p=[-2.4, 1.25, 5.6], l=[0, .95, .6], fov=44), b=dict(p=[-2.0, 1.3, 4.6], l=[0, 1.0, .5], fov=40), shake=.004, roll=-.03)]
    extra = dict(gap=[g0, g1], cutins=[dict(who="kabir", mood="determined", start=3.45, end=4.75, side="right", y=.33), dict(who="raja", mood="shocked", start=8.5, end=10.5, side="left", y=.36), dict(who="kabir", mood="happy", start=11.15, end=12.1, side="right", y=.34)],
        flash=[4.75, 12.12, 14.93], title=dict(text="खटपट ग्रां प्री", start=.05, end=1.5))
    return dict(name="mountain", look="day", duration=D, tau=np.round(np.cumsum(dt)[::SUB], 4).tolist(), rate=np.round(rate[::SUB], 3).tolist(), track=np.round(track, 3).tolist(), cars=[kab, raj], liveries=["kabir", "raja"], lines=lines, shots=shots, **extra)

def samosa(voice):
    D = 24.4; t = np.arange(int(round(D * HZ))) / HZ; rate = keys([(0, 1), (9.35, 1), (9.5, .3), (11.15, .3), (11.35, 1), (21, 1)], t, .05); dt = rate / HZ
    v = keys([(0, 0), (2.75, 0), (3.6, 22), (5, 34), (5.8, 25), (7.6, 25), (8.8, 38), (11.4, 38), (12.1, 25), (13.7, 25), (14.5, 33), (14.9, 31), (16, 3), (16.2, 0), (21, 0)], t, .12); s = 90 + np.cumsum(v * dt)
    S = lambda x: float(s[int(x * HZ)]); b0, b1, tr, c0, c1, end = S(5.6), S(7.5), S(10.35), S(11.95), S(13.7), S(17)
    track = build_track([(b0, 0, 0), (b1 - b0, 92, 0), (c0 - b1, 0, 0), (c1 - c0, -96, 0), (170, 0, 0)])
    slip = keys([(0, 0), (5.2, 0), (5.45, -10), (5.9, 40), (7.1, 44), (7.7, -8), (8.1, 0), (11.6, 0), (11.8, 10), (12.25, -42), (13.3, -46), (13.9, 8), (14.3, 0), (14.95, 0), (15.4, 45), (16.1, 98), (21, 98)], t, .06)
    smoke = keys([(0, 0), (.5, 0), (.8, .8), (3.4, 1), (3.8, 0), (5.6, 0), (5.8, 1), (7.4, 1), (7.8, 0), (12, 0), (12.2, 1), (13.6, 1), (13.9, 0), (14.9, 0), (15, 1), (16.05, .9), (16.3, 0), (21, 0)], t, .03)
    kab = np.array(car(track, t, dt, s, keys([(0, 0), (5, -1.8), (6.6, 2.2), (8.4, 0), (11.4, 1.8), (12.8, -2.2), (14.4, 0), (16, -1), (21, -1)], t, .3), slip, smoke)); f = np.arange(len(kab)) / FPS
    kab[:, 6] += np.interp(f, [.5, 3.2], [0, 190]); kab[:, 10] += .012 * np.sin(f * 70) * (f < 2.8) * (f > .4)
    ti = at(track, np.array([tr]))[0]; off = np.interp(f, [8.2, 9.4, 11.2, 12.5], [9, 3.2, -2.6, -14])
    truck = dict(s=tr, head=float(ti[3]), rows=np.round(np.stack([ti[0] + math.cos(ti[3]) * off, 0 * off, ti[2] - math.sin(ti[3]) * off], 1), 3).tolist())
    lines = [say(voice, "s0", .05), say(voice, "s1", 3.35), say(voice, "s2", 5.3), say(voice, "s3", 8.5), say(voice, "s4", 9.62), say(voice, "s5", 11.5), say(voice, "s6", 15.5), say(voice, "s7", 17.85), say(voice, "s8", 20.0), say(voice, "s9", 20.95)]
    shots = [
        dict(start=0, end=1.6, who=0, a=dict(p=[-2.9, .5, 4.6], l=[0, 1.35, 0], fov=54), b=dict(p=[-2.3, .45, 3.9], l=[0, 1.4, 0], fov=54), shake=.006, roll=.06),
        dict(start=1.6, end=3.1, who=0, axis="car", a=dict(p=[-1.9, .4, -4.0], l=[-.2, 1.1, 0], fov=54), b=dict(p=[-1.7, .38, -3.6], l=[-.2, 1.1, 0], fov=58), shake=.02, roll=-.07),
        dict(start=3.1, end=5.05, who=0, a=dict(p=[1.6, .6, 3.8], l=[0, .95, 0], fov=58), b=dict(p=[-1.7, .55, 6.2], l=[0, .95, 0], fov=64), shake=.04, roll=.08, lines=.6),
        dict(start=5.05, end=7.0, who=0, a=dict(p=[-5.5, .75, 8.0], l=[0, .9, 0], fov=54), b=dict(p=[-4.6, .6, 4.8], l=[0, .9, -.4], fov=56), shake=.03, roll=.10),
        dict(start=7.0, end=8.5, who=0, a=dict(p=[-2.6, 2.4, -7.4], l=[0, 1.1, 9], fov=62), b=dict(p=[.8, 1.5, -5.4], l=[0, 1.2, 12], fov=72), shake=.04, roll=-.05, lines=.5),
        dict(start=8.5, end=9.45, who=0, a=dict(p=[.9, 1.9, -5.6], l=[0, 1.5, 16], fov=66), b=dict(p=[.3, 1.35, -4.4], l=[0, 1.6, 16], fov=54), shake=.05, roll=.04, lines=.9),
        dict(start=9.45, end=11.2, who=0, a=dict(p=[1.5, .75, 5.6], l=[0, 1.2, 0], fov=52), b=dict(p=[-1.6, .6, 5.0], l=[0, 1.25, 0], fov=52), shake=0, roll=-.08),
        dict(start=11.2, end=12.75, who=0, a=dict(p=[5.5, .8, 7.5], l=[0, .9, 0], fov=54), b=dict(p=[4.6, .6, 4.6], l=[0, .9, -.4], fov=57), shake=.035, roll=-.10),
        dict(start=12.75, end=13.8, who=0, a=dict(p=[7, 11, -8], l=[0, 0, 3], fov=52), b=dict(p=[4, 9, -10], l=[0, 0, 5], fov=54), shake=.01, roll=0),
        dict(start=13.8, end=14.9, who=0, a=dict(p=[-3.0, .6, 2.6], l=[0, .9, -.2], fov=60), b=dict(p=[-2.0, .55, 4.8], l=[0, .95, -.2], fov=60), shake=.04, roll=.09, lines=.6),
        dict(start=14.9, end=16.35, who=0, fixed=16.4, a=dict(p=[-1.2, .7, 7.6], l=[0, 1.0, 0], fov=60), b=dict(p=[-1.2, .7, 7.6], l=[0, 1.05, 0], fov=52), shake=.03, roll=-.04),
        dict(start=16.35, end=17.75, who=0, a=dict(p=[-1.7, 1.7, 8.0], l=[-1.6, 1.35, 0], fov=57), b=dict(p=[-1.7, 1.6, 7.2], l=[-1.6, 1.35, 0], fov=57), shake=.004, roll=.03),
        dict(start=17.75, end=19.9, who=0, a=dict(p=[-2.9, 1.45, 4.6], l=[-3.3, 1.42, .5], fov=46), b=dict(p=[-3.0, 1.45, 3.9], l=[-3.35, 1.45, .5], fov=44), shake=.003, roll=-.03),
        dict(start=19.9, end=21.0, who=0, a=dict(p=[-1.2, 1.5, 4.4], l=[0, 1.35, 0], fov=48), b=dict(p=[-1.0, 1.5, 3.8], l=[0, 1.35, 0], fov=46), shake=.003, roll=.02),
        dict(start=21.0, end=24.4, who=0, a=dict(p=[-2.0, 1.55, 9.4], l=[-2.0, 1.3, 0], fov=55), b=dict(p=[-2.0, 1.5, 8.4], l=[-2.0, 1.3, 0], fov=54), shake=.002, roll=.0)]
    extra = dict(truck=truck, finish=dict(s=end), timer=dict(start=2.9, stop=16.1, first=20, last=1), cutins=[dict(who="raja", mood="angry", start=.0, end=3.15, side="left", y=.30, big=1), dict(who="kabir", mood="determined", start=3.2, end=5.0, side="right", y=.36), dict(who="kabir", mood="shocked", start=8.55, end=9.45, side="right", y=.34), dict(who="kabir", mood="shocked", start=19.95, end=21.05, side="right", y=.42, big=1, pale=1)],
        flash=[3.1, 9.45, 11.2], title=dict(text="समोसा एक्सप्रेस", start=4.98, end=5.75))
    return dict(name="samosa", look="night", duration=D, tau=np.round(np.cumsum(dt)[::SUB], 4).tolist(), rate=np.round(rate[::SUB], 3).tolist(), track=np.round(track, 3).tolist(), cars=[np.round(kab, 4).tolist()], liveries=["samosa"], lines=lines, shots=shots, **extra)


def dust(v, extra, t):
    """Loose ground: every moving wheel throws some of it up; `extra` where it slides."""
    return np.maximum(np.clip(v / 60, 0, .34), keys(extra, t, .05))
def lean(rows, much=1.0):
    """A bike leans into its bends."""
    a = np.array(rows); head = np.unwrap(a[:, 11]); turn = gaussian_filter1d(np.gradient(head) * FPS, 5)
    a[:, 5] -= gaussian_filter1d(np.clip(np.arctan(a[:, 8] * turn / 9.8) * much, -.8, .8), 4) * (1 - a[:, 12]); a[:, 14] = 0
    return np.round(a, 4).tolist()
def view(start, end, who, p, l, fov, p2=None, l2=None, fov2=None, **more):
    """One camera shot: from here to there. Places are [right, up, forward] in metres from the vehicle `who`."""
    return dict(start=start, end=end, who=who, a=dict(p=p, l=l, fov=fov), b=dict(p=p2 or p, l=l2 or l, fov=fov2 or fov), **more)
def ready(name, D, dt, rate, track, cars, liveries, lines, shots, **more):
    return dict(name=name, world=name, look="day", duration=D, tau=np.round(np.cumsum(dt)[::SUB], 4).tolist(), rate=np.round(rate[::SUB], 3).tolist(), track=np.round(track, 3).tolist(), cars=cars, liveries=liveries, lines=lines, shots=shots,
                **{"cutins": [], "flash": [], **more})
def clock(D, slow=()):
    t = np.arange(int(round(D * HZ))) / HZ; pts = [(0, 1)]
    for a, b, k in slow: pts += [(a, 1), (a + .15, k), (b, k), (b + .2, 1)]
    rate = keys(pts, t, .05); return t, rate, rate / HZ


def desert(voice):
    """Bikes. Raja has put chilli into the wrong tank."""
    D = 26.8; t, rate, dt = clock(D, [(9.5, 11.75, .4)])
    v = keys([(0, 27), (4.6, 27), (5.4, 23), (6.6, 24), (8, 31), (12.6, 31), (14.6, 5), (15.1, 0), (27, 0)], t, .15); s = 150 + np.cumsum(v * dt); S = lambda x: float(s[int(x * HZ)]); g0, g1, end = S(9.4), S(12.05), S(16); c0, c1 = S(4.5), S(6.7); dune = end + 34
    track = build_track([(170, 0, 1), (c0 - 170, 14, 1), (c1 - c0, -88, 2), (g0 - c1, 16, 2), (g1 - g0, 0, 0), (end - g1 + 80, 0, 0), (90, 20, 3)])
    u = np.clip((s - g0) / (g1 - g0), 0, 1); lift = 4 * 5.0 * u * (1 - u); air = lift > .02
    kab = lean(car(track, t, dt, s, keys([(0, -1.9), (4.4, -2.2), (5.6, -2.4), (7.4, -1.4), (9, .4), (14, 2.4), (27, 2.4)], t, .35), keys([(0, 0), (4.6, 0), (5.1, -20), (6.1, -24), (6.9, 5), (7.4, 0), (13.4, 0), (14.4, 24), (15.1, 34), (27, 34)], t, .08), dust(v, [(0, 0), (4.7, 0), (5, .9), (6.5, .9), (7, 0), (12.0, 0), (12.1, 1), (12.5, .3), (13.3, .3), (13.6, 1), (14.9, .8), (15.2, 0), (27, 0)], t), lift, pitch=np.where(air, -.42 * np.cos(np.pi * u), 0) - keys([(0, 0), (7.6, 0), (8.0, .32), (8.8, .32), (9.2, .08), (9.5, 0), (27, 0)], t, .1)))
    gap = keys([(0, 5.5), (3, 6.5), (4.6, 4.2), (5.6, -1), (6.6, -7), (8.8, -16)], t, .3); sr = s + gap; i0 = int(8.8 * HZ); far = g0 - 4.6 - sr[i0]; w = np.clip((t[i0:] - 8.8) / 5.2, 0, 1); sr[i0:] = sr[i0] + far * (1 - (1 - w) ** 2.0); sr = gaussian_filter1d(sr, .1 * HZ, mode="nearest")
    push = keys([(0, 0), (20.45, 0), (20.9, .8), (22.6, 1), (23.25, .95), (23.4, 0), (27, 0)], t, .03); push = np.cumsum(push); sr = sr + (dune - 2.7 - (g0 - 4.6)) * push / push[-1]; vr = np.gradient(sr, 1 / HZ) / rate; w = np.clip((sr - g0) / (g1 - g0), 0, 1); lr = 4 * 4.2 * w * (1 - w); hit = np.clip((t - 23.3) / .25, 0, 1)
    raj = lean(car(track, t, dt, sr, keys([(0, 1.7), (4.4, 1.9), (5.6, 2), (7.6, 1.2), (12, -1.4), (27, -1.4)], t, .3), keys([(0, 0), (4.8, 0), (5.4, -14), (6.4, -14), (7, 0), (21.8, 0), (22.1, 9), (22.4, -9), (22.7, 9), (23.0, -6), (23.3, 0), (27, 0)], t, .05), dust(vr, [(0, 0), (4.8, 0), (5.1, .7), (6.5, .7), (7, 0), (20.4, 0), (20.5, 1), (23.35, 1), (23.45, 0), (27, 0)], t), lr, pitch=np.where(lr > .02, -.36 * np.cos(np.pi * w), 0) - keys([(0, 0), (20.4, 0), (20.6, .3), (21.0, .1), (21.4, 0), (27, 0)], t, .06) + .42 * hit))
    L = [say(voice, f"desert{i}", at_) for i, at_ in enumerate([.05, 1.75, 6.4, 7.8, 9.7, 12.2, 14.35, 16.8, 19.2, 20.5, 24.5])]
    shots = [view(0, 1.7, 1, [2.6, .55, 7.8], [1.6, 1.1, -1], 56, [-2.0, .5, 5.0], [1.0, 1.25, -2], 62, shake=.05, roll=.09, lines=.6), view(1.7, 4.4, 1, [-1.7, 1.6, 4.3], [0, 1.6, 0], 50, [-1.1, 1.55, 3.6], [.1, 1.75, 0], 48, shake=.02, roll=-.05),
        view(4.4, 5.6, 0, [3.6, .6, 5.4], [-.3, 1.1, 0], 56, [2.6, .5, 4.2], [-.2, 1.1, 0], 60, shake=.04, roll=.10, lines=.4), view(5.6, 6.7, 0, [3.6, .5, 6.4], [.4, 1.0, 0], 54, [2.2, .6, 5.2], [.4, 1.0, -1], 58, shake=.03, roll=-.08), view(6.7, 7.75, 0, [.9, 3.4, -7.4], [0, .8, 20], 58, [.4, 2.6, -5.2], [0, .6, 22], 70, shake=.04, roll=.03, lines=.6),
        view(7.75, 9.42, 0, [-3.6, 1.2, 3.8], [0, 1.6, 0], 50, [-2.9, 1.2, 3.4], [0, 1.7, 0], 48, shake=.03, roll=.07, lines=.4), view(9.42, 10.7, 0, [-6.6, -1.2, 4.6], [0, 1.0, 0], 56, [-5.4, -.5, 1.0], [0, 1.1, 0], 50, shake=0, roll=-.12), view(10.7, 12.05, 0, [2.6, .4, 5.2], [0, 1.2, 0], 54, [.8, .1, 4.6], [0, 1.3, 0], 58, shake=0, roll=.08, lines=.3),
        view(12.05, 14.2, 0, [3.0, .7, 6.6], [0, 1.0, 0], 56, [3.4, .7, 5.2], [0, 1.1, 0], 52, shake=.05, roll=-.05), view(14.2, 16.7, 0, [1.4, 1.5, 4.6], [-.1, 1.5, 0], 48, [.7, 1.55, 3.7], [0, 1.6, 0], 46, shake=.006, roll=.04),
        view(16.7, 19.15, 1, [-1.9, 1.45, 3.9], [0, 1.5, 0], 50, [-1.2, 1.5, 3.1], [0, 1.6, 0], 46, shake=.004, roll=-.04), view(19.15, 20.45, 1, [-4.2, 1.2, -2.6], [0, 1.2, -.5], 52, [-3.8, 1.1, -2.2], [0, 1.15, -.7], 50, shake=.01, roll=.06), view(20.45, 21.6, 1, [1.8, 1.1, 5.4], [0, 1.4, 0], 56, [-1.2, .8, 4.4], [0, 1.4, 0], 64, shake=.06, roll=-.07, lines=.9), view(21.6, 22.6, 1, [3.4, 1.3, 7.4], [-.3, 1.3, 0], 58, [-2.8, .8, 5.4], [0, 1.3, 0], 62, shake=.06, roll=.08, lines=.8),
        view(22.6, 24.3, 1, [-6.6, 2.3, -2.4], [0, 1.2, .8], 54, [-5.2, 2.1, -2.2], [0, 1.2, .8], 50, shake=.05, roll=.03, fixed=25), view(24.3, 26.8, 0, [.9, 1.55, 3.6], [0, 1.65, 0], 46, [.6, 1.6, 2.9], [0, 1.7, 0], 44, shake=.003, roll=-.03)]
    return ready("desert", D, dt, rate, track, [kab, raj], ["bike-kabir", "bike-raja"], L, shots, gap=[g0, g1], gates=[[end - 13, "फ़िनिश"]], dune=[dune, -1.4], crowd=[[end - 26, end + 10, 90], [60, 230, 40]], fire=[[1, 20.1, 23.4]], flash=[4.4, 9.42, 20.45], title=dict(text="रेगिस्तान रेस", start=.05, end=1.6),
        moods=dict(kabir=[[0, "determined"], [9.4, "happy"], [22.4, "shocked"], [24.2, "happy"]], raja=[[0, "laughing"], [5.6, "angry"], [9, "laughing"], [14, "shocked"]]), cutins=[dict(who="raja", mood="laughing", start=2.95, end=4.35, side="left", y=.30), dict(who="kabir", mood="determined", start=7.8, end=9.0, side="right", y=.33), dict(who="raja", mood="shocked", start=18.0, end=19.1, side="left", y=.33)],
        music=[0, 19.1, 20.45, 23.4], sounds=[["swoosh", 0, .35], ["boom", 12.05, .9], ["whoosh", 9.5, .5], ["record_scratch", 19.05, .6], ["fire", 20.1, .8], ["swoosh", 22.2, .6], ["thud", 23.35, 1.0], ["boom", 23.35, .8], ["slide_whistle", 23.6, .35], ["rimshot", 26.2, .5]], cheer=[[0, .1], [11.8, .1], [12.2, .9], [14.5, .6], [17, .1], [22, .3], [23.6, .5], [25, .1]])


def snow(voice):
    """The truck with a hundred eggs, and a snowball behind it."""
    D = 29.2; t, rate, dt = clock(D, [(14.5, 16.6, .38)])
    v = keys([(0, 0), (3.3, 0), (4.6, 15), (6.4, 21), (8.6, 19), (10, 23), (13.6, 26), (17.2, 26), (18.9, 5), (19.5, 0), (30, 0)], t, .2); s = 70 + np.cumsum(v * dt); S = lambda x: float(s[int(x * HZ)]); c0, c1, g0, g1, end = S(6.2), S(8.6), S(14.35), S(16.9), S(21)
    track = build_track([(c0, 0, 0), (c1 - c0, 84, 1), (30, 0, 1), (g0 - c1 - 30, -20, 2), (g1 - g0, 0, 0), (end - g1 + 60, 0, 0), (60, 10, 0)]); u = np.clip((s - g0) / (g1 - g0), 0, 1); lift = 4 * 4.4 * u * (1 - u)
    truck = np.array(car(track, t, dt, s, keys([(0, 0), (6, -1), (7.4, 1.6), (9.4, 0), (17, 0), (19.4, .6), (30, .6)], t, .4), keys([(0, 0), (6, 0), (6.4, -7), (7, 32), (8.3, 36), (9.0, -12), (9.5, 7), (10, 0), (17.4, 0), (18.2, 40), (19.4, 88), (30, 88)], t, .1), dust(v, [(0, 0), (6.3, 0), (6.6, 1), (8.6, 1), (9.2, 0), (16.8, 0), (16.95, 1), (17.4, .4), (17.6, 1), (19.2, 1), (19.5, 0), (30, 0)], t), lift, pitch=np.where(lift > .02, -.24 * np.cos(np.pi * u), 0), stiff=45)); f = np.arange(len(truck)) / FPS
    truck[:, 14] *= 1.2; truck[:, 10] += .02 * np.sin(f * 47) * (f < 3.4) + .015 * np.sin(f * 31) * (truck[:, 8] > 2) + .07 * np.exp(-np.clip(f - 22.75, 0, 9) * 5) * np.sin((f - 22.75) * 38) * (f > 22.75)
    U = u[::SUB]; hop = .05 * np.abs(np.sin(f * 11)) * np.clip(truck[:, 8] / 15, 0, 1) + 1.15 * np.sin(np.pi * np.clip(U * 1.12, 0, 1)) ** 1.3 * (truck[:, 12] > 0) + .22 * np.exp(-np.clip(f - 16.95, 0, 9) * 4) * np.abs(np.sin((f - 16.95) * 9)) * (f > 16.95); slide = np.clip(gaussian_filter1d(-truck[:, 14] * 2.2, 4), -.12, .12)
    behind = keys([(0, 60), (8.6, 46), (10.4, 26), (12.4, 14.5), (14.2, 11.5)], t, .3); sb = s - behind; i0 = int(14.2 * HZ); sb[i0:] = sb[i0] + 27 * np.cumsum(dt[i0:]); r = keys([(0, .8), (8.8, 1.0), (12.4, 2.9), (14.4, 3.5), (30, 3.5)], t, .2); fall = np.clip((sb - g0) / 27, 0, 9); by = at(track, sb); ball = np.stack([by[:, 0], by[:, 1] + r - 9 * fall ** 2 * 2.0, by[:, 2], np.where((t > 8.9) & (fall < 1.75), r, 0), np.cumsum(27 * dt) / 2.6, by[:, 3]], 1)[::SUB]
    L = [say(voice, f"snow{i}", at_) for i, at_ in enumerate([.05, 3.0, 4.95, 6.95, 8.85, 10.8, 13.2, 19.75, 22.4, 25.4, 26.85])]
    shots = [view(0, 1.5, 0, [-4.4, 1.0, 6.6], [-.3, 1.9, 0], 58, [-3.6, .9, 6.0], [-.3, 2.0, 0], 58, shake=.005, roll=.05), view(1.5, 2.95, 0, [2.6, 3.6, -5.4], [0, 1.6, -1.2], 54, [1.4, 3.5, -5.0], [0, 1.6, -1.2], 52, shake=.005, roll=-.04), view(2.95, 4.75, 0, [-1.4, 2.1, 6.2], [0, 2.4, 2], 48, [-1.0, 2.0, 6.6], [0, 2.3, 2], 50, shake=.012, roll=.04),
        view(4.75, 6.4, 0, [1.8, 4.8, -10.5], [0, 1.4, 14], 58, [.6, 4.2, -9], [0, 1.4, 16], 64, shake=.03, roll=.03, lines=.35), view(6.4, 7.7, 0, [-6.6, .9, 9.4], [0, 1.5, 0], 54, [-5.2, .8, 6.2], [0, 1.5, -.5], 56, shake=.035, roll=.10), view(7.7, 8.8, 0, [3.4, 4.4, -5.8], [0, 1.5, -.8], 52, [2.4, 3.8, -4.6], [0, 1.6, -.9], 52, shake=.04, roll=-.08, axis="car"),
        view(8.8, 10.7, 0, [3.2, 1.6, 9.0], [.3, 2.0, -3], 56, [2.4, 1.5, 8.4], [.2, 2.2, -5], 58, shake=.03, roll=.05), view(10.7, 11.75, 0, [-.9, 2.3, 5.9], [0, 2.5, 2], 46, [-.7, 2.3, 5.5], [0, 2.55, 2], 44, shake=.02, roll=-.04), view(11.75, 13.15, 0, [-3.6, .9, 7.6], [.3, 2.4, -5], 62, [-2.9, .8, 6.6], [.3, 2.5, -6], 68, shake=.07, roll=.08, lines=.7),
        view(13.15, 14.4, 0, [2.2, 3.6, -8.0], [0, 1.6, 18], 60, [1.0, 3.0, -7], [0, 1.4, 20], 72, shake=.05, roll=-.04, lines=.8), view(14.4, 15.6, 0, [-9.0, .4, 5.0], [0, 1.6, -.5], 56, [-7.6, 1.0, 1.0], [0, 1.8, -.6], 54, shake=0, roll=-.10), view(15.6, 16.9, 0, [2.6, 4.6, -4.6], [0, 2.0, -.6], 56, [1.2, 4.2, -5.2], [0, 2.0, -.4], 60, shake=0, roll=.07),
        view(16.9, 18.3, 0, [3.6, 1.0, 8.6], [-.2, 1.6, 0], 58, [4.0, 1.0, 7.8], [-.1, 1.6, 0], 56, shake=.08, roll=-.04), view(18.3, 19.7, 0, [2.6, 1.1, 9.6], [0, 1.6, 0], 58, [2.0, 1.2, 9.0], [0, 1.6, 0], 56, shake=.03, roll=.03, fixed=19.7), view(19.7, 22.25, 0, [1.2, 3.7, 9.2], [.8, 1.5, 0], 58, [1.1, 3.6, 8.6], [.9, 1.5, 0], 57, shake=.004, roll=.02),
        view(22.25, 25.25, 0, [2.8, 1.5, 8.2], [1.5, 1.75, 1.5], 52, [2.6, 1.5, 7.2], [1.5, 1.6, 2], 48, shake=.012, roll=-.02), view(25.25, 29.2, 0, [1.2, 1.5, 7.6], [1.8, 1.45, 2.6], 46, [1.3, 1.5, 6.9], [1.85, 1.5, 2.6], 44, shake=.003, roll=.02)]
    return ready("snow", D, dt, rate, track, [np.round(truck, 4).tolist()], ["truck"], L, shots, gap=[g0, g1], gates=[[end - 12, "राजा का महल", "#5b2fc4", "#ffe14a"]], king=dict(s=end + 2.7, lat=-1.75, turn=0, up=[22.35, 23.5]), eggs=dict(hop=np.round(hop, 3).tolist(), slide=np.round(slide, 3).tolist(), spill=23.05), ball=np.round(ball, 3).tolist(), flash=[4.75, 11.75, 14.4], title=dict(text="अंडा एक्सप्रेस", start=4.78, end=5.9),
        moods=dict(kabir=[[0, "determined"], [6.4, "shocked"], [8.8, "determined"], [11.8, "shocked"], [13.2, "determined"], [14.6, "happy"], [23.2, "shocked"]], raja=[[0, "angry"], [22.3, "laughing"], [23.6, "shocked"], [25.2, "angry"]]), cutins=[dict(who="raja", mood="angry", start=0, end=2.9, side="left", y=.28, big=1), dict(who="kabir", mood="shocked", start=12.0, end=13.1, side="right", y=.32), dict(who="kabir", mood="happy", start=20.7, end=22.2, side="right", y=.26)],
        music=[0, 22.95], sounds=[["whoosh", 6.4, .4], ["rumble", 8.9, .9], ["rumble", 11.4, 1.0], ["boom", 16.92, 1.0], ["whoosh", 14.5, .5], ["clatter", 6.6, .5], ["clatter", 16.95, .7], ["ding", 21.9, .5], ["thud", 22.75, .9], ["splats", 23.6, .9], ["crickets", 25.0, .2], ["ding", 28.4, .5], ["rimshot", 28.55, .4]])


def jungle(voice):
    """The off-road car, a river, and a map held upside down."""
    D = 27.4; t, rate, dt = clock(D, [(11.0, 12.7, .42)])
    v = keys([(0, 16), (4, 17), (8.5, 20), (11, 25), (13.2, 18), (15.8, 20), (17.6, 24), (19.2, 22), (20.7, 3), (21.1, 0), (28, 0)], t, .2); s = 70 + np.cumsum(v * dt); S = lambda x: float(s[int(x * HZ)]); r0, r1, c0, c1, j0, end = S(10.95), S(13.1), S(15.9), S(17.5), S(18.1), S(22); j1 = j0 + 17
    track = build_track([(100, 0, 0), (r0 - 104, 64, 0), (9, 0, -1.55), (r1 - r0 - 8, 0, 0), (11, 0, 1.55), (c0 - r1 - 8, -20, .8), (c1 - c0, 86, .6), (end - c1 + 60, 0, 0), (60, 10, 0)]); lip = np.clip((s - (j0 - 6)) / 6, 0, 1) * (s < j0); u = np.clip((s - j0) / (j1 - j0), 0, 1); lift = 1.15 * lip ** 1.7 + (s >= j0) * (1.15 * (1 - u) + 4 * 1.9 * u * (1 - u)); f = np.arange(int(round(D * FPS))) / FPS
    kab = np.array(car(track, t, dt, s, keys([(0, 2), (7, 2.2), (9, 2.4), (11, 1.9), (13, 1.9), (16, -1.4), (17.2, 1.6), (18, 0), (28, 0)], t, .4), keys([(0, 0), (15.8, 0), (16.1, -8), (16.5, 34), (17.3, 38), (17.8, 0), (19.4, 0), (20, -24), (21, -52), (28, -52)], t, .08), dust(v, [(0, 0), (8.6, 0), (8.8, .7), (10, .4), (10.9, .4), (11, 1), (13, 1), (13.2, 0), (15.9, 0), (16.1, 1), (17.6, 1), (17.8, 0), (18.9, 0), (19, 1), (20.8, .9), (21.1, 0), (28, 0)], t), np.where(lift > .02, lift, 0), pitch=-.28 * lip - np.where(u > 0, .28 * (1 - 1.8 * u), 0) * (u < 1), stiff=50)); rough = np.clip(kab[:, 8] / 18, 0, 1) * (kab[:, 12] < 1); kab[:, 10] += (.035 * np.sin(f * 23) + .025 * np.sin(f * 37 + 1)) * rough; kab[:, 13] += .025 * np.sin(f * 19) * rough; kab[:, 14] += .035 * np.sin(f * 14 + 2) * rough
    gap = keys([(0, 5), (4, 6), (7.5, 5), (9.5, -7), (11.2, -13)], t, .3); sr = s + gap; i0 = int(11.2 * HZ); mid = (r0 + r1) / 2 - 2; far = mid - sr[i0]; w = np.clip((t[i0:] - 11.2) / 2.4, 0, 1); sr[i0:] = sr[i0] + far * (1 - (1 - w) ** 2); sr = gaussian_filter1d(sr, .1 * HZ, mode="nearest"); vr = np.gradient(sr, 1 / HZ) / rate; sunk = np.clip((t - 13.2) / .8, 0, 1)
    raj = car(track, t, dt, sr, keys([(0, -2), (28, -2)], t, .4), keys([(0, 0), (12, 0), (13.4, 24), (28, 24)], t, .1), dust(vr, [(0, 0), (11.6, 0), (11.8, 1), (13.3, .8), (13.6, 0), (28, 0)], t), pitch=sunk * (.10 + .03 * np.sin(t * 3)), roll=sunk * .06 * np.sin(t * 2.3))
    L = [say(voice, f"jungle{i}", at_) for i, at_ in enumerate([.05, 1.85, 4.2, 6.35, 8.5, 10.5, 13.35, 19.7, 21.75, 25.8])]
    shots = [view(0, 1.8, 1, [-2.0, .8, 8.6], [-1.6, 1.4, -2], 58, [-3.4, .8, 6.6], [-1.2, 1.4, -2], 60, shake=.04, roll=.06, lines=.4), view(1.8, 4.15, 1, [1.6, 1.1, 4.4], [0, 1.15, 0], 52, [1.0, 1.0, 3.6], [0, 1.25, 0], 48, shake=.025, roll=-.05), view(4.15, 6.25, 0, [-2.2, 1.9, 4.6], [.25, 1.95, 0], 50, [-1.2, 2.0, 3.9], [.25, 2.05, 0], 46, shake=.02, roll=.05), view(6.25, 8.4, 0, [-.6, 2.2, 3.3], [.3, 2.15, 0], 50, [-.4, 2.2, 3.0], [.32, 2.17, 0], 48, shake=.012, roll=-.02),
        view(8.4, 9.6, 0, [4.2, .7, 6.6], [0, 1.4, 0], 56, [3.0, .6, 4.6], [0, 1.5, 0], 60, shake=.05, roll=-.09, lines=.5), view(9.6, 10.95, 0, [1.6, 3.4, -8], [0, 1.0, 14], 58, [.7, 2.8, -6.4], [0, .4, 15], 68, shake=.05, roll=.04, lines=.6), view(10.95, 12.0, 0, [-4.4, 1.7, 7.4], [0, 1.2, 0], 56, [-3.6, 1.6, 5.2], [0, 1.4, 0], 58, shake=.02, roll=.07), view(12.0, 13.25, 0, [5.0, 2.0, 4.6], [0, 1.2, 0], 56, [4.2, 2.0, 6.4], [0, 1.2, 0], 56, shake=.03, roll=-.07),
        view(13.25, 14.8, 1, [-3.6, 2.4, 5.6], [0, 1.1, 0], 52, [-2.8, 2.2, 4.7], [0, 1.2, 0], 48, shake=.006, roll=.04), view(14.8, 16.2, 1, [1.2, 2.0, 3.4], [0, 1.4, 0], 50, [.9, 2.0, 2.9], [0, 1.45, 0], 48, shake=.008, roll=-.03), view(16.2, 17.6, 0, [-5.6, .8, 7.6], [0, 1.2, 0], 54, [-4.4, .7, 5.0], [0, 1.3, 0], 58, shake=.045, roll=.10, lines=.3), view(17.6, 19.0, 0, [5.6, .5, 5.8], [0, 1.6, 0], 56, [4.4, .4, 7.4], [0, 1.5, 0], 58, shake=.03, roll=-.08, lines=.4),
        view(19.0, 21.6, 0, [-1.6, 1.7, 5.6], [.15, 1.8, 0], 50, [-1.2, 1.9, 4.4], [.2, 1.95, 0], 46, shake=.02, roll=.04), view(21.6, 23.4, 0, [-1.1, 1.95, 4.2], [.2, 1.95, 0], 48, [-1.0, 1.7, 5.6], [0, 2.2, 0], 52, shake=.004, roll=0), view(23.4, 25.75, 0, [.4, 1.5, 8.5], [0, 2.9, -4], 58, [.3, 1.4, 12.5], [0, 3.1, -4], 58, shake=.004, roll=.0), view(25.75, 27.4, 0, [.3, 1.4, 12.0], [0, 3.0, -4], 58, [.3, 1.4, 11.6], [0, 3.0, -4], 57, shake=.003, roll=0)]
    return ready("jungle", D, dt, rate, track, [np.round(kab, 4).tolist(), raj], ["offroad", "raja"], L, shots, river=[r0 - 1, r1 + 1], ramps=[[j0, 0, 6, 1.15]], gates=[[64, "स्टार्ट", "#14b87e"], [end - 9, "स्टार्ट", "#14b87e"]], crowd=[[40, 110, 50], [end - 30, end + 6, 60]], spray=[[0, 10.9, 13.15], [1, 11.4, 13.7]], map=99, flash=[8.4, 10.95], title=dict(text="जंगल रेस", start=.05, end=1.7),
        moods=dict(kabir=[[0, "determined"], [4.2, "happy"], [8.4, "determined"], [11, "happy"], [25.7, "shocked"]], raja=[[0, "laughing"], [9, "angry"], [12.4, "shocked"]]), cutins=[dict(who="kabir", mood="determined", start=8.6, end=9.6, side="right", y=.32), dict(who="raja", mood="shocked", start=15.0, end=16.2, side="left", y=.24), dict(who="kabir", mood="shocked", start=25.75, end=27.4, side="right", y=.62, big=1, pale=1)],
        music=[0, 25.7], sounds=[["birds", 0, .5], ["birds", 13.4, .5], ["swoosh", 0, .3], ["splash", 10.95, 1.2], ["splash", 11.9, .9], ["bubbles", 13.4, .7], ["bubbles", 14.9, .6], ["boom", 19.0, .7], ["ding", 21.45, .5], ["record_scratch", 25.68, .6], ["rimshot", 26.7, .5]], cheer=[[0, .6], [2.5, .15], [18.6, .1], [19.4, .9], [21.6, .5], [23, .1]])


def moon(voice):
    """The rover's small jump that does not end."""
    D = 25.8; t, rate, dt = clock(D)
    v = keys([(0, 13), (4, 13), (6, 15), (6.4, 11), (10, 7.5), (16, 7.5), (18.9, 9), (20.2, 1), (20.6, 0), (26, 0)], t, .2); s = 60 + np.cumsum(v * dt); S = lambda x: float(s[int(x * HZ)]); j0, end = S(6.3), S(22); track = build_track([(j0 + 6, 16, 0), (end - j0 - 30, -26, 0), (110, 0, 0), (40, 0, 0)])
    lip = np.clip((s - (j0 - 6)) / 6, 0, 1) * (s < j0); u = np.clip((t - 6.3) / 12.5, 0, 1); lift = 1.4 * lip ** 1.7 + (s >= j0) * (1.4 * (1 - u) + 4 * 17 * u * (1 - u)) * (u < 1); f = np.arange(int(round(D * FPS))) / FPS
    kab = np.array(car(track, t, dt, s, keys([(0, 2.1), (18, 2.1), (20.4, 1.7), (26, 1.7)], t, .4), keys([(0, 0), (19, 0), (20.4, 28), (26, 28)], t, .1), dust(v * 2.2, [(0, 0), (18.8, 0), (18.95, 1), (20.3, .8), (20.6, 0), (26, 0)], t), np.where(lift > .02, lift, 0), pitch=-.24 * lip + (u > 0) * (u < 1) * (-.24 * (1 - u) + .10 * np.sin(t * .9)), roll=.13 * np.sin((t - 6.3) * .8) * np.sin(np.pi * u), stiff=40)); kab[:, 10] += .03 * np.sin(f * 15) * (kab[:, 8] > 3) * (kab[:, 12] < 1)
    gap = keys([(0, 4.5), (5, 5.5), (9, 1), (13, -7), (15, -3), (16.2, 3.6)], t, .5); sr = s + gap; i0 = int(16.2 * HZ); k0 = float(sr[i0]); w = np.clip((t[i0:] - 16.2) / 6.2, 0, 1); far = end + 2.2 - k0; sr[i0:] = k0 + far * (1 - (1 - w) ** 1.7); sr = gaussian_filter1d(sr, .15 * HZ, mode="nearest"); vr = np.gradient(sr, 1 / HZ); up = np.clip(t - 16.2, 0, 99); rl = np.clip((sr - (k0 - 5)) / 5, 0, 1) * (up <= 0); fly = 1.1 * rl ** 1.7 + (up > 0) * (1.1 + 6.4 * (1 - np.exp(-up / 3.2)) + .25 * np.sin(up * 1.3)); mild = 1 - np.exp(-up / 1.5)
    raj = car(track, t, dt, sr, keys([(0, -2), (16, -2), (20, -2.4), (26, -2.4)], t, .4), keys([(0, 0), (16.4, 0), (20, 26), (26, 40)], t, .5), dust(vr * 2, [(0, 0), (26, 0)], t) * (up <= 0), np.where(fly > .02, fly, 0), pitch=-.2 * rl + mild * (.16 + .16 * np.sin(up * .9)), roll=mild * .34 * np.sin(up * .8), stiff=30)
    L = [say(voice, f"moon{i}", at_) for i, at_ in enumerate([.05, 1.5, 3.65, 6.45, 7.95, 10.0, 12.0, 13.6, 16.45, 19.9, 21.3, 23.75])]
    shots = [view(0, 1.45, 1, [-2.4, .7, 8.4], [-1.8, 1.5, -2], 58, [-3.2, .7, 6.8], [-1.5, 1.6, -2], 60, shake=.03, roll=.06, lines=.4), view(1.45, 3.6, 1, [1.5, 1.2, 4.3], [0, 1.4, 0], 50, [.9, 1.2, 3.5], [0, 1.5, 0], 48, shake=.012, roll=-.04), view(3.6, 5.5, 0, [-2.6, 1.3, 4.6], [0, 1.6, 0], 50, [-1.6, 1.4, 3.8], [0, 1.75, 0], 47, shake=.012, roll=.05), view(5.5, 6.35, 0, [1.6, 1.9, -6.6], [0, 1.2, 12], 60, [.9, 1.5, -5.4], [0, 1.6, 12], 68, shake=.03, roll=-.04, lines=.6),
        view(6.35, 7.85, 0, [-5.6, -.6, 5.6], [0, 1.0, 0], 56, [-4.6, -1.6, 4.6], [0, 1.2, 0], 56, shake=0, roll=-.10), view(7.85, 9.8, 0, [7.0, 5.5, -8.0], [0, .6, 2], 58, [6.0, 7.5, -7.5], [0, 0, 3], 60, shake=0, roll=.06), view(9.8, 11.8, 0, [-1.5, 1.7, 4.0], [0, 1.65, 0], 48, [-1.0, 1.8, 3.5], [0, 1.75, 0], 46, shake=0, roll=.05), view(11.8, 13.4, 0, [9, 1.0, 9], [0, 1.0, 0], 54, [11, .5, 12], [0, 1, 0], 54, shake=0, roll=-.03),
        view(13.4, 15.3, 1, [1.7, .7, 5.2], [-.4, 2.0, 0], 60, [1.0, .6, 4.6], [-.3, 2.0, 0], 60, shake=.015, roll=.05), view(15.3, 16.3, 1, [2.2, 2.0, -6.0], [0, .9, 7], 58, [1.4, 1.6, -5.0], [0, 1.2, 7], 64, shake=.025, roll=-.06, lines=.4), view(16.3, 18.3, 1, [2.6, .2, 5.8], [0, 1.0, 0], 54, [1.6, -.4, 5.0], [0, 1.2, 0], 52, shake=0, roll=.09), view(18.3, 19.8, 0, [-4.4, 1.0, 8.6], [0, 1.3, 0], 56, [-3.6, 1.1, 7.0], [0, 1.4, 0], 54, shake=.02, roll=.04),
        view(19.8, 21.25, 0, [-1.6, 1.5, 4.6], [0, 1.6, 0], 48, [-1.2, 1.55, 3.9], [0, 1.7, 0], 46, shake=.003, roll=-.03), view(21.25, 23.4, 1, [-1.6, 1.9, 5.6], [0, 1.1, 0], 50, [-1.0, 1.8, 4.8], [0, 1.2, 0], 48, shake=0, roll=.08), view(23.4, 25.8, 0, [1.2, 1.4, 13.0], [1.0, 4.4, 0], 56, [1.2, 1.4, 14.0], [1.0, 4.7, 0], 56, shake=.002, roll=0)]
    return ready("moon", D, dt, rate, track, [np.round(kab, 4).tolist(), raj], ["rover", "raja"], L, shots, ramps=[[j0, 2.1, 6, 1.4], [k0, -2, 5, 1.1]], gates=[[end - 7, "फ़िनिश", "#1f6bff"], [52, "चाँद रेस", "#5b2fc4", "#ffe14a"]], earth=[math.pi + .30, .30], flash=[6.35], title=dict(text="चाँद रेस", start=.05, end=1.4),
        moods=dict(kabir=[[0, "determined"], [6.3, "happy"], [7.9, "shocked"], [18.8, "happy"]], raja=[[0, "laughing"], [16.2, "shocked"]]), cutins=[dict(who="kabir", mood="determined", start=4.7, end=5.75, side="right", y=.31), dict(who="kabir", mood="shocked", start=11.9, end=13.35, side="right", y=.30, pale=1), dict(who="raja", mood="shocked", start=16.7, end=17.9, side="left", y=.28)],
        music=[0, 23.2], sounds=[["swoosh", 0, .25], ["boing", 6.3, .7], ["whoosh", 6.35, .6], ["ding", 13.05, .4], ["boing", 16.2, .7], ["thud", 18.8, .8], ["boom", 18.82, .7], ["success", 20.0, .35], ["slide_whistle", 21.0, .3], ["crickets", 23.2, .18], ["rimshot", 25.0, .5]])


RACES = {"mountain": mountain, "samosa": samosa, "desert": desert, "snow": snow, "jungle": jungle, "moon": moon}


def plan(name, voice, width=1080, height=1920):
    """Everything the page needs to draw this race. `voice` says how long every line is and when the mouth is open (voices.py)."""

    return {**RACES[name](voice), "width": width, "height": height, "fps": FPS}
