import uuid
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.errors import AppError
from app.core.time import as_utc, utcnow
from app.integrations.youtube_publish import upload_video
from app.models import Channel, Episode, PublishingJob, Script
from app.modules.channels.service import current_channel
from app.modules.costs.service import record_usage
from app.modules.publishing.oauth import load_credentials


def publish_episode(
    db,
    episode_id: uuid.UUID,
    *,
    privacy: str,
    publish_at: datetime | None,
    uploader=None,
) -> PublishingJob:
    channel = current_channel(db)
    episode = db.get(Episode, episode_id)
    if episode is None or episode.channel_id != channel.id:
        raise AppError("Episode not found", 404)
    if privacy not in {"private", "scheduled"}:
        raise AppError("Uploads stay private or scheduled. Public auto-publish is off.")
    if privacy == "scheduled":
        if publish_at is None or as_utc(publish_at) <= utcnow():
            raise AppError("Schedule time must be in the future")
    job = db.scalars(select(PublishingJob).where(PublishingJob.episode_id == episode.id)).first()
    if job and job.youtube_video_id:
        return job
    if episode.state != "approved_for_upload":
        raise AppError("Approve the video for upload after quality checks pass", 409)
    if not episode.video_path or not Path(episode.video_path).is_file():
        raise AppError("Rendered video file is missing", 409)
    if job is None:
        job = PublishingJob(
            episode_id=episode.id,
            channel_id=channel.id,
            status="pending",
            privacy=privacy,
            scheduled_for=publish_at,
        )
        db.add(job)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            job = db.scalars(
                select(PublishingJob).where(PublishingJob.episode_id == episode.id)
            ).one()
            if job.youtube_video_id:
                return job
    if job.status == "uploading":
        raise AppError("Upload already in progress", 409)
    job.status = "uploading"
    job.privacy = privacy
    job.scheduled_for = publish_at
    job.error = None
    db.commit()
    script = db.get(Script, episode.script_id)
    payload = script.payload if script else {}
    try:
        if uploader is None:
            uploader = _real_uploader(db, channel)
        result = uploader(
            video_path=episode.video_path,
            thumbnail_path=episode.thumbnail_path,
            title=payload.get("title") or script.title,
            description=payload.get("description") or "",
            tags=payload.get("tags") or [],
            made_for_kids=channel.made_for_kids,
            privacy=privacy,
            publish_at=publish_at,
        )
    except AppError:
        job.status = "failed"
        job.error = "Upload did not start"
        db.commit()
        raise
    except Exception as exc:
        job.status = "failed"
        job.error = str(exc)
        db.commit()
        raise AppError(f"YouTube upload failed: {exc}", 502) from exc
    if isinstance(result, tuple):
        video_id, warning = result
    else:
        video_id, warning = result, None
    job.youtube_video_id = video_id
    job.status = "uploaded"
    job.detail = warning
    episode.youtube_video_id = video_id
    episode.state = "scheduled" if privacy == "scheduled" else "uploaded_private"
    episode.published_at = utcnow()
    record_usage(
        db,
        channel_id=channel.id,
        episode_id=episode.id,
        provider="youtube",
        operation="videos.insert",
        units=1,
        estimated_cost_usd=0,
        detail={"video_id": video_id},
    )
    db.commit()
    db.refresh(job)
    return job


def _real_uploader(db, channel: Channel):
    credentials = load_credentials(db, channel.id)

    def _upload(**kwargs):
        return upload_video(credentials, **kwargs)

    return _upload
