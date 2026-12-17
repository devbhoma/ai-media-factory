"""Doodle stage: the near-empty pastel set of the line-comedy template, drawn in pencil (no image model).

Our own look for everyday sketch comedy: a flat pastel wall, a floor line drawn by hand, and one or two
line-art hints of the place (a window and a clock indoors; the sun or moon, clouds and far hills outside).
The jokes carry the video, so the stage stays quiet, and it costs nothing to draw.
"""

from __future__ import annotations

import math
import random
import zlib

from PIL import Image, ImageDraw

from app.schemas.script import StageBackground

PENCIL = (86, 78, 82)
_PASTELS = {
    "sage": (196, 212, 186), "green": (196, 214, 186), "mint": (200, 228, 210), "beige": (238, 226, 204),
    "sand": (236, 220, 190), "cream": (248, 240, 222), "grey": (220, 220, 216), "gray": (220, 220, 216),
    "blue": (196, 214, 232), "dusty": (204, 214, 226), "pink": (244, 210, 214), "peach": (246, 214, 194),
    "lavender": (222, 210, 236), "lilac": (222, 210, 236), "yellow": (246, 232, 180), "butter": (248, 236, 190),
    "teal": (190, 222, 220), "coral": (244, 196, 180),
}
_INDOOR = ("room", "class", "school", "office", "kitchen", "clinic", "hospital", "home", "house", "shop",
           "store", "library", "bedroom", "hall", "lab", "restaurant", "cafe", "studio", "bathroom", "temple")
_NIGHT = ("night", "midnight", "evening")


def _palette(look: dict | None, key: str) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """(wall, floor) from the video's palette words ("muted sage green and beige"), else a pick per place."""

    words = str((look or {}).get("palette") or "").lower().replace(",", " ").split()
    found = [_PASTELS[w] for w in words if w in _PASTELS]
    if len(found) >= 2:
        return found[0], found[-1]
    names = sorted(_PASTELS)
    h = zlib.crc32(key.encode())
    wall = found[0] if found else _PASTELS[names[h % len(names)]]
    return wall, _PASTELS[names[(h // 7) % len(names)]] if not found else _PASTELS["sand"]


def _wobbly(d: ImageDraw.ImageDraw, pts, rng: random.Random, width: int, fill=PENCIL, jitter: float = 3.0) -> None:
    """A hand-drawn line through the points: a little wobble on every segment."""

    out = []
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        steps = max(2, int(math.hypot(x1 - x0, y1 - y0) / 40))
        for i in range(steps):
            u = i / steps
            out.append((x0 + (x1 - x0) * u + rng.uniform(-jitter, jitter) * 0.4, y0 + (y1 - y0) * u + rng.uniform(-jitter, jitter)))
    out.append(pts[-1])
    d.line(out, fill=fill, width=width, joint="curve")


def _circle(d, cx, cy, r, rng, width, fill=None):
    pts = [(cx + math.cos(a / 18 * math.pi) * r * rng.uniform(0.97, 1.03), cy + math.sin(a / 18 * math.pi) * r * rng.uniform(0.97, 1.03))
           for a in range(37)]
    if fill:
        d.polygon(pts, fill=fill)
    d.line(pts, fill=PENCIL, width=width, joint="curve")


def doodle_stage(bg: StageBackground | None, width: int, height: int, look: dict | None = None) -> Image.Image:
    bg = bg or StageBackground(id="default", theme="park")
    theme = f"{bg.theme} {bg.description or ''}".lower()
    rng = random.Random(zlib.crc32(f"{bg.id}|{bg.theme}".encode()))
    wall, floor = _palette(look, bg.id)
    night = bg.time_of_day in {"night", "evening"} or any(w in theme for w in _NIGHT)
    if night:  # dusk blue, still pastel: a night set should not turn muddy grey
        wall = tuple(int(c * 0.55 + d * 0.45) for c, d in zip(wall, (92, 104, 156)))
        floor = tuple(int(c * 0.6 + d * 0.4) for c, d in zip(floor, (110, 112, 150)))
    indoor = any(w in theme for w in _INDOOR)
    img = Image.new("RGB", (width, height), wall)
    d = ImageDraw.Draw(img)
    lw = max(2, int(min(width, height) * 0.004))
    horizon = int(height * 0.7)
    d.rectangle((0, horizon, width, height), fill=floor)
    _wobbly(d, [(-10, horizon), (width * 0.5, horizon + rng.uniform(-4, 4)), (width + 10, horizon)], rng, lw + 1)
    if indoor:
        # A window with a cross bar, and a round clock: just enough to say "a room"
        wx, wy, ww, wh = width * rng.uniform(0.12, 0.2), height * 0.2, width * 0.3, height * 0.18
        sky = (226, 238, 246) if not night else (70, 82, 120)
        d.rectangle((wx, wy, wx + ww, wy + wh), fill=sky)
        for a, b in (((wx, wy), (wx + ww, wy)), ((wx + ww, wy), (wx + ww, wy + wh)), ((wx + ww, wy + wh), (wx, wy + wh)),
                     ((wx, wy + wh), (wx, wy)), ((wx + ww / 2, wy), (wx + ww / 2, wy + wh)), ((wx, wy + wh / 2), (wx + ww, wy + wh / 2))):
            _wobbly(d, [a, b], rng, lw)
        cx, cy, r = width * 0.75, height * 0.26, width * 0.07
        _circle(d, cx, cy, r, rng, lw, fill=(250, 248, 242))
        _wobbly(d, [(cx, cy), (cx, cy - r * 0.6)], rng, lw, jitter=1)
        _wobbly(d, [(cx, cy), (cx + r * 0.45, cy + r * 0.1)], rng, lw, jitter=1)
        # A skirting line along the floor
        _wobbly(d, [(-10, horizon - height * 0.025), (width + 10, horizon - height * 0.025)], rng, max(1, lw - 1))
    else:
        if night:
            _circle(d, width * 0.76, height * 0.16, width * 0.06, rng, lw, fill=(246, 240, 210))
            for _ in range(7):
                x, y, r = rng.uniform(0.05, 0.95) * width, rng.uniform(0.05, 0.45) * height, width * 0.008
                d.line([(x - r, y), (x + r, y)], fill=(240, 236, 220), width=lw)
                d.line([(x, y - r), (x, y + r)], fill=(240, 236, 220), width=lw)
        else:
            _circle(d, width * 0.78, height * 0.15, width * 0.07, rng, lw, fill=(250, 226, 150))
        for k in range(2):  # line-art clouds
            cx, cy = width * (0.2 + 0.45 * k + rng.uniform(-0.05, 0.05)), height * (0.12 + 0.1 * k)
            r = width * 0.045
            for dx, dr in ((-1.2, 0.8), (0, 1.1), (1.2, 0.85)):
                _circle(d, cx + dx * r, cy, r * dr, rng, lw, fill=(252, 250, 246) if not night else None)
        # Far hills, or the sea line on a beach
        if any(w in theme for w in ("beach", "sea", "ocean", "river", "lake")):
            for k in range(3):
                y = horizon - height * (0.06 - 0.02 * k)
                _wobbly(d, [(x * width / 8, y + (6 if x % 2 else -6)) for x in range(9)], rng, lw, fill=(110, 150, 190))
        else:
            pts = [(x * width / 6, horizon - height * (0.05 + 0.05 * abs(math.sin(x * 1.3 + rng.random())))) for x in range(7)]
            _wobbly(d, pts, rng, lw)
    # Paper grain: a faint noise so flat colour does not look digital
    grain = Image.effect_noise((max(1, width // 4), max(1, height // 4)), 18).resize((width, height)).convert("RGB")
    return Image.blend(img, grain, 0.04)
