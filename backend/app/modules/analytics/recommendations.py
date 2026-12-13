"""Turn published-video performance into patterns for the next scripts.

A pattern is trusted ("confidence": "high") only when a whole series has at least `pattern_min_videos`
published videos in that format; then the recommendation describes the group's averages and its best hooks.
With less evidence the strongest single video is used as an early signal ("confidence": "low").
"""

from collections import Counter
from dataclasses import dataclass
from statistics import mean

from app.textutil import significant_words

# Live counters are used only until a settled window exists.
WINDOW_RANK = {"live": 0, "24h": 1, "72h": 2, "7d": 3}


@dataclass
class Performance:
    episode_id: str
    title: str
    series: str
    format: str
    hook: str
    character: str | None
    views: int
    average_view_percentage: float | None
    window: str


def _min_videos() -> int:
    from app.core.config import get_settings

    return max(1, get_settings().pattern_min_videos)


def _score(items: list[Performance], format_avg_views: float) -> float:
    """Relative views and retention, equally weighted."""

    views = mean(item.views for item in items) / format_avg_views if format_avg_views else 0
    retention = mean((item.average_view_percentage or 0) for item in items) / 100
    return 0.5 * views + 0.5 * retention


def _keywords(items: list[Performance]) -> list[str]:
    counts = Counter(word for item in items for word in dict.fromkeys(significant_words(item.title)))
    return [word for word, _ in counts.most_common(5)]


def build_recommendations(perfs: list[Performance], min_videos: int | None = None) -> list[dict]:
    if not perfs:
        return []
    needed = min_videos or _min_videos()
    latest: dict[str, Performance] = {}
    for perf in perfs:
        current = latest.get(perf.episode_id)
        if current is None or WINDOW_RANK.get(perf.window, -1) >= WINDOW_RANK.get(current.window, -1):
            latest[perf.episode_id] = perf
    by_format: dict[str, list[Performance]] = {}
    for perf in latest.values():
        by_format.setdefault(perf.format or "short", []).append(perf)

    recommendations = []
    for video_format, items in by_format.items():
        format_avg = mean(item.views for item in items) or 1
        groups: dict[str, list[Performance]] = {}
        for item in items:
            groups.setdefault(item.series or "", []).append(item)
        trusted = {series: group for series, group in groups.items() if len(group) >= needed}
        if trusted:
            series, group = max(trusted.items(), key=lambda pair: _score(pair[1], format_avg))
            confidence = "high"
            best = max(group, key=lambda item: (item.average_view_percentage or 0, item.views))
            avg_views = int(mean(item.views for item in group))
            retentions = [item.average_view_percentage for item in group if item.average_view_percentage is not None]
            avg_retention = mean(retentions) if retentions else None
            evidence = f"{len(group)} videos, {avg_views} average views" + (
                f", {avg_retention:.0f}% average viewed" if avg_retention is not None else ""
            )
        else:
            best = max(items, key=lambda item: (item.average_view_percentage or 0, item.views))
            series, group, confidence = best.series, [best], "low"
            evidence = f"early signal from 1 video: {best.views} views" + (
                f", {best.average_view_percentage:.0f}% viewed" if best.average_view_percentage is not None else ""
            )
        series_label = (series or "this series").replace("_", " ")
        recommendations.append({
            "kind": "topic_seed",
            "summary": (
                f"{series_label} is the strongest {video_format} pattern ({evidence}). "
                "Make a new video in that form with a different premise."
            ),
            "payload": {
                "keywords": _keywords(group),
                "episode_id": best.episode_id,
                "format": video_format,
                "series": series,
                "views": best.views,
                "average_view_percentage": best.average_view_percentage,
                "do_not_reuse_title": best.title,
                "pattern": "topic",
                "confidence": confidence,
                "videos": len(group),
            },
            "source_episode_id": best.episode_id,
        })
        hooks = sorted(
            (item for item in items if item.hook),
            key=lambda item: (item.average_view_percentage or 0, item.views),
            reverse=True,
        )[:3]
        if hooks:
            recommendations.append({
                "kind": "hook",
                "summary": "Opening hooks from the best-retained videos. Keep the energy, change the subject.",
                "payload": {
                    "hook": hooks[0].hook,
                    "hooks": [item.hook for item in hooks],
                    "episode_id": hooks[0].episode_id,
                    "format": video_format,
                    "do_not_reuse_title": hooks[0].title,
                    "pattern": "hook",
                    "confidence": "high" if len(items) >= needed else "low",
                },
                "source_episode_id": hooks[0].episode_id,
            })
        recommendations.append({
            "kind": "structure",
            "summary": f"Series pattern to revisit with a new angle: {series_label} ({evidence}).",
            "payload": {
                "series": series,
                "format": video_format,
                "episode_id": best.episode_id,
                "pattern": "structure",
                "confidence": confidence,
            },
            "source_episode_id": best.episode_id,
        })
        if best.character:
            recommendations.append({
                "kind": "character",
                "summary": f"The character {best.character} showed up in a stronger video. Use them in a new situation.",
                "payload": {"character": best.character, "episode_id": best.episode_id, "pattern": "character"},
                "source_episode_id": best.episode_id,
            })
    return recommendations
