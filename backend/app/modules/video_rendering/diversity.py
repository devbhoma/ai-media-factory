"""Diversity check: what a new video reuses from the channel's recent videos.

Each render stores a fingerprint in its quality report (look, palette, narrator voice, music track, main
characters' descriptions, shot pattern). Before the video can auto-publish, the fingerprint is compared with
the last few videos; unplanned repeats become warnings (which hold auto-publish) with what to change.
Series episodes may share their cast and look on purpose, so those are not counted as repeats.
"""

from __future__ import annotations

from app.textutil import text_similarity

RECENT_VIDEOS = 5
SAME_CHARACTER = 0.7  # description similarity that reads as "the same character again"


def fingerprint(report: dict, parsed, *, narrator: str = "", series: str = "") -> dict:
    bible = report.get("visual_bible") or {}
    music = report.get("music") or {}
    return {
        "series": series or "",
        "video_type": parsed.video_type or "",
        "style": bible.get("style", ""),
        "palette": bible.get("palette", ""),
        "narrator": narrator,
        "music": music.get("track") or "",
        "characters": [
            {"name": c.name, "look": (c.appearance_prompt or f"{c.rig_type} {c.costume}").strip()[:240]}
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
                         if text_similarity(character["look"], other.get("look", "")) >= SAME_CHARACTER), None)
            if twin:
                notes.append(f"{character['name']} looks like {twin.get('name')} from a recent video")
                break
    return notes
