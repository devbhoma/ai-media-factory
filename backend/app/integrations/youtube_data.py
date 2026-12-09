import re
from datetime import datetime, timedelta, timezone

import httpx

from app.modules.trend_research.types import RawTrend

SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
_DURATION = re.compile(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?")


def parse_iso8601_duration(value: str | None) -> int | None:
    if not value:
        return None
    match = _DURATION.fullmatch(value)
    if not match:
        return None
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    seconds = int(match.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


def parse_youtube_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


class YouTubeSearchCollector:
    """Public search plus a batched videos.list. search.list costs 100 quota units."""

    name = "youtube_search"
    source_kind = "youtube_search"

    def __init__(self, api_key: str, client: httpx.Client | None = None, on_usage=None, now=None):
        self.api_key = api_key
        self.client = client or httpx.Client(timeout=20)
        self._owns_client = client is None
        self.on_usage = on_usage
        self.now = now

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def collect(self, keywords: list[str]) -> list[RawTrend]:
        if not self.api_key:
            raise RuntimeError("YouTube API key is not configured")
        moment = self.now or datetime.now(timezone.utc)
        after_recent = (moment - timedelta(hours=48)).strftime("%Y-%m-%dT%H:%M:%SZ")
        after_week = (moment - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
        found: dict[str, dict] = {}
        searches = 0
        for keyword in keywords[:12]:
            for order, published_after in (("viewCount", after_week), ("date", after_recent)):
                if searches >= 24:
                    break
                payload = self._get(
                    SEARCH_URL,
                    {
                        "part": "snippet",
                        "type": "video",
                        "q": keyword,
                        "order": order,
                        "publishedAfter": published_after,
                        "maxResults": 5,
                        "relevanceLanguage": "en",
                        "safeSearch": "moderate",
                        "key": self.api_key,
                    },
                )
                searches += 1
                self._usage("search.list", 100, {"keyword": keyword, "order": order})
                for item in payload.get("items", []):
                    video_id = (item.get("id") or {}).get("videoId")
                    snippet = item.get("snippet") or {}
                    if not video_id or video_id in found:
                        continue
                    found[video_id] = {"snippet": snippet, "keyword": keyword}
        self._fill_statistics(found)
        trends: list[RawTrend] = []
        for video_id, info in found.items():
            snippet = info["snippet"]
            title = (snippet.get("title") or "").strip()
            if not title:
                continue
            trends.append(
                RawTrend(
                    source_kind=self.source_kind,
                    external_id=video_id,
                    title=title,
                    url=f"https://www.youtube.com/watch?v={video_id}",
                    channel_name=snippet.get("channelTitle") or "",
                    published_at=parse_youtube_time(snippet.get("publishedAt")),
                    view_count=info.get("view_count"),
                    like_count=info.get("like_count"),
                    comment_count=info.get("comment_count"),
                    duration_seconds=info.get("duration_seconds"),
                    keyword=info["keyword"],
                    raw={"video_id": video_id},
                )
            )
        return trends

    def _fill_statistics(self, found: dict[str, dict]) -> None:
        ids = list(found)
        for start in range(0, len(ids), 50):
            chunk = ids[start : start + 50]
            if not chunk:
                continue
            payload = self._get(
                VIDEOS_URL,
                {
                    "part": "statistics,contentDetails",
                    "id": ",".join(chunk),
                    "key": self.api_key,
                },
            )
            self._usage("videos.list", 1, {"count": len(chunk)})
            for item in payload.get("items", []):
                video_id = item.get("id")
                if video_id not in found:
                    continue
                stats = item.get("statistics") or {}
                details = item.get("contentDetails") or {}
                found[video_id]["view_count"] = _int_or_none(stats.get("viewCount"))
                found[video_id]["like_count"] = _int_or_none(stats.get("likeCount"))
                found[video_id]["comment_count"] = _int_or_none(stats.get("commentCount"))
                found[video_id]["duration_seconds"] = parse_iso8601_duration(details.get("duration"))

    def _get(self, url: str, params: dict) -> dict:
        response = self.client.get(url, params=params)
        response.raise_for_status()
        payload = response.json()
        if payload.get("error"):
            message = payload["error"].get("message") or "YouTube API error"
            raise RuntimeError(message)
        return payload

    def _usage(self, operation: str, units: int, detail: dict) -> None:
        if self.on_usage:
            self.on_usage(provider="youtube", operation=operation, units=units, estimated_cost_usd=0, detail=detail)


def _int_or_none(value) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
