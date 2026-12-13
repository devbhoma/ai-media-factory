from __future__ import annotations

import asyncio
import collections
import json
import logging
import time

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.config import get_settings
from app.core.db import get_session
from app.core.security import issue_ws_ticket, read_ws_ticket
from app.core.tenant import bind_workspace
from app.core.time import iso, utcnow
from app.modules.channels.service import current_channel
from app.modules.identity.service import user_for_token, workspace_of
from app.realtime.bus import event_bus
from app.realtime.events import EventType
from app.realtime.manager import connection_manager

logger = logging.getLogger(__name__)

realtime_router = APIRouter()

INBOUND_RATE_WINDOW_SECONDS = 10.0
INBOUND_RATE_MAX_MESSAGES = 30


def _origin_allowed(origin: str | None) -> bool:
    if not origin:
        return True
    settings = get_settings()
    allowed = set(settings.cors_origin_list)
    if settings.app_env == "test":
        allowed.update({"http://testserver", "https://testserver"})
    return origin in allowed


@realtime_router.post("/auth/ws-ticket")
def create_ws_ticket(
    user: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    channel = current_channel(db)
    ttl = settings.ws_ticket_ttl_seconds
    ticket, nonce = issue_ws_ticket(user, str(channel.id), settings.auth_secret, ttl_seconds=ttl)
    event_bus.store_ticket_nonce(nonce, ttl + 5)
    return {"ticket": ticket, "expires_in": ttl}


def _authenticate_websocket(websocket: WebSocket) -> tuple[str, str] | None:
    settings = get_settings()
    ticket = websocket.query_params.get("ticket")
    if ticket:
        parsed = read_ws_ticket(ticket, settings.auth_secret)
        if not parsed:
            return None
        if not event_bus.consume_ticket_nonce(parsed["nonce"]):
            return None
        return parsed["subject"], parsed["channel_id"]

    cookie_token = websocket.cookies.get("mf_session")
    if cookie_token:
        db = get_session()
        try:
            user = user_for_token(db, cookie_token)
            if user is not None:
                bind_workspace(db, workspace_of(db, user).id)
                return str(user.id), str(current_channel(db).id)
        finally:
            db.close()
    return None


@realtime_router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    settings = get_settings()
    origin = websocket.headers.get("origin")
    if not _origin_allowed(origin):
        logger.warning("ws.auth_rejected reason=forbidden_origin origin=%s", origin)
        await websocket.close(code=4403)
        return

    identity = _authenticate_websocket(websocket)
    if identity is None:
        logger.warning("ws.auth_rejected reason=invalid_credentials")
        await websocket.accept()
        await websocket.close(code=4401, reason="Unauthorized")
        return

    user_id, channel_id = identity
    await websocket.accept()

    conn = await connection_manager.register(
        websocket,
        user_id=user_id,
        channel_id=channel_id,
        max_per_user=settings.ws_max_connections_per_user,
    )
    if conn is None:
        await websocket.close(code=4429, reason="Too many connections")
        return

    close_code: int | None = None
    try:
        last_event_id = websocket.query_params.get("last_event_id")
        replayed = []
        resync_required = False
        if last_event_id:
            replayed, resync_required = event_bus.replay_since(channel_id, last_event_id)

        connection_manager.enqueue(
            conn,
            {
                "v": 1,
                "type": EventType.WS_CONNECTED,
                "timestamp": iso(utcnow()),
                "payload": {
                    "connection_id": conn.connection_id,
                    "user_id": user_id,
                    "channel_id": channel_id,
                    "server_time": iso(utcnow()),
                    "replayed_count": len(replayed),
                    "resync_required": resync_required,
                },
            },
        )
        for evt in replayed:
            if evt.target_user_ids is None or user_id in evt.target_user_ids:
                connection_manager.enqueue(conn, evt.to_wire())

        inbound_timestamps: collections.deque[float] = collections.deque()

        while True:
            try:
                raw = await asyncio.wait_for(
                    websocket.receive_text(),
                    timeout=settings.ws_heartbeat_timeout_seconds,
                )
            except asyncio.TimeoutError:
                close_code = 4408
                await websocket.close(code=4408, reason="Heartbeat timeout")
                break

            if len(raw.encode("utf-8")) > settings.ws_max_inbound_bytes:
                close_code = 1009
                await websocket.close(code=1009, reason="Message too large")
                break

            now = time.monotonic()
            while inbound_timestamps and now - inbound_timestamps[0] > INBOUND_RATE_WINDOW_SECONDS:
                inbound_timestamps.popleft()
            inbound_timestamps.append(now)
            if len(inbound_timestamps) > INBOUND_RATE_MAX_MESSAGES:
                close_code = 4429
                await websocket.close(code=4429, reason="Rate limit exceeded")
                break

            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                connection_manager.enqueue(
                    conn,
                    {
                        "v": 1,
                        "type": EventType.WS_ERROR,
                        "timestamp": iso(utcnow()),
                        "payload": {"detail": "Invalid JSON message"},
                    },
                )
                continue

            if not isinstance(msg, dict):
                continue

            msg_type = msg.get("type")
            if msg_type == EventType.PING:
                connection_manager.enqueue(
                    conn,
                    {
                        "v": 1,
                        "type": EventType.PONG,
                        "timestamp": iso(utcnow()),
                        "payload": {"ts": msg.get("ts") or iso(utcnow())},
                    },
                )
            elif msg_type == EventType.SUBSCRIBE:
                topics = msg.get("topics")
                if isinstance(topics, list) and all(isinstance(t, str) for t in topics):
                    if conn.topics is None:
                        conn.topics = set(topics)
                    else:
                        conn.topics.update(topics)
            elif msg_type == EventType.UNSUBSCRIBE:
                topics = msg.get("topics")
                if isinstance(topics, list) and conn.topics is not None:
                    for topic in topics:
                        if isinstance(topic, str):
                            conn.topics.discard(topic)
    except WebSocketDisconnect as exc:
        close_code = exc.code
    except Exception:
        logger.exception("ws.connection_error connection_id=%s", conn.connection_id)
    finally:
        await connection_manager.unregister(conn, close_code=close_code)
