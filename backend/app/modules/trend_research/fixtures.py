from datetime import timedelta

from app.core.time import utcnow
from app.modules.trend_research.types import RawTrend


def sample_trends(now=None) -> list[RawTrend]:
    """Labeled sample used only when RESEARCH_FIXTURES is on, and by tests."""

    moment = now or utcnow()
    return [
        RawTrend(
            source_kind="fixture",
            external_id="earth-strong",
            title="What If Earth Stopped Rotating for Five Seconds",
            url="https://example.com/watch?v=earth-strong",
            channel_name="Nova Desk",
            published_at=moment - timedelta(hours=8),
            view_count=80000,
            like_count=4000,
            comment_count=200,
            duration_seconds=40,
            keyword="what if earth",
        ),
        RawTrend(
            source_kind="fixture",
            external_id="earth-weak",
            title="What if Earth stopped rotating",
            url="https://example.com/watch?v=earth-weak",
            channel_name="Tiny Lab",
            published_at=moment - timedelta(hours=10),
            view_count=5000,
            like_count=200,
            comment_count=10,
            duration_seconds=35,
            keyword="what if earth",
        ),
        RawTrend(
            source_kind="fixture",
            external_id="ocean-facts",
            title="Five strange facts about the deep ocean",
            url="https://example.com/watch?v=ocean-facts",
            channel_name="Fact Lamp",
            published_at=moment - timedelta(hours=20),
            view_count=20000,
            like_count=1500,
            comment_count=80,
            duration_seconds=50,
            keyword="strange science facts",
        ),
        RawTrend(
            source_kind="fixture",
            external_id="office-robot",
            title="The funniest robot in the office",
            url="https://example.com/watch?v=office-robot",
            channel_name="Joke Signal",
            published_at=moment - timedelta(hours=12),
            view_count=15000,
            like_count=900,
            comment_count=40,
            duration_seconds=38,
            keyword="funny unexpected moments",
        ),
        RawTrend(
            source_kind="fixture",
            external_id="minecraft-challenge",
            title="Minecraft noob vs pro challenge",
            url="https://example.com/watch?v=minecraft-challenge",
            channel_name="Block Rush",
            published_at=moment - timedelta(hours=5),
            view_count=900000,
            like_count=20000,
            comment_count=1000,
            duration_seconds=600,
            keyword="gaming",
        ),
        RawTrend(
            source_kind="fixture",
            external_id="space-rss",
            title="A new space telescope just opened its eye",
            url="https://example.com/news/space-telescope",
            channel_name="Wire",
            published_at=moment - timedelta(hours=3),
            keyword="space discoveries",
        ),
    ]


class FixtureCollector:
    name = "fixture"
    source_kind = "fixture"

    def collect(self, keywords: list[str]) -> list[RawTrend]:
        del keywords
        return sample_trends()
