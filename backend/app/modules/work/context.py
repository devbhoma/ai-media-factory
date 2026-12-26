"""What running work may call. Safe anywhere: outside a task both functions do nothing.

This module imports nothing from the app, so the AI clients and the renderer can use it freely.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from contextlib import contextmanager


class WorkInterrupted(BaseException):
    """The owner asked this task to pause or stop. Not an Exception, so no "try the next one" handler swallows it."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason  # pause | stop | restart | hold


class Running:
    def __init__(self, on_progress: Callable[[dict], None] | None = None, on_check: Callable[[], str | None] | None = None):
        self.interrupt: str | None = None
        self.on_progress = on_progress
        self.on_check = on_check


_local = threading.local()


@contextmanager
def running(state: Running):
    before = getattr(_local, "state", None)
    _local.state = state
    try:
        yield state
    finally:
        _local.state = before


def checkpoint() -> None:
    """A safe point: nothing is half written here, so a pause or stop may take effect."""

    state = getattr(_local, "state", None)
    if state is None:
        return
    reason = state.interrupt or (state.on_check() if state.on_check else None)
    if reason:
        raise WorkInterrupted(reason)


def progress(label: str, percent: float | None = None, detail: str = "") -> None:
    state = getattr(_local, "state", None)
    if state is not None and state.on_progress is not None:
        state.on_progress({"label": label, "percent": None if percent is None else max(0, min(100, round(percent))),
                           "detail": detail})
