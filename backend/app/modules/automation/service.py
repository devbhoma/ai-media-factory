"""Daily content automation: pick topics, generate and rank stories, optionally script and produce them.

Each decision is recorded with its reason so the run can be audited from the UI.
"""

import logging
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.tenant import bind_channel_id
from app.core.errors import AppError
from app.core.time import IST, iso, ist_day_start, utcnow
from app.models import AutomationRun, Channel, Script, Story, TopicIdea
from app.modules.analytics.rollups import compute_rollups, performance_ratio
from app.modules.categories.service import CategoryIndex
from app.modules.content_config.service import channel_automation, topic_automation
from app.modules.stories.service import (
    blocking_flags,
    change_status,
    days_since,
    generate_for_topic,
    month_spend,
    pending_story_count,
    stories_today,
)
from app.realtime import EventType, build_event, publish_event

logger = logging.getLogger(__name__)


def run_out(run: AutomationRun) -> dict:
    return {
        "id": str(run.id),
        "trigger": run.trigger,
        "run_date": run.run_date.isoformat() if run.run_date else None,
        "status": run.status,
        "summary": run.summary or {},
        "error": run.error,
        "started_at": iso(run.started_at),
        "finished_at": iso(run.finished_at),
    }


def _emit(event_type: str, run: AutomationRun) -> None:
    publish_event(build_event(event_type, channel_id=run.channel_id, entity_type="automation", entity_id=run.id, payload=run_out(run)))


def _today():
    return utcnow().astimezone(IST).date()


# ---------------------------------------------------------------- planning

def plan(db, channel: Channel, *, now=None) -> dict:
    """Score candidate topics and choose today's slate without generating anything."""

    settings = channel_automation(channel)
    index = CategoryIndex.load(db, channel.id)
    notes: list[str] = []
    budget_left = None
    if settings.monthly_budget_usd:
        budget_left = round(settings.monthly_budget_usd - month_spend(db, channel.id), 4)
        if budget_left <= 0:
            return {"selected": [], "candidates": [], "notes": ["Monthly budget is used up."], "story_slots": 0, "budget_left_usd": budget_left}
    story_slots = settings.daily_story_cap - stories_today(db, channel.id) if settings.daily_story_cap else 10**6
    pending = pending_story_count(db, channel.id)
    backlog_room = settings.max_pending_stories - pending
    if backlog_room <= 0:
        notes.append(f"{pending} stories are waiting for review or scripting; generation pauses until the backlog drops below {settings.max_pending_stories}.")
    story_slots = max(0, min(story_slots, backlog_room))

    topics = list(db.scalars(select(TopicIdea).where(
        TopicIdea.channel_id == channel.id, TopicIdea.status.in_(("accepted", "scripted")),
    )).all())
    candidates = []
    for topic in topics:
        automation = topic_automation(topic)
        if not automation.enabled:
            continue
        if topic.category_id and not index.automation_allowed(topic.category_id):
            continue
        since = days_since(topic.last_story_at)
        if since is not None and since < automation.frequency_days - 0.05:
            continue
        remaining_today = automation.max_stories_per_day - stories_today(db, channel.id, topic.id)
        if remaining_today <= 0:
            continue
        candidates.append(_score(db, channel, topic, automation, index, since, remaining_today))
    if not topics:
        notes.append("No accepted topics yet.")
    elif not candidates:
        enabled = sum(1 for topic in topics if topic_automation(topic).enabled)
        notes.append(
            "No topics have automation switched on." if not enabled else
            f"None of the {enabled} automated topics are due: each waits for its frequency and daily story limit."
        )
    candidates.sort(key=lambda item: item["score"], reverse=True)
    selected = _select(candidates, settings.max_topics_per_run, settings.explore_ratio)
    allocated = []
    for item in selected:
        if story_slots <= 0:
            break
        count = min(item["stories_per_run"], item["remaining_today"], story_slots)
        story_slots -= count
        allocated.append({**item, "count": count})
    return {
        "selected": allocated,
        "candidates": candidates[:30],
        "notes": notes,
        "story_slots": sum(item["count"] for item in allocated),
        "budget_left_usd": budget_left,
        "pending_stories": pending,
    }


def _score(db, channel, topic, automation, index, since, remaining_today) -> dict:
    history = performance_ratio(db, channel.id, topic=topic, index=index)
    ratio = history.get("ratio")
    performance = 0.5 if ratio is None else max(0.0, min(1.0, ratio / 2))
    trend = max(0.0, min(1.0, (topic.latest_score or 0) / 100))
    freshness = 1.0 if since is None else min(1.0, since / 7)
    backlog = db.scalar(select(func.count()).select_from(Story).where(
        Story.topic_id == topic.id, Story.status.in_(("draft", "approved")),
        Story.id.not_in(select(Script.story_id).where(Script.story_id.is_not(None))),
    )) or 0
    score = 0.45 * performance + 0.25 * trend + 0.2 * freshness - 0.1 * min(1.0, backlog / 5)
    root = index.root(topic.category_id)
    reasons = []
    if ratio is not None:
        reasons.append(f"{history['basis']} averages {ratio:.2f}x channel views over {history['videos']} videos")
    else:
        reasons.append("no published results yet (experimental)")
    if trend >= 0.7:
        reasons.append(f"trend score {topic.latest_score:.0f}")
    if since is None:
        reasons.append("no stories yet")
    elif since >= 3:
        reasons.append(f"last story {since:.0f} days ago")
    if backlog:
        reasons.append(f"{backlog} unscripted stories waiting")
    return {
        "topic_id": str(topic.id),
        "title": topic.title,
        "category_path": index.path_names(topic.category_id),
        "score": round(score, 4),
        "bucket": "proven" if ratio is not None and ratio >= 1 else ("experimental" if ratio is None else "underperforming"),
        "evergreen": bool(root.is_evergreen) if root else True,
        "basis": "actual" if ratio is not None else "prior",
        "reasons": reasons,
        "stories_per_run": automation.stories_per_run,
        "remaining_today": remaining_today,
        "require_approval": automation.require_approval,
        "auto_script": automation.auto_script,
    }


def _select(candidates: list[dict], slots: int, explore_ratio: float) -> list[dict]:
    """Mostly exploit proven topics, reserve some slots for untested ones, and mix evergreen with trending."""

    experimental = [c for c in candidates if c["bucket"] == "experimental"]
    explore_slots = min(len(experimental), round(slots * explore_ratio))
    if experimental and explore_slots == 0 and explore_ratio > 0:
        explore_slots = 1 if slots > 1 else 0
    chosen = experimental[:explore_slots]
    for item in candidates:
        if len(chosen) >= slots:
            break
        if item not in chosen:
            chosen.append(item)
    kinds = {item["evergreen"] for item in chosen}
    if len(chosen) >= 3 and len(kinds) == 1:
        alternative = next((c for c in candidates if c["evergreen"] not in kinds and c not in chosen), None)
        if alternative:
            chosen[-1] = alternative
    return chosen


# ---------------------------------------------------------------- execution

def topic_source(db, channel: Channel, settings) -> str:
    """"series" or "research" for this run."""

    if settings.topic_source != "auto":
        return settings.topic_source
    from app.models import Series

    has_series = db.scalars(select(Series.id).where(Series.channel_id == channel.id, Series.status == "active")).first()
    return "series" if has_series else "research"


def _series_topics(db, channel: Channel, settings, needed: int, llm, notes: list[str]) -> list[TopicIdea]:
    """New series topics, generating more (spread across active series) when the backlog is short."""

    from app.modules.series.service import generate_topics, list_series

    def backlog():
        return list(db.scalars(select(TopicIdea).where(
            TopicIdea.channel_id == channel.id, TopicIdea.status == "new", TopicIdea.series_id.is_not(None),
        ).order_by(TopicIdea.first_seen_at.asc()).limit(needed * 3)).all())

    rows = backlog()
    if len(rows) >= needed:
        return rows
    active = list_series(db, channel, active_only=True)
    if not active:
        return rows
    per_series = max(1, -(-max(settings.series_topics_per_run, needed - len(rows)) // len(active)))
    # Rotate which series goes first so no series is starved when generation stops early.
    start = utcnow().toordinal() % len(active)
    for series in active[start:] + active[:start]:
        try:
            result = generate_topics(db, channel, series.id, per_series, llm=llm)
        except AppError as exc:
            notes.append(f"{series.name}: {exc.message}")
            break
        if result["rejected"]:
            notes.append(f"{series.name}: skipped {len(result['rejected'])} unsafe or repeated ideas")
    return backlog()


def _auto_accept(db, channel: Channel, settings, needed: int, *, llm="auto", notes: list[str] | None = None) -> list[dict]:
    """Accept new topics: from the channel's series, or the strongest research topics topped up from the catalog."""

    if not settings.auto_accept_topics or needed <= 0:
        return []
    index = CategoryIndex.load(db, channel.id)
    accepted = []

    def take(rows, source: str) -> None:
        for topic in rows:
            if len(accepted) >= needed:
                return
            if topic.category_id and not index.automation_allowed(topic.category_id):
                continue
            topic.status = "accepted"
            topic.automation = {**(topic.automation or {}), "enabled": True}
            accepted.append({"topic_id": str(topic.id), "title": topic.title, "score": topic.latest_score, "source": source})

    if topic_source(db, channel, settings) == "series":
        take(_series_topics(db, channel, settings, needed, llm, notes if notes is not None else []), "series")
        db.commit()
        return accepted
    take(db.scalars(select(TopicIdea).where(
        TopicIdea.channel_id == channel.id, TopicIdea.status == "new",
        TopicIdea.latest_score >= settings.auto_accept_min_score,
        ~TopicIdea.cluster_key.like("catalog-%"),
    ).order_by(TopicIdea.latest_score.desc()).limit(needed * 3)).all(), "research")
    if settings.catalog_fallback and len(accepted) < needed:
        take(db.scalars(select(TopicIdea).where(
            TopicIdea.channel_id == channel.id, TopicIdea.status == "new",
            TopicIdea.cluster_key.like("catalog-%"),
        ).order_by(TopicIdea.latest_score.desc(), TopicIdea.first_seen_at.asc()).limit(needed * 3)).all(), "catalog")
    db.commit()
    return accepted


def start_run(db, channel: Channel, *, trigger: str = "manual") -> tuple[AutomationRun, bool]:
    if trigger == "scheduled":
        existing = db.scalars(select(AutomationRun).where(
            AutomationRun.channel_id == channel.id, AutomationRun.trigger == "scheduled", AutomationRun.run_date == _today(),
        )).first()
        if existing:
            return existing, False
    active = db.scalars(select(AutomationRun).where(
        AutomationRun.channel_id == channel.id, AutomationRun.status.in_(("queued", "running")),
        AutomationRun.started_at >= ist_day_start(),
    )).first()
    if active:
        return active, False
    run = AutomationRun(channel_id=channel.id, trigger=trigger, run_date=_today(), status="queued", summary={})
    db.add(run)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return db.scalars(select(AutomationRun).where(
            AutomationRun.channel_id == channel.id, AutomationRun.trigger == "scheduled", AutomationRun.run_date == _today(),
        )).one(), False
    return run, True


def execute_run(db, run_id: uuid.UUID, *, llm="auto", research: bool | None = None) -> AutomationRun:
    run = db.get(AutomationRun, run_id)
    if run is None or run.status not in ("queued",):
        return run
    channel = bind_channel_id(db, run.channel_id)
    run.status = "running"
    db.commit()
    _emit(EventType.AUTOMATION_STARTED, run)
    try:
        summary = _execute(db, channel, llm=llm, research=research)
        run = db.get(AutomationRun, run_id, populate_existing=True)
        run.summary = summary
        run.status = "completed"
    except Exception as exc:
        db.rollback()
        logger.exception("automation run %s failed", run_id)
        run = db.get(AutomationRun, run_id, populate_existing=True)
        run.status = "failed"
        run.error = exc.message if isinstance(exc, AppError) else f"{type(exc).__name__}: automation stopped. See server logs."
        from app.modules.ops.alerts import AUTOMATION_FAILED, safe_raise_alert

        safe_raise_alert(db, kind=AUTOMATION_FAILED, channel_id=run.channel_id, severity="error",
                         message=f"Today's autopilot run failed: {run.error}", detail={"run_id": str(run.id)}, commit=False)
    run.finished_at = utcnow()
    db.commit()
    db.refresh(run)
    _emit(EventType.AUTOMATION_COMPLETED if run.status == "completed" else EventType.AUTOMATION_FAILED, run)
    return run


def _over_budget(db, channel: Channel, settings) -> bool:
    if not settings.monthly_budget_usd:
        return False
    spent = month_spend(db, channel.id)
    if spent < settings.monthly_budget_usd:
        return False
    from app.modules.ops.alerts import BUDGET, raise_alert

    raise_alert(
        db, kind=BUDGET, channel_id=channel.id, severity="warning",
        message=f"Monthly budget reached (${spent:.2f} of ${settings.monthly_budget_usd:.2f}). Autopilot paused paid steps until next month or a higher budget.",
        detail={"spent_usd": round(spent, 4), "budget_usd": settings.monthly_budget_usd},
    )
    return True


def _research_first(db, channel: Channel, settings, research: bool | None, llm) -> dict | None:
    """Run today's trend research inside the autopilot run when it has not happened yet."""

    if not (settings.research_first if research is None else research):
        return None
    from app.models import TrendSnapshot
    from app.modules.trend_research.service import open_snapshot, run_snapshot

    done = db.scalars(select(TrendSnapshot).where(
        TrendSnapshot.channel_id == channel.id, TrendSnapshot.started_at >= ist_day_start(),
        TrendSnapshot.status.in_(("running", "completed", "partial")),
    )).first()
    if done is not None:
        return {"snapshot_id": str(done.id), "ran": False}
    snapshot = open_snapshot(db, channel.id)
    try:
        snapshot = run_snapshot(db, snapshot.id, llm=llm)
    except Exception as exc:
        logger.exception("autopilot research failed")
        return {"snapshot_id": str(snapshot.id), "ran": True, "error": str(exc)[:300]}
    return {"snapshot_id": str(snapshot.id), "ran": True, "status": snapshot.status, "topics": snapshot.topic_count}


def _execute(db, channel: Channel, *, llm="auto", research: bool | None = None) -> dict:
    settings = channel_automation(channel)
    source = topic_source(db, channel, settings)
    # Series channels don't need trend research: their topics come from the series.
    research_result = _research_first(db, channel, settings, research, llm) if source == "research" or research else None
    rollup_count = compute_rollups(db, channel)
    current = plan(db, channel)
    topic_notes: list[str] = []
    accepted = _auto_accept(db, channel, settings, settings.max_topics_per_run - len(current["selected"]),
                            llm=llm, notes=topic_notes)
    if accepted:
        current = plan(db, channel)
    created: list[Story] = []
    decisions = []
    skipped = []
    cost = 0.0
    budget_stop = False
    for item in current["selected"]:
        if item["count"] <= 0:
            continue
        if _over_budget(db, channel, settings):
            budget_stop = True
            break
        topic = db.get(TopicIdea, uuid.UUID(item["topic_id"]))
        try:
            result = generate_for_topic(db, channel, topic, item["count"], llm=llm)
        except AppError as exc:
            skipped.append({"topic_id": item["topic_id"], "title": item["title"], "reason": exc.message})
            continue
        cost += result["cost_usd"]
        created.extend(result["stories"])
        decisions.append({**item, "created": len(result["stories"]), "duplicates_skipped": result["skipped"]})
    approved = _auto_approve(db, channel, settings, created, current["selected"])
    scripted = [] if budget_stop else _auto_script(db, channel, settings, current["selected"], llm=llm)
    produced, held = ([], []) if budget_stop else _auto_produce(db, channel, settings, scripted, llm=llm)
    boards = _review_storyboards(db, scripted) if scripted and not settings.auto_produce else []
    if settings.auto_publish:
        publishing = "Auto-publish is on: videos that pass QC and fact checks go to the next publish slot."
    else:
        publishing = "Auto-publish is off: finished videos wait in the Inbox for Approve & schedule."
    return {
        "research": research_result,
        "topic_source": source,
        "rollups": rollup_count,
        "topics_accepted": accepted,
        "decisions": decisions,
        "skipped": skipped,
        "notes": current["notes"] + topic_notes + (["Monthly budget reached: stopped before paid steps."] if budget_stop else []),
        "stories_created": len(created),
        "stories_approved": approved,
        "scripts_drafted": [item["script_id"] for item in scripted],
        "renders_started": produced,
        "scripts_held": held,
        "storyboards_built": boards,
        "cost_usd": round(cost, 6),
        "publishing": publishing,
    }


def _auto_approve(db, channel, settings, created: list[Story], selected: list[dict]) -> list[str]:
    no_review = {item["topic_id"] for item in selected if not item["require_approval"]}
    approved = []
    for story in sorted(created, key=lambda s: s.priority_score, reverse=True):
        if str(story.topic_id) not in no_review:
            continue
        if story.predicted_engagement < settings.auto_approve_min_score or blocking_flags(story):
            continue
        try:
            change_status(db, story.id, "approve")
            approved.append(str(story.id))
        except AppError:
            continue
    return approved


def _auto_script(db, channel, settings, selected: list[dict], *, llm="auto") -> list[dict]:
    from app.modules.script_generation.jobs import queue_draft, run_draft

    if settings.max_scripts_per_run <= 0:
        return []
    topics = {item["topic_id"] for item in selected if item["auto_script"] or settings.auto_script}
    scripted_ids = select(Script.story_id).where(Script.story_id.is_not(None))
    query = select(Story).where(
        Story.channel_id == channel.id, Story.status == "approved", Story.id.not_in(scripted_ids),
    )
    if not settings.auto_script:
        if not topics:
            return []
        query = query.where(Story.topic_id.in_([uuid.UUID(t) for t in topics]))
    candidates = db.scalars(query.order_by(Story.priority_score.desc())).all()
    drafted = []
    for story in candidates:
        if len(drafted) >= settings.max_scripts_per_run or _over_budget(db, channel, settings):
            break
        try:
            run, created = queue_draft(db, story.topic_id, story_id=story.id)
            if not created:
                continue
            script = run_draft(db, run.id, llm=llm)
        except AppError as exc:
            if exc.status_code == 429:
                break
            continue
        if script is not None:
            drafted.append({"story_id": str(story.id), "script_id": str(script.id)})
    return drafted


def _review_storyboards(db, drafted: list[dict]) -> list[str]:
    """Scripts that wait for review get their storyboard now, so the Inbox shows pictures, not just text.
    For painted places this also paints them: the render later reuses those pictures."""

    from app.modules.video_rendering.storyboard import build_storyboard

    built = []
    for item in drafted:
        try:
            build_storyboard(db, uuid.UUID(item["script_id"]))
            built.append(item["script_id"])
        except Exception:  # a storyboard is a help for the reviewer, never a reason to fail the run
            db.rollback()
            logger.warning("Storyboard for script %s could not be made", item["script_id"], exc_info=True)
    return built


def _auto_produce(db, channel, settings, drafted: list[dict], *, llm="auto") -> tuple[list[str], list[dict]]:
    """Approve drafted scripts (after an automatic fact check) and render them.

    Rendering is not the gate any more: the release step decides whether a finished video publishes
    itself or waits in the Inbox. Scripts that cannot be approved automatically wait in the Inbox too.
    """

    if not settings.auto_produce or not drafted:
        return [], []
    from app.modules.autopilot.fact_check import review_facts
    from app.modules.script_generation.service import approve_script
    from app.modules.video_rendering.service import begin_render, start_render

    started, held = [], []
    for item in drafted:
        if len(started) >= settings.max_renders_per_run or _over_budget(db, channel, settings):
            held.append({"script_id": item["script_id"], "reason": "Render limit for this run reached"})
            continue
        script = db.get(Script, uuid.UUID(item["script_id"]))
        if script is None or script.status != "draft":
            continue
        if (script.content_config or {}).get("written_locally"):
            held.append({"script_id": str(script.id), "reason": "Written by the local model: read it before rendering"})
            continue
        review = review_facts(db, script, settings.fact_check, llm=llm)
        try:
            approve_script(db, script.id, facts_acknowledged=True)
        except AppError as exc:
            held.append({"script_id": str(script.id), "reason": exc.message})
            continue
        script = db.get(Script, script.id, populate_existing=True)
        script.payload = {**(script.payload or {}), "fact_review": review}
        db.commit()
        try:
            episode = begin_render(db, script.id)
        except AppError as exc:
            held.append({"script_id": str(script.id), "reason": exc.message})
            if exc.status_code == 429:
                break
            continue
        start_render(db, episode, by="schedule")
        started.append(str(episode.id))
    return started, held


def latest_runs(db, channel_id: uuid.UUID, limit: int = 20) -> list[AutomationRun]:
    return list(db.scalars(
        select(AutomationRun).where(AutomationRun.channel_id == channel_id).order_by(AutomationRun.started_at.desc()).limit(limit)
    ).all())


def execute_run_by_id(run_id: str) -> None:
    from app.core.db import get_session

    with get_session() as db:
        execute_run(db, uuid.UUID(run_id))


def scheduled_run_all(now=None) -> None:
    """Called hourly by Celery beat; each channel runs once a day at its configured IST hour."""

    from app.core.db import get_session, init_engine
    from app.models import Series
    from app.modules.control_room.schedules import makes_itself

    init_engine()
    hour = (now or utcnow()).astimezone(IST).hour
    with get_session() as db:
        channels = list(db.scalars(select(Channel)).all())
        ids = []
        for channel in channels:
            settings = channel_automation(channel)
            if not settings.enabled or settings.run_hour_ist > hour:
                continue
            if any(makes_itself(series) for series in db.scalars(select(Series).where(Series.channel_id == channel.id))):
                continue  # the schedule makes this channel's videos (control_room/planner.py): never two systems at once
            run, created = start_run(db, channel, trigger="scheduled")
            if created:
                ids.append(run.id)
    for run_id in ids:
        with get_session() as db:
            try:
                execute_run(db, run_id)
            except Exception:
                logger.exception("scheduled automation failed for %s", run_id)
