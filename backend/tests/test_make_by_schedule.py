"""Videos made by schedule: what is started for a publish time, when it waits for the owner, and what it never does."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.core.errors import AppError
from app.core.time import IST, as_utc, iso, utcnow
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


def _clock(hours: float) -> str:
    """A daily publish time this far from now, so that the tests do not depend on the time of day they run at."""
    return (utcnow() + timedelta(hours=hours)).astimezone(IST).strftime("%H:%M")


DAILY = {"days": [0, 1, 2, 3, 4, 5, 6], "times": [_clock(10)]}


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
    one, two = _show(db, 4), _show(db, 4, name="Bunty", first=4, schedule={**DAILY, "times": [_clock(11.5)]})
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

    series = _show(db, check_script=False, schedule={"days": DAILY["days"], "times": DAILY["times"]})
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
    channel, series = current_channel(db), _show(db, 8, schedule={"days": DAILY["days"], "times": DAILY["times"]})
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


def test_a_time_that_gave_up_gets_new_ideas_the_next_day(db, waiting):
    channel, series = current_channel(db), _show(db, 8, schedule={"days": DAILY["days"], "times": DAILY["times"]})
    planner.fill(db, channel)
    slot_id = _slots(db, series, "making")[-1].id
    fresh = lambda: db.get(ProductionSlot, slot_id, populate_existing=True)
    for _round in range(planner.MAX_IDEAS):
        _break_story(db, fresh(), "The story repeats an older one.")
        planner.fill(db, channel)
    slot = fresh()
    last, publish_at = slot.topic_id, as_utc(slot.publish_at)
    assert slot.status == "stuck" and "tomorrow" in slot.note
    slot.updated_at = utcnow() - timedelta(days=1)
    slot.publish_at = utcnow() + planner.LATEST - timedelta(minutes=5)
    db.commit()
    planner._advance(db, channel, series, fresh(), utcnow())
    assert fresh().status == "stuck" and fresh().topic_id == last and "tomorrow" not in fresh().note  # too close to its time
    slot = fresh()
    slot.updated_at, slot.publish_at = utcnow() - timedelta(days=1), publish_at
    db.commit()
    planner.fill(db, channel)
    assert fresh().status == "making" and fresh().tries == 0 and fresh().topic_id not in (None, last)
    _break_story(db, fresh(), "The story repeats an older one.")
    planner.fill(db, channel)
    assert fresh().status == "making" and fresh().tries == 1  # again up to MAX_IDEAS, not without end


def test_a_time_that_went_out_with_another_video_is_not_called_missed(db, waiting):
    channel, series = current_channel(db), _show(db)
    planner.fill(db, channel)
    slot = _slots(db, series, "making")[0]
    slot_id, slot.status, slot.topic_id, slot.publish_at = slot.id, "booked", None, utcnow() - timedelta(hours=1)
    db.commit()
    planner.fill(db, channel)
    assert db.get(ProductionSlot, slot_id, populate_existing=True).status == "booked"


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
    series.schedule = {**DAILY, "times": [_clock(12.75)]}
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


# ---------------------------------------------------------------- fully automatic

AUTO = {"check_script": False, "check_video": False}


@pytest.fixture
def sent(monkeypatch):
    """Uploads that are asked for; nothing goes to YouTube. `sent.error` makes the next one fail."""

    class Sent(list):
        error = ""

    calls = Sent()

    def fake(db, episode_id, *, privacy, publish_at, **_kw):
        if calls.error:
            raise AppError(calls.error, 409)
        episode = db.get(Episode, episode_id)
        calls.append((episode_id, privacy, as_utc(publish_at)))
        job = PublishingJob(channel_id=episode.channel_id, episode_id=episode_id, status="uploading", privacy=privacy, scheduled_for=publish_at)
        db.add(job)
        db.commit()
        return job

    monkeypatch.setattr("app.modules.publishing.service.start_publish_episode", fake)
    return calls


@pytest.fixture
def judged(monkeypatch):
    """The script check without a model: `judged.weak` holds how many scripts are still found weak."""
    from app.modules.script_generation import fallback, review

    template = fallback.build_template_script
    monkeypatch.setattr(fallback, "build_template_script", lambda *args: {**template(*args), "fact_claims": []})

    class Judge:
        weak, seen = 0, 0

    def judge(db, script, series, model):
        Judge.seen += 1
        ok = Judge.weak <= 0
        Judge.weak -= 1
        return {"ok": ok, "score": 7 if ok else 3, "wins": 0, "of": 0, "problems": [] if ok else ["The last line is not a joke."]}

    Judge.weak = Judge.seen = 0
    monkeypatch.setattr(review, "maybe_llm", lambda task: object())
    monkeypatch.setattr(review, "judge", judge)
    return Judge


def _finish(db, slot, **report) -> Episode:
    episode = db.scalars(select(Episode).where(Episode.topic_id == slot.topic_id).order_by(Episode.created_at.desc())).first()
    episode.state, episode.qc_report, episode.updated_at = "qc_passed", {"passed": True, **report}, utcnow() - timedelta(hours=5)
    db.commit()
    return episode


def _auto(db, rendered, ideas=6, **extra):
    """A fully automatic show whose coming videos are all finished."""
    series = _show(db, ideas, **AUTO, **extra)
    planner.fill(db, current_channel(db))
    slots = [slot for slot in _slots(db, series) if slot.topic_id]
    for slot in slots:
        _finish(db, slot)
    return series, slots


def _at(slot, **before):
    return as_utc(slot.publish_at) - timedelta(**before)


def test_a_fully_automatic_show_goes_from_idea_to_youtube_alone(db, rendered, judged, sent):
    series, slots = _auto(db, rendered)
    assert len(rendered) == len(slots) >= 2 and judged.seen == len(slots), [(slot.status, slot.note) for slot in slots]
    planner.fill(db, current_channel(db))
    assert not sent or as_utc(slots[0].publish_at) - utcnow() < planner.SEND_BEFORE
    last = _slots(db, series)[-1]
    assert last.status == "leaving" and "you can stop it" in last.note
    planner.fill(db, current_channel(db), _at(last, hours=11))
    last = db.get(ProductionSlot, last.id, populate_existing=True)
    episode = db.scalars(select(Episode).where(Episode.topic_id == last.topic_id)).one()
    assert (episode.id, "scheduled", as_utc(last.publish_at)) in sent and last.status == "booked"
    before = len(sent)
    planner.fill(db, current_channel(db), _at(last, hours=10))
    assert len([row for row in sent if row[0] == episode.id]) == 1 and len(sent) == before


def test_a_weak_script_is_written_again_then_replaced(db, rendered, judged):
    judged.weak = 1
    series = _show(db, **AUTO)
    planner.fill(db, current_channel(db))
    first = [slot for slot in _slots(db, series) if slot.topic_id][0]
    scripts = db.scalars(select(Script).where(Script.topic_id == first.topic_id).order_by(Script.created_at)).all()
    assert [row.status for row in scripts] == ["rejected", "approved"], first.note


def test_ideas_with_only_weak_scripts_are_given_up(db, rendered, judged):
    judged.weak = 99
    series = _show(db, **AUTO)
    planner.fill(db, current_channel(db))
    assert not rendered
    slot = max(_slots(db, series), key=lambda row: row.tries)
    assert slot.status == "stuck" and planner.TOO_WEAK in slot.note


def test_stop_keeps_a_finished_video_here_until_it_may_go(client, db, rendered, judged, sent):
    series, _slots_ = _auto(db, rendered)
    planner.fill(db, current_channel(db))
    last = _slots(db, series, "leaving")[-1]
    head = login(client)
    out = client.post(f"/api/control-room/production/{last.id}/hold", headers=head)
    assert out.status_code == 200, out.text
    held = db.scalars(select(Episode).where(Episode.topic_id == last.topic_id)).one()
    last = db.get(ProductionSlot, last.id, populate_existing=True)
    assert last.status == "ready" and "stopped" in last.note
    for hours in (11, 2):  # its time goes to another finished video; this one stays
        planner.fill(db, current_channel(db), _at(last, hours=hours))
    assert held.id not in [row[0] for row in sent]
    last = db.scalars(select(ProductionSlot).where(ProductionSlot.topic_id == held.topic_id).execution_options(populate_existing=True)).one()
    out = client.post(f"/api/control-room/production/{last.id}/release", headers=head)
    assert out.status_code == 200, out.text
    planner.fill(db, current_channel(db), _at(last, hours=2))
    assert held.id in [row[0] for row in sent]
    assert client.post(f"/api/control-room/production/{last.id}/hold", headers=head).status_code == 409


def test_a_video_with_a_warning_waits_but_a_repeated_narrator_does_not(db, rendered, judged, sent):
    series, slots = _auto(db, rendered)
    doubtful = _finish(db, slots[-1], warnings=["Scene 2 picture check 25/100"])
    _finish(db, slots[-2], warnings=["Repeats a recent video: Same narrator voice"])
    planner.fill(db, current_channel(db))
    rows = _slots(db, series)
    assert rows[-1].status == "ready" and "warning" in rows[-1].note and rows[-2].status in ("leaving", "booked")
    planner.fill(db, current_channel(db), _at(rows[-1], hours=3))
    assert doubtful.id not in [row[0] for row in sent]


def test_a_late_video_gives_time_to_stop_it_and_nothing_leaves_at_the_last_minute(db, rendered, judged, sent):
    series, slots = _auto(db, rendered)
    slot = slots[-1]
    episode = db.scalars(select(Episode).where(Episode.topic_id == slot.topic_id)).one()
    episode.updated_at = _at(slot, hours=4)
    db.commit()
    assert planner.send_time(slot, episode) == _at(slot, hours=3)
    episode.updated_at = _at(slot, minutes=50)
    assert planner.send_time(slot, episode) == _at(slot, minutes=45)
    db.rollback()
    seen = planner.look(db, slot)
    assert seen.kind == "leaving" and not planner._may_send(db, slot, seen, _at(slot, minutes=20))


def test_a_failed_upload_is_tried_again_only_every_hour(db, rendered, judged, sent):
    series, slots = _auto(db, rendered)
    slot = slots[-1]
    sent.error = "Sign in to YouTube again."
    for minutes in (0, 5, 10):
        planner.fill(db, current_channel(db), _at(slot, hours=6) + timedelta(minutes=minutes))
    slot = db.get(ProductionSlot, slot.id, populate_existing=True)
    topic = db.get(TopicIdea, slot.topic_id)
    assert slot.status == "stuck" and "Sign in to YouTube" in slot.note
    assert topic.automation["sent_at"] == iso(_at(slot, hours=6))
    sent.error = ""
    planner.fill(db, current_channel(db), _at(slot, hours=4))
    assert as_utc(slot.publish_at) in [row[2] for row in sent]


def test_a_time_without_a_video_takes_the_next_finished_one(db, rendered, judged, sent):
    series, slots = _auto(db, rendered)
    near, later = slots[-2], slots[-1]
    episode = db.scalars(select(Episode).where(Episode.topic_id == near.topic_id)).one()
    episode.state = "rendering"
    db.commit()
    unfinished, spare = near.topic_id, later.topic_id
    planner.fill(db, current_channel(db), _at(near, hours=13))
    near, later = (db.get(ProductionSlot, row.id, populate_existing=True) for row in (near, later))
    assert (near.topic_id, later.topic_id) == (spare, unfinished)


def test_a_show_with_few_times_still_has_a_spare(db, rendered, judged):
    today = utcnow().astimezone(planner.IST).weekday()
    days = sorted({(today + 1) % 7, (today + 5) % 7})
    series, slots = _auto(db, rendered, schedule={"days": days, "times": ["13:00"]})
    assert len(slots) == 2


def test_a_script_the_owner_took_back_is_left_alone(client, db, rendered, judged):
    series, slots = _auto(db, rendered)
    script = _script(db, slots[-1])
    head = login(client)
    out = client.post(f"/api/episodes/{_episode(db, script).id}/send-back", headers=head)
    assert out.status_code == 200, out.text
    count = len(rendered)
    planner.fill(db, current_channel(db))
    db.expire_all()
    assert db.get(Script, script.id).status == "draft" and len(rendered) == count
    assert "sent it back" in _slots(db, series)[-1].note


def _episode(db, script) -> Episode:
    return db.scalars(select(Episode).where(Episode.script_id == script.id)).one()


def test_the_inbox_holds_only_what_needs_the_owner(db, rendered, judged, sent):
    from app.modules.autopilot.inbox import build_inbox

    series, slots = _auto(db, rendered)
    planner.fill(db, current_channel(db))
    items = build_inbox(db, current_channel(db))["items"]
    assert not [row for row in items if row["type"] in ("review_video", "approve_script")]
    _finish(db, slots[-1], warnings=["Scene 2 picture check 25/100"])
    items = build_inbox(db, current_channel(db))["items"]
    assert [row["type"] for row in items if row["type"] == "review_video"] == ["review_video"]


def test_older_finished_videos_never_leave_by_themselves(db, rendered, judged, sent):
    series, _made = _auto(db, rendered, ideas=1)
    channel = current_channel(db)
    topic = TopicIdea(channel_id=channel.id, series_id=series.id, cluster_key="old", title="An old one", angle="x", status="scripted", source_urls=[])
    db.add(topic)
    db.flush()
    script = Script(channel_id=channel.id, topic_id=topic.id, status="approved", title="An old one", narration="x", payload={})
    db.add(script)
    db.flush()
    old = Episode(channel_id=channel.id, script_id=script.id, topic_id=topic.id, state="qc_passed", format="short", qc_report={"passed": True})
    db.add(old)
    db.commit()
    for slot in _slots(db, series):
        planner.fill(db, channel, _at(slot, hours=2))
    assert old.id not in [row[0] for row in sent]


def test_a_good_enough_script_is_measured_by_mark_and_comparisons():
    from app.modules.script_generation.review import good_enough

    assert not good_enough(4, 0, 4) and good_enough(5, 1, 4) and good_enough(4, 4, 4) and good_enough(6, 0, 4)
    assert good_enough(5, 0, 0) and not good_enough(4, 0, 0)


def test_videos_that_wait_for_the_owner_do_not_stop_the_show(db, rendered, judged, sent):
    series, slots = _auto(db, rendered, ideas=8)
    for slot in slots:
        _finish(db, slot, warnings=["Scene 2 picture check 25/100"])
    planner.fill(db, current_channel(db), _at(slots[-1], hours=-1))  # all their times have passed
    coming = [slot for slot in _slots(db, series) if as_utc(slot.publish_at) > as_utc(slots[-1].publish_at)]
    assert coming and not {slot.topic_id for slot in coming} & {slot.topic_id for slot in slots}
    assert any(slot.topic_id for slot in coming) and not sent


def test_a_devotional_script_is_judged_by_its_mark(db):
    import json
    from types import SimpleNamespace

    from app.modules.script_generation import review

    series = _show(db, 1, nature="mixed")
    topic = db.scalars(select(TopicIdea).where(TopicIdea.series_id == series.id)).one()
    script = Script(channel_id=series.channel_id, topic_id=topic.id, title="x", narration="x", payload={"scenes": [{"lines": [{"speaker": "narrator", "text": "x"}]}]})
    for score, ok in ((9, True), (3, False)):
        reply = json.dumps({"wrong": ["a small doubt"], "lesson": "Be kind", "score": score})
        model = SimpleNamespace(complete=lambda *_a, **_k: SimpleNamespace(text=reply, input_tokens=1, output_tokens=1, model="m", provider="ollama"))
        assert review.judge(db, script, series, model)["ok"] is ok


def test_a_fully_automatic_show_about_known_events_asks_nobody(db, rendered, judged):
    series = _show(db, 3, nature="mixed", **AUTO)
    last = db.scalars(select(TopicIdea).where(TopicIdea.series_id == series.id).order_by(TopicIdea.first_seen_at.desc())).first()
    last.status = "accepted"
    db.commit()
    planner.fill(db, current_channel(db))
    slots = [slot for slot in _slots(db, series) if slot.topic_id]
    assert len(slots) >= 2 and slots[0].topic_id == last.id  # the accepted one goes first
