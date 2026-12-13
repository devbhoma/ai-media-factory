"""YouTube Data API quota accounting.

The Data API quota is per Google Cloud project and resets at midnight Pacific time.
Analytics API calls use a separate quota and are not counted here.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.time import utcnow
from app.models import APIUsage

PACIFIC = ZoneInfo("America/Los_Angeles")
UPLOAD_UNITS = 1600
THUMBNAIL_UNITS = 50


def quota_day_start(now: datetime | None = None) -> datetime:
    moment = (now or utcnow()).astimezone(PACIFIC)
    return moment.replace(hour=0, minute=0, second=0, microsecond=0)


def quota_used_today(db, now: datetime | None = None) -> float:
    start = quota_day_start(now)
    used = db.scalar(
        select(func.coalesce(func.sum(APIUsage.units), 0)).where(
            APIUsage.provider == "youtube",
            APIUsage.created_at >= start,
            ~APIUsage.operation.like("analytics.%"),
        )
    )
    return float(used or 0)


def quota_status(db, now: datetime | None = None) -> dict:
    limit = get_settings().youtube_daily_quota
    used = quota_used_today(db, now)
    resets = quota_day_start(now) + timedelta(days=1)
    return {
        "limit": limit,
        "used": int(used),
        "remaining": max(0, int(limit - used)),
        "uploads_left": max(0, int((limit - used) // (UPLOAD_UNITS + THUMBNAIL_UNITS))),
        "resets_at": resets.isoformat(),
    }


def ensure_upload_quota(db, now: datetime | None = None) -> None:
    status = quota_status(db, now)
    if status["remaining"] < UPLOAD_UNITS + THUMBNAIL_UNITS:
        raise AppError(
            f"YouTube upload quota is used up for today ({status['used']}/{status['limit']} units). "
            "It resets at midnight Pacific time; the upload will be retried then.",
            429,
        )
