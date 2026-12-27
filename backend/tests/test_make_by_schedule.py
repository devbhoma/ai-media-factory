"""Videos made by schedule: what is started for a publish time, when it waits for the owner, and what it never does."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.core.time import as_utc, utcnow
from app.models import Episode, ProductionSlot, PublishingJob, Script, ScriptDraftRun, Series, Story, StoryGenerationRun, TopicIdea, WorkTask
from app.modules.autopilot.release import hold_reasons, next_publish_slot
from app.modules.channels.service import current_channel
from app.modules.control_room import planner, schedules
from app.modules.work import queue
from app.modules.work.handlers import STOPPED
from tests.conftest import login
from tests.test_series import _series

IDEAS = ("Why do cats sleep all day", "How does a kite stay up", "Who paints the rainbow", "Where does the moon go",
         "What makes bread rise", "Why is the sea salty", "How do magnets pull", "Can plants hear music")
DAILY = {"days": [0, 1, 2, 3, 4, 5, 6], "times": ["18:30"]}


@pytest.fixture
def rendered(monkeypatch):
    """A render that is asked for, but does nothing: the video stays "being made"."""
    from app.modules.video_rendering import service as vr

    calls = []
    monkeypatch.setattr(vr, "execute_render", lambda episode_id, started_at=None: calls.append(episode_id))
    return calls


def _show(db, ideas=6, *, make=True, name="Chiku Ke Sawal", first=0, **extra) -> Series:
    channel = current_channel(db)
    made = _series(db, channel, name=name, language="en", content_nature=extra.pop("nature", "fiction"))
    series = db.get(Series, uuid.UUID(made["id"]) if isinstance(made, dict) else made.id)
    series.schedule = extra.pop("schedule", DAILY)
    series.automation = {"short": {"make": make, "check_script": True, "check_video": True, **extra}}
    for number, title in enumerate(IDEAS[first:first + ideas]):
        db.add(TopicIdea(channel_id=channel.id, series_id=series.id, cluster_key=f"{name}-{number}", title=title, angle=f"{title}, told as a small adventure.",
                         status="new", source_urls=[], first_seen_at=utcnow() - timedelta(hours=9 - number)))
    db.commit()
    return series


def _slots(db, series, *statuses):
    db.expire_all()
    rows = db.scalars(select(ProductionSlot).where(ProductionSlot.series_id == series.id).order_by(ProductionSlot.publish_at)).all()
    return [row for row in rows if not statuses or row.status in statuses]


def _script(db, slot) -> Script:
    return db.scalars(select(Script).where(Script.topic_id == slot.topic_id).order_by(Script.created_at.desc())).first()


def _count(db, model) -> int:
    return db.scalar(select(func.count()).select_from(model))


@pytest.fixture
def waiting(monkeypatch):
    """Tasks wait for a worker instead of running at once."""
    monkeypatch.setattr(queue, "queue_mode", lambda: "queue")


def test_nothing_starts_unless_the_show_makes_its_own_videos(db):
    series = _show(db, make=False)
    assert planner.fill(db, current_channel(db)) == {}
    assert not _slots(db, series) and _count(db, StoryGenerationRun) == 0


def test_three_days_are_filled_up_to_the_script_and_only_once(db):
    series = _show(db)
    planner.fill(db, current_channel(db))
    slots = _slots(db, series)
    assert len(slots) in (3, 4) and as_utc(slots[-1].publish_at) <= utcnow() + planner.LEAD
    mine = _slots(db, series, "yours")
    assert len(mine) >= 2, [(s.status, s.note) for s in slots]
    for slot in mine:
        assert _script(db, slot).status == "draft"  # nothing approved without the owner
        left = db.scalars(select(Story.status).where(Story.topic_id == slot.topic_id)).all()
        assert "draft" not in left and left.count("approved") == 1  # no story waits to be chosen
    before = (_count(db, StoryGenerationRun), _count(db, Script), _count(db, ScriptDraftRun))
    planner.fill(db, current_channel(db))
    planner.fill(db, current_channel(db))
    assert (_count(db, StoryGenerationRun), _count(db, Script), _count(db, ScriptDraftRun)) == before
    assert _count(db, PublishingJob) == 0


def test_two_shows_do_not_share_ideas(db):
    one, two = _show(db, 4), _show(db, 4, name="Bunty", first=4, schedule={**DAILY, "times": ["20:00"]})
    planner.fill(db, current_channel(db))
    for series in (one, two):
        assert all(db.get(TopicIdea, slot.topic_id).series_id == series.id for slot in _slots(db, series) if slot.topic_id)
    used = [slot.topic_id for series in (one, two) for slot in _slots(db, series) if slot.topic_id]
    assert len(used) == len(set(used)) >= 4


def test_approving_the_script_makes_the_video_and_nothing_is_published(client, db, rendered):
    series = _show(db)
    planner.fill(db, current_channel(db))
    slot = _slots(db, series, "yours")[0]
    script = _script(db, slot)
    out = client.post(f"/api/scripts/{script.id}/approve", headers=login(client), json={"facts_acknowledged": True})
    assert out.status_code == 200, out.text
    assert len(rendered) == 1
    db.expire_all()
    episode = db.scalars(select(Episode).where(Episode.script_id == script.id)).one()
    assert episode.state == "rendering"
    episode.state = "qc_passed"
    db.commit()
    planner.fill(db, current_channel(db))
    slot = db.get(ProductionSlot, slot.id, populate_existing=True)
    assert slot.status == "ready" and _count(db, PublishingJob) == 0
    channel = current_channel(db)
    channel.automation = {"enabled": True, "auto_publish": True}
    db.commit()
    assert any("schedule" in reason for reason in hold_reasons(db, channel, episode))  # not even with the old autopilot on


def test_a_script_the_owner_need_not_check_goes_on_unless_it_is_doubtful(db, rendered, monkeypatch):
    import app.modules.new_video.service as nv

    series = _show(db, check_script=False, schedule={"days": DAILY["days"], "times": ["18:30"]})
    monkeypatch.setattr(nv, "render_blockers", lambda script: ["It states facts: check them before it is approved."])
    planner.fill(db, current_channel(db))
    slot = _slots(db, series, "yours")[0]
    assert "facts" in slot.note and not rendered
    planner.fill(db, current_channel(db))
    assert _script(db, slot).status == "draft" and not rendered


def test_a_show_about_known_events_only_uses_accepted_ideas(db):
    series = _show(db, nature="mixed")
    planner.fill(db, current_channel(db))
    assert {slot.status for slot in _slots(db, series)} == {"stuck"} and _count(db, StoryGenerationRun) == 0
    assert "accepted" in _slots(db, series)[0].note
    idea = db.scalars(select(TopicIdea).where(TopicIdea.series_id == series.id).order_by(TopicIdea.first_seen_at.desc())).first()
    idea.status = "accepted"
    db.commit()
    planner.fill(db, current_channel(db))
    assert [slot.topic_id for slot in _slots(db, series, "yours", "making")] == [idea.id]


def test_no_idea_is_said_and_picked_up_later(db):
    series = _show(db, 0)
    planner.fill(db, current_channel(db))
    assert _slots(db, series)[-1].note == planner.NO_IDEA
    assert planner.stuck(db, current_channel(db)) == len(_slots(db, series, "stuck"))
    db.add(TopicIdea(channel_id=series.channel_id, series_id=series.id, cluster_key="late", title=IDEAS[0], angle=IDEAS[0], status="new", source_urls=[]))
    db.commit()
    planner.fill(db, current_channel(db))
    assert len(_slots(db, series, "yours")) == 1


def test_a_booked_time_is_left_alone_and_its_own_video_moves_on(db, waiting):
    channel, series = current_channel(db), _show(db)
    planner.fill(db, channel)
    first = _slots(db, series, "making")[0]
    idea, taken = first.topic_id, [slot.topic_id for slot in _slots(db, series)]
    # The owner books a video of their own for the first time.
    script = Script(channel_id=channel.id, topic_id=db.scalars(select(TopicIdea.id).where(TopicIdea.id.not_in(taken))).first(),
                    status="approved", title="Mine", narration="x", payload={})
    db.add(script)
    db.flush()
    episode = Episode(channel_id=channel.id, script_id=script.id, topic_id=script.topic_id, state="scheduled", format="short", youtube_video_id="abc")
    db.add(episode)
    db.flush()
    db.add(PublishingJob(channel_id=channel.id, episode_id=episode.id, status="uploaded", youtube_video_id="abc", scheduled_for=first.publish_at))
    db.commit()
    planner.fill(db, channel)
    first = db.get(ProductionSlot, first.id, populate_existing=True)
    assert first.status == "booked"
    assert db.get(TopicIdea, idea).status != "dismissed" and db.scalars(select(StoryGenerationRun).where(StoryGenerationRun.topic_id == idea)).one()
    before = _count(db, StoryGenerationRun)
    planner.fill(db, channel, utcnow() + timedelta(days=1))  # a day later there is a new empty time: the video goes there
    homes = [slot for slot in _slots(db, series) if slot.topic_id == idea]
    assert len(homes) == 1 and homes[0].publish_at > first.publish_at and _count(db, StoryGenerationRun) == before


def test_unread_scripts_move_on_instead_of_piling_up(db):
    channel, series = current_channel(db), _show(db, 8)
    planner.fill(db, channel)
    scripts = _count(db, Script)
    for day in (1, 2, 3, 4, 5):
        planner.fill(db, channel, utcnow() + timedelta(days=day))
    assert _count(db, Script) <= scripts + 1  # one more only when the window had an extra time
    assert _slots(db, series, "missed")
    owned = [slot.topic_id for slot in _slots(db, series) if slot.topic_id]
    assert len(owned) == len(set(owned))


def _break_story(db, slot, error):
    run = db.scalars(select(StoryGenerationRun).where(StoryGenerationRun.topic_id == slot.topic_id)).one()
    task = db.scalars(select(WorkTask).where(WorkTask.kind == "story", WorkTask.ref_id == str(run.id))).one()
    run.status, run.error, task.status, task.error = "failed", error, "failed", error
    db.commit()
    return run


def test_an_idea_that_fails_is_replaced_then_the_owner_is_asked(db, waiting):
    channel, series = current_channel(db), _show(db, 8, schedule={"days": DAILY["days"], "times": ["18:30"]})
    planner.fill(db, channel)
    slot = _slots(db, series, "making")[-1]
    tried = {slot.topic_id}
    for _round in range(planner.MAX_IDEAS):
        _break_story(db, db.get(ProductionSlot, slot.id, populate_existing=True), "The story repeats an older one.")
        planner.fill(db, channel)
        tried.add(db.get(ProductionSlot, slot.id, populate_existing=True).topic_id)
    slot = db.get(ProductionSlot, slot.id, populate_existing=True)
    assert slot.status == "stuck" and slot.tries == planner.MAX_IDEAS == len(tried) and "3 ideas" in slot.note
    runs = _count(db, StoryGenerationRun)
    planner.fill(db, channel)
    assert db.get(ProductionSlot, slot.id, populate_existing=True).tries == planner.MAX_IDEAS and _count(db, StoryGenerationRun) == runs
    planner.act(db, channel, slot.id, "another")
    slot = db.get(ProductionSlot, slot.id, populate_existing=True)
    assert slot.status == "making" and slot.tries == 0 and slot.topic_id not in tried


def test_when_the_ai_is_off_the_idea_is_kept_and_tried_again_later(db, waiting):
    channel, series = current_channel(db), _show(db)
    planner.fill(db, channel)
    slot = _slots(db, series, "making")[-1]
    idea, error = slot.topic_id, "The local AI could not be reached. Connection refused."
    if not queue.is_passing(error):
        error = "Connection refused"
    run = _break_story(db, slot, error)
    planner.fill(db, channel)
    slot = db.get(ProductionSlot, slot.id, populate_existing=True)
    assert slot.topic_id == idea and slot.status == "stuck" and "every hour" in slot.note
    run = db.get(StoryGenerationRun, run.id, populate_existing=True)
    run.updated_at = utcnow() - timedelta(hours=2)
    db.commit()
    planner.fill(db, channel)
    slot = db.get(ProductionSlot, slot.id, populate_existing=True)
    assert slot.topic_id == idea and slot.status == "making"


def test_what_the_owner_stopped_stays_stopped(db, waiting):
    channel, series = current_channel(db), _show(db)
    planner.fill(db, channel)
    slot = _slots(db, series, "making")[-1]
    idea = slot.topic_id
    _break_story(db, slot, STOPPED)
    runs = _count(db, StoryGenerationRun)
    planner.fill(db, channel)
    slot = db.get(ProductionSlot, slot.id, populate_existing=True)
    assert slot.status == "stuck" and slot.topic_id == idea and _count(db, StoryGenerationRun) == runs
    planner.act(db, channel, slot.id, "retry")
    slot = db.get(ProductionSlot, slot.id, populate_existing=True)
    assert slot.status == "making" and slot.topic_id == idea


@pytest.mark.parametrize("how", ["stop", "delete"])
def test_a_stopped_or_deleted_render_does_not_come_back_by_itself(client, db, waiting, how):
    channel, series = current_channel(db), _show(db)
    planner.fill(db, channel)
    slot = _slots(db, series, "making")[0]
    # Its script is written and approved.
    script = Script(channel_id=channel.id, topic_id=slot.topic_id, status="approved", title="Ready", narration="x",
                    payload={"chapters": [1]}, facts_acknowledged=True)
    db.add(script)
    db.flush()
    episode = Episode(channel_id=channel.id, script_id=script.id, topic_id=slot.topic_id, state="script_approved", format="short")
    db.add(episode)
    db.commit()
    planner.fill(db, channel)
    task = queue.open_task(db, "render", episode.id)
    assert task is not None and task.priority < 10  # behind what the owner starts
    if how == "stop":
        queue.act(db, task.id, "pause", None)
        queue.act(db, task.id, "stop", None)
    else:
        queue.act(db, task.id, "delete", None)
    planner.fill(db, channel)
    slot = db.get(ProductionSlot, slot.id, populate_existing=True)
    assert queue.open_task(db, "render", episode.id) is None and slot.status == "stuck"
    planner.act(db, channel, slot.id, "retry")
    assert queue.open_task(db, "render", episode.id) is not None


def test_leave_empty_moves_the_video_and_use_fills_it_again(db, waiting):
    channel, series = current_channel(db), _show(db)
    planner.fill(db, channel)
    slot = _slots(db, series, "making")[0]
    idea = slot.topic_id
    planner.act(db, channel, slot.id, "skip")
    planner.fill(db, channel)
    slot = db.get(ProductionSlot, slot.id, populate_existing=True)
    assert slot.status == "skipped" and db.scalar(select(func.count()).select_from(ProductionSlot).where(ProductionSlot.topic_id == idea)) == 1
    planner.act(db, channel, slot.id, "use")
    slot = db.get(ProductionSlot, slot.id, populate_existing=True)
    assert slot.status == "making" and slot.topic_id


def test_another_idea_puts_the_script_away(db):
    channel, series = current_channel(db), _show(db)
    planner.fill(db, channel)
    slot = _slots(db, series, "yours")[0]
    old, script = slot.topic_id, _script(db, slot)
    planner.act(db, channel, slot.id, "another")
    slot = db.get(ProductionSlot, slot.id, populate_existing=True)
    assert db.get(Script, script.id, populate_existing=True).status == "rejected" and db.get(TopicIdea, old).status == "dismissed"
    assert slot.topic_id not in (None, old)


def test_a_daily_limit_keeps_the_idea(db):
    channel, series = current_channel(db), _show(db)
    channel.automation = {"daily_story_cap": 1}
    db.commit()
    planner.fill(db, channel)
    assert {slot.status for slot in _slots(db, series)} == {"stuck"} and "cap" in _slots(db, series)[-1].note.lower()
    kept = [slot.topic_id for slot in _slots(db, series)]
    channel.automation = {}
    db.commit()
    planner.fill(db, channel)
    slots = _slots(db, series)
    assert [slot.topic_id for slot in slots] == kept and any(slot.status == "yours" for slot in slots)


def test_changed_days_drop_the_old_times(db, waiting):
    channel, series = current_channel(db), _show(db)
    planner.fill(db, channel)
    ideas = {slot.topic_id for slot in _slots(db, series) if slot.topic_id}
    series = db.get(Series, series.id)
    series.schedule = {**DAILY, "times": ["21:15"]}
    db.commit()
    planner.fill(db, channel)
    planner.fill(db, channel)
    slots = _slots(db, series)
    assert ideas <= {slot.topic_id for slot in slots}  # started work is not lost


def test_the_old_autopilot_steps_aside(db, monkeypatch):
    from app.modules.automation import service as autopilot

    channel, _series_row = current_channel(db), _show(db)
    channel.automation = {"enabled": True, "run_hour_ist": 0}
    db.commit()
    ran = []
    monkeypatch.setattr(autopilot, "execute_run", lambda db, run_id: ran.append(run_id))
    autopilot.scheduled_run_all()
    assert not ran


def test_the_page_shows_and_steers_it(client, db):
    headers, series = login(client), _show(db, make=False)
    plan = {"on": True, "days": DAILY["days"], "times": DAILY["times"], "check_script": True, "check_video": True, "make": True}
    saved = client.put(f"/api/control-room/schedule/{series.id}", headers=headers, json={"short": plan})
    assert saved.status_code == 200, saved.text
    row = next(show for show in saved.json()["shows"] if show["id"] == str(series.id))
    assert row["short"]["make"] is True and row["long"]["make"] is False
    slots = [slot for slot in client.get("/api/control-room/production", headers=headers).json()["slots"] if slot["show"]["id"] == str(series.id)]
    work = next(slot["work"] for slot in slots if slot["work"] and slot["work"]["status"] == "yours")
    assert work["href"].startswith("/scripts/") and work["steps_done"] == 2 and work["actions"] == ["another", "skip"]
    assert slots[-1]["work"] is None and slots[-1]["makes_itself"]  # still too far away
    assert client.post(f"/api/control-room/production/{work['id']}/retry", headers=headers).status_code == 409
    assert client.post(f"/api/control-room/production/{work['id']}/skip", headers=headers).status_code == 200
    assert client.post(f"/api/control-room/production/{uuid.uuid4()}/skip", headers=headers).status_code == 404


def test_songs_cannot_make_themselves(client, db):
    from app.modules.video_rendering.jungle_band.episode import SHOW

    series = _show(db, 0, make=False, name=SHOW)
    plan = {"on": True, **DAILY, "make": True}
    assert client.put(f"/api/control-room/schedule/{series.id}", headers=login(client), json={"short": plan}).status_code == 422
    series.automation = {"short": {"make": True}}
    assert not schedules.makes_itself(series)


def test_the_ready_video_is_offered_its_own_time(db):
    channel, series = current_channel(db), _show(db)
    planner.fill(db, channel)
    first = _slots(db, series)[0]
    assert next_publish_slot(db, channel, series=series) == as_utc(first.publish_at)
