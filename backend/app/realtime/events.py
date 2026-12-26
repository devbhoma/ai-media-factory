from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel, Field

from app.core.time import iso, utcnow


class EventType:
    # System / control
    WS_CONNECTED = "ws.connected"
    WS_ERROR = "ws.error"
    PING = "ping"
    PONG = "pong"
    SUBSCRIBE = "subscribe"
    UNSUBSCRIBE = "unsubscribe"

    # Research
    RESEARCH_STARTED = "research.started"
    RESEARCH_COMPLETED = "research.completed"
    RESEARCH_FAILED = "research.failed"

    # Script generation & scripts
    SCRIPT_DRAFT_QUEUED = "script_draft.queued"
    SCRIPT_DRAFT_PROGRESS = "script_draft.progress"
    SCRIPT_DRAFT_COMPLETED = "script_draft.completed"
    SCRIPT_DRAFT_FAILED = "script_draft.failed"
    SCRIPT_STATUS_CHANGED = "script.status_changed"

    # Video rendering & episode lifecycle
    RENDER_QUEUED = "render.queued"
    RENDER_PROGRESS = "render.progress"
    RENDER_COMPLETED = "render.completed"
    RENDER_FAILED = "render.failed"
    EPISODE_STATE_CHANGED = "episode.state_changed"

    # YouTube upload & publishing
    PUBLISH_STARTED = "publish.started"
    PUBLISH_PROGRESS = "publish.progress"
    PUBLISH_COMPLETED = "publish.completed"
    PUBLISH_FAILED = "publish.failed"

    # Stories
    STORY_RUN_QUEUED = "story_run.queued"
    STORY_RUN_PROGRESS = "story_run.progress"
    STORY_RUN_COMPLETED = "story_run.completed"
    STORY_RUN_FAILED = "story_run.failed"
    STORY_CHANGED = "story.changed"

    # Content library
    CATEGORY_CHANGED = "category.changed"
    TOPIC_CHANGED = "topic.changed"

    # Automation
    AUTOMATION_STARTED = "automation.started"
    AUTOMATION_COMPLETED = "automation.completed"
    AUTOMATION_FAILED = "automation.failed"

    # Analytics
    ANALYTICS_COLLECTED = "analytics.collected"

    # Background work (administrators only; channel "*" = whatever channel their page is on)
    WORK_CHANGED = "work.changed"


class RealtimeEvent(BaseModel):
    v: int = 1
    event_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    type: str
    timestamp: str = Field(default_factory=lambda: iso(utcnow()) or "")
    channel_id: str
    entity_type: str
    entity_id: str
    payload: dict[str, Any] = Field(default_factory=dict)
    target_user_ids: list[str] | None = None

    def to_wire(self) -> dict[str, Any]:
        return {
            "v": self.v,
            "event_id": self.event_id,
            "type": self.type,
            "timestamp": self.timestamp,
            "channel_id": self.channel_id,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "payload": self.payload,
        }


def build_event(
    event_type: str,
    *,
    channel_id: str | uuid.UUID,
    entity_type: str,
    entity_id: str | uuid.UUID,
    payload: dict[str, Any],
    target_user_ids: list[str] | None = None,
    event_id: str | None = None,
) -> RealtimeEvent:
    kwargs: dict[str, Any] = {
        "type": event_type,
        "channel_id": str(channel_id),
        "entity_type": entity_type,
        "entity_id": str(entity_id),
        "payload": payload,
        "target_user_ids": target_user_ids,
    }
    if event_id:
        kwargs["event_id"] = event_id
    return RealtimeEvent(**kwargs)
