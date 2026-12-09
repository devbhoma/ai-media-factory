import json
import re

from app.core.config import get_settings
from app.models import TopicIdea, TopicScore
from app.modules.channels.service import current_channel
from app.modules.trend_research.fixtures import FixtureCollector, sample_trends
from app.modules.trend_research.service import open_snapshot, research_keywords, run_snapshot
from app.modules.trend_research.types import RawTrend
from app.integrations.llm import LLMResult
from sqlalchemy import func, select


class KeywordCollector:
    def __init__(self):
        self.keywords = []

    def collect(self, keywords):
        self.keywords = list(keywords)
        now_items = []
        for keyword in keywords:
            now_items.append(
                RawTrend(
                    source_kind="echo",
                    external_id=keyword,
                    title=f"Fresh angle about {keyword}",
                    url=f"https://example.com/{keyword}",
                    channel_name="Echo",
                    keyword=keyword,
                )
            )
        return now_items


class AngleModel:
    provider = "fake"

    def complete(self, system, user):
        keys = re.findall(r'"key": "([^"]+)"', user)
        payload = [
            {
                "key": key,
                "angle": f"A fresh kitchen-table scenario for {key}",
                "series": "what_if",
                "originality": 15,
                "feasibility": 14,
            }
            for key in keys
        ]
        return LLMResult(json.dumps(payload), 12, 30, "fake", "fake")


def test_second_run_updates_topics_instead_of_duplicating_them(db):
    channel = current_channel(db)
    first = open_snapshot(db, channel.id)
    run_snapshot(db, first.id, collectors=[FixtureCollector()], llm=None)
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(TopicIdea)) == 5
    second = open_snapshot(db, channel.id)
    run_snapshot(db, second.id, collectors=[FixtureCollector()], llm=None)
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(TopicIdea)) == 5
    assert db.scalar(select(func.count()).select_from(TopicScore)) == 10
    earth = db.scalars(select(TopicIdea).where(TopicIdea.title.ilike("%rotating%"))).all()
    assert len(earth) == 1
    assert len(earth[0].source_urls) == 2
    assert "momentum" in earth[0].latest_breakdown


def test_angle_model_adjusts_originality(db):
    channel = current_channel(db)
    snapshot = open_snapshot(db, channel.id)
    run_snapshot(db, snapshot.id, collectors=[FixtureCollector()], llm=AngleModel())
    db.expire_all()
    topics = db.scalars(select(TopicIdea)).all()
    adjusted = [topic for topic in topics if str(topic.angle).startswith("A fresh kitchen-table")]
    assert adjusted
    assert any(topic.latest_breakdown["originality"] == 15 for topic in adjusted)


def test_research_keywords_include_saved_topic_seeds(db):
    from app.models import AIRecommendation

    channel = current_channel(db)
    db.add(
        AIRecommendation(
            channel_id=channel.id,
            kind="topic_seed",
            summary="Robot pattern",
            payload={"keywords": ["robot", "mondays"]},
        )
    )
    db.commit()
    keywords = research_keywords(db, channel)
    assert "robot" in keywords
    assert "mondays" in keywords
    collector = KeywordCollector()
    snapshot = open_snapshot(db, channel.id)
    run_snapshot(db, snapshot.id, collectors=[collector], llm=None)
    assert "robot" in collector.keywords


def test_fixture_sample_has_distinct_signals():
    titles = [item.title for item in sample_trends()]
    assert len(titles) == 6
    assert get_settings().research_fixtures is False
