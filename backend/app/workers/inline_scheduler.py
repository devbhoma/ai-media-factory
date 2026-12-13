"""Runs the Celery beat schedule inside the API process when there is no beat process.

Single-process mode (RUN_JOBS_INLINE=true) used to run no periodic job at all: no analytics, no
autopilot, no sweeper. This loop reads the same beat table, so the schedule has one definition.

Safety:
- A job is claimed in a row-locked transaction that moves last_run_at forward before it runs, so a
  second API process or a --reload restart cannot start it again.
- Jobs run one at a time in a worker thread, so the event loop stays responsive.
- A job left "running" by a killed process is retried after STALE_AFTER.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from celery.schedules import crontab
from sqlalchemy.exc import IntegrityError

from app.core.time import as_utc, utcnow
from app.models import ScheduledJobRun

logger = logging.getLogger(__name__)

TICK_SECONDS = 30
STALE_AFTER = timedelta(hours=3)
# Liveness pings for Celery workers mean nothing without workers.
SKIP = {"heartbeat-default", "heartbeat-media"}


def _clock() -> datetime:
    return utcnow()


def build_entries(beat_schedule: dict, app) -> dict[str, tuple[crontab, str]]:
    """{entry name: (crontab bound to our clock, task name)} for every crontab entry we run."""

    entries = {}
    for name, entry in beat_schedule.items():
        schedule = entry["schedule"]
        if name in SKIP or not isinstance(schedule, crontab):
            continue
        entries[name] = (
            crontab(
                minute=schedule._orig_minute,
                hour=schedule._orig_hour,
                day_of_week=schedule._orig_day_of_week,
                day_of_month=schedule._orig_day_of_month,
                month_of_year=schedule._orig_month_of_year,
                nowfun=lambda: _clock(),
                app=app,
            ),
            entry["task"],
        )
    return entries


def _local(moment: datetime, tz: ZoneInfo) -> datetime:
    return moment.astimezone(tz)


def is_due(schedule: crontab, last_run_at: datetime, tz: ZoneInfo) -> bool:
    # crontab computes the next fire time in last_run_at's timezone, so hour=20 must mean 20:00 local.
    return bool(schedule.is_due(_local(last_run_at, tz)).is_due)


def claim(db, name: str, schedule: crontab, tz: ZoneInfo, now: datetime | None = None) -> bool:
    """True when this process should run the job now. Commits its claim before returning."""

    moment = now or _clock()
    row = db.get(ScheduledJobRun, name, with_for_update=True, populate_existing=True)
    if row is None:
        # First time this job is seen: count from now rather than firing a backlog at startup.
        db.add(ScheduledJobRun(name=name, last_run_at=moment, status="idle", error=""))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()  # another process inserted it first
        return False
    if row.status == "running" and row.started_at and as_utc(row.started_at) > moment - STALE_AFTER:
        db.rollback()
        return False
    if not is_due(schedule, as_utc(row.last_run_at), tz):
        db.rollback()
        return False
    row.last_run_at = moment
    row.started_at = moment
    row.status = "running"
    db.commit()
    return True


def finish(db, name: str, error: str = "") -> None:
    row = db.get(ScheduledJobRun, name, with_for_update=True, populate_existing=True)
    if row is None:
        return
    row.finished_at = _clock()
    row.status = "failed" if error else "ok"
    row.error = error[-2000:]
    db.commit()


def run_due_jobs(session_factory, entries: dict, tasks: dict, tz: ZoneInfo) -> list[str]:
    """One scheduler tick. Returns the names of the jobs it ran."""

    ran = []
    for name, (schedule, task_name) in entries.items():
        db = session_factory()
        try:
            if not claim(db, name, schedule, tz):
                continue
        finally:
            db.close()
        error = ""
        try:
            logger.info("Scheduled job %s starting", name)
            tasks[task_name]()
        except Exception as exc:  # a failing job must not stop the schedule
            logger.exception("Scheduled job %s failed", name)
            error = f"{type(exc).__name__}: {exc}"
        db = session_factory()
        try:
            finish(db, name, error)
        finally:
            db.close()
        ran.append(name)
    return ran


def should_run(settings) -> bool:
    return settings.run_jobs_inline and settings.inline_scheduler and settings.app_env != "test"


async def scheduler_loop(stop: asyncio.Event) -> None:
    from app.core.db import get_session
    from app.workers import tasks as task_module
    from app.workers.celery_app import celery_app

    entries = build_entries(celery_app.conf.beat_schedule, celery_app)
    tasks = {}
    for _name, (_schedule, task_name) in entries.items():
        tasks[task_name] = getattr(task_module, task_name.rsplit(".", 1)[1])
    tz = ZoneInfo(str(celery_app.conf.timezone))
    logger.info("In-process scheduler running %d jobs: %s", len(entries), ", ".join(entries))
    while not stop.is_set():
        try:
            await asyncio.to_thread(run_due_jobs, get_session, entries, tasks, tz)
        except Exception:
            logger.exception("Scheduler tick failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=TICK_SECONDS)
        except asyncio.TimeoutError:
            pass
