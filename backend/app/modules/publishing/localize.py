"""Title and description in the other language (Hindi <-> English), sent with the upload.

YouTube shows a viewer the title and description in their own language when the video has a
localization for it, and search matches it too. One cheap model call per video, done once and kept in
the script payload (`localizations`), so a retried upload doesn't pay again and the owner can see it.
The YouTube Data API can't add a second audio track; that stays a manual step in YouTube Studio.
"""

from __future__ import annotations

import json
import logging

from app.integrations.llm import LLMError, extract_json, llm_cost, maybe_llm
from app.textutil import contains_devanagari

logger = logging.getLogger(__name__)

OTHER = {"hi": "en", "en": "hi"}
NAMES = {"hi": "Hindi (Devanagari script)", "en": "English"}
SYSTEM = (
    "You translate YouTube video titles and descriptions for a channel. Keep it natural for native speakers, keep "
    "character names as they are (written in the target script), keep line breaks and any 0:00 chapter times, no "
    "hashtags added, no emojis added. Title at most 100 characters. Reply with JSON only: {\"title\": ..., \"description\": ...}"
)


def video_language(payload: dict, fallback: str) -> str:
    language = str(payload.get("language") or "").strip().lower()
    if language in OTHER:
        return language
    text = f"{payload.get('title', '')} {payload.get('description', '')}"
    if text.strip():
        return "hi" if contains_devanagari(text) else "en"
    return fallback if fallback in OTHER else "en"


def localizations_for(db, channel, script, payload: dict, metadata: dict, *, llm="auto") -> tuple[str, dict]:
    """(video language, {other language: {title, description}}). Empty dict when it can't be made."""

    from app.modules.channels.service import narration_language
    from app.modules.costs.service import record_usage

    language = video_language(payload, narration_language(channel))
    target = OTHER[language]
    cached = (payload.get("localizations") or {}).get(target)
    if isinstance(cached, dict) and cached.get("title") and cached.get("source_title") == metadata["title"]:
        return language, {target: {"title": cached["title"], "description": cached.get("description", "")}}
    model = maybe_llm("localize") if llm == "auto" else llm
    if model is None:
        return language, {}
    try:
        result = model.complete(SYSTEM, json.dumps({"target_language": NAMES[target], "title": metadata["title"],
                                                    "description": metadata["description"][:4000]}, ensure_ascii=False))
        data = extract_json(result.text)
    except (LLMError, ValueError) as exc:
        logger.warning("No translated title for this upload: %s", exc)
        return language, {}
    finally:
        close = getattr(model, "close", None)
        if close and llm == "auto":
            close()
    title = " ".join(str((data or {}).get("title") or "").split())[:100] if isinstance(data, dict) else ""
    if not title:
        return language, {}
    description = str(data.get("description") or "")[:5000]
    record_usage(db, channel_id=channel.id, provider=getattr(result, "provider", "openai"), operation="publish.localize",
                 units=result.input_tokens + result.output_tokens,
                 estimated_cost_usd=llm_cost(result.input_tokens, result.output_tokens, getattr(result, "provider", None), result.model))
    if script is not None:
        script.payload = {**(script.payload or {}), "localizations": {
            target: {"title": title, "description": description, "source_title": metadata["title"]}}}
    return language, {target: {"title": title, "description": description}}
