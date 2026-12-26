"""The Control room: the task queue, every button in every state, crashes, uploads that never go twice, schedules."""

import threading
import time
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.db import get_session
from app.core.errors import AppError
from app.core.time import as_utc, utcnow
from app.models import (
    Episode, PublishingJob, ScheduledJobRun, ScriptDraftRun, Series, StoryGenerationRun, TopicIdea, User, WorkAction, WorkControl, WorkTask,
)
from app.modules.channels.service import current_channel
from app.modules.control_room import schedules
from app.modules.work import queue, runner
from app.modules.work.context import WorkInterrupted, checkpoint, progress
from app.modules.work.locks import AliveLock, is_alive, new_worker_id
from tests.conftest import login
from tests.test_autopilot import _video

DEAD = "worker-gone"


@pytest.fixture
def queued(monkeypatch):
    """The real queue: tasks wait for a worker instead of running at once."""
    monkeypatch.setattr(queue, "queue_mode", lambda: "queue")
    monkeypatch.setattr(runner, "WATCH_SECONDS", 0.02)


@pytest.fixture
def me():
    lock = AliveLock(new_worker_id("test"))
    assert lock.acquire()
    yield lock.worker_id
    lock.release()


@pytest.fixture
def episode(db, tmp_path):
    _channel, _script, episode = _video(db, tmp_path, state="script_approved")
    return episode


def _render(db, episode, **values) -> WorkTask:
    from app.modules.video_rendering.service import begin_render, start_render

    started = begin_render(db, episode.script_id)
    start_render(db, started)
    task = db.scalars(select(WorkTask).where(WorkTask.kind == "render").order_by(WorkTask.created_at.desc())).first()
    for name, value in values.items():
        setattr(task, name, value)
    db.commit()
    return task


def _fresh(db, row):
    db.rollback()
    return db.get(type(row), row.id, populate_existing=True)


def _until(check, seconds=8):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


def _finish_render(episode_id, started_at=None):
    with get_session() as db:
        episode = db.get(Episode, uuid.UUID(episode_id))
        assert episode.state == "rendering" and episode.render_progress["phase"] == "queued"
        episode.state = "qc_passed"
        db.commit()


def _slow_render(steps: list):
    """A render that works in small steps with a safe point before each."""

    def run(episode_id, started_at=None):
        with get_session() as db:
            episode = db.get(Episode, uuid.UUID(episode_id))
            episode.render_progress = {"phase": "scenes"}
            db.commit()
        for number in range(400):
            checkpoint()
            progress("Making the scenes", number / 4, f"scene {number}")
            steps.append(number)
            time.sleep(0.02)

    return run


@pytest.fixture
def busy(db, queued, me, episode, monkeypatch):
    """A render that is running in a worker right now."""
    from app.modules.video_rendering import service as vr

    steps: list = []
    monkeypatch.setattr(vr, "execute_render", _slow_render(steps))
    _render(db, episode)
    task = queue.claim(db, "heavy", me)
    thread = threading.Thread(target=runner.run_claimed, args=(task.id, me))
    thread.start()
    assert _until(lambda: len(steps) > 2)
    yield task, thread
    db.rollback()
    live = db.get(WorkTask, task.id, populate_existing=True)
    if live and live.status == "running" and not live.request:
        live.request = "stop"
        db.commit()
    thread.join(8)


# ---------------------------------------------------------------- queue

def test_everything_that_starts_work_is_in_the_list(client, db, queued, tmp_path):
    from app.modules.channels.topic_catalog import ensure_topic_catalog

    headers = login(client)
    _channel, script, _episode = _video(db, tmp_path, state="script_approved")
    ensure_topic_catalog(db, current_channel(db))
    topic = db.scalars(select(TopicIdea).where(TopicIdea.status.in_(("new", "accepted")))).first()
    assert client.post(f"/api/scripts/{script.id}/render", headers=headers).status_code == 200
    assert client.post(f"/api/topics/{topic.id}/stories/generate", json={"count": 1}, headers=headers).status_code in (200, 202)
    assert client.post("/api/automation/runs", headers=headers).status_code == 202
    page = client.get("/api/control-room", headers=headers).json()
    assert {"render", "story", "autopilot"} <= {task["kind"] for task in page["tasks"]}
    assert all(task["status"] == "waiting" for task in page["tasks"])
    assert page["counts"]["waiting"] == len(page["tasks"])


def test_same_work_is_queued_once_and_one_task_runs_per_lane(db, queued, me, tmp_path):
    _c, _s, first = _video(db, tmp_path, state="script_approved", key="one")
    _c, _s, second = _video(db, tmp_path, state="script_approved", key="two")
    a, b = _render(db, first), _render(db, second)
    assert queue.add(db, "render", str(first.id)).id == a.id
    assert queue.claim(db, "heavy", me).id == a.id
    assert queue.claim(db, "heavy", me) is None  # one at a time, whoever asks
    queue.close(db, a.id, me, "done")
    assert queue.claim(db, "heavy", me).id == b.id


def test_a_render_that_waits_cannot_be_started_again(db, queued, episode):
    from app.modules.video_rendering.service import begin_render

    _render(db, episode)
    with pytest.raises(AppError, match="already being made"):
        begin_render(db, episode.script_id)


def test_stopped_work_can_be_started_from_its_own_page(db, queued, episode):
    task = _render(db, episode)
    queue.act(db, task.id, "delete")
    assert _fresh(db, episode).state == "script_approved"
    assert _render(db, episode).status == "waiting"


def test_first_moves_a_task_to_the_front(db, queued, me, tmp_path):
    tasks = [_render(db, _video(db, tmp_path, state="script_approved", key=str(n))[2]) for n in range(3)]
    queue.act(db, tasks[2].id, "first")
    assert queue.claim(db, "heavy", me).id == tasks[2].id


# ---------------------------------------------------------------- buttons on a running task

def test_pause_running_then_resume_finishes_it(db, busy, me, episode, monkeypatch):
    from app.modules.video_rendering import service as vr

    task, thread = busy
    assert _until(lambda: (_fresh(db, task).progress or {}).get("label") == "Making the scenes")
    queue.act(db, task.id, "pause")
    thread.join(8)
    task, episode = _fresh(db, task), _fresh(db, episode)
    assert task.status == "paused" and queue.actions_for(task) == ["resume", "stop", "delete"]
    assert episode.state == "rendering" and episode.render_progress["phase"] == "queued"  # keeps its place, is not "failed"
    assert queue.claim(db, "heavy", me) is None
    monkeypatch.setattr(vr, "execute_render", _finish_render)
    queue.act(db, task.id, "resume")
    task = queue.claim(db, "heavy", me)
    assert runner.run_claimed(task.id, me) == "done"
    assert _fresh(db, episode).state == "qc_passed"


def test_stop_running_puts_the_video_back(db, busy, episode):
    task, thread = busy
    queue.act(db, task.id, "stop")
    with pytest.raises(AppError, match="already ending"):
        queue.act(db, task.id, "pause")
    thread.join(8)
    task = _fresh(db, task)
    assert task.status == "stopped" and queue.actions_for(task) == ["restart", "delete"]
    assert _fresh(db, episode).state == "script_approved"


def test_restart_running_goes_back_to_the_queue(db, busy, episode, me):
    task, thread = busy
    queue.act(db, task.id, "restart")
    thread.join(8)
    assert _fresh(db, task).status == "waiting"
    assert queue.claim(db, "heavy", me).attempt == 2


def test_pause_all_holds_running_work_and_resume_all_goes_on(db, busy, me):
    task, thread = busy
    queue.pause_all(db, True)
    thread.join(8)
    assert _fresh(db, task).status == "waiting"
    assert queue.claim(db, "heavy", me) is None
    queue.pause_all(db, False)
    assert queue.claim(db, "heavy", me).id == task.id


def test_stopping_the_worker_puts_its_work_back(db, busy, me):
    task, thread = busy
    queue.worker_action(db, "heavy", "stop")
    thread.join(8)
    assert _fresh(db, task).status == "waiting" and queue.claim(db, "heavy", me) is None
    queue.worker_action(db, "heavy", "start")
    assert queue.claim(db, "heavy", me).id == task.id


# ---------------------------------------------------------------- buttons on other states

@pytest.mark.parametrize("status,action,after,video", [
    ("waiting", "pause", "paused", "rendering"),
    ("waiting", "first", "waiting", "rendering"),
    ("waiting", "delete", None, "script_approved"),
    ("paused", "resume", "waiting", "rendering"),
    ("paused", "stop", "stopped", "script_approved"),
    ("paused", "delete", None, "script_approved"),
    ("failed", "retry", "waiting", "rendering"),
    ("failed", "delete", None, "qc_failed"),
    ("stopped", "restart", "waiting", "rendering"),
    ("stopped", "delete", None, "script_approved"),
    ("done", "delete", None, "qc_passed"),
])
def test_each_button_in_each_state(db, queued, episode, status, action, after, video):
    task = _render(db, episode)
    states = {"failed": "qc_failed", "stopped": "script_approved", "done": "qc_passed"}
    task.status = status
    row = db.get(Episode, episode.id)
    row.state = states.get(status, "rendering")
    db.commit()
    assert action in queue.actions_for(task)
    left = queue.act(db, task.id, action, db.scalars(select(User)).first())
    assert (left.status if left else None) == after
    assert (db.get(WorkTask, task.id, populate_existing=True) is None) == (after is None)
    assert _fresh(db, episode).state == video
    assert db.scalars(select(WorkAction)).one().action == action


@pytest.mark.parametrize("status", ["waiting", "running", "paused", "failed", "stopped", "done"])
def test_buttons_that_make_no_sense_are_refused(db, queued, episode, status):
    task = _render(db, episode, status=status)
    for action in {"pause", "resume", "stop", "restart", "retry", "first", "delete", "now"} - set(queue.actions_for(task)):
        with pytest.raises(AppError) as error:
            queue.act(db, task.id, action)
        assert error.value.status_code == 409


def test_stopping_a_new_render_keeps_the_finished_video(db, queued, tmp_path):
    _c, _s, episode = _video(db, tmp_path, state="qc_passed")
    task = _render(db, episode)
    queue.act(db, task.id, "delete")
    episode = _fresh(db, episode)
    assert episode.state == "qc_passed" and episode.video_path


def test_deleting_a_waiting_script_never_deletes_the_story_work(db, queued):
    from app.modules.channels.topic_catalog import ensure_topic_catalog
    from app.modules.script_generation.jobs import queue_draft, submit_draft

    ensure_topic_catalog(db, current_channel(db))
    topic = db.scalars(select(TopicIdea)).first()
    run, _created = queue_draft(db, topic.id)
    submit_draft(db, run)
    task = db.scalars(select(WorkTask)).one()
    queue.act(db, task.id, "delete")
    assert _fresh(db, run).status == "failed" and "Control room" in _fresh(db, run).error
    assert db.get(TopicIdea, topic.id) is not None


# ---------------------------------------------------------------- failures and crashes

def test_a_passing_problem_is_tried_again_twice_a_real_one_is_not(db, queued, me, episode, monkeypatch):
    from app.modules.video_rendering import service as vr

    message = {"text": "The local AI is not running"}

    def fail(episode_id, started_at=None):
        with get_session() as other:
            row = other.get(Episode, episode.id)
            row.state, row.error = "qc_failed", message["text"]
            other.commit()

    monkeypatch.setattr(vr, "execute_render", fail)
    task = _render(db, episode)
    for minutes in (5, 30):
        assert queue.claim(db, "heavy", me).id == task.id
        assert runner.run_claimed(task.id, me) == "waiting"
        task = _fresh(db, task)
        assert abs((as_utc(task.not_before) - utcnow()).total_seconds() - minutes * 60) < 20
        assert queue.claim(db, "heavy", me) is None and queue.actions_for(task) == ["now", "delete"]
        queue.act(db, task.id, "now")
    assert queue.claim(db, "heavy", me)
    assert runner.run_claimed(task.id, me) == "failed"
    message["text"] = "Audio track is missing."
    queue.act(db, task.id, "retry")
    assert queue.claim(db, "heavy", me)
    assert runner.run_claimed(task.id, me) == "failed"


def test_worker_that_dies_loses_nothing(db, queued, me, episode, monkeypatch):
    from app.modules.video_rendering import service as vr

    task = _render(db, episode)
    assert queue.claim(db, "heavy", DEAD).id == task.id  # its lock file does not exist: that process is gone
    row = db.get(Episode, episode.id)
    row.render_progress = {"phase": "scenes"}
    db.commit()
    assert queue.recover(db) == 1
    task = _fresh(db, task)
    assert task.status == "waiting" and task.crashes == 1
    assert _fresh(db, episode).render_progress["phase"] == "queued"
    monkeypatch.setattr(vr, "execute_render", _finish_render)
    assert queue.claim(db, "heavy", me)
    assert runner.run_claimed(task.id, me) == "done"


def test_frozen_worker_without_a_supervisor_is_ended(db, queued, episode, monkeypatch):
    import subprocess
    import sys

    task = _render(db, episode)
    child = subprocess.Popen([sys.executable, "-c", "import time;from app.modules.work.locks import AliveLock as A;"
                              "l=A('worker-frozen');l.acquire();print('ok',flush=True);time.sleep(60)"],
                             stdout=subprocess.PIPE, start_new_session=True)
    try:
        assert child.stdout.readline().strip() == b"ok"
        queue.claim(db, "heavy", "worker-frozen")
        leftovers = runner.Leftovers()
        assert leftovers.check(db) == []  # it answered a moment ago
        task = _fresh(db, task)
        task.heartbeat_at = utcnow() - timedelta(minutes=5)
        db.commit()
        assert leftovers.check(db) == [] and queue.recover(db) == 0  # the Mac may just have woken up
        monkeypatch.setattr(leftovers, "PATIENCE_SECONDS", 0.0)
        assert leftovers.check(db) == ["worker-frozen"]
        child.wait(5)
        assert queue.recover(db) == 1 and _fresh(db, task).status == "waiting"
    finally:
        child.kill()


def test_living_worker_is_left_alone_even_without_a_heartbeat(db, queued, me, episode):
    task = _render(db, episode)
    queue.claim(db, "heavy", me)
    task = _fresh(db, task)
    task.heartbeat_at = utcnow() - timedelta(hours=5)  # the Mac slept
    db.commit()
    assert queue.recover(db) == 0 and runner.silent(task)


def test_work_that_keeps_killing_the_worker_is_given_up(db, queued, episode):
    task = _render(db, episode)
    for _ in range(3):
        queue.claim(db, "heavy", DEAD)
        queue.recover(db)
    task = _fresh(db, task)
    assert task.status == "failed" and "memory" in task.error
    assert _fresh(db, episode).state == "script_approved"


def test_waiting_and_paused_work_is_never_repaired_as_stuck(db, queued, episode):
    from app.modules.ops.sweeper import sweep_stuck_work

    task = _render(db, episode)
    queue.act(db, task.id, "pause")
    assert sweep_stuck_work(db, now=utcnow() + timedelta(days=2))["renders"] == 0
    assert _fresh(db, episode).state == "rendering"


def test_an_interruption_is_not_swallowed_by_error_handlers():
    from app.modules.work.context import Running, running

    with pytest.raises(WorkInterrupted), running(Running(on_check=lambda: "stop")):
        try:
            checkpoint()
        except Exception:  # noqa: BLE001 - what the renderer does around each scene
            pytest.fail("swallowed")


# ---------------------------------------------------------------- uploads

@pytest.fixture
def youtube(monkeypatch):
    """A pretend YouTube that remembers what arrived."""
    from app.modules.publishing import service as publishing

    class YouTube:
        videos: list = []
        die_after_arrival = False
        reachable = True

    site = YouTube()
    site.videos = []

    def upload(_credentials, *, on_uploaded=None, must_check=False, **kwargs):
        if must_check and not site.reachable:
            raise RuntimeError("no network")
        site.videos.append(kwargs["title"])
        if site.die_after_arrival:
            raise SystemExit("killed")  # before the number was written down
        on_uploaded(f"yt{len(site.videos)}")
        return f"yt{len(site.videos)}", None

    def look(_credentials, title):
        if not site.reachable:
            raise RuntimeError("no network")
        return "yt1" if title in site.videos else None

    monkeypatch.setattr(publishing, "load_credentials", lambda *_: object())
    monkeypatch.setattr(publishing, "upload_video", upload)
    monkeypatch.setattr(publishing, "uploaded_video_id", look)
    return site


def _upload(db, tmp_path, **kwargs) -> tuple[Episode, WorkTask]:
    from app.modules.publishing.service import start_publish_episode

    _c, _s, episode = _video(db, tmp_path, state="approved_for_upload")
    start_publish_episode(db, episode.id, privacy=kwargs.get("privacy", "private"), publish_at=kwargs.get("publish_at"))
    return episode, db.scalars(select(WorkTask).where(WorkTask.kind == "upload")).one()


@pytest.mark.parametrize("reachable", [True, False])
def test_worker_killed_during_an_upload_never_sends_it_twice(db, queued, me, tmp_path, youtube, reachable):
    episode, task = _upload(db, tmp_path)
    youtube.die_after_arrival = True
    queue.claim(db, "upload", DEAD)
    with pytest.raises(SystemExit):
        runner.run_claimed(task.id, DEAD)
    db.rollback()
    task = _fresh(db, task)
    task.status, task.worker = "running", DEAD  # a killed process writes nothing
    db.commit()
    youtube.die_after_arrival, youtube.reachable = False, reachable
    assert queue.recover(db) == 1
    queue.claim(db, "upload", me)
    ended = runner.run_claimed(task.id, me)
    assert youtube.videos == [youtube.videos[0]]  # sent once
    if not reachable:  # YouTube cannot say whether it arrived: do not send, and settle it on the retry
        assert ended == "failed" and "Not sent again" in _fresh(db, task).error
        youtube.reachable = True
        queue.act(db, task.id, "retry")
        queue.claim(db, "upload", me)
        ended = runner.run_claimed(task.id, me)
    assert ended == "done" and len(youtube.videos) == 1
    assert _fresh(db, episode).youtube_video_id == "yt1"


def test_running_upload_cannot_be_interrupted(db, queued, me, tmp_path, youtube):
    _episode, task = _upload(db, tmp_path)
    assert "pause" in queue.actions_for(task)  # still waiting: fine
    queue.claim(db, "upload", me)
    task = _fresh(db, task)
    assert queue.actions_for(task) == []
    with pytest.raises(AppError, match="cannot be interrupted"):
        queue.act(db, task.id, "stop")


def test_an_upload_whose_time_has_passed_is_not_sent(db, queued, me, tmp_path, youtube):
    _episode, task = _upload(db, tmp_path, privacy="scheduled", publish_at=utcnow() + timedelta(hours=1))
    task.payload = {**task.payload, "publish_at": (utcnow() - timedelta(minutes=5)).isoformat()}
    db.commit()
    queue.claim(db, "upload", me)
    assert runner.run_claimed(task.id, me) == "failed"
    assert youtube.videos == [] and "time passed" in _fresh(db, task).error


def test_pausing_a_waiting_upload_then_deleting_it_sends_nothing(db, queued, tmp_path, youtube):
    episode, task = _upload(db, tmp_path)
    queue.act(db, task.id, "pause")
    queue.act(db, task.id, "delete")
    job = db.scalars(select(PublishingJob).where(PublishingJob.episode_id == episode.id)).one()
    db.refresh(job)
    assert job.status == "failed" and youtube.videos == []


# ---------------------------------------------------------------- workers and periodic jobs

def test_host_runs_waiting_tasks_by_itself(db, queued, episode, monkeypatch):
    from app.modules.video_rendering import service as vr

    monkeypatch.setattr(vr, "execute_render", _finish_render)
    task = _render(db, episode)
    host = runner.Host(("heavy",), "test")
    host.start()
    try:
        assert _until(lambda: _fresh(db, task).status == "done")
        assert _until(lambda: (db.rollback() or db.get(WorkControl, "heavy", populate_existing=True)) is not None)
        assert is_alive(host.id)
    finally:
        assert host.stop(5)
    assert not is_alive(host.id)


def test_web_server_steps_aside_for_the_separate_worker():
    host = runner.web_host()
    assert host.active()
    lock = AliveLock("supervisor")
    assert lock.acquire()
    try:
        assert not host.active() and not AliveLock("supervisor").acquire()
    finally:
        lock.release()
    assert host.active()


def test_periodic_job_run_now_pause_and_resume(client, db, queued, me, monkeypatch):
    from app.workers import tasks
    from app.workers.celery_app import celery_app
    from app.workers.inline_scheduler import build_entries, claim
    from zoneinfo import ZoneInfo

    headers, ran = login(client), []
    monkeypatch.setattr(tasks, "backup_database_task", lambda: ran.append(1))
    assert client.post("/api/control-room/jobs/database-backup/run", headers=headers).status_code == 200
    task = db.scalars(select(WorkTask)).one()
    assert task.lane == "light" and queue.claim(db, "light", me)
    assert runner.run_claimed(task.id, me) == "done" and ran == [1]
    rows = client.post("/api/control-room/jobs/database-backup/pause", headers=headers).json()["periodic"]
    row = next(row for row in rows if row["name"] == "database-backup")
    assert row["paused"] and row["warning"] and row["next_run_at"] is None and row["status"] == "ok"
    schedule = build_entries(celery_app.conf.beat_schedule, celery_app)["database-backup"][0]
    later = utcnow() + timedelta(days=3)
    assert not claim(db, "database-backup", schedule, ZoneInfo("Asia/Kolkata"), later)
    client.post("/api/control-room/jobs/database-backup/resume", headers=headers)
    db.rollback()
    assert not db.get(ScheduledJobRun, "database-backup", populate_existing=True).paused


def test_failed_periodic_job_keeps_its_reason(db, queued, me, monkeypatch):
    from app.workers import tasks

    def broken():
        raise RuntimeError("disk full")

    monkeypatch.setattr(tasks, "backup_database_task", broken)
    task = queue.submit(db, "periodic", "database-backup")
    queue.claim(db, "light", me)
    assert runner.run_claimed(task.id, me) == "failed"
    task = _fresh(db, task)
    assert "disk full" in task.error and "Traceback" in task.log
    db.rollback()
    assert db.get(ScheduledJobRun, "database-backup", populate_existing=True).status == "failed"


# ---------------------------------------------------------------- the page

def test_only_the_administrator_gets_in(client, db):
    from app.modules.identity.service import create_user

    create_user(db, email="other@example.com", password="test-pass-2", full_name="Other", phone="+919000000001")
    db.commit()
    other, admin = login(client, "other@example.com", "test-pass-2"), login(client)
    for path in ("", "/system", "/production", "/schedule"):
        assert client.get(f"/api/control-room{path}", headers=other).status_code == 403
        assert client.get(f"/api/control-room{path}", headers=admin).status_code == 200
    assert client.post("/api/control-room/pause-all", headers=other).status_code == 403


def test_live_update_reaches_the_administrator_and_nobody_else(client, db, queued, episode):
    import asyncio
    from types import SimpleNamespace

    from app.realtime.events import EventType, build_event
    from app.realtime.manager import ConnectionManager

    async def send():
        manager, sent = ConnectionManager(), []
        for user in ("admin", "guest"):
            manager._by_user[user] = [SimpleNamespace(user_id=user, matches_topic=lambda _t: True)]
        manager.enqueue = lambda conn, wire: sent.append(conn.user_id) or True
        event = build_event(EventType.WORK_CHANGED, channel_id="*", entity_type="work_task", entity_id="1", payload={}, target_user_ids=["admin"])
        await manager.dispatch(event)
        await manager.dispatch(event.model_copy(update={"target_user_ids": None}))
        return sent

    assert asyncio.run(send()) == ["admin"]


def test_worker_events_reach_the_web_server_through_the_database(db):
    from app.realtime import outbox
    from app.realtime.events import build_event

    before = outbox.newest()
    outbox.write(build_event("render.completed", channel_id="c", entity_type="episode", entity_id="e", payload={"x": "y" * 20000}))
    (_number, event), = outbox._read(before)
    assert event["type"] == "render.completed" and len(event["payload"]["x"]) == 20000


def test_detail_shows_steps_and_the_page_shows_older_failures(client, db, queued, episode, tmp_path):
    headers, task = login(client), _render(db, episode)
    detail = client.get(f"/api/control-room/tasks/{task.id}", headers=headers).json()
    assert detail["place"] == 1 and detail["history"][0]["text"] == "Added" and detail["link"] == f"/production/{episode.id}"
    _c, _s, old = _video(db, tmp_path, state="qc_failed", key="old")
    page = client.get("/api/control-room", headers=headers).json()
    assert [row["link"] for row in page["older"]] == [f"/production/{old.id}"] and page["counts"]["failed"] == 1


def test_another_accounts_titles_are_hidden(db, queued, episode):
    from app.modules.control_room.service import task_out

    task = _render(db, episode)
    seen = task_out(db, task, set())
    assert seen["title"] == "Work of another account" and seen["link"] is None and "pause" in seen["actions"]


# ---------------------------------------------------------------- schedules

def _show(db, name, days, times=("13:00",), **values) -> Series:
    series = Series(channel_id=current_channel(db).id, name=name, schedule={"days": list(days), "times": list(times)}, **values)
    db.add(series)
    db.commit()
    return series


def test_clash_is_shown_and_taking_turns_solves_it(client, db):
    headers = login(client)
    a, b = _show(db, "A", (0, 2, 4, 6)), _show(db, "B", (0, 2, 4, 6))
    _show(db, "C", (1, 3))
    clash, = client.get("/api/control-room/schedule", headers=headers).json()["clashes"]
    assert clash["when"] == "Mon 13:00, Wed 13:00, Fri 13:00, Sun 13:00" and clash["can_take_turns"]
    body = {"first": str(a.id), "second": str(b.id)}
    client.post("/api/control-room/schedule/take-turns", json=body, headers=headers)
    assert _fresh(db, a).schedule["days"] == [0, 2, 4, 6]  # only shown so far
    client.post("/api/control-room/schedule/take-turns", json={**body, "save": True}, headers=headers)
    assert _fresh(db, a).schedule["days"] == [0, 4] and _fresh(db, b).schedule["days"] == [2, 6]
    assert client.get("/api/control-room/schedule", headers=headers).json()["clashes"] == []


def test_clash_over_the_end_of_the_week():
    found = schedules.clashes([("1", "A", "short", {"days": [6], "times": ["23:58"]}), ("2", "B", "long", {"days": [0], "times": ["00:01"]})])
    assert len(found) == 1 and not found[0]["can_take_turns"]


def test_preview_saves_nothing_and_off_keeps_the_days(client, db):
    headers, show = login(client), _show(db, "A", (0, 1))
    other = _show(db, "B", (6,), ("11:00",))
    plan = {"on": True, "days": [6], "times": ["11:00"], "check_script": True, "check_video": False, "source": "joined"}
    seen = client.post(f"/api/control-room/schedule/{show.id}/preview", json={"long": plan}, headers=headers).json()
    assert seen["shorts_a_week"] == 2 and seen["long_a_week"] == 1 and seen["clashes"][0]["when"] == "Sun 11:00"
    assert other.name in str(seen["clashes"]) and _fresh(db, show).long_schedule is None
    off = {"on": False, "days": [0, 1], "times": ["13:00"]}
    saved = client.put(f"/api/control-room/schedule/{show.id}", json={"short": off, "long": plan}, headers=headers).json()
    row = next(row for row in saved["shows"] if row["id"] == str(show.id))
    assert row["short"]["on"] is False and row["short"]["days"] == [0, 1] and _fresh(db, show).schedule is None
    assert row["long"]["on"] and row["long"]["check_video"] is False and row["long"]["check_script"] is True
    bad = client.put(f"/api/control-room/schedule/{show.id}", json={"short": {"on": True}}, headers=headers)
    assert bad.status_code == 422


def test_story_and_draft_runs_waiting_long_are_not_expired(db, queued):
    from app.modules.channels.topic_catalog import ensure_topic_catalog
    from app.modules.script_generation.jobs import _expire_stale, queue_draft, submit_draft
    from app.modules.stories.service import _expire_stale_runs, queue_story_run

    channel = current_channel(db)
    ensure_topic_catalog(db, channel)
    topics = db.scalars(select(TopicIdea)).all()
    draft, _ = queue_draft(db, topics[0].id)
    submit_draft(db, draft)
    story, _ = queue_story_run(db, topics[1].id)
    queue.submit(db, "story", str(story.id))
    for model in (ScriptDraftRun, StoryGenerationRun):
        db.execute(model.__table__.update().values(updated_at=utcnow() - timedelta(hours=9)))
    db.commit()
    _expire_stale(db, channel.id)
    _expire_stale_runs(db, channel.id)
    assert _fresh(db, draft).status == "queued" and _fresh(db, story).status == "queued"


def test_shows_that_never_meet_have_nothing_to_share():
    with pytest.raises(AppError, match="never on the same day"):
        schedules.turns({"days": [0, 4], "times": ["13:00"]}, {"days": [2, 6], "times": ["13:00"]})
