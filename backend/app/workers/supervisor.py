"""Keeps the worker processes running: `make worker`.

Two processes: "heavy" (AI text, pictures, renders: one at a time) and "side" (uploads and small jobs). When one ends
by itself it is started again; Stop, Start and Restart come from the Control room through the work_controls table.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import threading
import time

from app.core.db import get_session, init_engine
from app.core.logging import configure_logging
from app.core.time import utcnow
from app.modules.work import queue
from app.modules.work.locks import AliveLock

logger = logging.getLogger(__name__)


class Child:
    def __init__(self, name: str):
        self.name = name
        self.process: subprocess.Popen | None = None
        self.fails = 0
        self.not_before = 0.0
        self.started = 0.0

    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start(self) -> None:
        # Its own process group, so a forced end also takes the ffmpeg and picture processes it started.
        self.process = subprocess.Popen([sys.executable, "-m", "app.workers.lane_worker", self.name, str(os.getpid())],
                                        start_new_session=True)
        self.started = time.monotonic()
        logger.info("Started the %s worker (process %s)", self.name, self.process.pid)

    def kill(self) -> None:
        if self.process is None:
            return
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        self.process.wait()

    def reaped(self) -> None:
        """It ended: clean up what it left running, and wait a little longer each time it ends at once."""
        code = self.process.returncode
        self.kill()
        self.process = None
        quick = time.monotonic() - self.started < 60
        self.fails = self.fails + 1 if code and quick else 0
        self.not_before = time.monotonic() + (min(60, 2 ** self.fails) if self.fails else 0)
        if code:
            logger.warning("The %s worker ended with code %s", self.name, code)


def step(children: list[Child]) -> None:
    for child in children:
        with get_session() as db:
            row = queue.control(db, child.name, lock=True)
            wanted = row.wanted
            if wanted == "kill":
                db.rollback()
                child.kill()
                wanted = "restart"
                row = queue.control(db, child.name, lock=True)
            if child.process is not None and not child.running():
                child.reaped()
            if wanted == "restart" and child.process is None:
                row.wanted = wanted = "run"
                child.not_before = 0.0
            if child.process is None:
                row.status, row.mode, row.pid = ("stopped" if wanted == "stop" else "starting"), "worker", None
                row.heartbeat_at = utcnow()
            db.commit()
            if child.process is None and wanted == "stop":
                continue
        if child.process is None and time.monotonic() >= child.not_before:
            child.start()


def main() -> int:
    configure_logging()
    init_engine()
    from app.realtime import event_bus
    from app.realtime.outbox import write

    event_bus.relay = write
    lock = AliveLock("supervisor")
    for _try in range(20):
        if lock.acquire():
            break
        time.sleep(0.1)
    else:
        print("A worker is already running on this computer.")
        return 1
    ending = threading.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: ending.set())
    children = [Child(name) for name in queue.WORKERS]
    print("Worker started. Watch it in the studio under Control room. Ctrl-C ends it; unfinished work goes on next time.")
    while not ending.is_set():
        try:
            step(children)
            with get_session() as db:
                queue.recover(db)
            with get_session() as db:
                row = queue.control(db, "supervisor", lock=True)
                row.status, row.mode, row.pid, row.heartbeat_at = "running", "worker", os.getpid(), utcnow()
                db.commit()
        except Exception:
            logger.exception("The supervisor stumbled")
        ending.wait(1)
    print("Ending: running work stops at its next safe point (at most about 20 seconds; an upload is finished first).")
    for child in children:
        if child.running():
            child.process.terminate()
    for child in children:
        if child.process is not None:
            child.process.wait()  # it ends itself; pressing Ctrl-C again does not cut an upload in half
            child.kill()
    lock.release(forget=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
