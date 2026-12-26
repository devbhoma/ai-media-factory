"""Live events from a worker process to the web server, through Postgres (no Redis needed).

The worker writes the event to a table and sends only its number as a Postgres notification (those are limited to
8 kB). The web server reads new rows, on a notification or every few seconds, and passes them to the open pages.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from sqlalchemy import delete, func, select, text

from app.core.db import get_engine, get_session
from app.core.time import utcnow
from app.models import RealtimeOutbox
from app.realtime.events import RealtimeEvent

logger = logging.getLogger(__name__)
CHANNEL = "mf_events"
KEEP = timedelta(minutes=30)


def write(event: RealtimeEvent) -> None:
    try:
        with get_session() as db:
            row = RealtimeOutbox(event=event.model_dump(mode="json"))
            db.add(row)
            db.flush()
            if db.get_bind().dialect.name == "postgresql":
                db.execute(text("SELECT pg_notify(:channel, :id)"), {"channel": CHANNEL, "id": str(row.id)})
            db.commit()
    except Exception:  # a lost live update is shown by the next refresh; it must never stop the work
        logger.exception("Could not send a live update")


def newest() -> int:
    with get_session() as db:
        return db.scalar(select(func.max(RealtimeOutbox.id))) or 0


def _read(after: int) -> list[tuple[int, dict]]:
    with get_session() as db:
        return [(row.id, row.event) for row in db.scalars(
            select(RealtimeOutbox).where(RealtimeOutbox.id > after).order_by(RealtimeOutbox.id).limit(500))]


def _prune() -> None:
    with get_session() as db:
        db.execute(delete(RealtimeOutbox).where(RealtimeOutbox.created_at < utcnow() - KEEP))
        db.commit()


async def relay_loop(stop: asyncio.Event, publish) -> None:
    """Runs in the web server until `stop` is set."""

    import psycopg

    dsn = get_engine().url.set(drivername="postgresql").render_as_string(hide_password=False)
    after, rounds = None, 0
    while not stop.is_set():
        try:
            async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as connection:
                await connection.execute(f"LISTEN {CHANNEL}")
                if after is None:
                    after = await asyncio.to_thread(newest)
                while not stop.is_set():
                    for number, event in await asyncio.to_thread(_read, after):
                        after = max(after, number)
                        publish(RealtimeEvent.model_validate(event))
                    rounds += 1
                    if rounds % 200 == 1:
                        await asyncio.to_thread(_prune)
                    async for _notice in connection.notifies(timeout=3, stop_after=1):
                        pass
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Live updates from the worker were interrupted; trying again")
            try:
                await asyncio.wait_for(stop.wait(), timeout=3)
            except asyncio.TimeoutError:
                pass
