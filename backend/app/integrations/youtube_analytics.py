from datetime import date

from googleapiclient.discovery import build

CORE_METRICS = (
    "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,"
    "likes,comments,shares,subscribersGained"
)
OPTIONAL_METRICS = ("impressions", "impressionClickThroughRate", "estimatedRevenue")


class YouTubeAnalyticsClient:
    def __init__(self, credentials):
        self._service = build(
            "youtubeAnalytics",
            "v2",
            credentials=credentials,
            cache_discovery=False,
            static_discovery=True,
        )

    def fetch(self, video_id: str, start_date: date, end_date: date) -> dict:
        if end_date < start_date:
            end_date = start_date
        metrics = self._query(video_id, start_date, end_date, CORE_METRICS)
        for name in OPTIONAL_METRICS:
            try:
                metrics.update(self._query(video_id, start_date, end_date, name))
            except Exception:
                continue
        try:
            metrics["retention"] = self._retention(video_id, start_date, end_date)
        except Exception:
            metrics["retention"] = []
        return metrics

    def _query(self, video_id: str, start_date: date, end_date: date, metrics: str) -> dict:
        response = (
            self._service.reports()
            .query(
                ids="channel==MINE",
                startDate=start_date.isoformat(),
                endDate=end_date.isoformat(),
                metrics=metrics,
                filters=f"video=={video_id}",
            )
            .execute()
        )
        headers = [header["name"] for header in response.get("columnHeaders") or []]
        rows = response.get("rows") or []
        if not rows:
            return {name: 0 for name in metrics.split(",")}
        return dict(zip(headers, rows[0]))

    def _retention(self, video_id: str, start_date: date, end_date: date) -> list[dict]:
        response = (
            self._service.reports()
            .query(
                ids="channel==MINE",
                startDate=start_date.isoformat(),
                endDate=end_date.isoformat(),
                metrics="audienceWatchRatio",
                dimensions="elapsedVideoTimeRatio",
                filters=f"video=={video_id}",
            )
            .execute()
        )
        points = []
        for row in response.get("rows") or []:
            if len(row) >= 2:
                points.append({"elapsed": row[0], "ratio": row[1]})
        return points


class YouTubeStatsClient:
    """Live counters from the YouTube Data API. Unlike Analytics reports these have no 2-day lag,
    so they give a first signal on the day a video goes out. One request covers up to 50 videos."""

    BATCH = 50

    def __init__(self, credentials):
        self._service = build("youtube", "v3", credentials=credentials, cache_discovery=False, static_discovery=True)

    def channel_totals(self) -> dict:
        """Subscribers, views and public videos of the signed-in channel (one request, one unit)."""
        response = self._service.channels().list(part="statistics", mine=True).execute()
        items = response.get("items") or []
        stats = (items[0].get("statistics") or {}) if items else {}
        return {
            "subscribers": _int(stats.get("subscriberCount")),
            "views": _int(stats.get("viewCount")),
            "videos": _int(stats.get("videoCount")),
            "hidden_subscribers": bool(stats.get("hiddenSubscriberCount")),
        }

    def statistics(self, video_ids: list[str]) -> tuple[dict[str, dict], int]:
        """Returns ({video_id: counters}, requests made). Videos YouTube no longer returns are absent."""
        found: dict[str, dict] = {}
        requests = 0
        for start in range(0, len(video_ids), self.BATCH):
            batch = video_ids[start : start + self.BATCH]
            response = self._service.videos().list(part="statistics,status", id=",".join(batch), maxResults=self.BATCH).execute()
            requests += 1
            for item in response.get("items") or []:
                stats = item.get("statistics") or {}
                found[item["id"]] = {
                    "views": _int(stats.get("viewCount")),
                    "likes": _int(stats.get("likeCount")),
                    "comments": _int(stats.get("commentCount")),
                    "privacy": (item.get("status") or {}).get("privacyStatus") or "",
                }
        return found, requests


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0
