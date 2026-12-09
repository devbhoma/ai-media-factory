import urllib.parse
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

import httpx

from app.modules.trend_research.types import RawTrend


def google_news_url(keyword: str) -> str:
    query = urllib.parse.quote(keyword)
    return f"https://news.google.com/rss/search?q={query}&hl=en-US&gl=US&ceid=US:en"


def parse_rss(xml_bytes: bytes, keyword: str) -> list[RawTrend]:
    root = ET.fromstring(xml_bytes)
    trends: list[RawTrend] = []
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if not title or not link:
            continue
        source = item.find("source")
        channel_name = source.text.strip() if source is not None and source.text else "News"
        suffix = f" - {channel_name}"
        if channel_name and title.endswith(suffix):
            title = title[: -len(suffix)].strip()
        published = None
        pub = item.findtext("pubDate")
        if pub:
            try:
                published = parsedate_to_datetime(pub)
                if published.tzinfo is None:
                    from datetime import timezone

                    published = published.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError, IndexError):
                published = None
        trends.append(
            RawTrend(
                source_kind="rss",
                external_id=link[:300],
                title=title,
                url=link,
                channel_name=channel_name,
                published_at=published,
                keyword=keyword,
            )
        )
    return trends


class RssNewsCollector:
    name = "rss"
    source_kind = "rss"

    def __init__(self, client: httpx.Client | None = None, on_usage=None):
        self.client = client or httpx.Client(timeout=20, follow_redirects=True)
        self._owns_client = client is None
        self.on_usage = on_usage

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def collect(self, keywords: list[str]) -> list[RawTrend]:
        trends: list[RawTrend] = []
        for keyword in keywords[:12]:
            response = self.client.get(google_news_url(keyword))
            response.raise_for_status()
            if self.on_usage:
                self.on_usage(
                    provider="rss",
                    operation="google_news",
                    units=1,
                    estimated_cost_usd=0,
                    detail={"keyword": keyword},
                )
            trends.extend(parse_rss(response.content, keyword)[:8])
        return trends
