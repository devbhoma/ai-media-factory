"""Where viewers leave: the steepest fall in YouTube's audience-retention curve, in seconds and scenes.

YouTube reports the curve as audienceWatchRatio at 100 points of elapsedVideoTimeRatio. Shorts loop, so the
opening often sits above 1.0 (replays); "still watching" is measured against the opening level.
"""

from __future__ import annotations

from statistics import median

from sqlalchemy import select

from app.models import Episode, Script, VideoAnalytics

MIN_VIDEOS = 3
WINDOW_ORDER = ("7d", "72h", "24h")  # prefer the most settled snapshot
STEP_S = 0.5
DROP_WINDOW_S = 2.0


def _curve(metrics: dict) -> list[tuple[float, float]]:
    points = []
    for item in (metrics or {}).get("retention") or []:
        try:
            points.append((float(item["elapsed"]), float(item["ratio"])))
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(points)


def _ratio_at(curve: list[tuple[float, float]], fraction: float) -> float:
    if fraction <= curve[0][0]:
        return curve[0][1]
    for (x0, y0), (x1, y1) in zip(curve, curve[1:]):
        if x0 <= fraction <= x1:
            return y0 if x1 == x0 else y0 + (y1 - y0) * (fraction - x0) / (x1 - x0)
    return curve[-1][1]


def video_drop(curve: list[tuple[float, float]], duration_s: float) -> dict | None:
    """Drop point (start of the steepest 2-second fall) and the share still watching at 3, 5 and 8 seconds."""

    if len(curve) < 10 or duration_s < 6:
        return None
    at = lambda s: _ratio_at(curve, min(1.0, s / duration_s))  # noqa: E731
    opening = max(at(t / 2) for t in range(0, 5)) or 1.0  # 0..2 s
    best_t, best_fall = 1.0, -1.0
    t = 1.0
    while t + DROP_WINDOW_S <= duration_s:
        fall = at(t) - at(t + DROP_WINDOW_S)
        if fall > best_fall:
            best_t, best_fall = t, fall
        t += STEP_S
    kept = {f"kept_{s}s": round(min(1.0, at(s) / opening), 2) for s in (3, 5, 8)}
    return {"drop_s": round(best_t + DROP_WINDOW_S / 2, 1), **kept}


def _first_scene_s(payload: dict) -> float | None:
    scenes = (payload or {}).get("scenes") or []
    try:
        return float(scenes[0].get("duration_seconds")) if scenes else None
    except (TypeError, ValueError):
        return None


def channel_drop_off(db, channel_id) -> dict | None:
    """Median drop point across published videos with a retention curve, or None with too few videos."""

    rows = db.execute(
        select(VideoAnalytics, Episode, Script)
        .join(Episode, Episode.id == VideoAnalytics.episode_id)
        .join(Script, Script.id == Episode.script_id)
        .where(VideoAnalytics.channel_id == channel_id, VideoAnalytics.window.in_(WINDOW_ORDER))
    ).all()
    best: dict = {}
    for snapshot, episode, script in rows:
        if not _curve(snapshot.metrics):
            continue
        rank = WINDOW_ORDER.index(snapshot.window)
        if episode.id not in best or rank < best[episode.id][0]:
            best[episode.id] = (rank, snapshot, episode, script)
    drops, firsts = [], []
    for _rank, snapshot, episode, script in best.values():
        payload = script.payload or {}
        duration = float(episode.duration_seconds or sum(
            float(scene.get("duration_seconds") or 0) for scene in payload.get("scenes") or []))
        drop = video_drop(_curve(snapshot.metrics), duration)
        if drop is None:
            continue
        drops.append(drop)
        first = _first_scene_s(payload)
        if first:
            firsts.append(first)
    if len(drops) < MIN_VIDEOS:
        return None
    result = {
        "videos": len(drops),
        "drop_s": round(median(d["drop_s"] for d in drops), 1),
        "first_scene_s": round(median(firsts), 1) if firsts else None,
        **{key: round(median(d[key] for d in drops), 2) for key in ("kept_3s", "kept_5s", "kept_8s")},
    }
    result["target_first_scene_s"] = int(max(3, min(6, round(result["drop_s"] - 1))))
    return result


def _where(drop: dict) -> str:
    first = drop.get("first_scene_s")
    if not first:
        return ""
    if abs(drop["drop_s"] - first) <= 2:
        return f", as the first scene ends (first scenes run about {first:.0f} s)"
    if drop["drop_s"] < first:
        return f", during the first scene (about {first:.0f} s long)"
    return ", after the first scene"


def insight(drop: dict) -> dict:
    """An insight card in the same shape as the other analytics insights."""

    videos = drop["videos"]
    target = drop["target_first_scene_s"]
    return {
        "id": "drop_off:retention_curve:channel",
        "kind": "drop_off",
        "dimension": "retention_curve",
        "key": "channel",
        "label": "Where viewers leave",
        "summary": (f"Most viewers leave at about {drop['drop_s']:.0f} s{_where(drop)}; "
                    f"{drop['kept_8s'] * 100:.0f}% are still watching at 8 s."),
        "action": (f"Keep the first scene to about {target} s and make the problem clear by then; "
                   f"something new should happen before {target + 1} s."),
        "basis": "actual",
        "confidence": "high" if videos >= 8 else "medium" if videos >= 4 else "low",
        "evidence": {"videos": videos, "ratio": 1.0, "avg_views": None, "channel_avg_views": None,
                     "avg_view_percentage": None, "engagement_rate": None, "cost_per_1k_views": None,
                     "drop_s": drop["drop_s"], "first_scene_s": drop["first_scene_s"],
                     "kept_3s": drop["kept_3s"], "kept_5s": drop["kept_5s"], "kept_8s": drop["kept_8s"]},
    }


def opening_rule(drop: dict | None) -> str:
    """The writer's instruction for the first scene, from this channel's own retention curves."""

    if not drop:
        return ""
    target = drop["target_first_scene_s"]
    return (f"This channel's viewers leave at about {drop['drop_s']:.0f} seconds. The first scene must be at most "
            f"{target} seconds of speech (one or two short lines) and must show the problem or surprise; "
            f"the second scene must change place, character or action.")
