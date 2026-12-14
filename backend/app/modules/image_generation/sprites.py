"""Sprite sets: painted cutouts of each cast member, made once and reused in every video.

From the cast member's reference picture the image provider paints ~14 variants (idle in five
expressions, two talking mouths, walk, run, sit, wave, point, jump, think), each on a plain white
background, three-quarter view facing right (the renderer flips for left). Each picture is cut out
locally: rembg when it is installed, otherwise a flood fill from the border that removes the
connected background (bold outlines stop the fill, so white fur inside the outline stays).

The result lives on `Character.sprite_set`:
    {"status": "ready" | "making" | "failed", "variants": {name: path}, "done": n, "total": n,
     "error": str, "updated_at": iso}
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from app.core.config import ensure_storage, get_settings
from app.core.time import iso, utcnow
from app.models import Character

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Variant:
    name: str
    pose: str
    expression: str
    talking: bool
    prompt: str


VARIANTS: tuple[Variant, ...] = (
    Variant("idle_neutral", "idle", "neutral", False, "standing relaxed, calm friendly face, mouth closed"),
    Variant("idle_happy", "idle", "happy", False, "standing, big happy smile, mouth closed"),
    Variant("idle_sad", "idle", "sad", False, "standing with drooping shoulders, sad face, mouth closed"),
    Variant("idle_shocked", "idle", "shocked", False, "standing, surprised: wide eyes, raised eyebrows, small round open mouth"),
    Variant("idle_angry", "idle", "angry", False, "standing, cross face with frowning eyebrows, mouth closed"),
    Variant("talk_neutral", "talk", "neutral", True, "standing and speaking: mouth clearly open mid-word, one hand slightly raised"),
    Variant("talk_happy", "talk", "happy", True, "standing and speaking happily: smiling with mouth open"),
    Variant("walk", "walk", "neutral", False, "walking to the right, mid-stride, one leg forward"),
    Variant("run", "run", "excited", False, "running fast to the right, leaning forward, arms swinging"),
    Variant("sit", "sit", "neutral", False, "sitting on the ground with legs in front"),
    Variant("wave", "wave", "happy", False, "standing and waving one hand high, smiling"),
    Variant("point", "point", "determined", False, "standing and pointing forward to the right with one arm"),
    Variant("jump", "jump", "excited", False, "jumping in the air with both arms up, joyful"),
    Variant("think", "think", "confused", False, "standing with one hand on the chin, thinking, eyes looking up"),
)

# Pose and expression families, so a missing exact match still picks something sensible.
POSE_FALLBACK = {
    "hop": "jump", "climb": "jump", "throw": "point", "examine": "think", "write": "think", "give": "point",
    "kneel": "sit", "gesture": "talk", "interact": "talk", "drive": "sit",
}
EXPRESSION_FALLBACK = {
    "laughing": "happy", "excited": "happy", "proud": "happy", "skeptical": "angry", "confused": "neutral",
    "determined": "neutral",
}

STYLE = "Flat colours, clean bold dark outlines, children's animated show style."
BACKGROUND = ("Full body with empty margin all around, on a plain flat pure white background. "
              "No shadow, no ground, no scenery, no other characters or objects. No text, no letters, no logo.")


def variant_prompt(character: Character, variant: Variant) -> str:
    from app.modules.image_generation.storybook import reference_prompt

    identity = reference_prompt(character).split(" One character only")[0]
    return " ".join((
        "The same character as in the reference picture: exactly the same design, species, colours, clothes and proportions.",
        identity,
        f"Pose and expression: {variant.prompt}.",
        "Three-quarter view, facing to the right.",
        STYLE,
        BACKGROUND,
    ))


def _rembg(image: Image.Image) -> Image.Image | None:
    try:
        from rembg import remove  # optional: pip install rembg
    except Exception:
        return None
    try:
        return remove(image).convert("RGBA")
    except Exception as exc:  # pragma: no cover - depends on the optional model
        logger.warning("rembg failed, using the border fill: %s", exc)
        return None


def _distance(a: tuple, b: tuple) -> int:
    return max(abs(int(x) - int(y)) for x, y in zip(a[:3], b[:3]))


def cut_out(image: Image.Image, *, tolerance: int = 38) -> Image.Image:
    """The character on a transparent background, cropped to it with a small margin."""

    cut = _rembg(image) if get_settings().sprite_background_key else None
    if cut is None:
        rgb = image.convert("RGB")
        w, h = rgb.size
        corners = [rgb.getpixel((x, y)) for x, y in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))]
        background = tuple(sorted(c[i] for c in corners)[1] for i in range(3))
        magic = (255, 0, 255) if _distance(background, (255, 0, 255)) > 60 else (0, 255, 0)
        step = max(8, min(w, h) // 40)
        seeds = [(x, 0) for x in range(0, w, step)] + [(x, h - 1) for x in range(0, w, step)]
        seeds += [(0, y) for y in range(0, h, step)] + [(w - 1, y) for y in range(0, h, step)]
        for seed in seeds:
            pixel = rgb.getpixel(seed)
            if pixel != magic and _distance(pixel, background) <= tolerance:
                ImageDraw.floodfill(rgb, seed, magic, thresh=tolerance)
        # Alpha: everything that isn't the fill colour.
        key = Image.new("RGB", (w, h), magic)
        diff = ImageChops.difference(rgb, key).convert("L")
        mask = diff.point(lambda v: 255 if v > 8 else 0)
        # Shrink by a pixel and soften: removes the light halo the fill leaves on anti-aliased outlines.
        mask = mask.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.8))
        cut = image.convert("RGBA")
        cut.putalpha(mask)
    box = cut.getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()
    if box is None:
        raise RuntimeError("The picture had no character in it after removing the background")
    pad = max(4, (box[3] - box[1]) // 40)
    box = (max(0, box[0] - pad), max(0, box[1] - pad), min(cut.width, box[2] + pad), min(cut.height, box[3] + pad))
    return cut.crop(box)


def sprite_folder(character: Character) -> Path:
    folder = ensure_storage() / "cast" / str(character.id) / "sprites"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def make_sprite_set(provider, character: Character, *, on_progress=None, only: list[str] | None = None) -> dict:
    """Paint and cut out every variant. Keeps finished variants when called again (resume after a failure)."""

    if not character.reference_sheet_path or not Path(character.reference_sheet_path).is_file():
        raise RuntimeError("Draw the reference picture first: every sprite is painted from it")
    if not getattr(provider, "supports_references", False):
        raise RuntimeError(
            "Sprite sets need an image provider that accepts reference pictures (OpenAI, or Gemini with image quota); "
            "without one each pose would be a different-looking character"
        )
    from app.modules.image_generation.storybook import series_seed

    folder = sprite_folder(character)
    current = dict(character.sprite_set or {})
    variants: dict[str, str] = {k: v for k, v in (current.get("variants") or {}).items() if Path(v).is_file()}
    wanted = [v for v in VARIANTS if (only is None or v.name in only)]
    cost = 0.0
    for number, variant in enumerate(wanted, start=1):
        out = folder / f"{variant.name}.png"
        if variant.name in variants and only is None:
            continue
        raw = folder / f"{variant.name}.raw.png"
        # 9:16 like every other picture: the providers' aspect settings know it, so nothing is cropped off.
        cost += provider.generate(variant_prompt(character, variant), raw, (1080, 1920),
                                  references=[character.reference_sheet_path],
                                  seed=series_seed(str(character.id), variant.name)) or 0.0
        if getattr(provider, "last_source", "") == "pollinations":
            raw.unlink(missing_ok=True)
            raise RuntimeError("The image provider ran out of quota part-way and fell back to the free illustrator, "
                               "which can't follow the reference picture. Try again when the quota is back.")
        with Image.open(raw) as img:
            cut_out(img).save(out, format="PNG")
        raw.unlink(missing_ok=True)
        variants[variant.name] = str(out)
        if on_progress:
            on_progress(number, len(wanted), dict(variants))
    return {"status": "ready", "variants": variants, "done": len(variants), "total": len(VARIANTS), "error": "",
            "cost_usd": round(cost, 4), "updated_at": iso(utcnow())}


# --- choosing a sprite while rendering -------------------------------------------------------------

def _by_name(variants: dict[str, str]) -> dict[str, Variant]:
    return {v.name: v for v in VARIANTS if v.name in variants}


def choose_variant(variants: dict[str, str], pose: str, expression: str, *, mouth_open: bool) -> str | None:
    """The best sprite for a pose and expression; talking frames prefer the open-mouth variants."""

    available = _by_name(variants)
    if not available:
        return None
    pose = POSE_FALLBACK.get(pose, pose)
    expr_family = EXPRESSION_FALLBACK.get(expression, expression)

    def score(v: Variant) -> float:
        points = 0.0
        if v.pose == pose:
            points += 4
        elif pose in ("talk", "idle") and v.pose in ("talk", "idle"):
            points += 2.5
        if v.expression == expression:
            points += 2
        elif v.expression == expr_family:
            points += 1.5
        if mouth_open and v.talking:
            points += 3
        elif not mouth_open and v.talking:
            points -= 3
        if v.name == "idle_neutral":
            points += 0.2  # the safe default on ties
        return points

    return max(available.values(), key=score).name


class SpriteBook:
    """Loaded, resized sprites for one render (cached per variant, height and direction)."""

    def __init__(self, sets: dict[str, dict[str, str]]):
        self.sets = {cid: v for cid, v in sets.items() if v}
        self._images: dict[tuple, Image.Image] = {}

    def has(self, character_id: str) -> bool:
        return character_id in self.sets

    def image(self, character_id: str, name: str, height: int, facing: str) -> Image.Image:
        height = max(8, int(height))
        key = (character_id, name, height, facing)
        if key not in self._images:
            with Image.open(self.sets[character_id][name]) as img:
                sprite = img.convert("RGBA")
            width = max(1, round(sprite.width * height / sprite.height))
            sprite = sprite.resize((width, height), Image.Resampling.LANCZOS)
            if facing == "left":
                sprite = sprite.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            self._images[key] = sprite
        return self._images[key]


def sprite_sets_for(db, channel_id, character_specs) -> dict[str, dict[str, str]]:
    """{script character id: variants} for cast members (matched by name) whose sprite set is ready."""

    from sqlalchemy import select

    rows = db.scalars(select(Character).where(Character.channel_id == channel_id, Character.is_cast.is_(True))).all()
    by_name = {row.name.strip().casefold(): row for row in rows}
    out = {}
    for spec in character_specs:
        if not getattr(spec, "locked", False):
            continue  # only the channel's cast; a character invented by one script has no sprites
        row = by_name.get((spec.name or "").strip().casefold())
        sprite_set = (row.sprite_set or {}) if row else {}
        variants = {k: v for k, v in (sprite_set.get("variants") or {}).items() if Path(v).is_file()}
        if sprite_set.get("status") == "ready" and "idle_neutral" in variants:
            out[spec.id] = variants
    return out
