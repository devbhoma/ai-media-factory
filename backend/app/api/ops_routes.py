"""Operator endpoints: alerts, system status (workers, quota, storage) and manual maintenance."""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.deps import get_current_user, get_db
from app.core.errors import AppError
from app.modules.channels.service import current_channel
from app.modules.ops.alerts import alert_out, open_alerts, resolve_alert

router = APIRouter()


@router.get("/alerts")
def list_alerts(db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    return [alert_out(row) for row in open_alerts(db, channel.id)]


@router.post("/alerts/{alert_id}/resolve")
def dismiss_alert(alert_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    alert = resolve_alert(db, alert_id)
    if alert is None:
        raise AppError("Alert not found", 404)
    return alert_out(alert)


@router.get("/ops/status")
def ops_status(db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.core.storage_guard import storage_status
    from app.modules.ops.heartbeat import worker_status
    from app.modules.ops.quota import quota_status

    return {
        "workers": worker_status(),
        "youtube_quota": quota_status(db),
        "storage": storage_status().as_dict(),
    }


@router.get("/ai/models")
def ai_models(db=Depends(get_db), _user: str = Depends(get_current_user)):
    """Which model does each task, and what is installed on this Mac."""
    from app.core.config import get_settings
    from app.integrations.ai_tasks import CLOUD_ONLY, MODES, TASKS
    from app.integrations.ollama import installed_models
    from app.models import Workspace

    channel = current_channel(db)
    settings = get_settings()
    workspace = db.get(Workspace, channel.workspace_id)
    allowed = bool(workspace and workspace.uses_env_keys)
    models = installed_models(settings) if allowed and settings.local_llm_enabled else []
    routes = channel.ai_routes or {}
    return {
        "allowed": allowed, "running": bool(models), "model": settings.local_llm_model,
        "installed": any(row["name"] == settings.local_llm_model for row in models), "models": models,
        "modes": [{"id": key, "label": label} for key, label in MODES.items()],
        "tasks": [{"id": key, "label": label, "mode": routes.get(key, CLOUD_ONLY)} for key, label in TASKS.items()],
    }


@router.post("/ai/models/test")
def test_local_model(db=Depends(get_db), _user: str = Depends(get_current_user)):
    """One short Hindi line from the local model, with how long it took."""
    import time

    from app.integrations.llm import LLMError
    from app.integrations.ollama import OllamaLLM
    from app.models import Workspace

    channel = current_channel(db)
    workspace = db.get(Workspace, channel.workspace_id)
    if not (workspace and workspace.uses_env_keys):
        raise AppError("Local models are only available in the owner's workspace", 403)
    model = OllamaLLM()
    started = time.monotonic()
    try:
        reply = model.complete("You write one short, funny spoken Hindi line in Devanagari. Reply with the line only.",
                               "A boy explains to his mother why his homework is not done.")
    except LLMError as exc:
        raise AppError(exc.message, 409) from exc
    finally:
        model.close()
    return {"text": reply.text.strip()[:400], "seconds": round(time.monotonic() - started, 1), "model": reply.model}


@router.post("/ops/sweep")
def run_sweep(db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.modules.ops.sweeper import sweep_stuck_work

    return sweep_stuck_work(db)


# ---------------------------------------------------------------- inbox and release

class ReleaseBody(BaseModel):
    privacy: Literal["scheduled", "public", "unlisted", "private"] | None = None
    publish_at: datetime | None = None
    title: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=5000)
    tags: list[str] | None = None
    category_id: str | None = None
    # Publish a video that failed the automatic checks; the reason is kept on the episode.
    override_reason: str | None = Field(default=None, max_length=500)


class BulkReleaseBody(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=50)


class BulkTopicsBody(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    action: Literal["accept", "dismiss", "restore"]


@router.get("/drive/status")
def drive_status(db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.modules.ops.drive_backup import backup_status

    return backup_status(db, current_channel(db))


@router.get("/drive/oauth/start")
def drive_start(db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.modules.ops.drive_backup import drive_authorization_url

    return {"authorization_url": drive_authorization_url(str(current_channel(db).id))}


@router.post("/drive/backup")
def drive_backup_now(db=Depends(get_db), _user: str = Depends(get_current_user)):
    """Back this channel's published videos up now, then clear what is safe to clear."""
    from app.modules.ops.drive_backup import backup_channel_videos, backup_status, clear_local_videos

    channel = current_channel(db)
    result = backup_channel_videos(db, channel)
    result.update(clear_local_videos(db, channel.id))
    return {**result, "status": backup_status(db, channel)}


@router.get("/inbox")
def get_inbox(db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.modules.autopilot.inbox import build_inbox

    return build_inbox(db, current_channel(db))


@router.get("/autopilot/next-slot")
def get_next_slot(db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.core.time import iso
    from app.modules.autopilot.release import next_publish_slot

    return {"next_slot": iso(next_publish_slot(db, current_channel(db)))}


@router.post("/episodes/{episode_id}/release")
def post_release(episode_id: uuid.UUID, body: ReleaseBody | None = None, db=Depends(get_db), _user: str = Depends(get_current_user)):
    """Approve & schedule: QC-passed video → next free publish slot (or the given time/privacy)."""

    from app.api.serialize import job_out
    from app.modules.autopilot.release import release_episode

    body = body or ReleaseBody()
    job = release_episode(
        db, episode_id, privacy=body.privacy, publish_at=body.publish_at, title=body.title,
        description=body.description, tags=body.tags, category_id=body.category_id,
        override_reason=body.override_reason,
    )
    return job_out(job)


@router.post("/episodes/release-bulk")
def post_release_bulk(body: BulkReleaseBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    """Release several videos; each takes the next free slot in turn. A paused show's videos stay where they are."""

    from app.core.time import iso
    from app.models import Episode
    from app.modules.autopilot.release import release_episode, show_of

    results = []
    for episode_id in body.ids:
        try:
            episode = db.get(Episode, episode_id)
            show = show_of(db, episode) if episode is not None else None
            if show is not None and show.status != "active":
                raise AppError(f"The show {show.name} is paused; publish its videos one by one.", 409)
            job = release_episode(db, episode_id)
            results.append({"id": str(episode_id), "ok": True, "scheduled_for": iso(job.scheduled_for)})
        except AppError as exc:
            db.rollback()
            results.append({"id": str(episode_id), "ok": False, "error": exc.message})
    return {"results": results}


@router.post("/episodes/{episode_id}/send-back")
def post_send_back(episode_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    """Not good enough: reopen the script for edits; the video is re-rendered after the next approval."""

    from app.api.serialize import episodes_by_script, script_out
    from app.models import Episode
    from app.modules.script_generation.service import reopen_script

    episode = db.get(Episode, episode_id)
    if episode is None:
        raise AppError("Episode not found", 404)
    script = reopen_script(db, episode.script_id)
    return script_out(script, episodes_by_script(db, [script.id]).get(script.id))


@router.post("/episodes/{episode_id}/discard")
def post_discard(episode_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    """Throw away a video that is not on YouTube: its script and story close, so the topic can get a new story."""

    from app.api.serialize import episodes_by_script, script_out
    from app.models import Episode, Story
    from app.modules.script_generation.service import reject_script

    episode = db.get(Episode, episode_id)
    if episode is None:
        raise AppError("Episode not found", 404)
    script = reject_script(db, episode.script_id)
    story = db.get(Story, script.story_id) if script.story_id else None
    if story is not None and story.status in ("draft", "approved"):
        story.status = "rejected"
        db.commit()
    db.refresh(script)
    return script_out(script, episodes_by_script(db, [script.id]).get(script.id))


@router.post("/topics/bulk")
def post_topics_bulk(body: BulkTopicsBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.modules.content_planning.service import accept_topic, dismiss_topic, restore_topic

    handler = {"accept": accept_topic, "dismiss": dismiss_topic, "restore": restore_topic}[body.action]
    results = []
    for topic_id in body.ids:
        try:
            handler(db, topic_id)
            results.append({"id": str(topic_id), "ok": True})
        except AppError as exc:
            db.rollback()
            results.append({"id": str(topic_id), "ok": False, "error": exc.message})
    return {"action": body.action, "results": results}


@router.post("/topics/{topic_id}/restore")
def post_topic_restore(topic_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.api.serialize import topic_out
    from app.modules.content_planning.service import restore_topic

    return topic_out(restore_topic(db, topic_id))


@router.get("/schedule")
def get_schedule(days: int = 30, db=Depends(get_db), _user: str = Depends(get_current_user)):
    """Publishing calendar: booked uploads by slot, recent publishes, and the free slots ahead."""

    from datetime import timedelta

    from sqlalchemy import select

    from app.core.time import iso, utcnow
    from app.models import Episode, PublishingJob, Script
    from app.modules.autopilot.release import next_publish_slot
    from app.modules.content_config.service import channel_automation

    channel = current_channel(db)
    days = max(1, min(days, 90))
    now = utcnow()
    jobs = list(db.scalars(
        select(PublishingJob).where(
            PublishingJob.channel_id == channel.id,
            ((PublishingJob.scheduled_for >= now - timedelta(days=7)) & (PublishingJob.scheduled_for <= now + timedelta(days=days)))
            | ((PublishingJob.scheduled_for.is_(None)) & (PublishingJob.created_at >= now - timedelta(days=7))),
        ).order_by(PublishingJob.scheduled_for.asc().nulls_last())
    ).all())
    entries = []
    for job in jobs:
        episode = db.get(Episode, job.episode_id)
        script = db.get(Script, episode.script_id) if episode else None
        entries.append({
            "episode_id": str(job.episode_id), "title": script.title if script else None,
            "when": iso(job.scheduled_for or (episode.published_at if episode else None) or job.created_at),
            "scheduled": job.scheduled_for is not None, "status": job.status, "privacy": job.privacy,
            "youtube_video_id": job.youtube_video_id,
            "topic_id": str(episode.topic_id) if episode else None,
        })
    from app.modules.episodes.chain import attach_show

    attach_show(db, entries)
    free = []
    for skip in range(min(10, days * max(1, len(channel_automation(channel).publish_slots_ist)))):
        try:
            slot = next_publish_slot(db, channel, now, skip=skip)
        except AppError:
            break
        if slot > now + timedelta(days=days):
            break
        free.append(iso(slot))
    from app.modules.autopilot.release import ready_to_publish

    from app.modules.autopilot.show_schedule import empty_slots
    from app.modules.control_room.planner import by_itself

    alone = {str(topic_id) for topic_id in by_itself(db, channel)}
    return {"entries": entries, "free_slots": free, "slots_ist": channel_automation(channel).publish_slots_ist,
            "show_gaps": empty_slots(db, channel, min(days, 30), now), "ready": [row for row in ready_to_publish(db, channel) if row["topic_id"] not in alone]}


@router.get("/growth")
def get_growth(db=Depends(get_db), _user: str = Depends(get_current_user)):
    """Weekly growth report from stored data (no YouTube calls)."""

    from app.modules.analytics.growth import growth_report

    return growth_report(db, current_channel(db))


@router.post("/growth/refresh")
def post_growth_refresh(db=Depends(get_db), _user: str = Depends(get_current_user)):
    """Fetch today's subscribers and views from YouTube now, then return the report."""

    from app.modules.analytics.growth import growth_report, snapshot_channel

    channel = current_channel(db)
    try:
        snapshot_channel(db, channel)
    except AppError:
        raise
    except Exception as exc:
        raise AppError(f"Could not read the channel's totals from YouTube: {exc}", 502) from exc
    return growth_report(db, channel)


@router.post("/schedule/sync")
def post_schedule_sync(db=Depends(get_db), _user: str = Depends(get_current_user)):
    """Ask YouTube which uploads are public now (slot reached, or changed in YouTube Studio)."""

    from app.modules.publishing.status_sync import sync_publish_status

    try:
        return sync_publish_status(db, current_channel(db), only_scheduled=False)
    except AppError:
        raise
    except Exception as exc:
        raise AppError(f"Could not check YouTube: {exc}", 502) from exc
