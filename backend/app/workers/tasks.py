import logging

from app.core.config import get_settings

from sqlalchemy import select

from app.core.db import get_session, init_engine
from app.core.errors import AppError
from app.core.tenant import bind_channel_id, unbind
from app.models import Channel
from app.modules.analytics.service import collect_channel_analytics
from app.modules.automation.service import execute_run_by_id, scheduled_run_all
from app.modules.stories.service import execute_story_run
from app.modules.publishing.service import execute_publish_job
from app.modules.script_generation.jobs import execute_draft
from app.modules.trend_research.service import execute_snapshot, open_snapshot
from app.modules.video_rendering.service import execute_render
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="app.workers.tasks.research_snapshot")
def research_snapshot(snapshot_id: str) -> None:
    execute_snapshot(snapshot_id)


@celery_app.task(name="app.workers.tasks.research_all_channels")
def research_all_channels() -> None:
    init_engine()
    db = get_session()
    snapshot_ids: list[str] = []
    try:
        from app.modules.content_config.service import channel_automation

        # Only channels on autopilot get a morning refresh; others research when someone asks, with their own keys.
        channels = [channel for channel in db.scalars(select(Channel)).all() if channel_automation(channel).enabled]
        for channel in channels:
            snapshot = open_snapshot(db, channel.id)
            snapshot_ids.append(str(snapshot.id))
    finally:
        db.close()
    for snapshot_id in snapshot_ids:
        try:
            execute_snapshot(snapshot_id)
        except Exception:
            logger.exception("scheduled research failed for %s", snapshot_id)


_settings = get_settings()


@celery_app.task(
    name="app.workers.tasks.render_episode",
    soft_time_limit=_settings.render_task_time_limit_s,
    time_limit=_settings.render_task_time_limit_s + 120,
)
def render_episode(episode_id: str, started_at: str | None = None) -> None:
    execute_render(episode_id, started_at)


@celery_app.task(
    name="app.workers.tasks.draft_script",
    soft_time_limit=_settings.llm_task_time_limit_s,
    time_limit=_settings.llm_task_time_limit_s + 60,
)
def draft_script(run_id: str) -> None:
    execute_draft(run_id)


@celery_app.task(name="app.workers.tasks.publish_episode_task", soft_time_limit=3600, time_limit=3720)
def publish_episode_task(
    channel_id: str,
    episode_id: str,
    job_id: str,
    metadata: dict,
    privacy: str,
    publish_at_iso: str | None = None,
) -> None:
    execute_publish_job(channel_id, episode_id, job_id, metadata, privacy, publish_at_iso)


@celery_app.task(name="app.workers.tasks.collect_due_analytics")
def collect_due_analytics() -> None:
    init_engine()
    db = get_session()
    try:
        for channel_id in db.scalars(select(Channel.id)).all():
            try:
                bind_channel_id(db, channel_id)
                collect_channel_analytics(db)
            except Exception:
                logger.exception("scheduled analytics collection failed for channel %s", channel_id)
                db.rollback()
            finally:
                unbind(db)
    finally:
        db.close()


@celery_app.task(name="app.workers.tasks.retry_waiting_uploads_task")
def retry_waiting_uploads_task() -> None:
    from app.modules.publishing.upload_queue import retry_waiting_uploads

    init_engine()
    db = get_session()
    try:
        for channel_id in db.scalars(select(Channel.id)).all():
            try:
                channel = bind_channel_id(db, channel_id)
                if channel is not None:
                    started = retry_waiting_uploads(db, channel)
                    if started:
                        logger.info("Retried %d waiting uploads for channel %s", len(started), channel_id)
            except Exception:
                logger.exception("upload retry failed for channel %s", channel_id)
                db.rollback()
            finally:
                unbind(db)
    finally:
        db.close()


def _snapshot_once_a_day(db, channel) -> None:
    """Today's subscribers and views for the growth report; skipped once today's row is a few hours old."""
    from datetime import timedelta

    from app.core.time import as_utc, utcnow
    from app.models import ChannelStatsDaily, Episode
    from app.modules.analytics.growth import _today, snapshot_channel

    if not db.scalar(select(Episode.id).where(Episode.channel_id == channel.id, Episode.youtube_video_id.is_not(None)).limit(1)):
        return  # nothing on YouTube yet (or not connected)
    row = db.scalars(select(ChannelStatsDaily).where(
        ChannelStatsDaily.channel_id == channel.id, ChannelStatsDaily.day == _today())).first()
    if row is not None and as_utc(row.captured_at) > utcnow() - timedelta(hours=6):
        return
    try:
        snapshot_channel(db, channel)
    except Exception:
        logger.exception("channel snapshot failed for %s", channel.id)
        db.rollback()


@celery_app.task(name="app.workers.tasks.sync_publish_status_task")
def sync_publish_status_task() -> None:
    """Scheduled uploads that YouTube has made public (or the owner changed in Studio) show as such."""
    from app.modules.publishing.status_sync import sync_publish_status

    init_engine()
    db = get_session()
    try:
        for channel_id in db.scalars(select(Channel.id)).all():
            try:
                channel = bind_channel_id(db, channel_id)
                if channel is not None:
                    out = sync_publish_status(db, channel)
                    if out["changed"]:
                        logger.info("Publish status: %d videos changed for channel %s", out["changed"], channel_id)
                    _snapshot_once_a_day(db, channel)
            except Exception:
                logger.exception("publish status sync failed for channel %s", channel_id)
                db.rollback()
            finally:
                unbind(db)
    finally:
        db.close()


@celery_app.task(
    name="app.workers.tasks.generate_stories_task",
    soft_time_limit=_settings.llm_task_time_limit_s,
    time_limit=_settings.llm_task_time_limit_s + 60,
)
def generate_stories_task(run_id: str) -> None:
    execute_story_run(run_id)


@celery_app.task(name="app.workers.tasks.automation_run_task")
def automation_run_task(run_id: str) -> None:
    execute_run_by_id(run_id)


@celery_app.task(name="app.workers.tasks.run_content_automation")
def run_content_automation() -> None:
    scheduled_run_all()


@celery_app.task(name="app.workers.tasks.prune_render_storage")
def prune_render_storage() -> dict:
    from app.core.config import get_settings
    from app.core.storage_guard import storage_status
    from app.modules.video_rendering.cache import prune_storage

    settings = get_settings()
    status = storage_status(settings)
    if not status.ok and status.free_gb is None:
        logger.warning("Skipping storage cleanup: %s", status.message)
        return {"skipped": status.message}
    result = prune_storage(
        settings.storage_path,
        cache_max_age_days=settings.cache_max_age_days,
        work_max_age_hours=settings.work_dir_max_age_hours,
    )
    logger.info("Storage cleanup: %s", result)
    return result


@celery_app.task(name="app.workers.tasks.prune_ai_cache")
def prune_ai_cache() -> dict:
    from app.core.config import get_settings
    from app.modules.video_rendering.cache import OLLAMA_CACHE, prune_ollama_cache

    result = prune_ollama_cache(OLLAMA_CACHE, max_age_hours=get_settings().ollama_cache_max_age_hours)
    logger.info("Text AI cache cleanup: %s", result)
    return result


@celery_app.task(name="app.workers.tasks.heartbeat_default", expires=55)
def heartbeat_default() -> None:
    from app.modules.ops.heartbeat import beat

    beat("default")


@celery_app.task(name="app.workers.tasks.heartbeat_media", expires=55)
def heartbeat_media() -> None:
    from app.modules.ops.heartbeat import beat

    beat("media")


@celery_app.task(name="app.workers.tasks.sweep_stuck_work_task")
def sweep_stuck_work_task() -> dict:
    from app.modules.ops.sweeper import sweep_stuck_work

    init_engine()
    db = get_session()
    try:
        return sweep_stuck_work(db)
    finally:
        db.close()


@celery_app.task(name="app.workers.tasks.prune_published_assets_task")
def prune_published_assets_task() -> dict:
    from app.modules.ops.retention import prune_published_assets

    init_engine()
    db = get_session()
    try:
        return prune_published_assets(db)
    finally:
        db.close()


@celery_app.task(name="app.workers.tasks.drive_backup_task")
def drive_backup_task() -> dict:
    from app.modules.ops.drive_backup import backup_and_clear_all

    init_engine()
    db = get_session()
    try:
        return backup_and_clear_all(db)
    finally:
        db.close()


@celery_app.task(name="app.workers.tasks.keep_ideas_ready_task")
def keep_ideas_ready_task() -> dict:
    """A few unused ideas in every running show, written while the Mac is idle (see new_video/suggest.py)."""
    from app.modules.new_video.suggest import keep_ideas_ready

    init_engine()
    db = get_session()
    try:
        done = {}
        for channel_id in list(db.scalars(select(Channel.id))):
            channel = bind_channel_id(db, channel_id)
            if channel is None:
                continue
            try:
                done[str(channel_id)] = keep_ideas_ready(db, channel)
            except AppError as exc:
                db.rollback()
                done[str(channel_id)] = {"skipped": exc.message}
        return done
    finally:
        db.close()


@celery_app.task(name="app.workers.tasks.make_by_schedule_task")
def make_by_schedule_task() -> dict:
    """Start and continue the videos for the coming publish times (see control_room/planner.py)."""
    from app.modules.control_room.planner import fill

    init_engine()
    done = {}
    with get_session() as db:
        ids = list(db.scalars(select(Channel.id)))
    for channel_id in ids:
        with get_session() as db:
            channel = bind_channel_id(db, channel_id)
            if channel is not None:
                done[str(channel_id)] = fill(db, channel)
    return done


@celery_app.task(name="app.workers.tasks.post_to_social_task")
def post_to_social_task() -> dict:
    """Start the next Short for Facebook and Instagram (see publishing/social_auto.py)."""
    from app.modules.publishing.social_auto import fill

    init_engine()
    done = {}
    with get_session() as db:
        ids = list(db.scalars(select(Channel.id)))
    for channel_id in ids:
        with get_session() as db:
            channel = bind_channel_id(db, channel_id)
            if channel is not None:
                done[str(channel_id)] = fill(db, channel)
    return done


@celery_app.task(name="app.workers.tasks.backup_database_task")
def backup_database_task() -> dict:
    from app.modules.ops.backup import backup_database

    return backup_database()
