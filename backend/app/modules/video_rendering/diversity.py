"""Diversity check: what a new video reuses from the channel's recent videos.

Each render stores a fingerprint in its quality report (look, palette, narrator voice, music track, main
characters' descriptions, shot pattern). Before the video can auto-publish, the fingerprint is compared with
the last few videos; unplanned repeats become warnings (which hold auto-publish) with what to change.
Series episodes may share their cast and look on purpose, so those are not counted as repeats.
"""

from __future__ import annotations

from pathlib import Path

from app.textutil import text_similarity

RECENT_VIDEOS = 5
SAME_CHARACTER = 0.7  # description similarity that reads as "the same character again"
SAME_SHAPE_BITS = 10  # of 64: design sheets this close in outline ...
SAME_COLOURS = 0.75  # ... and this close in colours are the same design drawn again


def picture_signature(path: Path) -> dict | None:
    """A small fingerprint of a picture: its outline (64-bit difference hash of the subject's area) and its
    colours (a coarse histogram). Two design sheets that match on both are the same design drawn again,
    whatever the writer called the character."""

    try:
        from PIL import Image, ImageChops

        with Image.open(path) as image:
            image = image.convert("RGB")
            # Crop to the subject: the design sheets share a plain light background that would match anyway.
            background = Image.new("RGB", image.size, image.getpixel((2, 2)))
            box = ImageChops.difference(image, background).convert("L").point(lambda v: 255 if v > 24 else 0).getbbox()
            subject = image.crop(box) if box else image
            grey = subject.convert("L").resize((9, 8), Image.LANCZOS)
            pixels = list(grey.getdata())
            bits = "".join("1" if pixels[r * 9 + c] > pixels[r * 9 + c + 1] else "0" for r in range(8) for c in range(8))
            small = subject.resize((48, 48)).quantize(colors=64, method=Image.Quantize.MEDIANCUT).convert("RGB")
            histogram = [0] * 27
            for red, green, blue in small.getdata():
                histogram[(red // 86) * 9 + (green // 86) * 3 + blue // 86] += 1
        total = sum(histogram) or 1
        return {"shape": f"{int(bits, 2):016x}", "colours": [round(v / total, 3) for v in histogram]}
    except Exception:  # a fingerprint is a check, never a reason to fail a render
        return None


def same_design(a: dict | None, b: dict | None) -> bool:
    if not a or not b or not a.get("shape") or not b.get("shape"):
        return False
    shape_gap = bin(int(a["shape"], 16) ^ int(b["shape"], 16)).count("1")
    colours = sum(min(x, y) for x, y in zip(a.get("colours") or [], b.get("colours") or []))
    return shape_gap <= SAME_SHAPE_BITS and colours >= SAME_COLOURS


def fingerprint(report: dict, parsed, *, narrator: str = "", series: str = "") -> dict:
    bible = report.get("visual_bible") or {}
    music = report.get("music") or {}
    designs = (report.get("cinematic") or {}).get("designs") or {}
    return {
        "series": series or "",
        "video_type": parsed.video_type or "",
        "style": bible.get("style", ""),
        "palette": bible.get("palette", ""),
        "narrator": narrator,
        "music": music.get("track") or "",
        "characters": [
            {"name": c.name, "look": (c.appearance_prompt or f"{c.rig_type} {c.costume}").strip()[:240],
             "design": designs.get(c.id)}
            for c in parsed.characters[:4]
        ],
        "places": sorted({b.theme for b in parsed.stage_backgrounds})[:6],
    }


def repeats(current: dict, recent: list[dict], *, window: int = RECENT_VIDEOS) -> list[str]:
    """Readable notes for each unplanned repeat against the last `window` videos (newest first)."""

    recent = [item for item in recent if isinstance(item, dict)][:window]
    if not recent:
        return []
    same_series = lambda item: bool(current.get("series")) and item.get("series") == current["series"]  # noqa: E731
    notes = []
    previous = recent[0]
    if current.get("narrator") and previous.get("narrator") == current["narrator"] and not same_series(previous):
        notes.append(f"Same narrator voice as the previous video ({current['narrator']})")
    if current.get("music") and any(item.get("music") == current["music"] for item in recent):
        notes.append(f"Music track used in one of the last {window} videos ({current['music']})")
    for item in recent:
        if same_series(item):
            continue
        if current.get("style") and (item.get("style"), item.get("palette")) == (current["style"], current.get("palette")):
            notes.append(f"Same look as a recent video ({current['style']}, {current['palette']})")
            break
    for character in current.get("characters") or []:
        for item in recent:
            if same_series(item):
                continue
            twin = next((other for other in item.get("characters") or []
                         if text_similarity(character["look"], other.get("look", "")) >= SAME_CHARACTER
                         or same_design(character.get("design"), other.get("design"))), None)
            if twin:
                notes.append(f"{character['name']} looks like {twin.get('name')} from a recent video")
                break
    return notes
