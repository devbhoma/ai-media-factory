"""Cutout animation: a cast member drawn from their painted sprite set instead of PIL shapes.

Placed exactly where the puppet would stand (same anchor, feet on the same ground line, same size),
so the shot plan, camera and vehicles work unchanged. Movement comes from the sprite choice (pose,
expression, open mouth while the voice is loud) plus cheap motion on top: breathing, walk and run
bounce, a jump arc, a soft ground shadow.
"""

from __future__ import annotations

import math

from PIL import Image, ImageDraw

from app.modules.image_generation.sprites import SpriteBook, choose_variant

# The puppet's body spans ~2.6 units (head top at cy-1.26u, feet at cy+1.24u): sprites match it.
BODY_UNITS = 2.6
FEET_UNITS = 1.24
HEIGHT_FACTOR = {"sit": 0.72, "run": 0.94, "walk": 0.98, "jump": 1.0}
MOUTH_OPEN = 0.32


def _unit(stage: Image.Image, scale: float) -> float:
    return min(stage.size) * 0.115 * scale


def _shadow(stage: Image.Image, cx: float, y: float, rx: float, ry: float, strength: float = 0.32) -> None:
    box = (int(cx - rx), int(y - ry), int(cx + rx) + 1, int(y + ry) + 1)
    w, h = box[2] - box[0], box[3] - box[1]
    if w <= 2 or h <= 2:
        return
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, w - 1, h - 1), fill=int(255 * strength))
    stage.paste((20, 24, 30), box, mask)


def motion(pose: str, t: float, unit: float) -> tuple[float, float]:
    """(vertical offset in pixels, height multiplier) for the pose at time t."""

    breathe = 1.0 + 0.012 * math.sin(t * 2.6)
    if pose == "walk":
        return -abs(math.sin(t * 8.5)) * unit * 0.09, 1.0
    if pose == "run":
        return -abs(math.sin(t * 14.0)) * unit * 0.16, 1.0
    if pose in ("jump", "hop"):
        return -abs(math.sin(t * (6.0 if pose == "jump" else 7.0))) * unit * (0.55 if pose == "jump" else 0.36), 1.0
    if pose == "climb":
        return -abs(math.sin(t * 9.5)) * unit * 0.12, 1.0
    return 0.0, breathe


def draw_sprite_actor(
    stage: Image.Image,
    book: SpriteBook,
    character_id: str,
    cx: float,
    cy: float,
    scale: float,
    pose: str,
    expression: str,
    facing: str,
    t: float,
    talking: bool,
    openness: float = 0.0,
    shadow: bool = True,
) -> str:
    """Paste the right sprite for this frame. Returns the variant used (for tests and the storyboard)."""

    unit = _unit(stage, scale)
    variants = book.sets[character_id]
    mouth_open = bool(talking and openness >= MOUTH_OPEN)
    name = choose_variant(variants, pose, expression, mouth_open=mouth_open) or "idle_neutral"
    dy, stretch = motion(pose, t, unit)
    height = BODY_UNITS * unit * HEIGHT_FACTOR.get(name.split("_")[0], 1.0) * stretch
    # Quantise to 2 px so breathing reuses a handful of resized sprites instead of one per frame.
    height = max(8, int(round(height / 2.0) * 2))
    sprite = book.image(character_id, name, height, "left" if facing == "left" else "right")
    feet = cy + FEET_UNITS * unit
    airborne = min(1.0, -dy / max(1.0, unit * 0.6))
    if shadow:
        _shadow(stage, cx, feet, unit * (0.62 - 0.25 * airborne), unit * 0.10, 0.32 * (1 - 0.5 * airborne))
    left = int(round(cx - sprite.width / 2))
    top = int(round(feet + dy - sprite.height))
    stage.paste(sprite, (left, top), sprite)
    return name


def draw_sprite_rider(stage: Image.Image, book: SpriteBook, character_id: str, rx: float, ry: float, runit: float,
                      facing: str, expression: str, talking: bool, openness: float, t: float = 0.0) -> str:
    """A rider in a vehicle: seated, at the puppet rider's anchor and size (the vehicle front is drawn after)."""

    scale = runit / (min(stage.size) * 0.115)
    return draw_sprite_actor(stage, book, character_id, rx, ry, scale, "sit", expression, facing, t, talking,
                             openness, shadow=False)
