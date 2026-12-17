import uuid

from pydantic import ValidationError
from sqlalchemy import select

from app.core.errors import AppError
from app.core.time import utcnow
from app.models import Channel, ContentTemplate, Story, TopicIdea
from app.modules.categories.service import CategoryIndex
from app.modules.channels.service import channel_profile, narration_language
from app.modules.content_config.options import (
    CHARACTER_TYPES,
    MUSIC_MOODS,
    PRODUCTION_STYLES,
    STORYTELLING_STYLES,
    STYLE_TO_VIDEO_TYPE,
    VIDEO_TYPE_TO_STYLE,
    VISUAL_STYLES,
    label,
)
from app.modules.content_config.schema import ChannelAutomation, ContentConfig, TopicAutomation
from app.modules.video_types import default_render_config

SHORT_MIN_S = 20
SHORT_MAX_S = 60


def parse_config(raw: dict | None) -> dict:
    try:
        return ContentConfig.model_validate(raw or {}).layer()
    except ValidationError as exc:
        errors = exc.errors(include_url=False, include_input=False, include_context=False)
        raise AppError(errors[0]["msg"].removeprefix("Value error, ") if errors else "Invalid settings", 422) from exc


def topic_automation(topic: TopicIdea) -> TopicAutomation:
    return TopicAutomation.model_validate(topic.automation or {})


def channel_automation(channel: Channel) -> ChannelAutomation:
    return ChannelAutomation.model_validate(getattr(channel, "automation", None) or {})


def channel_layer(db, channel: Channel) -> dict:
    profile = channel_profile(db, channel)
    video_type = getattr(channel, "default_video_type", None) or "2d_animated"
    render = default_render_config(getattr(channel, "render_config", None) or {}, video_type=video_type)
    return {
        "production_style": VIDEO_TYPE_TO_STYLE.get(video_type, "animation_2d"),
        "character_types": ["auto"],
        "storytelling_styles": [],
        "format": "short",
        "duration_min_s": max(SHORT_MIN_S, render.duration_min_s),
        "duration_max_s": min(SHORT_MAX_S, max(render.duration_max_s, SHORT_MIN_S + 10)),
        "aspect_ratio": render.aspect_ratio,
        "narration": render.audio_mode != "sfx_and_music",
        "sound_effects": render.audio_mode != "narration_only",
        "music": "auto",
        "subtitles": render.show_subtitles,
        "language": narration_language(channel),
        "target_audience": profile.audience if profile else "General audience",
        "voice_style": profile.voice_style if profile else None,
    }


def resolve_config(
    db,
    channel: Channel,
    *,
    topic: TopicIdea | None = None,
    story: Story | None = None,
    request: dict | None = None,
    index: CategoryIndex | None = None,
) -> dict:
    """Layer channel defaults, category preferences, the topic's profile, topic overrides, story overrides."""

    layers: list[tuple[str, str, dict]] = [("channel", "Channel defaults", channel_layer(db, channel))]
    if topic is not None:
        index = index or CategoryIndex.load(db, channel.id)
        for category in index.ancestors(topic.category_id):
            if category.preferences:
                layers.append(("category", category.name, dict(category.preferences)))
        from app.modules.templates.service import is_template, resolve_template

        resolved_template = resolve_template(db, channel, topic=topic, story=story)
        # An older preferences-only profile on the topic still counts as a layer.
        profile = db.get(ContentTemplate, topic.template_id) if topic.template_id else None
        if resolved_template is not None and resolved_template.row.config:
            layers.append(("template", resolved_template.row.name, dict(resolved_template.row.config)))
        if profile is not None and not is_template(profile) and profile.config:
            layers.append(("template", profile.name, dict(profile.config)))
        if topic.config:
            layers.append(("topic", "This topic", dict(topic.config)))
    if story is not None and story.config_overrides:
        layers.append(("story", "This story", dict(story.config_overrides)))
    if request:
        layers.append(("request", "This request", parse_config(request)))
    resolved: dict = {}
    sources: dict[str, dict] = {}
    for kind, name, values in layers:
        for key, value in values.items():
            if value is None:
                continue
            resolved[key] = value
            sources[key] = {"kind": kind, "name": name}
    resolved["video_type"] = STYLE_TO_VIDEO_TYPE.get(resolved.get("production_style") or "", "auto")
    return {"config": resolved, "sources": sources, "layers": [{"kind": k, "name": n, "values": v} for k, n, v in layers]}


def render_config_for(db, channel: Channel, config: dict) -> dict:
    """Translate resolved preferences into the renderer's settings. Shorts stay inside 20-60 seconds."""

    base = dict(getattr(channel, "render_config", None) or {})
    low = max(SHORT_MIN_S, min(SHORT_MAX_S - 10, int(config.get("duration_min_s") or SHORT_MIN_S)))
    high = max(low + 5, min(SHORT_MAX_S, int(config.get("duration_max_s") or SHORT_MAX_S)))
    if config.get("narration") is False:
        audio_mode = "sfx_and_music"
    elif config.get("sound_effects") is False:
        audio_mode = "narration_only"
    else:
        audio_mode = "narration_and_sfx"
    base.update(
        {
            "aspect_ratio": config.get("aspect_ratio") or base.get("aspect_ratio") or "9:16",
            "show_subtitles": bool(config.get("subtitles")),
            "duration_min_s": low,
            "duration_max_s": high,
            "audio_mode": audio_mode,
        }
    )
    video_type = config.get("video_type") or "auto"
    if video_type != "auto":
        base["video_type"] = video_type
    if base.get("aspect_ratio") and "width" in base and "height" in base:
        base.pop("width")
        base.pop("height")
    return default_render_config(base, video_type=video_type if video_type != "auto" else None).model_dump()


LANGUAGE_INSTRUCTIONS = {
    "hi": "Hindi: write titles, premises and spoken lines in natural spoken Hindi (Devanagari script), English loanwords allowed",
    "en": "English: write titles, premises and spoken lines in simple spoken English",
}


def prompt_brief(config: dict) -> dict:
    """Human-readable preferences for the writing model."""

    characters = [label(CHARACTER_TYPES, value) for value in config.get("character_types") or []]
    brief = {
        "production_style": label(PRODUCTION_STYLES, config.get("production_style")),
        "visual_style": label(VISUAL_STYLES, config.get("visual_style")) if config.get("visual_style") else "",
        "character_preferences": characters,
        "custom_characters": config.get("custom_characters") or "",
        "storytelling": [label(STORYTELLING_STYLES, value) for value in config.get("storytelling_styles") or []],
        "format": config.get("format") or "short",
        "duration_seconds": [config.get("duration_min_s"), config.get("duration_max_s")],
        "aspect_ratio": config.get("aspect_ratio"),
        "narration": "voiceover narration" if config.get("narration", True) else "no narration; tell it visually with music and sound effects",
        "narration_style": config.get("narration_style") or "",
        "voice_style": config.get("voice_style") or "",
        "music": label(MUSIC_MOODS, config.get("music")) if config.get("music") else "",
        "sound_effects": bool(config.get("sound_effects", True)),
        "on_screen_subtitles": bool(config.get("subtitles")),
        "language": LANGUAGE_INSTRUCTIONS.get(config.get("language") or "", ""),
        "target_audience": config.get("target_audience") or "",
        "objectives": config.get("objectives") or "",
    }
    if "none" in (config.get("character_types") or []):
        brief["character_preferences"] = ["No characters: tell the story through places, objects, and motion"]
    return {key: value for key, value in brief.items() if value not in ("", [], None)}


# ---------------------------------------------------------------- templates

STARTER_TEMPLATES = [
    {
        "name": "Cartoon comedy Short",
        "description": "Funny 2D cartoon story with expressive characters and a twist ending.",
        "config": {
            "production_style": "cartoon", "character_types": ["auto"], "visual_style": "cartoon",
            "storytelling_styles": ["comedy", "twist"], "format": "short", "duration_min_s": 30,
            "duration_max_s": 50, "aspect_ratio": "9:16", "narration": True, "sound_effects": True,
            "music": "playful", "subtitles": False,
        },
    },
    {
        "name": "3D adventure Short",
        "description": "3D animated adventure with cartoon characters, built for 30-60 second Shorts.",
        "config": {
            "production_style": "animation_3d", "character_types": ["cartoon"], "visual_style": "low_poly_3d",
            "storytelling_styles": ["adventure", "comedy"], "format": "short", "duration_min_s": 30,
            "duration_max_s": 60, "aspect_ratio": "9:16", "narration": True, "sound_effects": True,
            "music": "epic", "subtitles": False,
        },
    },
    {
        "name": "Educational explainer",
        "description": "Clear motion-graphics explainer with verified facts and subtitles.",
        "config": {
            "production_style": "motion_graphics", "character_types": ["none"], "visual_style": "minimalist",
            "storytelling_styles": ["educational", "informative"], "format": "short", "duration_min_s": 35,
            "duration_max_s": 55, "aspect_ratio": "9:16", "narration": True, "sound_effects": True,
            "music": "calm", "subtitles": True,
        },
    },
    {
        "name": "Cinematic mystery",
        "description": "Moody cinematic keyframes, suspenseful narration and an unresolved twist.",
        "config": {
            "production_style": "cinematic", "character_types": ["auto"], "visual_style": "cinematic",
            "storytelling_styles": ["mystery", "suspense"], "format": "short", "duration_min_s": 35,
            "duration_max_s": 60, "aspect_ratio": "9:16", "narration": True, "sound_effects": True,
            "music": "mysterious", "subtitles": False,
        },
    },
]


def ensure_starter_templates(db, channel: Channel) -> int:
    """The built-in video templates for this channel (docs/video-templates-plan.md); older starter
    profiles already in the database stay as user profiles."""

    from app.modules.templates.service import sync_builtins

    return sync_builtins(db, channel)


def template_out(row: ContentTemplate, usage: int = 0) -> dict:
    return {
        "id": str(row.id),
        "name": row.name,
        "description": row.description or "",
        "config": row.config or {},
        "status": row.status,
        "topic_count": usage,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def get_template(db, channel_id: uuid.UUID, template_id: uuid.UUID) -> ContentTemplate:
    row = db.get(ContentTemplate, template_id)
    if row is None or row.channel_id != channel_id:
        raise AppError("Content profile not found", 404)
    return row


def save_template(db, channel: Channel, payload: dict, template_id: uuid.UUID | None = None) -> ContentTemplate:
    row = get_template(db, channel.id, template_id) if template_id else None
    name = " ".join(str(payload.get("name") or (row.name if row else "")).split())[:120]
    if len(name) < 2:
        raise AppError("Give the content profile a name", 422)
    clash = db.scalar(select(ContentTemplate.id).where(
        ContentTemplate.channel_id == channel.id, ContentTemplate.name == name,
    ))
    if clash and (row is None or clash != row.id):
        raise AppError("A content profile with that name already exists", 409)
    if row is None:
        row = ContentTemplate(channel_id=channel.id, name=name, config={})
        db.add(row)
    row.name = name
    if payload.get("description") is not None:
        row.description = str(payload["description"])[:1000]
    if payload.get("config") is not None:
        row.config = parse_config(payload["config"])
    if payload.get("status") in {"active", "archived"}:
        row.status = payload["status"]
    row.updated_at = utcnow()
    db.commit()
    db.refresh(row)
    return row
