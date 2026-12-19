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
import re
import zlib
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

from app.modules.video_types.semantics import color_to_rgb
from app.schemas.script import CharacterSpec

HUMAN_RIGS = {"human", "child", "elder", "doctor", "scientist", "detective", "gamer", "stylized_hero", "stick_bean", "crowd"}
INK = (28, 24, 30, 255)
SS = 2  # supersampling factor


def supports(spec: CharacterSpec) -> bool:
    from app.modules.video_rendering.engines.toon_animals import ANIMAL_RIGS
    from app.modules.video_rendering.engines.toon_robot import ROBOT_RIGS

    return spec.rig_type in HUMAN_RIGS or spec.rig_type in ANIMAL_RIGS or spec.rig_type in ROBOT_RIGS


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
    jacket: tuple[int, int, int] | None = None  # an open vest / Nehru jacket over the top
    apron: tuple[int, int, int] | None = None
    headphones: str = ""  # "" | head | neck
    beard: bool = False


def identity_key(spec) -> str:
    """What a character's fixed look is derived from. A locked cast member is the same person in every
    script, whatever id the writer gave them ("papa", "पापा", "char_papa"), so the cast id decides."""

    cast_id = getattr(spec, "cast_id", "") or ""
    return f"{cast_id}|{spec.name}" if cast_id else f"{spec.id}|{spec.name}"


def design_for(spec: CharacterSpec, heads: tuple[str, ...] = ("bean", "round", "pill")) -> Design:
    """The fixed look of one character: same spec, same design, every time."""

    h = zlib.crc32(identity_key(spec).encode())
    age = "child" if spec.rig_type == "child" else "elder" if spec.rig_type == "elder" else "adult"
    gender = _gender(spec)
    words = _look_words(spec)
    said = bool(words.strip())
    skin = natural_skin(_rgb(spec.skin_color, (198, 134, 66)))
    top = _rgb(spec.outfit_color or spec.color, (59, 130, 246))
    accent = _rgb(spec.accent, (230, 92, 50))
    costume = spec.costume
    worn = _first(words, _OUTFIT_WORDS)
    if costume in {"lab_coat", "doctor_coat"} or spec.rig_type in {"doctor", "scientist"} and worn in {"", "coat"}:
        outfit = "coat"
    elif worn == "frock" and gender != "male":
        outfit = "frock"
    elif worn in {"sari", "kurta", "hoodie", "coat", "shirt"}:
        outfit = worn
    elif gender == "female" and age != "child":
        outfit = "sari" if (h >> 3) % 3 else "kurta"
    elif gender == "female":
        outfit = "frock" if (h >> 3) % 2 else "kurta"
    else:
        outfit = "kurta" if (h >> 3) % 2 else "shirt"
    if (spec.outfit_color or "").upper() in {"", "#3B82F6"}:  # unset (the schema default): "yellow frock" names it
        top = _colour_before(words, _OUTFIT_NOUNS[outfit]) or top
    if _has(words, "jeans", "denim"):
        bottom = (52, 78, 128)
    elif _has(words, "pajamas", "pyjamas") and outfit == "shirt":
        bottom = top
    elif outfit == "hoodie":
        bottom = (58, 64, 82)
    else:
        bottom = (238, 236, 228) if outfit == "kurta" and gender == "male" else _shade(top, 0.55) if outfit == "shirt" else top
    jacket = None
    if _has(words, "jacket", "vest", "waistcoat", "जैकेट") and outfit in {"shirt", "kurta"}:
        jacket = _colour_before(words, ("jacket", "vest", "waistcoat")) or _shade(accent, 0.8)
    apron = None
    if _has(words, "apron", "एप्रन") or _has(words, "chef"):
        apron = _colour_before(words, ("apron",)) or (246, 246, 242)
        if outfit != "coat" and sum(abs(a - b) for a, b in zip(apron, top)) < 90:  # "green apron over a saree": keep them apart
            top = accent if sum(abs(a - b) for a, b in zip(apron, accent)) >= 90 else _shade(apron, 0.6)
    # Hair: the description first ("two ponytails", "messy hair"), then the hair_style field
    hair = _first(words, _HAIR_WORDS) or spec.hair_style
    if hair == "cap":
        headwear, hair = "cap", "short"
    else:
        headwear = _first(words, _HEADWEAR_WORDS)
        if headwear == "hat" and _has(words, "chef"):
            headwear = "chef"
        if not headwear:
            if spec.accessory == "hat":
                headwear = "hat"
            elif _first(words, _HAIR_WORDS) or _has(words, "hair", "बाल"):
                headwear = "none"  # the description shows the hair: no surprise turban on top
            elif gender == "male" and age != "child" and (h >> 7) % 4 == 0:
                headwear = "turban"
            elif gender == "male" and age == "elder" and (h >> 7) % 4 == 1:
                headwear = "topi"
            else:
                headwear = "none"
    hair_rgb = _rgb(spec.hair_color, (34, 28, 26))
    if age == "elder" and sum(hair_rgb) < 300:
        hair_rgb = (196, 196, 194)
    young = age == "child" or _has(words, "young", "teen", "teenage", "boy", "girl", "clean-shaven", "clean shaven")
    beard = gender == "male" and age != "child" and _has(words, "beard", "दाढ़ी")
    if _has(words, "moustache", "mustache", "मूंछ") or beard:
        moustache = gender == "male" and age != "child"
    else:
        moustache = gender == "male" and not young and (h >> 13) % 3 != 0
    headphones = ""
    if spec.accessory == "headphones" or _has(words, "headphones", "headphone", "हेडफ़ोन", "हेडफोन"):
        headphones = "neck" if _has(words, "around his neck", "around her neck", "around the neck", "around neck") else "head"
    return Design(
        head=heads[h % len(heads)] if heads else "bean",
        age=age, gender=gender, skin=skin, outfit=outfit, top=top, bottom=bottom, accent=accent,
        hair=hair, hair_rgb=hair_rgb, headwear=headwear,
        glasses=spec.accessory == "glasses" or _has(words, "glasses", "spectacles", "चश्मा", "चश्मे")
        or (age == "elder" and not said and (h >> 11) % 2 == 0),
        moustache=moustache,
        bindi=gender == "female" and age != "child" and (_has(words, "bindi", "बिंदी") or (not young and (h >> 15) % 2 == 0)),
        height={"child": 0.78, "elder": 0.95}.get(age, 1.0) * (0.96 + ((h >> 17) % 9) / 100),
        jacket=jacket, apron=apron, headphones=headphones, beard=beard,
    )


# Words in a character's description that decide its look, most specific first (English and Hindi).
_OUTFIT_WORDS = (
    ("frock", ("frock", "dress", "फ्रॉक", "फ़्रॉक")),
    ("sari", ("saree", "sari", "साड़ी", "साडी")),
    ("hoodie", ("hoodie", "sweatshirt", "हुडी")),
    ("coat", ("lab coat", "blazer", "coat", "chef", "कोट")),
    ("kurta", ("kurta", "कुर्ता", "कुर्ते")),
    ("shirt", ("t-shirt", "tshirt", "shirt", "top", "pajamas", "pyjamas", "uniform", "शर्ट", "कमीज़")),
)
_OUTFIT_NOUNS = {"frock": ("frock", "dress"), "sari": ("saree", "sari"), "hoodie": ("hoodie", "sweatshirt"),
                 "coat": ("coat", "blazer"), "kurta": ("kurta",), "shirt": ("t-shirt", "shirt", "top", "pajamas")}
_HAIR_WORDS = (
    ("pigtails", ("two ponytails", "pigtails", "pig tails", "braids", "plaits", "two plaits", "चोटियाँ", "दो चोटी")),
    ("ponytail", ("ponytail", "pony tail", "tied back", "tied-back", "braid", "चोटी")),
    ("bun", ("bun", "जूड़ा", "जूडा")),
    ("curly", ("curly", "curls", "घुंघराले")),
    ("bald", ("bald", "गंजा", "गंजे")),
    ("long", ("long hair", "open hair", "लंबे बाल")),
    ("messy", ("messy", "tousled", "unkempt", "बिखरे")),
    ("spiky", ("spiky",)),
)
_HEADWEAR_WORDS = (
    ("chef", ("chef hat", "chef's hat", "toque")),
    ("helmet", ("helmet", "हेलमेट")),
    ("turban", ("turban", "pagdi", "pagri", "पगड़ी", "साफ़ा", "साफा")),
    ("topi", ("gandhi cap", "topi", "टोपी")),
    ("cap", ("cap", "कैप")),
    ("hat", ("hat", "हैट")),
)
_COLOURS = {
    "red": (220, 38, 38), "maroon": (128, 24, 44), "pink": (236, 72, 153), "orange": (234, 108, 24),
    "yellow": (234, 179, 8), "green": (22, 163, 74), "blue": (37, 99, 235), "navy": (30, 58, 138),
    "purple": (124, 58, 237), "white": (246, 246, 242), "black": (40, 40, 46), "grey": (107, 114, 128),
    "gray": (107, 114, 128), "brown": (139, 90, 43), "लाल": (220, 38, 38), "पीली": (234, 179, 8),
    "पीला": (234, 179, 8), "नीला": (37, 99, 235), "नीली": (37, 99, 235), "हरा": (22, 163, 74), "हरी": (22, 163, 74),
    "गुलाबी": (236, 72, 153), "सफ़ेद": (246, 246, 242), "सफेद": (246, 246, 242),
}


_SKIN_TONES = ((255, 226, 204), (246, 208, 177), (234, 190, 150), (224, 172, 120), (198, 134, 66), (160, 102, 56),
               (120, 76, 44), (88, 56, 36))


def natural_skin(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    """A person's skin in a natural tone: a script's "#FCD34D" (yellow) becomes the nearest real skin tone."""

    nearest = min(_SKIN_TONES, key=lambda tone: sum((a - b) ** 2 for a, b in zip(tone, rgb)))
    return tuple(rgb) if sum((a - b) ** 2 for a, b in zip(nearest, rgb)) <= 30 ** 2 else nearest


def _look_words(spec: CharacterSpec) -> str:
    return " " + " ".join(spec.appearance_prompt.lower().replace(",", " ").replace(".", " ").split()) + " "


def _has(words: str, *keys: str) -> bool:
    return any(re.search(rf"(?<![\w-]){re.escape(k)}(?![\w-])", words) for k in keys)


def _first(words: str, table) -> str:
    return next((name for name, keys in table if _has(words, *keys)), "")


def _colour_before(words: str, nouns) -> tuple[int, int, int] | None:
    """The colour named just before a garment: "a bright yellow frock" -> yellow."""

    for noun in nouns:
        m = re.search(rf"(\S+)\s+(?:\S+\s+){{0,2}}?{re.escape(noun)}(?![\w-])", words)
        if m:
            for w in words[: m.end()].split()[-4:]:
                if w in _COLOURS:
                    return _COLOURS[w]
    return None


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
    hand: tuple[float, float] | None = None  # front hand, in px from the (cx, cy) the sprite is pasted at


def draw_toon(stage: Image.Image, cx: float, cy: float, scale: float, spec: CharacterSpec, pose: str,
              expression: str, facing: str, t: float, talking: bool, mouth_open: float = 0.0,
              heads: tuple[str, ...] = ("bean", "round", "pill"), style: str = "toon", viseme: str = "") -> "Sprite":
    """Draw one toon character standing with its feet near (cx, cy + 1.2 unit) on `stage` (RGB or RGBA).

    style: "toon" (thick outlines, dot eyes) or "doodle" (thin boiling pencil lines, muted pastel colours,
    big googly eyes: the line-comedy look).

    The drawing is reused while nothing about the pose changes within one animation tick, so a character
    costs one draw per tick instead of one per frame."""

    tick = math.floor(t * ANIM_FPS + 1e-6) / ANIM_FPS
    mouth = round(mouth_open * 4) / 4 if talking else 0.0
    shape = viseme if talking else ""
    key = (repr(spec), heads, style, stage.size, round(scale, 4), pose, expression, facing, tick, talking, mouth, shape)
    sprite = _SPRITES.get(key)
    if sprite is None:
        sprite = toon_sprite(stage.size, scale, spec, pose, expression, facing, tick, talking, mouth, heads, style,
                             viseme=shape)
        _SPRITES[key] = sprite
        if len(_SPRITES) > _SPRITES_MAX:
            _SPRITES.popitem(last=False)
    paste_sprite(stage, sprite, cx, cy)
    return sprite


def paste_sprite(stage: Image.Image, sprite: Sprite, cx: float, cy: float) -> None:
    feet_y = cy + sprite.feet
    sx, sy = sprite.shadow.size
    stage.paste(sprite.shadow, (int(cx - sx / 2), int(feet_y - sy / 2)), sprite.shadow)
    if sprite.image is not None:
        left, top = int(cx - sprite.box_w / 2), int(feet_y - sprite.lift)
        stage.paste(sprite.image, (left + sprite.ox, top + sprite.oy), sprite.image)


def toon_sprite(size: tuple[int, int], scale: float, spec: CharacterSpec, pose: str, expression: str, facing: str,
                t: float, talking: bool, mouth_open: float = 0.0,
                heads: tuple[str, ...] = ("bean", "round", "pill"), style: str = "toon", viseme: str = "") -> Sprite:
    """Draw one pose of a character for a stage of `size`."""

    if spec.rig_type == "robot":
        from app.modules.video_rendering.engines.toon_robot import robot_sprite

        return robot_sprite(size, scale, spec, pose, expression, facing, t, talking, mouth_open, style, viseme=viseme)
    if spec.rig_type not in HUMAN_RIGS:  # animals: same style and skeleton, their own ears, muzzle and tail
        from app.modules.video_rendering.engines.toon_animals import animal_sprite

        return animal_sprite(size, scale, spec, pose, expression, facing, t, talking, mouth_open, style)
    design = design_for(spec, heads)
    unit = min(size) * 0.112 * scale * design.height
    box_w, box_h = int(unit * 3.4), int(unit * 3.6)
    U = unit * SS
    layer = Image.new("RGBA", (box_w * SS, box_h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    ow = max(2.0, U * 0.045) * (DOODLE_LINE if style == "doodle" else 1.0)  # outline width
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
        elif design.outfit == "hoodie":  # hood folded behind the neck, pouch pocket, drawstrings
            d.rounded_rectangle((tl - U * 0.02, shoulder_y - U * 0.06, tr + U * 0.02, shoulder_y + U * 0.1),
                                radius=U * 0.08, fill=_shade(top, 0.82), outline=INK, width=int(ow * 0.8))
            d.rounded_rectangle((tl + torso_w * 0.18, hem - U * 0.24, tr - torso_w * 0.18, hem - U * 0.06),
                                radius=U * 0.05, fill=_shade(top, 0.9), outline=INK, width=int(ow * 0.6))
            for side in (-1, 1):
                x = mid_x + lean + side * U * 0.06
                d.line([(x, shoulder_y + U * 0.08), (x, shoulder_y + U * 0.28)], fill=(246, 246, 242), width=int(ow * 0.7))
    if design.jacket is not None:  # open jacket: two front panels with a gap showing the top
        gap = U * 0.07
        for side in (-1, 1):
            outer = tl if side < 0 else tr
            inner = mid_x + lean + side * gap
            d.polygon([(outer, shoulder_y + U * 0.02), (inner, shoulder_y + U * 0.12), (inner, hem), (outer, hem)],
                      fill=design.jacket, outline=INK, width=int(ow * 0.7))
    if design.apron is not None:
        ax0, ax1 = mid_x + lean - torso_w * 0.34, mid_x + lean + torso_w * 0.34
        ay0 = shoulder_y + U * 0.14
        ay1 = (hem - U * 0.12) if design.outfit in {"sari", "frock"} else hem + U * 0.04
        d.line([(ax0 + U * 0.04, ay0), (mid_x + lean, shoulder_y - U * 0.02), (ax1 - U * 0.04, ay0)], fill=INK, width=int(ow * 0.7))
        d.rounded_rectangle((ax0, ay0, ax1, ay1), radius=U * 0.06, fill=design.apron, outline=INK, width=int(ow * 0.8))
        d.rounded_rectangle((ax0 + torso_w * 0.15, ay0 + (ay1 - ay0) * 0.5, ax1 - torso_w * 0.15, ay0 + (ay1 - ay0) * 0.75),
                            radius=U * 0.03, outline=_shade(design.apron, 0.7), width=int(ow * 0.6))

    # Head: hair behind it (bob sides, bun), the face, then hair on the scalp clipped to the head
    hl, hr = head_cx - head_w / 2, head_cx + head_w / 2
    hair_rgb = design.hair_rgb
    if design.hair == "bun" and design.headwear == "none":
        br = head_w * 0.2
        bx = hl + head_w * 0.12
        d.ellipse((bx - br, head_top - br * 0.2, bx + br, head_top + br * 1.8), fill=hair_rgb, outline=INK, width=int(ow))
    if design.hair in {"bob", "long"} and design.headwear == "none":
        low = 0.8 if design.hair == "bob" else 1.25
        d.rounded_rectangle((hl - head_w * 0.07, head_top + head_h * 0.1, hr + head_w * 0.05, head_top + head_h * low),
                            radius=head_w * 0.22, fill=hair_rgb, outline=INK, width=int(ow))
    if design.hair in {"pigtails", "ponytail"} and design.headwear in {"none", "hat"}:
        tails = ((hl - head_w * 0.02, -1), (hr + head_w * 0.02, 1)) if design.hair == "pigtails" else ((hl + head_w * 0.02, -1),)
        swing = math.sin(t * 3.1) * head_w * 0.03
        for tx, side in tails:
            ty = head_top + head_h * (0.32 if design.hair == "pigtails" else 0.22)
            tip = (tx + side * head_w * 0.3 + swing, ty + head_h * 0.55)
            d.polygon([(tx, ty - head_h * 0.1), (tx + side * head_w * 0.28, ty + head_h * 0.05), tip,
                       (tx + side * head_w * 0.02, ty + head_h * 0.25)], fill=hair_rgb, outline=INK, width=int(ow))
            d.ellipse((tx - head_w * 0.06, ty - head_h * 0.06, tx + head_w * 0.06, ty + head_h * 0.06),
                      fill=design.accent, outline=INK, width=int(ow * 0.6))  # hair tie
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
        if design.hair in {"bob", "bun", "long", "pigtails", "ponytail"}:
            md.polygon([(hl, head_top), (hr, head_top), (hr, line + head_h * 0.02), (head_cx + head_w * 0.12, line - head_h * 0.06),
                        (hl + head_w * 0.12, line + head_h * 0.1)], fill=255)
        if design.hair in {"bob", "long"}:
            md.rectangle((hl, head_top, hl + head_w * 0.16, head_top + head_h * 0.78), fill=255)
            md.rectangle((hr - head_w * 0.1, head_top, hr, head_top + head_h * 0.62), fill=255)
        head_mask = Image.new("L", layer.size, 0)
        ImageDraw.Draw(head_mask).ellipse(head_box, fill=255)
        from PIL import ImageChops

        mask = ImageChops.multiply(mask, head_mask)
        layer.paste(Image.new("RGBA", layer.size, (*hair_rgb, 255)), (0, 0), mask)
        if design.hair in {"bun", "bob", "long", "pigtails"}:  # centre parting
            d.line([(head_cx + head_w * 0.05, head_top + ow), (head_cx + head_w * 0.1, line - head_h * 0.04)],
                   fill=_shade(hair_rgb, 0.7), width=int(ow * 0.6))
        if design.hair == "spiky":
            for k in range(4):
                x = hl + head_w * (0.2 + 0.18 * k)
                d.polygon([(x - head_w * 0.09, head_top + head_h * 0.06), (x + head_w * 0.02, head_top - head_h * 0.1),
                           (x + head_w * 0.09, head_top + head_h * 0.06)], fill=hair_rgb, outline=INK)
        if design.hair == "messy":  # uneven tufts sticking out of the scalp
            for k, (dx, lift, tilt) in enumerate(((0.16, 0.08, -0.06), (0.34, 0.13, 0.02), (0.52, 0.1, 0.05), (0.7, 0.12, 0.08), (0.86, 0.06, 0.1))):
                x = hl + head_w * dx
                d.polygon([(x - head_w * 0.1, head_top + head_h * 0.08), (x + head_w * tilt, head_top - head_h * lift),
                           (x + head_w * 0.1, head_top + head_h * 0.08)], fill=hair_rgb, outline=INK)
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
    elif design.headwear == "chef":  # a tall puffy white chef's hat
        white = (250, 250, 248)
        for k, (dx, r) in enumerate(((-0.22, 0.2), (0.0, 0.24), (0.22, 0.2))):
            px = head_cx + head_w * dx
            d.ellipse((px - head_w * r, head_top - head_h * 0.62 - head_w * r, px + head_w * r, head_top - head_h * 0.62 + head_w * r),
                      fill=white, outline=INK, width=int(ow))
        d.rectangle((hl + head_w * 0.1, head_top - head_h * 0.62, hr - head_w * 0.1, head_top + head_h * 0.16), fill=white)
        d.line([(hl + head_w * 0.1, head_top - head_h * 0.5), (hl + head_w * 0.1, head_top + head_h * 0.16)], fill=INK, width=int(ow))
        d.line([(hr - head_w * 0.1, head_top - head_h * 0.5), (hr - head_w * 0.1, head_top + head_h * 0.16)], fill=INK, width=int(ow))
        d.rounded_rectangle((hl + head_w * 0.06, head_top + head_h * 0.04, hr - head_w * 0.06, head_top + head_h * 0.2),
                            radius=head_w * 0.04, fill=(236, 236, 232), outline=INK, width=int(ow))
    elif design.headwear == "helmet":
        shell = design.top if sum(design.top) < 690 else design.accent
        d.chord((hl - ow * 2, head_top - head_h * 0.08, hr + ow * 2, head_top + head_h * 0.85), 180, 360, fill=shell, outline=INK, width=int(ow))
        d.rectangle((head_cx - head_w * 0.06, head_top - head_h * 0.07, head_cx + head_w * 0.06, head_top + head_h * 0.38),
                    fill=(250, 250, 248))
        d.rounded_rectangle((head_cx, head_top + head_h * 0.3, hr + head_w * 0.12, head_top + head_h * 0.42),
                            radius=head_w * 0.04, fill=_shade(shell, 0.7), outline=INK, width=int(ow * 0.8))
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
    if style == "doodle":
        comedy_eyes(d, fx, eye_y, gap, head_w, head_h, expression, blink, talking, ow, skin)
    for side in (-1, 1) if style != "doodle" else ():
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
    if design.beard:
        beard_rgb = design.hair_rgb if design.age != "elder" else (210, 210, 206)
        jaw = (hl + head_w * 0.12, eye_y - head_h * 0.12, hr - head_w * 0.02, eye_y + head_h * 0.62)
        d.chord(jaw, 0, 180, fill=beard_rgb)  # lower face to below the chin; the mouth is drawn on top
        d.arc(jaw, 0, 180, fill=INK, width=int(ow * 0.8))
    if design.moustache:
        d.chord((fx - mw * 1.05, my - head_h * 0.09, fx + mw * 1.05, my + head_h * 0.02), 180, 360, fill=design.hair_rgb if design.age != "elder" else (210, 210, 206), outline=INK, width=int(ow * 0.6))
    open_ = max(mouth_open if talking else 0.0, {"laughing": 0.8, "shocked": 0.9, "excited": 0.4}.get(expression, 0.0))
    if talking and viseme in VISEME_SHAPES and expression not in {"laughing", "shocked"}:
        draw_viseme(d, viseme, fx, my, mw, head_h, mouth_open, ow)
    elif open_ > 0.12:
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

    if design.headphones:
        cup_x, cup_y = hl + head_w * 0.17, head_top + head_h * 0.58
        dark = (40, 42, 52)
        if design.headphones == "neck":
            cup_y = head_bottom + head_h * 0.02
            d.arc((hl + head_w * 0.1, head_bottom - head_h * 0.25, hr - head_w * 0.05, head_bottom + head_h * 0.12), 0, 180,
                  fill=dark, width=int(U * 0.05))
        else:
            d.arc((hl - head_w * 0.02, head_top - head_h * 0.08, hr + head_w * 0.02, head_top + head_h * 1.0), 190, 350,
                  fill=dark, width=int(U * 0.06))
        d.rounded_rectangle((cup_x - head_w * 0.1, cup_y - head_h * 0.12, cup_x + head_w * 0.1, cup_y + head_h * 0.12),
                            radius=head_w * 0.06, fill=dark, outline=INK, width=int(ow * 0.7))
        d.ellipse((cup_x - head_w * 0.04, cup_y - head_h * 0.05, cup_x + head_w * 0.04, cup_y + head_h * 0.05), fill=design.accent)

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

    comedy_marks(layer, expression, head_cx, head_top, head_w, head_h, fx, eye_y, gap, ow, t)
    return make_sprite(layer, box_w, box_h, unit, shadow, facing == "left", style, t, hand=(hx, hy))


VISEME_SHAPES = {"closed", "small", "mid", "wide", "round", "smile", "teeth"}
_MOUTH_RED, _TONGUE, _TEETH_WHITE = (110, 30, 40, 255), (232, 110, 120, 255), (250, 248, 240, 255)


def draw_viseme(d: ImageDraw.ImageDraw, viseme: str, fx: float, my: float, mw: float, head_h: float,
                openness: float, ow: float) -> None:
    """The mouth shaped for a sound: lips pressed for म/ब/प, an "o" for ओ/उ, a wide smile for ई/ए, the upper
    teeth on the lip for व/फ़, and an open mouth sized by loudness for आ and the rest."""

    line = int(ow * 0.8)
    o = max(0.0, min(1.0, openness))
    if viseme == "closed":
        d.line([(fx - mw * 0.62, my + head_h * 0.01), (fx + mw * 0.62, my + head_h * 0.01)], fill=INK, width=int(ow * 1.1))
        return
    if viseme == "round":
        rw, rh = mw * 0.45, head_h * (0.06 + 0.08 * o)
        d.ellipse((fx - rw, my - rh * 0.4, fx + rw, my + rh * 1.2), fill=_MOUTH_RED, outline=INK, width=line)
        return
    if viseme == "smile":
        rw, rh = mw * 1.05, head_h * (0.04 + 0.06 * o)
        d.chord((fx - rw, my - rh * 0.5, fx + rw, my + rh * 1.4), 0, 180, fill=_MOUTH_RED, outline=INK, width=line)
        d.rectangle((fx - rw * 0.7, my - rh * 0.05, fx + rw * 0.7, my + rh * 0.25), fill=_TEETH_WHITE)
        return
    if viseme == "teeth":
        rw, rh = mw * 0.75, head_h * 0.045
        d.chord((fx - rw, my - rh, fx + rw, my + rh), 0, 180, fill=_MOUTH_RED, outline=INK, width=line)
        d.rectangle((fx - rw * 0.6, my - rh * 0.2, fx + rw * 0.6, my + rh * 0.35), fill=_TEETH_WHITE)
        return
    scale = {"small": 0.55, "mid": 0.8, "wide": 1.0}.get(viseme, 0.8)
    mh = head_h * (0.035 + 0.15 * o * scale)
    width = mw * (0.75 + 0.2 * scale)
    d.chord((fx - width, my - mh * 0.3, fx + width, my + mh), 0, 180, fill=_MOUTH_RED, outline=INK, width=line)
    if o * scale > 0.45:
        d.chord((fx - width * 0.55, my + mh * 0.3, fx + width * 0.55, my + mh * 1.05), 180, 360, fill=_TONGUE)


def make_sprite(layer: Image.Image, box_w: int, box_h: int, unit: float, shadow: Image.Image, mirror: bool,
                style: str = "toon", t: float = 0.0, hand: tuple[float, float] | None = None) -> Sprite:
    """Shrink the supersampled drawing (mirrored when facing left) into a sprite whose feet are at the box floor.

    Only the drawn area is shrunk, with a 2x box average: the same smooth edges as a Lanczos resize of the
    whole box, at a fraction of the cost (the resize was most of a toon's frame time)."""

    lift, feet = box_h - unit * 0.25, unit * 1.2
    held = None
    if hand is not None:  # where a held prop goes: the front hand, relative to the paste point
        hx = hand[0] / SS
        held = ((box_w - hx if mirror else hx) - box_w / 2, feet - lift + hand[1] / SS)
    bbox = layer.getbbox()  # an RGBA image's box is where it is not transparent
    if bbox is None:
        return Sprite(None, 0, 0, box_w, lift, feet, shadow, held)
    x0, y0, x1, y1 = (bbox[0] // SS) * SS, (bbox[1] // SS) * SS, -(-bbox[2] // SS) * SS, -(-bbox[3] // SS) * SS
    small = layer.crop((x0, y0, x1, y1)).reduce(SS)
    ox, oy = x0 // SS, y0 // SS
    if style == "doodle":
        small = _doodle_finish(small, t)
    if mirror:
        small = ImageOps.mirror(small)
        ox = box_w - ox - small.width
    return Sprite(small, ox, oy, box_w, lift, feet, shadow, held)


# ---- Line comedy ("doodle") look and comedy reactions -------------------------------------------------------

DOODLE_LINE = 0.72  # thinner pencil lines
_CREAM = (250, 244, 232)
_BOILS = ((0.0, 0.0), (0.7, 0.012), (-0.6, -0.01))  # (degrees, shear) per boil frame


def _doodle_finish(small: Image.Image, t: float) -> Image.Image:
    """Muted pastel colours and a hand-drawn "boil": the drawing wobbles a little, 6 times a second."""

    rgb = Image.blend(small.convert("RGB"), Image.new("RGB", small.size, _CREAM), 0.2)
    rgb.putalpha(small.getchannel("A"))
    angle, shear = _BOILS[int(t * 6 + 1e-6) % len(_BOILS)]
    if angle == 0.0:
        return rgb
    w, h = rgb.size  # rotate and shear about the feet, so they stay planted
    a, sh = math.radians(angle), shear
    cos, sin = math.cos(a), math.sin(a)
    cx, cy = w / 2, h
    # inverse map: output (x, y) -> input
    m = (cos, sin + sh, cx - cos * cx - (sin + sh) * cy, -sin, cos, cy + sin * cx - cos * cy)
    return rgb.transform(rgb.size, Image.Transform.AFFINE, m, resample=Image.Resampling.BILINEAR)


def comedy_eyes(d: ImageDraw.ImageDraw, fx: float, eye_y: float, gap: float, head_w: float, head_h: float,
                expression: str, blink: bool, talking: bool, ow: float, skin) -> None:
    """Big white googly eyes that do most of the acting: pop when shocked, squint when angry, close when laughing."""

    rx, ry = head_w * 0.12, head_h * 0.13
    size = {"shocked": 1.45, "excited": 1.15, "confused": 1.0}.get(expression, 1.0)
    for side in (-1, 1):
        ex = fx + side * gap * 1.05
        k = size * (1.25 if expression == "confused" and side > 0 else 1.0)
        box = (ex - rx * k, eye_y - ry * k, ex + rx * k, eye_y + ry * k)
        if blink:
            d.line([(box[0], eye_y), (box[2], eye_y)], fill=INK, width=int(ow))
            continue
        if expression == "laughing" or (expression == "happy" and not talking):  # ^ ^
            d.arc((box[0], eye_y - ry * 0.4, box[2], eye_y + ry * 1.2), 200, 340, fill=INK, width=int(ow * 1.3))
            continue
        d.ellipse(box, fill=(255, 255, 255, 255), outline=INK, width=int(ow))
        pr = rx * k * (0.22 if expression == "shocked" else 0.42)
        px = ex + (0 if expression == "shocked" else rx * k * 0.35)
        py = eye_y + (ry * 0.15 if expression == "sad" else 0)
        d.ellipse((px - pr, py - pr, px + pr, py + pr), fill=INK)
        lid = {"angry": (0.55, 0.1), "skeptical": (0.45, 0.45) if side > 0 else (0.0, 0.0), "sad": (0.15, 0.5),
               "determined": (0.3, 0.15), "proud": (0.35, 0.35)}.get(expression)
        if lid and max(lid) > 0:  # an eyelid in skin colour over the top, slanted
            inner, outer = lid if side > 0 else lid[::-1]
            y_l, y_r = box[1] + (box[3] - box[1]) * inner, box[1] + (box[3] - box[1]) * outer
            pad = ow * 1.5
            d.polygon([(box[0] - pad, box[1] - pad), (box[2] + pad, box[1] - pad), (box[2] + pad, y_r), (box[0] - pad, y_l)],
                      fill=(*skin[:3], 255))
            d.line([(box[0], y_l), (box[2], y_r)], fill=INK, width=int(ow * 1.2))
    brow_in, brow_out = _BROWS.get(expression, (0.0, 0.0))
    for side in (-1, 1):
        ex = fx + side * gap * 1.05
        by = eye_y - ry * size * 1.35
        inner, outer = (ex - side * rx * 0.2, ex + side * rx * 1.1)
        d.line([(inner, by + brow_in * head_h * 1.5), (outer, by + brow_out * head_h * 1.5)], fill=INK, width=int(ow * 1.4))


def comedy_marks(layer: Image.Image, expression: str, head_cx: float, head_top: float, head_w: float, head_h: float,
                 fx: float, eye_y: float, gap: float, ow: float, t: float) -> None:
    """Manga-style reaction marks: "!" when shocked, "?" when confused, a sweat drop, anger veins, tears, sparkles."""

    d = ImageDraw.Draw(layer, "RGBA")
    pulse = 1.0 + 0.08 * math.sin(t * 12)
    red, blue = (226, 54, 54, 255), (96, 170, 240, 255)
    if expression == "shocked":
        x, y, h = head_cx + head_w * 0.55, head_top - head_h * 0.15, head_h * 0.34 * pulse
        d.rounded_rectangle((x - h * 0.11, y - h, x + h * 0.11, y - h * 0.3), radius=h * 0.1, fill=red, outline=INK, width=int(ow * 0.6))
        d.ellipse((x - h * 0.12, y - h * 0.2, x + h * 0.12, y + h * 0.04), fill=red, outline=INK, width=int(ow * 0.6))
        for ang in (-60, -90, -120):  # surprise lines
            a = math.radians(ang)
            r0, r1 = head_w * 0.62, head_w * 0.82
            d.line([(head_cx + math.cos(a) * r0, head_top + head_h * 0.35 + math.sin(a) * r0 * 1.1),
                    (head_cx + math.cos(a) * r1, head_top + head_h * 0.35 + math.sin(a) * r1 * 1.1)], fill=INK, width=int(ow))
    elif expression == "confused":
        x, y, r = head_cx + head_w * 0.6, head_top - head_h * 0.25, head_h * 0.13 * pulse
        d.arc((x - r, y - r, x + r, y + r), 180, 90, fill=INK, width=int(ow * 1.6))
        d.line([(x, y + r), (x, y + r * 1.6)], fill=INK, width=int(ow * 1.6))
        d.ellipse((x - ow, y + r * 2.0 - ow, x + ow, y + r * 2.0 + ow), fill=INK)
    elif expression == "angry":
        # A red flush over the face, composited so the face keeps its opacity
        x0, y0 = int(head_cx - head_w / 2), int(head_top)
        flush = Image.new("RGBA", (int(head_w) + 1, int(head_h) + 1), (0, 0, 0, 0))
        ImageDraw.Draw(flush).ellipse((ow, head_h * 0.42, head_w - ow, head_h - ow), fill=(235, 40, 30, 70))
        flush.putalpha(ImageChops.multiply(flush.getchannel("A"), layer.crop((x0, y0, x0 + flush.width, y0 + flush.height)).getchannel("A")))
        layer.alpha_composite(flush, (max(0, x0), max(0, y0)))
        x, y, r = head_cx - head_w * 0.12, head_top + head_h * 0.16, head_w * 0.09 * pulse
        for dx, dy, a0 in ((-1, -1, 0), (1, -1, 90), (1, 1, 180), (-1, 1, 270)):  # the anger vein cross
            d.arc((x + dx * r * 0.9 - r, y + dy * r * 0.9 - r, x + dx * r * 0.9 + r, y + dy * r * 0.9 + r),
                  a0 + 90, a0 + 180, fill=red, width=int(ow * 1.1))
    if expression in {"confused", "skeptical", "sad"} or expression == "shocked":
        x, y = head_cx - head_w * 0.5, head_top + head_h * (0.3 + 0.05 * ((t * 1.5) % 1.0))
        r = head_w * 0.06
        d.polygon([(x, y - r * 2.2), (x - r, y), (x + r, y)], fill=blue)
        d.ellipse((x - r, y - r, x + r, y + r), fill=blue, outline=INK, width=int(ow * 0.5))
    if expression in {"laughing", "sad"}:  # tears
        for side in ((-1, 1) if expression == "laughing" else (1,)):
            x = fx + side * gap * 1.6
            y = eye_y + head_h * (0.05 + (0.08 * ((t * 2) % 1.0) if expression == "sad" else 0))
            r = head_w * 0.035
            d.ellipse((x - r, y - r * 1.3, x + r, y + r * 1.3), fill=blue)
    if expression == "excited":
        for k, (dx, dy) in enumerate(((0.62, -0.05), (-0.55, 0.05), (0.45, -0.3))):
            x, y = head_cx + head_w * dx, head_top + head_h * dy
            r = head_w * 0.07 * (0.7 + 0.3 * math.sin(t * 9 + k * 2))
            d.polygon([(x, y - r * 1.6), (x + r * 0.35, y - r * 0.35), (x + r * 1.6, y), (x + r * 0.35, y + r * 0.35),
                       (x, y + r * 1.6), (x - r * 0.35, y + r * 0.35), (x - r * 1.6, y), (x - r * 0.35, y - r * 0.35)],
                      fill=(255, 210, 60, 255))
