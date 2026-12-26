"""Which worker processes are alive. Each holds a lock on its own small file; the system drops it when the process dies.

Unlike a heartbeat this is right after the Mac slept (a sleeping worker is not dead) and after a restart of the Mac
(another program may have the old process number).
"""

from __future__ import annotations

import fcntl
import os
import re
import time
import uuid
from pathlib import Path

from app.core.config import get_settings


def new_worker_id(name: str) -> str:
    return f"{name}-{uuid.uuid4().hex[:10]}"


def _path(worker_id: str) -> Path:
    return get_settings().run_path / f"{re.sub(r'[^A-Za-z0-9_-]', '_', worker_id)}.lock"


class AliveLock:
    def __init__(self, worker_id: str):
        self.worker_id = worker_id
        self._file = None

    def acquire(self) -> bool:
        handle = open(_path(self.worker_id), "a+")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        handle.truncate(0)
        handle.write(str(os.getpid()))
        handle.flush()
        self._file = handle
        return True

    def release(self, *, forget: bool = True) -> None:
        if self._file is None:
            return
        if forget:
            _path(self.worker_id).unlink(missing_ok=True)
        self._file.close()
        self._file = None


def is_alive(worker_id: str | None) -> bool:
    if not worker_id:
        return False
    path = _path(worker_id)
    if not path.is_file():
        return False
    with open(path, "a+") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
    return False


def process_of(worker_id: str) -> int | None:
    """The process number of a worker that is alive. Its lock is held, so the number is certainly still its own."""

    if not is_alive(worker_id):
        return None
    text = _path(worker_id).read_text().strip()
    return int(text) if text.isdigit() else None


def forget_dead() -> None:
    """Remove the lock files of workers that are gone (not the newest: a starting worker locks its file a moment later)."""

    for path in get_settings().run_path.glob("*.lock"):
        if path.stem != "supervisor" and time.time() - path.stat().st_mtime > 3600 and not is_alive(path.stem):
            path.unlink(missing_ok=True)
