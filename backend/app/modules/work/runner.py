"""Runs tasks: one per lane, each with a small watcher that keeps its heartbeat and passes on pause and stop."""

from __future__ import annotations

import contextvars
import logging
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import timedelta

from sqlalchemy import select

from app.core.config import ROOT, get_settings
from app.core.db import get_session
from app.core.errors import AppError
from app.core.time import as_utc, utcnow
from app.models import WorkControl, WorkTask
from app.modules.work import queue
from app.modules.work.context import Running, WorkInterrupted, running
from app.modules.work.handlers import HANDLERS
from app.modules.work.locks import AliveLock, forget_dead, is_alive, new_worker_id, process_of

logger = logging.getLogger(__name__)

WATCH_SECONDS = 1.0
HEARTBEAT_SECONDS = 10.0
IDLE_SECONDS = 1.0
MAINTENANCE_SECONDS = 15.0


class _Capture(logging.Handler):
    """Warnings and errors of the task's own thread: the "Details" behind a failure."""

    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.thread = threading.get_ident()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread == self.thread:
            self.lines.append(self.format(record)[-3000:])
            del self.lines[:-20]


def _watch(task_id: uuid.UUID, lane: str, worker: str, state: Running, latest: dict, done: threading.Event) -> None:
    last_beat, sent = time.monotonic(), None
    interruptible = HANDLERS[latest["kind"]].interruptible
    while not done.wait(WATCH_SECONDS):
        try:
            with get_session() as db:
                task = db.get(WorkTask, task_id, with_for_update=True)
                if task is None or task.status != "running" or task.worker != worker:
                    state.interrupt = "lost"
                    return
                if interruptible and state.interrupt is None:
                    state.interrupt = task.request or queue.hold_reason(db, lane) or latest.get("shutdown", lambda: None)()
                now, changed = time.monotonic(), latest["progress"] != sent
                if changed or now - last_beat >= HEARTBEAT_SECONDS:
                    task.heartbeat_at, last_beat = utcnow(), now
                    if changed:
                        sent = latest["progress"]
                        if (task.progress or {}).get("label") != sent["label"]:
                            queue.note(task, sent["label"])
                        task.progress = sent
                    db.commit()
                    if changed:
                        queue.announce(db, task)
                else:
                    db.rollback()
        except Exception:  # the database blinked: the work goes on
            logger.exception("Could not watch task %s", task_id)


def run_claimed(task_id, worker: str, *, watch: bool = True, shutdown=None) -> str | None:
    """Do a task that is already ours. Returns how it ended (None: it was no longer ours)."""

    task_id = uuid.UUID(str(task_id))
    with get_session() as db:
        task = db.get(WorkTask, task_id)
        handler, kind, lane, ref_id, payload = HANDLERS[task.kind], task.kind, task.lane, task.ref_id, dict(task.payload or {})
        attempt = task.attempt
    latest = {"kind": kind, "progress": None}
    if shutdown is not None:
        latest["shutdown"] = shutdown
    state = Running(on_progress=lambda value: latest.__setitem__("progress", value))
    capture, done = _Capture(), threading.Event()
    logging.getLogger("app").addHandler(capture)
    watcher = None
    try:
        with get_session() as db:
            handler.prepare(db, db.get(WorkTask, task_id))
        if attempt > 1 and kind == "upload":
            payload["again"] = True
        if watch:
            watcher = threading.Thread(target=_watch, args=(task_id, lane, worker, state, latest, done), daemon=True)
            watcher.start()
        with running(state):
            handler.run(ref_id, payload)
        with get_session() as db:
            task = db.get(WorkTask, task_id)
            error = handler.outcome(db, task)
            db.commit()  # the outcome may add a link
        status = "failed" if error else "done"
    except WorkInterrupted as stop:
        done.set()
        return _interrupted(task_id, worker, stop.reason)
    except AppError as exc:
        status, error = "failed", exc.message
    except Exception as exc:
        logger.exception("Work %s %s failed", kind, ref_id)
        status, error = "failed", f"{type(exc).__name__}: {str(exc)[:300]}"
    finally:
        done.set()
        logging.getLogger("app").removeHandler(capture)
    if watcher is not None:
        watcher.join(5)
    with get_session() as db:
        ended = queue.close(db, task_id, worker, status, error=error, log="\n".join(capture.lines))
        return ended.status if ended else None


def _interrupted(task_id, worker: str, reason: str) -> str | None:
    if reason == "lost":
        return None
    with get_session() as db:
        task = db.get(WorkTask, task_id)
        handler = HANDLERS[task.kind]
        queue.settle(db, handler, "stopped" if reason == "stop" else "rest", task)
        status = {"stop": "stopped", "pause": "paused"}.get(reason, "waiting")
        text = {"stop": "Stopped", "pause": "Paused", "restart": "Starting again"}.get(reason, "Put back in the queue: work was paused or the worker is stopping")
        ended = queue.close(db, task_id, worker, status, text=text)
        return ended.status if ended else None


def run_inline(task_id: str) -> None:
    """The old way: straight after the request, in the web server (tests, WORK_QUEUE=off)."""

    worker = new_worker_id("inline")
    with get_session() as db:
        task = db.get(WorkTask, uuid.UUID(task_id), with_for_update=True, populate_existing=True)
        if task is None or task.status != "waiting":
            return
        queue.begin(task, worker)
        db.commit()
        queue.announce(db, task)
    lock = AliveLock(worker)
    lock.acquire()
    try:
        run_claimed(task_id, worker, watch=get_settings().app_env != "test")
    finally:
        lock.release()


def run_here(kind: str, ref_id: str) -> None:
    """From the command line: do it in this process, listed and controllable like everything else."""

    from app.realtime import event_bus
    from app.realtime.outbox import write

    if get_settings().app_env != "test":
        event_bus.relay = write
    worker = new_worker_id("window")
    lock = AliveLock(worker)
    lock.acquire()
    try:
        with get_session() as db:
            task = queue.add(db, kind, ref_id)
            task = db.get(WorkTask, task.id, with_for_update=True, populate_existing=True)
            if task.status != "waiting":
                raise AppError("This work is already running", 409)
            queue.begin(task, worker)
            db.commit()
            task_id = task.id
        run_claimed(task_id, worker)
    finally:
        lock.release()


def code_stamp() -> str:
    """Changes when a source file changes: shows a worker that still runs older code."""

    app = ROOT / "backend" / "app"
    return str(int(max(path.stat().st_mtime for path in app.rglob("*.py"))))


class Host:
    """The lanes one process serves. `active` lets the web server step aside while the separate worker runs."""

    def __init__(self, workers: tuple[str, ...], mode: str, *, active=lambda: True, maintain: bool = False):
        self.workers, self.mode, self.active, self.maintain = workers, mode, active, maintain
        self.id = new_worker_id(mode)
        self.lock = AliveLock(self.id)
        self.stopping = threading.Event()
        self.busy: set[str] = set()
        self.threads: list[threading.Thread] = []

    def start(self) -> None:
        self.lock.acquire()
        self.stamp = code_stamp()
        self.started_at = utcnow()
        for worker in self.workers:
            for lane in queue.WORKERS[worker]:
                self.threads.append(threading.Thread(target=self._lane, args=(lane,), name=f"lane-{lane}", daemon=True))
        self.threads.append(threading.Thread(target=self._report, name="work-report", daemon=True))
        if self.maintain:
            self.threads.append(threading.Thread(target=self._maintenance, name="work-maintenance", daemon=True))
        for thread in self.threads:
            thread.start()

    def stop(self, timeout: float) -> bool:
        """Ask everything to end at its next safe point. True when nothing is left running."""

        self.stopping.set()
        deadline = time.monotonic() + timeout
        while self.busy and time.monotonic() < deadline:
            time.sleep(0.1)
        if self.busy:
            return False  # the lock stays until the process ends, so nobody takes the task over too early
        self.lock.release()
        return True

    # ---- loops

    def _lane(self, lane: str) -> None:
        while not self.stopping.is_set():
            ran = False
            try:
                if self.active():
                    with get_session() as db:
                        task = queue.claim(db, lane, self.id)
                    if task is not None:
                        ran = True
                        self.busy.add(lane)
                        try:
                            # Its own context: one task's keys and channel never leak into the next.
                            with _awake():
                                contextvars.copy_context().run(
                                    run_claimed, task.id, self.id, shutdown=lambda: "hold" if self.stopping.is_set() else None)
                        finally:
                            self.busy.discard(lane)
            except Exception:
                logger.exception("Lane %s stumbled", lane)
            if not ran:
                self.stopping.wait(IDLE_SECONDS)

    def _report(self) -> None:
        """What the page shows about this worker."""

        before: dict = {}
        while not self.stopping.is_set():
            try:
                if self.active():
                    with get_session() as db:
                        for name in self.workers:
                            row = queue.control(db, name, lock=True)
                            if self.mode == "web" and row.wanted in ("restart", "kill"):
                                row.wanted = "run"  # asked of a worker that is gone since
                            lanes = [lane for lane in queue.WORKERS[name] if lane in self.busy]
                            status = "working" if lanes else "idle"
                            if row.wanted != "run":
                                status = "stopping" if lanes else "stopped"
                            row.status, row.mode, row.worker, row.pid = status, self.mode, self.id, os.getpid()
                            row.heartbeat_at, row.started_at, row.code_stamp = utcnow(), self.started_at, self.stamp
                            db.commit()
                            if before.get(name) != status:
                                before[name] = status
                                queue.announce_control(db, name)
            except Exception:
                logger.exception("Could not report the worker's state")
            self.stopping.wait(5)

    def _maintenance(self) -> None:
        last_purge, leftovers = 0.0, Leftovers()
        while not self.stopping.is_set():
            try:
                if self.active():
                    with get_session() as db:
                        leftovers.check(db)
                        queue.recover(db)
                    queue_due_jobs()
                    if time.monotonic() - last_purge > 3600:
                        last_purge = time.monotonic()
                        with get_session() as db:
                            queue.purge(db)
                        forget_dead()
            except Exception:
                logger.exception("Work maintenance stumbled")
            self.stopping.wait(MAINTENANCE_SECONDS)


def queue_due_jobs(now=None) -> list[str]:
    """Periodic jobs whose time has come become tasks. None are added while everything is paused."""

    from zoneinfo import ZoneInfo

    from app.workers.celery_app import celery_app
    from app.workers.inline_scheduler import build_entries, claim, should_run

    if not should_run(get_settings()):
        return []
    added = []
    with get_session() as db:
        if queue.all_paused(db):
            return []
    for name, (schedule, _task) in build_entries(celery_app.conf.beat_schedule, celery_app).items():
        with get_session() as db:
            if claim(db, name, schedule, ZoneInfo(str(celery_app.conf.timezone)), now, status="waiting"):
                queue.submit(db, "periodic", name, by="schedule")
                added.append(name)
    return added


class _awake:
    """Keep the Mac awake while a task runs, and only then."""

    def __enter__(self):
        self.process = None
        if sys.platform == "darwin" and get_settings().app_env != "test":
            try:
                self.process = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
            except OSError:
                pass

    def __exit__(self, *_exc):
        if self.process is not None:
            self.process.terminate()
            self.process.wait()


def web_host() -> Host:
    """The web server does the work itself while no separate worker runs."""

    return Host(("heavy", "side"), "web", active=lambda: not is_alive("supervisor"), maintain=True)


class Leftovers:
    """Ends a worker that froze after its supervisor was gone: nobody can restart it, and its task would block the lane.

    A worker that still has its supervisor is left to the owner (Force restart). Silence is measured on a clock that
    stands still while the Mac sleeps."""

    PATIENCE_SECONDS = 120.0

    def __init__(self):
        self.since: dict[str, float] = {}

    def check(self, db) -> list[str]:
        ended, seen = [], set()
        current = set(db.scalars(select(WorkControl.worker).where(WorkControl.worker.is_not(None)))) if is_alive("supervisor") else set()
        for task in db.scalars(select(WorkTask).where(WorkTask.status == "running")).all():
            worker = task.worker or ""
            if not worker.startswith("worker-") or worker in current or not silent(task):
                continue
            seen.add(worker)
            if time.monotonic() - self.since.setdefault(worker, time.monotonic()) < self.PATIENCE_SECONDS:
                continue
            pid = process_of(worker)
            if pid is not None:
                logger.warning("Ending the leftover worker %s (process %s)", worker, pid)
                try:
                    os.killpg(pid, signal.SIGKILL)  # a worker leads its own group, with the tools it started
                except (ProcessLookupError, PermissionError):
                    pass
                ended.append(worker)
        self.since = {worker: when for worker, when in self.since.items() if worker in seen}
        return ended


def silent(task: WorkTask) -> bool:
    """Running, but its worker has not been heard of for a minute."""

    beat = as_utc(task.heartbeat_at)
    return task.status == "running" and (beat is None or utcnow() - beat > timedelta(seconds=60))
