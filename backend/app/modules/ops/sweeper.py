"""Periodic recovery of work that stopped reporting progress (worker restart, crash, killed process).

Run by Celery beat every few minutes. Each rule moves a stuck record to a failed state that the
dashboard can retry, and opens an operator alert so nothing silently disappears.
"""

import logging
from datetime import timedelta

from sqlalchemy import select

from app.core.time import as_utc, utcnow
from app.models import AutomationRun, Channel, Episode, PublishingJob
from app.modules.ops.alerts import STUCK_WORK, raise_alert

logger = logging.getLogger(__name__)

RENDER_STALE = timedelta(minutes=45)
UPLOAD_STALE = timedelta(minutes=30)
AUTOMATION_STALE = timedelta(hours=3)


def sweep_stuck_work(db, now=None) -> dict:
    moment = now or utcnow()
    result = {"renders": 0, "uploads": 0, "automation_runs": 0, "drafts_checked": 0}

    # What waits its turn, is paused, or runs in a living worker is not stuck; the queue looks after it.
    from app.modules.work.queue import open_refs

    making = open_refs(db, "render") | open_refs(db, "compilation")
    uploading, on_autopilot = open_refs(db, "upload"), open_refs(db, "autopilot")

    for episode in db.scalars(select(Episode).where(Episode.state == "rendering").execution_options(populate_existing=True)).all():
        last = as_utc(episode.updated_at or episode.render_started_at)
        if last and moment - last > RENDER_STALE and str(episode.id) not in making:
            from app.modules.video_rendering.service import _fail

            _fail(db, episode, "The render stopped reporting progress (worker restart or crash). Retry the render.")
            result["renders"] += 1

    for job in db.scalars(select(PublishingJob).where(PublishingJob.status == "uploading").execution_options(populate_existing=True)).all():
        last = as_utc(job.updated_at)
        if last and moment - last > UPLOAD_STALE and not job.youtube_video_id and str(job.episode_id) not in uploading:
            job.status = "failed"
            job.error = "The upload stopped reporting progress (worker restart or network drop). Retry the upload."
            result["uploads"] += 1
    db.commit()

    for run in db.scalars(select(AutomationRun).where(AutomationRun.status.in_(("queued", "running"))).execution_options(populate_existing=True)).all():
        last = as_utc(run.started_at)
        if last and moment - last > AUTOMATION_STALE and str(run.id) not in on_autopilot:
            run.status = "failed"
            run.error = "The automation run stopped before finishing. It will run again at the next scheduled hour."
            run.finished_at = moment
            result["automation_runs"] += 1
    db.commit()

    # Draft and story runs already expire themselves lazily per channel; make that happen even when nobody looks.
    from app.modules.script_generation.jobs import _expire_stale as expire_drafts
    from app.modules.stories.service import _expire_stale_runs as expire_story_runs

    for channel in db.scalars(select(Channel)).all():
        expire_drafts(db, channel.id)
        expire_story_runs(db, channel.id)
        result["drafts_checked"] += 1

    recovered = result["renders"] + result["uploads"] + result["automation_runs"]
    if recovered:
        logger.warning("Recovered stuck work: %s", result)
        raise_alert(
            db,
            kind=STUCK_WORK,
            severity="warning",
            message=(
                f"Recovered {result['renders']} stuck render(s), {result['uploads']} upload(s) and "
                f"{result['automation_runs']} automation run(s). They are marked failed and can be retried."
            ),
            detail=result,
        )
    return result
