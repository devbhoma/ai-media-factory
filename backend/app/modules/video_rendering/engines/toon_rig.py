"""Toon rig: flat 2D toon characters for the "Toon explainer" template, drawn procedurally.

Design language (our own, docs/video-templates-plan.md): bean-shaped heads in natural skin tones, dot
eyes with bold expressive brows, simple mouths, tube limbs, mitten hands, thick dark outlines. A
character's identity comes from outfit, hair, headwear, accessories and skin tone, all derived from its
CharacterSpec (and a stable hash of its id), so the same character is identical in every frame and
every episode while different characters look different.

Each character is drawn on its own transparent layer at 2x and scaled down (smooth edges), always facing
right; facing left mirrors the layer. Animals are drawn in the same style by toon_animals.py; robots and
other rigs keep the classic drawing. Poses change at ANIM_FPS and each drawing is reused within its tick.
"""

from __future__ import annotations

import math
import zlib
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from app.modules.video_types.semantics import color_to_rgb
from app.schemas.script import CharacterSpec

HUMAN_RIGS = {"human", "child", "elder", "doctor", "scientist", "detective", "gamer", "stylized_hero", "stick_bean", "crowd"}
INK = (28, 24, 30, 255)
SS = 2  # supersampling factor


def supports(spec: CharacterSpec) -> bool:
    from app.modules.video_rendering.engines.toon_animals import ANIMAL_RIGS

    return spec.rig_type in HUMAN_RIGS or spec.rig_type in ANIMAL_RIGS


def _rgb(value: str, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    return color_to_rgb(value, fallback)


def _shade(rgb, factor: float) -> tuple[int, int, int]:
    return tuple(max(0, min(255, int(c * factor))) for c in rgb[:3])


def _gender(spec: CharacterSpec) -> str:
    from app.modules.voice_generation.casting import infer_gender

    gender = infer_gender(spec)
    if gender in {"female", "male"}:
        return gender
    from app.modules.series.names import core_name

    name = core_name(spec.name) or spec.name.strip().lower()
    return "female" if name.endswith(("i", "ee", "ी")) else "male"


@dataclass(frozen=True)
class Design:
    head: str  # bean | round | pill
    age: str  # child | adult | elder
    gender: str
    skin: tuple[int, int, int]
    outfit: str  # kurta | sari | shirt | frock | coat
    top: tuple[int, int, int]
    bottom: tuple[int, int, int]
    accent: tuple[int, int, int]
    hair: str
    hair_rgb: tuple[int, int, int]
    headwear: str  # none | cap | turban | topi | hat
    glasses: bool
    moustache: bool
    bindi: bool
    height: float  # relative body height


def design_for(spec: CharacterSpec, heads: tuple[str, ...] = ("bean", "round", "pill")) -> Design:
    """The fixed look of one character: same spec, same design, every time."""

    h = zlib.crc32(f"{spec.id}|{spec.name}".encode())
    age = "child" if spec.rig_type == "child" else "elder" if spec.rig_type == "elder" else "adult"
    gender = _gender(spec)
    skin = _rgb(spec.skin_color, (198, 134, 66))
    top = _rgb(spec.outfit_color or spec.color, (59, 130, 246))
    accent = _rgb(spec.accent, (230, 92, 50))
    costume = spec.costume
    if costume in {"lab_coat", "doctor_coat"} or spec.rig_type in {"doctor", "scientist"}:
        outfit = "coat"
    elif gender == "female" and age != "child":
        outfit = "sari" if (h >> 3) % 3 else "kurta"
    elif gender == "female":
        outfit = "frock" if (h >> 3) % 2 else "kurta"
    else:
        outfit = "kurta" if (h >> 3) % 2 else "shirt"
    bottom = (238, 236, 228) if outfit == "kurta" and gender == "male" else _shade(top, 0.55) if outfit == "shirt" else top
    hair = spec.hair_style
    if hair == "cap":
        headwear, hair = "cap", "short"
    elif spec.accessory == "hat":
        headwear = "hat"
    elif gender == "male" and age != "child" and (h >> 7) % 4 == 0:
        headwear = "turban"
    elif gender == "male" and age == "elder" and (h >> 7) % 4 == 1:
        headwear = "topi"
    else:
        headwear = "none"
    hair_rgb = _rgb(spec.hair_color, (34, 28, 26))
    if age == "elder" and sum(hair_rgb) < 300:
        hair_rgb = (196, 196, 194)
    return Design(
        head=heads[h % len(heads)] if heads else "bean",
        age=age, gender=gender, skin=skin, outfit=outfit, top=top, bottom=bottom, accent=accent,
        hair=hair, hair_rgb=hair_rgb, headwear=headwear,
        glasses=spec.accessory == "glasses" or (age == "elder" and (h >> 11) % 2 == 0),
        moustache=gender == "male" and age != "child" and (h >> 13) % 3 != 0,
        bindi=gender == "female" and age != "child" and (h >> 15) % 2 == 0,
        height={"child": 0.78, "elder": 0.95}.get(age, 1.0) * (0.96 + ((h >> 17) % 9) / 100),
    )


# Arm angles (degrees, 0 = straight down, positive = forward/up in the facing direction) per pose:
# (front upper, front fore, back upper, back fore). Animated poses add motion on top.
_ARMS = {
    "idle": (12, 8, -10, -6),
    "talk": (35, 60, -12, -8),
    "point": (88, 0, -14, -6),
    "wave": (150, 25, -12, -6),
    "celebrate": (155, 10, -155, -10),
    "think": (40, 140, -10, -6),
    "examine": (55, 70, -15, -10),
    "reach": (80, 10, -10, -6),
    "hand_over": (75, 15, -10, -6),
    "carry": (60, 60, 55, 60),
    "jump": (140, 20, -140, -20),
    "walk": (25, 10, -25, -10),
    "run": (55, 70, -50, -60),
    "sit": (30, 50, -10, -20),
    "work": (60, 70, 50, 70),
    "write": (55, 80, -10, -10),
    "hug": (85, 60, 85, 60),
    "throw": (130, 40, -20, -10),
    "fall": (120, 30, 120, 30),
    "kneel": (40, 30, -10, -10),
    "lie_down": (10, 0, -10, 0),
    "climb": (150, 10, 140, 10),
    "fly": (95, 0, -95, 0),
    "hop": (120, 20, -120, -20),
}

_BROWS = {  # (inner y offset, outer y offset) in head units: negative = up
    "neutral": (0.0, 0.0), "happy": (-0.02, 0.01), "laughing": (-0.03, 0.0), "excited": (-0.05, -0.02),
    "proud": (0.01, -0.03), "sad": (-0.06, 0.04), "confused": (-0.06, 0.03), "shocked": (-0.08, -0.06),
    "angry": (0.06, -0.03), "determined": (0.015, -0.01), "skeptical": (0.03, -0.05),
}


def _tube(d: ImageDraw.ImageDraw, pts, width: float, fill, outline: float):
    """A limb: an outlined thick polyline with round joints and ends."""

    ow = width + 2 * outline
    for paint, w in ((INK, ow), (fill, width)):
        d.line(pts, fill=paint, width=max(1, int(w)), joint="curve")
        for x, y in (pts[0], pts[-1]):
            r = w / 2
            d.ellipse((x - r, y - r, x + r, y + r), fill=paint)


def _limb(origin, upper: float, fore: float, a1: float, a2: float, facing_sign: int = 1):
    """Points of a two-segment limb from angles (degrees from straight down, positive = forward)."""

    x0, y0 = origin
    r1, r2 = math.radians(a1), math.radians(a1 + a2)
    x1, y1 = x0 + math.sin(r1) * upper * facing_sign, y0 + math.cos(r1) * upper
    x2, y2 = x1 + math.sin(r2) * fore * facing_sign, y1 + math.cos(r2) * fore
    return [(x0, y0), (x1, y1), (x2, y2)]


@lru_cache(maxsize=64)
@lru_cache(maxsize=64)
def _shadow(width: int, height: int) -> Image.Image:  # cached: the blur is costly; callers only paste it
    layer = Image.new("RGBA", (width * 2, height * 4), (0, 0, 0, 0))
    ImageDraw.Draw(layer).ellipse((width // 2, height * 3 // 2, width * 3 // 2, height * 5 // 2), fill=(10, 8, 12, 110))
    return layer.filter(ImageFilter.GaussianBlur(max(2, height // 2)))


ANIM_FPS = 12  # poses change 12 times a second ("on twos", like hand-drawn cartoons); positions move every frame
_SPRITES: OrderedDict = OrderedDict()
_SPRITES_MAX = 96


@dataclass(frozen=True)
class Sprite:
    """One drawn pose of a character, already shrunk and mirrored, ready to paste at any position."""

    image: Image.Image | None
    ox: int  # offset of `image` inside its box
    oy: int
    box_w: int
    lift: float  # box top sits `lift` px above the feet
    feet: float  # feet sit `feet` px below the given y
    shadow: Image.Image


def draw_toon(stage: Image.Image, cx: float, cy: float, scale: float, spec: CharacterSpec, pose: str,
              expression: str, facing: str, t: float, talking: bool, mouth_open: float = 0.0,
              heads: tuple[str, ...] = ("bean", "round", "pill")) -> None:
    """Draw one toon character standing with its feet near (cx, cy + 1.2 unit) on `stage` (RGB or RGBA).

    The drawing is reused while nothing about the pose changes within one animation tick, so a character
    costs one draw per tick instead of one per frame."""

    tick = math.floor(t * ANIM_FPS + 1e-6) / ANIM_FPS
    mouth = round(mouth_open * 4) / 4 if talking else 0.0
    key = (repr(spec), heads, stage.size, round(scale, 4), pose, expression, facing, tick, talking, mouth)
    sprite = _SPRITES.get(key)
    if sprite is None:
        sprite = toon_sprite(stage.size, scale, spec, pose, expression, facing, tick, talking, mouth, heads)
        _SPRITES[key] = sprite
        if len(_SPRITES) > _SPRITES_MAX:
            _SPRITES.popitem(last=False)
    paste_sprite(stage, sprite, cx, cy)


def paste_sprite(stage: Image.Image, sprite: Sprite, cx: float, cy: float) -> None:
    feet_y = cy + sprite.feet
    sx, sy = sprite.shadow.size
    stage.paste(sprite.shadow, (int(cx - sx / 2), int(feet_y - sy / 2)), sprite.shadow)
    if sprite.image is not None:
        left, top = int(cx - sprite.box_w / 2), int(feet_y - sprite.lift)
        stage.paste(sprite.image, (left + sprite.ox, top + sprite.oy), sprite.image)


def toon_sprite(size: tuple[int, int], scale: float, spec: CharacterSpec, pose: str, expression: str, facing: str,
                t: float, talking: bool, mouth_open: float = 0.0,
                heads: tuple[str, ...] = ("bean", "round", "pill")) -> Sprite:
    """Draw one pose of a character for a stage of `size`."""

    if spec.rig_type not in HUMAN_RIGS:  # animals: same style and skeleton, their own ears, muzzle and tail
        from app.modules.video_rendering.engines.toon_animals import animal_sprite

        return animal_sprite(size, scale, spec, pose, expression, facing, t, talking, mouth_open)
    design = design_for(spec, heads)
    unit = min(size) * 0.112 * scale * design.height
    box_w, box_h = int(unit * 3.4), int(unit * 3.6)
    U = unit * SS
    layer = Image.new("RGBA", (box_w * SS, box_h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    ow = max(2.0, U * 0.045)  # outline width
    mid_x = box_w * SS / 2
    ground = box_h * SS - U * 0.25
    # Pose dynamics
    bob, lean, squash = 0.0, 0.0, 1.0
    if pose in {"walk", "run"}:
        bob = -abs(math.sin(t * (9 if pose == "walk" else 14))) * U * 0.06
    elif pose in {"jump", "hop", "celebrate"}:
        arc = abs(math.sin(t * (5.5 if pose == "jump" else 8)))
        bob = -arc * U * (0.32 if pose == "jump" else 0.14)
        squash = 1.06 if arc < 0.2 else 0.97
    elif pose in {"examine", "reach", "hand_over", "point"}:
        lean = U * 0.05
    breathe = math.sin(t * 2.6) * U * 0.012
    if expression == "shocked":
        lean -= U * 0.04
    legs_len = U * (0.5 if design.age != "child" else 0.42)
    hip_y = ground - legs_len + bob
    torso_h = U * (0.78 if design.age != "child" else 0.62)
    torso_w = U * (0.62 if design.age != "child" else 0.52) * squash
    shoulder_y = hip_y - torso_h + breathe
    head_w = U * (0.98 if design.age != "child" else 0.92)
    head_h = head_w * {"bean": 1.12, "round": 1.0, "pill": 1.22}.get(design.head, 1.1)
    head_cx = mid_x + lean * 1.4 + (math.sin(t * 7) * U * 0.012 if talking else 0)
    head_bottom = shoulder_y + U * 0.12
    head_top = head_bottom - head_h
    limb_w = U * 0.12
    skin, top, bottom = design.skin, design.top, design.bottom

    # Ground shadow (soft), drawn on the stage under the feet
    shadow = _shadow(int(unit * 0.9), max(4, int(unit * 0.12)))

    # Legs
    stride = math.sin(t * (9 if pose == "walk" else 14)) * (24 if pose in {"walk", "run"} else 0)
    leg_color = bottom if design.outfit not in {"sari", "frock"} else skin
    for side, sign in ((-1, 1), (1, -1)):
        hx = mid_x + side * torso_w * 0.22 + lean
        if pose == "sit":
            pts = _limb((hx, hip_y), legs_len * 0.55, legs_len * 0.6, 85, -85)
        elif pose == "kneel":
            pts = _limb((hx, hip_y), legs_len * 0.55, legs_len * 0.5, 30 * sign, -90 * sign)
        else:
            pts = _limb((hx, hip_y), legs_len * 0.52, legs_len * 0.5, stride * sign, abs(stride) * 0.4)
        _tube(d, pts, limb_w * 1.1, leg_color, ow)
        fx, fy = pts[-1]
        d.ellipse((fx - U * 0.09, fy - U * 0.05, fx + U * 0.15, fy + U * 0.06), fill=(52, 40, 36), outline=INK, width=int(ow * 0.8))

    # Back arm (behind the body)
    a = _ARMS.get(pose, _ARMS["idle"])
    sway = math.sin(t * 2.2) * 4
    if pose == "walk":
        sway = math.sin(t * 9) * 22
    upper, fore = U * 0.36, U * 0.34
    back_origin = (mid_x - torso_w * 0.36 + lean, shoulder_y + U * 0.12)
    back = _limb(back_origin, upper, fore, a[2] - sway, a[3])
    _tube(d, back, limb_w, _shade(top, 0.85) if design.outfit != "sari" else skin, ow)
    bx, by = back[-1]
    d.ellipse((bx - U * 0.08, by - U * 0.08, bx + U * 0.08, by + U * 0.08), fill=_shade(skin, 0.92), outline=INK, width=int(ow * 0.8))

    # Torso / outfit
    tl, tr = mid_x - torso_w / 2 + lean, mid_x + torso_w / 2 + lean
    hem = hip_y + (U * 0.32 if design.outfit in {"kurta", "coat"} else U * 0.05)
    if design.outfit in {"sari", "frock"}:
        hem = ground - U * (0.1 if design.outfit == "sari" else 0.22) + bob
        flare = U * (0.16 if design.outfit == "sari" else 0.22)
        d.polygon([(tl + U * 0.04, shoulder_y), (tr - U * 0.04, shoulder_y), (tr + flare, hem), (tl - flare, hem)],
                  fill=top, outline=INK, width=int(ow))
        if design.outfit == "sari":  # the pallu: a band across the chest in the accent colour
            d.polygon([(tr - U * 0.06, shoulder_y), (tr + U * 0.02, shoulder_y + U * 0.12),
                       (tl + U * 0.06, hip_y + U * 0.05), (tl - U * 0.02, hip_y - U * 0.1)],
                      fill=design.accent, outline=INK, width=int(ow * 0.8))
            d.line([(tl - flare * 0.9, hem - U * 0.08), (tr + flare * 0.9, hem - U * 0.08)], fill=design.accent, width=int(U * 0.05))
    else:
        d.rounded_rectangle((tl, shoulder_y, tr, hem), radius=U * 0.14, fill=top, outline=INK, width=int(ow))
        if design.outfit == "kurta":
            d.line([(mid_x + lean, shoulder_y + U * 0.04), (mid_x + lean, shoulder_y + U * 0.3)], fill=INK, width=int(ow * 0.6))
            for k in range(3):
                y = shoulder_y + U * (0.09 + 0.08 * k)
                d.ellipse((mid_x + lean - U * 0.02, y - U * 0.02, mid_x + lean + U * 0.02, y + U * 0.02), fill=design.accent)
        elif design.outfit == "coat":
            d.polygon([(mid_x + lean - U * 0.1, shoulder_y), (mid_x + lean, shoulder_y + U * 0.35), (mid_x + lean + U * 0.1, shoulder_y)],
                      fill=design.accent, outline=INK)
        elif design.outfit == "shirt":
            d.polygon([(mid_x + lean - U * 0.12, shoulder_y), (mid_x + lean, shoulder_y + U * 0.12), (mid_x + lean + U * 0.12, shoulder_y)],
                      fill=_shade(top, 1.25), outline=INK, width=int(ow * 0.6))

    # Head: hair behind it (bob sides, bun), the face, then hair on the scalp clipped to the head
    hl, hr = head_cx - head_w / 2, head_cx + head_w / 2
    hair_rgb = design.hair_rgb
    if design.hair == "bun" and design.headwear == "none":
        br = head_w * 0.2
        bx = hl + head_w * 0.12
        d.ellipse((bx - br, head_top - br * 0.2, bx + br, head_top + br * 1.8), fill=hair_rgb, outline=INK, width=int(ow))
    if design.hair == "bob" and design.headwear == "none":
        d.rounded_rectangle((hl - head_w * 0.07, head_top + head_h * 0.1, hr + head_w * 0.05, head_top + head_h * 0.8),
                            radius=head_w * 0.22, fill=hair_rgb, outline=INK, width=int(ow))
    head_box = (hl, head_top, hr, head_bottom)
    d.ellipse(head_box, fill=skin)
    if design.headwear in {"none", "hat"} and design.hair != "bald":
        mask = Image.new("L", layer.size, 0)
        md = ImageDraw.Draw(mask)
        thin = design.age == "elder" and design.gender == "male"
        line = head_top + head_h * (0.2 if thin else 0.3)  # hairline at the front
        # Scalp cap, sweeping down at the back of the head, with a fringe that slants to the face
        md.ellipse((hl - head_w * 0.2, head_top - head_h * 0.6, hr + head_w * 0.2, line + head_h * 0.05), fill=255)
        md.polygon([(hl, head_top), (hl + head_w * 0.42, head_top), (hl + head_w * 0.3, head_top + head_h * 0.55),
                    (hl, head_top + head_h * 0.62)], fill=255)
        if design.hair in {"bob", "bun"}:
            md.polygon([(hl, head_top), (hr, head_top), (hr, line + head_h * 0.02), (head_cx + head_w * 0.12, line - head_h * 0.06),
                        (hl + head_w * 0.12, line + head_h * 0.1)], fill=255)
        if design.hair == "bob":
            md.rectangle((hl, head_top, hl + head_w * 0.16, head_top + head_h * 0.78), fill=255)
            md.rectangle((hr - head_w * 0.1, head_top, hr, head_top + head_h * 0.62), fill=255)
        head_mask = Image.new("L", layer.size, 0)
        ImageDraw.Draw(head_mask).ellipse(head_box, fill=255)
        from PIL import ImageChops

        mask = ImageChops.multiply(mask, head_mask)
        layer.paste(Image.new("RGBA", layer.size, (*hair_rgb, 255)), (0, 0), mask)
        if design.hair in {"bun", "bob"}:  # centre parting
            d.line([(head_cx + head_w * 0.05, head_top + ow), (head_cx + head_w * 0.1, line - head_h * 0.04)],
                   fill=_shade(hair_rgb, 0.7), width=int(ow * 0.6))
        if design.hair == "spiky":
            for k in range(4):
                x = hl + head_w * (0.2 + 0.18 * k)
                d.polygon([(x - head_w * 0.09, head_top + head_h * 0.06), (x + head_w * 0.02, head_top - head_h * 0.1),
                           (x + head_w * 0.09, head_top + head_h * 0.06)], fill=hair_rgb, outline=INK)
        if design.hair == "curly":
            for k in range(5):
                x = hl + head_w * (0.14 + 0.18 * k)
                r = head_w * 0.1
                d.ellipse((x - r, head_top - r * 0.7, x + r, head_top + r * 1.3), fill=hair_rgb, outline=INK, width=int(ow * 0.7))
    elif design.hair == "bald" and design.headwear == "none":
        d.chord((hl, head_top + head_h * 0.3, hl + head_w * 0.22, head_top + head_h * 0.62), 90, 270, fill=hair_rgb)
    d.ellipse(head_box, outline=INK, width=int(ow))
    if design.headwear != "turban":  # ear on the back side of the head
        d.ellipse((hl + head_w * 0.1, head_top + head_h * 0.5, hl + head_w * 0.24, head_top + head_h * 0.66),
                  fill=_shade(skin, 0.95), outline=INK, width=int(ow * 0.7))
    # Headwear
    if design.headwear == "cap":
        d.chord((hl - ow, head_top - ow, hr + ow, head_top + head_h * 0.62), 180, 360, fill=design.accent, outline=INK, width=int(ow))
        d.rounded_rectangle((head_cx, head_top + head_h * 0.22, hr + head_w * 0.32, head_top + head_h * 0.31),
                            radius=head_w * 0.04, fill=_shade(design.accent, 0.8), outline=INK, width=int(ow * 0.8))
    elif design.headwear == "turban":
        d.ellipse((hl - head_w * 0.06, head_top - head_h * 0.16, hr + head_w * 0.06, head_top + head_h * 0.36),
                  fill=design.accent, outline=INK, width=int(ow))
        for k in range(2):
            y = head_top + head_h * (0.02 + 0.12 * k)
            d.arc((hl, y - head_h * 0.1, hr, y + head_h * 0.2), 200, 340, fill=INK, width=int(ow * 0.6))
    elif design.headwear == "topi":
        d.rounded_rectangle((hl + head_w * 0.12, head_top - head_h * 0.1, hr - head_w * 0.12, head_top + head_h * 0.14),
                            radius=head_w * 0.04, fill=(246, 244, 238), outline=INK, width=int(ow))
    elif design.headwear == "hat":
        d.ellipse((hl - head_w * 0.25, head_top + head_h * 0.12, hr + head_w * 0.25, head_top + head_h * 0.3),
                  fill=_shade(design.accent, 0.8), outline=INK, width=int(ow))
        d.rounded_rectangle((hl + head_w * 0.12, head_top - head_h * 0.16, hr - head_w * 0.12, head_top + head_h * 0.22),
                            radius=head_w * 0.1, fill=design.accent, outline=INK, width=int(ow))

    # Face: features shifted towards the facing side (three-quarter view)
    fx = head_cx + head_w * 0.1
    eye_y = head_top + head_h * 0.5
    gap = head_w * 0.17
    blink = (t * 1.0 + (zlib.crc32(spec.id.encode()) % 100) / 37) % 3.7 < 0.12
    brow_in, brow_out = _BROWS.get(expression, (0.0, 0.0))
    er = head_w * (0.055 if expression != "shocked" else 0.07)
    for side in (-1, 1):
        ex = fx + side * gap
        if blink:
            d.line([(ex - er, eye_y), (ex + er, eye_y)], fill=INK, width=int(ow * 0.9))
        elif expression in {"laughing", "happy"} and talking is False and expression == "laughing":
            d.arc((ex - er * 1.2, eye_y - er, ex + er * 1.2, eye_y + er * 1.4), 200, 340, fill=INK, width=int(ow))
        else:
            d.ellipse((ex - er, eye_y - er * 1.2, ex + er, eye_y + er * 1.2), fill=INK)
            d.ellipse((ex - er * 0.15, eye_y - er * 0.8, ex + er * 0.45, eye_y - er * 0.2), fill=(255, 255, 255, 255))
        inner, outer = (ex - side * gap * 0.15, ex + side * gap * 0.75)
        by = eye_y - head_h * 0.13
        d.line([(inner, by + brow_in * head_h), (outer, by + brow_out * head_h)], fill=INK, width=int(ow * 1.3))
    if design.glasses:
        for side in (-1, 1):
            ex = fx + side * gap
            gr = head_w * 0.11
            d.ellipse((ex - gr, eye_y - gr, ex + gr, eye_y + gr), outline=INK, width=int(ow * 0.7))
        d.line([(fx - gap + head_w * 0.11, eye_y), (fx + gap - head_w * 0.11, eye_y)], fill=INK, width=int(ow * 0.7))
    # Blush and nose
    for side in (-1, 1):
        cx_ = fx + side * gap * 1.3
        d.ellipse((cx_ - head_w * 0.07, eye_y + head_h * 0.1, cx_ + head_w * 0.07, eye_y + head_h * 0.15),
                  fill=(*_shade(skin, 0.86), 255))
    d.arc((fx + head_w * 0.04, eye_y + head_h * 0.06, fx + head_w * 0.12, eye_y + head_h * 0.15), 300, 80, fill=_shade(skin, 0.7), width=int(ow * 0.7))
    if design.bindi:
        d.ellipse((fx - head_w * 0.025, eye_y - head_h * 0.2, fx + head_w * 0.025, eye_y - head_h * 0.15), fill=(200, 30, 50, 255))
    # Mouth
    my = eye_y + head_h * 0.24
    mw = head_w * 0.16
    if design.moustache:
        d.chord((fx - mw * 1.05, my - head_h * 0.09, fx + mw * 1.05, my + head_h * 0.02), 180, 360, fill=design.hair_rgb if design.age != "elder" else (210, 210, 206), outline=INK, width=int(ow * 0.6))
    open_ = max(mouth_open if talking else 0.0, {"laughing": 0.8, "shocked": 0.9, "excited": 0.4}.get(expression, 0.0))
    if open_ > 0.12:
        mh = head_h * (0.04 + 0.11 * min(1.0, open_))
        d.chord((fx - mw, my - mh * 0.3, fx + mw, my + mh), 0, 180, fill=(110, 30, 40, 255), outline=INK, width=int(ow * 0.8))
        if open_ > 0.45:
            d.chord((fx - mw * 0.55, my + mh * 0.3, fx + mw * 0.55, my + mh * 1.05), 180, 360, fill=(232, 110, 120, 255))
    elif expression in {"sad", "confused"}:
        d.arc((fx - mw, my, fx + mw, my + head_h * 0.1), 200, 340, fill=INK, width=int(ow))
    elif expression in {"angry", "determined", "skeptical"}:
        d.line([(fx - mw * 0.8, my + head_h * 0.02), (fx + mw * 0.8, my)], fill=INK, width=int(ow))
    else:
        d.arc((fx - mw, my - head_h * 0.06, fx + mw, my + head_h * 0.06), 20, 160, fill=INK, width=int(ow))

    # Front arm (over the body)
    front_origin = (mid_x + torso_w * 0.36 + lean, shoulder_y + U * 0.12)
    fa1, fa2 = a[0], a[1]
    if pose == "wave":
        fa2 += math.sin(t * 9) * 25
    elif pose == "talk" and talking:
        fa1 += math.sin(t * 5.5) * 14
    elif pose == "celebrate":
        fa1 += math.sin(t * 8) * 10
    elif pose == "walk":
        fa1 += sway
    else:
        fa1 += sway * 0.5
    front = _limb(front_origin, upper, fore, fa1, fa2)
    _tube(d, front, limb_w, top if design.outfit not in {"sari"} else skin, ow)
    hx, hy = front[-1]
    hr_ = U * 0.085
    d.ellipse((hx - hr_, hy - hr_, hx + hr_, hy + hr_), fill=skin, outline=INK, width=int(ow * 0.8))

    return make_sprite(layer, box_w, box_h, unit, shadow, facing == "left")


def make_sprite(layer: Image.Image, box_w: int, box_h: int, unit: float, shadow: Image.Image, mirror: bool) -> Sprite:
    """Shrink the supersampled drawing (mirrored when facing left) into a sprite whose feet are at the box floor.

    Only the drawn area is shrunk, with a 2x box average: the same smooth edges as a Lanczos resize of the
    whole box, at a fraction of the cost (the resize was most of a toon's frame time)."""

    lift, feet = box_h - unit * 0.25, unit * 1.2
    bbox = layer.getbbox()  # an RGBA image's box is where it is not transparent
    if bbox is None:
        return Sprite(None, 0, 0, box_w, lift, feet, shadow)
    x0, y0, x1, y1 = (bbox[0] // SS) * SS, (bbox[1] // SS) * SS, -(-bbox[2] // SS) * SS, -(-bbox[3] // SS) * SS
    small = layer.crop((x0, y0, x1, y1)).reduce(SS)
    ox, oy = x0 // SS, y0 // SS
    if mirror:
        small = ImageOps.mirror(small)
        ox = box_w - ox - small.width
    return Sprite(small, ox, oy, box_w, lift, feet, shadow)
