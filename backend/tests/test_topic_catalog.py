from sqlalchemy import func, select

from app.models import TopicIdea
from app.modules.channels.defaults import DEFAULT_SERIES
from app.modules.channels.service import current_channel
from app.modules.channels.topic_catalog import PRIORITY_ORDER, TOPIC_CATALOG, ensure_topic_catalog
from app.modules.trend_research.service import classify_series


def test_catalog_matches_the_suggested_slate():
    titles = [item.title for item in TOPIC_CATALOG]
    assert len(titles) == 195
    assert len(set(titles)) == 195
    assert len({item.cluster_key for item in TOPIC_CATALOG}) == 195
    ranked = sorted((item for item in TOPIC_CATALOG if item.priority), key=lambda item: item.priority)
    assert [item.title for item in ranked] == PRIORITY_ORDER
    assert {item.series for item in TOPIC_CATALOG} <= set(DEFAULT_SERIES)
    assert sum(1 for item in TOPIC_CATALOG if item.series == "what_if") == 20
    assert sum(1 for item in TOPIC_CATALOG if item.series == "gaming") == 75
    assert classify_series("What If Earth Stopped Rotating for 5 Seconds?") == "what_if"
    assert classify_series("5 Hidden Secrets in Minecraft") == "gaming"


def test_ensure_topic_catalog_is_idempotent(db):
    channel = current_channel(db)
    assert ensure_topic_catalog(db, channel) == 195
    assert ensure_topic_catalog(db, channel) == 0
    db.expire_all()
    stored = db.scalar(
        select(func.count()).select_from(TopicIdea).where(TopicIdea.cluster_key.like("catalog-%"))
    )
    accepted = db.scalar(
        select(func.count())
        .select_from(TopicIdea)
        .where(TopicIdea.cluster_key.like("catalog-%"), TopicIdea.status == "accepted")
    )
    assert stored == 195
    assert accepted == 10
    first = db.scalars(
        select(TopicIdea).where(TopicIdea.title == "What If Earth Stopped Rotating for 5 Seconds?")
    ).one()
    assert first.status == "accepted"
    # Catalog ideas are a backlog: they must score below the default auto-accept threshold (75).
    assert 60 <= first.latest_score < 75


def test_catalog_sync_keeps_operator_edits(db):
    channel = current_channel(db)
    ensure_topic_catalog(db, channel)
    topic = db.scalars(
        select(TopicIdea).where(TopicIdea.cluster_key.like("catalog-%"), TopicIdea.status == "new")
    ).first()
    topic.title = "My edited premise"
    topic.latest_score = 88
    db.commit()
    ensure_topic_catalog(db, channel)
    db.expire_all()
    refreshed = db.get(TopicIdea, topic.id)
    assert refreshed.title == "My edited premise"
    assert refreshed.latest_score == 88
