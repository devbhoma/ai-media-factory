"""Phase A reliability: stuck-work recovery, upload failure handling, quota, alerts, retention."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.errors import AppError
from app.core.time import utcnow
from app.models import AIRecommendation, APIUsage, AutomationRun, Episode, PublishingJob, Script, SystemAlert, TopicIdea
from app.modules.channels.service import current_channel
from app.modules.ops.alerts import YOUTUBE_AUTH, open_alerts, raise_alert, resolve_alerts
from app.modules.ops.quota import quota_status
from app.modules.ops.retention import prune_published_assets
from app.modules.ops.sweeper import sweep_stuck_work
from app.modules.publishing import service as publishing
from app.modules.script_generation.fallback import build_template_script
from app.modules.script_generation.service import pattern_brief
from app.modules.topic_scoring.scoring import originality_points


def _episode(db, tmp_path, *, state="approved_for_upload", key="ops topic"):
    channel = current_channel(db)
    topic = TopicIdea(
        channel_id=channel.id, cluster_key=key, title="Why do cats knock things over?",
        angle="angle", series="science_facts", status="scripted", source_urls=[],
    )
    db.add(topic)
    db.flush()
    payload = build_template_script(topic.title, "science_facts", "angle", "General")
    script = Script(
        channel_id=channel.id, topic_id=topic.id, status="approved", title=payload["title"],
        narration=payload["narration"], payload=payload, facts_acknowledged=True,
    )
    db.add(script)
    db.flush()
    video = tmp_path / f"{key.replace(' ', '-')}.mp4"
    video.write_bytes(b"not a real video")
    episode = Episode(
        channel_id=channel.id, script_id=script.id, topic_id=topic.id, state=state,
        format="short", video_path=str(video),
    )
    db.add(episode)
    db.commit()
    return channel, episode


def test_credential_failure_marks_job_failed_not_stuck(db, tmp_path, monkeypatch):
    _, episode = _episode(db, tmp_path)

    def broken_credentials(*_args, **_kwargs):
        raise RuntimeError("invalid_grant")

    monkeypatch.setattr(publishing, "load_credentials", broken_credentials)
    with pytest.raises(AppError):
        publishing.start_publish_episode(db, episode.id, privacy="private", publish_at=None)
    job = db.scalar(select(PublishingJob).where(PublishingJob.episode_id == episode.id))
    assert job.status == "failed"
    assert "invalid_grant" in job.error


def test_stale_uploading_job_can_be_retried(db, tmp_path):
    channel, episode = _episode(db, tmp_path)
    db.add(PublishingJob(episode_id=episode.id, channel_id=channel.id, status="uploading", privacy="private"))
    db.commit()
    job = db.scalar(select(PublishingJob).where(PublishingJob.episode_id == episode.id))

    with pytest.raises(AppError, match="already in progress"):
        publishing.publish_episode(db, episode.id, privacy="private", publish_at=None, uploader=lambda **_: "x")

    job.updated_at = utcnow() - timedelta(hours=2)
    db.commit()
    done = publishing.publish_episode(db, episode.id, privacy="private", publish_at=None, uploader=lambda **_: "vid-1")
    assert done.status == "uploaded"
    usage = db.scalar(select(APIUsage).where(APIUsage.operation == "videos.insert"))
    assert quota_status(db)["uploads_left"] == 99


def test_upload_blocked_when_quota_used(db, tmp_path):
    channel, episode = _episode(db, tmp_path)
    db.add_all(APIUsage(channel_id=channel.id, provider="youtube", operation="videos.insert", units=0) for _ in range(100))
    db.commit()
    assert quota_status(db)["uploads_left"] == 0
    with pytest.raises(AppError, match="limit"):
        publishing.publish_episode(db, episode.id, privacy="private", publish_at=None, uploader=lambda **_: "x")


def test_sweeper_recovers_stuck_render_upload_and_run(db, tmp_path):
    channel, episode = _episode(db, tmp_path, state="rendering")
    old = utcnow() - timedelta(hours=2)
    episode.render_started_at = old
    db.commit()
    db.execute(Episode.__table__.update().where(Episode.id == episode.id).values(updated_at=old))
    _, other = _episode(db, tmp_path, key="ops topic two")
    db.add(PublishingJob(episode_id=other.id, channel_id=channel.id, status="uploading", privacy="private", updated_at=old))
    db.add(AutomationRun(channel_id=channel.id, trigger="manual", run_date=old.date(), status="running", started_at=utcnow() - timedelta(hours=5)))
    db.commit()

    result = sweep_stuck_work(db)

    assert result["renders"] == 1 and result["uploads"] == 1 and result["automation_runs"] == 1
    db.expire_all()
    assert db.get(Episode, episode.id).state == "qc_failed"
    assert db.scalar(select(PublishingJob).where(PublishingJob.episode_id == other.id)).status == "failed"
    assert any(alert.kind == "stuck_work" for alert in open_alerts(db, channel.id))


def test_sweeper_leaves_fresh_work_alone(db, tmp_path):
    _, episode = _episode(db, tmp_path, state="rendering")
    episode.render_started_at = utcnow()
    db.commit()
    assert sweep_stuck_work(db)["renders"] == 0
    assert db.get(Episode, episode.id).state == "rendering"


def test_alerts_dedupe_and_resolve(db):
    channel = current_channel(db)
    raise_alert(db, kind=YOUTUBE_AUTH, channel_id=channel.id, message="first")
    raise_alert(db, kind=YOUTUBE_AUTH, channel_id=channel.id, message="second")
    rows = list(db.scalars(select(SystemAlert).where(SystemAlert.kind == YOUTUBE_AUTH)).all())
    assert len(rows) == 1 and rows[0].message == "second"
    assert resolve_alerts(db, kind=YOUTUBE_AUTH, channel_id=channel.id) == 1
    assert open_alerts(db, channel.id) == []


def test_retention_drops_intermediates_keeps_video(db, tmp_path):
    from app.core.config import get_settings

    _, episode = _episode(db, tmp_path, state="public")
    root = get_settings().storage_path
    audio = root / "audio" / f"{episode.id}.wav"
    audio.parent.mkdir(parents=True, exist_ok=True)
    audio.write_bytes(b"x" * 2048)
    images = root / "images" / str(episode.id)
    images.mkdir(parents=True, exist_ok=True)
    (images / "scene-0.png").write_bytes(b"x" * 2048)
    episode.audio_path = str(audio)
    episode.published_at = utcnow() - timedelta(days=60)
    db.commit()

    result = prune_published_assets(db)

    assert result["episodes"] == 1
    assert not audio.exists() and not images.exists()
    db.refresh(episode)
    assert episode.audio_path is None
    assert episode.video_path and episode.video_path.endswith(".mp4")


def test_llm_cannot_score_a_repeat_topic_back_up():
    assert originality_points(
        title="What if the moon vanished", cluster_key="moon", prior_scripted_keys={"moon"},
        recent_titles=[], llm_value=15,
    ) == 3.0


def test_pattern_brief_includes_the_winning_hook(db):
    channel = current_channel(db)
    db.add(AIRecommendation(
        channel_id=channel.id, kind="hook", summary="Opening hook from the strongest video.",
        payload={"hook": "You have exactly five seconds before gravity switches off."},
    ))
    db.commit()
    assert "five seconds before gravity" in pattern_brief(db, channel.id)


def test_ops_endpoints(client):
    token = client.post("/api/auth/login", json={"identifier": "admin@example.com", "password": "test-pass-1"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    status = client.get("/api/ops/status", headers=headers).json()
    assert status["youtube_quota"]["limit"] == 10000
    assert status["workers"]["inline"] is True
    assert client.get("/api/alerts", headers=headers).json() == []
