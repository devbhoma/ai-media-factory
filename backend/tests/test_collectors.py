from app.integrations.rss_news import parse_rss
from app.integrations.youtube_data import YouTubeSearchCollector, parse_iso8601_duration


RSS = b"""<?xml version="1.0"?>
<rss><channel>
<item>
  <title>What if gravity blinked - Wire</title>
  <link>https://news.example/gravity</link>
  <pubDate>Mon, 07 Dec 2026 06:00:00 GMT</pubDate>
  <source>Wire</source>
</item>
</channel></rss>
"""


def test_duration_parser():
    assert parse_iso8601_duration("PT45S") == 45
    assert parse_iso8601_duration("PT1H2M3S") == 3723
    assert parse_iso8601_duration("PT5M") == 300


def test_rss_parser_strips_source_suffix():
    items = parse_rss(RSS, "gravity")
    assert items[0].title == "What if gravity blinked"
    assert items[0].channel_name == "Wire"
    assert items[0].published_at is not None


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload
        self.status_code = 200

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class FakeClient:
    def __init__(self):
        self.calls = []

    def get(self, url, params=None):
        self.calls.append((url, params))
        if "search" in url:
            return FakeResponse(
                {
                    "items": [
                        {
                            "id": {"videoId": "abc123"},
                            "snippet": {
                                "title": "What if the tide forgot the harbor",
                                "channelTitle": "Nova",
                                "publishedAt": "2026-12-07T00:00:00Z",
                            },
                        }
                    ]
                }
            )
        return FakeResponse(
            {
                "items": [
                    {
                        "id": "abc123",
                        "statistics": {"viewCount": "1200", "likeCount": "40", "commentCount": "3"},
                        "contentDetails": {"duration": "PT40S"},
                    }
                ]
            }
        )


def test_youtube_collector_batches_statistics_and_counts_quota():
    usage = []
    client = FakeClient()
    collector = YouTubeSearchCollector("key", client=client, on_usage=lambda **kwargs: usage.append(kwargs))
    items = collector.collect(["harbor"])
    assert items[0].view_count == 1200
    assert items[0].duration_seconds == 40
    assert sum(row["units"] for row in usage if row["operation"] == "search.list") == 200
    assert any(row["operation"] == "videos.list" and row["units"] == 1 for row in usage)
