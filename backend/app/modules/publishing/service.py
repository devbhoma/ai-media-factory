import json
import logging
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.serialize import episode_out, job_out
from app.core.config import get_settings
from app.core.tenant import bind_channel_id
from app.core.db import get_session, init_engine
from app.core.errors import AppError
from app.core.time import as_utc, iso, utcnow
from app.integrations.youtube_publish import VALID_CATEGORY_IDS, YOUTUBE_CATEGORIES, AlreadyOnYouTube, replace_thumbnail, upload_video, uploaded_video_id
from app.models import Channel, Episode, PublishingJob, Script
from app.modules.channels.service import current_channel
from app.modules.costs.service import record_usage
from app.modules.ops.quota import THUMBNAIL_UNITS
from app.modules.publishing.audience import declared_made_for_kids
from app.modules.publishing.oauth import load_credentials
from app.modules.video_rendering.thumbnail import for_youtube
from app.modules.work.context import progress as work_progress
from app.realtime import EventType, build_event, publish_event

logger = logging.getLogger(__name__)

VALID_PRIVACIES = {"public", "unlisted", "private", "scheduled"}
MAX_THUMBNAIL_BYTES = 2 * 1024 * 1024  # YouTube thumbnail limit is 2 MB
ALLOWED_THUMBNAIL_TYPES = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}

UPLOAD_PROGRESS_KEY_PREFIX = "mf:upload_progress:"
UPLOAD_PROGRESS_TTL_SECONDS = 3600
PROGRESS_EMIT_MIN_INTERVAL_SECONDS = 0.25

_PROGRESS_LOCK = threading.Lock()
_UPLOAD_PROGRESS: dict[str, dict] = {}
_LAST_PROGRESS_EMIT: dict[str, tuple[float, int, str | None]] = {}
_REDIS_PROGRESS_CLIENT = None


def _progress_redis():
    global _REDIS_PROGRESS_CLIENT
    settings = get_settings()
    if settings.app_env == "test":
        return None
    if _REDIS_PROGRESS_CLIENT is None:
        import redis

        _REDIS_PROGRESS_CLIENT = redis.Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )
    return _REDIS_PROGRESS_CLIENT


def youtube_url_for(video_id: str | None) -> str | None:
    return f"https://www.youtube.com/watch?v={video_id}" if video_id else None


def _set_progress(episode_id: uuid.UUID, **fields) -> dict:
    key = str(episode_id)
    with _PROGRESS_LOCK:
        entry = dict(_UPLOAD_PROGRESS.get(key, {}))
        entry.update(fields)
        entry["updated_at"] = iso(utcnow())
        _UPLOAD_PROGRESS[key] = entry
        snapshot = dict(entry)
    try:
        client = _progress_redis()
        if client is not None:
            client.setex(f"{UPLOAD_PROGRESS_KEY_PREFIX}{key}", UPLOAD_PROGRESS_TTL_SECONDS, json.dumps(snapshot))
    except Exception:
        pass
    return snapshot


def live_progress_for(episode_id: uuid.UUID | str) -> dict | None:
    key = str(episode_id)
    try:
        client = _progress_redis()
        if client is not None:
            raw = client.get(f"{UPLOAD_PROGRESS_KEY_PREFIX}{key}")
            if raw:
                return json.loads(raw)
    except Exception:
        pass
    with _PROGRESS_LOCK:
        entry = _UPLOAD_PROGRESS.get(key)
        return dict(entry) if entry else None


def _publish_status_payload(
    episode: Episode,
    job: PublishingJob,
    *,
    status: str,
    progress: int,
    stage: str | None,
    error: str | None = None,
    detail: str | None = None,
    youtube_video_id: str | None = None,
) -> dict:
    video_id = youtube_video_id or job.youtube_video_id or episode.youtube_video_id
    return {
        "episode_id": str(episode.id),
        "status": status,
        "progress": progress,
        "stage": stage,
        "privacy": job.privacy,
        "scheduled_for": iso(job.scheduled_for),
        "youtube_video_id": video_id,
        "youtube_url": youtube_url_for(video_id),
        "error": error,
        "detail": detail,
    }


def _should_emit_progress(episode_id: uuid.UUID, progress: int, stage: str | None) -> bool:
    key = str(episode_id)
    now = time.monotonic()
    with _PROGRESS_LOCK:
        last = _LAST_PROGRESS_EMIT.get(key)
        if last is None:
            _LAST_PROGRESS_EMIT[key] = (now, progress, stage)
            return True
        last_ts, last_pct, last_stage = last
        if (
            (now - last_ts) >= PROGRESS_EMIT_MIN_INTERVAL_SECONDS
            or abs(progress - last_pct) >= 2
            or stage != last_stage
        ):
            _LAST_PROGRESS_EMIT[key] = (now, progress, stage)
            return True
        return False


def _clear_progress_throttle(episode_id: uuid.UUID) -> None:
    with _PROGRESS_LOCK:
        _LAST_PROGRESS_EMIT.pop(str(episode_id), None)


def _episode_state_for(privacy: str) -> str:
    if privacy == "scheduled":
        return "scheduled"
    if privacy == "public":
        return "public"
    if privacy == "unlisted":
        return "unlisted"
    return "uploaded_private"


def _normalize_tags(tags: list[str] | None) -> list[str]:
    if tags is None:
        return []
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in tags:
        tag = str(raw).strip().lstrip("#")[:30]
        if not tag:
            continue
        lowered = tag.lower()
        if lowered in seen:
            continue
        seen.add(lowered)
        cleaned.append(tag)
        if len(cleaned) >= 15:
            break
    return cleaned


def _apply_metadata_to_script(
    db,
    script: Script | None,
    *,
    title: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    category_id: str | None = None,
) -> dict:
    payload = dict(script.payload) if script and isinstance(script.payload, dict) else {}
    changed = False
    if title is not None:
        cleaned_title = title.strip()
        if not cleaned_title:
            raise AppError("Video title cannot be empty")
        if len(cleaned_title) > 100:
            raise AppError("Video title must be 100 characters or fewer")
        payload["title"] = cleaned_title
        if script is not None:
            script.title = cleaned_title
        changed = True
    if description is not None:
        cleaned_desc = description.strip()
        if len(cleaned_desc) > 5000:
            raise AppError("Video description must be 5,000 characters or fewer")
        payload["description"] = cleaned_desc
        changed = True
    if tags is not None:
        payload["tags"] = _normalize_tags(tags)
        changed = True
    if category_id is not None:
        if category_id not in VALID_CATEGORY_IDS:
            raise AppError("Unsupported YouTube category")
        payload["category_id"] = category_id
        changed = True
    if changed and script is not None:
        script.payload = payload
        db.add(script)
    return payload


def get_publish_settings(db, episode_id: uuid.UUID) -> dict:
    channel = current_channel(db)
    episode = db.get(Episode, episode_id)
    if episode is None or episode.channel_id != channel.id:
        raise AppError("Episode not found", 404)
    script = db.get(Script, episode.script_id)
    payload = script.payload if script and isinstance(script.payload, dict) else {}
    job = db.scalars(select(PublishingJob).where(PublishingJob.episode_id == episode.id)).first()
    live = live_progress_for(episode.id)
    video_id = episode.youtube_video_id or (job.youtube_video_id if job else None)
    kids, kids_reason = declared_made_for_kids(db, channel, episode)
    return {
        "episode_id": str(episode.id),
        "state": episode.state,
        "title": payload.get("title") or (script.title if script else "") or "",
        "description": payload.get("description") or "",
        "tags": list(payload.get("tags") or []),
        "category_id": payload.get("category_id") if payload.get("category_id") in VALID_CATEGORY_IDS else "24",
        "made_for_kids": kids,
        "made_for_kids_reason": kids_reason,
        "has_thumbnail": bool(episode.thumbnail_path and Path(episode.thumbnail_path).is_file()),
        "has_video": bool(episode.video_path and Path(episode.video_path).is_file()),
        "duration_seconds": episode.duration_seconds,
        "youtube_video_id": video_id,
        "youtube_url": youtube_url_for(video_id),
        "job": {
            "id": str(job.id),
            "status": job.status,
            "privacy": job.privacy,
            "scheduled_for": iso(job.scheduled_for),
            "youtube_video_id": job.youtube_video_id,
            "youtube_url": youtube_url_for(job.youtube_video_id),
            "error": job.error,
            "detail": job.detail,
            "progress": live.get("progress") if live and job.status == "uploading" else (100 if job.status == "uploaded" else 0),
            "stage": live.get("stage") if live and job.status == "uploading" else None,
        }
        if job
        else None,
        "categories": YOUTUBE_CATEGORIES,
    }


def update_publish_settings(
    db,
    episode_id: uuid.UUID,
    *,
    title: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    category_id: str | None = None,
) -> dict:
    channel = current_channel(db)
    episode = db.get(Episode, episode_id)
    if episode is None or episode.channel_id != channel.id:
        raise AppError("Episode not found", 404)
    script = db.get(Script, episode.script_id)
    if script is None:
        raise AppError("Script not found for episode", 404)
    _apply_metadata_to_script(
        db,
        script,
        title=title,
        description=description,
        tags=tags,
        category_id=category_id,
    )
    db.commit()
    return get_publish_settings(db, episode_id)


def save_custom_thumbnail(
    db,
    episode_id: uuid.UUID,
    *,
    content: bytes,
    content_type: str | None,
    filename: str | None,
) -> dict:
    channel = current_channel(db)
    episode = db.get(Episode, episode_id)
    if episode is None or episode.channel_id != channel.id:
        raise AppError("Episode not found", 404)
    if not content:
        raise AppError("Thumbnail file is empty")
    if len(content) > MAX_THUMBNAIL_BYTES:
        raise AppError("Thumbnail must be 2 MB or smaller")
    ext = ALLOWED_THUMBNAIL_TYPES.get((content_type or "").lower())
    if ext is None and filename:
        suffix = Path(filename).suffix.lower()
        if suffix in {".jpg", ".jpeg"}:
            ext = ".jpg"
        elif suffix in {".png", ".webp"}:
            ext = suffix
    if ext is None:
        raise AppError("Thumbnail must be a JPG, PNG, or WebP image")
    root = get_settings().storage_path / "thumbnails"
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"{episode.id}-custom{ext}"
    target.write_bytes(content)
    episode.thumbnail_path = str(target)
    db.commit()
    return {"episode_id": str(episode.id), "has_thumbnail": True}


def send_thumbnail_to_youtube(db, episode_id: uuid.UUID) -> dict:
    """Replace the thumbnail of a video that is already on YouTube with the one saved here."""

    channel = current_channel(db)
    episode = db.get(Episode, episode_id)
    if episode is None or episode.channel_id != channel.id:
        raise AppError("Episode not found", 404)
    if not episode.youtube_video_id:
        raise AppError("This video is not on YouTube yet. Its thumbnail goes up with the video.", 409)
    chosen = for_youtube(episode.thumbnail_path)
    path = Path(chosen) if chosen else None
    if path is None or not path.is_file():
        raise AppError("This video has no thumbnail file here", 404)
    if path.stat().st_size > MAX_THUMBNAIL_BYTES:
        raise AppError("Thumbnail must be 2 MB or smaller")
    credentials = load_credentials(db, channel.id)
    try:
        title = replace_thumbnail(credentials, episode.youtube_video_id, str(path))
    except LookupError as exc:
        raise AppError(str(exc), 404) from exc
    except Exception as exc:
        raise AppError(f"YouTube did not take the thumbnail: {str(exc)[:300]}", 502) from exc
    record_usage(db, channel_id=channel.id, episode_id=episode.id, provider="youtube", operation="thumbnails.set",
                 units=THUMBNAIL_UNITS, estimated_cost_usd=0, detail={"video_id": episode.youtube_video_id})
    db.commit()
    return {"episode_id": str(episode.id), "youtube_url": youtube_url_for(episode.youtube_video_id), "title": title}


UPLOAD_STALE_MINUTES = 30


def _mark_failed(db, channel: Channel, episode: Episode, job: PublishingJob, metadata: dict, error: str) -> None:
    """Move a job to failed, notify the dashboard and open an alert. Never leaves a job at 'uploading'."""

    try:
        db.rollback()
    except Exception:
        pass
    from app.modules.publishing.upload_queue import WAITING, WAITING_NOTE, is_upload_limit

    waiting = is_upload_limit(error)
    # YouTube's daily upload cap is not something to fix: the job waits and the upload queue retries it.
    job.status = WAITING if waiting else "failed"
    job.error = error or "Upload did not start"
    job.detail = WAITING_NOTE if waiting else job.detail
    stage = "Waiting for YouTube's upload limit" if waiting else "Upload failed"
    db.commit()
    db.refresh(job)
    _clear_progress_throttle(episode.id)
    _set_progress(episode.id, status=job.status, progress=0, stage=stage, error=job.error)
    status_payload = _publish_status_payload(
        episode, job, status=job.status, progress=0, stage=stage, error=job.error,
    )
    publish_event(
        build_event(
            EventType.PUBLISH_FAILED,
            channel_id=channel.id,
            entity_type="publish_job",
            entity_id=episode.id,
            payload={
                "status": status_payload,
                "job": job_out(job, title=metadata.get("title"), progress=0, stage=stage),
            },
        )
    )


def metadata_problems(channel: Channel, metadata: dict) -> list[str]:
    """Franchise names (and, on a made-for-kids channel, unsafe words) in exactly what goes to YouTube.

    The render check runs earlier on the script; the title, description and tags can be edited after it, and the
    translated title and description are only made at upload, so this is the last look before publishing."""

    from app.textutil import find_blocklist, find_kids_unsafe

    parts = [metadata.get("title") or "", metadata.get("description") or "", " ".join(metadata.get("tags") or [])]
    for language, item in (metadata.get("localizations") or {}).items():
        parts += [item.get("title") or "", item.get("description") or ""]
    text = "\n".join(parts)
    problems = [f"someone else's character or brand: {term}" for term in find_blocklist(text, channel.blocked_terms or [])]
    if channel.made_for_kids:
        problems += [f"not suitable for kids: {term}" for term in find_kids_unsafe(text)]
    return problems


def audit_published(db, channel: Channel) -> list[dict]:
    """Published videos whose title, description, tags or translations name something on today's lists."""

    found = []
    episodes = db.scalars(select(Episode).where(Episode.channel_id == channel.id, Episode.youtube_video_id.is_not(None))).all()
    for episode in episodes:
        script = db.get(Script, episode.script_id) if episode.script_id else None
        payload = (script.payload if script else None) or {}
        localized = {lang: item for lang, item in (payload.get("localizations") or {}).items() if isinstance(item, dict)}
        metadata = {"title": payload.get("title") or (script.title if script else ""),
                    "description": payload.get("description") or "", "tags": payload.get("tags") or [],
                    "localizations": localized}
        problems = metadata_problems(channel, metadata)
        if problems:
            found.append({"episode_id": str(episode.id), "youtube_video_id": episode.youtube_video_id,
                          "title": metadata["title"], "problems": problems})
    return found


def _validate_and_prepare_job(
    db,
    episode_id: uuid.UUID,
    *,
    privacy: str,
    publish_at: datetime | None,
    title: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    category_id: str | None = None,
) -> tuple[Channel, Episode, PublishingJob, dict, bool]:
    channel = current_channel(db)
    episode = db.get(Episode, episode_id)
    if episode is None or episode.channel_id != channel.id:
        raise AppError("Episode not found", 404)
    if privacy not in VALID_PRIVACIES:
        raise AppError("Visibility must be public, unlisted, private, or scheduled")
    if privacy == "scheduled":
        if publish_at is None or as_utc(publish_at) <= utcnow():
            raise AppError("Schedule time must be in the future")
    job = db.scalars(select(PublishingJob).where(PublishingJob.episode_id == episode.id)).first()
    if job and job.youtube_video_id:
        return channel, episode, job, {}, True
    if episode.state != "approved_for_upload":
        raise AppError("Approve the video for upload after quality checks pass", 409)
    if not episode.video_path or not Path(episode.video_path).is_file():
        raise AppError("Rendered video file is missing", 409)

    script = db.get(Script, episode.script_id)
    payload = _apply_metadata_to_script(
        db,
        script,
        title=title,
        description=description,
        tags=tags,
        category_id=category_id,
    )
    resolved_title = (payload.get("title") or (script.title if script else "") or "").strip()
    if not resolved_title:
        raise AppError("Video title is required before publishing")
    from app.modules.publishing.audience import duplicate_on_channel

    twin = duplicate_on_channel(db, channel, episode, resolved_title)
    if twin is not None:
        raise AppError(f"Not uploaded. A video with this title is already on YouTube ({youtube_url_for(twin.youtube_video_id)}). "
                       "Change the title if this is a different video.", 409)

    metadata = {
        "title": resolved_title,
        "description": payload.get("description") or "",
        "tags": list(payload.get("tags") or []),
        "category_id": payload.get("category_id") if payload.get("category_id") in VALID_CATEGORY_IDS else "24",
    }
    if get_settings().publish_localizations:
        from app.modules.publishing.localize import localizations_for

        language, localized = localizations_for(db, channel, script, payload, metadata)
        metadata["language"] = language
        if localized:
            metadata["localizations"] = localized
        db.commit()
    problems = metadata_problems(channel, metadata)
    if problems:
        raise AppError("Not uploaded. The title, description or tags name " + "; ".join(problems)
                       + ". Change them in the publish settings, then publish again.", 422)

    if job is None:
        job = PublishingJob(
            episode_id=episode.id,
            channel_id=channel.id,
            status="pending",
            privacy=privacy,
            scheduled_for=publish_at if privacy == "scheduled" else None,
        )
        db.add(job)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            job = db.scalars(select(PublishingJob).where(PublishingJob.episode_id == episode.id)).one()
            if job.youtube_video_id:
                return channel, episode, job, metadata, True
    from app.modules.work.queue import open_task

    if job.status == "uploading":
        if open_task(db, "upload", episode.id) is not None:
            raise AppError("This upload is already running or waits its turn", 409)
        last = as_utc(job.updated_at)
        if last is None or (utcnow() - last).total_seconds() < UPLOAD_STALE_MINUTES * 60:
            raise AppError("Upload already in progress", 409)
        logger.warning("Restarting stale upload job %s", job.id)
    from app.modules.ops.quota import ensure_upload_quota

    ensure_upload_quota(db)
    job.status = "uploading"
    job.privacy = privacy
    job.scheduled_for = publish_at if privacy == "scheduled" else None
    job.error = None
    job.detail = None
    db.commit()
    return channel, episode, job, metadata, False


def _execute_upload(
    db,
    channel: Channel,
    episode: Episode,
    job: PublishingJob,
    metadata: dict,
    *,
    privacy: str,
    publish_at: datetime | None,
    uploader,
) -> PublishingJob:
    _clear_progress_throttle(episode.id)
    _set_progress(episode.id, status="uploading", progress=5, stage="Preparing upload…", error=None, detail=None)
    publish_event(
        build_event(
            EventType.PUBLISH_STARTED,
            channel_id=channel.id,
            entity_type="publish_job",
            entity_id=episode.id,
            payload=_publish_status_payload(
                episode,
                job,
                status="uploading",
                progress=5,
                stage="Preparing upload…",
            ),
        )
    )

    def _on_progress(pct: int, stage: str) -> None:
        work_progress(stage.split("…")[0], pct)
        _set_progress(episode.id, status="uploading", progress=pct, stage=stage)
        if _should_emit_progress(episode.id, pct, stage):
            publish_event(
                build_event(
                    EventType.PUBLISH_PROGRESS,
                    channel_id=channel.id,
                    entity_type="publish_job",
                    entity_id=episode.id,
                    payload=_publish_status_payload(
                        episode,
                        job,
                        status="uploading",
                        progress=pct,
                        stage=stage,
                    ),
                )
            )

    try:
        kwargs = {
            "video_path": episode.video_path,
            "thumbnail_path": for_youtube(episode.thumbnail_path),
            "title": metadata["title"],
            "description": metadata["description"],
            "tags": metadata["tags"],
            "made_for_kids": declared_made_for_kids(db, channel, episode)[0],
            "privacy": privacy,
            "publish_at": publish_at if privacy == "scheduled" else None,
            "category_id": metadata["category_id"],
        }
        for key in ("language", "localizations"):
            if metadata.get(key):
                kwargs[key] = metadata[key]
        try:
            result = uploader(**kwargs, progress_callback=_on_progress)
        except TypeError:
            # Support test doubles that don't accept progress_callback, category_id or the language fields
            try:
                result = uploader(**kwargs)
            except TypeError:
                for key in ("category_id", "language", "localizations"):
                    kwargs.pop(key, None)
                result = uploader(**kwargs)
    except AppError as exc:
        _mark_failed(db, channel, episode, job, metadata, str(exc))
        raise
    except AlreadyOnYouTube as exc:
        _mark_failed(db, channel, episode, job, metadata, str(exc))
        raise AppError(str(exc), 409) from exc
    except Exception as exc:
        _mark_failed(db, channel, episode, job, metadata, f"YouTube upload failed: {exc}")
        raise AppError(f"YouTube upload failed: {exc}", 502) from exc

    if isinstance(result, tuple):
        video_id, warning = result
    else:
        video_id, warning = result, None
    job.youtube_video_id = video_id
    job.status = "uploaded"
    job.detail = warning
    episode.youtube_video_id = video_id
    episode.state = _episode_state_for(privacy)
    # A scheduled video goes out at its slot; analytics windows and clean-up count from then.
    episode.published_at = publish_at if privacy == "scheduled" and publish_at else utcnow()
    record_usage(
        db,
        channel_id=channel.id,
        episode_id=episode.id,
        provider="youtube",
        operation="videos.insert",
        units=THUMBNAIL_UNITS if episode.thumbnail_path else 0,
        estimated_cost_usd=0,
        detail={"video_id": video_id, "privacy": privacy},
    )
    db.commit()
    db.refresh(job)
    db.refresh(episode)
    _clear_progress_throttle(episode.id)
    _set_progress(
        episode.id,
        status="uploaded",
        progress=100,
        stage="Published to YouTube",
        youtube_video_id=video_id,
        youtube_url=youtube_url_for(video_id),
        detail=warning,
        error=None,
    )
    status_payload = _publish_status_payload(
        episode,
        job,
        status="uploaded",
        progress=100,
        stage="Published to YouTube",
        detail=warning,
        youtube_video_id=video_id,
    )
    publish_event(
        build_event(
            EventType.PUBLISH_COMPLETED,
            channel_id=channel.id,
            entity_type="publish_job",
            entity_id=episode.id,
            payload={
                "status": status_payload,
                "job": job_out(job, title=metadata.get("title"), progress=100, stage="Published to YouTube"),
                "episode_state": episode.state,
            },
        )
    )
    publish_event(
        build_event(
            EventType.EPISODE_STATE_CHANGED,
            channel_id=channel.id,
            entity_type="episode",
            entity_id=episode.id,
            payload=episode_out(episode, metadata.get("title")),
        )
    )
    return job


def publish_episode(
    db,
    episode_id: uuid.UUID,
    *,
    privacy: str,
    publish_at: datetime | None,
    title: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    category_id: str | None = None,
    uploader=None,
) -> PublishingJob:
    channel, episode, job, metadata, already_uploaded = _validate_and_prepare_job(
        db,
        episode_id,
        privacy=privacy,
        publish_at=publish_at,
        title=title,
        description=description,
        tags=tags,
        category_id=category_id,
    )
    if already_uploaded:
        return job
    if uploader is None:
        try:
            uploader = _real_uploader(db, channel)
        except Exception as exc:
            _mark_failed(db, channel, episode, job, metadata, str(exc))
            if isinstance(exc, AppError):
                raise
            raise AppError(f"Could not prepare the YouTube upload: {exc}", 502) from exc
    return _execute_upload(
        db,
        channel,
        episode,
        job,
        metadata,
        privacy=privacy,
        publish_at=publish_at,
        uploader=uploader,
    )


def start_publish_episode(
    db,
    episode_id: uuid.UUID,
    *,
    privacy: str,
    publish_at: datetime | None,
    title: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    category_id: str | None = None,
    background=None,
) -> PublishingJob:
    earlier = db.scalar(select(PublishingJob.status).where(PublishingJob.episode_id == episode_id))
    channel, episode, job, metadata, already_uploaded = _validate_and_prepare_job(
        db,
        episode_id,
        privacy=privacy,
        publish_at=publish_at,
        title=title,
        description=description,
        tags=tags,
        category_id=category_id,
    )
    if already_uploaded:
        return job
    try:
        load_credentials(db, channel.id)
    except Exception as exc:
        _mark_failed(db, channel, episode, job, metadata, str(exc))
        if isinstance(exc, AppError):
            raise
        raise AppError(f"Could not prepare the YouTube upload: {exc}", 502) from exc

    _set_progress(episode.id, status="uploading", progress=5, stage="Starting upload…", error=None, detail=None)
    publish_event(
        build_event(
            EventType.PUBLISH_STARTED,
            channel_id=channel.id,
            entity_type="publish_job",
            entity_id=episode.id,
            payload=_publish_status_payload(
                episode,
                job,
                status="uploading",
                progress=5,
                stage="Starting upload…",
            ),
        )
    )
    channel_id = channel.id
    ep_id = episode.id
    job_id = job.id

    from app.modules.work.queue import submit

    def celery() -> None:
        from app.workers.tasks import publish_episode_task

        publish_episode_task.delay(str(channel_id), str(ep_id), str(job_id), metadata, privacy, iso(publish_at))

    submit(db, "upload", ep_id, {"channel_id": str(channel_id), "job_id": str(job_id), "metadata": metadata, "privacy": privacy,
                                 "publish_at": iso(publish_at), "again": earlier not in (None, "pending")}, background=background, celery=celery)
    return job


def adopt_upload(db, episode: Episode, job: PublishingJob, video_id: str) -> None:
    """The video did reach YouTube before the worker ended: record it instead of sending it again."""

    job.youtube_video_id, job.status, job.error = video_id, "uploaded", None
    episode.youtube_video_id = video_id
    episode.state = _episode_state_for(job.privacy)
    episode.published_at = job.scheduled_for if job.privacy == "scheduled" and job.scheduled_for else utcnow()
    db.commit()
    from app.modules.work.queue import announce, open_task

    task = open_task(db, "upload", episode.id)
    if task is not None:
        announce(db, task)


def execute_publish_job(
    channel_id: str,
    episode_id: str,
    job_id: str,
    metadata: dict,
    privacy: str,
    publish_at_iso: str | None = None,
    recovering: bool = False,
    again: bool = False,
) -> None:
    """`recovering`: the worker ended during this upload, so it may already be on YouTube. Look first, never send twice."""

    init_engine()
    bg_db = get_session()
    try:
        bg_channel = bind_channel_id(bg_db, uuid.UUID(channel_id))
        bg_episode = bg_db.get(Episode, uuid.UUID(episode_id))
        bg_job = bg_db.get(PublishingJob, uuid.UUID(job_id))
        if bg_channel is None or bg_episode is None or bg_job is None:
            return
        if bg_job.youtube_video_id:  # recorded before the worker ended
            adopt_upload(bg_db, bg_episode, bg_job, bg_job.youtube_video_id)
            return
        try:
            credentials = load_credentials(bg_db, bg_channel.id)
        except Exception as exc:
            _mark_failed(bg_db, bg_channel, bg_episode, bg_job, metadata, str(exc))
            return
        if recovering:
            try:
                found = uploaded_video_id(credentials, metadata["title"])
            except Exception as exc:
                logger.warning("Could not look for %s on YouTube: %s", episode_id, exc)
                _mark_failed(bg_db, bg_channel, bg_episode, bg_job, metadata,
                             "The last upload was cut off, and YouTube could not be asked whether it arrived. Not sent again. "
                             "Press Retry in a few minutes.")
                return
            if found:
                adopt_upload(bg_db, bg_episode, bg_job, found)
                return
        publish_at = datetime.fromisoformat(publish_at_iso) if publish_at_iso else None

        def _arrived(video_id: str) -> None:
            bg_job.youtube_video_id = video_id  # at once: the thumbnail and the checks after it take a while
            bg_db.commit()

        def _uploader(**kwargs):
            return upload_video(credentials, on_uploaded=_arrived, must_check=again or recovering, **kwargs)

        _execute_upload(
            bg_db,
            bg_channel,
            bg_episode,
            bg_job,
            metadata,
            privacy=privacy,
            publish_at=publish_at,
            uploader=_uploader,
        )
    except Exception:
        logger.exception("Celery YouTube upload failed for episode %s", episode_id)
    finally:
        bg_db.close()


def get_publish_progress(db, episode_id: uuid.UUID) -> dict:
    channel = current_channel(db)
    episode = db.get(Episode, episode_id)
    if episode is None or episode.channel_id != channel.id:
        raise AppError("Episode not found", 404)
    job = db.scalars(select(PublishingJob).where(PublishingJob.episode_id == episode.id)).first()
    live = live_progress_for(episode.id)
    if job is None:
        return {
            "episode_id": str(episode.id),
            "status": "idle",
            "progress": 0,
            "stage": None,
            "privacy": None,
            "scheduled_for": None,
            "youtube_video_id": episode.youtube_video_id,
            "youtube_url": youtube_url_for(episode.youtube_video_id),
            "error": None,
            "detail": None,
        }
    video_id = job.youtube_video_id or episode.youtube_video_id
    if job.status == "uploaded":
        progress = 100
        stage = "Published to YouTube"
    elif job.status == "uploading" and live:
        progress = int(live.get("progress") or 5)
        stage = live.get("stage") or "Uploading video…"
    elif job.status == "uploading":  # the worker is another process: its progress is in the task
        from app.modules.work.queue import open_task

        task = open_task(db, "upload", episode.id)
        told = (task.progress or {}) if task is not None else {}
        waiting = task is not None and task.status != "running"
        progress = told.get("percent") or (0 if waiting else 10)
        stage = "Waiting for its turn" if waiting else told.get("label") or "Uploading video…"
    else:
        progress = 0
        stage = live.get("stage") if live else None
    return {
        "episode_id": str(episode.id),
        "status": job.status,
        "progress": progress,
        "stage": stage,
        "privacy": job.privacy,
        "scheduled_for": iso(job.scheduled_for),
        "youtube_video_id": video_id,
        "youtube_url": youtube_url_for(video_id),
        "error": job.error,
        "detail": job.detail,
    }


def _real_uploader(db, channel: Channel):
    credentials = load_credentials(db, channel.id)

    def _upload(**kwargs):
        return upload_video(credentials, **kwargs)

    return _upload
