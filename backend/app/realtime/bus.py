from __future__ import annotations

import asyncio
import collections
import json
import logging
import threading
import time
from typing import Any

from app.core.config import get_settings
from app.realtime.events import RealtimeEvent
from app.realtime.manager import ConnectionManager

logger = logging.getLogger(__name__)

CHANNEL_PREFIX = "mf:events:channel:"
STREAM_PREFIX = "mf:stream:channel:"
TICKET_PREFIX = "mf:ws_ticket:"


def _parse_stream_id(value: str) -> tuple[int, int] | None:
    try:
        ms_part, seq_part = value.split("-", 1)
        return int(ms_part), int(seq_part)
    except Exception:
        return None


class EventBus:
    def __init__(self) -> None:
        self._mode: str = "memory"
        self._loop: asyncio.AbstractEventLoop | None = None
        self._manager: ConnectionManager | None = None
        self._subscriber_task: asyncio.Task | None = None
        self._subscriber_connected: bool = False
        self._stop_event: asyncio.Event | None = None

        # Set in a worker process: hands events to the web server, which has the open pages.
        self.relay = None

        self._sync_redis = None
        self._sync_redis_lock = threading.Lock()

        # In-memory fallback state (tests / single-process without Redis)
        self._mem_lock = threading.Lock()
        self._mem_seq: int = 0
        self._mem_last_ms: int = 0
        self._mem_streams: dict[str, collections.deque[RealtimeEvent]] = {}
        self._mem_nonces: dict[str, float] = {}
        self._tasks: set[asyncio.Task] = set()

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def subscriber_connected(self) -> bool:
        return self._subscriber_connected if self._mode == "redis" else (self._loop is not None)

    def _get_sync_redis(self):
        with self._sync_redis_lock:
            if self._sync_redis is None:
                import redis

                settings = get_settings()
                self._sync_redis = redis.Redis.from_url(
                    settings.redis_url,
                    decode_responses=True,
                    socket_connect_timeout=1.0,
                    socket_timeout=1.5,
                )
            return self._sync_redis

    def _next_memory_id(self) -> str:
        now_ms = int(time.time() * 1000)
        if now_ms == self._mem_last_ms:
            self._mem_seq += 1
        else:
            self._mem_last_ms = now_ms
            self._mem_seq = 0
        return f"{now_ms}-{self._mem_seq}"

    async def start(self, manager: ConnectionManager) -> None:
        settings = get_settings()
        self._loop = asyncio.get_running_loop()
        self._manager = manager
        self._stop_event = asyncio.Event()

        if settings.app_env == "test":
            self._mode = "memory"
            self._subscriber_connected = False
            logger.info("ws.bus_started mode=memory env=test")
            return

        # Probe Redis once at startup; fall back cleanly to memory if unavailable.
        try:
            client = self._get_sync_redis()
            if client.ping():
                self._mode = "redis"
                self._subscriber_task = asyncio.create_task(
                    self._redis_subscriber_loop(),
                    name="ws-redis-subscriber",
                )
                logger.info("ws.bus_started mode=redis")
                return
        except Exception as exc:
            logger.warning("ws.redis_unavailable fallback=memory error=%s", exc)

        self._mode = "memory"
        self._subscriber_connected = False

    async def stop(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        if self._subscriber_task is not None and not self._subscriber_task.done():
            self._subscriber_task.cancel()
            try:
                await self._subscriber_task
            except (asyncio.CancelledError, Exception):
                pass
        self._subscriber_task = None
        self._subscriber_connected = False
        for task in list(self._tasks):
            task.cancel()
        self._tasks.clear()
        self._loop = None
        self._manager = None
        with self._sync_redis_lock:
            if self._sync_redis is not None:
                try:
                    self._sync_redis.close()
                except Exception:
                    pass
                self._sync_redis = None

    def reset_memory(self) -> None:
        with self._mem_lock:
            self._mem_streams.clear()
            self._mem_nonces.clear()
            self._mem_seq = 0
            self._mem_last_ms = 0

    async def _redis_subscriber_loop(self) -> None:
        import redis.asyncio as aioredis

        settings = get_settings()
        backoff = 1.0
        while self._stop_event is not None and not self._stop_event.is_set():
            client = None
            pubsub = None
            try:
                client = aioredis.from_url(
                    settings.redis_url,
                    decode_responses=True,
                    socket_connect_timeout=2.0,
                )
                pubsub = client.pubsub()
                await pubsub.psubscribe(f"{CHANNEL_PREFIX}*")
                self._subscriber_connected = True
                backoff = 1.0
                logger.info("ws.redis_subscribed pattern=%s*", CHANNEL_PREFIX)

                while not self._stop_event.is_set():
                    message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                    if not message:
                        continue
                    raw = message.get("data")
                    if not isinstance(raw, str):
                        continue
                    try:
                        event = RealtimeEvent.model_validate_json(raw)
                    except Exception:
                        logger.warning("ws.invalid_pubsub_payload")
                        continue
                    if self._manager is not None:
                        await self._manager.dispatch(event)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._subscriber_connected = False
                logger.warning("ws.redis_reconnecting backoff_s=%s error=%s", backoff, exc)
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2.0, 15.0)
            finally:
                self._subscriber_connected = False
                if pubsub is not None:
                    try:
                        await pubsub.close()
                    except Exception:
                        pass
                if client is not None:
                    try:
                        await client.aclose()
                    except Exception:
                        pass

    def _schedule_dispatch(self, event: RealtimeEvent) -> None:
        if self._manager is None:
            return
        task = asyncio.create_task(self._manager.dispatch(event), name=f"ws-dispatch-{event.event_id}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _should_use_redis(self) -> bool:
        settings = get_settings()
        if settings.app_env == "test":
            return False
        # In FastAPI process use configured mode; in external worker processes (e.g. Celery)
        # where start() was never called, publish through Redis.
        if self._loop is None:
            return True
        return self._mode == "redis"

    def publish(self, event: RealtimeEvent) -> str:
        if self.relay is not None:
            self.relay(event)
            return event.event_id
        settings = get_settings()
        if self._should_use_redis():
            try:
                client = self._get_sync_redis()
                stream_key = f"{STREAM_PREFIX}{event.channel_id}"
                channel_key = f"{CHANNEL_PREFIX}{event.channel_id}"
                # Reserve stream ID first by writing payload, then publish with exact stream ID
                # so reconnecting clients can pass event_id directly as last_event_id.
                raw_initial = event.model_dump_json()
                stream_id = client.xadd(
                    stream_key,
                    {"data": raw_initial},
                    maxlen=settings.ws_stream_maxlen,
                    approximate=True,
                )
                event.event_id = str(stream_id)
                client.expire(stream_key, settings.ws_stream_ttl_seconds)
                client.publish(channel_key, event.model_dump_json())
                return event.event_id
            except Exception as exc:
                logger.warning("ws.publish_failed transport=redis type=%s error=%s", event.type, exc)
                # Fall through to in-memory dispatch if running inside API process.

        with self._mem_lock:
            event.event_id = self._next_memory_id()
            stream = self._mem_streams.get(event.channel_id)
            if stream is None:
                stream = collections.deque(maxlen=settings.ws_stream_maxlen)
                self._mem_streams[event.channel_id] = stream
            stream.append(event)

        if self._loop is not None and not self._loop.is_closed() and self._manager is not None:
            try:
                self._loop.call_soon_threadsafe(self._schedule_dispatch, event)
            except RuntimeError:
                pass
        return event.event_id

    def replay_since(
        self,
        channel_id: str,
        last_event_id: str,
        *,
        limit: int = 100,
    ) -> tuple[list[RealtimeEvent], bool]:
        """Return (replayed_events, resync_required)."""
        parsed_cursor = _parse_stream_id(last_event_id)
        if parsed_cursor is None:
            return [], True

        if self._mode == "redis":
            try:
                client = self._get_sync_redis()
                stream_key = f"{STREAM_PREFIX}{channel_id}"
                oldest = client.xrange(stream_key, min="-", max="+", count=1)
                if not oldest:
                    return [], True
                oldest_id = _parse_stream_id(oldest[0][0])
                if oldest_id is None or parsed_cursor < oldest_id:
                    return [], True
                entries = client.xrange(stream_key, min=f"({last_event_id}", max="+", count=limit + 1)
                if len(entries) > limit:
                    return [], True
                events: list[RealtimeEvent] = []
                for entry_id, fields in entries:
                    raw = fields.get("data")
                    if not raw:
                        continue
                    try:
                        evt = RealtimeEvent.model_validate_json(raw)
                        evt.event_id = str(entry_id)
                        events.append(evt)
                    except Exception:
                        continue
                return events, False
            except Exception as exc:
                logger.warning("ws.replay_failed channel_id=%s error=%s", channel_id, exc)
                return [], True

        with self._mem_lock:
            stream = self._mem_streams.get(channel_id)
            if not stream:
                return [], True
            items = list(stream)

        oldest_id = _parse_stream_id(items[0].event_id)
        if oldest_id is None or parsed_cursor < oldest_id:
            return [], True
        after: list[RealtimeEvent] = []
        for evt in items:
            evt_parsed = _parse_stream_id(evt.event_id)
            if evt_parsed is not None and evt_parsed > parsed_cursor:
                after.append(evt)
        if len(after) > limit:
            return [], True
        return after, False

    def store_ticket_nonce(self, nonce: str, ttl_seconds: int) -> None:
        if self._should_use_redis():
            try:
                client = self._get_sync_redis()
                client.setex(f"{TICKET_PREFIX}{nonce}", ttl_seconds, "1")
                return
            except Exception as exc:
                logger.warning("ws.ticket_store_failed fallback=memory error=%s", exc)
        now = time.monotonic()
        with self._mem_lock:
            self._prune_nonces(now)
            self._mem_nonces[nonce] = now + ttl_seconds

    def consume_ticket_nonce(self, nonce: str) -> bool:
        if self._should_use_redis():
            try:
                client = self._get_sync_redis()
                val = client.getdel(f"{TICKET_PREFIX}{nonce}")
                return val is not None
            except Exception as exc:
                logger.warning("ws.ticket_consume_failed fallback=memory error=%s", exc)
        now = time.monotonic()
        with self._mem_lock:
            self._prune_nonces(now)
            expires_at = self._mem_nonces.pop(nonce, None)
            return expires_at is not None and expires_at >= now

    def _prune_nonces(self, now: float) -> None:
        expired = [k for k, exp in self._mem_nonces.items() if exp < now]
        for key in expired:
            self._mem_nonces.pop(key, None)

    def stats(self) -> dict[str, Any]:
        return {
            "bus_mode": self._mode,
            "subscriber_connected": self.subscriber_connected,
        }


event_bus = EventBus()


def publish_event(event: RealtimeEvent) -> str:
    return event_bus.publish(event)
