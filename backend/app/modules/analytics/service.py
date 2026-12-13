import logging
import uuid
from datetime import timedelta

from sqlalchemy import select

from app.core.errors import AppError
from app.core.time import WINDOW_DELTAS, as_utc, utcnow
from app.integrations.youtube_analytics import YouTubeAnalyticsClient
from app.models import AIRecommendation, Episode, Script, VideoAnalytics
from app.modules.analytics.recommendations import Performance, build_recommendations
from app.modules.channels.service import current_channel
from app.modules.costs.service import record_usage
from app.modules.publishing.oauth import load_credentials
from app.realtime import EventType, build_event, publish_event

logger = logging.getLogger(__name__)


# YouTube Analytics data lags by ~2 days. Windows are stored once, so collecting a window before its
# data has settled would freeze zeros forever.
ANALYTICS_LAG = timedelta(hours=48)


def due_windows(published_at, existing: set[str], now) -> list[str]:
    published = as_utc(published_at)
    moment = as_utc(now)
    due = []
    for name, delta in WINDOW_DELTAS.items():
        if name in existing:
            continue
        if moment >= published + delta + ANALYTICS_LAG:
            due.append(name)
    return due


def window_dates(published_at, window: str, now):
    published = as_utc(published_at)
    moment = as_utc(now)
    delta = WINDOW_DELTAS[window]
    start = published.date()
    end = min(moment.date(), (published + delta).date())
    if end < start:
        end = start
    return start, end


def collect_channel_analytics(db, client=None, now=None) -> dict:
    channel = current_channel(db)
    moment = now or utcnow()
    episodes = list(
        db.scalars(
            select(Episode).where(
                Episode.channel_id == channel.id,
                Episode.youtube_video_id.is_not(None),
                Episode.published_at.is_not(None),
                Episode.state.in_(("uploaded_private", "unlisted", "scheduled", "public")),
            )
        ).all()
    )
    if client is None:
        if not episodes:
            return {"snapshots_added": 0, "recommendations": []}
        client = YouTubeAnalyticsClient(load_credentials(db, channel.id))
    added = 0
    failed = 0
    for episode in episodes:
        existing = {
            row.window
            for row in db.scalars(
                select(VideoAnalytics).where(VideoAnalytics.episode_id == episode.id)
            ).all()
        }
        for window in due_windows(episode.published_at, existing, moment):
            start, end = window_dates(episode.published_at, window, moment)
            try:
                metrics = client.fetch(episode.youtube_video_id, start, end)
            except AppError:
                raise  # sign-in or configuration problem: every other video would fail the same way
            except Exception:
                # One deleted or private video must not stop collection for the rest.
                logger.exception("Analytics fetch failed for %s (%s)", episode.youtube_video_id, window)
                failed += 1
                continue
            record_usage(
                db,
                channel_id=channel.id,
                episode_id=episode.id,
                provider="youtube",
                operation=f"analytics.{window}",
                units=1,
                estimated_cost_usd=0,
            )
            db.add(
                VideoAnalytics(
                    episode_id=episode.id,
                    channel_id=channel.id,
                    youtube_video_id=episode.youtube_video_id,
                    window=window,
                    start_date=start,
                    end_date=end,
                    captured_at=moment,
                    metrics=_plain(metrics),
                )
            )
            added += 1
    db.flush()
    created = _store_recommendations(db, channel.id)
    db.commit()
    from app.modules.analytics.rollups import compute_rollups

    compute_rollups(db, channel)
    publish_event(
        build_event(
            EventType.ANALYTICS_COLLECTED,
            channel_id=channel.id,
            entity_type="analytics",
            entity_id=channel.id,
            payload={"snapshots_added": added, "recommendations": len(created), "failed": failed},
        )
    )
    return {"snapshots_added": added, "recommendations": created, "failed": failed}


def _store_recommendations(db, channel_id) -> list[dict]:
    rows = list(
        db.scalars(select(VideoAnalytics).where(VideoAnalytics.channel_id == channel_id)).all()
    )
    if not rows:
        return []
    episode_ids = {row.episode_id for row in rows}
    episodes = {
        episode.id: episode
        for episode in db.scalars(select(Episode).where(Episode.id.in_(episode_ids))).all()
    }
    script_ids = [episode.script_id for episode in episodes.values()]
    scripts = {
        script.id: script
        for script in db.scalars(select(Script).where(Script.id.in_(script_ids))).all()
    }
    perfs = []
    for row in rows:
        episode = episodes.get(row.episode_id)
        if episode is None:
            continue
        script = scripts.get(episode.script_id)
        payload = script.payload if script else {}
        metrics = row.metrics or {}
        perfs.append(
            Performance(
                episode_id=str(episode.id),
                title=(script.title if script else payload.get("title") or ""),
                series=payload.get("series") or "",
                format=episode.format or payload.get("format") or "short",
                hook=payload.get("hook") or "",
                character=payload.get("character"),
                views=int(metrics.get("views") or 0),
                average_view_percentage=_float_or_none(metrics.get("averageViewPercentage")),
                window=row.window,
            )
        )
    created = []
    for item in build_recommendations(perfs):
        source_id = uuid.UUID(item["source_episode_id"]) if item.get("source_episode_id") else None
        latest = db.scalars(
            select(AIRecommendation)
            .where(
                AIRecommendation.channel_id == channel_id,
                AIRecommendation.kind == item["kind"],
            )
            .order_by(AIRecommendation.created_at.desc())
        ).first()
        if latest and latest.summary == item["summary"] and latest.payload == item["payload"]:
            continue
        row = AIRecommendation(
            channel_id=channel_id,
            source_episode_id=source_id,
            kind=item["kind"],
            summary=item["summary"],
            payload=item["payload"],
        )
        db.add(row)
        created.append(item)
    return created


def _plain(metrics: dict) -> dict:
    plain = {}
    for key, value in metrics.items():
        if isinstance(value, (str, int, float, list, dict)) or value is None:
            plain[key] = value
        else:
            plain[key] = str(value)
    return plain


def _float_or_none(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def assert_connected_for_manual_collect(db) -> None:
    channel = current_channel(db)
    try:
        load_credentials(db, channel.id)
    except AppError:
        raise
    except Exception as exc:
        raise AppError(f"YouTube analytics is not available: {exc}", 400) from exc
