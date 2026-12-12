"""Liveness of Celery beat and workers, recorded in Redis by a tiny periodic task."""

import time

from app.core.config import get_settings

KEY = "mf:heartbeat:{queue}"
STALE_AFTER_S = 180
QUEUES = ("default", "media")


def _client():
    import redis

    return redis.Redis.from_url(get_settings().redis_url, socket_connect_timeout=1)


def beat(queue: str) -> None:
    _client().set(KEY.format(queue=queue), str(time.time()), ex=3600)


def worker_status() -> dict:
    """{"inline": bool, "queues": {queue: {"alive": bool, "age_s": float|None}}}"""

    settings = get_settings()
    result: dict = {"inline": settings.run_jobs_inline, "queues": {}}
    try:
        client = _client()
        now = time.time()
        for queue in QUEUES:
            raw = client.get(KEY.format(queue=queue))
            age = now - float(raw) if raw else None
            result["queues"][queue] = {"alive": age is not None and age < STALE_AFTER_S, "age_s": round(age, 1) if age is not None else None}
    except Exception as exc:
        result["error"] = str(exc)
    result["ok"] = settings.run_jobs_inline or all(item["alive"] for item in result["queues"].values())
    return result
