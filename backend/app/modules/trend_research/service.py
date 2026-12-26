import json
import logging
import uuid
from datetime import timedelta

from sqlalchemy import select

from app.core.tenant import ai_settings, bind_channel_id
from app.core.db import get_session, init_engine
from app.core.time import utcnow
from app.api.serialize import snapshot_out
from app.realtime import EventType, build_event, publish_event
from app.integrations.llm import extract_json, llm_cost, maybe_llm
from app.integrations.rss_news import RssNewsCollector
from app.integrations.youtube_data import YouTubeSearchCollector
from app.models import AIRecommendation, Channel, Script, TopicIdea, TopicScore, TrendItem, TrendSnapshot, TrendSource
from app.modules.channels.defaults import DEFAULT_SERIES
from app.modules.channels.service import channel_sources, current_channel
from app.modules.costs.service import record_usage
from app.modules.topic_scoring.cluster import cluster_items
from app.modules.topic_scoring.scoring import channel_baselines, score_clusters
from app.modules.trend_research.fixtures import FixtureCollector
from app.modules.trend_research.types import RawTrend
from app.textutil import jaccard, tokenize

logger = logging.getLogger(__name__)

ANGLE_SYSTEM = (
    "You assign original YouTube Short angles for a curiosity channel. "
    "Return a JSON array only. Each item has key, angle, series, originality, feasibility. "
    "series is one of what_if, science_facts, ai_comedy, mystery, puzzles, future, gaming. "
    "originality is 0-15 and feasibility is 0-15. "
    "The angle must be a new scenario, not a retelling of the source video. "
    "Never use copyrighted characters or game names."
)


def research_keywords(db, channel: Channel) -> list[str]:
    learned: list[str] = []
    recommendation = db.scalars(
        select(AIRecommendation)
        .where(
            AIRecommendation.channel_id == channel.id,
            AIRecommendation.kind == "topic_seed",
        )
        .order_by(AIRecommendation.created_at.desc())
    ).first()
    if recommendation:
        for keyword in recommendation.payload.get("keywords", []):
            cleaned = str(keyword).strip()
            if cleaned and cleaned not in learned:
                learned.append(cleaned)
    keywords = list(learned)
    for keyword in channel.seed_keywords or []:
        cleaned = str(keyword).strip()
        if cleaned and cleaned not in keywords:
            keywords.append(cleaned)
    return keywords[:12]


def build_collectors(db, channel: Channel, on_usage=None):
    settings = ai_settings()
    warnings: list[str] = []
    if settings.research_fixtures:
        return [FixtureCollector()], warnings
    enabled = {source.kind: source.enabled for source in channel_sources(db, channel)}
    collectors = []
    if enabled.get("youtube_search", True):
        if settings.youtube_api_key:
            collectors.append(
                YouTubeSearchCollector(api_key=settings.youtube_api_key, on_usage=on_usage)
            )
        else:
            warnings.append("YouTube search skipped: YOUTUBE_API_KEY is not set")
    if enabled.get("rss", True):
        collectors.append(RssNewsCollector(on_usage=on_usage))
    if not collectors and not warnings:
        warnings.append("No research sources are enabled")
    return collectors, warnings


def open_snapshot(db, channel_id: uuid.UUID) -> TrendSnapshot:
    snapshot = TrendSnapshot(
        channel_id=channel_id,
        status="running",
        started_at=utcnow(),
        warnings=[],
        item_count=0,
        topic_count=0,
    )
    db.add(snapshot)
    db.commit()
    db.refresh(snapshot)
    publish_event(
        build_event(
            EventType.RESEARCH_STARTED,
            channel_id=snapshot.channel_id,
            entity_type="snapshot",
            entity_id=snapshot.id,
            payload=snapshot_out(snapshot) or {},
        )
    )
    return snapshot


def start_research(db, background) -> TrendSnapshot:
    channel = current_channel(db)
    cutoff = utcnow() - timedelta(minutes=30)
    existing = db.scalars(
        select(TrendSnapshot)
        .where(
            TrendSnapshot.channel_id == channel.id,
            TrendSnapshot.status == "running",
            TrendSnapshot.started_at >= cutoff,
        )
        .order_by(TrendSnapshot.started_at.desc())
    ).first()
    if existing:
        return existing
    snapshot = open_snapshot(db, channel.id)
    snapshot_id = str(snapshot.id)
    from app.modules.work.queue import submit

    def celery() -> None:
        from app.workers.tasks import research_snapshot

        research_snapshot.delay(snapshot_id)

    submit(db, "research", snapshot_id, background=background, celery=celery)
    return snapshot


def execute_snapshot(snapshot_id: str, collectors=None, llm="auto") -> None:
    init_engine()
    db = get_session()
    try:
        run_snapshot(db, uuid.UUID(snapshot_id), collectors=collectors, llm=llm)
    except Exception:
        logger.exception("research snapshot failed")
    finally:
        db.close()


def run_snapshot(db, snapshot_id: uuid.UUID, collectors=None, llm="auto") -> TrendSnapshot:
    snapshot = db.get(TrendSnapshot, snapshot_id)
    if snapshot is None:
        raise ValueError("Research run not found")
    bind_channel_id(db, snapshot.channel_id)
    try:
        _run(db, snapshot, collectors=collectors, llm=llm)
        db.commit()
    except Exception as exc:
        db.rollback()
        snapshot = db.get(TrendSnapshot, snapshot_id)
        if snapshot is not None:
            snapshot.status = "failed"
            snapshot.error = str(exc)
            snapshot.finished_at = utcnow()
            db.commit()
            db.refresh(snapshot)
            publish_event(
                build_event(
                    EventType.RESEARCH_FAILED,
                    channel_id=snapshot.channel_id,
                    entity_type="snapshot",
                    entity_id=snapshot.id,
                    payload=snapshot_out(snapshot) or {},
                )
            )
        raise
    db.refresh(snapshot)
    event_type = EventType.RESEARCH_COMPLETED if snapshot.status == "completed" else EventType.RESEARCH_FAILED
    publish_event(
        build_event(
            event_type,
            channel_id=snapshot.channel_id,
            entity_type="snapshot",
            entity_id=snapshot.id,
            payload=snapshot_out(snapshot) or {},
        )
    )
    return snapshot


def _run(db, snapshot: TrendSnapshot, collectors=None, llm="auto") -> None:
    channel = db.get(Channel, snapshot.channel_id)
    warnings: list[str] = []

    def on_usage(**kwargs):
        record_usage(db, channel_id=channel.id, **kwargs)

    if collectors is None:
        collectors, warnings = build_collectors(db, channel, on_usage=on_usage)
    keywords = research_keywords(db, channel)
    items: list[RawTrend] = []
    for collector in collectors:
        try:
            items.extend(collector.collect(keywords))
        except Exception as exc:
            warnings.append(f"{getattr(collector, 'name', 'source')}: {exc}")
        finally:
            close = getattr(collector, "close", None)
            if close:
                close()
    items = _dedupe(items)
    now = utcnow()
    for item in items:
        item.views_per_hour = _views_per_hour(item, now)
        db.add(
            TrendItem(
                snapshot_id=snapshot.id,
                channel_id=channel.id,
                source_kind=item.source_kind,
                external_id=item.external_id[:300],
                title=item.title,
                channel_name=(item.channel_name or "")[:200],
                url=item.url,
                published_at=item.published_at,
                view_count=item.view_count,
                like_count=item.like_count,
                comment_count=item.comment_count,
                duration_seconds=item.duration_seconds,
                keyword=(item.keyword or "")[:200],
                views_per_hour=item.views_per_hour,
                raw=item.raw or {},
            )
        )
    if not items:
        snapshot.status = "failed"
        snapshot.error = "; ".join(warnings) or "No trend items collected"
        snapshot.warnings = warnings
        snapshot.finished_at = utcnow()
        snapshot.item_count = 0
        snapshot.topic_count = 0
        return

    clusters = cluster_items(items)
    baselines = channel_baselines(items)
    prior_keys = _scripted_keys(db, channel.id)
    recent_titles = _recent_titles(db, channel.id)
    preliminary = score_clusters(
        clusters,
        now=now,
        baselines=baselines,
        prior_scripted_keys=prior_keys,
        recent_titles=recent_titles,
    )
    top = [cluster for cluster, _score in preliminary[:12]]
    adjustments = {}
    model = maybe_llm("trend.angles") if llm == "auto" else llm
    if model is not None and top:
        adjustments = _angle_adjustments(db, channel.id, model, top, warnings)
        close = getattr(model, "close", None)
        if close:
            close()
    final_scores = score_clusters(
        clusters,
        now=now,
        baselines=baselines,
        prior_scripted_keys=prior_keys,
        recent_titles=recent_titles,
        adjustments=adjustments,
    )
    from app.modules.categories.service import CategoryIndex

    index = CategoryIndex.load(db, channel.id)
    for cluster, score in final_scores:
        topic = _upsert_topic(db, channel.id, snapshot.id, cluster, score, adjustments.get(cluster.key))
        if topic.category_id is None:
            category = index.match(topic.title, topic.series)
            topic.category_id = category.id if category else None
    snapshot.status = "completed"
    snapshot.warnings = warnings
    snapshot.error = None
    snapshot.item_count = len(items)
    snapshot.topic_count = len(final_scores)
    snapshot.finished_at = utcnow()


def _angle_adjustments(db, channel_id, model, clusters, warnings: list[str]) -> dict:
    preview = [
        {
            "key": cluster.key,
            "title": cluster.representative.title,
            "series": classify_series(cluster.representative.title),
        }
        for cluster in clusters
    ]
    try:
        result = model.complete(ANGLE_SYSTEM, json.dumps(preview))
    except Exception as exc:
        warnings.append(f"Angle model failed: {exc}")
        return {}
    record_usage(
        db,
        channel_id=channel_id,
        provider=getattr(result, "provider", "openai"),
        operation="angles",
        units=result.input_tokens + result.output_tokens,
        estimated_cost_usd=llm_cost(result.input_tokens, result.output_tokens, getattr(result, "provider", None), result.model),
        detail={"model": result.model},
    )
    try:
        parsed = extract_json(result.text)
    except Exception:
        warnings.append("Angle model returned unreadable JSON. Heuristic angles were kept.")
        return {}
    if isinstance(parsed, dict):
        parsed = [parsed]
    adjustments = {}
    for row in parsed:
        if isinstance(row, dict) and row.get("key"):
            adjustments[str(row["key"])] = row
    return adjustments


def _upsert_topic(db, channel_id, snapshot_id, cluster, score, adjustment) -> TopicIdea:
    representative = cluster.representative
    series = classify_series(representative.title)
    angle = heuristic_angle(representative.title, series)
    if adjustment:
        if adjustment.get("angle"):
            angle = str(adjustment["angle"])[:1000]
        allowed = set(DEFAULT_SERIES) | {"strange_facts", "funny_situations"}
        if adjustment.get("series") in allowed:
            series = adjustment["series"]
    topic = _match_topic(db, channel_id, cluster.key, representative.title)
    sources = [
        {
            "title": item.title,
            "url": item.url,
            "source_kind": item.source_kind,
            "channel_name": item.channel_name,
            "views": item.view_count,
            "views_per_hour": round(item.views_per_hour, 2) if item.views_per_hour else None,
            "keyword": item.keyword,
        }
        for item in cluster.items
    ]
    if topic is None:
        topic = TopicIdea(
            channel_id=channel_id,
            snapshot_id=snapshot_id,
            cluster_key=cluster.key[:300],
            title=representative.title,
            angle=angle,
            series=series,
            format_hint=_format_hint(cluster),
            status="new",
            source_urls=sources,
            latest_score=score.total,
            latest_breakdown=score.as_dict(),
            first_seen_at=utcnow(),
            last_seen_at=utcnow(),
        )
        db.add(topic)
        db.flush()
    else:
        topic.snapshot_id = snapshot_id
        topic.last_seen_at = utcnow()
        topic.source_urls = sources
        topic.latest_score = score.total
        topic.latest_breakdown = score.as_dict()
        if topic.status == "new" and not topic.cluster_key.startswith("manual-"):
            topic.angle = angle
            topic.series = series
            topic.format_hint = _format_hint(cluster)
    db.add(
        TopicScore(
            topic_id=topic.id,
            snapshot_id=snapshot_id,
            momentum=score.momentum,
            audience_interest=score.audience_interest,
            competition=score.competition,
            originality=score.originality,
            feasibility=score.feasibility,
            total=score.total,
            breakdown=score.as_dict(),
        )
    )
    return topic


def _match_topic(db, channel_id, key: str, title: str) -> TopicIdea | None:
    exact = db.scalars(
        select(TopicIdea).where(
            TopicIdea.channel_id == channel_id,
            TopicIdea.cluster_key == key,
        )
    ).first()
    if exact:
        return exact
    incoming = tokenize(title)
    best = None
    best_score = 0.0
    topics = db.scalars(select(TopicIdea).where(TopicIdea.channel_id == channel_id)).all()
    for topic in topics:
        score = max(
            jaccard(incoming, tokenize(topic.title)),
            jaccard(set(key.split()), set((topic.cluster_key or "").split())),
        )
        if score > best_score:
            best = topic
            best_score = score
    if best is not None and best_score >= 0.5:
        return best
    return None


def classify_series(title: str) -> str:
    text = title.lower()
    if "what if" in text:
        return "what_if"
    if any(word in text for word in ("minecraft", "gamer", "gaming", "noob", "npc", "boss fight")):
        return "gaming"
    if any(word in text for word in ("puzzle", "spot the", "odd one", "emoji")):
        return "puzzles"
    if any(word in text for word in ("mystery", "mysterious", "secret", "disappear")):
        return "mystery"
    if any(word in text for word in ("future", "year 3000", "in 2100", "in 100 years", "in 2200")):
        return "future"
    if any(word in text for word in ("fact", "facts", "science", "ocean", "space", "body", "black hole", "brain")):
        return "science_facts"
    if any(word in text for word in ("funny", "funniest", "comedy", "robot", "monkey", "cat", "dog")):
        return "ai_comedy"
    if "happens if" in text:
        return "what_if"
    return "what_if"


def heuristic_angle(title: str, series: str) -> str:
    label = series.replace("_", " ")
    return (
        f"An original {label} short that uses \"{title}\" as the question, "
        "then shows one concrete consequence and a twist. "
        "Do not retell any specific existing video."
    )


def _format_hint(cluster) -> str:
    duration = cluster.median_duration
    if duration and duration >= 180:
        return "long"
    return "short"


def _views_per_hour(item: RawTrend, now) -> float | None:
    if item.view_count is None or item.published_at is None:
        return None
    from app.core.time import as_utc

    published = as_utc(item.published_at)
    hours = max((as_utc(now) - published).total_seconds() / 3600, 0.25)
    return item.view_count / hours


def _dedupe(items: list[RawTrend]) -> list[RawTrend]:
    seen = {}
    for item in items:
        key = item.external_id or item.url
        if key not in seen:
            seen[key] = item
    return list(seen.values())


def _scripted_keys(db, channel_id) -> set[str]:
    rows = db.execute(
        select(TopicIdea.cluster_key)
        .join(Script, Script.topic_id == TopicIdea.id)
        .where(
            TopicIdea.channel_id == channel_id,
            Script.status.in_(("draft", "approved")),
        )
    ).all()
    return {row[0] for row in rows}


def _recent_titles(db, channel_id) -> list[str]:
    rows = db.scalars(
        select(Script.title)
        .where(Script.channel_id == channel_id, Script.status.in_(("draft", "approved")))
        .order_by(Script.created_at.desc())
        .limit(30)
    ).all()
    return [title for title in rows if title]


def list_sources(db, channel_id):
    return list(db.scalars(select(TrendSource).where(TrendSource.channel_id == channel_id)).all())
