import logging

from sqlalchemy import select

from app.core.db import get_session, init_engine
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
        channels = db.scalars(select(Channel)).all()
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


@celery_app.task(name="app.workers.tasks.render_episode")
def render_episode(episode_id: str, started_at: str | None = None) -> None:
    execute_render(episode_id, started_at)


@celery_app.task(name="app.workers.tasks.draft_script")
def draft_script(run_id: str) -> None:
    execute_draft(run_id)


@celery_app.task(name="app.workers.tasks.publish_episode_task")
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
        collect_channel_analytics(db)
    except Exception:
        logger.exception("scheduled analytics collection failed")
        db.rollback()
    finally:
        db.close()


@celery_app.task(name="app.workers.tasks.generate_stories_task")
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
