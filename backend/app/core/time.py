from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def ist_day_start(now: datetime | None = None) -> datetime:
    current = as_utc(now) if now else utcnow()
    local = current.astimezone(IST)
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(timezone.utc)


def ist_month_start(now: datetime | None = None) -> datetime:
    current = as_utc(now) if now else utcnow()
    local = current.astimezone(IST)
    start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(timezone.utc)


def iso(value: datetime | None) -> str | None:
    converted = as_utc(value)
    if converted is None:
        return None
    return converted.isoformat()


def within(start: datetime, moments: list[datetime]) -> int:
    threshold = as_utc(start)
    return sum(1 for moment in moments if as_utc(moment) >= threshold)


# Imported by callers that want a named window length without duplicating it.
WINDOW_DELTAS: dict[str, timedelta] = {
    "24h": timedelta(hours=24),
    "72h": timedelta(hours=72),
    "7d": timedelta(days=7),
}
