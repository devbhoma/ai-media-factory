"""A show has its own days and times; the scheduler, the calendar and the inbox use them."""

from datetime import datetime, timedelta, timezone

import pytest

from app.core.errors import AppError
from app.core.time import IST
from app.models import PublishingJob, Series
from app.modules.autopilot import release
from app.modules.autopilot.show_schedule import describe, empty_slots, normalize_schedule, upcoming_slots
from app.modules.channels.service import current_channel
from tests.test_autopilot import _auth, _autopilot, _video


def _now():
    # Friday 25 Dec 2026, 10:00 IST
    return datetime(2026, 12, 25, 10, 0, tzinfo=IST).astimezone(timezone.utc)


def test_schedule_is_checked_and_described():
    assert normalize_schedule(None) is None and normalize_schedule({"days": [], "times": []}) is None
    assert normalize_schedule({"days": [4, 0, 0, 2], "times": ["13:00", "9:30"]}) == {"days": [0, 2, 4], "times": ["09:30", "13:00"]}
    for bad in ({"days": [1]}, {"times": ["13:00"]}, {"days": [7], "times": ["13:00"]}, {"days": [1], "times": ["25:00"]}):
        with pytest.raises(AppError):
            normalize_schedule(bad)
    assert describe({"days": [0, 2, 4, 6], "times": ["13:00"]}) == "Mon, Wed, Fri, Sun at 13:00"
    assert describe({"days": list(range(7)), "times": ["19:00"]}) == "Every day at 19:00"


def test_a_show_picks_its_own_days_and_time(db):
    channel = current_channel(db)
    _autopilot(db, channel, publish_slots_ist=["19:00"])
    bhakti = Series(channel_id=channel.id, name="Bhakti", schedule={"days": [0, 2, 4, 6], "times": ["13:00"]})
    db.add(bhakti)
    db.commit()
    now = _now()
    # Friday 10:00: the show's 13:00 slot today; the channel's own slot is 19:00.
    assert release.next_publish_slot(db, channel, now, series=bhakti).astimezone(IST).strftime("%a %H:%M") == "Fri 13:00"
    assert release.next_publish_slot(db, channel, now).astimezone(IST).strftime("%a %H:%M") == "Fri 19:00"
    # The next ones skip Saturday, then Sunday, Monday, Wednesday.
    days = [release.next_publish_slot(db, channel, now, skip=i, series=bhakti).astimezone(IST).strftime("%a") for i in range(4)]
    assert days == ["Fri", "Sun", "Mon", "Wed"]


def test_release_books_the_shows_slot(db, tmp_path):
    channel, script, episode = _video(db, tmp_path, state="qc_passed", key="sched")
    _autopilot(db, channel, publish_slots_ist=["19:00"])
    series = Series(channel_id=channel.id, name="Squad", schedule={"days": [1, 3, 5], "times": ["13:00"]})
    db.add(series)
    db.flush()
    from app.models import TopicIdea
    db.get(TopicIdea, script.topic_id).series_id = series.id
    db.commit()
    assert release.show_of(db, episode).id == series.id
    slot = release.next_publish_slot(db, channel, series=release.show_of(db, episode)).astimezone(IST)
    assert slot.weekday() in (1, 3, 5) and (slot.hour, slot.minute) == (13, 0)


def test_empty_slots_are_listed_and_a_booking_fills_one(db, tmp_path):
    channel, script, episode = _video(db, tmp_path, state="approved_for_upload", key="gaps")
    _autopilot(db, channel, publish_slots_ist=["19:00"])
    series = Series(channel_id=channel.id, name="Daily", schedule={"days": list(range(7)), "times": ["19:00"]})
    db.add(series)
    db.commit()
    now = _now()
    slots = upcoming_slots(db, channel, series, 3, now)
    assert [s["weekday"] for s in slots] == ["Fri", "Sat", "Sun"] and not any(s["booked"] for s in slots)
    when = datetime(2026, 12, 26, 19, 0, tzinfo=IST).astimezone(timezone.utc)
    db.add(PublishingJob(episode_id=episode.id, channel_id=channel.id, status="uploaded", privacy="scheduled",
                         scheduled_for=when, youtube_video_id="y"))
    db.commit()
    booked = {s["weekday"]: s["booked"] for s in upcoming_slots(db, channel, series, 3, now)}
    assert booked == {"Fri": False, "Sat": True, "Sun": False}
    gaps = empty_slots(db, channel, 3, now)
    assert gaps[0]["show"]["name"] == "Daily" and len(gaps[0]["slots"]) == 2
    # A show without a schedule is never reported.
    db.add(Series(channel_id=channel.id, name="No rule"))
    db.commit()
    assert [g["show"]["name"] for g in empty_slots(db, channel, 3, now)] == ["Daily"]


def test_schedule_through_the_api_and_the_inbox(client, db):
    headers = _auth(client)
    created = client.post("/api/series", headers=headers, json={"name": "Show", "schedule": {"days": [0, 3], "times": ["13:00"]}})
    assert created.status_code == 201, created.text
    series = created.json()
    assert series["schedule"] == {"days": [0, 3], "times": ["13:00"]}
    page = client.get(f"/api/series/{series['id']}/schedule?days=10", headers=headers).json()
    assert page["rule"] == "Mon, Thu at 13:00" and len(page["slots"]) >= 2 and not page["slots"][0]["booked"]
    cleared = client.patch(f"/api/series/{series['id']}", headers=headers, json={"schedule": None})
    assert cleared.status_code == 200 and cleared.json()["schedule"] is None
    bad = client.patch(f"/api/series/{series['id']}", headers=headers, json={"schedule": {"days": [9], "times": ["13:00"]}})
    assert bad.status_code == 422
    client.patch(f"/api/series/{series['id']}", headers=headers, json={"schedule": {"days": [0, 1, 2, 3, 4, 5, 6], "times": ["13:00"]}})
    inbox = client.get("/api/inbox", headers=headers).json()
    assert any(item["type"] == "empty_slots" and item["entity_id"] == series["id"] for item in inbox["items"])
    assert any(g["show"]["id"] == series["id"] for g in client.get("/api/schedule", headers=headers).json()["show_gaps"])


def test_publishing_all_leaves_a_paused_show_alone(client, db, tmp_path):
    from app.models import TopicIdea

    channel, script, episode = _video(db, tmp_path, state="qc_passed", key="paused")
    series = Series(channel_id=channel.id, name="Jungle", status="paused")
    db.add(series)
    db.flush()
    db.get(TopicIdea, script.topic_id).series_id = series.id
    db.commit()
    reply = client.post("/api/episodes/release-bulk", json={"ids": [str(episode.id)]}, headers=_auth(client)).json()
    assert reply["results"][0]["ok"] is False and "paused" in reply["results"][0]["error"]
    db.refresh(episode)
    assert episode.state == "qc_passed"
    assert db.query(PublishingJob).filter(PublishingJob.episode_id == episode.id).count() == 0
