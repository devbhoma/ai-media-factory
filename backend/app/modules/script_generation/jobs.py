import logging
import uuid
from datetime import timedelta

import httpx
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError

from app.api.serialize import draft_run_out
from app.core.tenant import bind_channel_id
from app.core.db import get_session
from app.core.errors import AppError
from app.core.time import utcnow
from app.models import Channel, Script, ScriptDraftRun, Series, TopicIdea
from app.modules.channels.service import current_channel
from app.modules.script_generation.service import assert_script_cap, draft_target, generate_script
from app.realtime import EventType, build_event, publish_event

logger = logging.getLogger(__name__)
ACTIVE = ("queued", "running")
REWRITE = "rewrite_of"
# Longer than the worst-case LLM path (two full calls, each with retries and ~90s timeouts).
DRAFT_TIMEOUT = timedelta(minutes=15)


def _emit_draft_event(event_type: str, run: ScriptDraftRun | None) -> None:
    if run is None:
        return
    publish_event(
        build_event(
            event_type,
            channel_id=run.channel_id,
            entity_type="script_draft",
            entity_id=run.id,
            payload=draft_run_out(run),
        )
    )


def _expire_stale(db, channel_id: uuid.UUID) -> None:
    now = utcnow()
    stale_ids = list(
        db.scalars(
            select(ScriptDraftRun.id).where(
                ScriptDraftRun.channel_id == channel_id,
                ScriptDraftRun.status.in_(ACTIVE),
                ScriptDraftRun.updated_at < now - DRAFT_TIMEOUT,
            )
        ).all()
    )
    from app.modules.work.queue import open_refs

    if stale_ids:  # waiting its turn, or paused, is not stuck
        queued = open_refs(db, "script")
        stale_ids = [run_id for run_id in stale_ids if str(run_id) not in queued]
    if not stale_ids:
        return
    db.execute(
        update(ScriptDraftRun)
        .where(
            ScriptDraftRun.id.in_(stale_ids),
            ScriptDraftRun.status.in_(ACTIVE),
        )
        .values(
            status="failed", phase="failed", updated_at=now,
            error="This draft stopped reporting progress. Retry to start a fresh attempt.",
        )
        .execution_options(synchronize_session=False)
    )
    db.commit()
    db.expire_all()
    for stale_id in stale_ids:
        run = db.get(ScriptDraftRun, stale_id)
        if run is not None and run.status == "failed":
            _emit_draft_event(EventType.SCRIPT_DRAFT_FAILED, run)


def scope_key(topic_id: uuid.UUID, story_id: uuid.UUID | None) -> str:
    return f"story:{story_id}" if story_id else f"topic:{topic_id}"


def _active_run(db, channel_id: uuid.UUID, topic_id: uuid.UUID, story_id: uuid.UUID | None = None) -> ScriptDraftRun | None:
    statement = select(ScriptDraftRun).where(
        ScriptDraftRun.channel_id == channel_id,
        ScriptDraftRun.topic_id == topic_id,
        ScriptDraftRun.status.in_(ACTIVE),
    )
    if story_id is not None:
        statement = statement.where(ScriptDraftRun.story_id == story_id)
    else:
        statement = statement.where(ScriptDraftRun.story_id.is_(None))
    return db.scalars(statement).first()


def queue_draft(
    db,
    topic_id: uuid.UUID,
    *,
    video_type: str | None = None,
    render_config: dict | None = None,
    story_id: uuid.UUID | None = None,
    replaces: uuid.UUID | None = None,
    guidance: str = "",
    auto: bool = False,
) -> tuple[ScriptDraftRun, bool]:
    channel_id = current_channel(db).id
    _expire_stale(db, channel_id)
    channel = db.get(Channel, channel_id, with_for_update=True, populate_existing=True)
    existing = _active_run(db, channel_id, topic_id, story_id)
    if existing:
        return existing, False
    draft_target(db, channel.id, topic_id, story_id, replaces=replaces)
    if replaces is not None:  # kept with the run's options; run_draft takes it out again
        render_config = {**(render_config or {}), REWRITE: {"script_id": str(replaces), "guidance": guidance[:600 if auto else 300], "auto": auto}}
    assert_script_cap(db, channel, reserve_pending=True)
    run = ScriptDraftRun(
        channel_id=channel.id,
        topic_id=topic_id,
        story_id=story_id,
        scope_key=scope_key(topic_id, story_id),
        video_type=video_type,
        render_config=render_config,
    )
    db.add(run)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = _active_run(db, channel_id, topic_id, story_id)
        if existing:
            return existing, False
        raise
    _emit_draft_event(EventType.SCRIPT_DRAFT_QUEUED, run)
    return run, True


def rewrite_script(db, script_id: uuid.UUID, background, guidance: str = "") -> ScriptDraftRun:
    """Write a draft script again from the same story. The old one stays until the new one is saved."""
    from app.models import Episode
    from app.modules.new_video.suggest import not_from_form

    channel = current_channel(db)
    script = db.get(Script, script_id)
    if script is None or script.channel_id != channel.id:
        raise AppError("Script not found", 404)
    if script.status != "draft":
        raise AppError("Return the script to draft first, then write it again", 409)
    topic = db.get(TopicIdea, script.topic_id)
    episode = db.scalars(select(Episode).where(Episode.script_id == script.id)).first()
    series = db.get(Series, topic.series_id) if topic is not None and topic.series_id else None
    if script.story_id is None or not_from_form(series) or (episode is not None and episode.format != "short"):
        raise AppError("This script can't be written again by the app. Edit its lines instead.", 409)
    run, created = queue_draft(db, script.topic_id, story_id=script.story_id, replaces=script.id, guidance=guidance)
    if created:
        submit_draft(db, run, background)
    return run


def start_draft(
    db,
    topic_id: uuid.UUID,
    background,
    *,
    video_type: str | None = None,
    render_config: dict | None = None,
    story_id: uuid.UUID | None = None,
) -> ScriptDraftRun:
    run, created = queue_draft(db, topic_id, video_type=video_type, render_config=render_config, story_id=story_id)
    if created:
        submit_draft(db, run, background)
    return run


def submit_draft(db, run: ScriptDraftRun, background=None, by: str = "you") -> None:
    from app.modules.work.queue import submit

    run_id = str(run.id)
    submit(db, "script", run_id, {"link": f"/stories/{run.story_id}" if run.story_id else f"/topics/{run.topic_id}"},
           background=background, by=by, celery=lambda: _submit_draft(run_id))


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
                partition_by=(ScriptDraftRun.topic_id, ScriptDraftRun.story_id),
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
        .execution_options(synchronize_session=False)
    )
    db.commit()
    if claimed.rowcount != 1:
        return None
    run = db.get(ScriptDraftRun, run_id, populate_existing=True)
    bind_channel_id(db, run.channel_id)
    _emit_draft_event(EventType.SCRIPT_DRAFT_PROGRESS, run)
    options = dict(run.render_config or {})
    rewrite = options.pop(REWRITE, None) or {}
    try:
        script = generate_script(
            db,
            run.topic_id,
            llm=llm,
            draft_run_id=run_id,
            video_type=getattr(run, "video_type", None),
            render_config=options or None,
            story_id=run.story_id,
            replaces=uuid.UUID(rewrite["script_id"]) if rewrite else None,
            guidance=rewrite.get("guidance") or "",
            auto_rewrite=bool(rewrite.get("auto")),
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
    if rewrite and not rewrite.get("auto"):
        return script  # the owner is working on the script: it waits for them
    try:  # "+ New video" may go straight on to the render
        from app.modules.new_video.service import after_script

        after_script(db, script)
    except Exception:
        db.rollback()
        logger.exception("New video: could not continue after draft %s", run_id)
    return script


def _fail_draft(db, run_id: uuid.UUID, from_status: str, message: str) -> None:
    db.rollback()
    changed = db.execute(
        update(ScriptDraftRun)
        .where(ScriptDraftRun.id == run_id, ScriptDraftRun.status == from_status)
        .values(status="failed", phase="failed", error=message, updated_at=utcnow())
        .execution_options(synchronize_session=False)
    )
    db.commit()
    if changed.rowcount == 1:
        _emit_draft_event(EventType.SCRIPT_DRAFT_FAILED, db.get(ScriptDraftRun, run_id, populate_existing=True))


def execute_draft(run_id: str) -> None:
    with get_session() as db:
        try:
            run_draft(db, uuid.UUID(run_id))
        except AppError:
            # The failure is saved for polling clients.
            return
