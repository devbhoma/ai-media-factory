import logging
import uuid
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.core.errors import AppError
from app.core.tenant import bind_channel_id
from app.core.time import as_utc, iso, ist_day_start, ist_month_start, utcnow
from app.integrations.llm import llm_cost, maybe_llm, LLMError
from app.modules.stories.review import review_briefs, review_flags
from app.modules.video_types.vocabulary import drawable_vocabulary, vocabulary_rule
from app.models import APIUsage, Channel, Episode, Script, ScriptDraftRun, Story, StoryGenerationRun, TopicIdea
from app.modules.categories.service import CategoryIndex
from app.modules.channels.service import current_channel
from app.modules.content_config.service import channel_automation, parse_config, prompt_brief, resolve_config
from app.modules.costs.service import record_usage
from app.modules.stories import generator
from app.modules.stories.similarity import premise_vector, Known, assess, fingerprint, story_tokens
from app.realtime import EventType, build_event, publish_event
from app.textutil import find_blocklist, find_kids_unsafe, foreign_words, tokenize

logger = logging.getLogger(__name__)

ACTIVE_TOPIC = ("accepted", "scripted")
ACTIVE_RUN = ("queued", "running")
RUN_TIMEOUT = timedelta(minutes=10)
SUPPORTED_LANGUAGES = {"hi", "en"}
MAX_BATCH = 10
NATURE_BY_CONTENT_TYPE = {
    "education": "factual",
    "factual": "factual",
    "fiction": "fiction",
    "entertainment": "fiction",
    "interactive": "mixed",
    "mixed": "mixed",
}
PUBLISHED = ("uploaded_private", "unlisted", "scheduled", "public")
EDITABLE_FIELDS = (
    "title", "summary", "concept", "hook", "setting", "conflict", "climax", "ending", "target_audience",
)


# ---------------------------------------------------------------- serialization

def production_stages(db, story_ids: list) -> dict:
    """Derive each story's production stage from its newest script and episode."""

    if not story_ids:
        return {}
    scripts = list(db.scalars(
        select(Script).where(Script.story_id.in_(story_ids)).order_by(Script.created_at.desc())
    ).all())
    episodes = {
        row.script_id: row
        for row in db.scalars(select(Episode).where(Episode.script_id.in_([s.id for s in scripts]))).all()
    } if scripts else {}
    # Latest script-draft attempt per story, so progress and failures are visible on the story itself.
    latest_runs: dict = {}
    for run in db.scalars(
        select(ScriptDraftRun).where(ScriptDraftRun.story_id.in_(story_ids)).order_by(ScriptDraftRun.created_at.desc())
    ).all():
        latest_runs.setdefault(run.story_id, run)
    result: dict = {}
    counts: dict = {}
    for script in scripts:
        counts[script.story_id] = counts.get(script.story_id, 0) + 1
        if script.story_id in result:
            continue
        episode = episodes.get(script.id)
        result[script.story_id] = {
            "stage": _stage(script, episode),
            "script_id": str(script.id),
            "script_status": script.status,
            "episode_id": str(episode.id) if episode else None,
            "episode_state": episode.state if episode else None,
            "youtube_video_id": episode.youtube_video_id if episode else None,
        }
    for story_id in story_ids:
        entry = result.setdefault(story_id, {"stage": "not_scripted", "script_id": None, "script_status": None,
                                             "episode_id": None, "episode_state": None, "youtube_video_id": None})
        entry["script_versions"] = counts.get(story_id, 0)
        run = latest_runs.get(story_id)
        entry["draft"] = {
            "id": str(run.id), "status": run.status, "phase": run.phase, "error": run.error,
            "created_at": iso(run.created_at), "updated_at": iso(run.updated_at),
        } if run else None
        if run is not None and run.status in ACTIVE_RUN:
            entry["stage"] = "scripting"
        elif run is not None and run.status == "failed" and entry["stage"] in ("not_scripted", "script_rejected"):
            entry["stage"] = "script_failed"
    return result


def _stage(script: Script, episode: Episode | None) -> str:
    if script.status == "rejected":
        return "script_rejected"
    if script.status == "draft":
        return "script_draft"
    state = episode.state if episode else "script_approved"
    if state in PUBLISHED:
        return "published"
    if state in ("qc_passed", "approved_for_upload"):
        return "ready"
    return {"rendering": "rendering", "qc_failed": "qc_failed"}.get(state, "script_approved")


def story_out(story: Story, production: dict | None = None, topic: TopicIdea | None = None) -> dict:
    return {
        "id": str(story.id),
        "topic_id": str(story.topic_id),
        "topic_title": topic.title if topic else None,
        "status": story.status,
        "title": story.title,
        "summary": story.summary,
        "concept": story.concept,
        "hook": story.hook,
        "characters": story.characters or [],
        "setting": story.setting,
        "progression": story.progression or [],
        "conflict": story.conflict,
        "climax": story.climax,
        "ending": story.ending,
        "estimated_duration_s": story.estimated_duration_s,
        "target_audience": story.target_audience,
        "production_style": story.production_style or {},
        "content_nature": story.content_nature,
        "config_overrides": story.config_overrides or {},
        "template_id": (story.config_overrides or {}).get("template_id"),
        "originality_score": round(story.originality_score or 0, 3),
        "similar_to_id": str(story.similar_to_id) if story.similar_to_id else None,
        "predicted_engagement": round(story.predicted_engagement or 0, 1),
        "priority_score": round(story.priority_score or 0, 1),
        "score_breakdown": story.score_breakdown or {},
        "quality_flags": story.quality_flags or [],
        "source": story.source,
        "prompt_version": story.prompt_version,
        "gen_model": story.gen_model,
        "gen_cost_usd": round(story.gen_cost_usd or 0, 6),
        "approved_at": iso(story.approved_at),
        "created_at": iso(story.created_at),
        "updated_at": iso(story.updated_at),
        "production": production or {"stage": "not_scripted", "script_versions": 0},
    }


def run_out(run: StoryGenerationRun) -> dict:
    return {
        "id": str(run.id),
        "topic_id": str(run.topic_id),
        "status": run.status,
        "trigger": run.trigger,
        "requested": run.requested,
        "created_count": run.created_count,
        "skipped_duplicates": run.skipped_duplicates,
        "story_ids": run.story_ids or [],
        "cost_usd": round(run.cost_usd or 0, 6),
        "error": run.error,
        "created_at": iso(run.created_at),
        "updated_at": iso(run.updated_at),
    }


def _emit_run(event_type: str, run: StoryGenerationRun | None) -> None:
    if run is not None:
        publish_event(build_event(event_type, channel_id=run.channel_id, entity_type="story_run", entity_id=run.id, payload=run_out(run)))


def _emit_story(db, story: Story, change: str) -> None:
    production = production_stages(db, [story.id]).get(story.id)
    publish_event(build_event(
        EventType.STORY_CHANGED, channel_id=story.channel_id, entity_type="story", entity_id=story.id,
        payload={"change": change, "story": story_out(story, production)},
    ))


# ---------------------------------------------------------------- lookups

def get_topic(db, channel_id: uuid.UUID, topic_id: uuid.UUID, *, lock: bool = False) -> TopicIdea:
    topic = db.get(TopicIdea, topic_id, with_for_update=lock, populate_existing=lock)
    if topic is None or topic.channel_id != channel_id:
        raise AppError("Topic not found", 404)
    return topic


def require_active_topic(topic: TopicIdea) -> None:
    if topic.status not in ACTIVE_TOPIC:
        raise AppError("Accept the topic before generating stories", 409)


def get_story(db, channel_id: uuid.UUID, story_id: uuid.UUID) -> Story:
    story = db.get(Story, story_id)
    if story is None or story.channel_id != channel_id:
        raise AppError("Story not found", 404)
    return story


def month_spend(db, channel_id: uuid.UUID) -> float:
    return float(db.scalar(
        select(func.coalesce(func.sum(APIUsage.estimated_cost_usd), 0.0)).where(
            APIUsage.channel_id == channel_id, APIUsage.created_at >= ist_month_start(),
        )
    ) or 0.0)


def stories_today(db, channel_id: uuid.UUID, topic_id: uuid.UUID | None = None) -> int:
    query = select(func.count()).select_from(Story).where(
        Story.channel_id == channel_id, Story.created_at >= ist_day_start(), Story.source == "ai",
    )
    if topic_id is not None:
        query = query.where(Story.topic_id == topic_id)
    return int(db.scalar(query) or 0)


def assert_generation_allowed(db, channel: Channel, count: int) -> None:
    settings = channel_automation(channel)
    if settings.daily_story_cap and stories_today(db, channel.id) + count > settings.daily_story_cap:
        raise AppError(f"Daily story cap of {settings.daily_story_cap} would be exceeded", 429)
    if settings.monthly_budget_usd and month_spend(db, channel.id) >= settings.monthly_budget_usd:
        raise AppError("This month's production budget is used up", 429)


# ---------------------------------------------------------------- generation runs

def _expire_stale_runs(db, channel_id: uuid.UUID) -> None:
    now = utcnow()
    stale = list(db.scalars(select(StoryGenerationRun.id).where(
        StoryGenerationRun.channel_id == channel_id,
        StoryGenerationRun.status.in_(ACTIVE_RUN),
        StoryGenerationRun.updated_at < now - RUN_TIMEOUT,
    )).all())
    from app.modules.work.queue import open_refs

    if stale:  # waiting its turn, or paused, is not stuck
        queued = open_refs(db, "story")
        stale = [run_id for run_id in stale if str(run_id) not in queued]
    if not stale:
        return
    db.execute(
        update(StoryGenerationRun)
        .where(StoryGenerationRun.id.in_(stale), StoryGenerationRun.status.in_(ACTIVE_RUN))
        .values(status="failed", error="This run stopped reporting progress. Retry to start a fresh one.", updated_at=now)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    db.expire_all()
    for run_id in stale:
        _emit_run(EventType.STORY_RUN_FAILED, db.get(StoryGenerationRun, run_id))


def _active_run(db, topic_id: uuid.UUID) -> StoryGenerationRun | None:
    return db.scalars(select(StoryGenerationRun).where(
        StoryGenerationRun.topic_id == topic_id, StoryGenerationRun.status.in_(ACTIVE_RUN),
    )).first()


def queue_story_run(
    db,
    topic_id: uuid.UUID,
    *,
    count: int = 1,
    trigger: str = "manual",
    guidance: str = "",
    idempotency_key: str | None = None,
) -> tuple[StoryGenerationRun, bool]:
    channel = current_channel(db)
    if not 1 <= count <= MAX_BATCH:
        raise AppError(f"Generate between 1 and {MAX_BATCH} stories at a time", 422)
    _expire_stale_runs(db, channel.id)
    if idempotency_key:
        existing = db.scalars(select(StoryGenerationRun).where(
            StoryGenerationRun.channel_id == channel.id, StoryGenerationRun.idempotency_key == idempotency_key,
        )).first()
        if existing:
            return existing, False
    topic = get_topic(db, channel.id, topic_id)
    require_active_topic(topic)
    active = _active_run(db, topic.id)
    if active:
        return active, False
    assert_generation_allowed(db, channel, count)
    run = StoryGenerationRun(
        channel_id=channel.id, topic_id=topic.id, requested=count, trigger=trigger,
        guidance=(guidance or "")[:1000], idempotency_key=idempotency_key, story_ids=[],
    )
    db.add(run)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = _active_run(db, topic.id)
        if existing:
            return existing, False
        raise
    _emit_run(EventType.STORY_RUN_QUEUED, run)
    return run, True


def start_story_run(db, topic_id: uuid.UUID, background, by: str = "you", **kwargs) -> StoryGenerationRun:
    from app.modules.work.queue import submit

    run, created = queue_story_run(db, topic_id, **kwargs)
    if created:
        run_id = str(run.id)
        submit(db, "story", run_id, background=background, by=by, celery=lambda: _submit_story_run(run_id))
    return run


def _submit_story_run(run_id: str) -> None:
    from app.core.db import get_session
    from app.workers.tasks import generate_stories_task

    try:
        generate_stories_task.delay(run_id)
    except Exception as exc:
        logger.warning("Could not enqueue story run %s: %s", run_id, type(exc).__name__)
        with get_session() as db:
            _finish_run(db, uuid.UUID(run_id), status="failed", error="The background queue is unavailable. Retry when it is running.")


def execute_story_run(run_id: str) -> None:
    from app.core.db import get_session

    with get_session() as db:
        try:
            run_story_generation(db, uuid.UUID(run_id))
        except AppError:
            return


def run_story_generation(db, run_id: uuid.UUID, llm="auto") -> StoryGenerationRun | None:
    claimed = db.execute(
        update(StoryGenerationRun)
        .where(StoryGenerationRun.id == run_id, StoryGenerationRun.status == "queued")
        .values(status="running", updated_at=utcnow())
        .execution_options(synchronize_session=False)
    )
    db.commit()
    if claimed.rowcount != 1:
        return None
    run = db.get(StoryGenerationRun, run_id, populate_existing=True)
    _emit_run(EventType.STORY_RUN_PROGRESS, run)
    channel = bind_channel_id(db, run.channel_id)
    try:
        topic = get_topic(db, channel.id, run.topic_id)
        result = generate_for_topic(db, channel, topic, run.requested, llm=llm, run=run, guidance=run.guidance)
    except AppError as exc:
        _finish_run(db, run_id, status="failed", error=exc.message)
        raise
    except Exception as exc:
        logger.exception("Story run %s failed", run_id)
        message = f"Story generation failed unexpectedly ({type(exc).__name__}). Retry; if it keeps failing, check the server log."
        _finish_run(db, run_id, status="failed", error=message)
        raise AppError(message, 502) from exc
    status = "completed" if len(result["stories"]) >= run.requested else ("partial" if result["stories"] else "failed")
    reason = result.get("stopped") or "the rest were too similar to existing stories."
    error = None if status == "completed" else f"Created {len(result['stories'])} of {run.requested}; {reason}"
    finished = _finish_run(
        db, run_id, status=status, error=error,
        story_ids=[str(story.id) for story in result["stories"]],
        created_count=len(result["stories"]), skipped=result["skipped"], cost=result["cost_usd"],
    )
    try:  # "+ New video" may go on to write the best idea
        from app.modules.new_video.service import after_stories

        after_stories(db, finished)
    except Exception:
        db.rollback()
        logger.exception("New video: could not continue after story run %s", run_id)
    return finished


def _finish_run(db, run_id, *, status, error=None, story_ids=None, created_count=0, skipped=0, cost=0.0):
    db.rollback()
    values = {"status": status, "error": error, "updated_at": utcnow()}
    if story_ids is not None:
        values.update(story_ids=story_ids, created_count=created_count, skipped_duplicates=skipped, cost_usd=cost)
    db.execute(
        update(StoryGenerationRun)
        .where(StoryGenerationRun.id == run_id, StoryGenerationRun.status.in_(ACTIVE_RUN))
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    run = db.get(StoryGenerationRun, run_id, populate_existing=True)
    _emit_run(EventType.STORY_RUN_FAILED if status == "failed" else EventType.STORY_RUN_COMPLETED, run)
    return run


# ---------------------------------------------------------------- core generation

def generate_for_topic(
    db,
    channel: Channel,
    topic: TopicIdea,
    count: int,
    *,
    llm="auto",
    run: StoryGenerationRun | None = None,
    guidance: str = "",
) -> dict:
    index = CategoryIndex.load(db, channel.id)
    resolved = resolve_config(db, channel, topic=topic, index=index)["config"]
    root = index.root(topic.category_id)
    leaf = index.by_id.get(topic.category_id) if topic.category_id else None
    nature = NATURE_BY_CONTENT_TYPE.get((leaf or root).content_type if (leaf or root) else "entertainment", "fiction")
    topic_words = tokenize(topic.title)
    known = _known_stories(db, channel.id, topic, topic_words)
    history = _history_ratio(db, channel.id, topic, index)
    notes = _performance_notes(db, channel)
    default_duration = int(((resolved.get("duration_min_s") or 30) + (resolved.get("duration_max_s") or 50)) / 2)

    series, cast = _series_and_cast(db, topic)
    from app.modules.stories import meaning

    shapes = meaning.recent_shapes(db, channel.id, series.id if series else None)
    previous = _previous_episodes(db, channel.id, series.id) if series else []
    from app.modules.templates.service import resolve_template, template_brief

    template = resolve_template(db, channel, topic=topic)
    video_type = str(resolved.get("video_type") or "auto")
    if template is not None and video_type == "auto":
        video_type = template.video_type
    effective_type = video_type if video_type != "auto" else (channel.default_video_type or "2d_animated")
    rule = vocabulary_rule(effective_type)
    config_brief = {**prompt_brief(resolved), **({"template": template_brief(template)} if template else {})}
    model = maybe_llm("story") if llm == "auto" else llm
    local_rules = generator.LOCAL_ENDING_RULES if getattr(model, "provider", "") == "ollama" else ""
    accepted: list[dict] = []
    skipped = 0
    stopped = ""
    cost = 0.0
    model_name = "template"
    try:
        for attempt in range(3):
            needed = count - len(accepted)
            if needed <= 0:
                break
            if model is None:
                # Over-generate candidates so near-duplicates can be dropped without coming up short.
                window = needed * 3 + 3
                base = len([k for k in known if k.same_topic]) + skipped
                raw = generator.fallback_briefs(topic.title, resolved, window, offset=base + attempt * window)
            else:
                prompt = generator.build_prompt(
                    topic_title=topic.title,
                    topic_description=topic.description or topic.angle or "",
                    keywords=list(topic.keywords or []),
                    category_path=index.path_names(topic.category_id),
                    content_nature=nature,
                    config_brief=config_brief,
                    avoid_titles=[k.title for k in known],
                    count=min(MAX_BATCH + 2, needed + 1 + attempt),
                    performance_notes=notes,
                    guidance=" ".join(filter(None, [guidance, local_rules])),
                    series=series and {"name": series.name, "premise": series.premise, "lesson_focus": series.lesson_focus,
                                       "audience": series.audience},
                    cast=[{"name": c.name, "kind": c.kind, "description": c.description or c.appearance_prompt,
                           "personality": c.personality, "role": c.role} for c in cast],
                    drawable=drawable_vocabulary(effective_type) if rule else None,
                    drawable_rule=rule,
                    made_for_kids=bool(channel.made_for_kids),
                    avoid_shapes=meaning.overused(shapes),
                    previous_episodes=previous,
                )
                try:
                    result = model.complete(generator.STORY_SYSTEM, prompt)
                except LLMError as exc:
                    if accepted:  # keep what earlier attempts produced instead of losing it
                        stopped = exc.message
                        logger.warning("Story generation stopped early for topic %s: %s", topic.id, exc.message)
                        break
                    raise AppError(exc.message, 503) from exc
                call_cost = llm_cost(result.input_tokens, result.output_tokens, getattr(result, "provider", None), result.model)
                cost += call_cost
                model_name = result.model
                record_usage(
                    db, channel_id=channel.id, provider=getattr(result, "provider", "openai"), operation="story",
                    units=result.input_tokens + result.output_tokens, estimated_cost_usd=call_cost,
                    detail={"model": result.model, "topic_id": str(topic.id), "run_id": str(run.id) if run else None},
                )
                try:
                    raw = generator.parse_briefs(result.text)
                except (ValueError, TypeError):
                    continue
            for item in raw:
                if len(accepted) >= count:
                    break
                brief = generator.normalize_brief(item, default_nature=nature, default_duration=default_duration)
                if brief is None:
                    continue
                if cast:
                    brief = apply_cast(brief, cast)
                premise = f"{brief['summary']} {brief['concept']}"
                verdict = assess(brief["title"], premise, topic_words, known)
                if verdict.duplicate:
                    skipped += 1
                    continue
                brief["_verdict"] = verdict
                accepted.append(brief)
                known.append(Known(None, brief["title"], story_tokens(brief["title"], premise, topic_words), tokenize(brief["title"]), True))
    finally:
        close = getattr(model, "close", None)
        if close and llm == "auto":
            close()

    # Same meaning as a known story (paraphrase, other language): dropped before paying for a review.
    if accepted and model is not None:
        from app.core.tenant import ai_settings

        accepted, meaning_dropped = meaning.screen_briefs(db, channel.id, topic.id, accepted,
                                                         meaning.embedder(ai_settings()),
                                                         canon=bool(series and series.content_nature != "fiction"),
                                                         series_id=series.id if series else None,
                                                         owner_chose=meaning.OWNER_CHOSE in guidance)
        skipped += meaning_dropped
    reviews: list = [None] * len(accepted)
    if accepted and model is not None:
        reviewer = maybe_llm("story.review") if llm == "auto" else llm

        def on_usage(result, call_cost):
            nonlocal cost
            cost += call_cost
            record_usage(db, channel_id=channel.id, provider=getattr(result, "provider", "openai"), operation="story.review",
                         units=result.input_tokens + result.output_tokens, estimated_cost_usd=call_cost,
                         detail={"model": result.model, "topic_id": str(topic.id)})

        try:
            reviews = review_briefs(reviewer, accepted, made_for_kids=bool(channel.made_for_kids),
                                    cast=[c.name for c in cast], drawable=drawable_vocabulary(effective_type) if rule else None,
                                    on_usage=on_usage,
                                    topic={"title": topic.title, "brief": topic.description or topic.angle or ""}) or reviews
        finally:
            close = getattr(reviewer, "close", None)
            if close and llm == "auto":
                close()

    per_story_cost = cost / len(accepted) if accepted else 0.0
    now = utcnow()
    stories = []
    for brief, review in zip(accepted, reviews):
        verdict = brief.pop("_verdict")
        vector = brief.pop("_embedding", None)
        meaning_note = brief.pop("_meaning", None)
        off_cast = brief.pop("_off_cast", None)
        self_estimate = brief.pop("engagement_estimate")
        rationale = brief.pop("engagement_rationale")
        # The checklist review replaces the writer's self-grade; without a review the self-grade is kept.
        predicted = review["score"] if review else self_estimate
        if review and review["note"]:
            rationale = review["note"]
        language = brief.pop("language", "")
        language_reason = brief.pop("language_reason", "")
        overrides = {}
        # Primary language comes from the config chain; the model may propose another one with a reason.
        if language in SUPPORTED_LANGUAGES and language != (resolved.get("language") or "") and language_reason:
            overrides = {"language": language}
        originality = round(1.0 - verdict.similarity, 3)
        story = Story(
            channel_id=channel.id,
            topic_id=topic.id,
            run_id=run.id if run else None,
            status="draft",
            fingerprint=fingerprint(brief["title"]),
            originality_score=originality,
            similar_to_id=verdict.similar_to if verdict.similarity >= 0.3 else None,
            predicted_engagement=predicted,
            source="ai",
            prompt_version=generator.STORY_PROMPT_VERSION,
            gen_model=model_name,
            gen_cost_usd=per_story_cost,
            target_audience=brief.pop("target_audience") or resolved.get("target_audience") or "",
            config_overrides=overrides,
            **brief,
        )
        story.priority_score, story.score_breakdown = score_story(predicted, originality, history, rationale)
        story.score_breakdown = {**story.score_breakdown, "review": review, "writer_estimate": self_estimate}
        story.embedding = vector
        if meaning_note:
            story.score_breakdown = {**story.score_breakdown, "meaning": meaning_note}
        story.shape = review.get("shape") if review else None
        if meaning.repeats_recent(story.shape, shapes):
            # Same kind of problem solved the same way as a recent episode: still usable, ranked lower.
            story.priority_score = round(max(0.0, story.priority_score - meaning.REPEAT_PENALTY), 2)
            story.score_breakdown = {**story.score_breakdown, "repeat_shape": story.shape}
        if review and not review["checks"].get("on_brief", True):
            # A story that wandered off what the topic asked for ranks below every one that kept to it.
            story.priority_score = round(max(0.0, story.priority_score - OFF_BRIEF_PENALTY), 2)
        if overrides:
            story.score_breakdown = {**story.score_breakdown, "language_suggestion": {"language": language, "reason": language_reason}}
        story.quality_flags = quality_flags(story, channel) + review_flags(review, made_for_kids=bool(channel.made_for_kids))
        if off_cast:
            story.quality_flags = story.quality_flags + ["off_cast:" + ", ".join(off_cast)]
        story_language = overrides.get("language") or resolved.get("language") or ""
        wrong_script = foreign_words(f"{story.title} {story.hook}", story_language) if story_language in ("hi", "en") else []
        if wrong_script:
            story.quality_flags = story.quality_flags + ["language:" + ", ".join(wrong_script[:6])]
        db.add(story)
        stories.append(story)
    if stories:
        topic.last_story_at = now
    db.commit()
    for story in stories:
        db.refresh(story)
        _emit_story(db, story, "created")
    return {"stories": stories, "skipped": skipped, "cost_usd": cost, "stopped": stopped}


OFF_BRIEF_PENALTY = 30.0


def _previous_episodes(db, channel_id: uuid.UUID, series_id, limit: int = 6) -> list[dict]:
    """Short summaries of the series' latest approved stories: continuity for the writer, never retold."""

    rows = db.execute(
        select(Story.title, Story.summary)
        .join(TopicIdea, TopicIdea.id == Story.topic_id)
        .where(Story.channel_id == channel_id, TopicIdea.series_id == series_id, Story.status == "approved")
        .order_by(Story.created_at.desc()).limit(limit)
    ).all()
    return [{"title": title, "summary": (summary or "")[:180]} for title, summary in rows]


def _series_and_cast(db, topic: TopicIdea):
    if not getattr(topic, "series_id", None):
        return None, []
    from app.models import Series
    from app.modules.series.service import series_cast

    series = db.get(Series, topic.series_id)
    return (series, series_cast(db, series)) if series is not None else (None, [])


def apply_cast(brief: dict, cast: list) -> dict:
    """Cast members keep the bible's description; more than one character outside the cast is flagged."""

    from app.modules.series.names import match_cast

    extras = []
    for character in brief.get("characters") or []:
        member = match_cast(character["name"], cast)
        if member is None:
            extras.append(character["name"])
            continue
        character["name"] = member.name
        character["description"] = (member.description or member.appearance_prompt or character["description"])[:400]
        character["kind"] = member.kind if member.kind in generator.KINDS else character["kind"]
    if len(extras) > 1:
        brief["_off_cast"] = extras
    return brief


def _known_stories(db, channel_id: uuid.UUID, topic: TopicIdea, topic_words: set[str]) -> list[Known]:
    known = []
    for story in db.scalars(select(Story).where(Story.topic_id == topic.id)).all():
        premise = f"{story.summary} {story.concept}"
        known.append(Known(story.id, story.title, story_tokens(story.title, premise, topic_words), tokenize(story.title), True))
    others = db.execute(
        select(Story.id, Story.title, Story.summary, Story.concept)
        .where(Story.channel_id == channel_id, Story.topic_id != topic.id, Story.status != "rejected")
        .order_by(Story.created_at.desc()).limit(400)
    ).all()
    known.extend(
        Known(story_id, title, set(), tokenize(title), False, premise_vector(f"{summary or ''} {concept or ''}"))
        for story_id, title, summary, concept in others
    )
    return known


def _history_ratio(db, channel_id: uuid.UUID, topic: TopicIdea, index: CategoryIndex) -> dict:
    from app.modules.analytics.rollups import performance_ratio

    return performance_ratio(db, channel_id, topic=topic, index=index)


def _performance_notes(db, channel: Channel) -> list[str]:
    from app.modules.analytics.insights import performance_notes

    return performance_notes(db, channel)


def score_story(predicted: float, originality: float, history: dict, rationale: str = "") -> tuple[float, dict]:
    """Priority blends the model's prediction with originality and, when there is data, real performance."""

    ratio = history.get("ratio")
    multiplier = 1.0 if ratio is None else max(0.7, min(1.3, ratio))
    priority = predicted * (0.6 + 0.4 * originality) * multiplier
    return round(priority, 2), {
        "predicted_engagement": round(predicted, 1),
        "prediction_basis": "ai_prediction",
        "prediction_rationale": rationale,
        "originality": originality,
        "history_multiplier": round(multiplier, 3),
        "history_basis": history.get("basis", "none"),
        "history_sample": history.get("videos", 0),
    }


def quality_flags(story: Story, channel: Channel | None = None) -> list[str]:
    flags = []
    text = " ".join([
        story.title or "", story.summary or "", story.concept or "", story.hook or "", story.setting or "",
        " ".join(c.get("name", "") + " " + c.get("description", "") for c in story.characters or []),
    ])
    for term in find_blocklist(text, (channel.blocked_terms or []) if channel is not None else ()):
        flags.append(f"copyright:{term}")
    if channel is not None and channel.made_for_kids:
        for term in find_kids_unsafe(text):
            flags.append(f"kids:{term}")
    missing = [name for name in ("hook", "conflict", "ending") if not (getattr(story, name) or "").strip()]
    if missing:
        flags.append("incomplete:" + ",".join(missing))
    if story.originality_score is not None and story.originality_score < 0.6:
        flags.append("low_originality")
    if story.content_nature == "factual":
        flags.append("needs_fact_check")
    return flags


# The reviewer model's opinion; unlike a banned word or a missing part, the owner may overrule it after reading it.
OVERRIDABLE_FLAGS = {"kids:reviewer"}
REVIEW_CONCERN = "Reviewer concern:"


def blocking_flags(story: Story) -> list[str]:
    return [flag for flag in story.quality_flags or [] if flag.startswith(("copyright:", "incomplete:", "kids:"))]


# ---------------------------------------------------------------- manual edits and status

def create_manual_story(db, topic_id: uuid.UUID, payload: dict) -> Story:
    channel = current_channel(db)
    topic = get_topic(db, channel.id, topic_id)
    require_active_topic(topic)
    title = " ".join(str(payload.get("title") or "").split())[:100]
    if len(title) < 8:
        raise AppError("Give the story a title of at least 8 characters", 422)
    topic_words = tokenize(topic.title)
    premise = f"{payload.get('summary') or ''} {payload.get('concept') or ''}"
    verdict = assess(title, premise, topic_words, _known_stories(db, channel.id, topic, topic_words))
    if verdict.duplicate:
        raise AppError(verdict.reason, 409)
    story = Story(channel_id=channel.id, topic_id=topic.id, title=title, source="manual", status="draft",
                  characters=[], progression=[], production_style={}, config_overrides={})
    _apply_edits(story, payload)
    story.originality_score = round(1.0 - verdict.similarity, 3)
    story.fingerprint = fingerprint(story.title)
    story.predicted_engagement = float(payload.get("predicted_engagement") or 50)
    story.priority_score, story.score_breakdown = score_story(story.predicted_engagement, story.originality_score, {}, "Entered manually")
    story.quality_flags = quality_flags(story, channel)
    db.add(story)
    db.commit()
    db.refresh(story)
    _emit_story(db, story, "created")
    return story


def _apply_edits(story: Story, payload: dict) -> None:
    for field in EDITABLE_FIELDS:
        if payload.get(field) is not None:
            value = str(payload[field])
            setattr(story, field, " ".join(value.split())[:100] if field == "title" else value[:1200])
    if payload.get("characters") is not None:
        story.characters = generator.normalize_characters(payload["characters"])
    if payload.get("progression") is not None:
        story.progression = [str(beat)[:300] for beat in payload["progression"] if str(beat).strip()][:8]
    if payload.get("estimated_duration_s") is not None:
        story.estimated_duration_s = max(10, min(3600, int(payload["estimated_duration_s"])))
    if payload.get("content_nature") in {"fiction", "factual", "mixed"}:
        story.content_nature = payload["content_nature"]
    if payload.get("config_overrides") is not None:
        kept = (story.config_overrides or {}).get("template_id")  # set on its own (template_id), not via the form
        story.config_overrides = parse_config(payload["config_overrides"])
        if kept:
            story.config_overrides = {**story.config_overrides, "template_id": kept}


def _apply_template(db, channel, story: Story, template_id) -> None:
    """The story's own video template (None: use the topic's, series' or channel default)."""

    from app.modules.templates import service as templates

    overrides = dict(story.config_overrides or {})
    if template_id:
        row = templates.get_template(db, channel, uuid.UUID(str(template_id)))
        if not templates.is_template(row) or row.status != "active":
            raise AppError("Choose an active video template for the story (not an older profile)", 422)
        overrides["template_id"] = str(row.id)
    else:
        overrides.pop("template_id", None)
    story.config_overrides = overrides


def update_story(db, story_id: uuid.UUID, payload: dict) -> Story:
    channel = current_channel(db)
    story = get_story(db, channel.id, story_id)
    if story.status == "archived":
        raise AppError("Restore the story before editing it", 409)
    if _has_active_script(db, story.id):
        raise AppError("This story is locked while its script is in production. Reject the script to edit it.", 409)
    _apply_edits(story, payload)
    if "template_id" in payload:
        _apply_template(db, channel, story, payload["template_id"])
    story.fingerprint = fingerprint(story.title)
    story.quality_flags = quality_flags(story, channel)
    story.updated_at = utcnow()
    db.commit()
    db.refresh(story)
    _emit_story(db, story, "updated")
    return story


def _has_active_script(db, story_id: uuid.UUID) -> bool:
    return db.scalar(select(Script.id).where(
        Script.story_id == story_id, Script.status.in_(("draft", "approved")),
    ).limit(1)) is not None


def change_status(db, story_id: uuid.UUID, action: str, *, accept_review: bool = False) -> Story:
    channel = current_channel(db)
    story = get_story(db, channel.id, story_id)
    if action == "approve":
        if story.status not in {"draft", "rejected", "approved"}:
            raise AppError("Restore the story before approving it", 409)
        # Flags were stored when the story was written; the word lists may have grown since (e.g. Hindi spellings).
        from_review = [flag for flag in story.quality_flags or [] if flag.startswith("review:") or flag in OVERRIDABLE_FLAGS]
        story.quality_flags = quality_flags(story, channel) + from_review
        flagged = blocking_flags(story)
        blockers = [flag for flag in flagged if flag not in OVERRIDABLE_FLAGS]
        if blockers:
            db.commit()  # keep the refreshed flags so the story page shows them
            raise AppError("Fix these before approval: " + ", ".join(blockers), 422)
        if flagged and not accept_review:
            note = ((story.score_breakdown or {}).get("review") or {}).get("note") or "it may not suit children"
            raise AppError(f"{REVIEW_CONCERN} the story reviewer thinks this may not be safe for kids ({note}). "
                           "Read the story; if it is fine, approve it anyway.", 422)
        if flagged:
            story.score_breakdown = {**(story.score_breakdown or {}), "review_overruled_at": iso(utcnow())}
        story.status = "approved"
        story.approved_at = story.approved_at or utcnow()
    elif action == "reject":
        if _has_active_script(db, story.id):
            raise AppError("Reject or finish this story's script first", 409)
        story.status = "rejected"
    elif action == "archive":
        if _has_active_script(db, story.id):
            raise AppError("Reject or finish this story's script first", 409)
        story.status = "archived"
    elif action == "restore":
        if story.status not in {"archived", "rejected"}:
            raise AppError("Only an archived or rejected story can be restored", 409)
        story.status = "draft"
    else:
        raise AppError("Unknown story action", 422)
    story.updated_at = utcnow()
    db.commit()
    db.refresh(story)
    _emit_story(db, story, action)
    return story


def regenerate_story(db, story_id: uuid.UUID, *, guidance: str = "", llm="auto") -> Story:
    """Replace a draft or rejected idea with a fresh one, in place, keeping its id."""

    channel = current_channel(db)
    story = get_story(db, channel.id, story_id)
    if story.status not in {"draft", "rejected"}:
        raise AppError("Only a draft or rejected story can be regenerated", 409)
    if db.scalar(select(Script.id).where(Script.story_id == story.id).limit(1)):
        raise AppError("This story already has a script. Generate a new story instead.", 409)
    topic = get_topic(db, channel.id, story.topic_id)
    require_active_topic(topic)
    assert_generation_allowed(db, channel, 1)
    hint = f"Replace the idea \"{story.title}\" with a clearly different one. {guidance}".strip()
    result = generate_for_topic(db, channel, topic, 1, llm=llm, guidance=hint)
    if not result["stories"]:
        raise AppError("Could not find a sufficiently different idea. Try again with guidance.", 409)
    fresh = result["stories"][0]
    for column in Story.__table__.columns.keys():
        if column not in {"id", "channel_id", "topic_id", "created_at", "approved_at", "config_overrides"}:
            setattr(story, column, getattr(fresh, column))
    if story.similar_to_id == story.id:
        story.similar_to_id = None
    story.status = "draft"
    story.approved_at = None
    story.updated_at = utcnow()
    db.delete(fresh)
    db.commit()
    db.refresh(story)
    _emit_story(db, story, "regenerated")
    return story


def list_stories(
    db,
    *,
    topic_id: uuid.UUID | None = None,
    category_id: uuid.UUID | None = None,
    status: str | None = None,
    stage: str | None = None,
    query: str | None = None,
    series_id: uuid.UUID | None = None,
    limit: int = 200,
) -> list[dict]:
    channel = current_channel(db)
    statement = select(Story).where(Story.channel_id == channel.id)
    if topic_id:
        statement = statement.where(Story.topic_id == topic_id)
    if series_id:
        statement = statement.where(Story.topic_id.in_(select(TopicIdea.id).where(TopicIdea.series_id == series_id)))
    if category_id:
        index = CategoryIndex.load(db, channel.id)
        topic_ids = select(TopicIdea.id).where(TopicIdea.category_id.in_(index.subtree_ids(category_id)))
        statement = statement.where(Story.topic_id.in_(topic_ids))
    if status:
        statement = statement.where(Story.status == status)
    else:
        statement = statement.where(Story.status != "archived")
    if query:
        needle = f"%{query.lower()}%"
        statement = statement.where(
            func.lower(Story.title).like(needle) | func.lower(Story.summary).like(needle) | func.lower(Story.hook).like(needle)
        )
    rows = list(db.scalars(statement.order_by(Story.priority_score.desc(), Story.created_at.desc()).limit(500)).all())
    stages = production_stages(db, [row.id for row in rows])
    topics = {t.id: t for t in db.scalars(select(TopicIdea).where(TopicIdea.id.in_({row.topic_id for row in rows}))).all()} if rows else {}
    result = []
    for row in rows:
        production = stages.get(row.id)
        if stage and (production or {}).get("stage") != stage:
            continue
        result.append(story_out(row, production, topics.get(row.topic_id)))
        if len(result) >= limit:
            break
    return result


def latest_runs(db, topic_id: uuid.UUID | None = None, limit: int = 20) -> list[StoryGenerationRun]:
    channel = current_channel(db)
    _expire_stale_runs(db, channel.id)
    statement = select(StoryGenerationRun).where(StoryGenerationRun.channel_id == channel.id)
    if topic_id:
        statement = statement.where(StoryGenerationRun.topic_id == topic_id)
    return list(db.scalars(statement.order_by(StoryGenerationRun.created_at.desc()).limit(limit)).all())


def pending_story_count(db, channel_id: uuid.UUID) -> int:
    scripted = select(Script.story_id).where(Script.story_id.is_not(None))
    return int(db.scalar(select(func.count()).select_from(Story).where(
        Story.channel_id == channel_id,
        Story.status.in_(("draft", "approved")),
        Story.id.not_in(scripted),
    )) or 0)


def days_since(moment) -> float | None:
    if moment is None:
        return None
    return (utcnow() - as_utc(moment)).total_seconds() / 86400
