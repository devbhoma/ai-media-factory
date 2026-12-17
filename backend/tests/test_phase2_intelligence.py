"""Rollups, insights, daily automation and the Phase 2 API surface."""

from datetime import timedelta

from sqlalchemy import func, select

from app.core.time import utcnow
from app.models import AutomationRun, Episode, Script, Story, VideoAnalytics
from app.modules.analytics.insights import build_insights
from app.modules.analytics.rollups import compute_rollups, performance_ratio, rollup_map
from app.modules.automation import service as automation
from app.modules.categories.service import CategoryIndex
from app.modules.channels.service import current_channel
from app.modules.content_library.backfill import ensure_content_library
from app.modules.content_planning.service import add_topic
from app.modules.script_generation.fallback import build_template_script
from tests.conftest import login

OFFROAD = "gaming-game-inspired-stories/racing-vehicle-games/car-racing/off-road-racing"


def _library(db):
    channel = current_channel(db)
    ensure_content_library(db, channel)
    return channel, CategoryIndex.load(db, channel.id)


def _publish(db, channel, topic, views: int, count: int, *, retention: float = 60.0, template: dict | None = None):
    """Create `count` published episodes for a topic with a 7d analytics snapshot each."""

    for i in range(count):
        payload = build_template_script(topic.title, "funny_situations", "angle", "General")
        if template:
            payload = {**payload, "template": template}
        story = Story(channel_id=channel.id, topic_id=topic.id, title=f"{topic.title} #{i}-{views}", status="approved",
                      source="legacy", predicted_engagement=80)
        db.add(story)
        db.flush()
        script = Script(channel_id=channel.id, topic_id=topic.id, story_id=story.id, status="approved",
                        title=payload["title"], narration=payload["narration"], payload=payload, facts_acknowledged=True,
                        content_config={"production_style": "animation_2d", "storytelling_styles": ["comedy"]})
        db.add(script)
        db.flush()
        episode = Episode(channel_id=channel.id, script_id=script.id, topic_id=topic.id, state="public", format="short",
                          youtube_video_id=f"v{views}{i}{topic.title[:3]}", duration_seconds=40,
                          published_at=utcnow() - timedelta(days=9))
        db.add(episode)
        db.flush()
        today = utcnow().date()
        db.add(VideoAnalytics(episode_id=episode.id, channel_id=channel.id, youtube_video_id=episode.youtube_video_id,
                              window="7d", start_date=today, end_date=today,
                              metrics={"views": views, "averageViewPercentage": retention, "likes": views // 50}))
    db.commit()


def test_rollups_insights_and_performance_ratio(db):
    channel, index = _library(db)
    strong = add_topic(db, title="Monster Trucks In The Mud", category_id=index.by_slug[OFFROAD].id, accept=True)
    weak = add_topic(db, title="Why Do Cats Knock Things Over", accept=True)
    _publish(db, channel, strong, 10000, 3, retention=80)
    _publish(db, channel, weak, 1000, 3, retention=40)
    assert compute_rollups(db, channel) > 0

    channel_row = rollup_map(db, channel.id, "channel")["all"]
    assert channel_row.sample_count == 6 and channel_row.metrics["avg_views"] == 5500
    categories = rollup_map(db, channel.id, "category")
    for ancestor in index.ancestors(strong.category_id):
        assert categories[str(ancestor.id)].sample_count >= 3

    ratio = performance_ratio(db, channel.id, topic=strong, index=index)
    assert ratio["basis"] == "topic" and ratio["ratio"] > 1.5
    # A brand-new topic in the same category borrows the category's history.
    sibling = add_topic(db, title="Desert Rally Buggies At Night", category_id=index.by_slug[OFFROAD].id, accept=True)
    assert performance_ratio(db, channel.id, topic=sibling, index=index)["basis"] == "category"

    report = build_insights(db, channel)
    kinds = {item["kind"]: item for item in report["insights"]}
    assert "more_stories" in kinds and kinds["more_stories"]["basis"] == "actual"
    assert "pause_topic" in kinds
    assert report["baseline"]["videos"] == 6


def test_views_are_counted_per_template(db, client):
    from app.modules.templates import service as templates

    channel, index = _library(db)
    templates.sync_builtins(db, channel)
    toon = templates.template_by_slug(db, channel, "toon_explainer")
    other = add_topic(db, title="Why Do Cats Knock Things Over", accept=True)
    plain = add_topic(db, title="Robots Learn To Bake Bread", accept=True)
    _publish(db, channel, other, 9000, 3, template={"id": str(toon.id), "slug": toon.slug, "name": toon.name, "version": 1})
    _publish(db, channel, plain, 1000, 3)  # older videos with no template pinned
    compute_rollups(db, channel)

    row = rollup_map(db, channel.id, "template")[str(toon.id)]
    assert row.sample_count == 3 and row.label == toon.name and row.metrics["avg_views"] == 9000

    login(client)
    listed = {item["id"]: item for item in client.get("/api/templates?kind=template").json()}
    performance = listed[str(toon.id)]["performance"]
    assert performance["videos"] == 3 and performance["vs_channel"] == 1.8
    assert all(item["performance"] is None for key, item in listed.items() if key != str(toon.id))
    rows = client.get("/api/analytics/rollups?dimension=template").json()["rows"]
    assert [row["key"] for row in rows] == [str(toon.id)]


def test_automation_plan_balances_and_runs_once_per_day(db):
    channel, index = _library(db)
    channel.automation = {
        "enabled": True, "max_topics_per_run": 3, "explore_ratio": 0.34, "auto_approve_min_score": 0,
        # This test covers planning and story generation only.
        "auto_accept_topics": False, "auto_script": False, "auto_produce": False,
    }
    db.commit()
    proven = add_topic(db, title="Monster Trucks In The Mud", category_id=index.by_slug[OFFROAD].id, accept=True,
                       automation={"enabled": True, "stories_per_run": 2, "require_approval": False})
    other = add_topic(db, title="Why Do Cats Knock Things Over", accept=True, automation={"enabled": True, "require_approval": True})
    fresh = add_topic(db, title="Robots Learn To Bake Bread", accept=True, automation={"enabled": True, "stories_per_run": 1})
    off = add_topic(db, title="Penguins Running A Post Office", accept=True, automation={"enabled": False})  # opted out
    _publish(db, channel, proven, 10000, 2)
    _publish(db, channel, other, 2000, 2)
    compute_rollups(db, channel)

    current = automation.plan(db, channel)
    chosen = {item["topic_id"]: item for item in current["selected"]}
    assert str(off.id) not in chosen
    assert str(fresh.id) in chosen and chosen[str(fresh.id)]["bucket"] == "experimental"
    assert chosen[str(proven.id)]["bucket"] == "proven" and chosen[str(proven.id)]["basis"] == "actual"

    run, created = automation.start_run(db, channel, trigger="scheduled")
    assert created
    run = automation.execute_run(db, run.id, llm=None, research=False)
    assert run.status == "completed", run.error
    assert run.summary["stories_created"] >= 3
    approved = set(run.summary["stories_approved"])
    proven_stories = db.scalars(select(Story).where(Story.topic_id == proven.id, Story.source == "ai")).all()
    assert proven_stories and all(str(story.id) in approved for story in proven_stories)
    assert "Auto-publish is off" in run.summary["publishing"]

    again, created_again = automation.start_run(db, channel, trigger="scheduled")
    assert not created_again and again.id == run.id
    # Frequency: topics that just got stories are not picked again today.
    assert str(proven.id) not in {item["topic_id"] for item in automation.plan(db, channel)["selected"]}


def test_automation_respects_budget_and_backlog(db):
    channel, _index = _library(db)
    topic = add_topic(db, title="Robots Learn To Bake Bread", accept=True, automation={"enabled": True})
    db.add(Story(channel_id=channel.id, topic_id=topic.id, title="Waiting for review", status="draft", source="manual"))
    channel.automation = {"enabled": True, "max_pending_stories": 1}
    db.commit()
    assert automation.plan(db, channel)["story_slots"] == 0
    channel.automation = {"enabled": True, "monthly_budget_usd": 0.0001}
    db.commit()
    from app.models import APIUsage
    db.add(APIUsage(channel_id=channel.id, provider="openai", operation="story", units=1, estimated_cost_usd=1.0))
    db.commit()
    assert automation.plan(db, channel)["notes"] == ["Monthly budget is used up."]


def test_scheduled_run_all_waits_for_run_hour(db, monkeypatch):
    channel, _index = _library(db)
    channel.automation = {"enabled": True, "run_hour_ist": 23}
    db.commit()
    calls = []
    monkeypatch.setattr(automation, "execute_run_by_id", lambda run_id: calls.append(run_id))
    from datetime import datetime, timezone
    early = datetime(2026, 12, 10, 3, 0, tzinfo=timezone.utc)  # 08:30 IST
    automation.scheduled_run_all(now=early)
    assert db.scalar(select(func.count()).select_from(AutomationRun)) == 0


def test_phase2_api_flow(client, db):
    headers = login(client)
    channel, index = _library(db)

    options = client.get("/api/content-options", headers=headers).json()
    assert options["production_styles"]
    tree = client.get("/api/categories", headers=headers, params={"q": "off-road"}).json()
    assert any(row["slug"] == OFFROAD for row in tree)
    created = client.post("/api/categories", headers=headers, json={"name": "Snow Racing", "parent_id": str(index.by_slug[OFFROAD].parent_id)})
    assert created.status_code == 201, created.text

    topic = client.post("/api/topics", headers=headers, json={
        "title": "Tiny Trucks Big Hills", "angle": "Underdog races", "category_id": str(index.by_slug[OFFROAD].id),
        "keywords": ["trucks", "hills"], "config": {"subtitles": True}, "accept": True,
    })
    assert topic.status_code in (200, 201), topic.text
    topic = topic.json()
    assert topic["category_path"][-1] == "Off-road Racing"
    topic_id = topic["id"]

    run = client.post(f"/api/topics/{topic_id}/stories/generate", headers=headers, json={"count": 3})
    assert run.status_code == 202, run.text
    listed = client.get(f"/api/topics/{topic_id}/stories", headers=headers).json()
    assert len(listed) == 3
    ids = [story["id"] for story in listed]
    bulk = client.post("/api/stories/bulk", headers=headers, json={"ids": ids[:2], "action": "approve"}).json()
    assert all(item["ok"] for item in bulk["results"])
    rejected = client.post(f"/api/stories/{ids[2]}/reject", headers=headers)
    assert rejected.status_code == 200 and rejected.json()["status"] == "rejected"
    detail = client.get(f"/api/stories/{ids[0]}", headers=headers).json()
    assert detail["resolved_config"]["sources"]["subtitles"]["kind"] == "topic"

    config = client.get(f"/api/topics/{topic_id}/config", headers=headers)
    assert config.status_code == 200
    assert client.get(f"/api/topics/{topic_id}/history", headers=headers).status_code == 200
    assert client.get(f"/api/topics/{topic_id}/analytics", headers=headers).status_code == 200
    assert client.get("/api/stories", headers=headers, params={"status": "approved"}).json().__len__() == 2

    settings = client.patch("/api/automation/settings", headers=headers, json={"enabled": True, "daily_story_cap": 12})
    assert settings.status_code == 200 and settings.json()["settings"]["daily_story_cap"] == 12
    bad = client.patch("/api/automation/settings", headers=headers, json={"explore_ratio": 5})
    assert bad.status_code == 422
    assert client.get("/api/automation/plan", headers=headers).status_code == 200
    assert client.get("/api/analytics/rollups", headers=headers).json()["dimensions"]
    assert "insights" in client.get("/api/analytics/insights", headers=headers).json()
    overview = client.get("/api/overview", headers=headers).json()
    assert overview["counts"]["approved_stories"] == 2
