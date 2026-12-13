"""YouTube Data API quota accounting.

The quota belongs to the Google Cloud project, so it is shared by every workspace, and resets at
midnight Pacific time. Uploads have their own bucket (100 calls a day by default); other calls such
as thumbnails share a 10,000 unit bucket. Analytics API calls use a separate quota.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.time import utcnow
from app.models import APIUsage

PACIFIC = ZoneInfo("America/Los_Angeles")
THUMBNAIL_UNITS = 50


def quota_day_start(now: datetime | None = None) -> datetime:
    moment = (now or utcnow()).astimezone(PACIFIC)
    return moment.replace(hour=0, minute=0, second=0, microsecond=0)


def _today(db, column, *where, now=None) -> float:
    query = select(column).where(
        APIUsage.provider == "youtube", APIUsage.created_at >= quota_day_start(now), *where
    )
    return float(db.scalar(query.execution_options(all_workspaces=True)) or 0)


def quota_status(db, now: datetime | None = None) -> dict:
    settings = get_settings()
    used = _today(
        db, func.coalesce(func.sum(APIUsage.units), 0),
        ~APIUsage.operation.like("analytics.%"), APIUsage.operation != "search.list", now=now,
    )
    uploads = _today(db, func.count(APIUsage.id), APIUsage.operation == "videos.insert", now=now)
    resets = quota_day_start(now) + timedelta(days=1)
    return {
        "limit": settings.youtube_daily_quota,
        "used": int(used),
        "remaining": max(0, int(settings.youtube_daily_quota - used)),
        "uploads_left": max(0, int(settings.youtube_daily_uploads - uploads)),
        "resets_at": resets.isoformat(),
    }


def ensure_upload_quota(db, now: datetime | None = None) -> None:
    if quota_status(db, now)["uploads_left"] <= 0:
        raise AppError(
            "YouTube upload limit is used up for today. It resets at midnight Pacific time; "
            "the upload will be retried then.",
            429,
        )
