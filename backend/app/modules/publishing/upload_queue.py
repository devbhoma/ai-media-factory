"""Uploads that YouTube turned away for its daily limit wait here and go up again later, a few a day.

YouTube caps how many videos a channel may upload in a rolling day ("uploadLimitExceeded"). Such an
upload is not a failure the operator must fix: the job waits ("waiting_limit") and the hourly sweep
retries it once RETRY_AFTER has passed since the last try, never starting more than
DAILY_UPLOADS uploads per IST day for the channel. Jobs that failed this way before the queue existed
(status "failed" with the limit in their error) are picked up too. A scheduled video keeps its slot while it
waits; if the slot passes first, it moves to the next free slot.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select

from app.core.time import IST, as_utc, utcnow
from app.models import Channel, Episode, PublishingJob

logger = logging.getLogger(__name__)

WAITING = "waiting_limit"
RETRY_AFTER = timedelta(hours=6)
DAILY_UPLOADS = 3
WAITING_NOTE = "YouTube's daily upload limit was reached; this video uploads again automatically later."
_MARKERS = ("uploadlimitexceeded", "exceeded the number of videos", "upload limit")


def is_upload_limit(error: str | None) -> bool:
    text = (error or "").lower()
    return any(marker in text for marker in _MARKERS)


def _day_start(now: datetime) -> datetime:
    local = as_utc(now).astimezone(IST)
    return datetime(local.year, local.month, local.day, tzinfo=IST).astimezone(timezone.utc)


def uploads_today(db, channel_id, now: datetime | None = None) -> int:
    """Uploads that reached YouTube (or are on their way) since IST midnight."""

    since = _day_start(now or utcnow())
    return len(db.scalars(select(PublishingJob.id).where(
        PublishingJob.channel_id == channel_id,
        PublishingJob.updated_at >= since,
        or_(PublishingJob.youtube_video_id.is_not(None), PublishingJob.status == "uploading"),
    )).all())


def waiting_jobs(db, channel_id) -> list[PublishingJob]:
    rows = db.scalars(select(PublishingJob).where(
        PublishingJob.channel_id == channel_id,
        PublishingJob.youtube_video_id.is_(None),
        PublishingJob.status.in_((WAITING, "failed")),
    ).order_by(PublishingJob.created_at)).all()
    return [job for job in rows if job.status == WAITING or is_upload_limit(job.error)]


def retry_waiting_uploads(db, channel: Channel, now: datetime | None = None, *, starter=None) -> list[str]:
    """Start the uploads that are due; returns the episode ids started."""

    from app.modules.autopilot.release import next_publish_slot, show_of
    from app.modules.publishing.service import start_publish_episode

    starter = starter or start_publish_episode
    now = as_utc(now or utcnow())
    room = DAILY_UPLOADS - uploads_today(db, channel.id, now)
    started: list[str] = []
    for job in waiting_jobs(db, channel.id):
        if room <= 0:
            break
        if as_utc(job.updated_at) > now - RETRY_AFTER:
            continue
        episode = db.get(Episode, job.episode_id)
        if episode is None or episode.state != "approved_for_upload":
            continue  # discarded or sent back since: nothing to upload
        publish_at = as_utc(job.scheduled_for) if job.scheduled_for else None
        privacy = job.privacy
        if privacy == "scheduled" and (publish_at is None or publish_at <= now + timedelta(minutes=20)):
            # Its slot passed while it waited: take the next free slot rather than going out at a random hour.
            job.scheduled_for = None
            db.commit()
            try:
                publish_at = next_publish_slot(db, channel, now, series=show_of(db, episode))
            except Exception:
                privacy, publish_at = "public", None  # no free slot configured: publish on upload
        try:
            starter(db, episode.id, privacy=privacy, publish_at=publish_at)
        except Exception as exc:  # one bad video must not hold up the rest
            logger.warning("Retrying the upload of %s failed to start: %s", episode.id, exc)
            db.rollback()
            continue
        started.append(str(episode.id))
        room -= 1
    return started
