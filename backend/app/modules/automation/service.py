"""Daily content automation: pick topics, generate and rank stories, optionally script and produce them.

Each decision is recorded with its reason so the run can be audited from the UI.
"""

import logging
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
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

def _auto_accept(db, channel: Channel, settings, needed: int) -> list[dict]:
    if not settings.auto_accept_topics or needed <= 0:
        return []
    index = CategoryIndex.load(db, channel.id)
    rows = db.scalars(select(TopicIdea).where(
        TopicIdea.channel_id == channel.id, TopicIdea.status == "new",
        TopicIdea.latest_score >= settings.auto_accept_min_score,
    ).order_by(TopicIdea.latest_score.desc()).limit(needed * 3)).all()
    accepted = []
    for topic in rows:
        if topic.category_id and not index.automation_allowed(topic.category_id):
            continue
        topic.status = "accepted"
        topic.automation = {**(topic.automation or {}), "enabled": True}
        accepted.append({"topic_id": str(topic.id), "title": topic.title, "score": topic.latest_score})
        if len(accepted) >= needed:
            break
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


def execute_run(db, run_id: uuid.UUID, *, llm="auto") -> AutomationRun:
    run = db.get(AutomationRun, run_id)
    if run is None or run.status not in ("queued",):
        return run
    channel = db.get(Channel, run.channel_id)
    run.status = "running"
    db.commit()
    _emit(EventType.AUTOMATION_STARTED, run)
    try:
        summary = _execute(db, channel, llm=llm)
        run = db.get(AutomationRun, run_id, populate_existing=True)
        run.summary = summary
        run.status = "completed"
    except Exception as exc:
        db.rollback()
        logger.exception("automation run %s failed", run_id)
        run = db.get(AutomationRun, run_id, populate_existing=True)
        run.status = "failed"
        run.error = exc.message if isinstance(exc, AppError) else f"{type(exc).__name__}: automation stopped. See server logs."
    run.finished_at = utcnow()
    db.commit()
    db.refresh(run)
    _emit(EventType.AUTOMATION_COMPLETED if run.status == "completed" else EventType.AUTOMATION_FAILED, run)
    return run


def _execute(db, channel: Channel, *, llm="auto") -> dict:
    settings = channel_automation(channel)
    rollup_count = compute_rollups(db, channel)
    current = plan(db, channel)
    accepted = _auto_accept(db, channel, settings, settings.max_topics_per_run - len(current["selected"]))
    if accepted:
        current = plan(db, channel)
    created: list[Story] = []
    decisions = []
    skipped = []
    cost = 0.0
    for item in current["selected"]:
        if item["count"] <= 0:
            continue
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
    scripted = _auto_script(db, channel, settings, current["selected"])
    produced = _auto_produce(db, channel, settings, scripted)
    return {
        "rollups": rollup_count,
        "topics_accepted": accepted,
        "decisions": decisions,
        "skipped": skipped,
        "notes": current["notes"],
        "stories_created": len(created),
        "stories_approved": approved,
        "scripts_drafted": [item["script_id"] for item in scripted],
        "renders_started": produced,
        "cost_usd": round(cost, 6),
        "publishing": "Publishing stays manual: every upload needs your approval.",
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


def _auto_script(db, channel, settings, selected: list[dict]) -> list[dict]:
    from app.modules.script_generation.jobs import queue_draft, run_draft

    topics = {item["topic_id"] for item in selected if item["auto_script"] or settings.auto_script}
    if not topics:
        return []
    scripted_ids = select(Script.story_id).where(Script.story_id.is_not(None))
    candidates = db.scalars(select(Story).where(
        Story.channel_id == channel.id, Story.status == "approved",
        Story.topic_id.in_([uuid.UUID(t) for t in topics]), Story.id.not_in(scripted_ids),
    ).order_by(Story.priority_score.desc())).all()
    drafted = []
    for story in candidates:
        try:
            run, created = queue_draft(db, story.topic_id, story_id=story.id)
            if not created:
                continue
            script = run_draft(db, run.id)
        except AppError as exc:
            if exc.status_code == 429:
                break
            continue
        if script is not None:
            drafted.append({"story_id": str(story.id), "script_id": str(script.id)})
    return drafted


def _auto_produce(db, channel, settings, drafted: list[dict]) -> list[str]:
    """Approve and render drafted scripts only when the channel does not require human script review."""

    if not settings.auto_produce or channel.approval_required or not drafted:
        return []
    from app.modules.script_generation.service import approve_script
    from app.modules.video_rendering.service import begin_render, enqueue_render, execute_render

    started = []
    for item in drafted:
        script = db.get(Script, uuid.UUID(item["script_id"]))
        if script is None or (script.payload or {}).get("fact_claims"):
            continue
        try:
            approve_script(db, script.id, facts_acknowledged=False)
            episode = begin_render(db, script.id)
        except AppError as exc:
            if exc.status_code == 429:
                break
            continue
        runner = execute_render if get_settings().run_jobs_inline else enqueue_render
        runner(str(episode.id), iso(episode.render_started_at))
        started.append(str(episode.id))
    return started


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

    init_engine()
    hour = (now or utcnow()).astimezone(IST).hour
    with get_session() as db:
        channels = list(db.scalars(select(Channel)).all())
        ids = []
        for channel in channels:
            settings = channel_automation(channel)
            if not settings.enabled or settings.run_hour_ist > hour:
                continue
            run, created = start_run(db, channel, trigger="scheduled")
            if created:
                ids.append(run.id)
    for run_id in ids:
        with get_session() as db:
            try:
                execute_run(db, run_id)
            except Exception:
                logger.exception("scheduled automation failed for %s", run_id)
