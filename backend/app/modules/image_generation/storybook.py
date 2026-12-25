"""Storybook pictures: painted backgrounds for each place, and a reference picture for each cast member.

The storybook format paints every place once (no characters in it) and draws the channel's cast on
top with the character engine, so the characters look exactly the same in every video while the
world looks hand-painted. When the image provider accepts reference pictures (Gemini with image
quota, OpenAI), the cast's reference pictures keep painted characters consistent too.
"""

from __future__ import annotations

import zlib
from pathlib import Path

from app.core.config import ensure_storage
from app.core.time import utcnow
from app.models import Character
from app.schemas.script import StageBackground

STYLE = (
    "2D cartoon background art for a kids' animated show: flat colours, clean bold outlines, soft shading, "
    "bright friendly palette, simple shapes"
)
GROUND = (
    "Eye-level view. The horizon sits a little below the middle; the bottom third is open, flat, walkable ground "
    "with nothing standing on it, so characters can be placed there."
)
EMPTY = "No people, no animals, no characters, no faces, no text, no letters, no logo, no watermark."


def series_seed(*parts: str) -> int:
    """A stable seed so the same place in the same series is painted the same way every time."""
    return zlib.crc32("|".join(parts).encode("utf-8"))


def background_prompt(bg: StageBackground, *, style: str | None = None, look: dict | None = None) -> str:
    """The painting prompt for one place. `style` is the template's place style; `look` this video's
    palette and light (templates/director.py). Without them: the classic kids' storybook style."""

    place = (bg.description or bg.prompt or bg.theme.replace("_", " ")).strip()
    details = ", ".join(bg.elements[:6]) if bg.elements else ""
    weather = "" if bg.weather in ("clear",) else f", {bg.weather} weather"
    mood = f"Colours: {look['palette']}; light: {look['lighting']}." if look and look.get("palette") else ""
    return " ".join(part for part in (
        f"{(style or STYLE).rstrip('.')}.",
        mood,
        f"Place: {bg.theme.replace('_', ' ')}, {bg.time_of_day}{weather}. {place[:300]}.",
        f"Include: {details}." if details else "",
        GROUND,
        EMPTY,
    ) if part)


def painted_background(provider, bg: StageBackground, out_dir: Path, *, width: int, height: int, seed_key: str,
                       style: str | None = None, look: dict | None = None, source: str | None = None,
                       costs: list[float] | None = None) -> Path:
    """Paint (or reuse from the image cache) one place. Returns the picture path.

    source "flat_stage": the template's places are a near-empty pastel set drawn in pencil, with no image model. What the picture cost is appended to `costs`."""

    out = out_dir / f"place-{bg.id}.png"
    if out.is_file() and source != "flat_stage":  # a drawn stage costs nothing: redraw it so fixes show up
        return out
    if source == "flat_stage":
        from app.modules.video_rendering.engines.doodle_stage import doodle_stage

        out.parent.mkdir(parents=True, exist_ok=True)
        doodle_stage(bg, width, height, look).save(out, format="PNG")
        return out
    spent = provider.generate(background_prompt(bg, style=style, look=look), out, (width, height),
                              seed=series_seed(seed_key, bg.theme, bg.description or ""))
    if costs is not None:
        costs.append(float(spent or 0.0))
    return out


_COLOUR_NAMES = {
    "red": (220, 38, 38), "orange": (234, 88, 12), "yellow": (234, 179, 8), "green": (22, 163, 74),
    "teal": (13, 148, 136), "blue": (37, 99, 235), "navy blue": (30, 58, 138), "purple": (124, 58, 237),
    "pink": (236, 72, 153), "brown": (139, 90, 43), "light brown": (196, 150, 96), "beige": (242, 201, 165),
    "black": (31, 41, 55), "grey": (107, 114, 128), "white": (241, 245, 249),
}
_ANIMALS = {"bear", "rabbit", "bird", "owl", "lion", "tiger", "elephant", "fox", "deer", "frog", "monkey", "cat", "dog"}


def colour_name(hex_colour: str) -> str:
    """Image models don't read #RRGGBB; give them the nearest plain colour word."""
    value = (hex_colour or "").lstrip("#")
    if len(value) != 6:
        return ""
    try:
        rgb = tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return ""
    return min(_COLOUR_NAMES, key=lambda name: sum((a - b) ** 2 for a, b in zip(_COLOUR_NAMES[name], rgb)))


def reference_prompt(character: Character) -> str:
    """Species and look first, in plain words: names in other scripts and colour codes derail image models."""

    palette = character.palette or {}
    body = character.rig_type.replace("_", " ")
    animal = character.rig_type in _ANIMALS
    outfit = colour_name(palette.get("outfit_color", ""))
    skin = colour_name(palette.get("skin_color", ""))
    hair = colour_name(palette.get("hair_color", ""))
    extras = [palette.get("costume", "").replace("_", " "), palette.get("accessory", "").replace("_", " ")]
    extras = [item for item in extras if item and item not in ("casual", "none")]
    if animal:
        subject = f"a cute cartoon {body} (an animal character, not a human)"
        colours = ", ".join(part for part in (f"{skin} fur" if skin else "", f"{outfit} clothes" if outfit else "") if part)
    else:
        subject = f"a cute cartoon {body} character"
        colours = ", ".join(part for part in (f"{outfit} clothes" if outfit else "", f"{hair} hair" if hair else "",
                                              f"{skin} skin" if skin else "") if part)
    description = (character.description or "").strip()
    return " ".join(part for part in (
        f"Children's animated show character design: {subject}.",
        f"{description[:200]}." if description else "",
        f"Colours: {colours}." if colours else "",
        f"Wearing a {' and a '.join(extras)}." if extras else "",
        "One character only, full body, standing, front view, friendly expression, centred on a plain light background, "
        "flat colours, clean bold outlines.",
        "No text, no letters, no logo, no watermark.",
    ) if part)


def make_reference(provider, character: Character) -> Path:
    """Generate the cast member's reference picture and remember it on the character."""

    folder = ensure_storage() / "cast"
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"{character.id}.png"
    tmp = folder / f"{character.id}.tmp.png"
    provider.generate(reference_prompt(character), tmp, (1080, 1920), seed=series_seed(str(character.id)))
    tmp.replace(out)
    character.reference_sheet_path = str(out)
    character.updated_at = utcnow()
    return out
