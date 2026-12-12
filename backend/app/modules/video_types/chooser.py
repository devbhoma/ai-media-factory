"""Choose a video format when nothing pins one ("auto").

Mostly exploit: the format whose published videos beat the channel's average views (with enough videos to
trust it). Sometimes explore: the format that suits the series, so new formats keep getting tested.
Deterministic for a given seed (story or topic id), so a retry picks the same format.
"""

import random

from app.core.config import get_settings
from app.modules.video_types.registry import REGISTRY, suited_type


def choose_video_type(db, channel, *, series: str = "", title: str = "", seed: str = "") -> dict:
    """Returns {"video_type", "basis": "performance"|"series_fit"|"explore", "reason"}."""

    from app.modules.analytics.rollups import baseline, rollup_map
    from app.modules.content_config.service import channel_automation

    prior = suited_type(series, title)
    min_videos = get_settings().pattern_min_videos
    channel_avg = float(baseline(db, channel.id).get("avg_views") or 0)
    ranked = []
    if channel_avg > 0:
        for key, row in rollup_map(db, channel.id, "video_type").items():
            if key in REGISTRY and row.sample_count >= min_videos:
                ratio = float((row.metrics or {}).get("avg_views") or 0) / channel_avg
                ranked.append((ratio, row.sample_count, key))
    ranked.sort(reverse=True)
    explore_ratio = channel_automation(channel).explore_ratio
    roll = random.Random(seed or title).random()

    if ranked and ranked[0][0] >= 1.0 and roll >= explore_ratio:
        ratio, videos, key = ranked[0]
        return {
            "video_type": key, "basis": "performance",
            "reason": f"{REGISTRY[key].label} averages {ratio:.2f}x channel views over {videos} videos",
        }
    if ranked and roll < explore_ratio:
        tested = {key for _, _, key in ranked}
        untested = [key for key in REGISTRY if key not in tested]
        if prior not in tested:
            pick = prior
        elif untested:
            pick = random.Random(f"{seed}:explore").choice(sorted(untested))
        else:
            pick = prior
        return {"video_type": pick, "basis": "explore", "reason": f"Testing {REGISTRY[pick].label} to learn how it performs"}
    return {
        "video_type": prior, "basis": "series_fit",
        "reason": f"{REGISTRY[prior].label} suits this series" + ("" if ranked else " (no format results yet)"),
    }
