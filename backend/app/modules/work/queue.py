"""The task queue: submit, claim, recover after a crash, and what each button does."""

from __future__ import annotations

import logging
import re
import uuid
from datetime import timedelta
from types import SimpleNamespace

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.time import as_utc, iso, utcnow
from app.models import Membership, User, WorkAction, WorkControl, WorkTask
from app.modules.work.handlers import HANDLERS, PERIODIC, Handler, channel_of
from app.modules.work.locks import is_alive

logger = logging.getLogger(__name__)

OPEN = ("waiting", "running", "paused")
CLOSED = ("done", "failed", "stopped")
LANES = ("heavy", "upload", "light")
WORKERS = {"heavy": ("heavy",), "side": ("upload", "light")}  # worker process: the lanes it serves
WORKER_OF = {lane: worker for worker, lanes in WORKERS.items() for lane in lanes}
RETRY_MINUTES = (5, 30)
MAX_CRASHES = 3
SILENT_AFTER = timedelta(seconds=60)
# Problems that usually go away by themselves. A script or video that fails its checks is not one of them.
_PASSING = re.compile(
    r"timed? ?out|timeout|unavailable|not (?:running|responding|reach)|could not (?:reach|connect)|connection|temporar|"
    r"is busy|try again|overloaded|network|before a quality report|unexpectedly|memory|unable to find the server", re.I)


def is_passing(error: str) -> bool:
    return bool(_PASSING.search(error or ""))


# ---------------------------------------------------------------- live updates

def announce(db, task: WorkTask) -> None:
    """Tell every administrator's open page about this task."""

    from app.realtime import EventType, build_event, publish_event

    admins = [str(i) for i in db.scalars(select(User.id).where(User.is_admin.is_(True), User.is_active.is_(True)))]
    # No title: an administrator does not see the names of another account's videos.
    publish_event(build_event(EventType.WORK_CHANGED, channel_id="*", entity_type="work_task", entity_id=task.id, target_user_ids=admins,
                              payload={"id": str(task.id), "status": task.status, "request": task.request, "progress": task.progress or {}}))


def announce_control(db, name: str) -> None:
    from app.realtime import EventType, build_event, publish_event

    admins = [str(i) for i in db.scalars(select(User.id).where(User.is_admin.is_(True), User.is_active.is_(True)))]
    publish_event(build_event(EventType.WORK_CHANGED, channel_id="*", entity_type="work_control", entity_id=name,
                              target_user_ids=admins, payload={"id": None, "control": name}))


def note(task: WorkTask, text: str) -> None:
    task.history = [*(task.history or []), {"at": iso(utcnow()), "text": text}][-60:]


# ---------------------------------------------------------------- submit

def queue_mode() -> str:
    """queue: a worker takes it. inline: run it right here (tests, WORK_QUEUE=off). celery: the old production setup."""

    settings = get_settings()
    if not settings.run_jobs_inline:
        return "celery"
    return "inline" if settings.app_env == "test" or settings.work_queue == "off" else "queue"


def submit(db, kind: str, ref_id, payload: dict | None = None, *, background=None, by: str = "you", celery=None) -> WorkTask | None:
    """The one way background work starts. Commits. `celery` starts it the old way when Celery does the work."""

    mode = queue_mode()
    if mode == "celery" and celery is not None:
        background.add_task(celery) if background is not None else celery()
        return None
    task = add(db, kind, str(ref_id), payload, by)
    if mode != "queue" and task.status == "waiting":
        from app.modules.work.runner import run_inline

        background.add_task(run_inline, str(task.id)) if background is not None else run_inline(str(task.id))
    return task


def add(db, kind: str, ref_id: str, payload: dict | None = None, by: str = "you") -> WorkTask:
    handler, payload = HANDLERS[kind], payload or {}
    subject = handler.subject(db, ref_id, payload)
    lane = handler.lane_of(ref_id) if hasattr(handler, "lane_of") else handler.lane
    for _attempt in range(2):
        task = db.scalars(select(WorkTask).where(WorkTask.subject == subject, WorkTask.status.in_(OPEN)).with_for_update()
                          .execution_options(populate_existing=True)).first()
        if task is not None:
            if task.status != "running":  # started again elsewhere in the app: go on with this one, now
                task.ref_id, task.payload = ref_id, payload
                task.status, task.not_before, task.request = "waiting", None, None
                note(task, "Started again")
            db.commit()
            announce(db, task)
            return task
        # Earlier tries of the same work that failed or were stopped are answered by this one.
        db.execute(delete(WorkTask).where(WorkTask.subject == subject, WorkTask.status.in_(("failed", "stopped"))))
        channel = channel_of(db, ref_id, kind)
        about = handler.describe(db, ref_id, payload)
        task = WorkTask(kind=kind, lane=lane, subject=subject, ref_id=ref_id, payload=payload, 
                        # What you start yourself goes before what the schedule starts.
                        priority=handler.priority - (5 if by == "schedule" and kind != "periodic" else 0),
                        channel_id=channel.id if channel else None, series_id=about["series_id"], title=about["title"] or "",
                        status="waiting", progress={}, history=[])
        note(task, "Added by the schedule" if by == "schedule" else "Added")
        db.add(task)
        try:
            db.commit()
        except IntegrityError:  # added by someone else in the same moment
            db.rollback()
            continue
        announce(db, task)
        return task
    raise AppError("This work is already waiting", 409)


def open_refs(db, kind: str) -> set[str]:
    """What has a task that is waiting, paused or running: never "stuck", however long it waits."""

    return set(db.scalars(select(WorkTask.ref_id).where(WorkTask.kind == kind, WorkTask.status.in_(OPEN))).all())


def open_task(db, kind: str, ref_id) -> WorkTask | None:
    return db.scalars(select(WorkTask).where(WorkTask.kind == kind, WorkTask.ref_id == str(ref_id), WorkTask.status.in_(OPEN))).first()


# ---------------------------------------------------------------- workers

def control(db, name: str, *, lock: bool = False) -> WorkControl:
    row = db.get(WorkControl, name, with_for_update=lock or None, populate_existing=True)
    if row is None:
        db.add(WorkControl(name=name))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
        row = db.get(WorkControl, name, with_for_update=lock or None, populate_existing=True)
    return row


def all_paused(db) -> bool:
    return db.scalar(select(WorkControl.wanted).where(WorkControl.name == "all")) == "pause"


def hold_reason(db, lane: str) -> str | None:
    """Why this lane must not work now: "hold" (put the task back to waiting) or None."""

    wanted = dict(db.execute(select(WorkControl.name, WorkControl.wanted).where(
        WorkControl.name.in_(("all", WORKER_OF[lane])))).all())
    return "hold" if wanted.get("all") == "pause" or wanted.get(WORKER_OF[lane], "run") != "run" else None


def claim(db, lane: str, worker: str) -> WorkTask | None:
    """The next task of this lane, now ours. One task per lane at a time, whoever runs it."""

    control(db, f"lane:{lane}", lock=True)  # held until commit: two workers cannot both pass the check below
    if hold_reason(db, lane) or db.scalar(select(WorkTask.id).where(WorkTask.lane == lane, WorkTask.status == "running").limit(1)):
        db.rollback()
        return None
    now = utcnow()
    task = db.scalars(
        select(WorkTask).where(WorkTask.lane == lane, WorkTask.status == "waiting",
                               (WorkTask.not_before.is_(None)) | (WorkTask.not_before <= now))
        .order_by(WorkTask.priority.desc(), WorkTask.queued_at, WorkTask.created_at).limit(1).with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    ).first()
    if task is None:
        db.rollback()
        return None
    begin(task, worker)
    db.commit()
    announce(db, task)
    return task


def begin(task: WorkTask, worker: str) -> None:
    now = utcnow()
    task.status, task.worker, task.request, task.not_before = "running", worker, None, None
    task.heartbeat_at = task.started_at = now
    task.finished_at = None
    task.attempt += 1
    task.error, task.log, task.progress = "", "", {}
    note(task, "Started" if task.attempt == 1 else f"Started, try {task.attempt}")


def close(db, task_id, worker: str, status: str, *, error: str = "", log: str = "", text: str = "") -> WorkTask | None:
    """Write how a run ended, unless the task is no longer ours."""

    task = db.get(WorkTask, task_id, with_for_update=True, populate_existing=True)
    if task is None or task.status != "running" or task.worker != worker:
        db.rollback()
        return None
    now = utcnow()
    handler = HANDLERS[task.kind]
    task.status, task.error, task.log = status, error, log[-6000:]
    task.request, task.worker = None, None
    if status == "failed" and handler.auto_retry and is_passing(error) and task.auto_retries < len(RETRY_MINUTES):
        minutes = RETRY_MINUTES[task.auto_retries]
        task.auto_retries += 1
        task.status, task.not_before = "waiting", now + timedelta(minutes=minutes)
        text = f"{error} Trying again by itself in {minutes} minutes."
    if task.status in CLOSED:
        task.finished_at = now
    if task.status == "done":
        task.progress = {"label": "Done", "percent": 100, "detail": ""}
    elif task.status in ("waiting", "paused"):
        task.progress = {}
    note(task, text or {"done": "Finished", "failed": error or "Failed", "stopped": "Stopped", "paused": "Paused"}.get(status, status))
    db.commit()
    announce(db, task)
    return task


def recover(db) -> int:
    """Tasks whose worker died go back to the queue; one that brings the worker down again and again is given up."""

    count = 0
    for task in db.scalars(select(WorkTask).where(WorkTask.status == "running").execution_options(populate_existing=True)).all():
        worker = task.worker
        if is_alive(worker):
            continue
        task = db.get(WorkTask, task.id, with_for_update=True, populate_existing=True)
        if task is None or task.status != "running" or task.worker != worker:
            db.rollback()
            continue
        task.crashes += 1
        if task.kind == "upload":
            task.payload = {**(task.payload or {}), "recovering": True}
        db.commit()
        handler = HANDLERS[task.kind]
        asked = task.request
        if asked == "stop":
            settle(db, handler, "stopped", task)
            close(db, task.id, worker, "stopped", text="Stopped (the worker had ended)")
        elif task.crashes >= MAX_CRASHES:
            message = f"The worker ended {task.crashes} times while doing this. Often the Mac ran out of memory: close other apps, then press Retry."
            settle(db, handler, "stopped", task, message)
            _give_up(db, task.id, worker, message)
        else:
            settle(db, handler, "rest", task)
            close(db, task.id, worker, "paused" if asked == "pause" else "waiting", text="The worker ended in the middle. It goes on from what is finished.")
        count += 1
    db.rollback()
    return count


def _give_up(db, task_id, worker, message: str) -> None:
    task = db.get(WorkTask, task_id, with_for_update=True, populate_existing=True)
    if task is not None and task.status == "running" and task.worker == worker:
        task.status, task.error, task.finished_at, task.worker, task.request = "failed", message, utcnow(), None, None
        note(task, message)
        db.commit()
        announce(db, task)


def settle(db, handler: Handler, how: str, task: WorkTask, *args) -> None:
    """Put the content back (rest or stopped). Content that is gone is nothing to put back."""

    try:
        getattr(handler, how)(db, task, *args)
    except AppError as exc:
        db.rollback()
        logger.info("Work %s %s: %s", task.kind, how, exc.message)
    except Exception:
        db.rollback()
        logger.exception("Work %s could not be put back (%s)", task.id, how)


def purge(db) -> None:
    now = utcnow()
    db.execute(delete(WorkTask).where(WorkTask.status == "done", WorkTask.kind == "periodic", WorkTask.updated_at < now - timedelta(days=1)))
    db.execute(delete(WorkTask).where(WorkTask.status.in_(CLOSED), WorkTask.updated_at < now - timedelta(days=30)))
    db.execute(delete(WorkAction).where(WorkAction.created_at < now - timedelta(days=180)))
    db.commit()


# ---------------------------------------------------------------- the buttons

def actions_for(task: WorkTask) -> list[str]:
    """Only what makes sense now. The page shows exactly these."""

    if task.status == "running":
        if task.request or not HANDLERS[task.kind].interruptible:
            return []
        return ["pause", "stop", "restart"]
    if task.status == "waiting":
        return ["now", "delete"] if task.not_before and as_utc(task.not_before) > utcnow() else ["first", "pause", "delete"]
    return {"paused": ["resume", "stop", "delete"], "failed": ["retry", "delete"], "stopped": ["restart", "delete"],
            "done": ["delete"]}[task.status]


def log_action(db, user, action: str, target: str, detail: str = "") -> None:
    db.add(WorkAction(user_id=user.id if user else None, user_name=user.full_name if user else "", action=action,
                      target=target[:300], detail=detail))
    db.commit()


def act(db, task_id, action: str, user=None) -> WorkTask | None:
    """One button on one task. Returns the task, or None when it was removed from the list."""

    task = db.get(WorkTask, task_id, with_for_update=True, populate_existing=True)
    if task is None:
        db.rollback()
        raise AppError("This task is no longer in the list", 404)
    if action not in actions_for(task):
        status, request = task.status, task.request
        label = HANDLERS[task.kind].label.lower()
        db.rollback()
        if status == "running" and not HANDLERS[task.kind].interruptible:
            raise AppError(f"A running {label} cannot be interrupted. It ends by itself in a few minutes.", 409)
        raise AppError(f"This task is {'already ending' if request else status} now, so that is not possible. The list is up to date again.", 409)
    handler, was = HANDLERS[task.kind], task.status
    own = user is None or task.channel_id is None or task.channel_id in my_channels(db, user)
    title = task.title if own else "Work of another account"
    target = f"{handler.label}: {title}" if title != handler.label else handler.label
    now = utcnow()
    settle_how = None
    if was == "running":
        task.request = action
        note(task, {"pause": "Pause asked", "stop": "Stop asked", "restart": "Restart asked"}[action])
    elif action == "pause":
        task.status = "paused"
        note(task, "Paused")
    elif action == "first":
        top = db.scalar(select(func.max(WorkTask.priority)).where(WorkTask.lane == task.lane, WorkTask.status == "waiting", WorkTask.id != task.id))
        task.priority = max(task.priority, (top or 0) + 1)
        note(task, "Moved to the front")
    elif action in ("resume", "retry", "restart", "now"):
        if action in ("retry", "restart"):
            task.auto_retries = task.crashes = 0
            task.queued_at = now
        task.status, task.not_before, task.request, task.finished_at = "waiting", None, None, None
        note(task, {"resume": "Resumed", "retry": "Retry", "restart": "Restarted", "now": "Retry now"}[action])
    elif action == "stop":
        task.status, task.finished_at = "stopped", now
        note(task, "Stopped")
        settle_how = "stopped"
    elif action == "delete":
        if was in OPEN:
            task.status = "stopped"
            settle_how = "stopped"
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError("The same work was started again already. See the other task in the list.", 409) from None
    if settle_how:
        settle(db, handler, settle_how, task)
    elif task.status == "waiting" and action in ("retry", "restart"):
        try:  # shows as queued everywhere at once, and refuses now when it can't run any more
            handler.prepare(db, task)
            settle(db, handler, "rest", task)
        except AppError as exc:
            db.rollback()
            task = db.get(WorkTask, task_id, populate_existing=True)
            task.status, task.error = "failed", exc.message
            db.commit()
            announce(db, task)
            raise
    log_action(db, user, action, target)
    if action == "delete":
        db.execute(delete(WorkTask).where(WorkTask.id == task_id, WorkTask.status.in_(CLOSED)))
        db.commit()
        announce(db, SimpleNamespace(id=task_id, status="deleted", request=None, progress={}))
        return None
    task = db.get(WorkTask, task_id, populate_existing=True)
    announce(db, task)
    if queue_mode() == "inline" and task.status == "waiting" and action in ("resume", "retry", "restart", "now"):
        from app.modules.work.runner import run_inline

        run_inline(str(task.id))
        task = db.get(WorkTask, task_id, populate_existing=True)
    return task


def pause_all(db, pause: bool, user=None) -> None:
    row = control(db, "all", lock=True)
    row.wanted = "pause" if pause else "run"
    db.commit()
    log_action(db, user, "pause all" if pause else "resume all", "Everything")
    announce_control(db, "all")


def worker_action(db, name: str, action: str, user=None) -> None:
    if name not in WORKERS:
        raise AppError("There is no such worker", 404)
    if action not in ("start", "stop", "restart", "force"):
        raise AppError("A worker can be started, stopped or restarted", 422)
    if action in ("restart", "force") and not is_alive("supervisor"):
        raise AppError("Work runs inside the web server now, so there is no worker to restart. Start one with: make worker", 409)
    row = control(db, name, lock=True)
    if action == "force" and row.wanted == "run" and row.heartbeat_at and utcnow() - as_utc(row.heartbeat_at) < SILENT_AFTER:
        db.rollback()
        raise AppError("The worker is answering. Use Restart: it finishes the step it is in.", 409)
    if action == "force" and db.scalar(select(WorkTask.id).where(WorkTask.kind == "upload", WorkTask.status == "running").limit(1)) and name == "side":
        db.rollback()
        raise AppError("An upload is running. Ending it by force could leave half a video on YouTube; wait until it is done.", 409)
    row.wanted = {"start": "run", "stop": "stop", "restart": "restart", "force": "kill"}[action]
    db.commit()
    log_action(db, user, f"worker {action}", "Heavy worker" if name == "heavy" else "Side worker")
    announce_control(db, name)


def periodic_action(db, name: str, action: str, user=None) -> None:
    from app.models import ScheduledJobRun

    if name not in PERIODIC:
        raise AppError("There is no such periodic job", 404)
    if action == "run":
        submit(db, "periodic", name)
    elif action in ("pause", "resume"):
        row = db.get(ScheduledJobRun, name, with_for_update=True, populate_existing=True)
        if row is None:
            row = ScheduledJobRun(name=name, last_run_at=utcnow(), status="idle", error="")
            db.add(row)
        row.paused = action == "pause"
        if action == "resume":
            row.last_run_at = utcnow()  # the next planned time, not everything it missed at once
        db.commit()
    else:
        raise AppError("A periodic job can be run, paused or resumed", 422)
    log_action(db, user, f"job {action}", PERIODIC[name][0])
    announce_control(db, f"job:{name}")


def my_channels(db, user: User) -> set[uuid.UUID]:
    from app.models import Channel

    return set(db.scalars(select(Channel.id).join(Membership, Membership.workspace_id == Channel.workspace_id)
                          .where(Membership.user_id == user.id)).all())

