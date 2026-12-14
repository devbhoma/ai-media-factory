"""Actionable recommendations from actual performance, kept separate from AI predictions."""

from sqlalchemy import select

from app.core.time import iso, utcnow
from app.models import Channel, Story
from app.modules.analytics.dropoff import channel_drop_off, insight as drop_off_insight
from app.modules.analytics.rollups import _num, min_sample, baseline, rollup_out, rollups
from app.modules.content_config.options import PRODUCTION_STYLES, STORYTELLING_STYLES

STYLE_DIMENSIONS = (
    "production_style", "video_type", "visual_style", "storytelling", "character_type",
    "duration_bucket", "hook_type", "publish_hour", "format",
)
STRONG = 1.3
WEAK = 0.6


def _confidence(videos: int) -> str:
    return "high" if videos >= 8 else "medium" if videos >= 4 else "low"


def _insight(kind, row, ratio, summary, action, base_avg) -> dict:
    metrics = row.metrics or {}
    return {
        "id": f"{kind}:{row.dimension}:{row.key}",
        "kind": kind,
        "dimension": row.dimension,
        "key": row.key,
        "label": row.label,
        "summary": summary,
        "action": action,
        "basis": "actual",
        "confidence": _confidence(row.sample_count),
        "evidence": {
            "videos": row.sample_count,
            "avg_views": metrics.get("avg_views"),
            "channel_avg_views": base_avg,
            "ratio": round(ratio, 2),
            "avg_view_percentage": metrics.get("avg_view_percentage"),
            "engagement_rate": metrics.get("engagement_rate"),
            "cost_per_1k_views": metrics.get("cost_per_1k_views"),
        },
    }


def build_insights(db, channel: Channel) -> dict:
    base = baseline(db, channel.id)
    base_avg = _num(base.get("avg_views"))
    all_rows = rollups(db, channel.id)
    insights: list[dict] = []
    if base_avg:
        for row in all_rows:
            if row.sample_count < min_sample() or row.dimension in ("channel", "story"):
                continue
            ratio = _num(row.metrics.get("avg_views")) / base_avg
            if row.dimension == "category":
                if ratio >= STRONG:
                    insights.append(_insight("boost_category", row, ratio,
                        f"{row.label} averages {ratio:.1f}x the channel's views.",
                        "Give this category more topics and automation slots.", base_avg))
                elif ratio <= WEAK and row.sample_count >= 3:
                    insights.append(_insight("deprioritize_category", row, ratio,
                        f"{row.label} averages {ratio:.1f}x the channel's views.",
                        "Reduce automation here or try a different production style.", base_avg))
            elif row.dimension == "topic":
                if ratio >= 1.2:
                    insights.append(_insight("more_stories", row, ratio,
                        f"\"{row.label}\" beats the channel average ({ratio:.1f}x).",
                        "Generate more stories under this topic.", base_avg))
                elif ratio <= 0.5 and row.sample_count >= 3:
                    insights.append(_insight("pause_topic", row, ratio,
                        f"\"{row.label}\" trails the channel average ({ratio:.1f}x) after {row.sample_count} videos.",
                        "Pause automation for this topic or rework its angle.", base_avg))
        for dimension in STYLE_DIMENSIONS:
            rows = [row for row in all_rows if row.dimension == dimension and row.sample_count >= min_sample()]
            if len(rows) < 2:
                continue
            best = max(rows, key=lambda row: (_num(row.metrics.get("avg_views")), _num(row.metrics.get("avg_view_percentage"))))
            ratio = _num(best.metrics.get("avg_views")) / base_avg
            if ratio >= 1.15:
                insights.append(_insight("best_" + dimension, best, ratio,
                    f"{best.label} is the strongest {rollup_out(best)['dimension_label'].lower()} ({ratio:.1f}x views).",
                    "Prefer it in content profiles where it fits the topic.", base_avg))
            retention = [row for row in rows if row.metrics.get("avg_view_percentage") is not None]
            if len(retention) >= 2:
                top = max(retention, key=lambda row: _num(row.metrics.get("avg_view_percentage")))
                low = min(retention, key=lambda row: _num(row.metrics.get("avg_view_percentage")))
                gap = _num(top.metrics.get("avg_view_percentage")) - _num(low.metrics.get("avg_view_percentage"))
                if gap >= 10 and top.key != best.key:
                    insights.append(_insight("retention_" + dimension, top, _num(top.metrics.get("avg_views")) / base_avg,
                        f"{top.label} keeps viewers longest ({_num(top.metrics.get('avg_view_percentage')):.0f}% viewed vs "
                        f"{_num(low.metrics.get('avg_view_percentage')):.0f}%).",
                        "Use it when retention matters more than reach.", base_avg))
    insights.sort(key=lambda item: ({"high": 0, "medium": 1, "low": 2}[item["confidence"]], -item["evidence"]["ratio"]))
    drop = channel_drop_off(db, channel.id)
    if drop:
        insights.insert(0, drop_off_insight(drop))  # the most direct lever on retention: lead with it
    return {
        "generated_at": iso(utcnow()),
        "baseline": {key: base.get(key) for key in ("videos", "avg_views", "avg_view_percentage", "avg_ctr", "cost_per_1k_views")},
        "insights": insights + _experiments(all_rows),
        "calibration": _calibration(db, channel, all_rows, base_avg),
    }


def _experiments(all_rows) -> list[dict]:
    """Untested combinations worth trying. These are exploration ideas, not evidence."""

    tried_styles = {row.key for row in all_rows if row.dimension == "production_style"}
    tried_story = {row.key for row in all_rows if row.dimension == "storytelling"}
    ideas = []
    for option in PRODUCTION_STYLES:
        if option["id"] not in tried_styles and option["id"] != "auto":
            ideas.append(option)
    for option in STORYTELLING_STYLES:
        if option["id"] not in tried_story:
            ideas.append(option)
    return [
        {
            "id": f"experiment:{item['id']}",
            "kind": "experiment",
            "dimension": "production_style" if item in PRODUCTION_STYLES else "storytelling",
            "key": item["id"],
            "label": item["label"],
            "summary": f"No published videos use {item['label'].lower()} yet.",
            "action": "Test it on one evergreen topic before scaling.",
            "basis": "exploration",
            "confidence": "none",
            "evidence": {},
        }
        for item in ideas[:3]
    ]


def _calibration(db, channel: Channel, all_rows, base_avg: float) -> dict:
    """How well story predictions matched reality, so predictions are never mistaken for results."""

    story_rows = {row.key: row for row in all_rows if row.dimension == "story"}
    if not story_rows or not base_avg:
        return {"stories_with_actuals": 0}
    stories = db.scalars(select(Story).where(Story.channel_id == channel.id, Story.source == "ai")).all()
    pairs = []
    for story in stories:
        row = story_rows.get(str(story.id))
        if row is not None:
            pairs.append((story.predicted_engagement or 0, _num(row.metrics.get("avg_views")) / base_avg))
    high = [ratio for predicted, ratio in pairs if predicted >= 70]
    return {
        "stories_with_actuals": len(pairs),
        "high_prediction_count": len(high),
        "high_prediction_hit_rate": round(sum(1 for ratio in high if ratio >= 1) / len(high), 2) if high else None,
        "note": "Hit rate is the share of stories predicted at 70+ that beat the channel's average views.",
    }


def performance_notes(db, channel: Channel, limit: int = 4) -> list[str]:
    """Short, evidence-backed patterns handed to the writing model."""

    notes = []
    for item in build_insights(db, channel)["insights"]:
        if item["basis"] != "actual" or item["kind"] in ("pause_topic", "deprioritize_category"):
            continue
        text = f"{item['summary']} {item['action']}" if item["kind"] == "drop_off" else item["summary"]
        notes.append(f"{text} ({item['evidence']['videos']} videos)")
        if len(notes) >= limit:
            break
    return notes
