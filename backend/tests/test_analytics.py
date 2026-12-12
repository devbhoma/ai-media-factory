from datetime import timedelta

from app.core.time import utcnow
from app.models import AIRecommendation, Episode, Script, TopicIdea, VideoAnalytics
from app.modules.analytics.recommendations import Performance, build_recommendations
from app.modules.analytics.service import collect_channel_analytics, due_windows
from app.modules.channels.service import current_channel
from app.modules.script_generation.fallback import build_template_script
from app.modules.trend_research.service import open_snapshot, research_keywords, run_snapshot
from app.modules.trend_research.types import RawTrend
from sqlalchemy import func, select


def test_due_windows_follow_age():
    published = utcnow() - timedelta(days=8)
    assert due_windows(published, set(), utcnow()) == ["24h", "72h"]
    assert due_windows(published, {"24h"}, utcnow()) == ["72h"]
    assert due_windows(utcnow() - timedelta(hours=1), set(), utcnow()) == []
    # Each window waits ~48h for YouTube Analytics to settle before it is stored.
    assert due_windows(utcnow() - timedelta(hours=30), set(), utcnow()) == []
    assert due_windows(utcnow() - timedelta(hours=73), set(), utcnow()) == ["24h"]
    assert due_windows(utcnow() - timedelta(days=10), {"24h", "72h"}, utcnow()) == ["7d"]


def test_recommendations_prefer_the_same_format():
    items = [
        Performance("a", "Funny robot comedy about Mondays", "funny_situations", "short", "Nobody expects the robot.", None, 42000, 78, "24h"),
        Performance("b", "A quiet fact about moss", "strange_facts", "short", "This sounds fake.", None, 1000, 40, "24h"),
        Performance("c", "Long mystery", "what_if", "long", "Wait for it.", None, 900000, 10, "7d"),
    ]
    recs = build_recommendations(items)
    seeds = [item for item in recs if item["kind"] == "topic_seed"]
    assert len(seeds) == 2
    short_seed = next(item for item in seeds if item["payload"]["format"] == "short")
    assert "robot" in short_seed["payload"]["keywords"]
    assert any(item["kind"] == "hook" for item in recs)
    assert any(item["kind"] == "structure" for item in recs)


class FakeAnalytics:
    def fetch(self, video_id, start, end):
        return {
            "views": 42000,
            "estimatedMinutesWatched": 80,
            "averageViewDuration": 18,
            "averageViewPercentage": 78,
            "likes": 400,
            "comments": 20,
            "shares": 15,
            "subscribersGained": 30,
            "impressions": 90000,
            "impressionClickThroughRate": 5.4,
            "retention": [{"elapsed": 0.25, "ratio": 0.8}],
        }


class EchoCollector:
    def __init__(self):
        self.keywords = []

    def collect(self, keywords):
        self.keywords = list(keywords)
        return [
            RawTrend(
                source_kind="echo",
                external_id="echo-1",
                title="A different premise about kitchen clocks",
                url="https://example.com/echo-1",
                channel_name="Echo",
                keyword=keywords[0] if keywords else "",
            )
        ]


def test_analytics_snapshots_feed_the_next_research_run(db):
    channel = current_channel(db)
    topic = TopicIdea(
        channel_id=channel.id,
        cluster_key="funny robot comedy mondays",
        title="Funny robot comedy about Mondays",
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
    episode = Episode(
        channel_id=channel.id,
        script_id=script.id,
        topic_id=topic.id,
        state="uploaded_private",
        format="short",
        youtube_video_id="vid777",
        published_at=utcnow() - timedelta(days=10),
    )
    db.add(episode)
    db.commit()
    result = collect_channel_analytics(db, client=FakeAnalytics(), now=utcnow())
    assert result["snapshots_added"] == 3
    assert db.scalar(select(func.count()).select_from(VideoAnalytics)) == 3
    assert db.scalar(select(func.count()).select_from(AIRecommendation).where(AIRecommendation.kind == "topic_seed")) == 1
    keywords = research_keywords(db, channel)
    assert "robot" in keywords
    collector = EchoCollector()
    snapshot = open_snapshot(db, channel.id)
    run_snapshot(db, snapshot.id, collectors=[collector], llm=None)
    assert "robot" in collector.keywords


def test_recommendations_trust_groups_not_single_videos():
    def perf(i, series, views, retention, hook):
        return Performance(f"{series}{i}", f"{series} title {i} gravity", series, "short", hook, None, views, retention, "7d")

    # One viral outlier in "mystery" vs a consistently strong "what_if" series.
    items = [perf(0, "mystery", 90000, 95, "Outlier hook")]
    items += [perf(i, "what_if", 20000, 70, f"What-if hook {i}") for i in range(4)]
    items += [perf(i, "puzzles", 3000, 30, "") for i in range(4)]
    recs = build_recommendations(items, min_videos=4)
    seed = next(item for item in recs if item["kind"] == "topic_seed")
    assert seed["payload"]["series"] == "what_if" and seed["payload"]["confidence"] == "high"
    assert seed["payload"]["videos"] == 4 and "gravity" in seed["payload"]["keywords"]
    hook = next(item for item in recs if item["kind"] == "hook")
    assert hook["payload"]["hooks"][0] == "Outlier hook" and len(hook["payload"]["hooks"]) == 3
