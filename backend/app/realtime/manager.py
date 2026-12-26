from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

from app.realtime.events import RealtimeEvent

logger = logging.getLogger(__name__)

OUTBOUND_QUEUE_SIZE = 128


@dataclass(eq=False)
class ClientConnection:
    connection_id: str
    websocket: WebSocket
    user_id: str
    channel_id: str
    queue: asyncio.Queue[dict[str, Any] | None] = field(
        default_factory=lambda: asyncio.Queue(maxsize=OUTBOUND_QUEUE_SIZE)
    )
    topics: set[str] | None = None
    connected_at: float = field(default_factory=time.monotonic)
    writer_task: asyncio.Task | None = None
    closed: bool = False

    def matches_topic(self, event_type: str) -> bool:
        if self.topics is None:
            return True
        if "*" in self.topics or event_type in self.topics:
            return True
        prefix = event_type.split(".", 1)[0]
        return prefix in self.topics or f"{prefix}.*" in self.topics


class ConnectionManager:
    def __init__(self) -> None:
        self._by_id: dict[str, ClientConnection] = {}
        self._by_user: dict[str, set[ClientConnection]] = {}
        self._by_channel: dict[str, set[ClientConnection]] = {}
        self._lock = asyncio.Lock()
        self.dropped_messages: int = 0

    async def register(
        self,
        websocket: WebSocket,
        *,
        user_id: str,
        channel_id: str,
        max_per_user: int = 10,
    ) -> ClientConnection | None:
        async with self._lock:
            existing = self._by_user.get(user_id, set())
            if len(existing) >= max_per_user:
                logger.warning(
                    "ws.connection_limit user_id=%s active=%s limit=%s",
                    user_id,
                    len(existing),
                    max_per_user,
                )
                return None
            conn = ClientConnection(
                connection_id=uuid.uuid4().hex[:12],
                websocket=websocket,
                user_id=user_id,
                channel_id=channel_id,
            )
            self._by_id[conn.connection_id] = conn
            self._by_user.setdefault(user_id, set()).add(conn)
            self._by_channel.setdefault(channel_id, set()).add(conn)
            conn.writer_task = asyncio.create_task(
                self._writer_loop(conn),
                name=f"ws-writer-{conn.connection_id}",
            )
            logger.info(
                "ws.connected connection_id=%s user_id=%s channel_id=%s active=%s",
                conn.connection_id,
                user_id,
                channel_id,
                len(self._by_id),
            )
            return conn

    async def unregister(self, conn: ClientConnection, *, close_code: int | None = None) -> None:
        async with self._lock:
            removed = self._by_id.pop(conn.connection_id, None)
            if removed is None:
                return
            conn.closed = True
            user_set = self._by_user.get(conn.user_id)
            if user_set is not None:
                user_set.discard(conn)
                if not user_set:
                    self._by_user.pop(conn.user_id, None)
            channel_set = self._by_channel.get(conn.channel_id)
            if channel_set is not None:
                channel_set.discard(conn)
                if not channel_set:
                    self._by_channel.pop(conn.channel_id, None)

        # Signal writer task to terminate cleanly
        try:
            conn.queue.put_nowait(None)
        except asyncio.QueueFull:
            pass
        if conn.writer_task and not conn.writer_task.done() and conn.writer_task is not asyncio.current_task():
            conn.writer_task.cancel()
            try:
                await conn.writer_task
            except (asyncio.CancelledError, Exception):
                pass

        duration = round(time.monotonic() - conn.connected_at, 2)
        logger.info(
            "ws.disconnected connection_id=%s user_id=%s code=%s duration_s=%s active=%s",
            conn.connection_id,
            conn.user_id,
            close_code,
            duration,
            len(self._by_id),
        )

    async def _writer_loop(self, conn: ClientConnection) -> None:
        try:
            while not conn.closed:
                message = await conn.queue.get()
                if message is None:
                    break
                await conn.websocket.send_json(message)
        except asyncio.CancelledError:
            return
        except Exception:
            conn.closed = True

    def enqueue(self, conn: ClientConnection, message: dict[str, Any]) -> bool:
        if conn.closed:
            return False
        try:
            conn.queue.put_nowait(message)
            return True
        except asyncio.QueueFull:
            self.dropped_messages += 1
            logger.warning(
                "ws.slow_consumer_dropped connection_id=%s user_id=%s dropped=%s",
                conn.connection_id,
                conn.user_id,
                self.dropped_messages,
            )
            conn.closed = True
            try:
                asyncio.create_task(
                    conn.websocket.close(code=1011, reason="Slow consumer"),
                    name=f"ws-close-slow-{conn.connection_id}",
                )
            except RuntimeError:
                pass
            return False

    async def dispatch(self, event: RealtimeEvent) -> int:
        if event.channel_id == "*":  # by user, whatever channel they look at; never without naming the users
            targets = [conn for user_id in event.target_user_ids or () for conn in self._by_user.get(user_id, ())]
        else:
            targets = list(self._by_channel.get(event.channel_id, ()))
        if not targets:
            return 0
        wire = event.to_wire()
        allowed_users = set(event.target_user_ids) if event.target_user_ids is not None else None
        sent = 0
        for conn in targets:
            if allowed_users is not None and conn.user_id not in allowed_users:
                continue
            if not conn.matches_topic(event.type):
                continue
            if self.enqueue(conn, wire):
                sent += 1
        return sent

    async def close_all(self, code: int = 1001, reason: str = "Server shutting down") -> None:
        connections = list(self._by_id.values())
        for conn in connections:
            try:
                await conn.websocket.close(code=code, reason=reason)
            except Exception:
                pass
            await self.unregister(conn, close_code=code)

    def stats(self) -> dict[str, int]:
        return {
            "active_connections": len(self._by_id),
            "active_users": len(self._by_user),
            "dropped_messages": self.dropped_messages,
        }


connection_manager = ConnectionManager()
