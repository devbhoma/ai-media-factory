from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import get_engine


def check_database(engine=None) -> tuple[bool, str | None]:
    try:
        target = engine or get_engine()
        with target.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True, None
    except Exception as exc:
        return False, str(exc)


def check_redis(url: str | None = None) -> tuple[bool, str | None]:
    try:
        import redis

        client = redis.Redis.from_url(url or get_settings().redis_url, socket_connect_timeout=1)
        if not client.ping():
            return False, "Redis did not respond"
        return True, None
    except Exception as exc:
        return False, str(exc)


def health_status() -> tuple[dict, int]:
    from app.realtime import connection_manager, event_bus

    database_ok, database_error = check_database()
    redis_ok, redis_error = check_redis()
    from app.core.storage_guard import storage_status

    from app.modules.ops.heartbeat import worker_status

    workers = worker_status() if redis_ok else {"ok": get_settings().run_jobs_inline, "error": "Redis is down"}
    body = {
        "workers": workers,
        "storage": storage_status().as_dict(),
        "database": database_ok,
        "redis": redis_ok,
        "environment": get_settings().app_env,
        "realtime": {
            **event_bus.stats(),
            **connection_manager.stats(),
        },
    }
    if database_error:
        body["database_error"] = database_error
    if redis_error:
        body["redis_error"] = redis_error
    return body, 200 if database_ok and redis_ok else 503
