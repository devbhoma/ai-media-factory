from dataclasses import dataclass, field
from typing import Any

from app.textutil import jaccard, tokenize


@dataclass
class Cluster:
    key: str
    items: list[Any] = field(default_factory=list)
    tokens: set[str] = field(default_factory=set)

    def add(self, item: Any, tokens: set[str]) -> None:
        self.items.append(item)
        self.tokens |= tokens

    @property
    def representative(self) -> Any:
        return max(
            self.items,
            key=lambda item: (
                item.views_per_hour if item.views_per_hour is not None else -1,
                item.view_count or -1,
            ),
        )

    @property
    def max_vph(self) -> float | None:
        values = [item.views_per_hour for item in self.items if item.views_per_hour is not None]
        return max(values) if values else None

    @property
    def max_views(self) -> int:
        values = [item.view_count for item in self.items if item.view_count]
        return max(values) if values else 0

    @property
    def best_like_rate(self) -> float:
        rates = [
            (item.like_count or 0) / item.view_count
            for item in self.items
            if item.view_count
        ]
        return max(rates) if rates else 0.0

    @property
    def best_comment_rate(self) -> float:
        rates = [
            (item.comment_count or 0) / item.view_count
            for item in self.items
            if item.view_count
        ]
        return max(rates) if rates else 0.0

    @property
    def distinct_channels(self) -> int:
        return len({item.channel_name for item in self.items if item.channel_name})

    @property
    def median_duration(self) -> int | None:
        values = sorted(
            item.duration_seconds for item in self.items if item.duration_seconds
        )
        if not values:
            return None
        return values[len(values) // 2]

    def freshest_hours(self, now) -> float:
        from app.core.time import as_utc

        hours: list[float] = []
        for item in self.items:
            if item.published_at is None:
                continue
            published = as_utc(item.published_at)
            hours.append(max(0.0, (as_utc(now) - published).total_seconds() / 3600))
        return min(hours) if hours else 168.0


def cluster_items(items: list[Any], threshold: float = 0.5) -> list[Cluster]:
    grouped: list[Cluster] = []
    for item in items:
        tokens = tokenize(item.title)
        placed = False
        for cluster in grouped:
            if jaccard(tokens, cluster.tokens) >= threshold:
                cluster.add(item, tokens)
                placed = True
                break
        if not placed:
            grouped.append(Cluster(key="", items=[item], tokens=set(tokens)))

    merged: dict[str, Cluster] = {}
    for cluster in grouped:
        cluster.key = _key_for(cluster.representative.title)
        existing = merged.get(cluster.key)
        if existing is None:
            merged[cluster.key] = cluster
            continue
        for item in cluster.items:
            existing.add(item, tokenize(item.title))
    return list(merged.values())


def _key_for(title: str) -> str:
    chosen = tokenize(title)
    if not chosen:
        return " ".join(title.lower().split())[:180]
    return " ".join(sorted(chosen)[:8])
