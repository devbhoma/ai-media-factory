"""Phase B: autopilot loop, release gate, publish slots, fact check, inbox and one-step actions."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core.time import IST, utcnow
from app.integrations.llm import LLMResult
from app.models import Episode, PublishingJob, Script, TopicIdea
from app.modules.automation import service as automation
from app.modules.autopilot import release
from app.modules.autopilot.fact_check import review_facts
from app.modules.autopilot.inbox import build_inbox
from app.modules.channels.service import current_channel
from app.modules.channels.topic_catalog import ensure_topic_catalog
from app.modules.script_generation.fallback import build_template_script


class FakeLLM:
    def __init__(self, text: str):
        self.text = text

    def complete(self, system, user):
        return LLMResult(text=self.text, input_tokens=10, output_tokens=10, model="fake", provider="fake")


def _video(db, tmp_path, *, state="qc_passed", claims=None, key="autopilot"):
    channel = current_channel(db)
    topic = TopicIdea(channel_id=channel.id, cluster_key=key, title="Why is the sky blue?", angle="a",
                      series="science_facts", status="scripted", source_urls=[])
    db.add(topic)
    db.flush()
    payload = build_template_script(topic.title, "science_facts", "a", "General")
    payload["fact_claims"] = claims or []
    script = Script(channel_id=channel.id, topic_id=topic.id, status="approved", title=payload["title"],
                    narration=payload["narration"], payload=payload, facts_acknowledged=True)
    db.add(script)
    db.flush()
    video = tmp_path / f"{key}.mp4"
    video.write_bytes(b"video")
    episode = Episode(channel_id=channel.id, script_id=script.id, topic_id=topic.id, state=state, format="short",
                      video_path=str(video), qc_report={"passed": True, "failures": []})
    db.add(episode)
    db.commit()
    return channel, script, episode


def _autopilot(db, channel, **values):
    channel.automation = {"enabled": True, **values}
    db.commit()


@pytest.fixture
def fake_publish(monkeypatch):
    """Replace the YouTube upload with a job record, keeping the real validation and slot logic."""

    from app.modules.publishing import service as publishing

    calls = []

    def start(db, episode_id, *, privacy, publish_at, **kwargs):
        calls.append({"episode_id": episode_id, "privacy": privacy, "publish_at": publish_at})
        episode = db.get(Episode, episode_id)
        job = PublishingJob(episode_id=episode_id, channel_id=episode.channel_id, status="uploading",
                            privacy=privacy, scheduled_for=publish_at)
        db.add(job)
        db.commit()
        return job

    monkeypatch.setattr(publishing, "start_publish_episode", start)
    return calls


def test_next_slot_skips_booked_and_too_soon(db, tmp_path):
    channel, _, episode = _video(db, tmp_path)
    _autopilot(db, channel, publish_slots_ist=["09:00", "18:30"])
    now = datetime(2026, 12, 13, 18, 20, tzinfo=IST).astimezone(timezone.utc)  # 10 minutes before 18:30 IST
    first = release.next_publish_slot(db, channel, now)
    assert first.astimezone(IST).strftime("%d %H:%M") == "14 09:00"
    db.add(PublishingJob(episode_id=episode.id, channel_id=channel.id, status="uploaded", privacy="scheduled", scheduled_for=first))
    db.commit()
    assert release.next_publish_slot(db, channel, now).astimezone(IST).strftime("%d %H:%M") == "14 18:30"


def test_video_is_held_until_auto_publish_is_on(db, tmp_path, fake_publish):
    channel, _, episode = _video(db, tmp_path)
    _autopilot(db, channel, auto_publish=False)
    assert release.after_render(db, episode.id) == {"released": False, "reasons": ["Auto-publish is off: videos wait for your approval"]}
    assert fake_publish == []
    db.refresh(episode)
    assert episode.qc_report["release"]["auto"] is False


def test_auto_publish_schedules_into_next_slot(db, tmp_path, fake_publish):
    channel, _, episode = _video(db, tmp_path)
    _autopilot(db, channel, auto_publish=True, publish_slots_ist=["18:30"])
    result = release.after_render(db, episode.id)
    assert result["released"] is True
    assert fake_publish[0]["privacy"] == "scheduled"
    assert fake_publish[0]["publish_at"].astimezone(IST).strftime("%H:%M") == "18:30"
    assert db.get(Episode, episode.id).state == "approved_for_upload"


def test_doubtful_facts_hold_the_video_even_with_auto_publish(db, tmp_path, fake_publish):
    channel, script, episode = _video(db, tmp_path, claims=["Humans use only 10% of their brains"])
    _autopilot(db, channel, auto_publish=True)
    review = review_facts(db, script, "llm", llm=FakeLLM('[{"verdict": "disputed", "note": "myth"}]'))
    assert review["status"] == "needs_review" and review["claims"][0]["note"] == "myth"
    script.payload = {**script.payload, "fact_review": review}
    db.commit()
    assert release.after_render(db, episode.id)["released"] is False
    assert fake_publish == []
    # The operator approves from the Inbox: release goes through and records the human check.
    release.release_episode(db, episode.id)
    assert len(fake_publish) == 1
    db.refresh(script)
    assert script.payload["fact_review"]["status"] == "approved_by_operator"


def test_fact_check_modes(db, tmp_path):
    _, script, _ = _video(db, tmp_path, claims=["Water boils at 100°C at sea level"])
    assert review_facts(db, script, "llm", llm=FakeLLM('[{"verdict": "established"}]'))["status"] == "verified"
    assert review_facts(db, script, "review")["status"] == "needs_review"
    assert review_facts(db, script, "off")["status"] == "verified"
    assert review_facts(db, script, "llm", llm=None)["status"] == "needs_review"  # no model: a human decides
    script.payload = {**script.payload, "fact_claims": []}
    assert review_facts(db, script, "llm")["status"] == "not_needed"


def test_autopilot_falls_back_to_catalog_and_drafts_scripts(db):
    channel = current_channel(db)
    ensure_topic_catalog(db, channel)
    # Only a weak research topic: below the auto-accept threshold, so the catalog backlog fills in.
    db.add(TopicIdea(channel_id=channel.id, cluster_key="weak", title="A weak trend", angle="", series="what_if",
                     status="new", source_urls=[], latest_score=40))
    db.commit()
    _autopilot(db, channel, max_topics_per_run=12, max_scripts_per_run=2, max_renders_per_run=0, auto_approve_min_score=0)
    run, _ = automation.start_run(db, channel)
    run = automation.execute_run(db, run.id, llm=None, research=False)
    assert run.status == "completed", run.error
    sources = {item["source"] for item in run.summary["topics_accepted"]}
    assert sources == {"catalog"}
    assert db.scalar(select(TopicIdea).where(TopicIdea.cluster_key == "weak")).status == "new"
    assert run.summary["stories_created"] > 0
    assert 0 < len(run.summary["scripts_drafted"]) <= 2
    assert all(item["reason"] == "Render limit for this run reached" for item in run.summary["scripts_held"])
    assert "Auto-publish is off" in run.summary["publishing"]


def test_inbox_lists_what_needs_the_operator(db, tmp_path):
    channel, _, episode = _video(db, tmp_path)
    _, _, failed = _video(db, tmp_path, state="qc_failed", key="failed one")
    failed.error = "Narration is silent"
    db.commit()
    inbox = build_inbox(db, channel)
    by_type = {item["type"]: item for item in inbox["items"]}
    assert by_type["review_video"]["entity_id"] == str(episode.id)
    assert "Auto-publish is off" in by_type["review_video"]["detail"] or "Autopilot is off" in by_type["review_video"]["detail"]
    assert by_type["failed_render"]["detail"] == "Narration is silent"
    assert inbox["counts"]["review_video"] == 1 and inbox["counts"]["failures"] == 1
    assert inbox["autopilot"]["next_slot"]


def _auth(client):
    token = client.post("/api/auth/login", json={"identifier": "admin@example.com", "password": "test-pass-1"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_release_and_topic_endpoints(client, db, tmp_path, fake_publish):
    headers = _auth(client)
    _, _, episode = _video(db, tmp_path)
    response = client.post(f"/api/episodes/{episode.id}/release", headers=headers, json={})
    assert response.status_code == 200, response.text
    assert response.json()["privacy"] == "scheduled" and response.json()["scheduled_for"]
    assert client.get("/api/inbox", headers=headers).json()["counts"]["review_video"] == 0

    channel = current_channel(db)
    topic = TopicIdea(channel_id=channel.id, cluster_key="bulk", title="Bulk topic", angle="", series="what_if",
                      status="new", source_urls=[], latest_score=50)
    db.add(topic)
    db.commit()
    out = client.post("/api/topics/bulk", headers=headers, json={"ids": [str(topic.id)], "action": "dismiss"}).json()
    assert out["results"][0]["ok"] is True
    restored = client.post(f"/api/topics/{topic.id}/restore", headers=headers)
    assert restored.status_code == 200 and restored.json()["status"] == "new"


def test_schedule_endpoint(client, db, tmp_path, fake_publish):
    headers = _auth(client)
    _, _, episode = _video(db, tmp_path)
    client.post(f"/api/episodes/{episode.id}/release", headers=headers, json={})
    schedule = client.get("/api/schedule", headers=headers).json()
    assert schedule["entries"][0]["episode_id"] == str(episode.id) and schedule["entries"][0]["scheduled"]
    assert schedule["free_slots"] and schedule["free_slots"][0] != schedule["entries"][0]["when"]


def test_scripts_waiting_for_review_come_with_a_storyboard(db):
    from app.modules.video_rendering.storyboard import read_storyboard

    channel = current_channel(db)
    ensure_topic_catalog(db, channel)
    _autopilot(db, channel, max_topics_per_run=6, max_scripts_per_run=1, max_renders_per_run=0,
               auto_approve_min_score=0, auto_produce=False)
    run, _ = automation.start_run(db, channel)
    run = automation.execute_run(db, run.id, llm=None, research=False)
    assert run.status == "completed", run.error
    drafted = run.summary["scripts_drafted"]
    assert drafted and run.summary["storyboards_built"] == drafted
    board = read_storyboard(db, uuid.UUID(drafted[0]))
    assert board["scenes"] and any(shot["picture"] for scene in board["scenes"] for shot in scene["shots"])
