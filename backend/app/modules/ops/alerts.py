"""Operator alerts: problems the system cannot fix on its own (expired login, quota, budget, stuck work)."""

import logging
import uuid

from sqlalchemy import select

from app.core.time import iso, utcnow
from app.models import SystemAlert

logger = logging.getLogger(__name__)

# Known kinds, so the UI can attach the right fix-it action.
YOUTUBE_AUTH = "youtube_auth"
META_AUTH = "meta_auth"
SOCIAL_AUTO = "social_auto"
YOUTUBE_QUOTA = "youtube_quota"
BUDGET = "budget"
STUCK_WORK = "stuck_work"
STORAGE = "storage"
WORKER_DOWN = "worker_down"
AUTOMATION_FAILED = "automation_failed"
PUBLISH_FAILED = "publish_failed"
ANALYTICS_SETUP = "analytics_setup"
IMAGE_QUOTA = "image_quota"
AUDIENCE = "audience"


def raise_alert(
    db,
    *,
    kind: str,
    message: str,
    channel_id: uuid.UUID | None = None,
    severity: str = "warning",
    detail: dict | None = None,
    commit: bool = True,
) -> SystemAlert:
    """Open an alert, or refresh the open one of the same kind for this channel."""

    alert = db.scalars(
        select(SystemAlert).where(
            SystemAlert.kind == kind,
            SystemAlert.channel_id == channel_id if channel_id else SystemAlert.channel_id.is_(None),
            SystemAlert.resolved_at.is_(None),
        )
    ).first()
    if alert is None:
        alert = SystemAlert(channel_id=channel_id, kind=kind)
        db.add(alert)
    alert.severity = severity
    alert.message = message
    alert.detail = detail
    alert.updated_at = utcnow()
    if commit:
        db.commit()
    return alert


def resolve_alerts(db, *, kind: str, channel_id: uuid.UUID | None = None, commit: bool = True) -> int:
    rows = list(
        db.scalars(
            select(SystemAlert).where(
                SystemAlert.kind == kind,
                SystemAlert.channel_id == channel_id if channel_id else SystemAlert.channel_id.is_(None),
                SystemAlert.resolved_at.is_(None),
            )
        ).all()
    )
    now = utcnow()
    for row in rows:
        row.resolved_at = now
    if rows and commit:
        db.commit()
    return len(rows)


def resolve_alert(db, alert_id: uuid.UUID) -> SystemAlert | None:
    alert = db.get(SystemAlert, alert_id)
    if alert is not None and alert.resolved_at is None:
        alert.resolved_at = utcnow()
        db.commit()
    return alert


def open_alerts(db, channel_id: uuid.UUID | None) -> list[SystemAlert]:
    query = select(SystemAlert).where(SystemAlert.resolved_at.is_(None))
    if channel_id is not None:
        query = query.where((SystemAlert.channel_id == channel_id) | SystemAlert.channel_id.is_(None))
    return list(db.scalars(query.order_by(SystemAlert.updated_at.desc())).all())


def alert_out(alert: SystemAlert) -> dict:
    return {
        "id": str(alert.id),
        "kind": alert.kind,
        "severity": alert.severity,
        "message": alert.message,
        "detail": alert.detail or {},
        "created_at": iso(alert.created_at),
        "updated_at": iso(alert.updated_at),
        "resolved_at": iso(alert.resolved_at),
    }


def safe_raise_alert(db, **kwargs) -> None:
    """Raise an alert from an error path without masking the original failure."""

    try:
        raise_alert(db, **kwargs)
    except Exception:
        logger.exception("Could not record alert %s", kwargs.get("kind"))
        try:
            db.rollback()
        except Exception:
            pass
