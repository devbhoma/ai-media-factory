"""Keep the platform's idea of a video's visibility in step with YouTube.

A scheduled upload turns public on YouTube's side at its slot, and the owner can also make a video
public (or private) in YouTube Studio. Nothing tells the platform, so the calendar would keep showing
"scheduled". The privacy YouTube reports for each video is applied here: from the live statistics
refresh, from an hourly check of the scheduled videos, and from the calendar's refresh button.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import select

from app.core.time import as_utc, utcnow
from app.models import Channel, Episode, PublishingJob

logger = logging.getLogger(__name__)

# YouTube flips a scheduled video a little after its slot; do not call it private before this.
FLIP_GRACE = timedelta(hours=2)
_STATE_FOR = {"public": "public", "unlisted": "unlisted", "private": "uploaded_private"}
ON_YOUTUBE = ("uploaded_private", "unlisted", "scheduled", "public")


def apply_youtube_privacy(db, episode: Episode, privacy: str, now: datetime | None = None) -> bool:
    """Apply YouTube's privacyStatus to the episode and its job; returns True when something changed."""

    privacy = (privacy or "").lower()
    if privacy not in _STATE_FOR or episode.state not in ON_YOUTUBE:
        return False
    moment = as_utc(now or utcnow())
    job = db.scalars(select(PublishingJob).where(PublishingJob.episode_id == episode.id)).first()
    slot = as_utc(job.scheduled_for) if job is not None and job.scheduled_for else None
    if privacy == "private" and episode.state == "scheduled" and (slot is None or moment < slot + FLIP_GRACE):
        return False  # still waiting for its slot
    state = _STATE_FOR[privacy]
    if state == episode.state:
        return False
    was_scheduled = episode.state == "scheduled"
    episode.state = state
    if job is not None:
        job.privacy = privacy
    if was_scheduled and privacy == "public":
        if slot is not None and slot <= moment:
            episode.published_at = slot  # went out at its slot
        else:
            episode.published_at = moment  # made public early in YouTube Studio: the slot is free again
            if job is not None:
                job.scheduled_for = None
    logger.info("Episode %s is now %s on YouTube", episode.id, privacy)
    return True


def sync_publish_status(db, channel: Channel, stats_client=None, *, only_scheduled: bool = True,
                        now: datetime | None = None) -> dict:
    """Ask YouTube for the privacy of this channel's uploads and apply it. One API unit per 50 videos."""

    states = ("scheduled",) if only_scheduled else ON_YOUTUBE
    episodes = list(db.scalars(select(Episode).where(
        Episode.channel_id == channel.id,
        Episode.youtube_video_id.is_not(None),
        Episode.state.in_(states),
    )).all())
    if not episodes:
        return {"checked": 0, "changed": 0}
    if stats_client is None:
        from app.integrations.youtube_analytics import YouTubeStatsClient
        from app.modules.publishing.oauth import load_credentials

        stats_client = YouTubeStatsClient(load_credentials(db, channel.id))
    found, requests = stats_client.statistics([episode.youtube_video_id for episode in episodes])
    if requests:
        from app.modules.costs.service import record_usage

        record_usage(db, channel_id=channel.id, provider="youtube", operation="videos.list",
                     units=requests, estimated_cost_usd=0)
    changed = 0
    for episode in episodes:
        counters = found.get(episode.youtube_video_id)
        if counters and apply_youtube_privacy(db, episode, counters.get("privacy") or "", now):
            changed += 1
    db.commit()
    return {"checked": len(episodes), "changed": changed}
