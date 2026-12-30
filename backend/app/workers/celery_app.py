from celery import Celery
from celery.schedules import crontab

from app.core.config import get_settings

settings = get_settings()
celery_app = Celery(
    "media_factory",
    broker=settings.redis_url,
    backend=settings.redis_url,
)
celery_app.conf.update(
    timezone="Asia/Kolkata",
    enable_utc=True,
    task_track_started=True,
    imports=["app.workers.tasks"],
    # One long job at a time per worker process; renders/uploads get their own queue so a
    # 20-minute render never blocks research, scripts or the sweeper.
    worker_prefetch_multiplier=1,
    task_default_queue="default",
    task_routes={
        "app.workers.tasks.render_episode": {"queue": "media"},
        "app.workers.tasks.publish_episode_task": {"queue": "media"},
        "app.workers.tasks.heartbeat_media": {"queue": "media"},
    },
    broker_transport_options={"visibility_timeout": 4 * 3600},
    beat_schedule={
        "heartbeat-default": {
            "task": "app.workers.tasks.heartbeat_default",
            "schedule": 60.0,
        },
        "heartbeat-media": {
            "task": "app.workers.tasks.heartbeat_media",
            "schedule": 60.0,
            "options": {"queue": "media", "expires": 55},
        },
        "sweep-stuck-work": {
            "task": "app.workers.tasks.sweep_stuck_work_task",
            "schedule": crontab(minute="*/5"),
        },
        "published-asset-retention": {
            "task": "app.workers.tasks.prune_published_assets_task",
            "schedule": crontab(hour=3, minute=45),
        },
        "daily-research": {
            "task": "app.workers.tasks.research_all_channels",
            "schedule": crontab(hour=6, minute=0),
        },
        "content-automation": {
            "task": "app.workers.tasks.run_content_automation",
            "schedule": crontab(minute=15),
        },
        "drive-backup": {
            "task": "app.workers.tasks.drive_backup_task",
            "schedule": crontab(hour=3, minute=10),
            "options": {"queue": "media"},
        },
        "storage-cleanup": {
            "task": "app.workers.tasks.prune_render_storage",
            "schedule": crontab(hour=3, minute=30),
        },
        "ai-cache-cleanup": {
            "task": "app.workers.tasks.prune_ai_cache",
            "schedule": crontab(hour="*/2", minute=25),
        },
        "database-backup": {
            "task": "app.workers.tasks.backup_database_task",
            "schedule": crontab(hour=2, minute=50),
        },
        "retry-waiting-uploads": {
            "task": "app.workers.tasks.retry_waiting_uploads_task",
            "schedule": crontab(minute=40),
        },
        "sync-publish-status": {
            "task": "app.workers.tasks.sync_publish_status_task",
            "schedule": crontab(minute=50),
        },
        "make-by-schedule": {
            "task": "app.workers.tasks.make_by_schedule_task",
            "schedule": crontab(minute="2-59/5"),
        },
        "post-to-social": {
            "task": "app.workers.tasks.post_to_social_task",
            "schedule": crontab(minute="4-59/10"),
        },
        "keep-ideas-ready": {
            "task": "app.workers.tasks.keep_ideas_ready_task",
            "schedule": crontab(minute="*/20"),
        },
        "evening-analytics": {
            "task": "app.workers.tasks.collect_due_analytics",
            "schedule": crontab(hour=20, minute=0),
        },
    },
)
