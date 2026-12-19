"""Weekly growth report: where the channel stands, how the last 7 days went, and progress on the plan.

The channel's YouTube totals are saved once a day (`snapshot_channel`, from the hourly status task).
`growth_report` only reads stored data, so opening the page costs no API quota.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import select

from app.core.time import IST, as_utc, iso, utcnow
from app.models import Channel, ChannelStatsDaily, Episode, Script, Series, TopicIdea, VideoAnalytics
from app.modules.content_config.service import channel_automation

LIVE = "live"
ON_YOUTUBE = ("public", "unlisted", "scheduled", "uploaded_private")
# First Partner Program tier (fan funding) and full ad revenue, by subscribers and 90-day Shorts views.
MILESTONES = (
    {"name": "Fan funding tier", "subscribers": 500, "shorts_views_90d": 3_000_000},
    {"name": "Ad revenue", "subscribers": 1000, "shorts_views_90d": 10_000_000},
)


def _today(now: datetime | None = None) -> date:
    return as_utc(now or utcnow()).astimezone(IST).date()


def snapshot_channel(db, channel: Channel, stats_client=None, now: datetime | None = None) -> ChannelStatsDaily:
    """Save today's subscribers, views and videos (one row per IST day, refreshed on each call)."""

    if stats_client is None:
        from app.integrations.youtube_analytics import YouTubeStatsClient
        from app.modules.publishing.oauth import load_credentials

        stats_client = YouTubeStatsClient(load_credentials(db, channel.id))
    totals = stats_client.channel_totals()
    from app.modules.costs.service import record_usage

    record_usage(db, channel_id=channel.id, provider="youtube", operation="channels.list", units=1, estimated_cost_usd=0)
    day = _today(now)
    row = db.scalars(select(ChannelStatsDaily).where(
        ChannelStatsDaily.channel_id == channel.id, ChannelStatsDaily.day == day,
    )).first()
    if row is None:
        row = ChannelStatsDaily(channel_id=channel.id, day=day)
        db.add(row)
    row.subscribers = int(totals.get("subscribers") or 0)
    row.views = int(totals.get("views") or 0)
    row.videos = int(totals.get("videos") or 0)
    row.captured_at = now or utcnow()
    db.commit()
    return row


def _snapshot_on_or_before(rows: list[ChannelStatsDaily], day: date) -> ChannelStatsDaily | None:
    earlier = [row for row in rows if row.day <= day]
    return earlier[-1] if earlier else None


def _change(rows: list[ChannelStatsDaily], days: int, today: date) -> dict | None:
    """Change over the last `days` days, or since the first snapshot when there is less history."""

    if not rows:
        return None
    latest = rows[-1]
    base = _snapshot_on_or_before(rows, today - timedelta(days=days)) or rows[0]
    return {
        "since": base.day.isoformat(),
        "full_period": base.day <= today - timedelta(days=days),
        "subscribers": latest.subscribers - base.subscribers,
        "views": latest.views - base.views,
    }


def _live_views(db, episode_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict]:
    if not episode_ids:
        return {}
    rows = db.scalars(select(VideoAnalytics).where(
        VideoAnalytics.episode_id.in_(episode_ids), VideoAnalytics.window == LIVE,
    )).all()
    return {row.episode_id: row.metrics or {} for row in rows}


def _series_names(db, channel_id) -> dict[str, str]:
    return {str(row.id): row.name for row in db.scalars(select(Series).where(Series.channel_id == channel_id))}


def growth_report(db, channel: Channel, now: datetime | None = None) -> dict:
    moment = as_utc(now or utcnow())
    today = _today(moment)
    settings = channel_automation(channel)
    snapshots = list(db.scalars(select(ChannelStatsDaily).where(
        ChannelStatsDaily.channel_id == channel.id,
    ).order_by(ChannelStatsDaily.day)).all())
    latest = snapshots[-1] if snapshots else None
    week = _change(snapshots, 7, today)
    prev_week = None
    if len(snapshots) >= 2:
        week_start = _snapshot_on_or_before(snapshots, today - timedelta(days=7))
        prev_start = _snapshot_on_or_before(snapshots, today - timedelta(days=14))
        if week_start and prev_start and week_start.day > prev_start.day:
            prev_week = {"subscribers": week_start.subscribers - prev_start.subscribers,
                         "views": week_start.views - prev_start.views}

    episodes = list(db.scalars(select(Episode).where(
        Episode.channel_id == channel.id, Episode.youtube_video_id.is_not(None), Episode.state.in_(ON_YOUTUBE),
    )).all())
    live = _live_views(db, [e.id for e in episodes])
    titles = {s.id: s.title for s in db.scalars(select(Script).where(Script.id.in_([e.script_id for e in episodes])))} \
        if episodes else {}
    topics = {t.id: t for t in db.scalars(select(TopicIdea).where(TopicIdea.id.in_([e.topic_id for e in episodes])))} \
        if episodes else {}
    names = _series_names(db, channel.id)

    def video(e: Episode) -> dict:
        metrics = live.get(e.id, {})
        return {"episode_id": str(e.id), "title": titles.get(e.script_id), "youtube_video_id": e.youtube_video_id,
                "published_at": iso(e.published_at), "state": e.state,
                "views": int(metrics.get("views") or 0), "likes": int(metrics.get("likes") or 0)}

    out_now = [e for e in episodes if e.published_at and as_utc(e.published_at) <= moment]
    week_videos = [video(e) for e in out_now if as_utc(e.published_at) >= moment - timedelta(days=7)]
    week_videos.sort(key=lambda row: row["views"], reverse=True)
    upcoming = sorted((video(e) for e in episodes if e.published_at and as_utc(e.published_at) > moment),
                      key=lambda row: row["published_at"] or "")

    by_series: dict[str, list[int]] = {}
    for e in out_now:
        if as_utc(e.published_at) < moment - timedelta(days=30):
            continue
        topic = topics.get(e.topic_id)
        name = names.get(str(topic.series_id), "Other") if topic and topic.series_id else "Other"
        by_series.setdefault(name, []).append(int(live.get(e.id, {}).get("views") or 0))
    series_rows = sorted(
        ({"series": name, "videos": len(views), "average_views": round(sum(views) / len(views)),
          "total_views": sum(views)} for name, views in by_series.items()),
        key=lambda row: row["average_views"], reverse=True,
    )

    plan = None
    if settings.plan_start:
        start = date.fromisoformat(settings.plan_start)
        start_utc = datetime(start.year, start.month, start.day, tzinfo=IST)
        in_plan = [e for e in out_now if as_utc(e.published_at) >= start_utc and (
            not settings.plan_series_id
            or str(getattr(topics.get(e.topic_id), "series_id", "") or "") == settings.plan_series_id)]
        best = max((int(live.get(e.id, {}).get("views") or 0) for e in in_plan), default=0)
        plan = {
            "start": settings.plan_start,
            "day": (today - start).days + 1,
            "series": names.get(settings.plan_series_id or "", None),
            "episodes": {"done": len(in_plan), "target": settings.plan_episode_target,
                         "booked": len([row for row in upcoming])},
            "subscribers": {"now": latest.subscribers if latest else None, "target": settings.plan_subscriber_target},
            "best_video_views": {"now": best, "target": settings.plan_hit_views},
        }

    views_90 = _change(snapshots, 90, today)
    subs_week = week["subscribers"] if week else None
    views_week = week["views"] if week else None
    return {
        "as_of": iso(latest.captured_at) if latest else None,
        "totals": {"subscribers": latest.subscribers, "views": latest.views, "videos": latest.videos} if latest else None,
        "week": week,
        "previous_week": prev_week,
        "subscribers_per_1000_views": round(subs_week / views_week * 1000, 2) if subs_week is not None and views_week else None,
        "week_videos": week_videos,
        "upcoming": upcoming,
        "by_series": series_rows,
        "plan": plan,
        "milestones": [
            {**m, "subscribers_now": latest.subscribers if latest else None,
             "views_90d_now": views_90["views"] if views_90 else None,
             "views_90d_since": views_90["since"] if views_90 else None}
            for m in MILESTONES
        ],
    }
