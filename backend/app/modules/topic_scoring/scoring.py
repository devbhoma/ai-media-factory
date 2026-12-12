"""Deterministic topic score.

Weights (retune from our own analytics later, not from a single viral video):
momentum 25, audience interest 25, competition opportunity 20,
originality 15, production feasibility 15.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

from app.modules.topic_scoring.cluster import Cluster
from app.textutil import GAMING_HINTS, find_blocklist, text_similarity

WEIGHTS = {
    "momentum": 25.0,
    "audience_interest": 25.0,
    "competition": 20.0,
    "originality": 15.0,
    "feasibility": 15.0,
}


@dataclass
class Score:
    momentum: float
    audience_interest: float
    competition: float
    originality: float
    feasibility: float
    total: float
    decision: str

    def as_dict(self) -> dict:
        return {
            "momentum": self.momentum,
            "audience_interest": self.audience_interest,
            "competition": self.competition,
            "originality": self.originality,
            "feasibility": self.feasibility,
            "total": self.total,
            "decision": self.decision,
            "weights": WEIGHTS,
        }


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 1.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * pct
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return ordered[low]
    weight = rank - low
    return ordered[low] * (1 - weight) + ordered[high] * weight


def competition_points(item_count: int, max_views: int, distinct_channels: int) -> float:
    if item_count <= 1:
        base = 16
    elif item_count == 2:
        base = 14
    elif item_count <= 5:
        base = 10
    else:
        base = 6
    if max_views >= 1_000_000:
        base -= 4
    if distinct_channels >= 3 and max_views < 200_000:
        base += 2
    return float(max(0, min(20, base)))


def decision_label(total: float, feasibility: float) -> str:
    if feasibility <= 6:
        return "hard_to_produce"
    if total >= 75:
        return "strong"
    if total >= 50:
        return "review"
    return "weak"


def momentum_points(vph: float | None, vph_p90: float, ahead: bool, freshest_hours: float) -> float:
    if vph is None:
        normal = _clamp(1 - (freshest_hours / 168))
    else:
        normal = _clamp(math.log1p(vph) / math.log1p(max(vph_p90, 1.0)))
        if ahead:
            normal = min(1.0, normal * 1.15)
    return round(WEIGHTS["momentum"] * normal, 2)


def audience_points(
    *,
    views: int,
    like_rate: float,
    comment_rate: float,
    views_p90: float,
    freshest_hours: float,
) -> float:
    if views <= 0:
        recency = _clamp(1 - (freshest_hours / 168))
        return round(min(12.0, 6 + 6 * recency), 2)
    view_norm = _clamp(math.log1p(views) / math.log1p(max(views_p90, views, 1)))
    like_norm = _clamp(like_rate / 0.08)
    comment_norm = _clamp(comment_rate / 0.01)
    blended = 0.7 * view_norm + 0.2 * like_norm + 0.1 * comment_norm
    return round(WEIGHTS["audience_interest"] * blended, 2)


def originality_points(
    *,
    title: str,
    cluster_key: str,
    prior_scripted_keys: set[str],
    recent_titles: list[str],
    llm_value: float | None,
) -> float:
    # Hard penalties always win: the model must not be able to score a blocked or repeated topic back up.
    if find_blocklist(title):
        return 2.0
    if cluster_key in prior_scripted_keys:
        return 3.0
    if recent_titles and max(text_similarity(title, other) for other in recent_titles) >= 0.8:
        return 1.0
    if llm_value is not None:
        return round(_clamp(float(llm_value), 0, WEIGHTS["originality"]), 2)
    points = 12.0
    lowered = title.lower()
    if "what if" in lowered or lowered.endswith("?"):
        points += 2
    return float(min(WEIGHTS["originality"], points))


def feasibility_points(*, title: str, median_duration: int | None, llm_value: float | None) -> float:
    lowered = title.lower()
    if find_blocklist(lowered):
        return 2.0
    if llm_value is not None:
        return round(_clamp(float(llm_value), 0, WEIGHTS["feasibility"]), 2)
    if any(hint in lowered for hint in GAMING_HINTS):
        return 6.0
    if median_duration and median_duration > 480:
        return 8.0
    return 13.0


def ahead_of_channel(cluster: Cluster, baselines: dict[str, float]) -> bool:
    for item in cluster.items:
        baseline = baselines.get(item.channel_name or "")
        if baseline and item.views_per_hour and item.views_per_hour > 1.5 * baseline:
            return True
    return False


def channel_baselines(items: list) -> dict[str, float]:
    grouped: dict[str, list[float]] = {}
    for item in items:
        if item.channel_name and item.views_per_hour is not None:
            grouped.setdefault(item.channel_name, []).append(item.views_per_hour)
    baselines: dict[str, float] = {}
    for name, values in grouped.items():
        if len(values) < 2:
            continue
        ordered = sorted(values)
        baselines[name] = ordered[len(ordered) // 2]
    return baselines


def score_cluster(
    cluster: Cluster,
    *,
    now: datetime,
    vph_p90: float,
    views_p90: float,
    baselines: dict[str, float],
    prior_scripted_keys: set[str],
    recent_titles: list[str],
    llm_originality: float | None = None,
    llm_feasibility: float | None = None,
) -> Score:
    title = cluster.representative.title
    momentum = momentum_points(
        cluster.max_vph,
        vph_p90,
        ahead_of_channel(cluster, baselines),
        cluster.freshest_hours(now),
    )
    audience = audience_points(
        views=cluster.max_views,
        like_rate=cluster.best_like_rate,
        comment_rate=cluster.best_comment_rate,
        views_p90=views_p90,
        freshest_hours=cluster.freshest_hours(now),
    )
    competition = competition_points(
        len(cluster.items), cluster.max_views, cluster.distinct_channels
    )
    originality = originality_points(
        title=title,
        cluster_key=cluster.key,
        prior_scripted_keys=prior_scripted_keys,
        recent_titles=recent_titles,
        llm_value=llm_originality,
    )
    feasibility = feasibility_points(
        title=title,
        median_duration=cluster.median_duration,
        llm_value=llm_feasibility,
    )
    total = round(momentum + audience + competition + originality + feasibility, 2)
    return Score(
        momentum=momentum,
        audience_interest=audience,
        competition=competition,
        originality=originality,
        feasibility=feasibility,
        total=total,
        decision=decision_label(total, feasibility),
    )


def score_clusters(
    clusters: list[Cluster],
    *,
    now: datetime,
    baselines: dict[str, float],
    prior_scripted_keys: set[str],
    recent_titles: list[str],
    adjustments: dict[str, dict] | None = None,
) -> list[tuple[Cluster, Score]]:
    vph_values = [cluster.max_vph for cluster in clusters if cluster.max_vph is not None]
    view_values = [float(cluster.max_views) for cluster in clusters if cluster.max_views]
    vph_p90 = percentile(vph_values, 0.9) if vph_values else 1.0
    views_p90 = percentile(view_values, 0.9) if view_values else 1.0
    adjustments = adjustments or {}
    scored: list[tuple[Cluster, Score]] = []
    for cluster in clusters:
        hint = adjustments.get(cluster.key, {})
        scored.append(
            (
                cluster,
                score_cluster(
                    cluster,
                    now=now,
                    vph_p90=vph_p90,
                    views_p90=views_p90,
                    baselines=baselines,
                    prior_scripted_keys=prior_scripted_keys,
                    recent_titles=recent_titles,
                    llm_originality=_optional_float(hint.get("originality")),
                    llm_feasibility=_optional_float(hint.get("feasibility")),
                ),
            )
        )
    scored.sort(key=lambda pair: pair[1].total, reverse=True)
    return scored


def _optional_float(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
