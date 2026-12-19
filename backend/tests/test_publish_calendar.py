"""Publishing calendar: ready list, publish-anyway, slots kept while waiting, and YouTube status sync."""

from datetime import timedelta

from app.core.time import as_utc, utcnow
from app.models import PublishingJob
from app.modules.autopilot import release
from app.modules.channels.service import current_channel
from app.modules.publishing import upload_queue
from app.modules.publishing.status_sync import apply_youtube_privacy, sync_publish_status
from tests.test_autopilot import _auth, _autopilot, _video, fake_publish  # noqa: F401 (fixture)


def _uploaded(db, episode, *, slot, youtube_id="yt1"):
    job = PublishingJob(episode_id=episode.id, channel_id=episode.channel_id, status="uploaded",
                        privacy="scheduled", scheduled_for=slot, youtube_video_id=youtube_id)
    episode.state, episode.youtube_video_id, episode.published_at = "scheduled", youtube_id, slot
    db.add(job)
    db.commit()
    return job


def test_made_public_early_frees_its_slot(db, tmp_path):
    _, _, episode = _video(db, tmp_path, state="approved_for_upload")
    now = utcnow()
    slot = now + timedelta(hours=8)
    job = _uploaded(db, episode, slot=slot)

    assert apply_youtube_privacy(db, episode, "private", now) is False  # still waiting for its slot
    assert apply_youtube_privacy(db, episode, "public", now) is True
    assert episode.state == "public" and job.privacy == "public" and job.scheduled_for is None
    assert abs(as_utc(episode.published_at) - now) < timedelta(seconds=1)


def test_public_at_its_slot_keeps_the_slot_time(db, tmp_path):
    _, _, episode = _video(db, tmp_path, state="approved_for_upload")
    slot = utcnow() - timedelta(hours=1)
    job = _uploaded(db, episode, slot=slot)
    assert apply_youtube_privacy(db, episode, "public") is True
    assert as_utc(episode.published_at) == as_utc(slot) and as_utc(job.scheduled_for) == as_utc(slot)


def test_still_private_long_after_its_slot_is_private(db, tmp_path):
    _, _, episode = _video(db, tmp_path, state="approved_for_upload")
    _uploaded(db, episode, slot=utcnow() - timedelta(hours=5))
    assert apply_youtube_privacy(db, episode, "private") is True and episode.state == "uploaded_private"


def test_sync_asks_youtube_once_for_the_scheduled_videos(db, tmp_path):
    channel, _, episode = _video(db, tmp_path, state="approved_for_upload")
    _uploaded(db, episode, slot=utcnow() + timedelta(hours=3), youtube_id="abc")

    class Stats:
        calls = []

        def statistics(self, ids):
            self.calls.append(ids)
            return {"abc": {"views": 1, "privacy": "public"}}, 1

    stats = Stats()
    assert sync_publish_status(db, channel, stats) == {"checked": 1, "changed": 1}
    assert stats.calls == [["abc"]]
    db.refresh(episode)
    assert episode.state == "public"
    assert sync_publish_status(db, channel, stats) == {"checked": 0, "changed": 0}  # nothing scheduled left


def test_publish_anyway_needs_a_reason_and_records_it(client, db, tmp_path, fake_publish):
    headers = _auth(client)
    _, _, episode = _video(db, tmp_path, state="qc_failed")
    episode.qc_report = {"passed": False, "failures": ["Duration must be between 30 and 55 seconds."]}
    db.commit()

    assert client.post(f"/api/episodes/{episode.id}/release", headers=headers, json={}).status_code == 409
    assert client.post(f"/api/episodes/{episode.id}/release", headers=headers,
                       json={"override_reason": "  "}).status_code == 422
    response = client.post(f"/api/episodes/{episode.id}/release", headers=headers,
                           json={"override_reason": "27 s is fine for a Short"})
    assert response.status_code == 200, response.text
    assert response.json()["privacy"] == "scheduled" and response.json()["scheduled_for"]
    db.refresh(episode)
    override = episode.qc_report["owner_override"]
    assert override["reason"] == "27 s is fine for a Short" and override["overridden"][0].startswith("Duration")


def test_schedule_lists_videos_ready_to_book(client, db, tmp_path, fake_publish):
    headers = _auth(client)
    _, _, passed = _video(db, tmp_path, key="passed")
    _, _, failed = _video(db, tmp_path, state="qc_failed", key="failed")
    _, _, waiting = _video(db, tmp_path, state="approved_for_upload", key="waiting")
    db.add(PublishingJob(episode_id=waiting.id, channel_id=waiting.channel_id, status=upload_queue.WAITING,
                         privacy="scheduled", scheduled_for=utcnow() + timedelta(days=1)))
    db.commit()

    ready = client.get("/api/schedule", headers=headers).json()["ready"]
    by_id = {row["episode_id"]: row for row in ready}
    assert set(by_id) == {str(passed.id), str(failed.id)}
    assert by_id[str(passed.id)]["passed_checks"] and not by_id[str(failed.id)]["passed_checks"]

    client.post(f"/api/episodes/{passed.id}/release", headers=headers, json={})
    ready = client.get("/api/schedule", headers=headers).json()["ready"]
    assert [row["episode_id"] for row in ready] == [str(failed.id)]


def test_a_waiting_upload_holds_its_slot(db, tmp_path):
    channel, _, episode = _video(db, tmp_path, state="approved_for_upload")
    _autopilot(db, channel, publish_slots_ist=["18:30"])
    first = release.next_publish_slot(db, channel)
    db.add(PublishingJob(episode_id=episode.id, channel_id=channel.id, status=upload_queue.WAITING,
                         privacy="scheduled", scheduled_for=first, error="uploadLimitExceeded"))
    db.commit()
    assert release.next_publish_slot(db, channel) == first + timedelta(days=1)


def test_retry_after_the_slot_passed_takes_the_next_slot(db, tmp_path):
    channel, _, episode = _video(db, tmp_path, state="approved_for_upload")
    _autopilot(db, channel, publish_slots_ist=["18:30"])
    job = PublishingJob(episode_id=episode.id, channel_id=channel.id, status=upload_queue.WAITING,
                        privacy="scheduled", scheduled_for=utcnow() - timedelta(hours=2), error="uploadLimitExceeded")
    db.add(job)
    db.commit()
    job.updated_at = utcnow() - timedelta(hours=7)
    db.commit()
    started = []

    def starter(db, episode_id, *, privacy, publish_at):
        started.append((privacy, publish_at))

    upload_queue.retry_waiting_uploads(db, current_channel(db), starter=starter)
    assert started and started[0][0] == "scheduled"
    assert started[0][1] == release.next_publish_slot(db, channel)
