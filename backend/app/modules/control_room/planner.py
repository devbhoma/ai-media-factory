"""Makes the videos for the coming publish times of each show that has "Make the videos by itself" on.

`fill` runs every few minutes and can be repeated safely: it looks at what exists and starts only the next missing
step. One row per show and publish time (production_slots) holds which idea is being made for it; how far that idea is
stands in the story, script and video tables. A video that missed its time, or whose time got another video, moves to
the next empty time, so unread scripts never pile up: a show has at most one video per time in the next LEAD days.

Nothing here publishes. A finished video waits until the owner checks and books it.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.errors import AppError
from app.core.time import IST, as_utc, utcnow
from app.models import Channel, Episode, ProductionSlot, PublishingJob, Script, ScriptDraftRun, Series, Story, StoryGenerationRun, TopicIdea, WorkTask
from app.modules.autopilot.show_schedule import upcoming_slots
from app.modules.control_room.schedules import _options, active_shows, makes_itself
from app.modules.work import queue
from app.modules.work.handlers import STOPPED

logger = logging.getLogger(__name__)

LEAD = timedelta(days=3)  # work starts this long before the publish time
LATEST = timedelta(hours=6)  # nothing new is started for a time closer than this
TRY_AGAIN = timedelta(hours=1)  # after a passing problem (AI not running), once the queue's own retries are used up
MAX_IDEAS = 3  # ideas tried for one publish time before it asks for help
STORIES = 2  # the better one is written
ON_YOUTUBE = ("pending", "uploading", "uploaded", "waiting_limit")
NO_IDEA = "No unused idea is left in this show. New ones are written while the Mac is idle; you can also add your own."
NO_ACCEPTED = "This show tells known events, so it only uses ideas you accepted. Accept one on the show's page."


class Look(NamedTuple):
    """Where the video of a slot is. `kind` says what the planner may do with it."""

    kind: str  # empty, start, making, write, script, render, ready, stopped, failed, qc_failed, gone
    note: str = ""
    steps: int = 0  # of schedules.STEPS that are finished
    href: str = ""


# ---------------------------------------------------------------- where is it

def _task(db, kind: str, ref_id) -> WorkTask | None:
    return db.scalars(select(WorkTask).where(WorkTask.kind == kind, WorkTask.ref_id == str(ref_id))
                      .order_by(WorkTask.created_at.desc()).limit(1)).first()


def _latest(db, model, topic_id):
    return db.scalars(select(model).where(model.topic_id == topic_id).order_by(model.created_at.desc()).limit(1)).first()


def look(db, slot: ProductionSlot) -> Look:
    topic = db.get(TopicIdea, slot.topic_id) if slot.topic_id else None
    if topic is None:
        return Look("empty")
    if topic.status == "dismissed":
        return Look("gone")
    script = db.scalars(select(Script).where(Script.topic_id == topic.id).order_by(Script.created_at.desc()).limit(1)).first()
    draft = _latest(db, ScriptDraftRun, topic.id)
    if draft is not None and (script is None or as_utc(draft.created_at) >= as_utc(script.created_at) and draft.script_id != script.id):
        task = _task(db, "script", draft.id)
        if draft.status in ("queued", "running") or (task is not None and task.status in queue.OPEN):
            paused = task is not None and task.status == "paused"
            return Look("making", "The script is paused" if paused else "Writing the script", 2, f"/topics/{topic.id}")
        if draft.status == "failed" and script is None:
            return _broken(draft.error, task, 2, f"/topics/{topic.id}")
    if script is not None:
        return _look_at_script(db, script, topic)
    run = _latest(db, StoryGenerationRun, topic.id)
    if run is None:
        return Look("start", "", 1, f"/topics/{topic.id}")
    task = _task(db, "story", run.id)
    if run.status in ("queued", "running") or (task is not None and task.status in queue.OPEN):
        paused = task is not None and task.status == "paused"
        return Look("making", "The story is paused" if paused else "Writing the story", 1, f"/topics/{topic.id}")
    waiting = _chosen_story(db, topic.id)
    if waiting is not None:  # chosen, but its script could not be started: a daily limit
        return Look("write", "", 2, f"/topics/{topic.id}")
    return _broken(run.error or "No story passed its checks.", task, 1, f"/topics/{topic.id}")


def _chosen_story(db, topic_id) -> Story | None:
    drafted = select(ScriptDraftRun.story_id).where(ScriptDraftRun.topic_id == topic_id, ScriptDraftRun.story_id.is_not(None))
    return db.scalars(select(Story).where(Story.topic_id == topic_id, Story.status == "approved", Story.id.not_in(drafted)).limit(1)).first()


def _write_script(db, topic_id, story_id) -> None:
    from app.modules.script_generation.jobs import queue_draft, submit_draft

    run, created = queue_draft(db, topic_id, story_id=story_id)
    if created:
        submit_draft(db, run, by="schedule")


def _broken(error: str | None, task: WorkTask | None, steps: int, href: str) -> Look:
    error = error or "It ended without a result."
    if error.startswith(STOPPED) or (task is not None and task.status == "stopped"):
        return Look("stopped", STOPPED, steps, href)
    return Look("failed", error, steps, href)


def _look_at_script(db, script: Script, topic: TopicIdea) -> Look:
    href = f"/scripts/{script.id}"
    if script.status == "draft":
        hold = (script.payload or {}).get("new_video_hold") or []
        return Look("script", " ".join(hold) if hold else "The script is ready for you to read.", 2, href)
    episode = db.scalars(select(Episode).where(Episode.script_id == script.id)).first()
    if script.status != "approved" or episode is None:
        return Look("gone")
    href = f"/production/{episode.id}"
    job = db.scalars(select(PublishingJob).where(PublishingJob.episode_id == episode.id)).first()
    if episode.youtube_video_id or (job is not None and job.status in ON_YOUTUBE):
        return Look("gone")
    task = _task(db, "render", episode.id)
    if episode.state == "rendering" or (task is not None and task.status in queue.OPEN):
        paused = task is not None and task.status == "paused"
        return Look("making", "The video is paused" if paused else "Making the video", 3, href)
    if episode.state == "script_approved":
        # It was started before and put back: stopped, or its task was deleted.
        return Look("stopped", STOPPED, 3, href) if episode.render_started_at else Look("render", "", 3, href)
    if episode.state == "qc_failed":
        return Look("qc_failed", episode.error or "The video did not pass its checks.", 3, href)
    if episode.state in ("qc_passed", "approved_for_upload"):
        return Look("ready", "The video is ready: watch it and book it.", 4, href)
    return Look("gone")


# ---------------------------------------------------------------- the next step

def needs_accepted_ideas(series: Series) -> bool:
    """Shows about known events (devotional, true stories): the app must not pick an event the owner has not seen."""

    return series.content_nature != "fiction"


def _next_idea(db, channel: Channel, series: Series) -> TopicIdea | None:
    """The oldest unused idea, the owner's accepted ones first."""

    from app.modules.new_video.suggest import _unused

    used = select(ProductionSlot.topic_id).where(ProductionSlot.topic_id.is_not(None))
    rows = db.scalars(_unused(channel.id, series.id).where(TopicIdea.id.not_in(used)).order_by(TopicIdea.first_seen_at)).all()
    accepted = [row for row in rows if row.status == "accepted"]
    return next(iter(accepted if needs_accepted_ideas(series) else [*accepted, *rows]), None)


def _give(db, slot: ProductionSlot, topic: TopicIdea, series: Series) -> None:
    slot.topic_id = topic.id
    topic.status = "scripted" if topic.status == "scripted" else "accepted"
    topic.template_id = topic.template_id or series.template_id
    # The New video flow does the steps: it picks the best story and writes it, then stops or goes on (see new_video/service.py).
    topic.automation = {**(topic.automation or {}), "enabled": False, "slot": str(slot.id), "pick_story": "best",
                        "after_script": "review" if _options(series, slot.format)["check_script"] else "render"}


def _start_story(db, topic: TopicIdea, background=None) -> None:
    from app.modules.new_video.service import story_guidance
    from app.modules.stories.service import start_story_run

    what = " ".join((topic.angle or topic.description or "").split())[:600]
    start_story_run(db, topic.id, background, by="schedule", count=STORIES, trigger="schedule", guidance=story_guidance(topic.title, what, ""))


def _start_render(db, script_id, background=None) -> None:
    from app.modules.video_rendering.service import begin_render, start_render

    start_render(db, begin_render(db, script_id), background=background, by="schedule")


def _script_of(db, topic_id) -> Script | None:
    return db.scalars(select(Script).where(Script.topic_id == topic_id, Script.status.in_(("draft", "approved")))
                      .order_by(Script.created_at.desc()).limit(1)).first()


def _again(db, slot: ProductionSlot, seen: Look) -> None:
    """The step that failed or was stopped, once more."""

    script = _script_of(db, slot.topic_id)
    if script is not None and script.status == "approved":
        _start_render(db, script.id)
        return
    draft = _latest(db, ScriptDraftRun, slot.topic_id)
    if seen.steps >= 2 and draft is not None and draft.story_id is not None:
        _write_script(db, slot.topic_id, draft.story_id)
        return
    _start_story(db, db.get(TopicIdea, slot.topic_id))


def _failed_long_ago(db, slot: ProductionSlot, seen: Look, now: datetime) -> bool:
    run = _latest(db, ScriptDraftRun if seen.steps >= 2 else StoryGenerationRun, slot.topic_id)
    return run is not None and as_utc(run.updated_at) < now - TRY_AGAIN


def _advance(db, channel: Channel, series: Series, slot: ProductionSlot, now: datetime) -> None:
    """Start what this slot needs next, and write down how it stands. Commits."""

    for _step in range(MAX_IDEAS + 1):
        seen = look(db, slot)
        if seen.kind in ("failed", "gone") and not queue.is_passing(seen.note):
            # This idea did not work out (too similar, nothing passed the checks) or the owner threw it away.
            if seen.kind == "failed" and slot.tries < MAX_IDEAS:
                slot.tries += 1
            if seen.kind == "failed" and slot.tries >= MAX_IDEAS:
                return _write(db, slot, "stuck", f"{slot.tries} ideas did not work out. The last one: {seen.note}")
            slot.topic_id = None
            db.flush()
            seen = Look("empty")
        if seen.kind == "empty":
            if as_utc(slot.publish_at) < now + LATEST:
                return _write(db, slot, "stuck", "Too late to make a new video for this time.")
            topic = _next_idea(db, channel, series)
            if topic is None:
                return _write(db, slot, "stuck", NO_ACCEPTED if needs_accepted_ideas(series) else NO_IDEA)
            _give(db, slot, topic, series)
            db.commit()
            seen = Look("start")
        try:
            if seen.kind == "start":
                _start_story(db, db.get(TopicIdea, slot.topic_id))
            elif seen.kind == "write":
                _write_script(db, slot.topic_id, _chosen_story(db, slot.topic_id).id)
            elif seen.kind == "render":
                _start_render(db, _script_of(db, slot.topic_id).id)
            elif seen.kind == "failed" and _failed_long_ago(db, slot, seen, now):  # a passing problem
                _again(db, slot, seen)
            elif seen.kind == "script" and not _options(series, slot.format)["check_script"]:
                # The check was switched off after this script was written.
                from app.modules.new_video.service import after_script

                script, topic = _script_of(db, slot.topic_id), db.get(TopicIdea, slot.topic_id)
                if not (script.payload or {}).get("new_video_hold"):
                    topic.automation = {**(topic.automation or {}), "after_script": "render"}
                    db.commit()
                    after_script(db, script)
            else:
                return _write(db, slot, *_state(seen))
        except AppError as exc:  # a daily limit, pictures not set up, the same work already running
            db.rollback()
            slot = db.get(ProductionSlot, slot.id, populate_existing=True)
            return _write(db, slot, "stuck", exc.message)
        slot = db.get(ProductionSlot, slot.id, populate_existing=True)
        after = look(db, slot)
        if after.kind not in ("failed", "gone"):
            return _write(db, slot, *_state(after))
        # It ran at once and failed (without a queue): go on with another idea.
    return None


def _state(seen: Look) -> tuple[str, str]:
    status = {"script": "yours", "ready": "ready", "stopped": "stuck", "failed": "stuck", "qc_failed": "stuck"}.get(seen.kind, "making")
    note = f"{seen.note} It tries again by itself every hour." if seen.kind == "failed" and queue.is_passing(seen.note) else seen.note
    return status, note


def _write(db, slot: ProductionSlot, status: str, note: str = "") -> None:
    if (slot.status, slot.note) != (status, note):
        slot.status, slot.note, slot.updated_at = status, note, utcnow()
    db.commit()


# ---------------------------------------------------------------- the timed job

def fill(db, channel: Channel, now: datetime | None = None) -> dict:
    """Bring every show that makes its own videos up to date. Returns counts per status."""

    now = as_utc(now or utcnow())
    before = _picture(db, channel)
    for series_id in [series.id for series in active_shows(db, channel) if makes_itself(series)]:
        try:
            _fill_show(db, channel, db.get(Series, series_id), now)
        except IntegrityError:  # a button did the same in the same moment
            db.rollback()
        except Exception:  # one show never stops the others
            db.rollback()
            logger.exception("Could not plan the videos of show %s", series_id)
    after = _picture(db, channel)
    if after != before:
        queue.announce_control(db, "production")
    counts: dict[str, int] = {}
    for _topic, status, _note in after.values():
        counts[status] = counts.get(status, 0) + 1
    return counts


def _picture(db, channel: Channel) -> dict:
    db.expire_all()
    return {row.id: (row.topic_id, row.status, row.note) for row in db.scalars(
        select(ProductionSlot).where(ProductionSlot.channel_id == channel.id, ProductionSlot.publish_at >= utcnow()))}


def _fill_show(db, channel: Channel, series: Series, now: datetime) -> None:
    planned = {as_utc(datetime.fromisoformat(slot["at"])): slot["booked"] for slot in upcoming_slots(db, channel, series, LEAD.days + 1, now)}
    planned = {at: booked for at, booked in planned.items() if at <= now + LEAD}
    rows = {as_utc(row.publish_at): row for row in db.scalars(select(ProductionSlot).where(
        ProductionSlot.series_id == series.id, ProductionSlot.format == "short"))}
    # Videos that have no time any more: their time passed, was booked with another video, was skipped or left the schedule.
    homeless: list[tuple[int, uuid.UUID]] = []
    for at, row in list(rows.items()):
        seen = look(db, row)
        open_time = at in planned and not planned[at] and row.status != "skipped"
        if open_time:
            continue
        if seen.kind not in ("empty", "gone", "failed"):
            homeless.append((seen.steps, row.id))
        elif seen.kind != "gone":
            row.topic_id = None
        if at in planned:
            if row.status != "skipped":
                row.status, row.note = "booked", ""
        elif at < now:
            row.status, row.note = "booked" if seen.kind == "gone" else "missed", ""
        elif seen.kind in ("empty", "gone", "failed"):  # the show's days were changed
            db.delete(row)
            del rows[at]
    for at, booked in planned.items():
        if not booked and at not in rows:
            rows[at] = ProductionSlot(channel_id=channel.id, series_id=series.id, format="short", publish_at=at)
            db.add(rows[at])
    db.commit()
    free = [rows[at] for at in sorted(planned) if not planned[at] and rows[at].status != "skipped"]
    # The furthest video gets the nearest empty time.
    homeless.sort(key=lambda item: -item[0])
    for slot in free:
        if not homeless:
            break
        if look(db, slot).kind in ("empty", "gone"):
            _move(db, db.get(ProductionSlot, homeless.pop(0)[1]), slot)
    for slot_id in [slot.id for slot in free]:
        _advance(db, channel, db.get(Series, series.id), db.get(ProductionSlot, slot_id, populate_existing=True), now)


def _move(db, old: ProductionSlot, new: ProductionSlot) -> None:
    topic_id, old.topic_id, new.topic_id = old.topic_id, None, None
    db.flush()  # one idea belongs to one time: give it back before it is given out
    new.topic_id, new.tries = topic_id, 0
    topic = db.get(TopicIdea, topic_id)
    topic.automation = {**(topic.automation or {}), "slot": str(new.id)}
    db.commit()


def after_approval(db, script: Script, background=None) -> None:
    """The owner approved a script that the schedule started: the video is made without another click."""

    slot = db.scalars(select(ProductionSlot).where(ProductionSlot.topic_id == script.topic_id)).first()
    series = db.get(Series, slot.series_id) if slot is not None else None
    if series is None or not makes_itself(series) or look(db, slot).kind not in ("render", "stopped"):
        return
    try:
        _start_render(db, script.id, background)
    except AppError as exc:
        db.rollback()
        _write(db, db.get(ProductionSlot, slot.id, populate_existing=True), "stuck", exc.message)


# ---------------------------------------------------------------- the page

def actions_for(slot: ProductionSlot, seen: Look) -> list[str]:
    if slot.status == "skipped":
        return ["use"]
    if slot.status in ("booked", "missed"):
        return []
    if seen.kind in ("stopped", "failed", "qc_failed"):
        return ["retry", "another", "skip"]
    if seen.kind == "empty":
        return ["retry", "skip"]
    return ["another", "skip"] if seen.kind == "script" else ["skip"]


def slots_out(db, channel: Channel, now: datetime | None = None) -> dict[tuple[str, datetime], dict]:
    """(show id, publish time): what is being made for it, for the coming times."""

    out = {}
    for slot in db.scalars(select(ProductionSlot).where(ProductionSlot.channel_id == channel.id,
                                                        ProductionSlot.publish_at >= as_utc(now or utcnow()))):
        seen = look(db, slot)
        topic = db.get(TopicIdea, slot.topic_id) if slot.topic_id else None
        status, note = slot.status, slot.note
        if status not in ("booked", "skipped", "missed") and seen.kind in ("making", "script", "ready", "stopped", "qc_failed"):
            status, note = _state(seen)
        out[(str(slot.series_id), as_utc(slot.publish_at))] = {
            "id": str(slot.id), "status": status, "note": note, "steps_done": 0 if topic is None else max(1, seen.steps),
            "title": topic.title if topic else None, "topic_id": str(topic.id) if topic else None,
            "href": seen.href or f"/shows/{slot.series_id}", "actions": actions_for(slot, seen),
        }
    return out


def stuck(db, channel: Channel) -> int:
    """Coming times that need the owner and are not in the Inbox (scripts and finished videos are)."""

    return len([row for row in db.scalars(select(ProductionSlot).where(
        ProductionSlot.channel_id == channel.id, ProductionSlot.status == "stuck", ProductionSlot.publish_at >= utcnow()))
        if makes_itself(db.get(Series, row.series_id))])


def act(db, channel: Channel, slot_id: uuid.UUID, action: str) -> str:
    """retry: the failed step again. another: a new idea. skip: leave this time empty. use: fill it after all."""

    from app.modules.script_generation.service import reject_script

    slot = db.get(ProductionSlot, slot_id, with_for_update=True, populate_existing=True)
    if slot is None or slot.channel_id != channel.id:
        raise AppError("This publish time is no longer in the list", 404)
    series, seen = db.get(Series, slot.series_id), look(db, slot)
    if action not in actions_for(slot, seen):
        raise AppError("That is not possible now. The page shows what is.", 409)
    if action != "skip" and not makes_itself(series):
        raise AppError("Switch on \"Make the videos by itself\" for this show first", 409)
    title = f"{series.name}, {as_utc(slot.publish_at).astimezone(IST):%d %b %H:%M}"
    if action == "skip":
        slot.status, slot.note = "skipped", ""  # its video, if any, goes to the next empty time
    elif action == "use":
        slot.status, slot.note, slot.tries = "making", "", 0
    elif action == "another":
        script, topic = _script_of(db, slot.topic_id), db.get(TopicIdea, slot.topic_id)
        if script is not None:
            reject_script(db, script.id)
        topic = db.get(TopicIdea, topic.id, populate_existing=True)
        topic.status = "dismissed"
        slot = db.get(ProductionSlot, slot_id, populate_existing=True)
        slot.topic_id, slot.status, slot.note, slot.tries = None, "making", "", 0
    elif action == "retry":
        slot.tries = 0
        db.commit()
        if seen.kind != "empty":
            _again(db, slot, seen)
    db.commit()
    fill(db, channel)
    return title
