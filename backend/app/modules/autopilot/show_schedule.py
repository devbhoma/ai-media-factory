"""A show's own publishing schedule: validation, its upcoming slots, and which of them are still empty."""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.errors import AppError
from app.core.time import IST, as_utc, iso, utcnow
from app.models import Episode, PublishingJob, Script, Series, TopicIdea
from app.modules.autopilot.release import SLOT_TOLERANCE, slot_times_for
from app.modules.content_config.service import channel_automation

DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_TIME = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$")


def normalize_schedule(value) -> dict | None:
    """{"days": [0..6], "times": ["13:00"]} or None (the channel's slots). Raises 422 for nonsense."""

    if not value:
        return None
    if not isinstance(value, dict):
        raise AppError("The schedule must have days and times", 422)
    days = sorted({int(d) for d in (value.get("days") or []) if str(d).lstrip("-").isdigit()})
    times = sorted({str(t).strip().zfill(5) for t in (value.get("times") or []) if str(t).strip()})
    if not days and not times:
        return None
    if not days or not times:
        raise AppError("Pick at least one day and one time, or clear the schedule", 422)
    if any(d < 0 or d > 6 for d in days):
        raise AppError("Days are 0 (Monday) to 6 (Sunday)", 422)
    if len(times) > 4 or any(not _TIME.match(t) for t in times):
        raise AppError("Times look like 13:00 (at most 4 a day)", 422)
    return {"days": days, "times": times}


def describe(schedule: dict | None) -> str:
    if not schedule:
        return "Channel slots"
    days = schedule["days"]
    label = "Every day" if len(days) == 7 else ", ".join(DAY_NAMES[d] for d in days)
    return f"{label} at {', '.join(schedule['times'])}"


def _show_of_job(db, job, cache: dict) -> uuid.UUID | None:
    if job.episode_id not in cache:
        episode = db.get(Episode, job.episode_id)
        topic = db.get(TopicIdea, episode.topic_id) if episode and episode.topic_id else None
        cache[job.episode_id] = topic.series_id if topic else None
    return cache[job.episode_id]


def upcoming_slots(db, channel, series: Series, days: int = 14, now: datetime | None = None) -> list[dict]:
    """The show's slots over the next days, each with the video booked on it (or none)."""

    settings = channel_automation(channel)
    moment = as_utc(now or utcnow())
    local_day = moment.astimezone(IST).date()
    jobs = db.scalars(select(PublishingJob).where(
        PublishingJob.channel_id == channel.id, PublishingJob.scheduled_for.is_not(None),
        PublishingJob.scheduled_for >= moment - SLOT_TOLERANCE, PublishingJob.status.in_(("pending", "uploading", "uploaded", "waiting_limit")),
    )).all()
    cache: dict = {}
    slots = []
    for offset in range(days):
        day = local_day + timedelta(days=offset)
        for hour, minute in slot_times_for(settings, series, day):
            at = datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST).astimezone(timezone.utc)
            if at < moment:
                continue
            booked = next((j for j in jobs if abs(as_utc(j.scheduled_for) - at) <= SLOT_TOLERANCE), None)
            entry = {"at": iso(at), "weekday": DAY_NAMES[day.weekday()], "booked": booked is not None,
                     "episode_id": None, "title": None, "other_show": False}
            if booked is not None:
                episode = db.get(Episode, booked.episode_id)
                script = db.get(Script, episode.script_id) if episode else None
                entry.update(episode_id=str(booked.episode_id), title=script.title if script else None,
                             other_show=_show_of_job(db, booked, cache) not in (None, series.id))
            slots.append(entry)
    return slots


def empty_slots(db, channel, days: int = 7, now: datetime | None = None) -> list[dict]:
    """[{show, slots: [iso...]}] for active shows with a schedule that have slots with no video in the next days."""

    out = []
    for series in db.scalars(select(Series).where(Series.channel_id == channel.id, Series.status == "active")).all():
        if not (series.schedule or {}).get("days"):
            continue
        empty = [s["at"] for s in upcoming_slots(db, channel, series, days, now) if not s["booked"]]
        if empty:
            out.append({"show": {"id": str(series.id), "name": series.name}, "slots": empty,
                        "rule": describe(series.schedule)})
    return out
