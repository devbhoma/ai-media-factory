"""How each kind of background work is prepared, run, checked and put back.

The runs that do the real work (execute_render, execute_draft, ...) save their own result and swallow their own
errors, so after a run the handler reads the content tables to learn how it went.

prepare  before every start, also after a pause, a crash or a retry: put the content back to "queued"
run      do it
outcome  "" when it worked, else the error to show
rest     interrupted but it will go on later: the content shows as queued, not as running
stopped  ended by the owner: the content goes back to how it was
"""

from __future__ import annotations

import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.errors import AppError
from app.core.time import as_utc, iso, utcnow
from app.models import (
    AutomationRun, Channel, Character, Episode, PublishingJob, ScheduledJobRun, Script, ScriptDraftRun, Series, SocialPost, Story,
    StoryGenerationRun, TopicIdea, TrendSnapshot, WorkTask,
)
from app.realtime import EventType, build_event, publish_event

STOPPED = "Stopped in the Control room."


def _id(value) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


class Handler:
    kind = ""
    label = ""
    lane = "heavy"
    priority = 10
    interruptible = True
    auto_retry = True

    def subject(self, db, ref_id: str, payload: dict) -> str:
        """Two tasks with the same subject are the same work: only one can be open."""
        return f"{self.kind}:{ref_id}"

    def describe(self, db, ref_id: str, payload: dict) -> dict:
        return {"title": self.label, "series_id": None}

    def link(self, task: WorkTask) -> str | None:
        return None

    def prepare(self, db, task: WorkTask) -> None: ...

    def run(self, ref_id: str, payload: dict) -> None:
        raise NotImplementedError

    def outcome(self, db, task: WorkTask) -> str:
        return ""

    def rest(self, db, task: WorkTask) -> None: ...

    def stopped(self, db, task: WorkTask, message: str = STOPPED) -> None: ...


# ---------------------------------------------------------------- videos

RENDERABLE = {"rendering", "script_approved", "qc_failed", "qc_passed", "approved_for_upload"}


def _episode_event(db, episode: Episode) -> None:
    from app.api.serialize import episode_out

    script = db.get(Script, episode.script_id)
    publish_event(build_event(EventType.EPISODE_STATE_CHANGED, channel_id=episode.channel_id, entity_type="episode",
                              entity_id=episode.id, payload=episode_out(episode, script.title if script else None)))


class _EpisodeWork(Handler):
    def describe(self, db, ref_id, payload):
        episode = db.get(Episode, _id(ref_id))
        script = db.get(Script, episode.script_id) if episode else None
        topic = db.get(TopicIdea, episode.topic_id) if episode and episode.topic_id else None
        return {"title": script.title if script else self.label, "series_id": topic.series_id if topic else None}

    def link(self, task):
        return f"/production/{task.ref_id}"

    def _episode(self, db, task) -> Episode:
        episode = db.get(Episode, _id(task.ref_id), with_for_update=True, populate_existing=True)
        if episode is None:
            raise AppError("This video no longer exists", 404)
        return episode


class Render(_EpisodeWork):
    kind, label = "render", "Video"

    def prepare(self, db, task):
        from app.modules.video_rendering.progress import render_progress

        episode = self._episode(db, task)
        script = db.get(Script, episode.script_id)
        if episode.state not in RENDERABLE or episode.youtube_video_id:
            raise AppError("This video has moved on since; it is not made again", 409)
        if script is None or script.status != "approved":
            raise AppError("The script is no longer approved. Approve it, then make the video again.", 409)
        if episode.state == "rendering" and (episode.render_progress or {}).get("phase") in (None, "queued"):
            episode.updated_at = utcnow()
        else:  # a new start time: an older run that is somehow still alive can no longer write
            episode.state, episode.error = "rendering", None
            episode.render_started_at, episode.render_progress = utcnow(), render_progress("queued")
        db.commit()

    def run(self, ref_id, payload):
        from app.core.db import get_session
        from app.modules.video_rendering import service

        with get_session() as db:
            started_at = iso(db.get(Episode, _id(ref_id)).render_started_at)
        service.execute_render(ref_id, started_at)

    def outcome(self, db, task):
        episode = db.get(Episode, _id(task.ref_id), populate_existing=True)
        if episode is None:
            return "This video no longer exists"
        if episode.state == "qc_failed":
            return episode.error or "The video did not pass its checks"
        return "The render ended without a result" if episode.state == "rendering" else ""

    def rest(self, db, task):
        from app.modules.video_rendering.progress import render_progress

        episode = self._episode(db, task)
        if episode.state == "rendering":
            episode.render_started_at, episode.render_progress = utcnow(), render_progress("queued")
            episode.updated_at = utcnow()
            db.commit()
            _episode_event(db, episode)

    def stopped(self, db, task, message=STOPPED):
        episode = self._episode(db, task)
        if episode.state != "rendering":
            return
        before = (task.payload or {}).get("before") or {}
        state = before.get("state")
        if state in ("qc_passed", "approved_for_upload") and not (episode.video_path and Path(episode.video_path).is_file()):
            state = None
        episode.state = state if state in RENDERABLE - {"rendering"} else "script_approved"
        episode.error = before.get("error") if episode.state == "qc_failed" else None
        episode.render_progress = None
        db.commit()
        _episode_event(db, episode)


class Compilation(_EpisodeWork):
    kind, label = "compilation", "Long video"

    def prepare(self, db, task):
        episode = self._episode(db, task)
        if episode.state not in RENDERABLE or episode.youtube_video_id:
            raise AppError("This video has moved on since; it is not made again", 409)
        episode.state, episode.error, episode.updated_at = "rendering", None, utcnow()
        db.commit()

    def run(self, ref_id, payload):
        from app.modules.compilations import service

        service.render_compilation(ref_id)

    outcome = Render.outcome

    def rest(self, db, task):
        episode = self._episode(db, task)
        if episode.state == "rendering":
            episode.render_progress, episode.updated_at = {"phase": "queued"}, utcnow()
            db.commit()

    def stopped(self, db, task, message=STOPPED):
        episode = self._episode(db, task)
        if episode.state == "rendering":  # a joined video exists only once it is made: there is nothing to go back to
            episode.state, episode.error, episode.render_progress = "qc_failed", message, None
            db.commit()
            _episode_event(db, episode)


class Upload(_EpisodeWork):
    kind, label, lane, interruptible = "upload", "Upload", "upload", False

    def _job(self, db, task) -> tuple[Episode, PublishingJob]:
        episode = self._episode(db, task)
        job = db.scalars(select(PublishingJob).where(PublishingJob.episode_id == episode.id)
                         .execution_options(populate_existing=True)).first()
        if job is None:
            raise AppError("This upload no longer exists", 404)
        return episode, job

    def prepare(self, db, task):
        from datetime import datetime, timedelta

        episode, job = self._job(db, task)
        if job.youtube_video_id:
            return
        if episode.state != "approved_for_upload":
            raise AppError("The video is no longer approved for upload", 409)
        planned = (task.payload or {}).get("publish_at")
        if (task.payload or {}).get("privacy") == "scheduled" and planned \
                and as_utc(datetime.fromisoformat(planned)) <= utcnow() + timedelta(minutes=2):
            # YouTube would show it at once instead of at its time.
            raise AppError("Its publish time passed before the upload started. Choose a new time on the video's page.", 409)
        job.status, job.error, job.updated_at = "uploading", None, utcnow()
        db.commit()

    def run(self, ref_id, payload):
        from app.modules.publishing import service

        service.execute_publish_job(payload["channel_id"], ref_id, payload["job_id"], payload["metadata"],
                                    payload["privacy"], payload.get("publish_at"), recovering=bool(payload.get("recovering")),
                                    again=bool(payload.get("again")))

    def outcome(self, db, task):
        _episode, job = self._job(db, task)
        if job.status in ("uploaded", "waiting_limit"):  # the hourly upload job sends a waiting one again by itself
            return ""
        return job.error or "The upload ended without a result"

    def rest(self, db, task): ...

    def stopped(self, db, task, message=STOPPED):
        _episode, job = self._job(db, task)
        if job.status == "uploading" and not job.youtube_video_id:
            job.status, job.error = "failed", message
            db.commit()


class Social(Handler):
    """One video to Facebook or Instagram. A second run first asks Meta what became of the last one."""

    kind, label, lane, interruptible = "social", "Facebook / Instagram post", "upload", False

    def describe(self, db, ref_id, payload):
        from app.modules.publishing.meta import PLATFORMS

        row = db.get(SocialPost, _id(ref_id))
        about = Upload().describe(db, row.episode_id, payload)
        return {**about, "title": f"{PLATFORMS[row.platform]}: {about['title']}"}

    def link(self, task):
        return f"/production/{(task.payload or {}).get('episode_id')}"

    def _row(self, db, task) -> SocialPost:
        row = db.get(SocialPost, _id(task.ref_id), populate_existing=True)
        if row is None:
            raise AppError("This post no longer exists", 404)
        return row

    def prepare(self, db, task):
        row = self._row(db, task)
        if row.status != "posted":
            row.status, row.error = "posting", None
            db.commit()

    def run(self, ref_id, payload):
        from app.core.db import get_session
        from app.core.tenant import bind_channel_id
        from app.modules.publishing import meta

        with get_session() as db:
            row = db.get(SocialPost, _id(ref_id))
            if row is not None:
                bind_channel_id(db, row.channel_id)
                meta.run(db, row.id)

    def outcome(self, db, task):
        row = self._row(db, task)
        return "" if row.status == "posted" else row.error or "The post ended without a result"

    def rest(self, db, task):
        row = self._row(db, task)
        if row.status == "posting":
            row.status = "waiting"
            db.commit()

    def stopped(self, db, task, message=STOPPED):
        row = self._row(db, task)
        if row.status != "posted":
            row.status, row.error = "failed", message
            db.commit()


# ---------------------------------------------------------------- writing

class _RunWork(Handler):
    """Runs with their own status row: queued, running, then completed or failed."""

    model: type = None
    idle: dict = {"status": "queued"}

    def _run(self, db, task):
        run = db.get(self.model, _id(task.ref_id), with_for_update=True, populate_existing=True)
        if run is None:
            raise AppError("This work no longer exists", 404)
        return run

    def _queue_again(self, db, task) -> None:
        run = self._run(db, task)
        if run.status in ("completed", "partial"):
            return
        for name, value in self.idle.items():
            setattr(run, name, value)
        run.error = None
        if hasattr(run, "updated_at"):
            run.updated_at = utcnow()
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise AppError("The same work is already running", 409) from None

    prepare = _queue_again
    rest = _queue_again

    def outcome(self, db, task):
        run = db.get(self.model, _id(task.ref_id), populate_existing=True)
        if run is None:
            return "This work no longer exists"
        if run.status in ("completed", "partial"):
            return ""
        return run.error or "It ended without a result"


class Draft(_RunWork):
    kind, label, model = "script", "Script", ScriptDraftRun
    idle = {"status": "queued", "phase": "queued"}

    def subject(self, db, ref_id, payload):
        run = db.get(ScriptDraftRun, _id(ref_id))
        # The app writes a weak script again from inside the check, which can still belong to the first task.
        again = ":again" if run and ((run.render_config or {}).get("rewrite_of") or {}).get("auto") else ""
        return f"script:{(run.scope_key if run else None) or ref_id}{again}"

    def describe(self, db, ref_id, payload):
        run = db.get(ScriptDraftRun, _id(ref_id))
        topic = db.get(TopicIdea, run.topic_id) if run else None
        story = db.get(Story, run.story_id) if run and run.story_id else None
        return {"title": story.title if story else topic.title if topic else self.label,
                "series_id": topic.series_id if topic else None}

    def link(self, task):
        payload = task.payload or {}
        return f"/scripts/{payload['script_id']}" if payload.get("script_id") else payload.get("link")

    def run(self, ref_id, payload):
        from app.modules.script_generation import jobs

        jobs.execute_draft(ref_id)

    def outcome(self, db, task):
        run = db.get(ScriptDraftRun, _id(task.ref_id), populate_existing=True)
        if run is not None and run.script_id:
            task.payload = {**(task.payload or {}), "script_id": str(run.script_id)}
        return super().outcome(db, task)

    def stopped(self, db, task, message=STOPPED):
        from app.modules.script_generation.jobs import _fail_draft

        for status in ("queued", "running"):
            _fail_draft(db, _id(task.ref_id), status, message)


class Check(Handler):
    """The app reads a script the owner chose not to read (script_generation/review.py)."""

    kind, label = "check", "Script check"

    def describe(self, db, ref_id, payload):
        script = db.get(Script, _id(ref_id))
        topic = db.get(TopicIdea, script.topic_id) if script else None
        return {"title": script.title if script else self.label, "series_id": topic.series_id if topic else None}

    def link(self, task):
        return f"/scripts/{task.ref_id}"

    def run(self, ref_id, payload):
        from app.modules.script_generation import review

        review.execute_review(ref_id)

    def outcome(self, db, task):
        from app.modules.script_generation import review

        script = db.get(Script, _id(task.ref_id), populate_existing=True)
        if script is None or script.status != "draft" or review.review_of(script) or review.held(script):
            return ""
        return "The script check ended without a result"


class Stories(_RunWork):
    kind, label, model = "story", "Story ideas", StoryGenerationRun

    def subject(self, db, ref_id, payload):
        run = db.get(StoryGenerationRun, _id(ref_id))
        return f"story:{run.topic_id if run else ref_id}"

    def describe(self, db, ref_id, payload):
        run = db.get(StoryGenerationRun, _id(ref_id))
        topic = db.get(TopicIdea, run.topic_id) if run else None
        return {"title": topic.title if topic else self.label, "series_id": topic.series_id if topic else None}

    def link(self, task):
        return f"/topics/{task.subject.split(':', 1)[1]}"

    def run(self, ref_id, payload):
        from app.modules.stories import service

        service.execute_story_run(ref_id)

    def stopped(self, db, task, message=STOPPED):
        from app.modules.stories.service import _finish_run

        if self._run(db, task).status in ("queued", "running"):
            _finish_run(db, _id(task.ref_id), status="failed", error=message)


class Autopilot(_RunWork):
    kind, label, model, priority = "autopilot", "Autopilot run", AutomationRun, 5

    def link(self, task):
        return "/automation"

    def run(self, ref_id, payload):
        from app.modules.automation import service

        service.execute_run_by_id(ref_id)

    def stopped(self, db, task, message=STOPPED):
        run = self._run(db, task)
        if run.status in ("queued", "running"):
            run.status, run.error, run.finished_at = "failed", message, utcnow()
            db.commit()


class Research(_RunWork):
    kind, label, model, priority = "research", "Topic research", TrendSnapshot, 5
    idle = {"status": "running"}

    def subject(self, db, ref_id, payload):
        run = db.get(TrendSnapshot, _id(ref_id))
        return f"research:{run.channel_id if run else ref_id}"

    def link(self, task):
        return "/topics"

    def run(self, ref_id, payload):
        from app.modules.trend_research import service

        service.execute_snapshot(ref_id)

    def stopped(self, db, task, message=STOPPED):
        run = self._run(db, task)
        if run.status == "running":
            run.status, run.error = "failed", message
            db.commit()


class Sprites(Handler):
    kind, label = "pictures", "Character pictures"

    def describe(self, db, ref_id, payload):
        character = db.get(Character, _id(ref_id))
        return {"title": character.name if character else self.label, "series_id": None}

    def link(self, task):
        return "/cast"

    def _mark(self, db, task, status: str, error: str = "") -> None:
        character = db.get(Character, _id(task.ref_id), populate_existing=True)
        if character is None:
            raise AppError("This character no longer exists", 404)
        character.sprite_set = {**(character.sprite_set or {}), "status": status, "error": error, "updated_at": iso(utcnow())}
        db.commit()

    def prepare(self, db, task):
        self._mark(db, task, "making")

    def run(self, ref_id, payload):
        from app.api.series_routes import _make_sprites

        _make_sprites(ref_id)

    def outcome(self, db, task):
        character = db.get(Character, _id(task.ref_id), populate_existing=True)
        state = (character.sprite_set or {}) if character else {}
        return "" if state.get("status") == "ready" else state.get("error") or "The pictures were not finished"

    def stopped(self, db, task, message=STOPPED):
        self._mark(db, task, "failed", message)


# ---------------------------------------------------------------- periodic jobs

# name: (what it is, lane, what happens when it is paused; "" = nothing to worry about)
PERIODIC = {
    "sweep-stuck-work": ("Repair stuck work", "light", "Work that got stuck will no longer be repaired by itself."),
    "database-backup": ("Database backup", "light", "There will be no new backup of your stories, scripts and settings."),
    "drive-backup": ("Copy videos to Google Drive", "light", "Finished videos will exist only on this Mac."),
    "retry-waiting-uploads": ("Send waiting uploads again", "light", "Uploads that hit YouTube's daily limit will stay waiting."),
    "sync-publish-status": ("Check videos on YouTube", "light", ""),
    "evening-analytics": ("Collect results from YouTube", "light", ""),
    "storage-cleanup": ("Clean old work files", "light", ""),
    "ai-cache-cleanup": ("Clean the text AI's cache", "light", "The cache can fill the disk within days."),
    "published-asset-retention": ("Clean files of published videos", "light", ""),
    "daily-research": ("Morning topic research", "heavy", ""),
    "content-automation": ("Autopilot check", "heavy", ""),
    "make-by-schedule": ("Make videos by schedule", "light", "No new video is started for the coming publish times."),
    "post-to-social": ("Post videos to Facebook and Instagram", "light", "New and old videos will not go to Facebook and Instagram by themselves."),
    "keep-ideas-ready": ("Keep ideas ready for each show", "heavy", ""),
}


class Periodic(Handler):
    kind, label, lane, priority, auto_retry = "periodic", "Periodic job", "light", 0, False

    def describe(self, db, ref_id, payload):
        return {"title": PERIODIC.get(ref_id, (ref_id,))[0], "series_id": None}

    def lane_of(self, ref_id: str) -> str:
        return PERIODIC.get(ref_id, ("", "light"))[1]

    def prepare(self, db, task):
        row = db.get(ScheduledJobRun, task.ref_id, with_for_update=True, populate_existing=True)
        if row is None:
            row = ScheduledJobRun(name=task.ref_id, last_run_at=utcnow(), error="")
            db.add(row)
        row.status, row.started_at = "running", utcnow()
        db.commit()

    def run(self, ref_id, payload):
        from app.workers import tasks
        from app.workers.celery_app import celery_app

        entry = celery_app.conf.beat_schedule.get(ref_id)
        if entry is None:
            raise AppError("There is no such periodic job", 404)
        try:
            getattr(tasks, entry["task"].rsplit(".", 1)[1])()
        except Exception as exc:
            self._finish(ref_id, f"{type(exc).__name__}: {exc}")
            raise
        self._finish(ref_id, "")

    @staticmethod
    def _finish(name: str, error: str) -> None:
        from app.core.db import get_session
        from app.workers.inline_scheduler import finish

        with get_session() as db:
            finish(db, name, error)

    def _idle(self, db, task) -> None:
        row = db.get(ScheduledJobRun, task.ref_id, populate_existing=True)
        if row is not None and row.status in ("running", "waiting"):
            row.status = "idle"
            db.commit()

    def rest(self, db, task):
        self._idle(db, task)

    def stopped(self, db, task, message=STOPPED):
        self._idle(db, task)


HANDLERS: dict[str, Handler] = {
    handler.kind: handler for handler in
    (Render(), Compilation(), Upload(), Social(), Draft(), Check(), Stories(), Autopilot(), Research(), Sprites(), Periodic())
}


def show_name(db, series_id) -> str | None:
    series = db.get(Series, series_id) if series_id else None
    return series.name if series else None


def channel_of(db, ref_id: str, kind: str):
    """The channel a piece of work belongs to; None for periodic jobs, which serve all channels."""

    model = {"render": Episode, "compilation": Episode, "upload": Episode, "social": SocialPost, "script": ScriptDraftRun, "check": Script, "story": StoryGenerationRun,
             "autopilot": AutomationRun, "research": TrendSnapshot, "pictures": Character}.get(kind)
    row = db.get(model, _id(ref_id)) if model else None
    return db.get(Channel, row.channel_id) if row is not None else None
