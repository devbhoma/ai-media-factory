from dataclasses import dataclass

from app.textutil import significant_words

WINDOW_RANK = {"24h": 1, "72h": 2, "7d": 3}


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


def build_recommendations(perfs: list[Performance]) -> list[dict]:
    if not perfs:
        return []
    latest: dict[str, Performance] = {}
    for perf in perfs:
        current = latest.get(perf.episode_id)
        if current is None or WINDOW_RANK.get(perf.window, 0) >= WINDOW_RANK.get(current.window, 0):
            latest[perf.episode_id] = perf
    groups: dict[str, list[Performance]] = {}
    for perf in latest.values():
        groups.setdefault(perf.format or "short", []).append(perf)
    recommendations = []
    for video_format, items in groups.items():
        best = max(items, key=lambda item: (item.average_view_percentage or 0, item.views))
        keywords = significant_words(best.title)[:5]
        viewed = (
            f", {best.average_view_percentage:.0f}% viewed"
            if best.average_view_percentage is not None
            else ""
        )
        series_label = (best.series or "this series").replace("_", " ")
        recommendations.append(
            {
                "kind": "topic_seed",
                "summary": (
                    f"{series_label} is the strongest {video_format} pattern "
                    f"({best.views} views{viewed}). Make a new video in that form with a different premise."
                ),
                "payload": {
                    "keywords": keywords,
                    "episode_id": best.episode_id,
                    "format": video_format,
                    "series": best.series,
                    "views": best.views,
                    "average_view_percentage": best.average_view_percentage,
                    "do_not_reuse_title": best.title,
                    "pattern": "topic",
                },
                "source_episode_id": best.episode_id,
            }
        )
        if best.hook:
            recommendations.append(
                {
                    "kind": "hook",
                    "summary": "Opening hook from the strongest comparable video. Keep the energy, change the subject.",
                    "payload": {
                        "hook": best.hook,
                        "episode_id": best.episode_id,
                        "format": video_format,
                        "do_not_reuse_title": best.title,
                        "pattern": "hook",
                    },
                    "source_episode_id": best.episode_id,
                }
            )
        recommendations.append(
            {
                "kind": "structure",
                "summary": f"Series pattern to revisit with a new angle: {series_label}.",
                "payload": {
                    "series": best.series,
                    "format": video_format,
                    "episode_id": best.episode_id,
                    "pattern": "structure",
                },
                "source_episode_id": best.episode_id,
            }
        )
        if best.character:
            recommendations.append(
                {
                    "kind": "character",
                    "summary": f"The character {best.character} showed up in a stronger video. Use them in a new situation.",
                    "payload": {
                        "character": best.character,
                        "episode_id": best.episode_id,
                        "pattern": "character",
                    },
                    "source_episode_id": best.episode_id,
                }
            )
    return recommendations
