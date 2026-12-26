"""One worker process: `python -m app.workers.lane_worker heavy` (or side). Started and watched by the supervisor."""

from __future__ import annotations

import logging
import os
import signal
import sys
import threading
import time

from app.core.config import ensure_storage, get_settings
from app.core.db import get_session, init_engine
from app.core.logging import configure_logging

logger = logging.getLogger(__name__)


def main(name: str, supervisor: int | None = None) -> int:
    configure_logging()
    if get_settings().app_env == "production" and get_settings().auth_secret in {"dev-only-change-me", "change-me"}:
        raise RuntimeError("Set AUTH_SECRET before running in production")
    init_engine()
    ensure_storage()
    from app.modules.work import queue
    from app.modules.work.runner import Host
    from app.realtime import event_bus
    from app.realtime.outbox import write

    event_bus.relay = write  # pages are connected to the web server, not to this process
    host = Host((name,), "worker", maintain=name == "side")
    ending = threading.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: ending.set())
    parent = supervisor or os.getppid()  # told by number: it may already be gone while this process is starting
    host.start()
    logger.info("Worker %s started as %s", name, host.id)
    while not ending.wait(1):
        if os.getppid() != parent:  # the supervisor is gone: finish the step and leave the work to the next one
            break
        with_error = None
        try:
            with get_session() as db:
                wanted = queue.control(db, name).wanted
        except Exception as exc:
            wanted, with_error = "run", exc
        if with_error:
            logger.warning("Could not read what is wanted of this worker: %s", with_error)
        if wanted in ("stop", "restart") and not host.busy:
            break  # hold_reason() already keeps new tasks out
    clean = host.stop(timeout=3600 if "upload" in host.busy else 20)
    logger.info("Worker %s ended%s", name, "" if clean else " in the middle of a step; it is done again")
    logging.shutdown()
    time.sleep(0)
    os._exit(0)  # a render that is not at a safe point must not keep the process alive


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else None))
