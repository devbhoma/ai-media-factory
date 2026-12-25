from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.tenant import bind_channel
from app.core.time import utcnow
from app.models import Channel, ContentProfile, OAuthCredential, TrendSource, Workspace
from app.modules.channels.defaults import (
    CHANNEL_NAME,
    DEFAULT_DAILY_RENDER_CAP,
    DEFAULT_DAILY_SCRIPT_CAP,
    DEFAULT_KEYWORDS,
    DEFAULT_SERIES,
)
from app.modules.video_types import ALL_VIDEO_TYPES, RenderConfig
from app.schemas.script import NarrationLanguage


def seed_if_needed(db) -> Channel:
    """The oldest channel, creating a first workspace and channel on an empty database (tests and tools)."""
    channel = db.scalars(select(Channel).order_by(Channel.created_at.asc())).first()
    if channel:
        return channel
    workspace = Workspace(name="Default workspace", uses_env_keys=True)
    db.add(workspace)
    db.flush()
    return create_channel(db, workspace.id)


def create_channel(db, workspace_id, name: str = CHANNEL_NAME) -> Channel:
    channel = Channel(
        workspace_id=workspace_id,
        name=name,
        language=get_settings().default_channel_language,
        made_for_kids=False,
        approval_required=True,
        auto_publish_public=False,
        daily_script_cap=DEFAULT_DAILY_SCRIPT_CAP,
        daily_render_cap=DEFAULT_DAILY_RENDER_CAP,
        seed_keywords=list(DEFAULT_KEYWORDS),
        image_provider="placeholder",
        voice_provider="auto",
    )
    db.add(channel)
    db.flush()
    db.add(
        ContentProfile(
            channel_id=channel.id,
            niche="curiosity_entertainment",
            series=list(DEFAULT_SERIES),
            audience="General English-speaking audience",
            default_format="short",
            visual_style="Bold illustrated scenes, high contrast, no copyrighted characters or logos",
            voice_style="Warm, clear, curious narrator",
            language=get_settings().default_channel_language,
        )
    )
    db.add(
        TrendSource(
            channel_id=channel.id,
            kind="youtube_search",
            name="YouTube search",
            enabled=True,
            config={},
        )
    )
    db.add(
        TrendSource(
            channel_id=channel.id,
            kind="rss",
            name="Google News RSS",
            enabled=True,
            config={},
        )
    )
    db.commit()
    db.refresh(channel)
    return channel


def current_channel(db) -> Channel:
    """The channel this request or job was bound to. Never guesses: an unbound session is a bug."""
    workspace_id = db.info.get("workspace_id")
    if workspace_id is None:
        raise AppError("No workspace selected", 403)
    channel_id = db.info.get("channel_id")
    channel = db.get(Channel, channel_id) if channel_id else None
    if channel is None:
        channel = db.scalars(
            select(Channel).where(Channel.workspace_id == workspace_id).order_by(Channel.created_at.asc())
        ).first()
    if channel is None:
        raise AppError("This workspace has no channel yet", 404)
    return bind_channel(db, channel)


def narration_language(channel: Channel) -> NarrationLanguage:
    # Older Hindi setups selected the Hindi voice while leaving the channel language at English.
    return "hi" if channel.voice_provider == "hindi" or channel.language.lower().startswith("hi") else "en"


def channel_profile(db, channel: Channel) -> ContentProfile | None:
    return db.scalars(
        select(ContentProfile).where(ContentProfile.channel_id == channel.id)
    ).first()


def channel_sources(db, channel: Channel) -> list[TrendSource]:
    return list(
        db.scalars(select(TrendSource).where(TrendSource.channel_id == channel.id)).all()
    )


def youtube_connected(db, channel: Channel) -> bool:
    row = db.scalars(
        select(OAuthCredential).where(
            OAuthCredential.channel_id == channel.id,
            OAuthCredential.provider == "youtube",
        )
    ).first()
    return row is not None


def _note_audience_change(db, channel: Channel) -> None:
    """Keep a visible note when uploads start being declared made for kids: it turns off comments and notifications."""

    from app.modules.ops.alerts import AUDIENCE, raise_alert, resolve_alerts

    if channel.made_for_kids:
        raise_alert(db, kind=AUDIENCE, channel_id=channel.id, severity="warning", commit=False,
                    message="New uploads are now declared 'made for kids'. YouTube turns off comments, notifications "
                            "and some features on them. Turn this off in Settings if the channel is not aimed at children.")
    else:
        resolve_alerts(db, kind=AUDIENCE, channel_id=channel.id, commit=False)


def checked_image_provider(db, channel: Channel, choice: str) -> str:
    """A valid picture setting. Local models run on the owner's Mac, so only the owner's workspace may use them."""

    from app.modules.image_generation.local import local_available
    from app.modules.image_generation.service import IMAGE_PROVIDERS

    if choice not in IMAGE_PROVIDERS:
        raise AppError(f"Image provider must be one of: {', '.join(IMAGE_PROVIDERS)}")
    if choice in ("local", "local_first"):
        workspace = db.get(Workspace, channel.workspace_id)
        if workspace is None or not workspace.uses_env_keys:
            raise AppError("Local pictures are only available in the owner's workspace", 403)
        if not local_available():
            raise AppError("The local picture model is not installed on this computer", 422)
    return choice


def update_settings(db, payload: dict) -> Channel:
    channel = current_channel(db)
    if payload.get("made_for_kids") is not None and bool(payload["made_for_kids"]) != bool(channel.made_for_kids):
        channel.made_for_kids = bool(payload["made_for_kids"])
        _note_audience_change(db, channel)
    if payload.get("blocked_terms") is not None:
        channel.blocked_terms = list(dict.fromkeys(
            " ".join(str(term).split()).lower()[:60] for term in payload["blocked_terms"] if str(term).strip()
        ))[:200]
    if payload.get("auto_publish_public") is True:
        raise AppError("Public auto-publish stays off until a format is validated.")
    if "name" in payload and payload["name"]:
        channel.name = payload["name"].strip()[:200]
    if "seed_keywords" in payload and payload["seed_keywords"] is not None:
        keywords = []
        for keyword in payload["seed_keywords"]:
            cleaned = str(keyword).strip()
            if cleaned and cleaned not in keywords:
                keywords.append(cleaned[:200])
        if not keywords:
            raise AppError("Keep at least one seed keyword")
        channel.seed_keywords = keywords[:20]
    if payload.get("daily_script_cap") is not None:
        channel.daily_script_cap = int(payload["daily_script_cap"])
    if payload.get("daily_render_cap") is not None:
        channel.daily_render_cap = int(payload["daily_render_cap"])
    if payload.get("image_provider"):
        channel.image_provider = checked_image_provider(db, channel, payload["image_provider"])
    if payload.get("ai_routes") is not None:
        from app.integrations.ai_tasks import clean_routes

        try:
            routes = clean_routes(payload["ai_routes"])
        except ValueError as exc:
            raise AppError(str(exc), 422) from exc
        workspace = db.get(Workspace, channel.workspace_id)
        if routes and not (workspace and workspace.uses_env_keys):
            raise AppError("Local models are only available in the owner's workspace", 403)
        channel.ai_routes = routes
        bind_channel(db, channel)
    voice_provider = payload.get("voice_provider") or channel.voice_provider
    if voice_provider not in {"auto", "piper", "espeak", "hindi", "azure", "kokoro", "edge"}:
        raise AppError("Choose a supported voice provider")
    language = payload.get("language") or narration_language(channel)
    if voice_provider == "hindi":
        if payload.get("language") == "en" and payload.get("voice_provider") is None:
            voice_provider = "auto"
        elif payload.get("language") == "en":
            raise AppError("Select Hindi when using the Hindi narrator")
        else:
            language = "hi"
    channel.language = language
    channel.voice_provider = voice_provider
    if payload.get("pipeline_version") is not None:
        if payload["pipeline_version"] not in {"v1", "v2"}:
            raise AppError("Pipeline must be v1 (classic) or v2 (enhanced)")
        channel.pipeline_version = payload["pipeline_version"]
    if payload.get("default_video_type"):
        if payload["default_video_type"] not in ALL_VIDEO_TYPES:
            raise AppError(f"Video type must be one of: {', '.join(ALL_VIDEO_TYPES)}")
        channel.default_video_type = payload["default_video_type"]
    if payload.get("render_config") is not None:
        channel.render_config = RenderConfig.model_validate(payload["render_config"]).model_dump()
    profile = channel_profile(db, channel)
    if profile:
        profile.language = language
    sources = {source.kind: source for source in channel_sources(db, channel)}
    if "youtube_search_enabled" in payload and payload["youtube_search_enabled"] is not None:
        if "youtube_search" in sources:
            sources["youtube_search"].enabled = bool(payload["youtube_search_enabled"])
    if "rss_enabled" in payload and payload["rss_enabled"] is not None:
        if "rss" in sources:
            sources["rss"].enabled = bool(payload["rss_enabled"])
    channel.updated_at = utcnow()
    db.commit()
    db.refresh(channel)
    return channel


def update_profile(db, payload: dict) -> ContentProfile:
    channel = current_channel(db)
    profile = channel_profile(db, channel)
    if profile is None:
        profile = ContentProfile(channel_id=channel.id, niche="curiosity_entertainment")
        db.add(profile)
    profile.niche = payload["niche"].strip()
    profile.series = [str(item).strip() for item in payload["series"] if str(item).strip()]
    profile.audience = payload["audience"].strip()
    profile.visual_style = payload["visual_style"].strip()
    profile.voice_style = payload["voice_style"].strip()
    language = (payload.get("language") or narration_language(channel)).strip().lower().replace("_", "-").split("-")[0]
    if language not in {"en", "hi"}:
        raise AppError("Choose English or Hindi for the profile language", 422)
    if language == "en" and channel.voice_provider == "hindi":
        channel.voice_provider = "auto"
    channel.language = language
    profile.language = language
    profile.default_format = "short"
    profile.updated_at = utcnow()
    db.commit()
    db.refresh(profile)
    return profile
