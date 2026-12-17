"""Toon robots: the robot cast in the same flat toon style as the people and animals (our own design).

A boxy metal body with rounded corners, tube arms with round grippers, a head that is either a face screen
(glowing eyes and mouth drawn on it) or a metal head with lamp eyes, an antenna with a blinking light, and
legs or wheels. The look comes from the description ("wheels", "screen face", "square", colours), so the same
robot is identical in every frame and every episode.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from PIL import Image, ImageDraw

from app.modules.video_rendering.engines.toon_rig import (
    DOODLE_LINE, INK, SS, _ARMS, Sprite, _limb, _shade, _shadow, _tube, comedy_marks, make_sprite,
)
from app.modules.video_types.semantics import color_to_rgb
from app.schemas.script import CharacterSpec

ROBOT_RIGS = {"robot"}
_METAL = (176, 190, 204)
_GLOW = (90, 220, 255)


@dataclass(frozen=True)
class RobotDesign:
    body: tuple[int, int, int]
    trim: tuple[int, int, int]
    glow: tuple[int, int, int]
    screen_face: bool
    wheels: str  # "" | one | two
    square: bool
    antenna: bool
    chest_screen: bool


def _words(spec: CharacterSpec) -> str:
    return " " + " ".join(f"{spec.appearance_prompt} {spec.name}".lower().split()) + " "


def _has(words: str, *keys: str) -> bool:
    return any(re.search(rf"(?<![\w-]){re.escape(k)}", words) for k in keys)


def robot_design(spec: CharacterSpec) -> RobotDesign:
    words = _words(spec)
    body = color_to_rgb(spec.skin_color, _METAL)
    if sum(abs(a - b) for a, b in zip(body, (242, 201, 165))) < 40:  # the human skin default: use metal
        body = _METAL
    trim = color_to_rgb(spec.outfit_color or spec.color, (59, 130, 246))
    if sum(abs(a - b) for a, b in zip(trim, body)) < 60:
        trim = _shade(body, 0.7)
    glow = _GLOW
    for word, rgb in (("red", (255, 90, 90)), ("green", (110, 240, 140)), ("yellow", (255, 214, 80)),
                      ("orange", (255, 160, 70)), ("pink", (255, 130, 200))):
        if _has(words, f"{word} eyes", f"{word} glowing eyes", f"glowing {word}"):
            glow = rgb
    single = _has(words, "single wheel", "one wheel", "unicycle", "एक पहिया")
    wheels = "one" if single else "two" if _has(words, "wheel", "wheels", "पहिये", "पहिए") else ""
    return RobotDesign(
        body=body, trim=trim, glow=glow,
        screen_face=_has(words, "screen face", "digital screen face", "screen for a face", "display face", "monitor head",
                         "tv head", "screen head"),
        wheels=wheels,
        square=_has(words, "square", "boxy", "blocky", "box", "cube"),
        antenna=not _has(words, "no antenna"),
        chest_screen=_has(words, "chest screen", "screen on its chest", "digital screen", "panel", "display"),
    )


def robot_sprite(size: tuple[int, int], scale: float, spec: CharacterSpec, pose: str, expression: str, facing: str,
                 t: float, talking: bool, mouth_open: float = 0.0, style: str = "toon", viseme: str = "") -> Sprite:
    """Draw one pose of a toon robot (see toon_rig.toon_sprite)."""

    design = robot_design(spec)
    unit = min(size) * 0.112 * scale
    box_w, box_h = int(unit * 2.8), int(unit * 3.35)
    U = unit * SS
    layer = Image.new("RGBA", (box_w * SS, box_h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    ow = max(2.0, U * 0.045) * (DOODLE_LINE if style == "doodle" else 1.0)
    mid_x = box_w * SS / 2
    ground = box_h * SS - U * 0.25
    body, trim, glow = design.body, design.trim, design.glow
    dark = _shade(body, 0.72)

    bob, lean = 0.0, 0.0
    if pose in {"walk", "run"} and not design.wheels:
        bob = -abs(math.sin(t * (9 if pose == "walk" else 14))) * U * 0.05
    elif pose in {"jump", "hop", "celebrate"}:
        bob = -abs(math.sin(t * (5.5 if pose == "jump" else 8))) * U * (0.3 if pose == "jump" else 0.12)
    elif pose in {"examine", "reach", "hand_over", "point"}:
        lean = U * 0.05
    if expression == "shocked":
        lean -= U * 0.04
    hover = math.sin(t * 3.0) * U * 0.015  # a gentle motor hum
    legs_len = U * (0.42 if not design.wheels else 0.3)
    hip_y = ground - legs_len + bob + (hover if design.wheels else 0)
    torso_h, torso_w = U * 0.78, U * (0.8 if design.square else 0.72)
    shoulder_y = hip_y - torso_h
    head_w = U * (0.92 if design.square else 0.86)
    head_h = head_w * (0.82 if design.square or design.screen_face else 0.9)
    head_cx = mid_x + lean * 1.4 + (math.sin(t * 7) * U * 0.01 if talking else 0)
    head_bottom = shoulder_y - U * 0.06
    head_top = head_bottom - head_h
    hl, hr = head_cx - head_w / 2, head_cx + head_w / 2
    limb_w = U * 0.1
    shadow = _shadow(int(unit * 0.9), max(4, int(unit * 0.12)))

    # Legs, or wheels
    if design.wheels:
        spin = t * 9 if pose in {"walk", "run"} else 0.0
        centres = (mid_x + lean,) if design.wheels == "one" else (mid_x + lean - torso_w * 0.28, mid_x + lean + torso_w * 0.28)
        r = U * (0.2 if design.wheels == "one" else 0.15)
        d.rectangle((mid_x + lean - U * 0.06, hip_y - U * 0.02, mid_x + lean + U * 0.06, ground - r), fill=dark, outline=INK,
                    width=int(ow * 0.7))
        for cx in centres:
            cy = ground - r
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(52, 56, 66), outline=INK, width=int(ow))
            d.ellipse((cx - r * 0.45, cy - r * 0.45, cx + r * 0.45, cy + r * 0.45), fill=body, outline=INK, width=int(ow * 0.6))
            for k in range(3):  # spokes turn as it rolls
                a = spin + k * 2.094
                d.line([(cx, cy), (cx + math.cos(a) * r * 0.42, cy + math.sin(a) * r * 0.42)], fill=INK, width=int(ow * 0.6))
    else:
        stride = math.sin(t * (9 if pose == "walk" else 14)) * (22 if pose in {"walk", "run"} else 0)
        for side, sign in ((-1, 1), (1, -1)):
            hx = mid_x + side * torso_w * 0.24 + lean
            if pose == "sit":
                pts = _limb((hx, hip_y), legs_len * 0.55, legs_len * 0.6, 85, -85)
            else:
                pts = _limb((hx, hip_y), legs_len * 0.5, legs_len * 0.5, stride * sign, abs(stride) * 0.4)
            _tube(d, pts, limb_w * 1.1, dark, ow)
            fx, fy = pts[-1]
            d.rounded_rectangle((fx - U * 0.1, fy - U * 0.06, fx + U * 0.15, fy + U * 0.06), radius=U * 0.04, fill=trim,
                                outline=INK, width=int(ow * 0.8))

    # Back arm
    a = _ARMS.get(pose, _ARMS["idle"])
    sway = math.sin(t * 9) * 20 if pose == "walk" else math.sin(t * 2.2) * 4
    upper, fore = U * 0.34, U * 0.32
    back = _limb((mid_x - torso_w * 0.44 + lean, shoulder_y + U * 0.14), upper, fore, a[2] - sway, a[3])
    _tube(d, back, limb_w, dark, ow)
    _gripper(d, back[-1], U, ow, dark)

    # Torso: a rounded box with a trim band, rivets and a chest panel
    tl, tr = mid_x - torso_w / 2 + lean, mid_x + torso_w / 2 + lean
    d.rounded_rectangle((tl, shoulder_y, tr, hip_y + U * 0.04), radius=U * (0.08 if design.square else 0.18), fill=body,
                        outline=INK, width=int(ow))
    d.rectangle((tl + ow, hip_y - U * 0.12, tr - ow, hip_y - U * 0.04), fill=trim)
    for x in (tl + U * 0.08, tr - U * 0.08):
        d.ellipse((x - U * 0.025, shoulder_y + U * 0.06, x + U * 0.025, shoulder_y + U * 0.11), fill=dark)
    px0, px1 = tl + torso_w * 0.22, tr - torso_w * 0.22
    py0, py1 = shoulder_y + U * 0.16, shoulder_y + U * 0.46
    if design.chest_screen:
        d.rounded_rectangle((px0, py0, px1, py1), radius=U * 0.04, fill=(28, 40, 56), outline=INK, width=int(ow * 0.7))
        level = 0.5 + 0.5 * math.sin(t * 4)  # a little level meter
        for k in range(4):
            h = (py1 - py0) * (0.25 + 0.55 * abs(math.sin(t * 3 + k * 1.3))) * (0.6 + 0.4 * level)
            x = px0 + (px1 - px0) * (0.15 + 0.2 * k)
            d.rectangle((x, py1 - U * 0.04 - h, x + (px1 - px0) * 0.12, py1 - U * 0.04), fill=glow)
    else:
        blink_on = int(t * 2) % 2 == 0
        for k, colour in enumerate(((255, 90, 90), (255, 214, 80), (110, 240, 140))):
            x = px0 + (px1 - px0) * (0.2 + 0.3 * k)
            lit = colour if (k != 0 or blink_on) else _shade(colour, 0.5)
            d.ellipse((x - U * 0.045, py0 + U * 0.08, x + U * 0.045, py0 + U * 0.17), fill=lit, outline=INK, width=int(ow * 0.5))

    # Neck, head, antenna
    d.rectangle((head_cx - U * 0.08, head_bottom - U * 0.02, head_cx + U * 0.08, shoulder_y + U * 0.02), fill=dark,
                outline=INK, width=int(ow * 0.7))
    if design.antenna:
        tip_y = head_top - U * 0.26
        d.line([(head_cx, head_top), (head_cx + U * 0.02, tip_y)], fill=INK, width=int(ow * 1.2))
        on = int(t * 2.5) % 2 == 0 or talking
        r = U * 0.065
        d.ellipse((head_cx + U * 0.02 - r, tip_y - r, head_cx + U * 0.02 + r, tip_y + r),
                  fill=(255, 80, 80) if on else (150, 60, 60), outline=INK, width=int(ow * 0.7))
    radius = head_w * (0.12 if design.square or design.screen_face else 0.3)
    d.rounded_rectangle((hl, head_top, hr, head_bottom), radius=radius, fill=body, outline=INK, width=int(ow))
    for x in (hl, hr):  # ear bolts
        d.rounded_rectangle((x - U * 0.05, head_top + head_h * 0.35, x + U * 0.05, head_top + head_h * 0.65),
                            radius=U * 0.02, fill=trim, outline=INK, width=int(ow * 0.6))
    fx = head_cx + head_w * 0.08
    eye_y = head_top + head_h * 0.45
    gap = head_w * 0.19
    screen = (hl + head_w * 0.1, head_top + head_h * 0.14, hr - head_w * 0.1, head_bottom - head_h * 0.12)
    if design.screen_face:
        d.rounded_rectangle(screen, radius=head_w * 0.08, fill=(24, 34, 48), outline=INK, width=int(ow * 0.8))
    if talking and viseme == "closed":
        mouth_open = 0.13  # the wave flattens (but stays a wave) on म/ब/प, like lips meeting
    _robot_face(d, design, fx, eye_y, gap, head_w, head_h, expression, talking, mouth_open, t, ow, screen)

    # Front arm
    fa1, fa2 = a[0], a[1]
    if pose == "wave":
        fa2 += math.sin(t * 9) * 25
    elif pose == "talk" and talking:
        fa1 += math.sin(t * 5.5) * 14
    else:
        fa1 += sway * (1.0 if pose == "walk" else 0.5)
    front = _limb((mid_x + torso_w * 0.44 + lean, shoulder_y + U * 0.14), upper, fore, fa1, fa2)
    _tube(d, front, limb_w, body, ow)
    _gripper(d, front[-1], U, ow, trim)

    comedy_marks(layer, expression, head_cx, head_top, head_w, head_h, fx, eye_y, gap, ow, t)
    return make_sprite(layer, box_w, box_h, unit, shadow, facing == "left", style, t, hand=front[-1])


def _gripper(d, point, U, ow, colour) -> None:
    x, y = point
    r = U * 0.075
    d.ellipse((x - r, y - r, x + r, y + r), fill=colour, outline=INK, width=int(ow * 0.8))
    d.line([(x + r * 0.2, y + r * 0.5), (x + r * 0.9, y + r * 1.4)], fill=INK, width=int(ow))
    d.line([(x - r * 0.2, y + r * 0.5), (x - r * 0.6, y + r * 1.4)], fill=INK, width=int(ow))


def _robot_face(d, design: RobotDesign, fx, eye_y, gap, head_w, head_h, expression, talking, mouth_open, t, ow, screen) -> None:
    """Eyes and mouth: glowing shapes on a face screen, or lamp eyes and a grille mouth on a metal head."""

    on_screen = design.screen_face
    lit = design.glow
    blink = (t % 4.1) < 0.12
    r = head_w * (0.095 if expression != "shocked" else 0.13)
    for side in (-1, 1):
        ex = fx + side * gap
        if not on_screen:  # lamp housing
            hr_ = r * 1.45
            d.ellipse((ex - hr_, eye_y - hr_, ex + hr_, eye_y + hr_), fill=(40, 46, 58), outline=INK, width=int(ow * 0.8))
        if blink:
            d.line([(ex - r, eye_y), (ex + r, eye_y)], fill=lit, width=int(ow * 1.4))
        elif expression in {"happy", "laughing", "excited"} and not (expression == "happy" and talking):
            d.arc((ex - r, eye_y - r * 0.6, ex + r, eye_y + r * 1.2), 200, 340, fill=lit, width=int(ow * 1.6))
        elif expression == "angry":
            d.polygon([(ex - r, eye_y - r * (0.9 if side > 0 else 0.2)), (ex + r, eye_y - r * (0.2 if side > 0 else 0.9)),
                       (ex + r, eye_y + r * 0.6), (ex - r, eye_y + r * 0.6)], fill=lit)
        elif expression == "sad":
            d.chord((ex - r, eye_y - r * 0.6, ex + r, eye_y + r * 1.2), 180, 360, fill=lit)
        elif expression in {"confused", "skeptical"} and side > 0:
            d.rectangle((ex - r, eye_y - r * 0.25, ex + r, eye_y + r * 0.25), fill=lit)
        else:
            d.ellipse((ex - r, eye_y - r, ex + r, eye_y + r), fill=lit)
            d.ellipse((ex - r * 0.1, eye_y - r * 0.6, ex + r * 0.4, eye_y - r * 0.1), fill=(255, 255, 255))
    my = eye_y + head_h * 0.27
    mw = head_w * 0.2
    open_ = max(mouth_open if talking else 0.0, {"laughing": 0.8, "shocked": 0.9, "excited": 0.4}.get(expression, 0.0))
    if on_screen:  # a glowing sound wave while it talks
        if open_ > 0.12:
            pts = [(fx - mw + 2 * mw * k / 10, my + math.sin(k * 1.4 + t * 18) * head_h * 0.06 * open_) for k in range(11)]
            d.line(pts, fill=lit, width=int(ow * 1.2))
        elif expression in {"sad", "confused"}:
            d.arc((fx - mw * 0.7, my, fx + mw * 0.7, my + head_h * 0.1), 200, 340, fill=lit, width=int(ow * 1.2))
        else:
            d.arc((fx - mw * 0.7, my - head_h * 0.06, fx + mw * 0.7, my + head_h * 0.05), 20, 160, fill=lit, width=int(ow * 1.2))
    else:  # a speaker grille that opens
        h = head_h * (0.05 + 0.1 * min(1.0, open_))
        d.rounded_rectangle((fx - mw, my - h / 2, fx + mw, my + h / 2), radius=h * 0.4, fill=(36, 40, 50), outline=INK,
                            width=int(ow * 0.7))
        for k in range(1, 4):
            x = fx - mw + 2 * mw * k / 4
            d.line([(x, my - h / 2 + ow), (x, my + h / 2 - ow)], fill=_shade(lit, 0.8), width=max(1, int(ow * 0.5)))
