"""What the Control room shows about running work, workers and the health of the system."""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.time import as_utc, iso, utcnow
from app.models import Channel, OAuthCredential, ScheduledJobRun, User, WorkAction, WorkControl, WorkTask
from app.modules.work import queue
from app.modules.work.handlers import HANDLERS, PERIODIC, show_name
from app.modules.work.locks import is_alive
from app.modules.work.runner import code_stamp, silent

WORKER_NAMES = {"heavy": ("Heavy worker", "AI writing, pictures and videos, one at a time"),
                "side": ("Side worker", "Uploads and small jobs")}
LIMITS = {"active": 200, "failed": 60, "done": 60}


def task_out(db, task: WorkTask, mine: set[uuid.UUID], places: dict | None = None) -> dict:
    handler = HANDLERS[task.kind]
    own = task.channel_id is None or task.channel_id in mine
    return {
        "id": str(task.id), "kind": task.kind, "label": handler.label, "lane": task.lane,
        # The names of another account's videos are theirs; the work itself is shown, it uses the same Mac.
        "title": task.title if own else "Work of another account",
        "show": {"id": str(task.series_id), "name": show_name(db, task.series_id)} if own and task.series_id else None,
        "status": task.status, "request": task.request, "progress": (task.progress or {}) if own else {**(task.progress or {}), "detail": ""}, "attempt": task.attempt,
        "silent": silent(task), "place": (places or {}).get(task.id), "not_before": iso(as_utc(task.not_before)),
        "queued_at": iso(as_utc(task.queued_at)), "started_at": iso(as_utc(task.started_at)),
        "finished_at": iso(as_utc(task.finished_at)), "updated_at": iso(as_utc(task.updated_at)),
        "error": task.error if own else "", "actions": queue.actions_for(task), "link": handler.link(task) if own else None,
        "interruptible": handler.interruptible,
    }


def _places(db) -> dict:
    """Task id: its place in the line of its lane (1 = next)."""

    places, counts = {}, {}
    for task_id, lane in db.execute(select(WorkTask.id, WorkTask.lane).where(WorkTask.status == "waiting").order_by(
            WorkTask.priority.desc(), WorkTask.queued_at, WorkTask.created_at)).all():
        counts[lane] = counts.get(lane, 0) + 1
        places[task_id] = counts[lane]
    return places


def older_failures(db, user: User) -> list[dict]:
    """Failed work from before the queue (or repaired by the sweeper): shown with a link, without buttons."""

    from app.modules.autopilot.inbox import build_inbox
    from app.modules.channels.service import current_channel

    kinds = {"failed_render": "render", "failed_upload": "upload", "failed_draft": "script"}
    known = {(kind, ref) for kind, ref in db.execute(select(WorkTask.kind, WorkTask.ref_id).where(
        WorkTask.status.in_((*queue.OPEN, "failed", "stopped")))).all()}
    out = []
    for item in build_inbox(db, current_channel(db))["items"]:
        kind = kinds.get(item["type"])
        if kind and (kind, item["entity_id"]) not in known:
            out.append({"id": f"old:{item['id']}", "kind": kind, "label": HANDLERS[kind].label, "title": item["title"],
                        "error": item["detail"], "updated_at": item["created_at"], "link": item["link"]})
    return out


def overview(db, user: User) -> dict:
    from app.modules.control_room.planner import stuck
    from app.modules.autopilot.inbox import build_inbox
    from app.modules.channels.service import current_channel

    mine, places = queue.my_channels(db, user), _places(db)

    def rows(statuses, limit, *order, **only):
        query = select(WorkTask).where(WorkTask.status.in_(statuses))
        if only.get("without_periodic"):
            query = query.where(WorkTask.kind != "periodic")
        return [task_out(db, task, mine, places) for task in db.scalars(query.order_by(*order).limit(limit))]

    active = rows(queue.OPEN, LIMITS["active"], WorkTask.status, WorkTask.priority.desc(), WorkTask.queued_at)
    failed = rows(("failed", "stopped"), LIMITS["failed"], WorkTask.updated_at.desc())
    done = rows(("done",), LIMITS["done"], WorkTask.finished_at.desc(), without_periodic=True)
    older = older_failures(db, user)
    inbox = build_inbox(db, current_channel(db))["counts"]
    counted = dict(db.execute(select(WorkTask.status, func.count()).group_by(WorkTask.status)).all())
    return {
        "at": iso(utcnow()), "mode": queue.queue_mode(), "paused": queue.all_paused(db),
        "counts": {"running": counted.get("running", 0), "waiting": counted.get("waiting", 0), "paused": counted.get("paused", 0),
                   "needs_you": max(0, inbox["needs_me"] - inbox["failures"]) + stuck(db, current_channel(db)), "failed": counted.get("failed", 0) + len(older)},
        "tasks": [*active, *failed, *done], "older": older, "workers": workers(db),
    }


def task_detail(db, user: User, task_id: uuid.UUID) -> dict | None:
    task = db.get(WorkTask, task_id)
    if task is None:
        return None
    mine = queue.my_channels(db, user)
    own = task.channel_id is None or task.channel_id in mine
    return {**task_out(db, task, mine, _places(db)), "history": (task.history or []) if own else [], "log": task.log if own else "",
            "crashes": task.crashes, "auto_retries": task.auto_retries}


# ---------------------------------------------------------------- system

def workers(db) -> dict:
    separate = is_alive("supervisor")
    stamp, out = code_stamp(), []
    for name, (label, does) in WORKER_NAMES.items():
        row = db.get(WorkControl, name)
        beat = as_utc(row.heartbeat_at) if row else None
        fresh = beat is not None and utcnow() - beat < queue.SILENT_AFTER
        wanted, status = (row.wanted if row else "run"), (row.status if row else "off")
        if not fresh:
            status = "silent" if separate and wanted == "run" and beat else "off"
        if wanted == "stop":
            buttons = ["start"] + (["force"] if separate and status == "stopping" else [])
        elif not separate:
            buttons = ["stop"]
        elif status in ("silent", "stopping") or wanted in ("restart", "kill"):
            buttons = ["force"]
        else:
            buttons = ["restart", "stop"]
        out.append({"name": name, "label": label, "does": does, "status": status, "wanted": wanted, "heartbeat_at": iso(beat),
                    "started_at": iso(as_utc(row.started_at)) if row else None, "actions": buttons,
                    "old_code": bool(row and row.code_stamp and fresh and row.code_stamp != stamp)})
    return {"separate": separate, "rows": out}


def periodic(db) -> list[dict]:
    from zoneinfo import ZoneInfo

    from app.workers.celery_app import celery_app
    from app.workers.inline_scheduler import build_entries

    tz = ZoneInfo(str(celery_app.conf.timezone))
    runs = {row.name: row for row in db.scalars(select(ScheduledJobRun)).all()}
    open_now = queue.open_refs(db, "periodic")
    out = []
    for name, (schedule, _task) in build_entries(celery_app.conf.beat_schedule, celery_app).items():
        row, about = runs.get(name), PERIODIC.get(name, (name, "light", ""))
        last = as_utc(row.last_run_at) if row else utcnow()
        left = schedule.remaining_estimate(last.astimezone(tz))
        status = row.status if row else "never"
        if name in open_now and status not in ("running",):
            status = "waiting"
        out.append({"name": name, "label": about[0], "lane": about[1], "warning": about[2], "paused": bool(row and row.paused),
                    "status": status, "error": row.error if row else "", "last_run_at": iso(as_utc(row.finished_at or row.last_run_at)) if row else None,
                    "next_run_at": None if row and row.paused else iso(utcnow() + max(left, timedelta(0)))})
    return out


def youtube_signin(db, channel: Channel) -> dict:
    row = db.scalars(select(OAuthCredential).where(OAuthCredential.channel_id == channel.id, OAuthCredential.provider == "youtube")).first()
    days = get_settings().youtube_signin_days
    from app.models import SystemAlert
    from app.modules.ops.alerts import YOUTUBE_AUTH

    broken = db.scalars(select(SystemAlert.id).where(SystemAlert.kind == YOUTUBE_AUTH, SystemAlert.channel_id == channel.id,
                                                     SystemAlert.resolved_at.is_(None))).first() is not None
    ends = as_utc(row.signed_in_at) + timedelta(days=days) if row and row.signed_in_at and days else None
    return {"connected": row is not None and not broken, "ends_at": iso(ends),
            "known": bool(ends) or not days, "soon": ends is not None and ends - utcnow() < timedelta(days=2)}


def system(db, user: User) -> dict:
    from app.core.gpu import available_memory_gb
    from app.core.storage_guard import storage_status
    from app.integrations.ollama import installed_models
    from app.modules.channels.service import current_channel
    from app.modules.ops.quota import quota_status

    settings, channel = get_settings(), current_channel(db)
    models = installed_models(settings) if settings.local_llm_enabled else []
    memory = available_memory_gb()
    return {
        "workers": workers(db), "periodic": periodic(db), "youtube": youtube_signin(db, channel), "quota": quota_status(db),
        "storage": storage_status().as_dict(), "memory_gb": round(memory, 1) if memory is not None else None,
        "ai": {"enabled": settings.local_llm_enabled, "running": bool(models), "model": settings.local_llm_model,
               "installed": any(row["name"] == settings.local_llm_model for row in models)},
        "actions": [{"id": str(row.id), "who": row.user_name, "action": row.action, "target": row.target, "at": iso(as_utc(row.created_at))}
                    for row in db.scalars(select(WorkAction).order_by(WorkAction.created_at.desc()).limit(30))],
    }
