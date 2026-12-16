from datetime import timedelta
from pathlib import Path

import pytest

from app.core.errors import AppError
from app.core.time import utcnow
from app.models import Episode, PublishingJob, Script, TopicIdea
from app.modules.channels.service import current_channel
from app.modules.publishing.service import publish_episode
from app.modules.script_generation.fallback import build_template_script
from app.modules.script_generation.service import approve_script, generate_script
from app.modules.trend_research.fixtures import FixtureCollector
from app.modules.trend_research.service import open_snapshot, run_snapshot
from app.modules.video_rendering.qc import Probe, evaluate_qc
from app.modules.video_rendering.service import approve_for_upload
from sqlalchemy import select


def _good_probe():
    return Probe(duration=32, width=1080, height=1920, has_audio=True, mean_volume_db=-18)


def test_qc_rejects_franchise_terms_quiet_audio_and_copies():
    probe = _good_probe()
    ok = evaluate_qc(probe, "Hello there.", "Hello there from a new story.", [], ["Hello there from a new story."])
    assert ok["passed"]
    blocked = evaluate_qc(
        probe,
        "Minecraft parkour",
        "Minecraft parkour",
        [],
        ["Minecraft parkour"],
    )
    assert not blocked["passed"]
    quiet = evaluate_qc(
        Probe(32, 1080, 1920, True, -50),
        "Hello there friend.",
        "Hello there friend.",
        [],
        ["Hello there friend."],
    )
    assert any("quiet" in item for item in quiet["failures"])
    copied = evaluate_qc(
        probe,
        "captions",
        "The harbor lantern forgot the tide",
        ["The harbor lantern forgot the tide"],
        ["The harbor lantern forgot the tide"],
    )
    assert any("similar" in item for item in copied["failures"])


def test_failed_qc_cannot_be_approved_for_upload(db):
    channel = current_channel(db)
    topic = TopicIdea(
        channel_id=channel.id,
        cluster_key="harbor lantern tide",
        title="What if the harbor lantern went out",
        angle="angle",
        series="what_if",
        status="scripted",
        source_urls=[],
    )
    db.add(topic)
    db.flush()
    payload = build_template_script(topic.title, "what_if", topic.angle, "General")
    script = Script(
        channel_id=channel.id,
        topic_id=topic.id,
        status="approved",
        title=payload["title"],
        narration=payload["narration"],
        payload=payload,
        facts_acknowledged=True,
    )
    db.add(script)
    db.flush()
    episode = Episode(
        channel_id=channel.id,
        script_id=script.id,
        topic_id=topic.id,
        state="qc_failed",
        format="short",
        qc_report={"passed": False, "failures": ["Audio track is missing."]},
    )
    db.add(episode)
    db.commit()
    with pytest.raises(AppError):
        approve_for_upload(db, episode.id)
    episode.state = "qc_passed"
    db.commit()
    approved = approve_for_upload(db, episode.id)
    assert approved.state == "approved_for_upload"


def test_second_publish_does_not_upload_again(db, tmp_path):
    channel = current_channel(db)
    topic = TopicIdea(
        channel_id=channel.id,
        cluster_key="office robot monday",
        title="The funniest robot in the office",
        angle="angle",
        series="funny_situations",
        status="scripted",
        source_urls=[],
    )
    db.add(topic)
    db.flush()
    payload = build_template_script(topic.title, "funny_situations", "angle", "General")
    script = Script(
        channel_id=channel.id,
        topic_id=topic.id,
        status="approved",
        title=payload["title"],
        narration=payload["narration"],
        payload=payload,
        facts_acknowledged=True,
    )
    db.add(script)
    db.flush()
    video = tmp_path / "short.mp4"
    video.write_bytes(b"not a real video")
    episode = Episode(
        channel_id=channel.id,
        script_id=script.id,
        topic_id=topic.id,
        state="approved_for_upload",
        format="short",
        video_path=str(video),
    )
    db.add(episode)
    db.commit()
    calls = {"n": 0}

    def uploader(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("network")
        assert kwargs["privacy"] == "private"
        assert kwargs["made_for_kids"] is False
        return "vid123"

    with pytest.raises(AppError):
        publish_episode(db, episode.id, privacy="private", publish_at=None, uploader=uploader)
    db.refresh(episode)
    assert episode.state == "approved_for_upload"
    job = publish_episode(db, episode.id, privacy="private", publish_at=None, uploader=uploader)
    again = publish_episode(db, episode.id, privacy="scheduled", publish_at=utcnow() + timedelta(days=1), uploader=uploader)
    assert calls["n"] == 2
    assert job.youtube_video_id == "vid123"
    assert again.youtube_video_id == "vid123"
    assert db.scalar(select(PublishingJob).where(PublishingJob.episode_id == episode.id)).status == "uploaded"
    db.refresh(episode)
    assert episode.state == "uploaded_private"


def test_schedule_requires_a_future_time(db, tmp_path):
    channel = current_channel(db)
    topic = TopicIdea(
        channel_id=channel.id,
        cluster_key="dust lamp",
        title="Strange facts about library dust",
        angle="angle",
        series="strange_facts",
        status="scripted",
        source_urls=[],
    )
    db.add(topic)
    db.flush()
    payload = build_template_script(topic.title, "strange_facts", "angle", "General")
    script = Script(
        channel_id=channel.id,
        topic_id=topic.id,
        status="approved",
        title=payload["title"],
        narration=payload["narration"],
        payload=payload,
        facts_acknowledged=True,
    )
    db.add(script)
    db.flush()
    video = Path(tmp_path / "short.mp4")
    video.write_bytes(b"video")
    episode = Episode(
        channel_id=channel.id,
        script_id=script.id,
        topic_id=topic.id,
        state="approved_for_upload",
        format="short",
        video_path=str(video),
    )
    db.add(episode)
    db.commit()
    with pytest.raises(AppError):
        publish_episode(db, episode.id, privacy="scheduled", publish_at=utcnow() - timedelta(hours=1), uploader=lambda **kwargs: "x")
    with pytest.raises(AppError):
        publish_episode(db, episode.id, privacy="invalid", publish_at=None, uploader=lambda **kwargs: "x")

    captured = {}

    def public_uploader(**kwargs):
        captured.update(kwargs)
        return ("pub123", None)

    job = publish_episode(
        db,
        episode.id,
        privacy="public",
        publish_at=None,
        title="Updated Public Title",
        description="Updated description for YouTube",
        tags=["curiosity", "facts", "#shorts"],
        category_id="27",
        uploader=public_uploader,
    )
    assert job.youtube_video_id == "pub123"
    assert job.privacy == "public"
    assert captured["privacy"] == "public"
    assert captured["title"] == "Updated Public Title"
    assert captured["description"] == "Updated description for YouTube"
    assert captured["tags"] == ["curiosity", "facts", "shorts"]
    assert captured["category_id"] == "27"
    db.refresh(episode)
    assert episode.state == "public"
    db.refresh(script)
    assert script.title == "Updated Public Title"


def test_renderer_rejects_unapproved_script(db):
    channel = current_channel(db)
    snapshot = open_snapshot(db, channel.id)
    run_snapshot(db, snapshot.id, collectors=[FixtureCollector()], llm=None)
    topic = db.scalars(select(TopicIdea)).first()
    topic.status = "accepted"
    db.commit()
    script = generate_script(db, topic.id, llm=None)
    from app.modules.video_rendering.service import begin_render

    with pytest.raises(AppError):
        begin_render(db, script.id)
    approve_script(db, script.id, facts_acknowledged=True)
    episode = begin_render(db, script.id)
    assert episode.state == "rendering"


def _ready_episode(db, tmp_path, title="A kind fox helps a lost duckling"):
    channel = current_channel(db)
    topic = TopicIdea(channel_id=channel.id, cluster_key=f"k {title}", title=title, angle="angle",
                      series="strange_facts", status="scripted", source_urls=[])
    db.add(topic)
    db.flush()
    payload = {**build_template_script(topic.title, "strange_facts", "angle", "General"), "title": title}
    script = Script(channel_id=channel.id, topic_id=topic.id, status="approved", title=title,
                    narration=payload["narration"], payload=payload, facts_acknowledged=True)
    db.add(script)
    db.flush()
    video = Path(tmp_path / f"{script.id}.mp4")
    video.write_bytes(b"video")
    episode = Episode(channel_id=channel.id, script_id=script.id, topic_id=topic.id, state="approved_for_upload",
                      format="short", video_path=str(video))
    db.add(episode)
    db.commit()
    return episode, script


def test_upload_is_refused_when_the_final_title_or_translation_names_a_franchise(db, tmp_path):
    calls = []
    episode, script = _ready_episode(db, tmp_path, title="जब कॉस्मिक विलेन बन गया एक नन्हा पिकाचु जैसा जीव!")
    with pytest.raises(AppError) as refused:
        publish_episode(db, episode.id, privacy="private", publish_at=None, uploader=lambda **k: calls.append(k))
    assert refused.value.status_code == 422 and "पिकाचु" in refused.value.message and not calls
    job = db.scalars(select(PublishingJob).where(PublishingJob.episode_id == episode.id)).first()
    assert job is None or job.status != "uploading"

    # A franchise name added in the publish settings (here a tag) is refused too...
    episode2, _ = _ready_episode(db, tmp_path)
    with pytest.raises(AppError) as edited:
        publish_episode(db, episode2.id, privacy="private", publish_at=None, tags=["pokemon"], uploader=lambda **k: calls.append(k))
    assert "pokemon" in edited.value.message and not calls

    # ...and so is a franchise name that only appears in the translated title.
    episode3, script3 = _ready_episode(db, tmp_path, title="A cosmic villain becomes a tiny pet")
    script3.payload = {**script3.payload, "localizations": {"hi": {"title": "नन्हा पिकाचु", "description": "",
                                                                    "source_title": "A cosmic villain becomes a tiny pet"}}}
    db.commit()
    from app.modules.publishing import service as publishing

    assert publishing.metadata_problems(current_channel(db), {"title": "ok", "localizations": {"hi": {"title": "नन्हा पिकाचु"}}})
    found = publishing.audit_published(db, current_channel(db))
    assert found == []  # nothing is published in this test yet

