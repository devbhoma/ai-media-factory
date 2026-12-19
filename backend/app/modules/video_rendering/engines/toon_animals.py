"""Animal cast in the toon style: the same flat look as the human toons (thick ink outline, big head,
tube limbs, small dot eyes), with each species' own ears, muzzle, beak, trunk, mane and tail.

They stand and move like the human toons (same poses and arm angles from toon_rig), so a scene can mix
people and animals without two drawing styles. The cost per frame is the same as a human toon: one
supersampled layer per actor.
"""

from __future__ import annotations

import math
import zlib
from dataclasses import dataclass

from PIL import Image, ImageDraw

from app.modules.video_rendering.engines.toon_rig import DOODLE_LINE, INK, SS, _ARMS, _BROWS, Sprite, _limb, _shade, _shadow, _tube, comedy_eyes, comedy_marks, identity_key, make_sprite
from app.schemas.script import CharacterSpec
from app.modules.video_types.semantics import color_to_rgb

HUMAN_DEFAULT_SKIN = {"#f2c9a5", "#f2c9a6", ""}

# Species: fur colour when the spec gives none, ears, face, tail, mouth, and how stocky the body is.
SPECIES = {
    "monkey": dict(fur=(139, 90, 43), ears="round_side", face="monkey", tail="curl", mouth="mouth", build=1.0),
    "owl": dict(fur=(120, 108, 98), ears="tufts", face="owl", tail="none", mouth="beak", build=1.12),
    "bird": dict(fur=(59, 130, 246), ears="crest", face="bird", tail="feathers", mouth="beak", build=0.95),
    "elephant": dict(fur=(156, 163, 175), ears="elephant", face="trunk", tail="thin", mouth="hidden", build=1.25),
    "rabbit": dict(fur=(241, 245, 249), ears="long", face="rabbit", tail="puff", mouth="rabbit", build=0.95),
    "bear": dict(fur=(133, 88, 56), ears="round_top", face="muzzle", tail="none", mouth="muzzle", build=1.2),
    "dog": dict(fur=(196, 146, 92), ears="floppy", face="muzzle", tail="wag", mouth="muzzle", build=1.0),
    "cat": dict(fur=(244, 162, 89), ears="pointed", face="cat", tail="long", mouth="cat", build=0.95),
    "fox": dict(fur=(234, 108, 40), ears="pointed", face="fox", tail="bushy", mouth="cat", build=0.95),
    "tiger": dict(fur=(240, 140, 40), ears="round_top", face="tiger", tail="striped", mouth="cat", build=1.1),
    "lion": dict(fur=(222, 170, 84), ears="round_top", face="lion", tail="tuft", mouth="cat", build=1.15),
    "deer": dict(fur=(176, 120, 72), ears="leaf", face="deer", tail="puff", mouth="muzzle", build=0.95),
    "frog": dict(fur=(74, 170, 80), ears="none", face="frog", tail="none", mouth="wide", build=1.05),
}
ANIMAL_RIGS = set(SPECIES)
# Drawing box per species in units: half the width and the height of the most spread-out pose (measured over
# every pose), plus a margin. A tight box is most of the speed: the supersampled layer is filled every frame.
_EXTENT = {"elephant": (1.34, 2.72), "rabbit": (1.03, 3.45), "owl": (1.11, 2.84), "bird": (1.07, 2.88),
           "cat": (1.03, 2.96), "fox": (1.03, 2.96), "lion": (1.08, 2.95), "deer": (1.03, 2.9)}


def supports(spec: CharacterSpec) -> bool:
    return spec.rig_type in ANIMAL_RIGS


@dataclass(frozen=True)
class AnimalDesign:
    species: str
    fur: tuple[int, int, int]
    belly: tuple[int, int, int]
    outfit: tuple[int, int, int]
    accent: tuple[int, int, int]
    clothing: str  # none | scarf | vest | shirt | bow
    glasses: bool
    elder: bool
    height: float


def _words(spec: CharacterSpec) -> str:
    return f"{spec.name} {spec.appearance_prompt} {spec.personality} {spec.role}".lower()


def animal_design(spec: CharacterSpec) -> AnimalDesign:
    """The fixed look of one animal: same spec, same design, every time."""

    info = SPECIES[spec.rig_type]
    h = zlib.crc32(identity_key(spec).encode())
    words = _words(spec)
    # A spec copied from a human default (skin #F2C9A5) carries no fur colour: use the outfit colour when the
    # description gives the animal that colour (a "grey owl"), else the species colour.
    skin = (spec.skin_color or "").strip().lower()
    if skin in HUMAN_DEFAULT_SKIN:
        named = any(w in words for w in ("grey", "gray", "ग्रे", "स्लेटी", "brown", "भूरा", "white", "सफ़ेद", "black", "काला"))
        fur = color_to_rgb(spec.outfit_color, info["fur"]) if named and spec.outfit_color else info["fur"]
    else:
        fur = color_to_rgb(spec.skin_color, info["fur"])
    if "white" in words or "सफ़ेद" in words or "सफेद" in words:
        fur = fur if sum(fur) > 600 else (241, 245, 249)
    belly = tuple(min(255, int(c * 0.35 + 255 * 0.65)) for c in fur) if sum(fur) < 640 else _shade(fur, 0.9)
    if spec.accessory == "scarf" or any(w in words for w in ("scarf", "दुपट्टा", "मफलर")):
        clothing = "scarf"
    elif any(w in words for w in ("vest", "jacket", "जैकेट", "बनियान")):
        clothing = "vest"
    elif any(w in words for w in ("shirt", "kurta", "कुर्ता", "शर्ट")):
        clothing = "shirt"
    elif any(w in words for w in ("bow", "ribbon", "रिबन")):
        clothing = "bow"
    else:
        clothing = "none"
    elder = any(w in words for w in ("दादी", "दादा", "नानी", "नाना", "grand", "old", "wise", "elder", "बूढ़"))
    return AnimalDesign(
        species=spec.rig_type, fur=fur, belly=belly,
        outfit=color_to_rgb(spec.outfit_color or spec.color, (220, 38, 38)),
        accent=color_to_rgb(spec.accent, (230, 92, 50)),
        clothing=clothing,
        glasses=spec.accessory == "glasses" or "glasses" in words or "चश्म" in words,
        elder=elder,
        height=info["build"] * (0.96 + ((h >> 17) % 9) / 100) * (0.92 if spec.rig_type in {"rabbit", "frog", "bird"} else 1.0),
    )


def animal_sprite(size: tuple[int, int], scale: float, spec: CharacterSpec, pose: str, expression: str, facing: str,
                  t: float, talking: bool, mouth_open: float = 0.0, style: str = "toon") -> Sprite:
    """Draw one pose of a toon animal (see toon_rig.toon_sprite)."""

    design = animal_design(spec)
    info = SPECIES[design.species]
    unit = min(size) * 0.112 * scale * design.height
    half_w, tall = _EXTENT.get(design.species, (1.09, 2.8))
    box_w, box_h = int(unit * 2 * (half_w + 0.12)), int(unit * (tall + 0.18))
    U = unit * SS
    layer = Image.new("RGBA", (box_w * SS, box_h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    ow = max(2.0, U * 0.045) * (DOODLE_LINE if style == "doodle" else 1.0)
    mid_x = box_w * SS / 2
    ground = box_h * SS - U * 0.25
    fur, belly = design.fur, design.belly
    dark = _shade(fur, 0.78)

    bob, lean, squash = 0.0, 0.0, 1.0
    if pose in {"walk", "run"}:
        bob = -abs(math.sin(t * (9 if pose == "walk" else 14))) * U * 0.06
    elif pose in {"jump", "hop", "celebrate"}:
        arc = abs(math.sin(t * (5.5 if pose == "jump" else 8)))
        bob = -arc * U * (0.32 if pose == "jump" else 0.14)
        squash = 1.06 if arc < 0.2 else 0.97
    elif pose in {"examine", "reach", "hand_over", "point"}:
        lean = U * 0.05
    if expression == "shocked":
        lean -= U * 0.04
    breathe = math.sin(t * 2.6) * U * 0.012
    stocky = info["build"]
    legs_len = U * (0.36 if design.species in {"owl", "bird", "frog"} else 0.46)
    hip_y = ground - legs_len + bob
    torso_h = U * (0.84 if design.species in {"owl", "bird"} else 0.74)
    torso_w = U * 0.62 * stocky * squash
    shoulder_y = hip_y - torso_h + breathe
    head_w = U * (1.05 if design.species != "elephant" else 1.1)
    head_h = head_w * (0.95 if design.species in {"frog", "owl"} else 1.0)
    head_cx = mid_x + lean * 1.4 + (math.sin(t * 7) * U * 0.012 if talking else 0)
    head_bottom = shoulder_y + U * 0.14
    head_top = head_bottom - head_h
    hl, hr = head_cx - head_w / 2, head_cx + head_w / 2
    limb_w = U * (0.13 if design.species != "elephant" else 0.19)
    shadow = _shadow(int(unit * 0.95 * stocky), max(4, int(unit * 0.12)))

    # Tail, behind everything
    _tail(d, info["tail"], mid_x - torso_w * 0.45 + lean, hip_y - U * 0.08, U, ow, fur, dark, t)

    # Legs and feet
    stride = math.sin(t * (9 if pose == "walk" else 14)) * (24 if pose in {"walk", "run"} else 0)
    leg_colour = (245, 158, 11) if design.species in {"owl", "bird"} else fur
    for side, sign in ((-1, 1), (1, -1)):
        hx = mid_x + side * torso_w * 0.24 + lean
        if pose == "sit":
            pts = _limb((hx, hip_y), legs_len * 0.55, legs_len * 0.6, 85, -85)
        elif pose == "kneel":
            pts = _limb((hx, hip_y), legs_len * 0.55, legs_len * 0.5, 30 * sign, -90 * sign)
        else:
            pts = _limb((hx, hip_y), legs_len * 0.52, legs_len * 0.5, stride * sign, abs(stride) * 0.4)
        width = limb_w * (0.55 if design.species in {"owl", "bird"} else 1.1)
        _tube(d, pts, width, leg_colour, ow)
        fx, fy = pts[-1]
        if design.species in {"owl", "bird"}:
            for k in (-1, 0, 1):  # three toes
                d.line([(fx, fy), (fx + U * (0.07 + 0.05 * k), fy + U * 0.05)], fill=INK, width=int(ow * 1.4))
                d.line([(fx, fy), (fx + U * (0.07 + 0.05 * k), fy + U * 0.05)], fill=leg_colour, width=max(1, int(ow * 0.7)))
        else:
            fw = U * (0.13 if design.species != "elephant" else 0.17)
            d.ellipse((fx - fw * 0.8, fy - U * 0.06, fx + fw * 1.2, fy + U * 0.06), fill=dark if design.species != "rabbit" else fur,
                      outline=INK, width=int(ow * 0.8))

    # Back arm (or wing)
    a = _ARMS.get(pose, _ARMS["idle"])
    sway = math.sin(t * 9) * 22 if pose == "walk" else math.sin(t * 2.2) * 4
    upper, fore = U * 0.34, U * 0.32
    winged = design.species in {"owl", "bird"}
    back = _limb((mid_x - torso_w * 0.38 + lean, shoulder_y + U * 0.14), upper, fore, a[2] - sway, a[3])
    _arm(d, back, limb_w, _shade(fur, 0.86), ow, U, winged)

    # Torso: fur, a lighter belly, then any clothing
    tl, tr = mid_x - torso_w / 2 + lean, mid_x + torso_w / 2 + lean
    hem = hip_y + U * 0.06
    if winged:
        d.ellipse((tl - U * 0.06, shoulder_y - U * 0.08, tr + U * 0.06, hem + U * 0.04), fill=fur, outline=INK, width=int(ow))
        d.ellipse((tl + torso_w * 0.18, shoulder_y + U * 0.1, tr - torso_w * 0.18, hem - U * 0.02), fill=belly)
        for k in range(3):  # feather scallops on the chest
            y = shoulder_y + U * (0.24 + 0.14 * k)
            d.arc((mid_x + lean - U * 0.12, y - U * 0.05, mid_x + lean + U * 0.12, y + U * 0.07), 20, 160,
                  fill=_shade(belly, 0.8), width=max(1, int(ow * 0.6)))
    else:
        d.rounded_rectangle((tl, shoulder_y, tr, hem), radius=U * 0.2, fill=fur, outline=INK, width=int(ow))
        d.ellipse((tl + torso_w * 0.2, shoulder_y + U * 0.16, tr - torso_w * 0.2, hem - U * 0.04), fill=belly)
    _clothing(d, design, tl, tr, shoulder_y, hem, mid_x + lean, U, ow)

    # Ears behind the head, the head, face markings, ears in front
    _ears_back(d, info["ears"], hl, hr, head_top, head_h, head_w, head_cx, fur, dark, ow, t)
    if design.species == "lion":
        for k in range(12):
            ang = math.radians(k * 30)
            mx, my = head_cx + math.cos(ang) * head_w * 0.55, head_top + head_h * 0.52 + math.sin(ang) * head_h * 0.55
            r = head_w * 0.24
            d.ellipse((mx - r, my - r, mx + r, my + r), fill=(176, 96, 36), outline=INK, width=int(ow * 0.8))
    head_box = (hl, head_top, hr, head_bottom)
    d.ellipse(head_box, fill=fur, outline=INK, width=int(ow))
    _ears_front(d, info["ears"], hl, hr, head_top, head_h, head_w, head_cx, fur, dark, ow)
    fx = head_cx + head_w * 0.1  # three-quarter view: features toward the facing side
    eye_y = head_top + head_h * (0.44 if design.species != "frog" else 0.2)
    _face_marks(d, info["face"], hl, hr, head_top, head_h, head_w, fx, eye_y, fur, belly, ow, U)

    # Eyes and brows (bigger for owls)
    big = design.species in {"owl", "frog"}
    gap = head_w * (0.2 if big else 0.17)
    er = head_w * (0.085 if big else 0.058) * (1.25 if expression == "shocked" else 1.0)
    blink = (t * 1.0 + (zlib.crc32(spec.id.encode()) % 100) / 37) % 3.7 < 0.12
    brow_in, brow_out = _BROWS.get(expression, (0.0, 0.0))
    if style == "doodle" and not big:
        comedy_eyes(d, fx, eye_y, gap, head_w, head_h, expression, blink, talking, ow, fur)
    for side in (-1, 1) if not (style == "doodle" and not big) else ():
        ex = fx + side * gap
        if big:
            ring = er * 1.9
            d.ellipse((ex - ring, eye_y - ring, ex + ring, eye_y + ring), fill=(255, 255, 255, 255), outline=INK, width=int(ow * 0.8))
        if blink:
            d.line([(ex - er, eye_y), (ex + er, eye_y)], fill=INK, width=int(ow * 0.9))
        elif expression == "laughing" and not talking:
            d.arc((ex - er * 1.2, eye_y - er, ex + er * 1.2, eye_y + er * 1.4), 200, 340, fill=INK, width=int(ow))
        else:
            d.ellipse((ex - er, eye_y - er * 1.2, ex + er, eye_y + er * 1.2), fill=INK)
            d.ellipse((ex - er * 0.15, eye_y - er * 0.8, ex + er * 0.45, eye_y - er * 0.2), fill=(255, 255, 255, 255))
        if design.species != "frog":
            inner, outer = (ex - side * gap * 0.15, ex + side * gap * 0.75)
            by = eye_y - head_h * (0.19 if big else 0.13)
            d.line([(inner, by + brow_in * head_h), (outer, by + brow_out * head_h)], fill=INK, width=int(ow * 1.3))
    if design.glasses:
        gr = head_w * (0.2 if big else 0.11)
        for side in (-1, 1):
            ex = fx + side * gap
            d.ellipse((ex - gr, eye_y - gr, ex + gr, eye_y + gr), outline=INK, width=int(ow * 0.9))
        d.line([(fx - gap + gr, eye_y), (fx + gap - gr, eye_y)], fill=INK, width=int(ow * 0.8))

    # Mouth: beak, muzzle, trunk or a plain toon mouth
    open_ = max(mouth_open if talking else 0.0, {"laughing": 0.8, "shocked": 0.9, "excited": 0.4}.get(expression, 0.0))
    _mouth(d, info["mouth"], design, fx, eye_y, head_w, head_h, ow, U, open_, expression, t, facing)
    if design.clothing == "scarf":  # at the neck, over the bottom of the head, with a tail hanging in front
        c = design.outfit
        neck = head_bottom - U * 0.04
        d.rounded_rectangle((head_cx - head_w * 0.36, neck - U * 0.07, head_cx + head_w * 0.36, neck + U * 0.08),
                            radius=U * 0.07, fill=c, outline=INK, width=int(ow * 0.9))
        flap = math.sin(t * 4.0) * U * 0.02
        d.polygon([(head_cx + head_w * 0.12, neck), (head_cx + head_w * 0.3 + flap, neck + U * 0.36),
                   (head_cx + head_w * 0.12 + flap, neck + U * 0.38), (head_cx + head_w * 0.02, neck + U * 0.04)],
                  fill=_shade(c, 0.9), outline=INK, width=int(ow * 0.8))

    # Front arm (or wing)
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
    front = _limb((mid_x + torso_w * 0.38 + lean, shoulder_y + U * 0.14), upper, fore, fa1, fa2)
    _arm(d, front, limb_w, fur, ow, U, winged)

    comedy_marks(layer, expression, head_cx, head_top, head_w, head_h, fx, eye_y, gap, ow, t)
    return make_sprite(layer, box_w, box_h, unit, shadow, facing == "left", style, t, hand=front[-1])


def _arm(d, pts, width, colour, ow, U, winged: bool) -> None:
    if winged:  # a wing: a broad feathered paddle
        _tube(d, pts, width * 1.5, colour, ow)
        x, y = pts[-1]
        for k in (-1, 0, 1):
            d.ellipse((x - U * 0.05 + k * U * 0.05, y - U * 0.04, x + U * 0.05 + k * U * 0.05, y + U * 0.09),
                      fill=colour, outline=INK, width=max(1, int(ow * 0.7)))
        return
    _tube(d, pts, width, colour, ow)
    x, y = pts[-1]
    r = U * 0.085
    d.ellipse((x - r, y - r, x + r, y + r), fill=_shade(colour, 0.95), outline=INK, width=int(ow * 0.8))


def _tail(d, kind, x, y, U, ow, fur, dark, t) -> None:
    swing = math.sin(t * 3.0) * 0.12
    if kind == "none":
        return
    if kind == "puff":
        r = U * 0.11
        d.ellipse((x - r * 1.4, y - r, x + r * 0.6, y + r), fill=(250, 250, 250), outline=INK, width=int(ow * 0.8))
        return
    if kind == "feathers":
        for k in (-1, 0, 1):
            d.polygon([(x, y), (x - U * 0.34, y + U * (0.05 + 0.08 * k)), (x - U * 0.3, y + U * (0.12 + 0.08 * k))],
                      fill=dark, outline=INK)
        return
    # A curve out to the back: thin (elephant), long (cat), curl (monkey), bushy (fox), wag (dog), tuft (lion)
    length = {"thin": 0.35, "wag": 0.4, "long": 0.7, "curl": 1.0, "bushy": 0.6, "striped": 0.7, "tuft": 0.6}.get(kind, 0.5)
    width = U * {"thin": 0.04, "bushy": 0.2, "wag": 0.08}.get(kind, 0.06)
    pts = []
    for i in range(9):
        u = i / 8
        curl = 230 * max(0.0, u - 0.55) / 0.45 if kind == "curl" else 0
        ang = math.radians(195 + (35 + swing * 80) * u + curl)
        r = U * length * u
        pts.append((x + math.cos(ang) * r, y - math.sin(ang) * r * 0.9 - U * length * 0.5 * u))
    _tube(d, pts, width, fur, ow)
    tx, ty = pts[-1]
    if kind == "bushy":
        r = U * 0.11
        d.ellipse((tx - r, ty - r, tx + r, ty + r), fill=(250, 250, 250), outline=INK, width=int(ow * 0.7))
    elif kind == "tuft":
        r = U * 0.08
        d.ellipse((tx - r, ty - r, tx + r, ty + r), fill=(150, 80, 30), outline=INK, width=int(ow * 0.7))
    elif kind == "striped":
        for p in pts[2::2]:
            d.ellipse((p[0] - width * 0.4, p[1] - width * 0.4, p[0] + width * 0.4, p[1] + width * 0.4), fill=(40, 30, 26))


def _ears_back(d, kind, hl, hr, top, hh, hw, hcx, fur, dark, ow, t) -> None:
    inner = (244, 182, 194)
    if kind == "elephant":
        flap = math.sin(t * 3.5) * hw * 0.05
        for side in (-1, 1):
            edge = hl if side < 0 else hr
            box = (edge - hw * 0.62 - flap if side < 0 else edge - hw * 0.12, top + hh * 0.05,
                   edge + hw * 0.12 if side < 0 else edge + hw * 0.62 + flap, top + hh * 0.95)
            d.ellipse(box, fill=_shade(fur, 0.9), outline=INK, width=int(ow))
            d.ellipse((box[0] + hw * 0.1, box[1] + hh * 0.12, box[2] - hw * 0.1, box[3] - hh * 0.12), fill=(226, 172, 180))
    elif kind == "long":
        for side, tilt in ((-1, -0.08), (1, 0.06)):
            x = hcx + side * hw * 0.2
            d.ellipse((x - hw * 0.13 + tilt * hw, top - hh * 0.75, x + hw * 0.13 + tilt * hw, top + hh * 0.2), fill=fur,
                      outline=INK, width=int(ow))
            d.ellipse((x - hw * 0.06 + tilt * hw, top - hh * 0.62, x + hw * 0.06 + tilt * hw, top + hh * 0.05), fill=inner)
    elif kind == "floppy":
        for side in (-1, 1):
            x = hl if side < 0 else hr
            d.ellipse((x - hw * 0.16, top + hh * 0.12, x + hw * 0.16, top + hh * 0.7), fill=dark, outline=INK, width=int(ow))
    elif kind == "round_side":
        for side in (-1, 1):
            x = hl if side < 0 else hr
            r = hw * 0.18
            d.ellipse((x - r, top + hh * 0.38 - r, x + r, top + hh * 0.38 + r), fill=fur, outline=INK, width=int(ow))
            d.ellipse((x - r * 0.55, top + hh * 0.38 - r * 0.55, x + r * 0.55, top + hh * 0.38 + r * 0.55), fill=(236, 200, 160))


def _ears_front(d, kind, hl, hr, top, hh, hw, hcx, fur, dark, ow) -> None:
    inner = (244, 182, 194)
    if kind in {"pointed", "tufts"}:
        for side in (-1, 1):
            x = hcx + side * hw * 0.3
            tip = (x + side * hw * 0.06, top - hh * (0.28 if kind == "pointed" else 0.22))
            base = [(x - hw * 0.16, top + hh * 0.12), tip, (x + hw * 0.16, top + hh * 0.12)]
            d.polygon(base, fill=fur if kind == "pointed" else dark, outline=INK, width=int(ow))
            if kind == "pointed":
                d.polygon([(x - hw * 0.07, top + hh * 0.06), (tip[0], tip[1] + hh * 0.12), (x + hw * 0.07, top + hh * 0.06)], fill=inner)
    elif kind == "round_top":
        for side in (-1, 1):
            x, r = hcx + side * hw * 0.34, hw * 0.15
            d.ellipse((x - r, top - r * 0.5, x + r, top + r * 1.5), fill=fur, outline=INK, width=int(ow))
            d.ellipse((x - r * 0.5, top, x + r * 0.5, top + r), fill=_shade(fur, 0.75))
    elif kind == "leaf":
        for side in (-1, 1):
            x = hl if side < 0 else hr
            d.ellipse((x - hw * 0.2, top + hh * 0.12, x + hw * 0.2, top + hh * 0.3), fill=fur, outline=INK, width=int(ow))
        for side in (-1, 1):  # small antlers
            x = hcx + side * hw * 0.18
            d.line([(x, top + hh * 0.06), (x + side * hw * 0.06, top - hh * 0.22)], fill=(120, 80, 40), width=int(ow * 1.6))
            d.line([(x + side * hw * 0.03, top - hh * 0.08), (x + side * hw * 0.16, top - hh * 0.14)], fill=(120, 80, 40), width=int(ow * 1.3))
    elif kind == "crest":
        for k in range(3):
            x = hcx + hw * (0.0 + 0.07 * k)
            d.polygon([(x - hw * 0.05, top + hh * 0.06), (x + hw * 0.02, top - hh * 0.2), (x + hw * 0.07, top + hh * 0.06)],
                      fill=_shade(fur, 0.8), outline=INK)


def _face_marks(d, kind, hl, hr, top, hh, hw, fx, eye_y, fur, belly, ow, U) -> None:
    if kind == "monkey":  # a light heart-shaped face mask
        d.ellipse((fx - hw * 0.34, eye_y - hh * 0.2, fx - hw * 0.0, eye_y + hh * 0.18), fill=(236, 200, 160))
        d.ellipse((fx - hw * 0.0, eye_y - hh * 0.2, fx + hw * 0.34, eye_y + hh * 0.18), fill=(236, 200, 160))
        d.ellipse((fx - hw * 0.3, eye_y - hh * 0.02, fx + hw * 0.3, eye_y + hh * 0.42), fill=(236, 200, 160))
    elif kind == "owl":  # a pale facial disc and a feather V between the eyes
        d.ellipse((fx - hw * 0.42, eye_y - hh * 0.3, fx + hw * 0.42, eye_y + hh * 0.34), fill=belly)
        d.line([(fx - hw * 0.12, eye_y - hh * 0.34), (fx, eye_y - hh * 0.16), (fx + hw * 0.12, eye_y - hh * 0.34)],
               fill=_shade(fur, 0.7), width=int(ow * 1.2))
    elif kind in {"muzzle", "deer"}:
        d.ellipse((fx - hw * 0.22, eye_y + hh * 0.08, fx + hw * 0.26, eye_y + hh * 0.42), fill=belly, outline=INK, width=int(ow * 0.7))
    elif kind in {"fox"}:
        d.polygon([(hl + hw * 0.08, eye_y + hh * 0.02), (fx, eye_y + hh * 0.45), (hr - hw * 0.02, eye_y + hh * 0.02),
                   (fx, eye_y + hh * 0.2)], fill=(250, 246, 240))
    elif kind in {"tiger"}:
        d.ellipse((fx - hw * 0.24, eye_y + hh * 0.08, fx + hw * 0.26, eye_y + hh * 0.4), fill=(250, 246, 240))
        for k in (-1, 1):
            d.line([(fx + k * hw * 0.42, top + hh * 0.3), (fx + k * hw * 0.3, top + hh * 0.36)], fill=(40, 30, 26), width=int(ow * 1.4))
        d.line([(fx, top + hh * 0.05), (fx, top + hh * 0.18)], fill=(40, 30, 26), width=int(ow * 1.4))
    elif kind in {"cat", "lion"}:
        d.ellipse((fx - hw * 0.2, eye_y + hh * 0.1, fx + hw * 0.24, eye_y + hh * 0.38), fill=belly)
    elif kind == "rabbit":
        d.ellipse((fx - hw * 0.18, eye_y + hh * 0.12, fx + hw * 0.22, eye_y + hh * 0.38), fill=(255, 255, 255))
    elif kind == "frog":
        pass


def _mouth(d, kind, design, fx, eye_y, hw, hh, ow, U, open_, expression, t, facing) -> None:
    my = eye_y + hh * 0.26
    mw = hw * 0.14
    if kind == "beak":
        gape = hh * 0.06 * min(1.0, open_ * 1.4)
        d.polygon([(fx - hw * 0.08, eye_y + hh * 0.06), (fx + hw * 0.08, eye_y + hh * 0.06), (fx, eye_y + hh * 0.24)],
                  fill=(245, 158, 11), outline=INK, width=int(ow * 0.8))
        if gape > hh * 0.01:
            d.polygon([(fx - hw * 0.06, eye_y + hh * 0.18 + gape), (fx + hw * 0.06, eye_y + hh * 0.18 + gape), (fx, eye_y + hh * 0.28 + gape)],
                      fill=(217, 119, 6), outline=INK, width=int(ow * 0.7))
        return
    if kind == "hidden":  # elephant: the trunk covers the mouth; a small smile shows to one side
        sway = math.sin(t * 3.2) * 0.18
        _trunk(d, fx, eye_y, hw, hh, sway, design.fur, ow)
        if open_ > 0.12:
            mx = fx + hw * 0.2
            d.chord((mx - mw * 0.6, my - hh * 0.02, mx + mw * 0.6, my + hh * 0.1 * min(1.0, open_ + 0.3)), 0, 180,
                    fill=(110, 30, 40, 255), outline=INK, width=int(ow * 0.7))
        return
    nose_y = eye_y + hh * 0.16
    if kind in {"muzzle", "cat", "rabbit"}:
        nr = hw * (0.06 if kind == "muzzle" else 0.04)
        d.ellipse((fx - nr * 1.2, nose_y - nr, fx + nr * 1.2, nose_y + nr * 0.8),
                  fill=(40, 30, 30) if kind == "muzzle" else (236, 120, 140), outline=INK, width=max(1, int(ow * 0.5)))
        if kind == "cat":
            for side in (-1, 1):
                for k in (-1, 1):
                    d.line([(fx + side * hw * 0.12, nose_y + hh * 0.05 + k * hh * 0.02),
                            (fx + side * hw * 0.36, nose_y + hh * 0.03 + k * hh * 0.05)], fill=INK, width=max(1, int(ow * 0.5)))
        my = nose_y + hh * 0.1
    if kind == "wide":
        my = eye_y + hh * 0.42
        mw = hw * 0.32
    if open_ > 0.12:
        mh = hh * (0.04 + 0.1 * min(1.0, open_))
        d.chord((fx - mw, my - mh * 0.3, fx + mw, my + mh), 0, 180, fill=(110, 30, 40, 255), outline=INK, width=int(ow * 0.8))
        if open_ > 0.45:
            d.chord((fx - mw * 0.55, my + mh * 0.3, fx + mw * 0.55, my + mh * 1.05), 180, 360, fill=(232, 110, 120, 255))
    elif expression in {"sad", "confused"}:
        d.arc((fx - mw, my, fx + mw, my + hh * 0.1), 200, 340, fill=INK, width=int(ow))
    elif expression in {"angry", "determined", "skeptical"}:
        d.line([(fx - mw * 0.8, my + hh * 0.02), (fx + mw * 0.8, my)], fill=INK, width=int(ow))
    else:
        d.arc((fx - mw, my - hh * 0.06, fx + mw, my + hh * 0.06), 20, 160, fill=INK, width=int(ow))
    if kind == "rabbit":  # two front teeth
        d.rectangle((fx - hw * 0.04, my + hh * 0.02, fx + hw * 0.04, my + hh * 0.09), fill=(255, 255, 255), outline=INK,
                    width=max(1, int(ow * 0.5)))


def _trunk(d, fx, eye_y, hw, hh, sway, fur, ow) -> None:
    p0 = (fx, eye_y + hh * 0.08)
    p1 = (fx + hw * (0.12 + sway * 0.3), eye_y + hh * 0.75)
    p2 = (fx + hw * (0.5 + sway), eye_y + hh * (0.62 - sway * 0.4))
    steps = 14
    centre, widths = [], []
    for i in range(steps + 1):
        u = i / steps
        centre.append(((1 - u) ** 2 * p0[0] + 2 * (1 - u) * u * p1[0] + u ** 2 * p2[0],
                       (1 - u) ** 2 * p0[1] + 2 * (1 - u) * u * p1[1] + u ** 2 * p2[1]))
        widths.append(hw * (0.13 - 0.07 * u))
    left, right = [], []
    for i, (x, y) in enumerate(centre):
        a, b = centre[max(0, i - 1)], centre[min(steps, i + 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        n = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / n, dx / n
        left.append((x + nx * widths[i], y + ny * widths[i]))
        right.append((x - nx * widths[i], y - ny * widths[i]))
    d.polygon(left + right[::-1], fill=_shade(fur, 0.95), outline=INK, width=int(ow))
    for i in (5, 8, 11):
        (lx, ly), (rx, ry) = left[i], right[i]
        d.line([(lx * 0.75 + rx * 0.25, ly * 0.75 + ry * 0.25), (lx * 0.25 + rx * 0.75, ly * 0.25 + ry * 0.75)],
               fill=_shade(fur, 0.7), width=max(1, int(ow * 0.6)))


def _clothing(d, design: AnimalDesign, tl, tr, shoulder_y, hem, cx, U, ow) -> None:
    colour = design.outfit
    if design.clothing == "vest":
        for side in (-1, 1):
            x0 = tl if side < 0 else tr
            d.polygon([(x0, shoulder_y + U * 0.02), (cx + side * U * 0.06, shoulder_y + U * 0.04),
                       (cx + side * U * 0.1, hem - U * 0.04), (x0, hem - U * 0.04)], fill=colour, outline=INK, width=int(ow * 0.8))
    elif design.clothing == "shirt":
        d.rounded_rectangle((tl, shoulder_y, tr, hem - U * 0.1), radius=U * 0.16, fill=colour, outline=INK, width=int(ow))
    elif design.clothing == "bow":
        r = U * 0.07
        for side in (-1, 1):
            d.polygon([(cx, shoulder_y + U * 0.06), (cx + side * r * 2, shoulder_y), (cx + side * r * 2, shoulder_y + U * 0.12)],
                      fill=colour, outline=INK)
