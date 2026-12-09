import logging
import uuid
from datetime import timedelta

import httpx
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.db import get_session
from app.core.errors import AppError
from app.core.time import utcnow
from app.models import Channel, Script, ScriptDraftRun
from app.modules.channels.service import current_channel
from app.modules.script_generation.service import assert_script_cap, draft_topic, generate_script

logger = logging.getLogger(__name__)
ACTIVE = ("queued", "running")
DRAFT_TIMEOUT = timedelta(minutes=5)


def _expire_stale(db, channel_id: uuid.UUID) -> None:
    now = utcnow()
    db.execute(
        update(ScriptDraftRun)
        .where(
            ScriptDraftRun.channel_id == channel_id,
            ScriptDraftRun.status.in_(ACTIVE),
            ScriptDraftRun.updated_at < now - DRAFT_TIMEOUT,
        )
        .values(
            status="failed", phase="failed", updated_at=now,
            error="This draft stopped reporting progress. Retry to start a fresh attempt.",
        )
    )
    db.commit()


def _active_run(db, channel_id: uuid.UUID, topic_id: uuid.UUID) -> ScriptDraftRun | None:
    return db.scalars(select(ScriptDraftRun).where(
        ScriptDraftRun.channel_id == channel_id,
        ScriptDraftRun.topic_id == topic_id,
        ScriptDraftRun.status.in_(ACTIVE),
    )).first()


def queue_draft(
    db,
    topic_id: uuid.UUID,
    *,
    video_type: str | None = None,
    render_config: dict | None = None,
) -> tuple[ScriptDraftRun, bool]:
    channel_id = current_channel(db).id
    _expire_stale(db, channel_id)
    channel = db.get(Channel, channel_id, with_for_update=True, populate_existing=True)
    existing = _active_run(db, channel_id, topic_id)
    if existing:
        return existing, False
    draft_topic(db, channel.id, topic_id)
    assert_script_cap(db, channel, reserve_pending=True)
    run = ScriptDraftRun(
        channel_id=channel.id,
        topic_id=topic_id,
        video_type=video_type,
        render_config=render_config,
    )
    db.add(run)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = _active_run(db, channel_id, topic_id)
        if existing:
            return existing, False
        raise
    return run, True


def start_draft(
    db,
    topic_id: uuid.UUID,
    background,
    *,
    video_type: str | None = None,
    render_config: dict | None = None,
) -> ScriptDraftRun:
    run, created = queue_draft(db, topic_id, video_type=video_type, render_config=render_config)
    if created:
        worker = execute_draft if get_settings().run_jobs_inline else _submit_draft
        background.add_task(worker, str(run.id))
    return run


def _submit_draft(run_id: str) -> None:
    from app.workers.tasks import draft_script

    try:
        draft_script.delay(run_id)
    except Exception as exc:
        logger.warning("Could not enqueue draft %s: %s", run_id, type(exc).__name__)
        with get_session() as db:
            _fail_draft(db, uuid.UUID(run_id), "queued", "The background queue is unavailable. Retry when it is running.")


def latest_drafts(db, limit: int) -> list[ScriptDraftRun]:
    channel = current_channel(db)
    _expire_stale(db, channel.id)
    ranked = (
        select(
            ScriptDraftRun.id,
            func.row_number().over(
                partition_by=ScriptDraftRun.topic_id,
                order_by=(ScriptDraftRun.created_at.desc(), ScriptDraftRun.id.desc()),
            ).label("position"),
        )
        .where(ScriptDraftRun.channel_id == channel.id)
        .subquery()
    )
    return list(db.scalars(
        select(ScriptDraftRun)
        .join(ranked, ranked.c.id == ScriptDraftRun.id)
        .outerjoin(Script, Script.id == ScriptDraftRun.script_id)
        .where(
            ranked.c.position == 1,
            or_(ScriptDraftRun.status != "completed", Script.status.in_(("draft", "approved"))),
        )
        .order_by(ScriptDraftRun.status.in_(ACTIVE).desc(), ScriptDraftRun.updated_at.desc())
        .limit(limit)
    ))


def run_draft(db, run_id: uuid.UUID, llm="auto"):
    now = utcnow()
    claimed = db.execute(
        update(ScriptDraftRun)
        .where(
            ScriptDraftRun.id == run_id,
            ScriptDraftRun.status == "queued",
            ScriptDraftRun.updated_at >= now - DRAFT_TIMEOUT,
        )
        .values(status="running", phase="preparing", updated_at=now)
    )
    db.commit()
    if claimed.rowcount != 1:
        return None
    run = db.get(ScriptDraftRun, run_id)
    try:
        return generate_script(
            db,
            run.topic_id,
            llm=llm,
            draft_run_id=run_id,
            video_type=getattr(run, "video_type", None),
            render_config=getattr(run, "render_config", None),
        )
    except AppError as exc:
        _fail_draft(db, run_id, "running", exc.message)
        raise
    except httpx.TimeoutException as exc:
        message = "The writing model timed out. Retry to draft the script."
        _fail_draft(db, run_id, "running", message)
        raise AppError(message, 504) from exc
    except Exception as exc:
        logger.warning("Script draft %s failed: %s", run_id, type(exc).__name__)
        message = "Could not finish this draft. Check the configured writing model, then retry."
        _fail_draft(db, run_id, "running", message)
        raise AppError(message, 502) from exc


def _fail_draft(db, run_id: uuid.UUID, from_status: str, message: str) -> None:
    db.rollback()
    db.execute(
        update(ScriptDraftRun)
        .where(ScriptDraftRun.id == run_id, ScriptDraftRun.status == from_status)
        .values(status="failed", phase="failed", error=message, updated_at=utcnow())
    )
    db.commit()


def execute_draft(run_id: str) -> None:
    with get_session() as db:
        try:
            run_draft(db, uuid.UUID(run_id))
        except AppError:
            # The failure is saved for polling clients.
            return
