"""Less typing on the New video page: ideas, titles and descriptions the owner can click, edit or replace.

Everything here returns text only. Nothing is saved until the owner starts the video, except `keep_ideas_ready`,
which adds a few "new" ideas to a show while the Mac is idle so the page has something to show at once.
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import exists, func, select

from app.core.errors import AppError
from app.integrations.llm import extract_json
from app.models import Channel, Episode, ScriptDraftRun, Series, Story, StoryGenerationRun, TopicIdea
from app.modules.channels.service import channel_profile, current_channel, narration_language
from app.textutil import contains_devanagari, text_similarity

logger = logging.getLogger(__name__)

IDEAS_PER_CLICK = 5
READY_IDEAS = 3  # a show with fewer unused ideas than this gets more in the background
RETRY_AFTER_S = 6 * 3600  # a show whose ideas were all rejected is not asked again and again
WAIT_FOR_MAC_S = 60
_last_try: dict[uuid.UUID, float] = {}

_PICTURE = "\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF"
# Joiners go only together with a picture: Hindi uses the same zero-width joiner inside words.
EMOJI = re.compile(f"[{_PICTURE}][{_PICTURE}\uFE0F\u200D\u20E3]*")


class SuggestBody(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    series_id: uuid.UUID | None = None
    topic_id: uuid.UUID | None = None  # the saved idea being edited: its own title is not a duplicate
    # ideas: new ones; fill: a title and description from a few words; title / description: rewrite that box only.
    what: Literal["ideas", "fill", "title", "description"] = "ideas"
    title: str = Field(default="", max_length=300)
    description: str = Field(default="", max_length=600)
    hint: str = Field(default="", max_length=300)
    avoid: list[str] = Field(default_factory=list, max_length=40)


REWRITE_SYSTEM = (
    "You help the owner of a YouTube Shorts channel describe one episode. Return a JSON array only, with 3 different "
    "options. Each option: title (what viewers see, curious and honest, max 80 characters, no emoji), angle (2 or 3 "
    "short sentences: what happens, the funny or surprising turn, and how it ends). Write both in the language given. "
    "Keep to the show's premise and use only its cast as recurring characters. Original only: no existing franchises, "
    "brands, games or celebrities. "
)
TASKS = {
    "fill": "The owner typed only a few words. Turn exactly that idea into a title and an angle; do not change the subject.",
    "title": "The angle is final: copy it unchanged. Write a new title for it, clearly different from current_title and avoid_titles.",
    "description": "The title is final: copy it unchanged. Write a new angle for it, clearly different from current_angle.",
}


def not_from_form(series: Series | None) -> str:
    """Why this show's videos cannot be started from the form ("" when they can)."""
    from app.modules.video_rendering.anime_race.episode import SHOW as RACES
    from app.modules.video_rendering.jungle_band.episode import SHOW

    if series is not None and series.name == SHOW:
        return "This show's songs are made from music sheets, so they can't be started from this page."
    if series is not None and series.name == RACES:
        return "The races of this show are made from race sheets, so they can't be started from this page."
    return ""


def makes_races(series: Series | None) -> bool:
    """The racing show: its schedule takes finished race sheets, not ideas that the AI writes out."""
    from app.modules.video_rendering.anime_race.episode import SHOW

    return series is not None and series.name == SHOW


def not_from_schedule(series: Series | None) -> str:
    """Why this show cannot make its videos for its publish times by itself ("" when it can)."""

    return "" if makes_races(series) else not_from_form(series)


def clean_title(text: str) -> str:
    return " ".join(EMOJI.sub("", str(text or "")).split())[:100].strip(" -–|")


def _unused(channel_id: uuid.UUID, series_id: uuid.UUID | None):
    """Ideas nobody has started yet: no stories written and no story run."""
    return select(TopicIdea).where(
        TopicIdea.channel_id == channel_id, TopicIdea.series_id == series_id, TopicIdea.status.in_(("new", "accepted")),
        ~exists().where(Story.topic_id == TopicIdea.id), ~exists().where(StoryGenerationRun.topic_id == TopicIdea.id),
    )


def saved_ideas(db, series_id: uuid.UUID | None) -> dict:
    from app.modules.series.service import get_series

    channel = current_channel(db)
    series = get_series(db, channel, series_id) if series_id else None
    rows = db.scalars(_unused(channel.id, series_id).order_by(TopicIdea.first_seen_at.desc()).limit(12)).all()
    return {
        "blocked": not_from_form(series),
        "ideas": [{"topic_id": str(row.id), "title": row.title, "description": (row.angle or row.description or "")[:600]} for row in rows],
    }


def wait_for_mac(model) -> None:
    """A local model may have to wait for a long render. Say so quickly instead of leaving the owner waiting."""
    from app.core.config import get_settings
    from app.core.gpu import GpuBusy, GpuLock

    if getattr(model, "provider", "") != "ollama":
        return
    gpu = GpuLock(get_settings().gpu_lock_path or None)
    try:
        gpu.acquire("checking", WAIT_FOR_MAC_S)
    except GpuBusy as exc:
        raise AppError("The Mac is busy making a video, so it can't write ideas now. Type your own, or try again when it is done.", 409) from exc
    finally:
        gpu.release()


def in_language(text: str, language: str) -> bool:
    return language != "hi" or contains_devanagari(text)


def suggest(db, body: SuggestBody, *, llm="auto", search=None) -> dict:
    from app.modules.series import service as shows

    channel = current_channel(db)
    series = shows.get_series(db, channel, body.series_id) if body.series_id else None
    if not_from_form(series):
        raise AppError(not_from_form(series), 409)
    if body.what == "fill" and len(body.title + body.description) < 3:
        raise AppError("Type a few words about the video first.", 422)
    if body.what == "title" and not (body.description or body.title):
        raise AppError("Write what happens first, then the app can write a title for it.", 422)
    if body.what == "description" and len(body.title) < 3:
        raise AppError("Write a title first, then the app can describe it.", 422)
    language = (series.language if series else "") or narration_language(channel)
    model = shows._model(llm)
    try:
        wait_for_mac(model)
        if body.what == "ideas":
            found, _rejected, _searches = shows.episode_ideas(
                db, channel, series, IDEAS_PER_CLICK, model=model, hint=body.hint, avoid=body.avoid, suggest=search)
            db.commit()
            options = [{"title": clean_title(row["title"]), "description": row["angle"]} for row in found]
            options = [o for o in options if in_language(o["title"], language) and in_language(o["description"], language)]
            if not options:
                raise AppError("No good new ideas this time. Try again, or add a hint.", 502)
            return {"options": options}
        return {"options": _rewrite(db, channel, series, body, model, language)}
    finally:
        shows._close(model)


def _rewrite(db, channel: Channel, series: Series | None, body: SuggestBody, model, language: str) -> list[dict]:
    from app.modules.series import service as shows

    titles = [row for row in db.scalars(select(TopicIdea.title).where(
        TopicIdea.channel_id == channel.id, *([TopicIdea.id != body.topic_id] if body.topic_id else []),
    ).order_by(TopicIdea.first_seen_at.desc()).limit(200))]
    prompt = {
        "task": TASKS[body.what], "language": "Hindi (Devanagari)" if language == "hi" else "English",
        **shows.show_brief(db, channel, series), "current_title": body.title, "current_angle": body.description,
        "owner_hint": body.hint, "avoid_titles": (body.avoid + titles)[:60],
    }
    result, _cost = shows._complete(db, channel, model, REWRITE_SYSTEM, json.dumps(prompt, ensure_ascii=False), f"new_video.{body.what}")
    db.commit()
    try:
        items = extract_json(result.text)
    except (ValueError, TypeError) as exc:
        raise AppError("The AI reply could not be read. Try again.", 502) from exc
    if isinstance(items, dict):
        items = next((v for v in items.values() if isinstance(v, list)), [items])
    options = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        # The box the owner did not ask to change stays exactly as it is, whatever the model returned.
        title = body.title if body.what == "description" else clean_title(item.get("title"))
        text = body.description if body.what == "title" else " ".join(str(item.get("angle") or "").split())[:600]
        new = title if body.what == "title" else text
        old = body.title if body.what == "title" else body.description
        if len(title) < 3 or not new or not in_language(new, language) or shows.safety_issues(f"{title} {text}", channel):
            continue
        if body.what == "fill" and not in_language(title, language):
            continue
        if body.what != "fill" and new.casefold() == old.casefold():
            continue
        if body.what != "description" and any(text_similarity(title, other) >= 0.6 for other in titles):
            continue
        options.append({"title": title, "description": text})
    if not options:
        raise AppError("Nothing usable came back this time. Try again, or add a hint.", 502)
    return options


# ---------------------------------------------------------------- YouTube title, description and tags

class YouTubeTextBody(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    what: Literal["title", "description", "tags"]
    title: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=5000)
    tags: list[str] = Field(default_factory=list, max_length=30)
    hint: str = Field(default="", max_length=300)


YOUTUBE_SYSTEM = (
    "You write the YouTube text for one finished Short. Return one JSON object only with one key, the field asked for. "
    "title: curious and honest, max 90 characters, no emoji. description: 2 or 3 short sentences about what really "
    "happens, then a line with 3 hashtags. tags: a list of 8 to 12 search phrases of 1 to 4 words, without #. "
    "Use the language given (tags may mix Hindi and English). Say only what the script shows: no invented facts, "
    "names, links or promises, no brands, and make it clearly different from the current text."
)


def youtube_text(db, episode_id: uuid.UUID, body: YouTubeTextBody, *, llm="auto") -> dict:
    """A new title, description or tag list for the publish panel. Returned, not saved; never after the upload."""
    from app.integrations.llm import maybe_llm
    from app.models import PublishingJob, Script
    from app.modules.publishing.service import _normalize_tags
    from app.modules.series import service as shows

    channel = current_channel(db)
    episode = db.get(Episode, episode_id)
    if episode is None or episode.channel_id != channel.id:
        raise AppError("Episode not found", 404)
    job = db.scalars(select(PublishingJob).where(PublishingJob.episode_id == episode.id)).first()
    if episode.youtube_video_id or (job is not None and (job.youtube_video_id or job.status == "uploading")):
        raise AppError("This video is already on YouTube. Change its text in YouTube Studio.", 409)
    script = db.get(Script, episode.script_id)
    if script is None:
        raise AppError("Script not found for episode", 404)
    payload = script.payload or {}
    language = payload.get("language") or narration_language(channel)
    model = maybe_llm("topic.suggest") if llm == "auto" else llm
    if model is None:
        raise AppError("Add an AI key on the Account page to write this for you", 422)
    try:
        wait_for_mac(model)
        prompt = {"field": body.what, "language": "Hindi (Devanagari)" if language == "hi" else "English",
                  "script": (script.narration or "")[:4000], "current_title": body.title,
                  "current_description": body.description[:1500], "current_tags": body.tags, "owner_hint": body.hint}
        result, _cost = shows._complete(db, channel, model, YOUTUBE_SYSTEM, json.dumps(prompt, ensure_ascii=False), f"youtube.{body.what}")
        db.commit()
    finally:
        shows._close(model)
    try:
        reply = extract_json(result.text)
        value = reply.get(body.what) if isinstance(reply, dict) else None
    except (ValueError, TypeError) as exc:
        raise AppError("The AI reply could not be read. Try again.", 502) from exc
    if body.what == "tags":
        value = _normalize_tags([str(tag).lstrip("#") for tag in value]) if isinstance(value, list) else []
        good, text = len(value) >= 3, " ".join(value)
    else:
        value = clean_title(value) if body.what == "title" else str(value or "").strip()[:5000]
        text = value
        good = len(value) >= (8 if body.what == "title" else 20) and in_language(value, language)
    if not good or shows.safety_issues(text, channel):
        raise AppError("Nothing usable came back this time. Try again.", 502)
    return {body.what: value}


# ---------------------------------------------------------------- ideas ready before they are needed

def _busy(db) -> bool:
    active = ("queued", "running")
    return bool(
        db.scalar(select(func.count()).select_from(Episode).where(Episode.state == "rendering"))
        or db.scalar(select(func.count()).select_from(ScriptDraftRun).where(ScriptDraftRun.status.in_(active)))
        or db.scalar(select(func.count()).select_from(StoryGenerationRun).where(StoryGenerationRun.status.in_(active)))
    )


def keep_ideas_ready(db, channel: Channel, *, llm="auto", search=None) -> dict:
    """Give one show that is running low five more ideas. One show per call, only on the local model (free)."""
    from app.integrations.llm import maybe_llm
    from app.modules.series.service import _close, generate_topics

    if _busy(db):
        return {"skipped": "busy"}
    now = time.monotonic()
    for series in db.scalars(select(Series).where(Series.channel_id == channel.id, Series.status == "active").order_by(Series.sort_order)):
        if not_from_form(series) or now - _last_try.get(series.id, -RETRY_AFTER_S) < RETRY_AFTER_S:
            continue
        unused = db.scalar(select(func.count()).select_from(_unused(channel.id, series.id).subquery()))
        if unused >= READY_IDEAS:
            continue
        model = maybe_llm("series") if llm == "auto" else llm
        if getattr(model, "provider", "") != "ollama":
            _close(model)
            return {"skipped": "only on this Mac's own AI"}
        _close(model)
        wait_for_mac(model)
        _last_try[series.id] = now
        made = generate_topics(db, channel, series.id, IDEAS_PER_CLICK, llm=llm, suggest=search)
        return {"show": series.name, "created": len(made["created"])}
    return {"skipped": "every show has ideas"}
