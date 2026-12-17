"""Style director: the look of one video, picked inside its template.

The art style is the template's (never a random one). What varies per video is the palette and the
light, picked from the template's own lists and avoiding what the channel's last few videos used, so
a house style stays recognisable while no two videos look the same.
"""

from __future__ import annotations

import zlib


def choose_look(spec: dict, seed_text: str, recent: list[dict], *, locked: dict | None = None, avoid: int = 4) -> dict:
    """{"style": "template", "style_text", "palette", "lighting", "seed", "template"}.

    `spec` is a template spec as a dict (the script's pinned snapshot); `recent` the looks of the latest
    videos (newest first); `locked` a series look that must be kept."""

    look = (spec or {}).get("look") or {}
    style_text = str(look.get("art_style") or "").strip()
    palettes = [str(p) for p in look.get("palettes") or [] if str(p).strip()] or ["natural colours"]
    lighting = [str(p) for p in look.get("lighting") or [] if str(p).strip()] or ["soft daylight"]
    seed = zlib.crc32(seed_text.encode())
    if locked and locked.get("palette"):
        return {"style": "template", "style_text": style_text, "palette": locked["palette"],
                "lighting": locked.get("lighting") or lighting[0], "seed": seed}
    used_palettes = {item.get("palette") for item in recent[:avoid]}
    used_light = {item.get("lighting") for item in recent[:max(1, avoid // 2)]}
    free_palettes = [p for p in palettes if p not in used_palettes] or palettes
    free_light = [p for p in lighting if p not in used_light] or lighting
    return {"style": "template", "style_text": style_text,
            "palette": free_palettes[seed % len(free_palettes)],
            "lighting": free_light[(seed // 7) % len(free_light)], "seed": seed}


def toon_heads(template: dict | None) -> tuple[str, ...] | None:
    """Head shapes when the pinned template draws its people with the toon rig, else None."""
    chars = ((template or {}).get("spec") or {}).get("characters") or {}
    if chars.get("source") != "procedural_rig":
        return None
    return tuple((chars.get("grammar") or {}).get("heads") or ("bean", "round", "pill"))


def place_style(template: dict | None, look: dict | None) -> dict:
    """painted_background's style arguments: the template's place style and this video's look."""
    spec = (template or {}).get("spec")
    if not spec:
        return {}
    return {"style": ((spec.get("places") or {}).get("style")) or None, "look": look}
