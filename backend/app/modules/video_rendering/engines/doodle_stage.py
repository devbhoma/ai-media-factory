"""Doodle stage: the near-empty pastel set of the line-comedy template, drawn in pencil (no image model).

Our own look for everyday sketch comedy: a flat pastel wall, a floor line drawn by hand, and one or two
line-art hints of the place (a window and a clock indoors; the sun or moon, clouds and far hills outside).
The jokes carry the video, so the stage stays quiet, and it costs nothing to draw.
"""

from __future__ import annotations

import math
import random
import re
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
        pieces = furniture_for(bg)
        # A window with a cross bar, and a round clock: just enough to say "a room". Both sit below the top
        # of the frame, where the captions go.
        wx, wy, ww, wh = width * rng.uniform(0.12, 0.2), height * 0.3, width * 0.28, height * 0.15
        sky = (226, 238, 246) if not night else (70, 82, 120)
        if "chalkboard" in pieces:  # the board takes the wall instead of a window
            wx = -width
        d.rectangle((wx, wy, wx + ww, wy + wh), fill=sky)
        for a, b in (((wx, wy), (wx + ww, wy)), ((wx + ww, wy), (wx + ww, wy + wh)), ((wx + ww, wy + wh), (wx, wy + wh)),
                     ((wx, wy + wh), (wx, wy)), ((wx + ww / 2, wy), (wx + ww / 2, wy + wh)), ((wx, wy + wh / 2), (wx + ww, wy + wh / 2))):
            _wobbly(d, [a, b], rng, lw)
        cx, cy, r = width * 0.75, height * 0.36, width * 0.06
        _circle(d, cx, cy, r, rng, lw, fill=(250, 248, 242))
        _wobbly(d, [(cx, cy), (cx, cy - r * 0.6)], rng, lw, jitter=1)
        _wobbly(d, [(cx, cy), (cx + r * 0.45, cy + r * 0.1)], rng, lw, jitter=1)
        # A skirting line along the floor
        _wobbly(d, [(-10, horizon - height * 0.025), (width + 10, horizon - height * 0.025)], rng, max(1, lw - 1))
        draw_furniture(d, pieces, width, height, horizon, rng, lw, wall, night, bg.id)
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


# ---------------------------------------------------------------------------------------------- furniture
# What the place's own description lists (StageBackground.elements, or words in its description), drawn as
# pencil line art against the back wall, behind the characters. Rooms that list nothing get a few typical pieces.

_PIECE_WORDS: dict[str, tuple[str, ...]] = {
    "sofa": ("sofa", "couch", "सोफ़ा", "सोफा", "दीवान"),
    "lamp": ("lamp", "लैंप"),
    "plant": ("plant", "pot", "पौधा", "गमला"),
    "tv": ("tv", "television", "टीवी"),
    "shelf": ("shelf", "bookshelf", "books", "अलमारी", "किताब"),
    "table": ("table", "desk", "मेज", "मेज़", "टेबल"),
    "bed": ("bed", "बिस्तर", "पलंग"),
    "fridge": ("fridge", "refrigerator", "फ्रिज"),
    "stove": ("stove", "चूल्हा", "गैस"),
    "chalkboard": ("chalkboard", "blackboard", "board", "ब्लैकबोर्ड", "बोर्ड"),
}
_ROOM_DEFAULTS: dict[str, tuple[str, ...]] = {
    "kitchen": ("fridge", "stove", "plant"),
    "classroom": ("chalkboard", "table"),
    "school": ("chalkboard", "table"),
    "office": ("table", "shelf", "plant"),
    "library": ("shelf", "table", "lamp"),
    "bedroom": ("bed", "lamp"),
    "clinic": ("shelf", "table", "plant"),
}
_HOME = ("sofa", "lamp", "plant")
# Big pieces take a slot along the wall; small ones stand in the gaps.
_BIG = ("sofa", "bed", "chalkboard", "shelf", "fridge", "stove", "tv", "table")
_SLOTS = (0.30, 0.68)
_TALL = ("shelf", "fridge")
_SMALL_SLOTS = (0.06, 0.94, 0.49)


def furniture_for(bg: StageBackground) -> list[str]:
    """The pieces this place should show, in the order they claim space."""
    text = " ".join([*(bg.elements or []), bg.description or "", bg.prompt or ""]).lower()
    found = [piece for piece, words in _PIECE_WORDS.items()
             if any((w in text) if not w.isascii() else re.search(rf"\b{re.escape(w)}s?\b", text) for w in words)]
    if not found:
        theme = f"{bg.theme} {bg.description or ''}".lower()
        found = list(next((pieces for room, pieces in _ROOM_DEFAULTS.items() if room in theme), _HOME))
    if "chalkboard" in found and "table" not in found:
        found.append("table")
    return found[:5]


def _tint(base: tuple[int, int, int], target: tuple[int, int, int], k: float) -> tuple[int, int, int]:
    return tuple(int(b * (1 - k) + t * k) for b, t in zip(base, target))  # type: ignore[return-value]


def _box(d, x0, y0, x1, y1, rng, lw, fill):
    d.rectangle((x0, y0, x1, y1), fill=fill)
    _wobbly(d, [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)], rng, lw, jitter=1.5)


_FABRICS = ((196, 120, 110), (110, 150, 170), (150, 170, 120))


def fabric_for(place_id: str) -> tuple[int, int, int]:
    """The upholstery colour of a place: its sofa and any armchair someone sits in share it."""
    return _FABRICS[zlib.crc32(place_id.encode()) % len(_FABRICS)]


def draw_furniture(d, pieces: list[str], width: int, height: int, horizon: int, rng: random.Random, lw: int,
                   wall: tuple[int, int, int], night: bool, place_id: str = "") -> None:
    accent = _tint(wall, fabric_for(place_id), 0.45)
    wood = _tint(wall, (170, 120, 80), 0.55)
    light = _tint(wall, (255, 255, 255), 0.55)
    # Tall pieces stand on the right, clear of the window on the left.
    big = sorted([p for p in pieces if p in _BIG][:len(_SLOTS)], key=lambda p: p in _TALL)
    small = [p for p in pieces if p not in _BIG][:len(_SMALL_SLOTS)]
    u = width * 0.0145  # furniture scale: the stage width, sized to sit beside the cast
    hh = height * 1.45
    floor = horizon - height * 0.004
    for piece, sx in zip(big, _SLOTS):
        x = width * sx
        if piece == "sofa":
            w, h = u * 30, hh * 0.095
            _box(d, x - w / 2, floor - h, x + w / 2, floor - h * 0.15, rng, lw, accent)            # back and seat
            _box(d, x - w / 2 - u * 2.2, floor - h * 0.6, x - w / 2 + u * 1.2, floor - h * 0.1, rng, lw, _tint(accent, (0, 0, 0), 0.08))
            _box(d, x + w / 2 - u * 1.2, floor - h * 0.6, x + w / 2 + u * 2.2, floor - h * 0.1, rng, lw, _tint(accent, (0, 0, 0), 0.08))
            _wobbly(d, [(x - w / 2 + u, floor - h * 0.45), (x + w / 2 - u, floor - h * 0.45)], rng, max(1, lw - 1), jitter=1)
            _wobbly(d, [(x, floor - h * 0.45), (x, floor - h * 0.15)], rng, max(1, lw - 1), jitter=1)
            for lx in (x - w / 2 + u, x + w / 2 - u):
                _wobbly(d, [(lx, floor - h * 0.15), (lx, floor)], rng, lw, jitter=0.5)
        elif piece == "bed":
            w, h = u * 26, hh * 0.07
            _box(d, x - w / 2, floor - h, x + w / 2, floor - h * 0.2, rng, lw, light)
            _box(d, x - w / 2 - u, floor - h * 1.9, x - w / 2 + u * 1.5, floor, rng, lw, wood)
            _box(d, x - w / 2 + u * 3, floor - h * 1.25, x - w / 2 + u * 10, floor - h * 0.9, rng, lw, (250, 248, 242))
            _box(d, x - w / 2 + u * 9, floor - h * 1.05, x + w / 2, floor - h * 0.55, rng, lw, accent)
        elif piece == "chalkboard":
            w, h = u * 36, hh * 0.12
            _box(d, x - w / 2, horizon - hh * 0.27, x + w / 2, horizon - hh * 0.27 + h, rng, lw, (70, 96, 84))
            for k in range(3):
                y = horizon - hh * 0.25 + k * h * 0.22
                _wobbly(d, [(x - w * 0.38, y), (x - w * 0.38 + w * rng.uniform(0.3, 0.6), y)], rng, max(1, lw - 1),
                        fill=(236, 236, 226), jitter=1)
        elif piece == "shelf":
            w, h = u * 17, hh * 0.2
            _box(d, x - w / 2, floor - h, x + w / 2, floor, rng, lw, wood)
            for k in range(1, 4):
                y = floor - h + k * h / 4
                _wobbly(d, [(x - w / 2, y), (x + w / 2, y)], rng, max(1, lw - 1), jitter=1)
                bx = x - w / 2 + u
                while bx < x + w / 2 - u * 2:
                    bw = u * rng.uniform(1.2, 2.2)
                    d.rectangle((bx, y - h / 4 * rng.uniform(0.55, 0.85), bx + bw, y - 1),
                                fill=_tint(accent, (rng.randint(60, 240), rng.randint(60, 200), rng.randint(60, 200)), 0.35))
                    bx += bw + u * 0.4
        elif piece == "fridge":
            w, h = u * 13, hh * 0.2
            _box(d, x - w / 2, floor - h, x + w / 2, floor, rng, lw, light)
            _wobbly(d, [(x - w / 2, floor - h * 0.62), (x + w / 2, floor - h * 0.62)], rng, lw, jitter=1)
            _wobbly(d, [(x + w * 0.3, floor - h * 0.9), (x + w * 0.3, floor - h * 0.72)], rng, lw, jitter=0.5)
        elif piece == "stove":
            w, h = u * 20, hh * 0.075
            _box(d, x - w / 2, floor - h, x + w / 2, floor, rng, lw, light)
            for k in (-1, 1):
                _circle(d, x + k * w * 0.22, floor - h * 1.02, u * 2.2, rng, max(1, lw - 1))
        elif piece == "tv":
            w, h = u * 20, hh * 0.045
            _box(d, x - w / 2, floor - h, x + w / 2, floor, rng, lw, wood)
            _box(d, x - w * 0.42, floor - h - hh * 0.085, x + w * 0.42, floor - h - hh * 0.008, rng, lw,
                 (60, 66, 80) if not night else (120, 160, 200))
        elif piece == "table":
            w, h = u * 22, hh * 0.055
            _box(d, x - w / 2, floor - h, x + w / 2, floor - h + hh * 0.012, rng, lw, wood)
            for lx in (x - w / 2 + u, x + w / 2 - u):
                _wobbly(d, [(lx, floor - h + hh * 0.012), (lx, floor)], rng, lw, jitter=0.5)
    for piece, sx in zip(small, _SMALL_SLOTS):
        x = width * sx
        if piece == "lamp":
            h = hh * 0.17
            _wobbly(d, [(x, floor), (x, floor - h)], rng, lw, jitter=0.5)
            _wobbly(d, [(x - u * 2.2, floor), (x + u * 2.2, floor)], rng, lw, jitter=0.5)
            shade = [(x - u * 3.2, floor - h), (x + u * 3.2, floor - h), (x + u * 2, floor - h - hh * 0.04),
                     (x - u * 2, floor - h - hh * 0.04)]
            d.polygon(shade, fill=(250, 236, 190) if night else _tint(wall, (250, 240, 210), 0.7))
            _wobbly(d, shade + [shade[0]], rng, lw, jitter=1)
        elif piece == "plant":
            pot = [(x - u * 2.6, floor - hh * 0.04), (x + u * 2.6, floor - hh * 0.04), (x + u * 2, floor), (x - u * 2, floor)]
            d.polygon(pot, fill=_tint(wall, (196, 120, 90), 0.55))
            _wobbly(d, pot + [pot[0]], rng, lw, jitter=1)
            leaf = _tint(wall, (110, 160, 110), 0.6)
            for k in range(5):
                a = math.pi * (0.2 + 0.15 * k)
                tip = (x + math.cos(a) * u * 5 * (-1 if k % 2 else 1), floor - hh * 0.04 - math.sin(a) * u * 7)
                d.polygon([(x, floor - hh * 0.04), tip, (tip[0] + u, tip[1] + u)], fill=leaf)
                _wobbly(d, [(x, floor - hh * 0.04), tip], rng, max(1, lw - 1), jitter=1)
