from datetime import datetime, timedelta

from app.core.time import as_utc, iso, utcnow
from app.models import Episode

RETRY_AFTER = timedelta(minutes=30)


def render_retry_at(episode: Episode) -> datetime | None:
    if episode.state != "rendering":
        return None
    updated = as_utc(episode.updated_at or episode.render_started_at)
    return updated + RETRY_AFTER if updated else None


def render_progress(
    phase: str, *, completed: int | None = None, total: int | None = None,
    activity: str | None = None, retry_seconds: int | None = None,
) -> dict:
    now = utcnow()
    return {
        "phase": phase,
        "completed": completed,
        "total": total,
        "activity": activity,
        "updated_at": iso(now),
        "provider_retry_at": iso(now + timedelta(seconds=retry_seconds)) if retry_seconds is not None else None,
    }
