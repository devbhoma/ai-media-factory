"""One large AI model in memory at a time, across every process on this Mac.

The picture model needs about 7 GB and a local text model 8-9 GB; with both loaded a 16 GB Mac swaps and
renders fail. Whoever loads a model holds this file lock until the model is unloaded. The system drops the
lock when a process dies, so a crash never leaves it stuck.
"""

from __future__ import annotations

import fcntl
import logging
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

logger = logging.getLogger(__name__)


class GpuBusy(RuntimeError):
    pass


class GpuLock:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else Path(tempfile.gettempdir()) / "ai-media-factory-gpu.lock"
        self._file = None

    @property
    def held(self) -> bool:
        return self._file is not None

    def acquire(self, owner: str, timeout_s: float) -> None:
        if self.held:
            return
        handle = open(self.path, "a+")
        deadline = time.monotonic() + timeout_s
        waiting = False
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    handle.seek(0)
                    holder = handle.read().strip() or "another job"
                    handle.close()
                    raise GpuBusy(f"The local AI is busy ({holder}). Try again in a few minutes.") from None
                if not waiting:
                    logger.info("%s is waiting for another local model to unload", owner)
                    waiting = True
                time.sleep(0.5)
        handle.seek(0)
        handle.truncate()
        handle.write(owner)
        handle.flush()
        self._file = handle

    def release(self) -> None:
        if self._file is not None:
            self._file.close()  # closing drops the lock
            self._file = None


def available_memory_gb() -> float | None:
    """Memory a new model could use now (free plus what macOS can hand back at once); None when unknown."""

    if sys.platform != "darwin":
        return None
    try:
        text = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5).stdout
        page = int(re.search(r"page size of (\d+)", text).group(1))
        pages = {name: int(count) for name, count in re.findall(r"Pages ([a-z ]+):\s+(\d+)", text)}
    except (OSError, subprocess.SubprocessError, AttributeError, ValueError):
        return None
    return sum(pages.get(name, 0) for name in ("free", "inactive", "speculative", "purgeable")) * page / 1e9
