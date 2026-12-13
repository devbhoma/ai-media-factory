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
    beat_schedule={
        "daily-research": {
            "task": "app.workers.tasks.research_all_channels",
            "schedule": crontab(hour=6, minute=0),
        },
        "content-automation": {
            "task": "app.workers.tasks.run_content_automation",
            "schedule": crontab(minute=15),
        },
        "storage-cleanup": {
            "task": "app.workers.tasks.prune_render_storage",
            "schedule": crontab(hour=3, minute=30),
        },
        "evening-analytics": {
            "task": "app.workers.tasks.collect_due_analytics",
            "schedule": crontab(hour=20, minute=0),
        },
    },
)
