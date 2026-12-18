"""Full 2D & Cartoon Articulated Animation Engine.

Renders original topic-matched living environments (with continuous weather,
clouds, foliage, water, lights, and contextual furniture/elements), articulated
multi-joint 2D characters across humans, animals, and costumes (walking,
hopping, running, sitting, examining, writing, handing over props, kneeling,
gesturing, interacting, blinking, and audio-driven lip synchronization),
story-grounded props, dynamic cameras, and natural transitions into FFmpeg.
"""

from __future__ import annotations

import math
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from app.modules.video_rendering.encoder import h264_args
from app.modules.video_rendering.engines.cutout import draw_sprite_actor, draw_sprite_rider
from app.modules.image_generation.service import cover, load_font
from app.modules.video_rendering.engines.entities_2d import (
    draw_entities_behind,
    draw_entities_front,
    is_entity_prop,
    rider_ids,
)
from app.modules.video_rendering.acting import Acting, act
from app.modules.video_rendering.entrances import movement_at
from app.modules.video_rendering.lipsync import LipFrame, analyze_wav_lipsync, speech_lipsync
from app.modules.video_rendering.overlays import apply_overlays
from app.modules.video_types.presets import RenderConfig
from app.modules.video_types.semantics import ANIMAL_RIGS, color_to_rgb
from app.schemas.script import ActorBeat, CameraKeyframes, CharacterSpec, PropBeat, Scene, StageBackground


def camera_view(stage: Image.Image, box: tuple[int, int, int, int], size: tuple[int, int]) -> Image.Image:
    """The camera's view of the stage, scaled to the frame size: one of the costliest steps of every frame.

    OpenCV scales about twice as fast as Pillow with the same result; Pillow stays the fallback."""

    left, top, right, bottom = box
    if (right - left, bottom - top) == size:
        return stage.crop(box)
    try:
        import cv2
        import numpy as np
    except ImportError:
        resample = Image.Resampling.BICUBIC if right - left < size[0] else Image.Resampling.BILINEAR
        return stage.resize(size, resample, box=box)
    view = np.asarray(stage)[top:bottom, left:right]
    shrink = right - left > size[0]
    return Image.fromarray(cv2.resize(view, size, interpolation=cv2.INTER_AREA if shrink else cv2.INTER_CUBIC))


def _ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 0.5 - 0.5 * math.cos(math.pi * t)


def _shade(rgb: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return tuple(max(0, min(255, int(c * factor))) for c in rgb)  # type: ignore[return-value]


def _sky_gradient(theme: str, time_of_day: str) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    if theme in {"space", "space_station"}:
        return (8, 12, 32), (28, 22, 64)
    if theme in {"ocean", "underwater"}:
        return (10, 64, 112), (24, 138, 176)
    if theme in {"laboratory", "lab"}:
        return (26, 36, 52), (48, 66, 90)
    if theme == "forest_clinic":
        return ((126, 86, 52), (168, 120, 76)) if time_of_day != "night" else ((64, 46, 30), (92, 66, 44))
    if theme in {"clinic", "hospital"}:
        return ((228, 244, 242), (196, 226, 222)) if time_of_day != "night" else ((84, 108, 114), (62, 82, 88))
    if theme in {"modern_room", "room", "classroom", "office", "cafe", "stage", "kitchen", "library"}:
        indoor = {
            "modern_room": ((228, 220, 208), (194, 182, 168)),
            "room": ((228, 220, 208), (194, 182, 168)),
            "classroom": ((222, 234, 224), (190, 208, 194)),
            "office": ((214, 224, 236), (178, 194, 212)),
            "cafe": ((236, 212, 182), (198, 160, 124)),
            "kitchen": ((244, 236, 220), (218, 204, 184)),
            "library": ((214, 192, 164), (174, 146, 114)),
            "stage": ((26, 20, 46), (62, 38, 92)),
        }
        top, bot = indoor.get(theme, ((224, 216, 204), (192, 180, 166)))
        if time_of_day == "night":
            return _shade(top, 0.45), _shade(bot, 0.48)
        return top, bot

    if time_of_day == "night" or theme == "city_night":
        return (14, 20, 44), (38, 52, 94)
    if time_of_day == "sunset":
        return (72, 54, 112), (244, 146, 98)
    if time_of_day == "morning":
        return (116, 178, 232), (244, 222, 196)
    if theme == "desert":
        return (98, 172, 230), (246, 214, 164)
    return (88, 164, 232), (190, 226, 248)


def _draw_potted_plant(draw: ImageDraw.ImageDraw, x: int, floor_y: int, scale: float = 1.0) -> None:
    pw, ph = int(42 * scale), int(56 * scale)
    ink = (36, 28, 22)
    # Leaf fronds
    for dx, dy, rx, ry in ((-26, -68, 22, 38), (24, -64, 22, 36), (0, -86, 24, 44)):
        draw.ellipse(
            (x + int(dx * scale) - int(rx * scale), floor_y - ph + int(dy * scale) - int(ry * scale),
             x + int(dx * scale) + int(rx * scale), floor_y - ph + int(dy * scale) + int(ry * scale)),
            fill=(58, 148, 76), outline=(28, 78, 42), width=3,
        )
    # Terracotta pot
    draw.polygon(
        [(x - pw, floor_y - ph), (x + pw, floor_y - ph), (x + int(pw * 0.72), floor_y), (x - int(pw * 0.72), floor_y)],
        fill=(196, 108, 68), outline=ink,
    )
    draw.rounded_rectangle((x - pw - 6, floor_y - ph - 12, x + pw + 6, floor_y - ph + 6), radius=5, fill=(214, 124, 82), outline=ink, width=3)


def _draw_medical_shelf(draw: ImageDraw.ImageDraw, x1: int, y1: int, x2: int, y2: int) -> None:
    ink = (54, 38, 26)
    draw.rounded_rectangle((x1, y1, x2, y2), radius=12, fill=(144, 102, 64), outline=ink, width=5)
    rows = 3
    row_h = (y2 - y1) // rows
    jar_colors = ((56, 189, 248), (248, 113, 113), (74, 222, 128), (250, 204, 21), (192, 132, 252))
    for r in range(rows):
        sy = y1 + (r + 1) * row_h - 8
        draw.rectangle((x1 + 8, sy, x2 - 8, sy + 8), fill=(104, 68, 38))
        # Colorful medicine bottles & jars on shelf
        step = max(32, (x2 - x1 - 36) // 4)
        for bi in range(4):
            bx = x1 + 22 + bi * step
            bh = 34 + ((r + bi) % 2) * 12
            col = jar_colors[(r * 3 + bi) % len(jar_colors)]
            draw.rounded_rectangle((bx, sy - bh, bx + 24, sy), radius=5, fill=col, outline=ink, width=2)
            draw.rectangle((bx + 5, sy - bh - 7, bx + 19, sy - bh), fill=(245, 245, 245), outline=ink, width=2)


def _draw_medical_cross(draw: ImageDraw.ImageDraw, cx: int, cy: int, size: int, color: tuple[int, int, int] = (22, 163, 74)) -> None:
    ink = (30, 41, 59)
    draw.ellipse((cx - size, cy - size, cx + size, cy + size), fill=(252, 252, 250), outline=color, width=5)
    arm = int(size * 0.56)
    thick = int(size * 0.20)
    draw.rectangle((cx - thick, cy - arm, cx + thick, cy + arm), fill=color)
    draw.rectangle((cx - arm, cy - thick, cx + arm, cy + thick), fill=color)
    draw.ellipse((cx - size, cy - size, cx + size, cy + size), outline=ink, width=2)


def build_stage_background(
    width: int,
    height: int,
    bg: StageBackground | None,
    custom_image: Path | None = None,
) -> Image.Image:
    """Create a 1.35x panoramic original 2D environment canvas matched to the story's setting & elements."""
    sw, sh = int(width * 1.35), int(height * 1.35)
    if custom_image and custom_image.is_file():
        return cover(Image.open(custom_image), (sw, sh))

    theme = bg.theme if bg else "modern_room"
    tod = bg.time_of_day if bg else "day"
    elements = {e.lower() for e in (bg.elements if bg else [])}
    img = Image.new("RGB", (sw, sh), (118, 156, 194))
    draw = ImageDraw.Draw(img)

    top_c, bot_c = _sky_gradient(theme, tod)
    for y in range(0, sh, 4):
        ratio = y / max(sh - 1, 1)
        col = tuple(int(top_c[i] + (bot_c[i] - top_c[i]) * ratio) for i in range(3))
        draw.rectangle((0, y, sw, y + 4), fill=col)

    horizon = int(sh * 0.72)

    if theme == "forest_clinic":
        # Cozy animal clinic inside a giant warm tree trunk!
        # Subtle curved wood-bark interior grain stripes
        for gx in range(40, sw, 85):
            draw.line([(gx, 0), (gx + int(math.sin(gx * 0.02) * 18), horizon)], fill=(116, 76, 44), width=4)
        # Arched timber beams framing the cozy tree-trunk room
        draw.pieslice((-int(sw * 0.12), -int(sh * 0.15), int(sw * 0.24), int(sh * 0.78)), 270, 90, fill=(96, 62, 34), outline=(54, 34, 18), width=5)
        draw.pieslice((int(sw * 0.76), -int(sh * 0.15), int(sw * 1.12), int(sh * 0.78)), 90, 270, fill=(96, 62, 34), outline=(54, 34, 18), width=5)
        # Warm wooden plank floor
        draw.rectangle((0, horizon, sw, sh), fill=(166, 118, 72))
        for py in range(horizon + 32, sh, 48):
            draw.line([(0, py), (sw, py)], fill=(132, 88, 50), width=3)
        draw.line([(0, horizon), (sw, horizon)], fill=(86, 54, 28), width=6)
        # Arched forest window overlooking sunny green jungle
        wx1, wy1, wx2, wy2 = int(sw * 0.14), int(sh * 0.24), int(sw * 0.42), int(sh * 0.52)
        draw.rounded_rectangle((wx1, wy1, wx2, wy2), radius=48, fill=(138, 206, 244), outline=(88, 54, 28), width=12)
        draw.ellipse((wx1 + 12, wy2 - 110, wx1 + 160, wy2 + 30), fill=(68, 152, 74))
        draw.ellipse((wx2 - 170, wy2 - 130, wx2 - 12, wy2 + 24), fill=(52, 132, 62))
        draw.line([((wx1 + wx2) // 2, wy1 + 8), ((wx1 + wx2) // 2, wy2 - 8)], fill=(88, 54, 28), width=8)
        draw.line([(wx1 + 8, (wy1 + wy2) // 2), (wx2 - 8, (wy1 + wy2) // 2)], fill=(88, 54, 28), width=8)
        # Medical cross clinic emblem centered high on tree wall
        _draw_medical_cross(draw, int(sw * 0.50), int(sh * 0.20), int(sw * 0.048), color=(22, 163, 74))
        # Wooden medical cabinet & colorful medicine bottles on right
        _draw_medical_shelf(draw, int(sw * 0.62), int(sh * 0.28), int(sw * 0.87), int(sh * 0.56))
        # Warm hanging lantern glow
        draw.line([(int(sw * 0.50), 0), (int(sw * 0.50), int(sh * 0.09))], fill=(62, 42, 24), width=5)
        draw.ellipse((int(sw * 0.46), int(sh * 0.08), int(sw * 0.54), int(sh * 0.14)), fill=(254, 232, 138), outline=(146, 98, 38), width=4)
        # Potted plant in corner
        _draw_potted_plant(draw, int(sw * 0.84), horizon + 36, scale=1.25)

    elif theme in {"clinic", "hospital"}:
        # Bright modern warm clinic interior
        draw.rectangle((0, int(sh * 0.58), sw, horizon), fill=(176, 214, 212))
        draw.rectangle((0, horizon, sw, sh), fill=(214, 224, 228))
        for tx in range(0, sw, 110):
            draw.line([(tx, horizon), (tx, sh)], fill=(192, 204, 210), width=2)
        draw.line([(0, horizon), (sw, horizon)], fill=(124, 152, 158), width=5)
        # Clinic window
        draw.rounded_rectangle((int(sw * 0.10), int(sh * 0.24), int(sw * 0.36), int(sh * 0.50)), radius=14, fill=(158, 214, 246), outline=(248, 250, 252), width=10)
        # Medical cross badge
        _draw_medical_cross(draw, int(sw * 0.50), int(sh * 0.22), int(sw * 0.048), color=(220, 38, 38))
        # Medicine shelf
        _draw_medical_shelf(draw, int(sw * 0.62), int(sh * 0.26), int(sw * 0.88), int(sh * 0.54))
        _draw_potted_plant(draw, int(sw * 0.16), horizon + 30, scale=1.15)

    elif theme in {"forest", "park", "garden"}:
        draw.ellipse((-sw * 0.2, int(sh * 0.56), sw * 0.75, int(sh * 0.92)), fill=(74, 128, 86))
        draw.ellipse((sw * 0.32, int(sh * 0.54), sw * 1.25, int(sh * 0.94)), fill=(58, 112, 72))
        draw.rectangle((0, horizon, sw, sh), fill=(86, 152, 74))
        draw.polygon(
            [(int(sw * 0.38), sh), (int(sw * 0.62), sh), (int(sw * 0.54), horizon), (int(sw * 0.46), horizon)],
            fill=(196, 168, 126),
        )
        for tx in (0.14, 0.30, 0.74, 0.89):
            x = int(sw * tx)
            tw = int(sw * 0.032)
            draw.rectangle((x - tw // 2, int(sh * 0.46), x + tw // 2, int(sh * 0.75)), fill=(102, 68, 44), outline=(44, 28, 18), width=3)
        if theme in {"park", "garden"}:
            # Colorful park flowers & wooden bench
            bx = int(sw * 0.64)
            draw.rounded_rectangle((bx, horizon - 26, bx + int(sw * 0.18), horizon - 8), radius=6, fill=(154, 102, 58), outline=(58, 36, 20), width=3)
            draw.rectangle((bx + 14, horizon - 8, bx + 26, horizon + 26), fill=(72, 46, 26))
            draw.rectangle((bx + int(sw * 0.18) - 26, horizon - 8, bx + int(sw * 0.18) - 14, horizon + 26), fill=(72, 46, 26))
            for fx, col in ((0.18, (244, 114, 182)), (0.26, (250, 204, 21)), (0.80, (248, 113, 113))):
                draw.ellipse((int(sw * fx) - 10, horizon + 24, int(sw * fx) + 10, horizon + 44), fill=col)

    elif theme == "river":
        draw.ellipse((-sw * 0.15, int(sh * 0.54), sw * 0.85, int(sh * 0.90)), fill=(78, 140, 82))
        draw.rectangle((0, horizon, sw, sh), fill=(86, 152, 74))
        draw.polygon([(0, int(sh * 0.78)), (sw, int(sh * 0.74)), (sw, int(sh * 0.92)), (0, sh)], fill=(56, 158, 218))

    elif theme == "beach":
        draw.rectangle((0, int(sh * 0.58), sw, horizon), fill=(42, 148, 208))
        draw.rectangle((0, horizon, sw, sh), fill=(242, 210, 146))

    elif theme in {"city_street", "city_night", "market"}:
        b_colors = [(52, 64, 92), (68, 82, 114), (44, 54, 78), (78, 92, 124)]
        if tod == "day" and theme != "city_night":
            b_colors = [(142, 162, 188), (126, 148, 176), (168, 182, 198), (112, 134, 162)]
        for i in range(9):
            bx = int(i * sw / 8.5)
            bw = int(sw / 7.8)
            bh = int(sh * (0.26 + ((i * 7) % 4) * 0.09))
            col = b_colors[i % len(b_colors)]
            draw.rectangle((bx, horizon - bh, bx + bw - 8, horizon), fill=col, outline=_shade(col, 0.65), width=3)
            win_col = (254, 232, 148) if (tod == "night" or theme == "city_night") else (218, 236, 248)
            for wy in range(horizon - bh + 24, horizon - 28, 46):
                for wx in range(bx + 18, bx + bw - 26, 36):
                    if (wx + wy + i) % 3 != 0:
                        draw.rectangle((wx, wy, wx + 18, wy + 26), fill=win_col)
        draw.rectangle((0, horizon, sw, int(sh * 0.84)), fill=(168, 172, 180))
        draw.rectangle((0, int(sh * 0.84), sw, sh), fill=(62, 66, 74))
        for dx in range(20, sw, 140):
            draw.rectangle((dx, int(sh * 0.91), dx + 74, int(sh * 0.925)), fill=(242, 206, 74))

    elif theme == "classroom":
        draw.rectangle((0, int(sh * 0.64), sw, horizon), fill=(196, 164, 124))
        draw.rectangle((0, horizon, sw, sh), fill=(154, 114, 76))
        draw.rounded_rectangle((int(sw * 0.18), int(sh * 0.24), int(sw * 0.82), int(sh * 0.56)), radius=14, fill=(32, 74, 54), outline=(126, 84, 48), width=12)
        draw.rectangle((int(sw * 0.04), int(sh * 0.24), int(sw * 0.14), int(sh * 0.54)), fill=(168, 218, 248), outline=(245, 245, 245), width=6)

    elif theme in {"office", "modern_room", "room", "library", "kitchen"}:
        draw.rectangle((0, horizon - 14, sw, horizon), fill=(240, 236, 228))
        draw.rectangle((0, horizon, sw, sh), fill=(162, 124, 88))
        win_sky = (32, 46, 86) if tod == "night" else (146, 204, 246)
        draw.rectangle((int(sw * 0.56), int(sh * 0.22), int(sw * 0.88), int(sh * 0.54)), fill=win_sky, outline=(248, 246, 240), width=10)
        draw.line([(int(sw * 0.72), int(sh * 0.22)), (int(sw * 0.72), int(sh * 0.54))], fill=(248, 246, 240), width=6)
        draw.line([(int(sw * 0.56), int(sh * 0.38)), (int(sw * 0.88), int(sh * 0.38))], fill=(248, 246, 240), width=6)
        draw.rounded_rectangle((int(sw * 0.10), int(sh * 0.28), int(sw * 0.34), int(sh * 0.71)), radius=10, fill=(122, 86, 56), outline=(66, 44, 26), width=5)
        for sy in (0.37, 0.48, 0.59):
            y = int(sh * sy)
            draw.line([(int(sw * 0.11), y), (int(sw * 0.33), y)], fill=(84, 56, 34), width=6)
            for bi, bcol in enumerate(((220, 74, 62), (56, 136, 214), (238, 184, 64), (72, 168, 114))):
                bx = int(sw * 0.125) + bi * int(sw * 0.045)
                draw.rectangle((bx, y - 52, bx + int(sw * 0.032), y - 4), fill=bcol)

    elif theme == "cafe":
        draw.rectangle((0, horizon, sw, sh), fill=(128, 88, 60))
        draw.rectangle((int(sw * 0.08), int(sh * 0.22), int(sw * 0.52), int(sh * 0.54)), fill=(252, 194, 132), outline=(86, 54, 34), width=10)
        draw.rounded_rectangle((int(sw * 0.56), int(sh * 0.58), int(sw * 0.94), int(sh * 0.76)), radius=12, fill=(112, 72, 46), outline=(58, 36, 22), width=5)
        for lx in (0.28, 0.72):
            x = int(sw * lx)
            draw.line([(x, 0), (x, int(sh * 0.18))], fill=(46, 36, 32), width=5)
            draw.polygon([(x - 42, int(sh * 0.23)), (x + 42, int(sh * 0.23)), (x + 18, int(sh * 0.17)), (x - 18, int(sh * 0.17))], fill=(238, 178, 68), outline=(54, 38, 22))

    elif theme in {"laboratory", "lab"}:
        for gx in range(0, sw, 90):
            draw.line([(gx, 0), (gx, horizon)], fill=(38, 52, 74), width=2)
        draw.rectangle((0, horizon, sw, sh), fill=(58, 72, 92))
        draw.rounded_rectangle((int(sw * 0.12), int(sh * 0.26), int(sw * 0.44), int(sh * 0.48)), radius=14, fill=(16, 48, 76), outline=(56, 189, 248), width=5)
        draw.rounded_rectangle((int(sw * 0.58), int(sh * 0.28), int(sw * 0.88), int(sh * 0.48)), radius=14, fill=(22, 42, 68), outline=(52, 211, 153), width=5)

    elif theme in {"space_station", "space"}:
        px, py, pr = int(sw * 0.74), int(sh * 0.30), int(sw * 0.11)
        draw.ellipse((px - pr, py - pr, px + pr, py + pr), fill=(112, 94, 188), outline=(168, 152, 232), width=4)
        draw.arc((px - int(pr * 1.65), py - int(pr * 0.36), px + int(pr * 1.65), py + int(pr * 0.36)), 350, 195, fill=(238, 206, 146), width=8)
        draw.rectangle((0, horizon, sw, sh), fill=(44, 52, 70))
        draw.line([(0, horizon), (sw, horizon)], fill=(96, 196, 246), width=6)

    elif theme in {"underwater", "ocean"}:
        draw.ellipse((-sw * 0.1, int(sh * 0.68), sw * 1.1, int(sh * 1.05)), fill=(198, 176, 128))
        for cx, col in ((0.16, (232, 98, 112)), (0.82, (242, 146, 86)), (0.28, (186, 98, 174))):
            x = int(sw * cx)
            draw.ellipse((x - 56, int(sh * 0.64), x + 56, int(sh * 0.78)), fill=col)

    elif theme == "village":
        draw.ellipse((-sw * 0.15, int(sh * 0.56), sw * 0.85, int(sh * 0.92)), fill=(104, 146, 84))
        draw.rectangle((0, horizon, sw, sh), fill=(114, 162, 78))
        for cx in (0.18, 0.72):
            x = int(sw * cx)
            draw.rectangle((x - 86, int(sh * 0.58), x + 86, int(sh * 0.73)), fill=(236, 218, 186), outline=(88, 62, 42), width=4)
            draw.polygon([(x - 104, int(sh * 0.59)), (x, int(sh * 0.48)), (x + 104, int(sh * 0.59))], fill=(184, 78, 56), outline=(74, 34, 24))
            draw.rectangle((x - 24, int(sh * 0.63), x + 24, int(sh * 0.73)), fill=(118, 76, 48))

    elif theme == "desert":
        draw.ellipse((-sw * 0.2, int(sh * 0.56), sw * 0.75, int(sh * 0.92)), fill=(234, 184, 108))
        draw.ellipse((sw * 0.30, int(sh * 0.58), sw * 1.25, int(sh * 0.96)), fill=(216, 160, 84))
        draw.rectangle((0, horizon, sw, sh), fill=(228, 178, 102))

    elif theme == "mountain_valley":
        for pts, col in (
            ([(0, horizon), (int(sw * 0.28), int(sh * 0.34)), (int(sw * 0.56), horizon)], (92, 114, 142)),
            ([(int(sw * 0.36), horizon), (int(sw * 0.70), int(sh * 0.28)), (sw, horizon)], (74, 96, 126)),
        ):
            draw.polygon(pts, fill=col)
            peak = pts[1]
            draw.polygon([peak, (peak[0] - 64, peak[1] + 92), (peak[0] + 64, peak[1] + 92)], fill=(240, 246, 252))
        draw.rectangle((0, horizon, sw, sh), fill=(104, 152, 92))

    elif theme == "stage":
        draw.polygon([(int(sw * 0.25), 0), (int(sw * 0.08), horizon), (int(sw * 0.46), horizon)], fill=(78, 58, 122))
        draw.polygon([(int(sw * 0.75), 0), (int(sw * 0.54), horizon), (int(sw * 0.92), horizon)], fill=(78, 58, 122))
        draw.rectangle((0, horizon, sw, sh), fill=(118, 76, 48))

    elif theme == "cliff_climb":
        left_poly = [(0, int(sh * 0.66)), (int(sw * 0.34), int(sh * 0.66)), (int(sw * 0.32), sh), (0, sh)]
        draw.polygon(left_poly, fill=(58, 66, 78), outline=(22, 26, 34))
        right_poly = [(int(sw * 0.68), int(sh * 0.24)), (sw, int(sh * 0.24)), (sw, sh), (int(sw * 0.64), sh)]
        draw.polygon(right_poly, fill=(46, 54, 68), outline=(18, 22, 30))

    elif theme in {"swamp", "race_track", "road", "stadium", "harbor", "airport"}:
        _draw_travel_environment(draw, sw, sh, horizon, theme, tod, elements)

    else:
        draw.ellipse((-sw * 0.15, int(sh * 0.62), sw * 1.15, int(sh * 1.0)), fill=(94, 158, 78))
        draw.rectangle((0, horizon, sw, sh), fill=(86, 148, 72))

    # Honor explicit requested elements (e.g. plant on rooms that didn't draw one)
    if "plant" in elements and theme not in {"forest_clinic", "clinic", "hospital", "forest", "park", "garden"}:
        _draw_potted_plant(draw, int(sw * 0.86), horizon + 30, scale=1.1)

    return img


def _draw_travel_environment(
    draw: ImageDraw.ImageDraw, sw: int, sh: int, horizon: int, theme: str, tod: str, elements: set[str]
) -> None:
    """Outdoor places stories travel through: swamps, race tracks, roads, stadiums, harbors, airports."""
    night = tod == "night"
    dim = 0.55 if night else 1.0

    def c(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
        return _shade(rgb, dim) if night else rgb

    ink = (24, 26, 32)
    if theme == "swamp":
        draw.ellipse((-sw * 0.2, int(sh * 0.58), sw * 0.7, int(sh * 0.86)), fill=c((62, 84, 58)))
        draw.ellipse((sw * 0.35, int(sh * 0.60), sw * 1.2, int(sh * 0.88)), fill=c((52, 74, 50)))
        draw.rectangle((0, horizon, sw, sh), fill=c((84, 78, 52)))
        mud = (34, 28, 22) if any("black" in e for e in elements) else (70, 50, 32)
        for px, py, pw in ((0.18, 0.82, 0.22), (0.62, 0.90, 0.30), (0.88, 0.78, 0.16), (0.40, 0.76, 0.14)):
            cx, cy, w = int(sw * px), int(sh * py), int(sw * pw)
            draw.ellipse((cx - w, cy - w // 5, cx + w, cy + w // 5), fill=c(mud), outline=c((46, 38, 26)), width=4)
            draw.ellipse((cx - w // 3, cy - w // 14, cx, cy), fill=c(_shade(mud, 1.6)))
        for tx in (0.08, 0.30, 0.76, 0.94):
            x = int(sw * tx)
            top = int(sh * (0.40 + (tx * 10 % 3) * 0.04))
            draw.line([(x, horizon + 10), (x + 6, top)], fill=c((58, 46, 36)), width=max(8, sw // 120))
            for k, (dx, dy) in enumerate(((-60, -40), (55, -30), (-35, -80), (40, -95))):
                by = top + 40 + k * 22
                draw.line([(x + 4, by), (x + dx, by + dy)], fill=c((58, 46, 36)), width=max(4, sw // 260))
        for rx in range(20, sw, 70):
            ry = horizon + 20 + (rx * 7) % 40
            draw.line([(rx, ry), (rx - 8, ry - 46)], fill=c((96, 118, 60)), width=4)
            draw.line([(rx + 10, ry), (rx + 14, ry - 38)], fill=c((110, 132, 66)), width=4)
        if any(w in e for e in elements for w in ("scrap", "iron", "metal", "debris", "rust")):
            for sx in (0.12, 0.47, 0.70, 0.93):
                x, y = int(sw * sx), horizon + int(sh * 0.05)
                draw.polygon([(x - 26, y), (x + 4, y - 90), (x + 30, y)], fill=c((124, 64, 36)), outline=ink)
                draw.polygon([(x + 34, y + 10), (x + 70, y - 46), (x + 80, y + 10)], fill=c((92, 84, 80)), outline=ink)
    elif theme == "race_track":
        stand_top = int(sh * 0.48)
        draw.rectangle((0, stand_top, sw, horizon), fill=c((92, 104, 126)))
        for row in range(5):
            y = stand_top + 14 + row * int((horizon - stand_top) / 5.4)
            draw.line([(0, y), (sw, y)], fill=c((70, 80, 98)), width=5)
            for x in range(10 + row * 7, sw, 26):
                col = ((239, 68, 68), (59, 130, 246), (250, 204, 21), (248, 250, 252))[(x // 26 + row) % 4]
                draw.ellipse((x, y - 18, x + 12, y - 6), fill=c(col))
        draw.rectangle((0, horizon, sw, sh), fill=c((74, 140, 70)))
        top, bottom = int(sh * 0.74), int(sh * 0.92)
        draw.rectangle((0, top, sw, bottom), fill=c((64, 66, 74)))
        for y in (top, bottom):
            for x in range(0, sw, 60):
                draw.rectangle((x, y - 6, x + 30, y + 6), fill=c((220, 38, 38) if (x // 60) % 2 else (248, 250, 252)))
        mid = (top + bottom) // 2
        for x in range(0, sw, 120):
            draw.rectangle((x, mid - 4, x + 60, mid + 4), fill=c((248, 250, 252)))
    elif theme == "road":
        draw.ellipse((-sw * 0.2, int(sh * 0.56), sw * 0.7, int(sh * 0.86)), fill=c((110, 150, 92)))
        draw.ellipse((sw * 0.4, int(sh * 0.58), sw * 1.25, int(sh * 0.88)), fill=c((96, 138, 82)))
        draw.rectangle((0, horizon, sw, sh), fill=c((126, 168, 96)))
        top, bottom = int(sh * 0.75), int(sh * 0.90)
        draw.rectangle((0, top, sw, bottom), fill=c((72, 74, 82)))
        draw.line([(0, top), (sw, top)], fill=c((230, 230, 230)), width=6)
        draw.line([(0, bottom), (sw, bottom)], fill=c((230, 230, 230)), width=6)
        mid = (top + bottom) // 2
        for x in range(0, sw, 140):
            draw.rectangle((x, mid - 5, x + 70, mid + 5), fill=c((250, 204, 21)))
        for x in range(60, sw, 260):
            draw.rectangle((x, top - 60, x + 8, top), fill=c((241, 245, 249)), outline=ink)
            draw.rectangle((x - 2, top - 60, x + 10, top - 48), fill=c((239, 68, 68)))
    elif theme == "stadium":
        stand_top = int(sh * 0.36)
        draw.polygon([(0, stand_top), (sw, stand_top), (sw, horizon), (0, horizon)], fill=c((70, 78, 98)))
        for row in range(8):
            y = stand_top + 18 + row * int((horizon - stand_top) / 8.4)
            for x in range(8 + row * 9, sw, 22):
                col = ((239, 68, 68), (59, 130, 246), (250, 204, 21), (226, 232, 240), (34, 197, 94))[(x // 22 + row) % 5]
                draw.ellipse((x, y - 10, x + 11, y + 1), fill=c(col))
        for lx in (0.08, 0.92):
            x = int(sw * lx)
            draw.rectangle((x - 6, int(sh * 0.12), x + 6, stand_top), fill=(148, 163, 184))
            draw.rectangle((x - 60, int(sh * 0.08), x + 60, int(sh * 0.14)), fill=(254, 249, 195), outline=ink, width=3)
        draw.rectangle((0, horizon, sw, sh), fill=c((52, 150, 74)))
        for x in range(0, sw, 160):
            draw.rectangle((x, horizon, x + 80, sh), fill=c((60, 162, 82)))
        draw.line([(0, int(sh * 0.86)), (sw, int(sh * 0.86))], fill=(248, 250, 252), width=6)
    elif theme == "harbor":
        draw.rectangle((0, int(sh * 0.60), sw, sh), fill=c((40, 120, 180)))
        for i in range(10):
            y = int(sh * 0.64) + i * 30
            draw.line([(0, y), (sw, y)], fill=c((86, 160, 214)), width=3)
        dock_top = int(sh * 0.86)
        draw.rectangle((0, dock_top, sw, sh), fill=c((140, 98, 60)))
        for x in range(0, sw, 70):
            draw.line([(x, dock_top), (x, sh)], fill=c((104, 70, 40)), width=4)
        for cx in (0.10, 0.80):
            x = int(sw * cx)
            draw.line([(x, dock_top), (x, int(sh * 0.30))], fill=c((234, 88, 12)), width=14)
            draw.line([(x, int(sh * 0.30)), (x + int(sw * 0.16), int(sh * 0.30))], fill=c((234, 88, 12)), width=10)
            draw.line([(x + int(sw * 0.14), int(sh * 0.30)), (x + int(sw * 0.14), int(sh * 0.50))], fill=ink, width=3)
        for bx, col in ((0.30, (37, 99, 235)), (0.38, (220, 38, 38)), (0.62, (22, 163, 74))):
            x = int(sw * bx)
            draw.rectangle((x, dock_top - 70, x + 100, dock_top), fill=c(col), outline=ink, width=3)
    elif theme == "airport":
        draw.rectangle((0, horizon, sw, sh), fill=c((134, 170, 108)))
        top, bottom = int(sh * 0.76), int(sh * 0.92)
        draw.rectangle((0, top, sw, bottom), fill=c((84, 88, 96)))
        mid = (top + bottom) // 2
        for x in range(0, sw, 160):
            draw.rectangle((x, mid - 5, x + 90, mid + 5), fill=c((248, 250, 252)))
        tx = int(sw * 0.82)
        draw.rectangle((tx - 22, int(sh * 0.40), tx + 22, horizon), fill=c((203, 213, 225)), outline=ink, width=3)
        draw.polygon([(tx - 60, int(sh * 0.40)), (tx + 60, int(sh * 0.40)), (tx + 44, int(sh * 0.33)), (tx - 44, int(sh * 0.33))], fill=c((96, 165, 250)), outline=ink)
        draw.chord((int(sw * 0.06), int(sh * 0.54), int(sw * 0.46), int(sh * 0.86)), 180, 360, fill=c((148, 163, 184)), outline=ink, width=4)


def draw_environment_motion(
    draw: ImageDraw.ImageDraw,
    sw: int,
    sh: int,
    bg: StageBackground | None,
    t: float,
) -> None:
    """Animate living background elements every frame (clouds, foliage, bubbles, stars, rain, snow, warm light)."""
    theme = bg.theme if bg else "modern_room"
    weather = bg.weather if bg else "clouds"
    tod = bg.time_of_day if bg else "day"

    indoor_themes = {
        "underwater", "ocean", "space", "space_station", "modern_room", "room",
        "classroom", "office", "cafe", "laboratory", "lab", "stage",
        "forest_clinic", "clinic", "hospital", "kitchen", "library",
    }

    if theme in {"forest", "park", "garden", "river", "beach", "city_street", "village", "desert", "mountain_valley", "sky_field",
                 "swamp", "race_track", "road", "stadium", "harbor", "airport"}:
        orb_x = int(sw * 0.80)
        orb_y = int(sh * 0.16)
        r = int(sw * 0.048 + math.sin(t * 2.2) * 3)
        orb_col = (242, 246, 255) if tod == "night" else (255, 232, 138)
        draw.ellipse((orb_x - r, orb_y - r, orb_x + r, orb_y + r), fill=orb_col)

    if weather in {"clouds", "windy"} and theme not in indoor_themes:
        for i in range(4):
            cx = ((i * sw * 0.34 + t * (28 + i * 9)) % (sw + 260)) - 130
            cy = int(sh * (0.12 + (i % 3) * 0.08))
            cw = int(sw * (0.14 + (i % 2) * 0.04))
            ch = int(cw * 0.42)
            col = (248, 250, 255) if tod != "night" else (62, 76, 114)
            draw.ellipse((cx - cw // 2, cy - ch // 2, cx + cw // 2, cy + ch // 2), fill=col)
            draw.ellipse((cx - cw // 3, cy - int(ch * 0.85), cx + cw // 3, cy + ch // 3), fill=col)

    if theme in {"forest", "park", "garden"}:
        for idx, tx in enumerate((0.14, 0.30, 0.74, 0.89)):
            sway = math.sin(t * 2.4 + idx * 1.3) * 14
            x = int(sw * tx + sway)
            y = int(sh * 0.42)
            r = int(sw * 0.095)
            draw.ellipse((x - r, y - r, x + r, y + r), fill=(48, 128, 64), outline=(26, 74, 38), width=3)
            draw.ellipse((x - int(r * 0.75), y - int(r * 1.25), x + int(r * 0.75), y + int(r * 0.25)), fill=(62, 148, 76))
        for b in range(2):
            bx = ((b * 340 + t * 85) % (sw + 120)) - 60
            by = int(sh * (0.20 + b * 0.05) + math.sin(t * 5 + b) * 12)
            flap = math.sin(t * 11 + b) * 10
            draw.line([(bx - 16, by - flap), (bx, by), (bx + 16, by - flap)], fill=(38, 46, 56), width=3)

    if theme == "forest_clinic":
        # Warm gentle floating sunlit motes inside tree clinic
        for i in range(6):
            mx = int(sw * (0.20 + i * 0.12) + math.sin(t * 1.5 + i) * 18)
            my = int(sh * (0.34 + (i % 3) * 0.10) + math.cos(t * 1.2 + i) * 14)
            draw.ellipse((mx - 4, my - 4, mx + 4, my + 4), fill=(255, 240, 186))

    if theme in {"underwater", "ocean"} or weather == "bubbles":
        for i in range(14):
            bx = int(((i * 137) % sw) + math.sin(t * 2.6 + i) * 18)
            by = int((sh - ((i * 193 + t * (95 + (i % 4) * 28)) % sh)))
            br = 6 + (i % 4) * 4
            draw.ellipse((bx - br, by - br, bx + br, by + br), outline=(210, 244, 255), width=3)
        if theme in {"underwater", "ocean"}:
            for sx in (0.12, 0.22, 0.78, 0.88):
                base_x = int(sw * sx)
                pts = []
                for seg in range(6):
                    py = int(sh * 0.88 - seg * 46)
                    px = int(base_x + math.sin(t * 3.0 + seg * 0.7 + sx * 10) * (10 + seg * 4))
                    pts.append((px, py))
                draw.line(pts, fill=(36, 156, 102), width=10)

    if theme in {"space", "space_station", "city_night"} or weather == "stars" or tod == "night":
        for i in range(32):
            sx = (i * 197 + 41) % sw
            sy = (i * 113 + 29) % int(sh * 0.52)
            twinkle = 0.5 + 0.5 * math.sin(t * 4.5 + i * 1.7)
            r = int(2 + twinkle * 3)
            c = int(175 + twinkle * 80)
            draw.ellipse((sx - r, sy - r, sx + r, sy + r), fill=(c, c, 255))

    if weather == "rain":
        for i in range(36):
            rx = (i * 97 + int(t * 140)) % sw
            ry = (i * 151 + int(t * 620)) % sh
            draw.line([(rx, ry), (rx - 8, ry + 26)], fill=(192, 224, 255), width=2)
    elif weather == "snow":
        for i in range(30):
            sx = int((i * 113 + math.sin(t * 2.0 + i) * 35) % sw)
            sy = int((i * 139 + t * (90 + (i % 3) * 25)) % sh)
            r = 4 + (i % 3) * 2
            draw.ellipse((sx - r, sy - r, sx + r, sy + r), fill=(246, 250, 255))
    elif weather == "sparks" or theme in {"laboratory", "lab"}:
        for i in range(12):
            px = int((i * 173 + math.cos(t * 1.9 + i) * 40) % sw)
            py = int((sh * 0.65 - ((i * 131 + t * 65) % int(sh * 0.55))))
            r = 4 + (i % 3)
            draw.ellipse((px - r, py - r, px + r, py + r), fill=(86, 232, 255))


def _draw_seat_and_desk(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    scale: float,
    facing: str,
    draw_desk: bool,
    soft: bool = False,
    fabric: tuple[int, int, int] = (176, 132, 128),
) -> None:
    """Draw a grounded wooden chair (and optional desk) under a seated character so they never float.

    soft: a home with a sofa: an upholstered armchair that goes with it instead of a wooden chair."""
    unit = (min(draw.im.size) * 0.115) * scale
    ink = (42, 28, 18)
    wood = (156, 104, 60)
    wood_dark = (118, 76, 40)
    dir_sign = 1 if facing == "right" else -1
    seat_y = cy + unit * 0.58
    floor_y = cy + unit * 1.24
    if soft:
        fabric_dark = tuple(int(c * 0.85) for c in fabric)
        back_x = cx - dir_sign * unit * 0.44
        draw.rounded_rectangle((back_x - unit * 0.16, cy - unit * 0.3, back_x + unit * 0.16, seat_y + unit * 0.3),
                               radius=int(unit * 0.12), fill=fabric_dark, outline=ink, width=4)
        draw.rounded_rectangle((cx - unit * 0.56, seat_y - unit * 0.02, cx + unit * 0.56, seat_y + unit * 0.34),
                               radius=int(unit * 0.1), fill=fabric, outline=ink, width=4)
        for side in (-1, 1):  # armrests
            ax = cx + side * unit * 0.56
            draw.rounded_rectangle((ax - unit * 0.12, seat_y - unit * 0.16, ax + unit * 0.12, seat_y + unit * 0.42),
                                   radius=int(unit * 0.08), fill=fabric_dark, outline=ink, width=4)
        for side in (-1, 1):  # short legs
            lx = cx + side * unit * 0.48
            draw.rectangle((lx - unit * 0.05, seat_y + unit * 0.42, lx + unit * 0.05, floor_y), fill=wood_dark, outline=ink, width=3)
        return

    # Chair backrest & seat
    back_x = cx - dir_sign * unit * 0.36
    draw.rounded_rectangle((back_x - unit * 0.10, cy - unit * 0.15, back_x + unit * 0.10, seat_y + unit * 0.08), radius=8, fill=wood, outline=ink, width=4)
    draw.rounded_rectangle((cx - unit * 0.42, seat_y, cx + unit * 0.42, seat_y + unit * 0.14), radius=6, fill=wood, outline=ink, width=4)
    # Chair legs
    draw.rectangle((cx - unit * 0.34, seat_y + unit * 0.14, cx - unit * 0.24, floor_y), fill=wood_dark, outline=ink, width=3)
    draw.rectangle((cx + unit * 0.24, seat_y + unit * 0.14, cx + unit * 0.34, floor_y), fill=wood_dark, outline=ink, width=3)

    if draw_desk:
        dx = cx + dir_sign * unit * 1.02
        desk_w = unit * 0.88
        desk_top = cy + unit * 0.36
        draw.rounded_rectangle((dx - desk_w, desk_top, dx + desk_w, desk_top + unit * 0.16), radius=8, fill=(176, 122, 72), outline=ink, width=4)
        draw.rectangle((dx - desk_w * 0.82, desk_top + unit * 0.16, dx - desk_w * 0.66, floor_y), fill=wood_dark, outline=ink, width=3)
        draw.rectangle((dx + desk_w * 0.66, desk_top + unit * 0.16, dx + desk_w * 0.82, floor_y), fill=wood_dark, outline=ink, width=3)


def _draw_hair_and_accessory(
    draw: ImageDraw.ImageDraw,
    cx: float,
    head_cy: float,
    head_r: float,
    spec: CharacterSpec,
    dir_sign: int,
    outline_w: int,
    ink: tuple[int, int, int],
) -> None:
    hair_c = color_to_rgb(spec.hair_color, (40, 30, 24))
    accent_c = color_to_rgb(spec.accent, (230, 92, 50))
    style = spec.hair_style

    if spec.rig_type == "robot" or style == "antenna":
        draw.line([(cx, head_cy - head_r), (cx, head_cy - head_r * 1.38)], fill=ink, width=outline_w)
        draw.ellipse((cx - head_r * 0.16, head_cy - head_r * 1.54, cx + head_r * 0.16, head_cy - head_r * 1.24), fill=accent_c, outline=ink, width=max(2, outline_w - 1))
    elif spec.rig_type not in ANIMAL_RIGS:
        if style == "spiky":
            pts = [
                (cx - head_r * 0.92, head_cy - head_r * 0.25),
                (cx - head_r * 0.72, head_cy - head_r * 1.22),
                (cx - head_r * 0.25, head_cy - head_r * 0.92),
                (cx + head_r * 0.08, head_cy - head_r * 1.35),
                (cx + head_r * 0.45, head_cy - head_r * 0.90),
                (cx + head_r * 0.85, head_cy - head_r * 1.15),
                (cx + head_r * 0.92, head_cy - head_r * 0.25),
            ]
            draw.polygon(pts, fill=hair_c, outline=ink)
        elif style == "bob":
            draw.chord((cx - head_r * 1.08, head_cy - head_r * 1.08, cx + head_r * 1.08, head_cy + head_r * 0.55), 175, 5, fill=hair_c, outline=ink, width=max(2, outline_w - 1))
        elif style == "curly":
            for angle in (-150, -120, -90, -60, -30):
                rad = math.radians(angle)
                px = cx + math.cos(rad) * head_r * 0.88
                py = head_cy + math.sin(rad) * head_r * 0.88
                pr = head_r * 0.34
                draw.ellipse((px - pr, py - pr, px + pr, py + pr), fill=hair_c, outline=ink, width=max(2, outline_w - 2))
        elif style == "bun":
            draw.ellipse((cx - head_r * 0.36, head_cy - head_r * 1.48, cx + head_r * 0.36, head_cy - head_r * 0.82), fill=hair_c, outline=ink, width=max(2, outline_w - 1))
            draw.chord((cx - head_r * 1.02, head_cy - head_r * 1.02, cx + head_r * 1.02, head_cy + head_r * 0.15), 185, 355, fill=hair_c, outline=ink, width=max(2, outline_w - 1))
        elif style == "cap":
            draw.chord((cx - head_r * 1.05, head_cy - head_r * 1.08, cx + head_r * 1.05, head_cy + head_r * 0.1), 180, 360, fill=accent_c, outline=ink, width=outline_w)
            brim_x1 = cx if dir_sign > 0 else cx - head_r * 1.38
            brim_x2 = cx + head_r * 1.38 if dir_sign > 0 else cx
            draw.rounded_rectangle((brim_x1, head_cy - head_r * 0.42, brim_x2, head_cy - head_r * 0.22), radius=6, fill=_shade(accent_c, 0.8), outline=ink, width=max(2, outline_w - 1))
        elif style == "short":
            draw.chord((cx - head_r * 1.02, head_cy - head_r * 1.04, cx + head_r * 1.02, head_cy + head_r * 0.12), 188, 352, fill=hair_c, outline=ink, width=max(2, outline_w - 1))

    if spec.accessory == "hat":
        draw.rectangle((cx - head_r * 0.72, head_cy - head_r * 1.50, cx + head_r * 0.72, head_cy - head_r * 0.90), fill=accent_c, outline=ink, width=max(2, outline_w - 1))
        draw.rounded_rectangle((cx - head_r * 1.15, head_cy - head_r * 0.98, cx + head_r * 1.15, head_cy - head_r * 0.78), radius=6, fill=accent_c, outline=ink, width=max(2, outline_w - 1))
    elif spec.accessory == "headphones":
        draw.arc((cx - head_r * 1.12, head_cy - head_r * 1.12, cx + head_r * 1.12, head_cy + head_r * 0.8), 190, 350, fill=accent_c, width=max(5, outline_w + 2))
        draw.ellipse((cx - head_r * 1.22, head_cy - head_r * 0.28, cx - head_r * 0.88, head_cy + head_r * 0.28), fill=accent_c, outline=ink, width=2)
        draw.ellipse((cx + head_r * 0.88, head_cy - head_r * 0.28, cx + head_r * 1.22, head_cy + head_r * 0.28), fill=accent_c, outline=ink, width=2)


def draw_character(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    scale: float,
    spec: CharacterSpec,
    pose: str,
    expression: str,
    facing: str,
    t: float,
    talking: bool,
    lip: LipFrame | None = None,
    cartoon_mode: bool = False,
) -> None:
    """Draw an articulated 2D animated character matching its exact species, costume, colors, pose & lip sync."""
    unit = (min(draw.im.size) * 0.115) * scale
    ink = (24, 26, 32)
    outline_w = max(3, int((unit / 20.0) * (1.15 if cartoon_mode else 1.0)))
    outfit = color_to_rgb(spec.outfit_color or spec.color, (59, 130, 246))
    accent = color_to_rgb(spec.accent, (14, 165, 233))
    skin = color_to_rgb(spec.skin_color, (242, 201, 165))
    rig = spec.rig_type
    costume = spec.costume
    is_animal = rig in ANIMAL_RIGS
    # For animals, fur is skin_color; pants/limbs match fur unless wearing formal trousers
    fur = skin
    pants = _shade(fur, 0.78) if is_animal else _shade(outfit, 0.55)
    dir_sign = 1 if facing == "right" else -1

    # Continuous pose kinematics & squash/stretch
    bob = math.sin(t * 4.5) * (unit * 0.025)
    lean = 0.0
    squash_x = 1.0
    if pose == "walk":
        bob = abs(math.sin(t * 8.5)) * (-unit * 0.11)
        lean = dir_sign * unit * 0.06
    elif pose == "hop":
        hop_phase = abs(math.sin(t * 7.0))
        bob = -hop_phase * (unit * 0.36)
        lean = dir_sign * unit * 0.08
        squash_x = 0.92 if hop_phase > 0.55 else 1.08
    elif pose == "run":
        bob = abs(math.sin(t * 14.0)) * (-unit * 0.17)
        lean = dir_sign * unit * 0.14
        if cartoon_mode:
            squash_x = 1.06 + math.sin(t * 14.0) * 0.06
    elif pose == "climb":
        bob = abs(math.sin(t * 9.5)) * (-unit * 0.12)
    elif pose == "jump":
        jump_arc = math.sin(min(1.0, (t * 1.4) % 1.0) * math.pi)
        bob = -jump_arc * (unit * 0.55)
        if cartoon_mode:
            squash_x = 0.90 if jump_arc > 0.35 else 1.12
    elif pose == "celebrate":
        bob = abs(math.sin(t * 10.5)) * (-unit * 0.24)
    elif pose == "sit":
        bob = unit * 0.10 + math.sin(t * 3.2) * (unit * 0.012)
    elif pose in {"examine", "hand_over", "reach"}:
        lean = dir_sign * unit * 0.10
    elif pose == "kneel":
        bob = unit * 0.24
        lean = dir_sign * unit * 0.12
    elif pose == "fly":
        bob = math.sin(t * 8.0) * (unit * 0.16)

    # Ground contact shadow
    shadow_y = cy + unit * 1.24
    shadow_rx = unit * (0.62 if rig == "bear" else (0.56 if pose not in {"jump", "hop", "fly"} else 0.38))
    draw.ellipse((cx - shadow_rx, shadow_y - unit * 0.09, cx + shadow_rx, shadow_y + unit * 0.09), fill=(24, 30, 38))

    if pose in {"walk", "run", "hop"} and math.sin(t * (14.0 if pose == "run" else 8.5)) > 0.82:
        dust_x = cx - dir_sign * unit * 0.45
        draw.ellipse((dust_x - 14 * scale, shadow_y - 16 * scale, dust_x + 14 * scale, shadow_y + 4 * scale), fill=(232, 228, 220))

    cy_anim = cy + bob

    # Optional cape or animal tail behind torso
    if spec.accessory == "cape" or costume == "cape":
        cape_wave = math.sin(t * 8.0) * unit * 0.14
        draw.polygon(
            [
                (cx - dir_sign * unit * 0.18, cy_anim - unit * 0.15),
                (cx - dir_sign * unit * 0.85, cy_anim + unit * 0.72 + cape_wave),
                (cx - dir_sign * unit * 0.12, cy_anim + unit * 0.65),
            ],
            fill=accent, outline=ink,
        )
    if rig == "rabbit":
        # Fluffy cotton tail
        tail_x = cx - dir_sign * unit * 0.38
        tail_y = cy_anim + unit * 0.44
        tr = unit * 0.18
        draw.ellipse((tail_x - tr, tail_y - tr, tail_x + tr, tail_y + tr), fill=fur, outline=ink, width=max(2, outline_w - 1))
    elif rig in {"fox", "cat", "dog", "monkey", "lion", "tiger"}:
        tail_wag = math.sin(t * 7.5) * unit * 0.16
        tx0, ty0 = cx - dir_sign * unit * 0.30, cy_anim + unit * 0.42
        tx1, ty1 = cx - dir_sign * unit * 0.80, cy_anim + unit * 0.18 + tail_wag
        draw.line([(tx0, ty0), (tx1, ty1)], fill=fur, width=max(8, int(unit * 0.14)))
        draw.ellipse((tx1 - unit * 0.10, ty1 - unit * 0.10, tx1 + unit * 0.10, ty1 + unit * 0.10), fill=_shade(fur, 1.15) if rig == "fox" else _shade(fur, 0.75), outline=ink, width=2)

    # 1. Articulated 2-segment legs
    hip_y = cy_anim + unit * 0.46
    thigh_len = unit * 0.38
    shin_len = unit * 0.36
    limb_w = max(8, int(unit * (0.14 if rig == "bear" else 0.10)))

    if pose == "sit":
        l_knee = (cx + dir_sign * unit * 0.34, hip_y + unit * 0.06)
        r_knee = (cx + dir_sign * unit * 0.44, hip_y + unit * 0.10)
        l_foot = (l_knee[0] + dir_sign * unit * 0.04, hip_y + unit * 0.56)
        r_foot = (r_knee[0] + dir_sign * unit * 0.04, hip_y + unit * 0.58)
    elif pose == "kneel":
        l_knee = (cx - dir_sign * unit * 0.18, hip_y + unit * 0.34)
        l_foot = (cx - dir_sign * unit * 0.46, hip_y + unit * 0.48)
        r_knee = (cx + dir_sign * unit * 0.26, hip_y + unit * 0.20)
        r_foot = (cx + dir_sign * unit * 0.26, hip_y + unit * 0.54)
    elif pose == "hop":
        tuck = abs(math.sin(t * 7.0))
        l_knee = (cx - unit * 0.12 + dir_sign * unit * 0.18 * tuck, hip_y + unit * 0.24)
        r_knee = (cx + unit * 0.12 + dir_sign * unit * 0.22 * tuck, hip_y + unit * 0.24)
        l_foot = (cx - unit * 0.14 - dir_sign * unit * 0.10 * tuck, hip_y + unit * (0.64 - 0.18 * tuck))
        r_foot = (cx + unit * 0.14 - dir_sign * unit * 0.08 * tuck, hip_y + unit * (0.64 - 0.18 * tuck))
    else:
        freq = 14.0 if pose == "run" else (8.5 if pose in {"walk", "climb"} else 2.0)
        amp = 0.58 if pose == "run" else (0.36 if pose in {"walk", "climb"} else 0.02)
        phase = t * freq
        l_ang = math.sin(phase) * amp
        r_ang = math.sin(phase + math.pi) * amp
        l_knee = (cx - unit * 0.14 + math.sin(l_ang) * thigh_len, hip_y + math.cos(l_ang) * thigh_len)
        r_knee = (cx + unit * 0.14 + math.sin(r_ang) * thigh_len, hip_y + math.cos(r_ang) * thigh_len)
        l_bend = max(0.0, -math.cos(phase)) * (0.45 if pose in {"walk", "run"} else 0.0)
        r_bend = max(0.0, -math.cos(phase + math.pi)) * (0.45 if pose in {"walk", "run"} else 0.0)
        l_foot = (l_knee[0] + math.sin(l_ang - dir_sign * l_bend) * shin_len, l_knee[1] + math.cos(l_ang - dir_sign * l_bend) * shin_len)
        r_foot = (r_knee[0] + math.sin(r_ang - dir_sign * r_bend) * shin_len, r_knee[1] + math.cos(r_ang - dir_sign * r_bend) * shin_len)

    shoe_col = _shade(fur, 0.85) if is_animal else accent
    for hip_x, knee, foot in ((cx - unit * 0.14, l_knee, l_foot), (cx + unit * 0.14, r_knee, r_foot)):
        draw.line([(hip_x, hip_y), knee, foot], fill=ink, width=limb_w + 5)
        draw.line([(hip_x, hip_y), knee, foot], fill=pants, width=limb_w)
        foot_x1 = foot[0] - unit * 0.10 if dir_sign > 0 else foot[0] - unit * 0.24
        foot_x2 = foot[0] + unit * 0.24 if dir_sign > 0 else foot[0] + unit * 0.10
        draw.rounded_rectangle((foot_x1, foot[1] - unit * 0.07, foot_x2, foot[1] + unit * 0.09), radius=max(4, int(7 * scale)), fill=shoe_col, outline=ink, width=max(2, outline_w - 1))

    # 2. Shaded Torso / Fur / Costume
    tx = cx + lean
    torso_rx = unit * (0.44 if rig in {"bear", "elephant"} else 0.36) * squash_x
    torso_box = (tx - torso_rx, cy_anim - unit * 0.24, tx + torso_rx, cy_anim + unit * 0.56)

    if rig == "robot":
        draw.rounded_rectangle(torso_box, radius=int(unit * 0.14), fill=(186, 202, 222), outline=ink, width=outline_w)
        draw.rounded_rectangle((tx - unit * 0.18, cy_anim, tx + unit * 0.18, cy_anim + unit * 0.26), radius=6, fill=accent, outline=ink, width=2)
    elif costume in {"doctor_coat", "lab_coat"}:
        # Crisp white doctor/lab coat with inner shirt collar, lapels, pocket & buttons!
        coat_c = (248, 250, 252)
        draw.rounded_rectangle(torso_box, radius=int(unit * 0.24), fill=coat_c, outline=ink, width=outline_w)
        # Inner shirt V-neck
        draw.polygon([(tx - unit * 0.12, cy_anim - unit * 0.24), (tx + unit * 0.12, cy_anim - unit * 0.24), (tx, cy_anim + unit * 0.12)], fill=accent, outline=ink)
        # Center coat seam & lapel lines
        draw.line([(tx, cy_anim + unit * 0.12), (tx, cy_anim + unit * 0.55)], fill=(148, 163, 184), width=max(2, outline_w - 1))
        # Coat pocket with little red/green clinic badge
        px = tx + dir_sign * unit * 0.18
        draw.rounded_rectangle((px - unit * 0.10, cy_anim + unit * 0.16, px + unit * 0.10, cy_anim + unit * 0.32), radius=4, fill=(236, 242, 248), outline=(148, 163, 184), width=2)
        # Draped stethoscope around doctor's neck!
        steth_col = (51, 65, 85)
        draw.arc((tx - unit * 0.24, cy_anim - unit * 0.30, tx + unit * 0.24, cy_anim + unit * 0.14), 10, 170, fill=steth_col, width=max(3, outline_w))
        steth_cx = tx + dir_sign * unit * 0.20
        steth_cy = cy_anim + unit * 0.30
        steth_r = unit * 0.06
        draw.line([(tx + dir_sign * unit * 0.16, cy_anim + unit * 0.08), (steth_cx, steth_cy)], fill=steth_col, width=max(3, outline_w - 1))
        draw.ellipse((steth_cx - steth_r, steth_cy - steth_r, steth_cx + steth_r, steth_cy + steth_r), fill=(203, 213, 225), outline=ink, width=2)
    elif is_animal and costume in {"casual", "scarf_outfit", "none"}:
        # Animal furry body with lighter belly patch (plus scarf/outfit if worn!)
        body_col = fur if (spec.accessory == "scarf" or costume == "scarf_outfit") else outfit
        draw.rounded_rectangle(torso_box, radius=int(unit * 0.28), fill=body_col, outline=ink, width=outline_w)
        if body_col == fur:
            draw.ellipse((tx - torso_rx * 0.56, cy_anim - unit * 0.06, tx + torso_rx * 0.56, cy_anim + unit * 0.44), fill=_shade(fur, 1.15))
    else:
        draw.rounded_rectangle(torso_box, radius=int(unit * 0.24), fill=outfit, outline=ink, width=outline_w)
        draw.rectangle((tx - torso_rx * 0.85, cy_anim + unit * 0.34, tx + torso_rx * 0.85, cy_anim + unit * 0.44), fill=_shade(outfit, 0.72))

    # Neck accessories (scarf / tie)
    if spec.accessory == "scarf" or costume == "scarf_outfit":
        scarf_c = outfit if (is_animal and outfit != fur) else accent
        draw.rounded_rectangle((tx - torso_rx * 0.92, cy_anim - unit * 0.28, tx + torso_rx * 0.92, cy_anim - unit * 0.05), radius=10, fill=scarf_c, outline=ink, width=max(2, outline_w - 1))
        # Animated trailing scarf tail
        flap = math.sin(t * 7.5) * unit * 0.08
        draw.polygon(
            [(tx - dir_sign * unit * 0.10, cy_anim - unit * 0.08), (tx - dir_sign * unit * 0.34, cy_anim + unit * 0.26 + flap),
             (tx - dir_sign * unit * 0.14, cy_anim + unit * 0.30 + flap), (tx + dir_sign * unit * 0.06, cy_anim - unit * 0.06)],
            fill=_shade(scarf_c, 0.88), outline=ink,
        )
    elif spec.accessory == "tie":
        draw.polygon([(tx, cy_anim - unit * 0.18), (tx - unit * 0.08, cy_anim + unit * 0.26), (tx, cy_anim + unit * 0.36), (tx + unit * 0.08, cy_anim + unit * 0.26)], fill=accent, outline=ink)

    # 3. Articulated 2-segment arms (or wings for birds!)
    sh_y = cy_anim - unit * 0.06
    speech_energy = lip.openness if (talking and lip) else 0.0
    gesture = math.sin(t * 7.5) * unit * (0.14 + speech_energy * 0.22)

    if pose == "wave":
        l_elbow = (tx - dir_sign * unit * 0.42, sh_y + unit * 0.22)
        l_hand = (tx - dir_sign * unit * 0.38, sh_y + unit * 0.46)
        r_elbow = (tx + dir_sign * unit * 0.44, sh_y - unit * 0.12)
        r_hand = (tx + dir_sign * unit * 0.56 + math.sin(t * 14.0) * unit * 0.16, sh_y - unit * 0.56)
    elif pose in {"point", "hand_over", "reach"}:
        l_elbow = (tx - dir_sign * unit * 0.38, sh_y + unit * 0.20)
        l_hand = (tx - dir_sign * unit * 0.30, sh_y + unit * 0.42)
        r_elbow = (tx + dir_sign * unit * 0.46, sh_y - unit * 0.02)
        r_hand = (tx + dir_sign * unit * 0.86, sh_y - unit * 0.08 + math.sin(t * 5.0) * unit * 0.04)
    elif pose == "examine":
        l_elbow = (tx - dir_sign * unit * 0.36, sh_y + unit * 0.18)
        l_hand = (tx - dir_sign * unit * 0.14, sh_y + unit * 0.24)
        r_elbow = (tx + dir_sign * unit * 0.48, sh_y + unit * 0.04)
        r_hand = (tx + dir_sign * unit * 0.88, sh_y + unit * 0.08 + math.sin(t * 6.0) * unit * 0.06)
    elif pose == "write":
        l_elbow = (tx - dir_sign * unit * 0.32, sh_y + unit * 0.16)
        l_hand = (tx + dir_sign * unit * 0.18, sh_y + unit * 0.22)
        r_elbow = (tx + dir_sign * unit * 0.42, sh_y + unit * 0.10)
        r_hand = (tx + dir_sign * unit * 0.30 + math.sin(t * 15.0) * unit * 0.08, sh_y + unit * 0.20 + math.cos(t * 15.0) * unit * 0.04)
    elif pose == "celebrate":
        l_elbow = (tx - unit * 0.44, sh_y - unit * 0.22)
        l_hand = (tx - unit * 0.62, sh_y - unit * 0.64 + gesture * 0.3)
        r_elbow = (tx + unit * 0.44, sh_y - unit * 0.22)
        r_hand = (tx + unit * 0.62, sh_y - unit * 0.64 - gesture * 0.3)
    elif pose == "think":
        l_elbow = (tx - dir_sign * unit * 0.42, sh_y + unit * 0.20)
        l_hand = (tx - dir_sign * unit * 0.15, sh_y + unit * 0.26)
        r_elbow = (tx + dir_sign * unit * 0.38, sh_y + unit * 0.06)
        r_hand = (tx + dir_sign * unit * 0.20, cy_anim - unit * 0.32)
    elif pose in {"walk", "run", "hop"}:
        swing = math.sin(t * (14.0 if pose == "run" else 8.5)) * unit * (0.42 if pose == "run" else 0.28)
        l_elbow = (tx - unit * 0.34 - swing * 0.5, sh_y + unit * 0.20)
        l_hand = (tx - unit * 0.38 - swing, sh_y + unit * 0.38 - abs(swing) * 0.25)
        r_elbow = (tx + unit * 0.34 + swing * 0.5, sh_y + unit * 0.20)
        r_hand = (tx + unit * 0.38 + swing, sh_y + unit * 0.38 - abs(swing) * 0.25)
    elif pose in {"talk", "work", "carry", "kneel"}:
        l_elbow = (tx - unit * 0.38, sh_y + unit * 0.18)
        l_hand = (tx - unit * 0.22, sh_y + unit * 0.10 - gesture * 0.4)
        r_elbow = (tx + dir_sign * unit * 0.44, sh_y + unit * 0.12)
        r_hand = (tx + dir_sign * unit * 0.64, sh_y - unit * 0.04 + gesture * 0.5)
    else:
        l_elbow = (tx - unit * 0.38, sh_y + unit * 0.22)
        l_hand = (tx - unit * 0.34, sh_y + unit * 0.46 + gesture * 0.25)
        r_elbow = (tx + unit * 0.38, sh_y + unit * 0.22)
        r_hand = (tx + unit * 0.36, sh_y + unit * 0.44 - gesture * 0.25)

    sleeve_col = (248, 250, 252) if costume in {"doctor_coat", "lab_coat"} else (fur if (is_animal and costume in {"casual", "scarf_outfit", "none"}) else outfit)
    arm_w = max(7, int(unit * (0.12 if rig == "bear" else 0.09)))
    if rig in {"bird", "owl"}:
        flap_ang = math.sin(t * 14.0) * unit * 0.34 if pose in {"fly", "celebrate", "jump"} else unit * 0.10
        draw.ellipse((tx - torso_rx * 1.45, sh_y - flap_ang, tx - torso_rx * 0.45, sh_y + unit * 0.48 - flap_ang * 0.3), fill=_shade(fur, 0.85), outline=ink, width=outline_w)
        draw.ellipse((tx + torso_rx * 0.45, sh_y - flap_ang, tx + torso_rx * 1.45, sh_y + unit * 0.48 - flap_ang * 0.3), fill=_shade(fur, 0.85), outline=ink, width=outline_w)
    else:
        for sh_x, elbow, hand in ((tx - torso_rx * 0.82, l_elbow, l_hand), (tx + torso_rx * 0.82, r_elbow, r_hand)):
            draw.line([(sh_x, sh_y), elbow, hand], fill=ink, width=arm_w + 5)
            draw.line([(sh_x, sh_y), elbow, hand], fill=sleeve_col, width=arm_w)
            hr = max(6, int(unit * 0.11))
            draw.ellipse((hand[0] - hr, hand[1] - hr, hand[0] + hr, hand[1] + hr), fill=fur if is_animal else skin, outline=ink, width=max(2, outline_w - 1))

    # 4. Expressive Species-Accurate Head
    head_r = unit * (0.58 if cartoon_mode else 0.54)
    head_cy = cy_anim - unit * 0.72
    head_cx = tx + lean * 0.35
    head_box = (head_cx - head_r, head_cy - head_r, head_cx + head_r, head_cy + head_r)

    if rig == "bear":
        # Round bear ears + furry brown head + lighter snout/muzzle + cute black bear nose!
        ear_r = head_r * 0.34
        for side in (-1, 1):
            ex, ey = head_cx + side * head_r * 0.72, head_cy - head_r * 0.74
            draw.ellipse((ex - ear_r, ey - ear_r, ex + ear_r, ey + ear_r), fill=fur, outline=ink, width=outline_w)
            ir = ear_r * 0.56
            draw.ellipse((ex - ir, ey - ir, ex + ir, ey + ir), fill=_shade(fur, 1.32))
        draw.ellipse(head_box, fill=fur, outline=ink, width=outline_w)
        # Lighter snout oval
        snout_c = (min(255, int(fur[0] * 1.38 + 30)), min(255, int(fur[1] * 1.38 + 26)), min(255, int(fur[2] * 1.38 + 20)))
        sx = head_cx + dir_sign * unit * 0.10
        draw.ellipse((sx - head_r * 0.44, head_cy + head_r * 0.02, sx + head_r * 0.44, head_cy + head_r * 0.64), fill=snout_c, outline=_shade(fur, 0.75), width=2)
        # Cute bear nose
        draw.ellipse((sx - head_r * 0.18, head_cy + head_r * 0.06, sx + head_r * 0.18, head_cy + head_r * 0.28), fill=(36, 24, 18))

    elif rig == "rabbit":
        # Tall bouncy rabbit ears with pink inner ears + fluffy white/fur head + pink nose + whiskers!
        ear_bounce = math.sin(t * 9.0) * (head_r * 0.12 if pose in {"hop", "celebrate", "walk"} else head_r * 0.03)
        for side, tilt in ((-1, -0.22), (1, 0.22)):
            ex = head_cx + side * head_r * 0.40 + tilt * ear_bounce
            ey_bot = head_cy - head_r * 0.68
            ey_top = head_cy - head_r * 2.15 + abs(ear_bounce)
            ew = head_r * 0.26
            draw.ellipse((ex - ew, ey_top, ex + ew, ey_bot + head_r * 0.30), fill=fur, outline=ink, width=outline_w)
            draw.ellipse((ex - ew * 0.52, ey_top + head_r * 0.20, ex + ew * 0.52, ey_bot + head_r * 0.14), fill=(248, 174, 192))
        draw.ellipse(head_box, fill=fur, outline=ink, width=outline_w)
        # Pink bunny nose & whiskers
        nx = head_cx + dir_sign * unit * 0.12
        ny = head_cy + head_r * 0.16
        draw.polygon([(nx - head_r * 0.12, ny - head_r * 0.06), (nx + head_r * 0.12, ny - head_r * 0.06), (nx, ny + head_r * 0.10)], fill=(244, 114, 152), outline=ink)
        for side in (-1, 1):
            draw.line([(nx + side * head_r * 0.20, ny + 4), (nx + side * head_r * 0.66, ny - 4)], fill=(120, 120, 130), width=2)
            draw.line([(nx + side * head_r * 0.20, ny + 12), (nx + side * head_r * 0.66, ny + 16)], fill=(120, 120, 130), width=2)

    elif rig in {"bird", "owl"}:
        # Crest or owl tufts + feathery head
        if rig == "owl":
            draw.polygon([(head_cx - head_r * 0.82, head_cy - head_r * 0.45), (head_cx - head_r * 0.55, head_cy - head_r * 1.22), (head_cx - head_r * 0.18, head_cy - head_r * 0.85)], fill=fur, outline=ink)
            draw.polygon([(head_cx + head_r * 0.82, head_cy - head_r * 0.45), (head_cx + head_r * 0.55, head_cy - head_r * 1.22), (head_cx + head_r * 0.18, head_cy - head_r * 0.85)], fill=fur, outline=ink)
        else:
            draw.polygon([(head_cx - head_r * 0.18, head_cy - head_r * 0.90), (head_cx, head_cy - head_r * 1.38), (head_cx + head_r * 0.20, head_cy - head_r * 0.90)], fill=accent, outline=ink)
        draw.ellipse(head_box, fill=fur, outline=ink, width=outline_w)

    elif rig == "lion":
        # Golden lion mane halo
        mane_r = head_r * 1.36
        mane_c = _shade(fur, 0.72)
        for ang in range(0, 360, 30):
            rad = math.radians(ang)
            mx = head_cx + math.cos(rad) * head_r * 0.96
            my = head_cy + math.sin(rad) * head_r * 0.96
            mr = head_r * 0.42
            draw.ellipse((mx - mr, my - mr, mx + mr, my + mr), fill=mane_c, outline=ink, width=max(2, outline_w - 1))
        draw.ellipse(head_box, fill=fur, outline=ink, width=outline_w)

    elif rig == "elephant":
        # Large flapping elephant ears + animated trunk
        ear_flap = math.sin(t * 4.0) * head_r * 0.08
        draw.ellipse((head_cx - head_r * 1.75 - ear_flap, head_cy - head_r * 0.75, head_cx - head_r * 0.55, head_cy + head_r * 0.85), fill=_shade(fur, 0.90), outline=ink, width=outline_w)
        draw.ellipse((head_cx + head_r * 0.55, head_cy - head_r * 0.75, head_cx + head_r * 1.75 + ear_flap, head_cy + head_r * 0.85), fill=_shade(fur, 0.90), outline=ink, width=outline_w)
        draw.ellipse(head_box, fill=fur, outline=ink, width=outline_w)
        _draw_trunk(draw, head_cx, head_cy, head_r, dir_sign, t, fur, ink, outline_w)

    elif rig == "monkey":
        ear_r = head_r * 0.34
        for side in (-1, 1):
            draw.ellipse((head_cx + side * head_r - ear_r * 0.8, head_cy - ear_r, head_cx + side * head_r + ear_r * 0.8, head_cy + ear_r), fill=fur, outline=ink, width=outline_w)
        draw.ellipse(head_box, fill=fur, outline=ink, width=outline_w)
        draw.ellipse((head_cx - head_r * 0.72, head_cy - head_r * 0.50, head_cx + head_r * 0.72, head_cy + head_r * 0.72), fill=(238, 206, 168))

    elif rig in {"cat", "fox", "tiger"}:
        # Pointed ears + fur color from skin_color (NOT outfit_color!)
        draw.polygon([(head_cx - head_r * 0.86, head_cy - head_r * 0.32), (head_cx - head_r * 0.44, head_cy - head_r * 1.32), (head_cx - head_r * 0.04, head_cy - head_r * 0.86)], fill=fur, outline=ink)
        draw.polygon([(head_cx + head_r * 0.86, head_cy - head_r * 0.32), (head_cx + head_r * 0.44, head_cy - head_r * 1.32), (head_cx + head_r * 0.04, head_cy - head_r * 0.86)], fill=fur, outline=ink)
        draw.ellipse(head_box, fill=fur, outline=ink, width=outline_w)
        if rig == "tiger":
            for sy in (-0.52, -0.24):
                draw.line([(head_cx - head_r * 0.86, head_cy + head_r * sy), (head_cx - head_r * 0.52, head_cy + head_r * sy)], fill=(30, 22, 18), width=4)
                draw.line([(head_cx + head_r * 0.52, head_cy + head_r * sy), (head_cx + head_r * 0.86, head_cy + head_r * sy)], fill=(30, 22, 18), width=4)

    elif rig == "dog":
        draw.ellipse((head_cx - head_r * 1.18, head_cy - head_r * 0.25, head_cx - head_r * 0.65, head_cy + head_r * 0.72), fill=_shade(fur, 0.78), outline=ink, width=outline_w)
        draw.ellipse((head_cx + head_r * 0.65, head_cy - head_r * 0.25, head_cx + head_r * 1.18, head_cy + head_r * 0.72), fill=_shade(fur, 0.78), outline=ink, width=outline_w)
        draw.ellipse(head_box, fill=fur, outline=ink, width=outline_w)

    elif rig == "frog":
        draw.ellipse(head_box, fill=fur, outline=ink, width=outline_w)
        for side in (-1, 1):
            bx, by = head_cx + side * head_r * 0.45, head_cy - head_r * 0.85
            draw.ellipse((bx - head_r * 0.28, by - head_r * 0.28, bx + head_r * 0.28, by + head_r * 0.28), fill=fur, outline=ink, width=outline_w)

    elif rig == "deer":
        for side in (-1, 1):
            ax = head_cx + side * head_r * 0.45
            draw.line([(ax, head_cy - head_r * 0.82), (ax + side * head_r * 0.32, head_cy - head_r * 1.58)], fill=(120, 82, 48), width=max(4, outline_w))
            draw.line([(ax + side * head_r * 0.16, head_cy - head_r * 1.22), (ax + side * head_r * 0.48, head_cy - head_r * 1.32)], fill=(120, 82, 48), width=max(3, outline_w - 1))
        draw.ellipse(head_box, fill=fur, outline=ink, width=outline_w)

    elif rig == "robot":
        draw.rounded_rectangle(head_box, radius=int(unit * 0.22), fill=(208, 222, 238), outline=ink, width=outline_w)
        _draw_hair_and_accessory(draw, head_cx, head_cy, head_r, spec, dir_sign, outline_w, ink)

    elif rig == "alien":
        draw.ellipse(head_box, fill=(116, 214, 146), outline=ink, width=outline_w)

    else:
        draw.ellipse(head_box, fill=skin, outline=ink, width=outline_w)
        _draw_hair_and_accessory(draw, head_cx, head_cy, head_r, spec, dir_sign, outline_w, ink)

    if is_animal and spec.accessory in {"hat", "headphones"}:
        _draw_hair_and_accessory(draw, head_cx, head_cy, head_r, spec, dir_sign, outline_w, ink)

    # 5. Eyes with periodic natural blinking & CLEAN round wireframe glasses
    eye_shift = dir_sign * unit * 0.11
    eye_y = head_cy - unit * 0.10
    eye_r = unit * (0.16 if cartoon_mode else 0.13)
    blinking = ((t % 3.4) > 3.26) and expression != "shocked"

    left_ex = head_cx + eye_shift - unit * 0.18
    right_ex = head_cx + eye_shift + unit * 0.18
    for ex in (left_ex, right_ex):
        if blinking:
            draw.line([(ex - eye_r, eye_y), (ex + eye_r, eye_y)], fill=ink, width=max(3, outline_w - 1))
        else:
            draw.ellipse((ex - eye_r, eye_y - eye_r * 1.12, ex + eye_r, eye_y + eye_r * 1.12), fill=(255, 255, 255), outline=ink, width=max(2, outline_w - 2))
            pr = max(3, int(unit * (0.05 if expression == "shocked" else 0.068)))
            px = ex + dir_sign * unit * 0.038
            py = eye_y + (unit * 0.035 if expression == "sad" else 0.0)
            draw.ellipse((px - pr, py - pr, px + pr, py + pr), fill=ink)
            draw.ellipse((px - pr * 0.45, py - pr * 0.55, px + pr * 0.05, py - pr * 0.05), fill=(255, 255, 255))

    if spec.accessory == "glasses":
        # Thin friendly round spectacles (NO thick black bandit rings!)
        gr = eye_r * 1.38
        frame_c = (71, 85, 105)
        fw = max(2, int(unit * 0.028))
        draw.ellipse((left_ex - gr, eye_y - gr, left_ex + gr, eye_y + gr), outline=frame_c, width=fw)
        draw.ellipse((right_ex - gr, eye_y - gr, right_ex + gr, eye_y + gr), outline=frame_c, width=fw)
        draw.line([(left_ex + gr, eye_y), (right_ex - gr, eye_y)], fill=frame_c, width=fw)

    # Eyebrows by expression
    brow_y = eye_y - eye_r * 1.55
    if expression in {"angry", "determined"}:
        draw.line([(left_ex - eye_r, brow_y - 3), (left_ex + eye_r * 0.8, brow_y + 7)], fill=ink, width=max(3, outline_w - 1))
        draw.line([(right_ex + eye_r, brow_y - 3), (right_ex - eye_r * 0.8, brow_y + 7)], fill=ink, width=max(3, outline_w - 1))
    elif expression in {"skeptical", "sad", "confused"}:
        draw.line([(left_ex - eye_r, brow_y + 6), (left_ex + eye_r * 0.8, brow_y - 3)], fill=ink, width=max(2, outline_w - 1))
        draw.line([(right_ex - eye_r * 0.8, brow_y - 3), (right_ex + eye_r, brow_y + 6)], fill=ink, width=max(2, outline_w - 1))
    elif expression in {"shocked", "excited"}:
        draw.arc((left_ex - eye_r, brow_y - 10, left_ex + eye_r, brow_y + 6), 200, 340, fill=ink, width=max(2, outline_w - 1))
        draw.arc((right_ex - eye_r, brow_y - 10, right_ex + eye_r, brow_y + 6), 200, 340, fill=ink, width=max(2, outline_w - 1))

    # 6. Audio-driven Lip-Synced Mouth (or Beak for birds!)
    mx = head_cx + eye_shift
    my = head_cy + unit * (0.28 if rig == "bear" else 0.24)
    viseme = lip.viseme if (talking and lip) else ("closed" if not talking else "mid")

    if rig in {"bird", "owl"}:
        beak_open = unit * (0.12 if (talking and viseme != "closed") else 0.02)
        draw.polygon([(mx - unit * 0.14, my - unit * 0.08), (mx + dir_sign * unit * 0.34, my), (mx - unit * 0.14, my + unit * 0.02)], fill=(245, 158, 11), outline=ink)
        draw.polygon([(mx - unit * 0.12, my + unit * 0.02), (mx + dir_sign * unit * 0.28, my + beak_open), (mx - unit * 0.12, my + unit * 0.10 + beak_open)], fill=(217, 119, 6), outline=ink)
    elif expression == "laughing":
        draw.chord((mx - unit * 0.20, my - unit * 0.12, mx + unit * 0.20, my + unit * 0.22), 0, 180, fill=(44, 20, 26), outline=ink, width=max(2, outline_w - 1))
    elif expression == "shocked" and viseme == "closed":
        draw.ellipse((mx - unit * 0.11, my - unit * 0.11, mx + unit * 0.11, my + unit * 0.14), fill=(44, 20, 26), outline=ink, width=max(2, outline_w - 1))
    elif talking and viseme != "closed":
        if viseme == "wide":
            draw.ellipse((mx - unit * 0.16, my - unit * 0.10, mx + unit * 0.16, my + unit * 0.16), fill=(52, 22, 28), outline=ink, width=max(2, outline_w - 1))
            draw.chord((mx - unit * 0.11, my + unit * 0.03, mx + unit * 0.11, my + unit * 0.15), 0, 180, fill=(224, 102, 114))
        elif viseme == "round":
            draw.ellipse((mx - unit * 0.10, my - unit * 0.10, mx + unit * 0.10, my + unit * 0.12), fill=(52, 22, 28), outline=ink, width=max(2, outline_w - 1))
        elif viseme == "mid":
            draw.ellipse((mx - unit * 0.14, my - unit * 0.07, mx + unit * 0.14, my + unit * 0.10), fill=(52, 22, 28), outline=ink, width=max(2, outline_w - 1))
        else:
            draw.ellipse((mx - unit * 0.11, my - unit * 0.04, mx + unit * 0.11, my + unit * 0.05), fill=(52, 22, 28), outline=ink, width=max(2, outline_w - 1))
    elif expression in {"sad", "angry", "skeptical", "confused"}:
        draw.arc((mx - unit * 0.16, my, mx + unit * 0.16, my + unit * 0.16), 200, 340, fill=ink, width=max(3, outline_w - 1))
    else:
        draw.arc((mx - unit * 0.16, my - unit * 0.08, mx + unit * 0.16, my + unit * 0.13), 15, 165, fill=ink, width=max(3, outline_w - 1))

    if cartoon_mode and expression in {"shocked", "excited", "laughing"}:
        for ray in (-35, 0, 35):
            rad = math.radians(-90 + ray)
            x1 = head_cx + math.cos(rad) * (head_r * 1.25)
            y1 = head_cy + math.sin(rad) * (head_r * 1.25)
            x2 = head_cx + math.cos(rad) * (head_r * 1.60)
            y2 = head_cy + math.sin(rad) * (head_r * 1.60)
            draw.line([(x1, y1), (x2, y2)], fill=(250, 198, 42), width=max(3, outline_w))


HOLD_REACH = 0.25  # a still prop this close (share of the stage width) to a character is in their hand


def held_in_hand(prop: PropBeat, hands: dict[str, tuple[float, float]], placed: dict[str, float],
                 sw: int, sh: int) -> PropBeat:
    """A phone or cup that stays put is drawn in its holder's front hand, wherever the pose puts the hand,
    instead of hanging in the air where the writer guessed the hand would be. The holder is the character
    the director named (attach_to), else the nearest one. Props that travel (handed over, thrown) keep their
    own path."""

    from app.modules.video_types.scene_director import _HELD

    if prop.kind not in _HELD or not hands or math.hypot(prop.to_x - prop.from_x, prop.to_y - prop.from_y) > 0.04:
        return prop
    if prop.attach_to in hands:
        holder = prop.attach_to  # the director named who holds it
    else:
        holder = min(placed, key=lambda cid: abs(placed[cid] - prop.from_x))
        if holder not in hands or abs(placed[holder] - prop.from_x) > HOLD_REACH:
            return prop
    hx, hy = hands[holder]
    x, y = hx / sw, (hy - min(sw, sh) * 0.012) / sh
    return prop.model_copy(update={"from_x": x, "to_x": x, "from_y": y, "to_y": y})


def draw_prop(draw: ImageDraw.ImageDraw, prop: PropBeat, sw: int, sh: int, pct: float, t: float) -> None:
    if pct < prop.trigger_at_pct:
        return
    local = _ease((pct - prop.trigger_at_pct) / max(0.08, 0.55))
    dist = math.hypot(prop.to_x - prop.from_x, prop.to_y - prop.from_y)
    arc_y = -math.sin(local * math.pi) * (sh * 0.032) if dist > 0.04 else 0.0
    x = (prop.from_x + (prop.to_x - prop.from_x) * local) * sw
    y = (prop.from_y + (prop.to_y - prop.from_y) * local) * sh + arc_y
    ink = (24, 26, 32)
    s = min(sw, sh) / 1450.0 * prop.scale  # crisp resolution-adaptive scale; staging grows props with the cast

    if prop.kind == "stethoscope":
        # Curved dark tube + metallic silver chestpiece
        draw.arc((x - 42 * s, y - 56 * s, x + 28 * s, y + 12 * s), 0, 190, fill=(51, 65, 85), width=max(5, int(7 * s)))
        draw.line([(x + 28 * s, y - 20 * s), (x + 56 * s, y + 10 * s)], fill=(51, 65, 85), width=max(5, int(7 * s)))
        draw.ellipse((x + 40 * s, y - 4 * s, x + 76 * s, y + 32 * s), fill=(203, 213, 225), outline=ink, width=4)
        draw.ellipse((x + 49 * s, y + 5 * s, x + 67 * s, y + 23 * s), fill=(56, 189, 248))

    elif prop.kind == "prescription":
        # Crisp white prescription paper with lines + tiny carrot sketch!
        pw, ph = 46 * s, 58 * s
        draw.rounded_rectangle((x - pw, y - ph, x + pw, y + ph), radius=int(8 * s), fill=(252, 250, 242), outline=ink, width=4)
        # Red clinic cross header
        draw.line([(x - 24 * s, y - 34 * s), (x - 8 * s, y - 34 * s)], fill=(220, 38, 38), width=4)
        draw.line([(x - 16 * s, y - 42 * s), (x - 16 * s, y - 26 * s)], fill=(220, 38, 38), width=4)
        # Written prescription lines
        for ly in (-16, -2, 12):
            draw.line([(x - 28 * s, y + ly * s), (x + 26 * s, y + ly * s)], fill=(71, 85, 105), width=3)
        # Cute little carrot drawing on the prescription
        draw.polygon([(x - 10 * s, y + 24 * s), (x + 12 * s, y + 24 * s), (x + 1 * s, y + 48 * s)], fill=(249, 115, 22), outline=ink)
        draw.line([(x + 1 * s, y + 24 * s), (x - 6 * s, y + 15 * s)], fill=(22, 163, 74), width=3)
        draw.line([(x + 1 * s, y + 24 * s), (x + 8 * s, y + 15 * s)], fill=(22, 163, 74), width=3)

    elif prop.kind == "carrot":
        # Bright orange tapered carrot with leafy green top!
        bob = math.sin(t * 9.0) * 6 * s
        cy = y + bob
        draw.polygon(
            [(x - 20 * s, cy - 30 * s), (x + 20 * s, cy - 30 * s), (x + 2 * s, cy + 54 * s)],
            fill=(249, 115, 22), outline=ink,
        )
        # Carrot ridges
        draw.line([(x - 12 * s, cy - 12 * s), (x + 4 * s, cy - 12 * s)], fill=(194, 65, 12), width=3)
        draw.line([(x - 6 * s, cy + 8 * s), (x + 8 * s, cy + 8 * s)], fill=(194, 65, 12), width=3)
        # Leafy green crown
        draw.polygon([(x, cy - 30 * s), (x - 24 * s, cy - 62 * s), (x - 4 * s, cy - 52 * s)], fill=(34, 197, 94), outline=(22, 101, 52))
        draw.polygon([(x, cy - 30 * s), (x + 24 * s, cy - 62 * s), (x + 4 * s, cy - 52 * s)], fill=(22, 163, 74), outline=(22, 101, 52))
        draw.polygon([(x, cy - 30 * s), (x - 8 * s, cy - 68 * s), (x + 8 * s, cy - 68 * s)], fill=(74, 222, 128), outline=(22, 101, 52))

    elif prop.kind == "medicine":
        draw.rounded_rectangle((x - 24 * s, y - 34 * s, x + 24 * s, y + 34 * s), radius=int(8 * s), fill=(248, 250, 252), outline=ink, width=4)
        draw.rectangle((x - 16 * s, y - 46 * s, x + 16 * s, y - 32 * s), fill=(56, 189, 248), outline=ink, width=3)
        draw.line([(x - 12 * s, y), (x + 12 * s, y)], fill=(220, 38, 38), width=5)
        draw.line([(x, y - 12 * s), (x, y + 12 * s)], fill=(220, 38, 38), width=5)

    elif prop.kind == "bird_injured":
        # Small sky-blue injured bird on ground with tiny bandage on wing
        breathe = math.sin(t * 4.5) * 3 * s
        draw.ellipse((x - 38 * s, y - 22 * s + breathe, x + 38 * s, y + 26 * s), fill=(56, 189, 248), outline=ink, width=4)
        draw.ellipse((x + 16 * s, y - 40 * s + breathe, x + 56 * s, y - 2 * s + breathe), fill=(56, 189, 248), outline=ink, width=4)
        # Beak & sad eye
        draw.polygon([(x + 52 * s, y - 24 * s + breathe), (x + 74 * s, y - 18 * s + breathe), (x + 52 * s, y - 12 * s + breathe)], fill=(245, 158, 11), outline=ink)
        draw.ellipse((x + 34 * s, y - 28 * s + breathe, x + 44 * s, y - 18 * s + breathe), fill=ink)
        # White bandage strip on wing
        draw.rounded_rectangle((x - 18 * s, y - 8 * s + breathe, x + 14 * s, y + 8 * s + breathe), radius=4, fill=(252, 250, 242), outline=ink, width=2)

    elif prop.kind == "nest":
        draw.chord((x - 52 * s, y - 22 * s, x + 52 * s, y + 36 * s), 0, 180, fill=(146, 98, 54), outline=ink, width=4)
        draw.ellipse((x - 46 * s, y - 10 * s, x + 46 * s, y + 12 * s), fill=(112, 72, 38), outline=ink, width=3)

    elif prop.kind == "bandage":
        draw.rounded_rectangle((x - 36 * s, y - 14 * s, x + 36 * s, y + 14 * s), radius=int(10 * s), fill=(245, 214, 178), outline=ink, width=3)
        draw.rectangle((x - 12 * s, y - 10 * s, x + 12 * s, y + 10 * s), fill=(252, 250, 246), outline=(180, 150, 120), width=2)

    elif prop.kind == "clipboard":
        draw.rounded_rectangle((x - 32 * s, y - 42 * s, x + 32 * s, y + 42 * s), radius=int(6 * s), fill=(168, 118, 68), outline=ink, width=4)
        draw.rectangle((x - 24 * s, y - 30 * s, x + 24 * s, y + 32 * s), fill=(252, 250, 246), outline=ink, width=2)
        draw.rounded_rectangle((x - 14 * s, y - 48 * s, x + 14 * s, y - 32 * s), radius=4, fill=(148, 163, 184), outline=ink, width=3)

    elif prop.kind == "flower":
        # Real colorful flower with stem & petals (NOT a yellow orb!)
        draw.line([(x, y + 8 * s), (x, y + 48 * s)], fill=(22, 163, 74), width=max(4, int(5 * s)))
        for ang in range(0, 360, 60):
            rad = math.radians(ang)
            px = x + math.cos(rad) * 18 * s
            py = y + math.sin(rad) * 18 * s
            draw.ellipse((px - 12 * s, py - 12 * s, px + 12 * s, py + 12 * s), fill=(244, 114, 182), outline=ink, width=2)
        draw.ellipse((x - 11 * s, y - 11 * s, x + 11 * s, y + 11 * s), fill=(250, 204, 21), outline=ink, width=2)

    elif prop.kind == "apple":
        draw.ellipse((x - 24 * s, y - 22 * s, x + 24 * s, y + 26 * s), fill=(220, 38, 38), outline=ink, width=4)
        draw.line([(x, y - 22 * s), (x + 4 * s, y - 38 * s)], fill=(96, 62, 34), width=4)
        draw.ellipse((x + 2 * s, y - 38 * s, x + 22 * s, y - 24 * s), fill=(34, 197, 94), outline=ink, width=2)

    elif prop.kind == "gift":
        draw.rounded_rectangle((x - 30 * s, y - 26 * s, x + 30 * s, y + 28 * s), radius=6, fill=(239, 68, 68), outline=ink, width=4)
        draw.rectangle((x - 7 * s, y - 26 * s, x + 7 * s, y + 28 * s), fill=(250, 204, 21))
        draw.rectangle((x - 30 * s, y - 6 * s, x + 30 * s, y + 8 * s), fill=(250, 204, 21))

    elif prop.kind == "lightbulb":
        glow = (30 + math.sin(t * 14) * 5) * s
        draw.ellipse((x - glow, y - glow, x + glow, y + glow), fill=(255, 240, 148), outline=(245, 182, 34), width=4)
        draw.rectangle((x - 10 * s, y + 20 * s, x + 10 * s, y + 34 * s), fill=(156, 162, 174), outline=ink, width=3)

    elif prop.kind == "exclamation":
        draw.rounded_rectangle((x - 10 * s, y - 48 * s, x + 10 * s, y + 4 * s), radius=6, fill=(238, 68, 68), outline=ink, width=4)
        draw.ellipse((x - 10 * s, y + 14 * s, x + 10 * s, y + 34 * s), fill=(238, 68, 68), outline=ink, width=4)

    elif prop.kind == "heart":
        r = (16 + math.sin(t * 10) * 2) * s
        draw.ellipse((x - r * 1.3, y - r, x, y + r * 0.4), fill=(236, 72, 108))
        draw.ellipse((x, y - r, x + r * 1.3, y + r * 0.4), fill=(236, 72, 108))
        draw.polygon([(x - r * 1.25, y), (x + r * 1.25, y), (x, y + r * 1.7)], fill=(236, 72, 108))

    elif prop.kind == "book":
        draw.rounded_rectangle((x - 28 * s, y - 22 * s, x + 28 * s, y + 22 * s), radius=5, fill=(56, 132, 214), outline=ink, width=4)
        draw.line([(x, y - 20 * s), (x, y + 20 * s)], fill=(248, 244, 232), width=4)

    elif prop.kind == "phone":
        draw.rounded_rectangle((x - 16 * s, y - 28 * s, x + 16 * s, y + 28 * s), radius=6, fill=(38, 44, 58), outline=ink, width=4)
        draw.rectangle((x - 11 * s, y - 20 * s, x + 11 * s, y + 18 * s), fill=(112, 206, 250))

    elif prop.kind == "cup":
        draw.rounded_rectangle((x - 18 * s, y - 18 * s, x + 18 * s, y + 20 * s), radius=6, fill=(245, 242, 236), outline=ink, width=4)
        draw.arc((x + 12 * s, y - 10 * s, x + 30 * s, y + 10 * s), 270, 90, fill=ink, width=4)

    elif prop.kind == "laptop":
        draw.rounded_rectangle((x - 32 * s, y - 22 * s, x + 32 * s, y + 14 * s), radius=4, fill=(182, 192, 206), outline=ink, width=4)
        draw.polygon([(x - 40 * s, y + 24 * s), (x + 40 * s, y + 24 * s), (x + 32 * s, y + 14 * s), (x - 32 * s, y + 14 * s)], fill=(142, 152, 168), outline=ink)

    elif prop.kind == "arrow":
        draw.line([(x - 75 * s, y), (x + 45 * s, y)], fill=(78, 56, 36), width=8)
        draw.polygon([(x + 45 * s, y - 14 * s), (x + 78 * s, y), (x + 45 * s, y + 14 * s)], fill=(216, 220, 226), outline=ink)

    elif prop.kind == "speech_bubble" and prop.label:
        font = load_font(30, prop.label)
        box = draw.textbbox((0, 0), prop.label, font=font)
        bw, bh = (box[2] - box[0]) + 40, (box[3] - box[1]) + 24
        draw.rounded_rectangle((x - bw / 2, y - bh, x + bw / 2, y), radius=18, fill=(255, 255, 255), outline=ink, width=4)
        draw.text((x - (box[2] - box[0]) / 2, y - bh + 10), prop.label, font=font, fill=ink)

    elif prop.kind == "paper":
        # A sheet with a doodle and lines: a letter, sketch or poster (no text, so it reads in any language).
        draw.polygon([(x - 34 * s, y - 44 * s), (x + 26 * s, y - 44 * s), (x + 38 * s, y - 32 * s), (x + 38 * s, y + 44 * s), (x - 34 * s, y + 44 * s)],
                     fill=(252, 250, 242), outline=ink)
        draw.polygon([(x + 26 * s, y - 44 * s), (x + 26 * s, y - 32 * s), (x + 38 * s, y - 32 * s)], fill=(226, 222, 210), outline=ink)
        draw.ellipse((x - 20 * s, y - 30 * s, x + 4 * s, y - 6 * s), outline=(220, 38, 38), width=3)
        for ly in (8, 20, 32):
            draw.line([(x - 24 * s, y + ly * s), (x + 26 * s, y + ly * s)], fill=(100, 116, 139), width=3)
    elif prop.kind == "pencil":
        # A tilted yellow pencil (also stands for a pen, crayon, brush or wand); "magic" ones sparkle at the tip.
        ang = math.radians(-72)  # nearly upright, like the carrot: stays beside the face, never across it
        ca, sa = math.cos(ang), math.sin(ang)

        def pt(u: float, v: float) -> tuple[float, float]:
            return (x + (u * ca - v * sa) * s, y + (u * sa + v * ca) * s)

        draw.polygon([pt(-46, -8), pt(30, -8), pt(30, 8), pt(-46, 8)], fill=(250, 204, 21), outline=ink)
        draw.line([pt(-46, 0), pt(30, 0)], fill=(234, 179, 8), width=max(2, int(3 * s)))
        draw.polygon([pt(-58, -8), pt(-46, -8), pt(-46, 8), pt(-58, 8)], fill=(244, 114, 182), outline=ink)  # eraser
        draw.polygon([pt(30, -8), pt(54, 0), pt(30, 8)], fill=(245, 222, 179), outline=ink)  # sharpened wood
        draw.polygon([pt(46, -3), pt(54, 0), pt(46, 3)], fill=ink)  # lead
        if "magic" in prop.label.lower() or "जादु" in prop.label:
            glow = 0.5 + 0.5 * math.sin(t * 7)
            tx, ty = pt(60, 0)
            for i in range(4):
                a = math.radians(i * 45 + t * 40)
                r = (10 + 8 * glow) * s
                draw.line([(tx - r * math.cos(a), ty - r * math.sin(a)), (tx + r * math.cos(a), ty + r * math.sin(a))],
                          fill=(255, 236, 140), width=max(2, int(3 * s)))
    elif prop.kind == "bottle":
        glint = 0.5 + 0.5 * math.sin(t * 5)
        draw.rounded_rectangle((x - 22 * s, y - 20 * s, x + 22 * s, y + 42 * s), radius=int(12 * s), fill=(110, 200, 190), outline=ink, width=4)
        draw.rectangle((x - 9 * s, y - 42 * s, x + 9 * s, y - 20 * s), fill=(170, 225, 220), outline=ink, width=3)
        draw.rectangle((x - 12 * s, y - 52 * s, x + 12 * s, y - 42 * s), fill=(146, 98, 54), outline=ink, width=3)
        draw.line([(x - 12 * s, y - 8 * s), (x - 12 * s, y + 24 * s)], fill=(255, 255, int(200 + 55 * glint)), width=4)
    elif prop.kind == "basket":
        draw.arc((x - 30 * s, y - 50 * s, x + 30 * s, y + 10 * s), 180, 360, fill=(146, 98, 54), width=max(5, int(6 * s)))
        draw.polygon([(x - 44 * s, y - 16 * s), (x + 44 * s, y - 16 * s), (x + 32 * s, y + 30 * s), (x - 32 * s, y + 30 * s)], fill=(196, 140, 78), outline=ink)
        for lx in (-24, -8, 8, 24):
            draw.line([(x + lx * s, y - 16 * s), (x + lx * 0.8 * s, y + 30 * s)], fill=(146, 98, 54), width=3)
        draw.ellipse((x - 30 * s, y - 30 * s, x - 6 * s, y - 10 * s), fill=(220, 38, 38), outline=ink, width=2)
        draw.ellipse((x + 2 * s, y - 32 * s, x + 26 * s, y - 12 * s), fill=(250, 204, 21), outline=ink, width=2)
    elif prop.kind == "food":
        draw.ellipse((x - 40 * s, y + 2 * s, x + 40 * s, y + 22 * s), fill=(241, 245, 249), outline=ink, width=3)
        draw.chord((x - 30 * s, y - 26 * s, x + 30 * s, y + 18 * s), 180, 360, fill=(234, 179, 8), outline=ink, width=3)
        for dx in (-14, 0, 14):
            draw.ellipse((x + (dx - 4) * s, y - 14 * s, x + (dx + 4) * s, y - 6 * s), fill=(220, 38, 38))
        steam = math.sin(t * 6) * 4 * s
        draw.arc((x - 10 * s + steam, y - 52 * s, x + 6 * s + steam, y - 28 * s), 90, 270, fill=(203, 213, 225), width=3)
    elif prop.kind == "bag":
        draw.rounded_rectangle((x - 30 * s, y - 24 * s, x + 30 * s, y + 34 * s), radius=int(12 * s), fill=(37, 99, 235), outline=ink, width=4)
        draw.arc((x - 16 * s, y - 46 * s, x + 16 * s, y - 10 * s), 180, 360, fill=ink, width=5)
        draw.rounded_rectangle((x - 18 * s, y + 2 * s, x + 18 * s, y + 24 * s), radius=6, fill=(59, 130, 246), outline=ink, width=3)
    elif prop.kind == "key":
        draw.ellipse((x - 34 * s, y - 16 * s, x - 2 * s, y + 16 * s), fill=(250, 204, 21), outline=ink, width=4)
        draw.ellipse((x - 24 * s, y - 6 * s, x - 12 * s, y + 6 * s), fill=(120, 90, 30))
        draw.rectangle((x - 2 * s, y - 5 * s, x + 40 * s, y + 5 * s), fill=(250, 204, 21), outline=ink, width=3)
        draw.rectangle((x + 26 * s, y + 5 * s, x + 32 * s, y + 16 * s), fill=(250, 204, 21), outline=ink, width=2)
    elif prop.kind == "umbrella":
        draw.chord((x - 52 * s, y - 50 * s, x + 52 * s, y + 10 * s), 180, 360, fill=(236, 72, 153), outline=ink, width=4)
        draw.line([(x, y - 20 * s), (x, y + 44 * s)], fill=ink, width=5)
        draw.arc((x, y + 34 * s, x + 18 * s, y + 52 * s), 0, 180, fill=ink, width=5)
    elif prop.kind == "plant":
        draw.polygon([(x - 22 * s, y + 8 * s), (x + 22 * s, y + 8 * s), (x + 16 * s, y + 40 * s), (x - 16 * s, y + 40 * s)], fill=(194, 104, 54), outline=ink)
        sway = math.sin(t * 2.5) * 4 * s
        draw.line([(x, y + 8 * s), (x + sway, y - 30 * s)], fill=(22, 163, 74), width=5)
        draw.ellipse((x - 30 * s + sway, y - 34 * s, x - 2 * s + sway, y - 14 * s), fill=(34, 197, 94), outline=ink, width=2)
        draw.ellipse((x + 2 * s + sway, y - 46 * s, x + 30 * s + sway, y - 26 * s), fill=(74, 222, 128), outline=ink, width=2)
    elif prop.kind == "lamp":
        # A diya: clay bowl with a flickering flame.
        draw.chord((x - 30 * s, y - 14 * s, x + 30 * s, y + 22 * s), 0, 180, fill=(194, 104, 54), outline=ink, width=4)
        flick = 1.0 + 0.15 * math.sin(t * 20)
        draw.polygon([(x - 8 * s, y + 2 * s), (x, y - 30 * s * flick), (x + 8 * s, y + 2 * s)], fill=(251, 146, 60))
        draw.polygon([(x - 4 * s, y + 2 * s), (x, y - 16 * s * flick), (x + 4 * s, y + 2 * s)], fill=(254, 240, 138))
    elif prop.kind == "ball":
        bounce = abs(math.sin(t * 6)) * 14 * s
        draw.ellipse((x - 22 * s, y - 22 * s - bounce, x + 22 * s, y + 22 * s - bounce), fill=(239, 68, 68), outline=ink, width=4)
        draw.arc((x - 22 * s, y - 8 * s - bounce, x + 22 * s, y + 8 * s - bounce), 0, 180, fill=(255, 255, 255), width=3)
    elif prop.kind == "box":
        draw.rectangle((x - 32 * s, y - 20 * s, x + 32 * s, y + 32 * s), fill=(196, 150, 96), outline=ink, width=4)
        draw.polygon([(x - 32 * s, y - 20 * s), (x - 20 * s, y - 34 * s), (x + 44 * s, y - 34 * s), (x + 32 * s, y - 20 * s)], fill=(216, 172, 116), outline=ink)
        draw.line([(x - 6 * s, y - 20 * s), (x + 6 * s, y - 34 * s)], fill=(146, 98, 54), width=4)
    elif prop.kind == "coin":
        spin = abs(math.cos(t * 4))
        cw = max(4 * s, 22 * s * spin)
        draw.ellipse((x - cw, y - 22 * s, x + cw, y + 22 * s), fill=(250, 204, 21), outline=(161, 98, 7), width=4)
        if spin > 0.4:
            draw.ellipse((x - cw * 0.55, y - 12 * s, x + cw * 0.55, y + 12 * s), outline=(202, 138, 4), width=3)
    elif prop.kind in {"star", "spark"}:
        size = (26 if prop.kind == "star" else 16) * s * (1.0 + 0.1 * math.sin(t * 8))
        pts = []
        for j in range(10):
            ang = -math.pi / 2 + j * math.pi / 5
            rr = size if j % 2 == 0 else size * 0.45
            pts.append((x + math.cos(ang) * rr, y + math.sin(ang) * rr))
        draw.polygon(pts, fill=(250, 204, 21), outline=ink)
    elif prop.kind == "warning":
        draw.polygon([(x, y - 40 * s), (x + 40 * s, y + 28 * s), (x - 40 * s, y + 28 * s)], fill=(250, 204, 21), outline=ink)
        draw.rounded_rectangle((x - 5 * s, y - 18 * s, x + 5 * s, y + 8 * s), radius=3, fill=ink)
        draw.ellipse((x - 5 * s, y + 13 * s, x + 5 * s, y + 22 * s), fill=ink)
    elif prop.kind == "label_pin":
        draw.ellipse((x - 16 * s, y - 40 * s, x + 16 * s, y - 8 * s), fill=(239, 68, 68), outline=ink, width=4)
        draw.polygon([(x - 12 * s, y - 16 * s), (x + 12 * s, y - 16 * s), (x, y + 12 * s)], fill=(239, 68, 68), outline=ink)
        draw.ellipse((x - 6 * s, y - 30 * s, x + 6 * s, y - 18 * s), fill=(255, 255, 255))
    elif prop.kind == "desk":
        draw.rectangle((x - 70 * s, y - 10 * s, x + 70 * s, y + 4 * s), fill=(146, 98, 54), outline=ink, width=4)
        draw.rectangle((x - 62 * s, y + 4 * s, x - 52 * s, y + 60 * s), fill=(120, 80, 44), outline=ink, width=3)
        draw.rectangle((x + 52 * s, y + 4 * s, x + 62 * s, y + 60 * s), fill=(120, 80, 44), outline=ink, width=3)
    elif prop.kind == "chair":
        draw.rectangle((x - 26 * s, y - 50 * s, x - 18 * s, y + 10 * s), fill=(180, 83, 9), outline=ink, width=3)
        draw.rectangle((x - 26 * s, y + 2 * s, x + 26 * s, y + 12 * s), fill=(194, 104, 54), outline=ink, width=3)
        for lx in (-24, 18):
            draw.rectangle((x + lx * s, y + 12 * s, x + (lx + 6) * s, y + 50 * s), fill=(146, 98, 54), outline=ink, width=2)
    # Anything else (an unknown kind, an empty speech bubble) is not drawn: no placeholder orbs.


def _default_actors(scene: Scene, scene_index: int, cast: dict[str, CharacterSpec]) -> list[ActorBeat]:
    if scene.actors:
        return scene.actors
    lead = next(iter(cast.values()), CharacterSpec(id="hero", name="Aarav", rig_type="human"))
    expressions = ("excited", "confused", "determined", "shocked", "proud", "happy")
    poses = ("walk", "talk", "run", "jump", "celebrate", "wave")
    return [
        ActorBeat(
            character_id=lead.id,
            x=0.34 if scene_index % 2 == 0 else 0.54,
            target_x=0.50 if scene_index % 2 == 0 else 0.42,
            y=0.70,
            scale=1.0,
            facing="right" if scene_index % 2 == 0 else "left",
            pose=poses[scene_index % len(poses)],
            expression=expressions[scene_index % len(expressions)],
            talking=True,
        )
    ]


def scene_camera(scene: Scene) -> CameraKeyframes:
    return scene.camera or CameraKeyframes(
        start_x=0.47 if scene.motion == "pan_left" else 0.50,
        start_y=0.54,
        start_zoom=1.02 if scene.motion != "zoom_out" else 1.14,
        end_x=0.54 if scene.motion == "pan_left" else 0.50,
        end_y=0.52,
        end_zoom=1.12 if scene.motion == "zoom_in" else 1.02,
    )


def scene_shots(scene: Scene, scene_index: int, frames: int, config: RenderConfig, cast: dict[str, CharacterSpec],
                speech: list[dict] | None = None):
    """The shots this engine cuts a scene into (the storyboard shows the same ones).

    speech: the voice's line timings; shots then cut exactly when a new speaker starts."""

    from app.modules.video_rendering.shots import Cam, plan_shots

    cam = scene_camera(scene)
    return plan_shots(
        scene, _default_actors(scene, scene_index, cast), frames, config.fps, config.width, config.height,
        establishing=(Cam(cam.start_x, cam.start_y, cam.start_zoom), Cam(cam.end_x, cam.end_y, cam.end_zoom)),
        target_s=config.shot_seconds, mode=config.shot_pacing, opening=scene_index == 0, speech=speech,
        captions_top=config.caption_band == "top",
    )


def render_puppet_scene(
    *,
    ffmpeg: str,
    out_path: Path,
    scene: Scene,
    scene_index: int,
    frames: int,
    config: RenderConfig,
    cast: dict[str, CharacterSpec],
    stage_bg: Image.Image,
    bg_spec: StageBackground | None = None,
    voice_path: Path | str | None = None,
    title_text: str = "",
    hook_banner: str = "",
    episode_start_s: float = 0.0,
    cartoon_mode: bool = False,
    background_image: Path | None = None,
    capture: list[int] | None = None,
    sprites=None,
    toon_heads: tuple[str, ...] | None = None,
    toon_style: str = "toon",
    speech: dict | None = None,
) -> list[Image.Image] | None:
    """Render one articulated 2D or Cartoon animated scene directly into an H.264 clip.

    background_image: a painted place (storybook format) used instead of the drawn stage; the drawn
    sky, clouds and other procedural scenery are then left out.
    capture: frame numbers to return as pictures instead of encoding a clip (storyboard thumbnails).
    sprites: a SpriteBook; cast members with a painted sprite set are drawn from it (cutout animation).
    toon_heads: the template draws people with the toon rig (engines/toon_rig.py), using these head shapes.
    toon_style: how the toon rig draws ("toon" or "doodle").
    speech: {"segments": [{speaker, start, end}], "words": [{word, start, end}]} of this scene's voice: only
    the character speaking moves their mouth, shaped by the sounds of the words."""
    from app.modules.video_rendering.engines import toon_rig

    w, h, fps = config.width, config.height, config.fps
    sw, sh = stage_bg.size
    actors = _default_actors(scene, scene_index, cast)
    riders = rider_ids(scene.props)
    actor_by_id = {a.character_id: a for a in actors}
    legacy_props = [p for p in scene.props if not is_entity_prop(p)]
    lips = analyze_wav_lipsync(voice_path if capture is None else None, frames, fps)
    by_speaker = bool(speech and speech.get("segments")) and capture is None
    if by_speaker:
        lips = speech_lipsync(lips, speech["segments"], speech.get("words") or [], fps)

    # Line-by-line acting needs to know who says what, when (only with the real voice track).
    segments_for_acting = speech["segments"] if by_speaker else None
    scene_seconds = frames / max(1, fps)

    def speaking(cid: str, scripted: bool, frame_lip: LipFrame) -> bool:
        """Talking on this frame: the voice says who speaks when; without it the script's flag decides."""
        return frame_lip.speaker == cid if by_speaker else scripted
    cam = scene_camera(scene)
    from app.modules.video_rendering.shots import camera_at, supersample_for

    shots = scene_shots(scene, scene_index, frames, config, cast, speech["segments"] if by_speaker else None)
    # Each shot is drawn on a stage sized for its zoom: close-ups are drawn large (sharp), wide shots stay cheap.
    # All positions are normalised, so the same scene draws identically at any stage size.
    stages: dict[float, Image.Image] = {1.0: stage_bg}

    painted = background_image is not None and Path(background_image).is_file()

    def stage_for(zoom: float) -> Image.Image:
        factor = supersample_for(zoom)
        if factor not in stages:
            stages[factor] = build_stage_background(int(w * factor), int(h * factor), bg_spec,
                                                    custom_image=background_image if painted else None)
        return stages[factor]

    shot_stage = {shot.start: stage_for(max(shot.begin.zoom, shot.finish.zoom)) for shot in shots}
    resolved_title = title_text or hook_banner
    bg_elems = {e.lower() for e in (bg_spec.elements if bg_spec else [])}
    has_desk_setting = (
        "desk" in bg_elems
        or "desk" in (scene.visual_prompt + " " + scene.setting_description).lower()
        or "मेज" in (scene.setting_description + " " + scene.action_description)
        or (bg_spec is not None and bg_spec.theme in {"forest_clinic", "clinic", "office", "classroom"})
    )

    # A home with a sofa seats people in an armchair that goes with it.
    from app.modules.video_rendering.engines.doodle_stage import _PIECE_WORDS, fabric_for

    place_text = " ".join([*(bg_spec.elements if bg_spec else []), bg_spec.description if bg_spec else "",
                           scene.setting_description, scene.action_description]).lower()
    soft_seat = any(word in place_text for word in _PIECE_WORDS["sofa"])
    seat_fabric = tuple(int(c * 0.8 + 255 * 0.2) for c in fabric_for(bg_spec.id if bg_spec else "default"))

    command = [
        ffmpeg, "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{w}x{h}", "-r", str(fps), "-i", "pipe:0",
        "-frames:v", str(frames),
        *h264_args(ffmpeg, config.ffmpeg_preset, config.ffmpeg_crf),
        "-pix_fmt", "yuv420p", "-an", str(out_path),
    ]
    captured: list[Image.Image] = []
    proc = None if capture is not None else subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for f in (capture if capture is not None else range(frames)):
            pct = f / max(frames - 1, 1)
            eased = _ease(pct)
            t = f / max(1, fps)
            lip = lips[min(f, len(lips) - 1)]

            _shot, view, _cut = camera_at(shots, f)
            base = shot_stage[_shot.start]
            sw, sh = base.size
            k = sw / (w * 1.35)
            stage = base.copy()
            draw = ImageDraw.Draw(stage)

            # 1. Living animated background elements, then story landmarks (finish line, ramp, house...)
            if not painted:
                draw_environment_motion(draw, sw, sh, bg_spec, t + scene_index * 1.7)
            draw_entities_behind(draw, scene.props, sw, sh, pct, t)

            # 2. Grounded furniture behind seated characters + Articulated characters (sorted back-to-front by y)
            hands: dict[str, tuple[float, float]] = {}
            placed: dict[str, float] = {}
            for actor in sorted(actors, key=lambda a: a.y):
                if actor.character_id in riders:
                    continue  # drawn inside their vehicle below
                spec = cast.get(actor.character_id) or CharacterSpec(id=actor.character_id, name=actor.character_id)
                ax = actor.x + ((actor.target_x - actor.x) * eased if actor.target_x is not None else 0.0)
                ay = actor.y + ((actor.target_y - actor.y) * eased if actor.target_y is not None else 0.0)
                acted = act(actor.character_id, actor.pose, actor.expression, t, segments_for_acting)
                facing = actor.facing
                if actor.entrance or actor.exit:
                    moved = movement_at(actor.character_id, ax, actor.entrance, actor.exit, t, scene_seconds,
                                        segments_for_acting)
                    if moved.moving:
                        ax, facing = moved.x, moved.facing or facing
                        acted = Acting(moved.pose or acted.pose, acted.expression)
                if actor.pose == "sit":
                    _draw_seat_and_desk(draw, ax * sw, ay * sh, actor.scale, actor.facing,
                                        draw_desk=(has_desk_setting and len(actors) == 1 and not soft_seat), soft=soft_seat,
                                        fabric=seat_fabric)
                if sprites is not None and sprites.has(actor.character_id):
                    draw_sprite_actor(
                        stage, sprites, actor.character_id, ax * sw, ay * sh, actor.scale,
                        acted.pose, acted.expression, facing, t, speaking(actor.character_id, actor.talking, lip), lip.openness,
                    )
                    continue
                if toon_heads and toon_rig.supports(spec):
                    sprite = toon_rig.draw_toon(stage, ax * sw, ay * sh, actor.scale, spec, acted.pose, acted.expression,
                                                facing, t, speaking(actor.character_id, actor.talking, lip),
                                                lip.openness, heads=toon_heads, style=toon_style, viseme=lip.viseme)
                    placed[actor.character_id] = ax
                    if sprite is not None and sprite.hand is not None:
                        hands[actor.character_id] = (ax * sw + sprite.hand[0], ay * sh + sprite.hand[1])
                    continue
                draw_character(
                    draw, ax * sw, ay * sh, actor.scale, spec,
                    acted.pose, acted.expression, facing, t, speaking(actor.character_id, actor.talking, lip),
                    lip=lip, cartoon_mode=cartoon_mode,
                )

            # 3. Animated story props (drawn in foreground so hand-held/passed props stay clearly visible!)
            for prop in legacy_props:
                draw_prop(draw, held_in_hand(prop, hands, placed, sw, sh), sw, sh, pct, t)

            # 3b. Story entities: vehicles (with their riders), objects and effects that follow them
            def draw_rider(cid: str, rx: float, ry: float, runit: float, facing: str, _lip=lip, _t=t) -> None:
                beat = actor_by_id.get(cid)
                if sprites is not None and sprites.has(cid):
                    draw_sprite_rider(stage, sprites, cid, rx, ry, runit, facing,
                                      beat.expression if beat else "determined", speaking(cid, bool(beat and beat.talking), _lip),
                                      _lip.openness, _t)
                    return
                spec = cast.get(cid) or CharacterSpec(id=cid, name=cid)
                if toon_heads and toon_rig.supports(spec):  # the rider looks like everyone else in the episode
                    toon_rig.draw_toon(stage, rx, ry, runit / (min(sw, sh) * 0.115), spec, "sit",
                                       beat.expression if beat else "determined", facing, _t,
                                       speaking(cid, bool(beat and beat.talking), _lip), _lip.openness, heads=toon_heads, style=toon_style)
                    return
                draw_character(
                    draw, rx, ry, runit / (min(sw, sh) * 0.115), spec,
                    "sit", beat.expression if beat else "determined", facing, _t,
                    speaking(cid, bool(beat and beat.talking), _lip), lip=_lip, cartoon_mode=cartoon_mode,
                )

            draw_entities_front(draw, scene.props, sw, sh, pct, t, rider=draw_rider)

            # 4. Dynamic 2D camera with transition entry (whip_pan / zoom_punch)
            zoom = view.zoom
            cx = view.x * sw
            cy = view.y * sh
            if scene.transition_in == "whip_pan" and f < int(fps * 0.22):
                pan_p = 1.0 - _ease(f / max(1, int(fps * 0.22)))
                cx += pan_p * sw * 0.14
            elif scene.transition_in == "zoom_punch" and f < int(fps * 0.18):
                punch_p = 1.0 - _ease(f / max(1, int(fps * 0.18)))
                zoom += punch_p * 0.24
            if cam.shake > 0:
                cx += math.sin(f * 1.9) * 14 * k * cam.shake
                cy += math.cos(f * 2.3) * 14 * k * cam.shake

            vw = min(sw, max(64, int(w * k / zoom * 1.25)))
            vh = min(sh, max(64, int(h * k / zoom * 1.25)))
            left = max(0, min(sw - vw, int(cx - vw / 2)))
            top = max(0, min(sh - vh, int(cy - vh / 2)))
            cropped = camera_view(stage, (left, top, left + vw, top + vh), (w, h))

            if scene.transition_in == "fade" and f < int(fps * 0.25):
                fade_a = _ease(f / max(1, int(fps * 0.25)))
                black = Image.new("RGB", (w, h), (10, 12, 18))
                cropped = Image.blend(black, cropped, fade_a)

            # 5. Unified opt-in overlays (OFF by default!)
            apply_overlays(
                cropped,
                config=config,
                subtitle_text=scene.narration,
                title_text=resolved_title,
                on_screen_text=scene.on_screen_text,
                elapsed_episode_s=episode_start_s + t,
                scene_pct=pct,
            )
            if proc is None:
                captured.append(cropped)
                continue
            proc.stdin.write(cropped.tobytes())
        if proc is None:
            return captured
        proc.stdin.close()
        stderr = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
        if proc.wait(timeout=180) != 0:
            raise RuntimeError(stderr[-600:] or "2D animation ffmpeg encode failed")
        return None
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()


def _draw_trunk(draw, head_cx: float, head_cy: float, head_r: float, dir_sign: float, t: float,
                fur, ink, outline_w: int) -> None:
    """An outlined, tapering trunk that hangs from the face and curls forward at the tip, swaying gently.

    (A plain fur-coloured line vanished against the body, so the elephant looked trunkless.)"""
    sway = math.sin(t * 3.2) * 0.18
    p0 = (head_cx + dir_sign * head_r * 0.05, head_cy + head_r * 0.05)
    p1 = (head_cx + dir_sign * head_r * (0.25 + sway * 0.4), head_cy + head_r * 1.85)
    p2 = (head_cx + dir_sign * head_r * (1.05 + sway), head_cy + head_r * (1.45 - sway * 0.5))
    steps = 14
    centre, widths = [], []
    for i in range(steps + 1):
        u = i / steps
        x = (1 - u) ** 2 * p0[0] + 2 * (1 - u) * u * p1[0] + u ** 2 * p2[0]
        y = (1 - u) ** 2 * p0[1] + 2 * (1 - u) * u * p1[1] + u ** 2 * p2[1]
        centre.append((x, y))
        widths.append(head_r * (0.27 - 0.14 * u))
    left, right = [], []
    for i, (x, y) in enumerate(centre):
        a = centre[max(0, i - 1)]
        b = centre[min(steps, i + 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        norm = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / norm, dx / norm
        left.append((x + nx * widths[i], y + ny * widths[i]))
        right.append((x - nx * widths[i], y - ny * widths[i]))
    draw.polygon(left + right[::-1], fill=_shade(fur, 0.94), outline=ink, width=outline_w)
    for i in (4, 7, 10):  # wrinkles across the trunk
        (lx, ly), (rx, ry) = left[i], right[i]
        draw.line([(lx * 0.8 + rx * 0.2, ly * 0.8 + ry * 0.2), (lx * 0.2 + rx * 0.8, ly * 0.2 + ry * 0.8)],
                  fill=_shade(fur, 0.70), width=max(1, outline_w - 1))
