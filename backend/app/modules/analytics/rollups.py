"""Roll actual YouTube metrics up to categories, topics, stories and production choices.

Only measured data goes in here. AI predictions live on Story rows and are never blended in.
"""

import uuid
from collections import defaultdict

from sqlalchemy import delete, func, select

from app.core.time import IST, as_utc, utcnow
from app.models import APIUsage, Channel, Episode, PerformanceRollup, Script, Story, TopicIdea, VideoAnalytics
from app.modules.categories.service import CategoryIndex
from app.modules.content_config.options import (
    PRODUCTION_STYLES,
    STORYTELLING_STYLES,
    VIDEO_TYPE_TO_STYLE,
    VISUAL_STYLES,
    label,
)

WINDOW_PREFERENCE = ("7d", "72h", "24h", "live")
PUBLISHED = ("uploaded_private", "unlisted", "scheduled", "public")


def min_sample() -> int:
    """Published videos needed before a topic/category/format pattern is trusted (settings.pattern_min_videos)."""

    from app.core.config import get_settings

    return max(1, get_settings().pattern_min_videos)

ANIMAL_RIGS = {"bear", "rabbit", "bird", "owl", "lion", "tiger", "elephant", "fox", "deer", "frog", "monkey", "cat", "dog"}
FANTASY_RIGS = {"alien"}
ROBOT_RIGS = {"robot"}

DIMENSION_LABELS = {
    "channel": "Channel",
    "category": "Category",
    "topic": "Topic",
    "story": "Story",
    "video_type": "Video type",
    "production_style": "Production style",
    "visual_style": "Visual style",
    "storytelling": "Storytelling style",
    "character_type": "Character type",
    "duration_bucket": "Video duration",
    "hook_type": "Opening hook",
    "publish_hour": "Publishing time (IST)",
    "publish_weekday": "Publishing day",
    "format": "Content format",
    "template": "Video template",
}


def _num(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def character_kind(rig: str) -> str:
    if rig in ROBOT_RIGS:
        return "robot"
    if rig in ANIMAL_RIGS:
        return "animal"
    if rig in FANTASY_RIGS:
        return "fantasy"
    return "human"


def hook_type(hook: str) -> str:
    text = (hook or "").strip().lower()
    if not text:
        return "none"
    if text.startswith("what if"):
        return "what_if"
    if "?" in text:
        return "question"
    if any(char.isdigit() for char in text):
        return "number"
    if any(word in text for word in ("never", "nobody", "secret", "no one", "nothing", "impossible")):
        return "curiosity_claim"
    return "statement"


def duration_bucket(seconds: float | None) -> str | None:
    if not seconds:
        return None
    for limit, name in ((20, "under 20s"), (35, "20-35s"), (50, "35-50s"), (61, "50-60s")):
        if seconds < limit:
            return name
    return "over 60s"


def _latest_metrics(rows: list[VideoAnalytics]) -> dict:
    best = None
    for row in rows:
        rank = WINDOW_PREFERENCE.index(row.window) if row.window in WINDOW_PREFERENCE else 99
        if best is None or rank < best[0]:
            best = (rank, row)
    return dict(best[1].metrics or {}) | {"_window": best[1].window} if best else {}


def episode_facts(db, channel_id: uuid.UUID) -> list[dict]:
    episodes = list(db.scalars(select(Episode).where(
        Episode.channel_id == channel_id, Episode.state.in_(PUBLISHED), Episode.youtube_video_id.is_not(None),
    )).all())
    if not episodes:
        return []
    ids = [episode.id for episode in episodes]
    analytics: dict = defaultdict(list)
    for row in db.scalars(select(VideoAnalytics).where(VideoAnalytics.episode_id.in_(ids))).all():
        analytics[row.episode_id].append(row)
    scripts = {row.id: row for row in db.scalars(select(Script).where(Script.id.in_([e.script_id for e in episodes]))).all()}
    stories = {row.id: row for row in db.scalars(select(Story).where(
        Story.id.in_([s.story_id for s in scripts.values() if s.story_id])
    )).all()}
    topics = {row.id: row for row in db.scalars(select(TopicIdea).where(TopicIdea.id.in_({e.topic_id for e in episodes}))).all()}
    costs = dict(db.execute(
        select(APIUsage.episode_id, func.sum(APIUsage.estimated_cost_usd))
        .where(APIUsage.episode_id.in_(ids)).group_by(APIUsage.episode_id)
    ).all())
    facts = []
    for episode in episodes:
        metrics = _latest_metrics(analytics.get(episode.id, []))
        if not metrics:
            continue
        script = scripts.get(episode.script_id)
        facts.append({
            "episode": episode,
            "metrics": metrics,
            "script": script,
            "story": stories.get(script.story_id) if script and script.story_id else None,
            "topic": topics.get(episode.topic_id),
            "cost": _num(costs.get(episode.id)) + _num(getattr(stories.get(script.story_id) if script and script.story_id else None, "gen_cost_usd", 0)),
        })
    return facts


def _keys_for(fact: dict, index: CategoryIndex) -> list[tuple[str, str, str]]:
    episode: Episode = fact["episode"]
    script: Script | None = fact["script"]
    story: Story | None = fact["story"]
    topic: TopicIdea | None = fact["topic"]
    payload = (script.payload if script else None) or {}
    config = (script.content_config if script else None) or {}
    keys = [("channel", "all", "All videos")]
    if topic is not None:
        keys.append(("topic", str(topic.id), topic.title))
        for category in index.ancestors(topic.category_id):
            keys.append(("category", str(category.id), " > ".join(index.path_names(category.id))))
    if story is not None:
        keys.append(("story", str(story.id), story.title))
    video_type = episode.video_type or payload.get("video_type") or "2d_animated"
    keys.append(("video_type", video_type, video_type.replace("_", " ")))
    style = config.get("production_style") or VIDEO_TYPE_TO_STYLE.get(video_type)
    if style:
        keys.append(("production_style", style, label(PRODUCTION_STYLES, style)))
    if config.get("visual_style"):
        keys.append(("visual_style", config["visual_style"], label(VISUAL_STYLES, config["visual_style"])))
    for item in config.get("storytelling_styles") or []:
        keys.append(("storytelling", item, label(STORYTELLING_STYLES, item)))
    kinds = {character_kind(str(c.get("rig_type") or "")) for c in payload.get("characters") or [] if isinstance(c, dict)}
    for kind in sorted(kinds or {"none"}):
        keys.append(("character_type", kind, kind.replace("_", " ")))
    bucket = duration_bucket(episode.duration_seconds)
    if bucket:
        keys.append(("duration_bucket", bucket, bucket))
    hook = hook_type(payload.get("hook") or "")
    keys.append(("hook_type", hook, hook.replace("_", " ")))
    if episode.published_at:
        local = as_utc(episode.published_at).astimezone(IST)
        start = (local.hour // 3) * 3
        keys.append(("publish_hour", f"{start:02d}-{start + 3:02d}", f"{start:02d}:00-{start + 3:02d}:00"))
        keys.append(("publish_weekday", local.strftime("%A"), local.strftime("%A")))
    keys.append(("format", episode.format or "short", episode.format or "short"))
    pinned = payload.get("template")
    if isinstance(pinned, dict) and pinned.get("id"):
        keys.append(("template", str(pinned["id"]), str(pinned.get("name") or pinned.get("slug") or "Template")))
    return keys


def _aggregate(items: list[dict]) -> dict:
    views = [_num(fact["metrics"].get("views")) for fact in items]
    total_views = sum(views)

    def avg(name):
        values = [_num(fact["metrics"].get(name)) for fact in items if fact["metrics"].get(name) not in (None, "")]
        return round(sum(values) / len(values), 3) if values else None

    def total(name):
        return round(sum(_num(fact["metrics"].get(name)) for fact in items), 3)

    likes, comments, shares = total("likes"), total("comments"), total("shares")
    cost = round(sum(fact["cost"] for fact in items), 4)
    return {
        "videos": len(items),
        "views_total": total_views,
        "avg_views": round(total_views / len(items), 2) if items else 0,
        "avg_view_percentage": avg("averageViewPercentage"),
        "avg_view_duration_s": avg("averageViewDuration"),
        "watch_minutes_total": total("estimatedMinutesWatched"),
        "likes_total": likes,
        "comments_total": comments,
        "shares_total": shares,
        "subscribers_gained": total("subscribersGained"),
        "impressions_total": total("impressions"),
        "avg_ctr": avg("impressionClickThroughRate"),
        "revenue_total": total("estimatedRevenue"),
        "engagement_rate": round((likes + comments + shares) / total_views, 4) if total_views else None,
        "cost_total_usd": cost,
        "cost_per_1k_views": round(cost / total_views * 1000, 4) if total_views else None,
        "episode_ids": [str(fact["episode"].id) for fact in items][:50],
    }


def compute_rollups(db, channel: Channel) -> int:
    index = CategoryIndex.load(db, channel.id)
    groups: dict[tuple[str, str], dict] = {}
    for fact in episode_facts(db, channel.id):
        for dimension, key, name in _keys_for(fact, index):
            entry = groups.setdefault((dimension, key), {"label": name, "items": []})
            entry["items"].append(fact)
    db.execute(delete(PerformanceRollup).where(PerformanceRollup.channel_id == channel.id))
    now = utcnow()
    for (dimension, key), entry in groups.items():
        db.add(PerformanceRollup(
            channel_id=channel.id, dimension=dimension, key=key[:400], label=entry["label"][:300],
            sample_count=len(entry["items"]), metrics=_aggregate(entry["items"]), updated_at=now,
        ))
    db.commit()
    return len(groups)


def rollups(db, channel_id: uuid.UUID, dimension: str | None = None) -> list[PerformanceRollup]:
    statement = select(PerformanceRollup).where(PerformanceRollup.channel_id == channel_id)
    if dimension:
        statement = statement.where(PerformanceRollup.dimension == dimension)
    return list(db.scalars(statement.order_by(PerformanceRollup.dimension, PerformanceRollup.sample_count.desc())).all())


def rollup_map(db, channel_id: uuid.UUID, dimension: str) -> dict[str, PerformanceRollup]:
    return {row.key: row for row in rollups(db, channel_id, dimension)}


def baseline(db, channel_id: uuid.UUID) -> dict:
    row = rollup_map(db, channel_id, "channel").get("all")
    return dict(row.metrics) if row else {}


def performance_ratio(db, channel_id: uuid.UUID, *, topic: TopicIdea, index: CategoryIndex | None = None) -> dict:
    """Actual average views of the topic (or nearest category with data) relative to the channel average."""

    base = baseline(db, channel_id)
    channel_avg = _num(base.get("avg_views"))
    if not channel_avg:
        return {}
    topic_row = rollup_map(db, channel_id, "topic").get(str(topic.id))
    if topic_row and topic_row.sample_count >= min_sample():
        return {"ratio": _num(topic_row.metrics.get("avg_views")) / channel_avg, "basis": "topic", "videos": topic_row.sample_count}
    index = index or CategoryIndex.load(db, channel_id)
    categories = rollup_map(db, channel_id, "category")
    for category in reversed(index.ancestors(topic.category_id)):
        row = categories.get(str(category.id))
        if row and row.sample_count >= min_sample():
            return {"ratio": _num(row.metrics.get("avg_views")) / channel_avg, "basis": "category", "videos": row.sample_count}
    return {}


def template_performance(db, channel_id: uuid.UUID) -> dict[str, dict]:
    """Published results per template id, next to the channel average, for the templates gallery."""

    channel_avg = _num(baseline(db, channel_id).get("avg_views"))
    out = {}
    for key, row in rollup_map(db, channel_id, "template").items():
        metrics = row.metrics or {}
        avg_views = _num(metrics.get("avg_views"))
        out[key] = {
            "videos": row.sample_count,
            "avg_views": avg_views,
            "views_total": _num(metrics.get("views_total")),
            "avg_view_percentage": metrics.get("avg_view_percentage"),
            "vs_channel": round(avg_views / channel_avg, 2) if channel_avg else None,
            "trusted": row.sample_count >= min_sample(),
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }
    return out


def rollup_out(row: PerformanceRollup) -> dict:
    metrics = dict(row.metrics or {})
    metrics.pop("episode_ids", None)
    return {
        "dimension": row.dimension,
        "dimension_label": DIMENSION_LABELS.get(row.dimension, row.dimension),
        "key": row.key,
        "label": row.label,
        "videos": row.sample_count,
        "metrics": metrics,
        "basis": "actual",
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }
