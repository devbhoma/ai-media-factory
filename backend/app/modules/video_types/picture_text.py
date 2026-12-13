"""Text drawn into the picture must be in the video's language.

Subtitles follow the narration. Everything else painted on screen (a scene's on-screen caption,
speech-bubble text) is checked here: a Hindi video showing "satellite tablet" reads as a mistake.
Text that fails is removed from the picture; the spoken line is untouched.
"""

from __future__ import annotations

import re

from app.schemas.script import ScriptPayload
from app.textutil import contains_devanagari

_LATIN_WORD = re.compile(r"[A-Za-z]{2,}")
# Short Latin tokens that are fine inside Hindi on-screen text (numbers with units, common symbols).
_ALLOWED_LATIN = frozenset({"ok", "km", "kg", "cm", "mm", "am", "pm", "tv", "ai"})


def fits_language(text: str, language: str) -> bool:
    text = (text or "").strip()
    if not text:
        return True
    if language == "hi":
        latin = [word for word in _LATIN_WORD.findall(text) if word.lower() not in _ALLOWED_LATIN]
        return not latin
    return not contains_devanagari(text)


def enforce_picture_language(payload: ScriptPayload) -> tuple[ScriptPayload, list[str]]:
    """Remove on-picture text that is not in the spoken language. Returns (payload, what was removed)."""

    language = payload.spoken_language
    removed: list[str] = []
    data = payload.model_dump()
    for index, scene in enumerate(data["scenes"], start=1):
        if scene.get("on_screen_text") and not fits_language(scene["on_screen_text"], language):
            removed.append(f"scene {index}: on-screen text \"{scene['on_screen_text']}\"")
            scene["on_screen_text"] = ""
        kept = []
        for prop in scene.get("props") or []:
            if prop.get("kind") == "speech_bubble" and not fits_language(prop.get("label") or "", language):
                removed.append(f"scene {index}: speech bubble \"{prop.get('label')}\"")
                continue
            kept.append(prop)
        scene["props"] = kept
    if not removed:
        return payload, []
    return ScriptPayload.model_validate(data), removed
