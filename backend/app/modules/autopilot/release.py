"""Release: the single step between a finished video and YouTube.

Manual mode: the operator presses "Approve & schedule" in the Inbox and the video goes to the next free
publish slot (or the time they pick). Auto mode (autopilot.auto_publish): the same thing happens right after
a render passes QC, unless something needs a human (doubtful fact claims, QC warnings, quota).
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

from app.core.errors import AppError
from app.core.time import IST, as_utc, iso, utcnow
from app.models import Channel, Episode, PublishingJob, Script
from app.modules.content_config.service import channel_automation

logger = logging.getLogger(__name__)

MIN_LEAD = timedelta(minutes=20)
SLOT_TOLERANCE = timedelta(minutes=5)
LOOKAHEAD_DAYS = 60


def _slot_times(slots: list[str]) -> list[tuple[int, int]]:
    out = []
    for item in slots:
        hour, minute = item.split(":")
        out.append((int(hour), int(minute)))
    return sorted(out)


def taken_slots(db, channel_id: uuid.UUID, since: datetime) -> list[datetime]:
    """Slots held by a job: booked, uploading, uploaded, or waiting out YouTube's daily upload limit."""

    from app.modules.publishing.upload_queue import WAITING, is_upload_limit

    rows = db.scalars(
        select(PublishingJob).where(
            PublishingJob.channel_id == channel_id,
            PublishingJob.scheduled_for.is_not(None),
            PublishingJob.scheduled_for >= since - SLOT_TOLERANCE,
            PublishingJob.status.in_(("pending", "uploading", "uploaded", WAITING, "failed")),
        )
    ).all()
    return [as_utc(job.scheduled_for) for job in rows
            if job.status != "failed" or is_upload_limit(job.error)]


def slot_times_for(settings, series, local_day) -> list[tuple[int, int]]:
    """The (hour, minute) slots of one IST day: the show's own days and times when it has a schedule, else the channel's."""

    schedule = (series.schedule or {}) if series is not None else {}
    if schedule.get("days") and schedule.get("times"):
        return _slot_times(schedule["times"]) if local_day.weekday() in schedule["days"] else []
    return _slot_times(settings.publish_slots_ist)


def next_publish_slot(db, channel: Channel, now: datetime | None = None, *, skip: int = 0, series=None) -> datetime:
    """The first IST slot that is at least MIN_LEAD away and not already booked.

    A show with its own schedule (days and times) uses that; everything else uses the channel's slots."""

    settings = channel_automation(channel)
    moment = as_utc(now or utcnow())
    taken = taken_slots(db, channel.id, moment)
    local_day = moment.astimezone(IST).date()
    for offset in range(LOOKAHEAD_DAYS):
        day = local_day + timedelta(days=offset)
        for hour, minute in slot_times_for(settings, series, day):
            candidate = datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST).astimezone(timezone.utc)
            if candidate < moment + MIN_LEAD:
                continue
            if any(abs(candidate - other) <= SLOT_TOLERANCE for other in taken):
                continue
            if skip:
                skip -= 1
                continue
            return candidate
    raise AppError("No free publish slot in the next 60 days. Add more slots in Autopilot settings or on the show.", 409)


def show_of(db, episode: Episode):
    """The show (series) an episode belongs to, if any."""

    from app.models import Series, TopicIdea

    topic = db.get(TopicIdea, episode.topic_id) if episode.topic_id else None
    return db.get(Series, topic.series_id) if topic is not None and topic.series_id else None


def made_by_schedule(db, episode: Episode) -> bool:
    from app.models import TopicIdea

    topic = db.get(TopicIdea, episode.topic_id) if episode.topic_id else None
    return bool(topic is not None and (topic.automation or {}).get("slot"))


def hold_reasons(db, channel: Channel, episode: Episode) -> list[str]:
    """Why autopilot would NOT publish this video on its own (empty list = it would)."""

    settings = channel_automation(channel)
    reasons = []
    if not settings.enabled:
        reasons.append("Autopilot is off")
    if not settings.auto_publish:
        reasons.append("Auto-publish is off: videos wait for your approval")
    if made_by_schedule(db, episode):
        reasons.append("Made by the schedule: it is booked for its own publish time")
    return reasons + doubts(db, channel, episode)


def doubts(db, channel: Channel, episode: Episode, *, repeats: bool = True) -> list[str]:
    """What a person should look at before this video goes out. repeats=False: the same narrator or music as a recent
    video is no reason to stop it."""

    settings, reasons = channel_automation(channel), []
    if episode.state != "qc_passed":
        reasons.append(f"Video is {episode.state.replace('_', ' ')}")
    report = episode.qc_report or {}
    if (report.get("audio_licences") or {}).get("unlicensed"):
        reasons.append("Music or sound effects without a recorded licence")
    warnings = [str(note) for note in report.get("warnings") or [] if repeats or not str(note).startswith("Repeats a recent video")]
    if warnings:
        reasons.append("Quality check raised warnings")
    script = db.get(Script, episode.script_id)
    review = ((script.payload or {}) if script else {}).get("fact_review") or {}
    if review.get("status") == "needs_review":
        reasons.append("Some fact claims need a human check")
    elif script is not None and (script.payload or {}).get("fact_claims") and not review:
        if settings.fact_check != "off":
            reasons.append("Fact claims have not been checked")
    return reasons


def release_episode(
    db,
    episode_id: uuid.UUID,
    *,
    privacy: str | None = None,
    publish_at: datetime | None = None,
    title: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    category_id: str | None = None,
    actor: str = "operator",
    override_reason: str | None = None,
) -> PublishingJob:
    """Approve a QC-passed video and start its upload in one step.

    override_reason lets the operator publish a video that failed the automatic checks (for example a
    false alarm); the reason is kept on the episode next to the failures it overrode.
    """

    from app.modules.publishing.service import start_publish_episode
    from app.modules.video_rendering.service import approve_for_upload

    episode = db.get(Episode, episode_id)
    if episode is None:
        raise AppError("Episode not found", 404)
    channel = db.get(Channel, episode.channel_id)
    settings = channel_automation(channel)
    if episode.state == "qc_failed" and override_reason is not None and actor == "operator":
        _override_failed_checks(db, episode, override_reason)
    elif episode.state == "qc_passed":
        approve_for_upload(db, episode.id)
        db.refresh(episode)
    elif episode.state != "approved_for_upload":
        raise AppError("Only a video that passed quality checks can be released", 409)
    resolved_privacy = privacy or settings.publish_privacy
    if resolved_privacy == "scheduled" and publish_at is None:
        publish_at = next_publish_slot(db, channel, series=show_of(db, episode))
    if actor == "operator":
        _mark_operator_review(db, episode)
    job = start_publish_episode(
        db, episode.id, privacy=resolved_privacy, publish_at=publish_at,
        title=title, description=description, tags=tags, category_id=category_id,
    )
    job.detail = job.detail or (f"Released by {actor}")
    db.commit()
    return job


def _override_failed_checks(db, episode: Episode, reason: str) -> None:
    reason = (reason or "").strip()
    if not reason:
        raise AppError("Say why this video should go out despite the failed checks", 422)
    if not episode.video_path or not Path(episode.video_path).is_file():
        raise AppError("This video has no rendered file to publish; render it again first", 409)
    report = dict(episode.qc_report or {})
    report["owner_override"] = {"at": iso(utcnow()), "reason": reason[:500],
                                "overridden": list(report.get("failures") or [])}
    episode.qc_report = report
    episode.state = "approved_for_upload"
    db.commit()
    db.refresh(episode)


def ready_to_publish(db, channel: Channel) -> list[dict]:
    """Finished videos that are not booked yet: passed checks, or failed them but still have a video file."""

    from app.modules.publishing.upload_queue import WAITING, is_upload_limit

    booked = {job.episode_id for job in db.scalars(select(PublishingJob).where(
        PublishingJob.channel_id == channel.id,
        PublishingJob.status.in_(("pending", "uploading", "uploaded", WAITING, "failed")),
    )).all() if job.status != "failed" or is_upload_limit(job.error)}
    rows = db.scalars(select(Episode).where(
        Episode.channel_id == channel.id,
        Episode.state.in_(("qc_passed", "approved_for_upload", "qc_failed")),
    ).order_by(Episode.updated_at.desc())).all()
    out = []
    for episode in rows:
        if episode.id in booked or not episode.video_path or not Path(episode.video_path).is_file():
            continue
        script = db.get(Script, episode.script_id)
        report = episode.qc_report or {}
        out.append({
            "episode_id": str(episode.id),
            "topic_id": str(episode.topic_id),
            "title": script.title if script else None,
            "state": episode.state,
            "duration_seconds": episode.duration_seconds,
            "passed_checks": episode.state != "qc_failed",
            "failures": [] if episode.state != "qc_failed" else [str(item) for item in report.get("failures") or []][:5],
            "updated_at": iso(episode.updated_at),
        })
    return out


def _mark_operator_review(db, episode: Episode) -> None:
    script = db.get(Script, episode.script_id)
    if script is None:
        return
    review = dict((script.payload or {}).get("fact_review") or {})
    if review.get("status") == "needs_review":
        review["status"] = "approved_by_operator"
        review["approved_at"] = iso(utcnow())
        script.payload = {**(script.payload or {}), "fact_review": review}
        db.commit()


def after_render(db, episode_id: uuid.UUID) -> dict:
    """Called when a render finishes. Records why a video is held, or releases it when autopilot allows."""

    episode = db.get(Episode, episode_id, populate_existing=True)
    if episode is None or episode.state != "qc_passed":
        return {"released": False}
    channel = db.get(Channel, episode.channel_id)
    reasons = hold_reasons(db, channel, episode)
    release = {"auto": not reasons, "reasons": reasons, "checked_at": iso(utcnow())}
    episode.qc_report = {**(episode.qc_report or {}), "release": release}
    db.commit()
    if reasons:
        return {"released": False, "reasons": reasons}
    try:
        job = release_episode(db, episode.id, actor="autopilot")
    except AppError as exc:
        # e.g. quota used up or YouTube sign-in expired: leave it in the Inbox with the reason.
        db.rollback()
        episode = db.get(Episode, episode_id, populate_existing=True)
        episode.qc_report = {**(episode.qc_report or {}), "release": {**release, "auto": False, "reasons": [exc.message]}}
        db.commit()
        logger.warning("Autopilot could not release %s: %s", episode_id, exc.message)
        return {"released": False, "reasons": [exc.message]}
    return {"released": True, "job_id": str(job.id), "scheduled_for": iso(job.scheduled_for)}
