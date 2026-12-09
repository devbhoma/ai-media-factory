from datetime import timedelta

from app.core.time import utcnow
from app.modules.topic_scoring.cluster import cluster_items
from app.modules.topic_scoring.scoring import (
    competition_points,
    decision_label,
    feasibility_points,
    originality_points,
    score_clusters,
)
from app.modules.trend_research.types import RawTrend


def _item(title, views=None, hours=8, channel="Desk", duration=40, likes=0, comments=0):
    return RawTrend(
        source_kind="test",
        external_id=title,
        title=title,
        url=f"https://example.com/{title}",
        channel_name=channel,
        published_at=utcnow() - timedelta(hours=hours),
        view_count=views,
        like_count=likes,
        comment_count=comments,
        duration_seconds=duration,
    )


def test_near_duplicate_titles_cluster_together():
    items = [
        _item("What If Earth Stopped Rotating for Five Seconds", views=80000),
        _item("What if Earth stopped rotating", views=5000, hours=10, channel="Other"),
        _item("Five strange facts about the deep ocean", views=1000, hours=12),
    ]
    for item in items:
        item.views_per_hour = (item.view_count or 0) / 8
    clusters = cluster_items(items)
    assert len(clusters) == 2


def test_competition_drops_as_the_cluster_gets_crowded():
    assert competition_points(1, 1000, 1) > competition_points(8, 1000, 4)


def test_franchise_topics_are_hard_to_produce():
    assert feasibility_points(title="Minecraft noob vs pro challenge", median_duration=600, llm_value=None) <= 6
    assert feasibility_points(title="What if gravity blinked", median_duration=40, llm_value=None) == 13


def test_scores_stay_inside_their_weights_and_rank_momentum():
    now = utcnow()
    slow = _item("A quiet library fact about dust", views=100, hours=20)
    fast = _item("What if the harbor lantern went out", views=50000, hours=4)
    for item, hours in ((slow, 20), (fast, 4)):
        item.views_per_hour = item.view_count / hours
    clusters = cluster_items([slow, fast])
    scored = score_clusters(
        clusters,
        now=now,
        baselines={},
        prior_scripted_keys=set(),
        recent_titles=[],
    )
    assert scored[0][0].representative.title == fast.title
    for _cluster, score in scored:
        assert 0 <= score.momentum <= 25
        assert 0 <= score.audience_interest <= 25
        assert 0 <= score.competition <= 20
        assert 0 <= score.originality <= 15
        assert 0 <= score.feasibility <= 15
        assert score.total == round(
            score.momentum + score.audience_interest + score.competition + score.originality + score.feasibility,
            2,
        )


def test_originality_drops_for_a_scripted_cluster_and_decision_label():
    assert originality_points(
        title="What if dust learned manners?",
        cluster_key="dust learned manners",
        prior_scripted_keys={"dust learned manners"},
        recent_titles=[],
        llm_value=None,
    ) == 3
    assert decision_label(80, 13) == "strong"
    assert decision_label(80, 2) == "hard_to_produce"
    assert decision_label(40, 13) == "weak"
