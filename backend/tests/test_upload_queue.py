from datetime import timedelta

from app.core.time import utcnow
from app.models import Episode, PublishingJob, Script, TopicIdea
from app.modules.publishing import upload_queue
from app.modules.publishing.service import _mark_failed
from tests.test_autopilot import _auth, _video


def _job(db, episode, *, status="failed", error="", hours_ago=7, youtube_id=None):
    job = PublishingJob(episode_id=episode.id, channel_id=episode.channel_id, status=status, privacy="public",
                        error=error, youtube_video_id=youtube_id)
    db.add(job)
    db.commit()
    job.updated_at = utcnow() - timedelta(hours=hours_ago)
    db.commit()
    return job


def test_upload_limit_error_waits_instead_of_failing(db, tmp_path):
    channel, _, episode = _video(db, tmp_path, state="approved_for_upload")
    job = _job(db, episode, status="uploading", hours_ago=0)
    _mark_failed(db, channel, episode, job, {"title": "t"},
                 "YouTube upload failed: <HttpError 400 ... reason: 'uploadLimitExceeded'>")
    assert job.status == upload_queue.WAITING and "automatically" in job.detail
    _mark_failed(db, channel, episode, job, {"title": "t"}, "Rendered video file is missing")
    assert job.status == "failed"


def test_waiting_uploads_retry_later_and_a_few_a_day(db, tmp_path, monkeypatch):
    monkeypatch.setattr(upload_queue, "DAILY_UPLOADS", 2)
    started = []

    def starter(db, episode_id, *, privacy, publish_at):
        started.append((episode_id, privacy))
        job = db.query(PublishingJob).filter_by(episode_id=episode_id).one()
        job.status, job.youtube_video_id, job.updated_at = "uploaded", f"yt{len(started)}", utcnow()
        db.commit()

    episodes = [_video(db, tmp_path, state="approved_for_upload", key=f"q{i}")[2] for i in range(4)]
    _job(db, episodes[0], error="reason: 'uploadLimitExceeded'")             # old failure: picked up
    _job(db, episodes[1], status=upload_queue.WAITING, error="uploadLimitExceeded")
    _job(db, episodes[2], status=upload_queue.WAITING, error="uploadLimitExceeded")  # over today's room
    _job(db, episodes[3], status=upload_queue.WAITING, error="uploadLimitExceeded", hours_ago=1)  # too soon
    from app.modules.channels.service import current_channel

    out = upload_queue.retry_waiting_uploads(db, current_channel(db), starter=starter)
    assert out == [str(episodes[0].id), str(episodes[1].id)] and all(p == "public" for _, p in started)
    assert upload_queue.retry_waiting_uploads(db, current_channel(db), starter=starter) == []  # day is full


def test_discard_closes_a_finished_video_that_is_not_on_youtube(client, db, tmp_path):
    headers = _auth(client)
    _, script, episode = _video(db, tmp_path, state="approved_for_upload")
    job = _job(db, episode, status=upload_queue.WAITING, error="uploadLimitExceeded")
    response = client.post(f"/api/episodes/{episode.id}/discard", headers=headers)
    assert response.status_code == 200, response.text
    db.refresh(episode), db.refresh(job), db.refresh(script)
    assert episode.state == "rejected" and job.status == "cancelled" and script.status == "rejected"
    assert db.get(TopicIdea, script.topic_id).status == "accepted"

    _, _, live = _video(db, tmp_path, state="approved_for_upload", key="live")
    _job(db, live, status="uploaded", youtube_id="abc")
    assert client.post(f"/api/episodes/{live.id}/discard", headers=headers).status_code == 409
