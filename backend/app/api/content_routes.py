import uuid
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from app.api.deps import get_current_user, get_db
from app.api.serialize import draft_run_out, topic_out
from app.core.errors import AppError
from app.models import ContentTemplate, TopicIdea
from app.modules.analytics.insights import build_insights
from app.modules.analytics.rollups import DIMENSION_LABELS, compute_rollups, rollup_map, rollup_out, rollups, template_performance
from app.modules.automation import service as automation
from app.modules.categories import service as categories
from app.modules.channels.service import current_channel
from app.modules.content_config.options import all_options
from app.modules.content_config.schema import ChannelAutomation
from app.modules.content_config.service import channel_automation, resolve_config, save_template
from app.modules.templates import service as templates
from app.modules.templates.service import template_out
from app.modules.content_planning.service import enrich_topics, topic_history, update_topic
from app.modules.script_generation.jobs import start_draft
from app.modules.stories import service as stories
from app.realtime import EventType, build_event, publish_event

router = APIRouter()


def _emit_category(channel_id, row, change: str) -> None:
    publish_event(build_event(
        EventType.CATEGORY_CHANGED, channel_id=channel_id, entity_type="category", entity_id=row.id,
        payload={"change": change, "id": str(row.id), "name": row.name, "status": row.status},
    ))


# ---------------------------------------------------------------- options


@router.get("/content-options")
def get_content_options(_user: str = Depends(get_current_user)):
    return all_options()


# ---------------------------------------------------------------- categories


class CategoryBody(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str | None = Field(default=None, max_length=120)
    parent_id: uuid.UUID | None = None
    description: str | None = Field(default=None, max_length=1000)
    content_type: str | None = None
    is_evergreen: bool | None = None
    automation_enabled: bool | None = None
    sort_order: int | None = None
    preferences: dict | None = None


class BulkCategoryBody(BaseModel):
    names: list[str] = Field(min_length=1, max_length=20)


@router.get("/categories")
def list_categories(
    include_archived: bool = False,
    q: str | None = None,
    db=Depends(get_db),
    _user: str = Depends(get_current_user),
):
    channel = current_channel(db)
    index = categories.CategoryIndex.load(db, channel.id)
    counts = categories.topic_counts(db, channel.id)
    performance = {
        key: {"videos": row.sample_count, "avg_views": row.metrics.get("avg_views"),
              "avg_view_percentage": row.metrics.get("avg_view_percentage"), "basis": "actual"}
        for key, row in rollup_map(db, channel.id, "category").items()
    }
    rows = sorted(index.by_id.values(), key=lambda row: row.slug)
    if not include_archived:
        rows = [row for row in rows if index.is_active(row.id)]
    if q:
        needle = q.strip().lower()
        matches = {row.id for row in rows if needle in row.name.lower() or needle in (row.description or "").lower()}
        keep = set(matches)
        for category_id in matches:
            keep.update(row.id for row in index.ancestors(category_id))
        rows = [row for row in rows if row.id in keep]
    return [categories.category_out(row, index, counts, performance) for row in rows]


@router.post("/categories", status_code=201)
def post_category(body: CategoryBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    row = categories.create_category(db, channel, body.model_dump(exclude_unset=True))
    _emit_category(channel.id, row, "created")
    return categories.category_out(row, categories.CategoryIndex.load(db, channel.id))


@router.patch("/categories/{category_id}")
def patch_category(category_id: uuid.UUID, body: CategoryBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    row = categories.update_category(db, channel, category_id, body.model_dump(exclude_unset=True))
    _emit_category(channel.id, row, "updated")
    return categories.category_out(row, categories.CategoryIndex.load(db, channel.id))


@router.post("/categories/{category_id}/archive")
def archive_category(category_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    row = categories.set_status(db, channel, category_id, "archived")
    _emit_category(channel.id, row, "archived")
    return categories.category_out(row, categories.CategoryIndex.load(db, channel.id))


@router.post("/categories/{category_id}/restore")
def restore_category(category_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    row = categories.set_status(db, channel, category_id, "active")
    _emit_category(channel.id, row, "restored")
    return categories.category_out(row, categories.CategoryIndex.load(db, channel.id))


@router.post("/categories/{category_id}/suggestions")
def suggest_subcategories(category_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return categories.suggest_children(db, current_channel(db), category_id)


@router.post("/categories/{category_id}/children", status_code=201)
def add_subcategories(category_id: uuid.UUID, body: BulkCategoryBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    created, errors = [], []
    for name in body.names:
        try:
            row = categories.create_category(db, channel, {"name": name, "parent_id": category_id}, source="ai")
            created.append(row)
        except AppError as exc:
            db.rollback()
            errors.append({"name": name, "error": exc.message})
    index = categories.CategoryIndex.load(db, channel.id)
    for row in created:
        _emit_category(channel.id, row, "created")
    return {"created": [categories.category_out(row, index) for row in created], "errors": errors}


@router.post("/categories/discover")
def discover_categories(db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    performance = [
        {"category": row.label, "videos": row.sample_count, "avg_views": row.metrics.get("avg_views")}
        for row in rollups(db, channel.id, "category")
    ][:30]
    return categories.discover_categories(db, channel, performance=performance)


# ---------------------------------------------------------------- content profiles (templates)


class TemplateBody(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    config: dict | None = None
    status: Literal["active", "archived"] | None = None
    engine: str | None = Field(default=None, max_length=32)
    spec: dict | None = None


class CopyBody(BaseModel):
    name: str | None = Field(default=None, max_length=120)


class DefaultTemplateBody(BaseModel):
    template_id: uuid.UUID | None = None


def _templates_out(db, channel, rows) -> list[dict]:
    usage = dict(db.execute(
        select(TopicIdea.template_id, func.count()).where(TopicIdea.channel_id == channel.id, TopicIdea.template_id.is_not(None))
        .group_by(TopicIdea.template_id)
    ).all())
    default = templates.resolve_template(db, channel)
    default_id = default.row.id if default else None
    performance = template_performance(db, channel.id)
    return [template_out(row, usage.get(row.id, 0), default_id=default_id, performance=performance.get(str(row.id)))
            for row in rows]


@router.get("/templates")
def list_templates(include_archived: bool = False, kind: Literal["all", "template", "profile"] = "all",
                   db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    templates.sync_builtins(db, channel)
    statement = select(ContentTemplate).where(ContentTemplate.channel_id == channel.id)
    if not include_archived:
        statement = statement.where(ContentTemplate.status == "active")
    rows = db.scalars(statement.order_by(ContentTemplate.is_builtin.desc(), ContentTemplate.name)).all()
    if kind != "all":
        rows = [row for row in rows if (templates.is_template(row)) == (kind == "template")]
    return _templates_out(db, channel, rows)


@router.get("/templates/resolve")
def resolve_template_for(topic_id: uuid.UUID | None = None, story_id: uuid.UUID | None = None,
                         db=Depends(get_db), _user: str = Depends(get_current_user)):
    """Which template a topic or story would use, and why (the "from ..." chip in the UI)."""

    from app.models import Story

    channel = current_channel(db)
    story = db.get(Story, story_id) if story_id else None
    if story is not None and story.channel_id != channel.id:
        raise AppError("Story not found", 404)
    topic = db.get(TopicIdea, topic_id or (story.topic_id if story else None)) if (topic_id or story) else None
    if topic is not None and topic.channel_id != channel.id:
        raise AppError("Topic not found", 404)
    resolved = templates.resolve_template(db, channel, topic=topic, story=story)
    if resolved is None:
        return {"template": None, "level": None, "reason": "No template"}
    return {"template": template_out(resolved.row), "level": resolved.level, "reason": resolved.reason}


@router.get("/templates/{template_id}")
def get_template_one(template_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    return _templates_out(db, channel, [templates.get_template(db, channel, template_id)])[0]


@router.get("/templates/{template_id}/preview")
def get_template_preview(template_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    """The template's preview picture (built-ins ship one; copies show the template they came from)."""
    from fastapi.responses import FileResponse

    from app.modules.templates.service import preview_file

    path = preview_file(db, templates.get_template(db, current_channel(db), template_id))
    if path is None:
        raise HTTPException(status_code=404, detail="This template has no preview picture yet")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@router.post("/templates/{template_id}/preview")
def post_template_preview(template_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    """Draw a new preview of a copy as it is now (built-ins ship theirs). Takes about a minute."""
    from app.modules.templates.previews import make_for_template

    channel = current_channel(db)
    row = templates.get_template(db, channel, template_id)
    if row.is_builtin:
        raise AppError("Built-in templates come with their preview", 409)
    try:
        make_for_template(db, channel, row)
    except AppError:
        raise
    except Exception as exc:
        raise AppError(f"The preview could not be made: {exc}", 502) from exc
    return _templates_out(db, channel, [row])[0]


@router.post("/templates", status_code=201)
def post_template(body: TemplateBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    data = body.model_dump(exclude_unset=True)
    row = save_template(db, channel, {k: v for k, v in data.items() if k not in {"engine", "spec"}})
    if data.get("engine") or data.get("spec") is not None:
        row = templates.update_template(db, channel, row.id, {"engine": data.get("engine") or "toon_on_plate",
                                                             "spec": data.get("spec") or {}})
    return template_out(row)


@router.patch("/templates/{template_id}")
def patch_template(template_id: uuid.UUID, body: TemplateBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    data = body.model_dump(exclude_unset=True)
    row = templates.get_template(db, channel, template_id)
    if templates.is_template(row) or data.get("engine") or data.get("spec") is not None:
        return template_out(templates.update_template(db, channel, template_id, data))
    return template_out(save_template(db, channel, data, template_id))


@router.post("/templates/{template_id}/copy", status_code=201)
def copy_template(template_id: uuid.UUID, body: CopyBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return template_out(templates.copy_template(db, current_channel(db), template_id, body.name))


@router.put("/channel/default-template")
def put_default_template(body: DefaultTemplateBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    if body.template_id is not None:
        row = templates.get_template(db, channel, body.template_id)
        if not templates.is_template(row) or row.status != "active":
            raise AppError("Only an active template can be the channel default", 409)
    channel.default_template_id = body.template_id
    db.commit()
    resolved = templates.resolve_template(db, channel)
    return {"template": template_out(resolved.row) if resolved else None, "level": resolved.level if resolved else None}


# ---------------------------------------------------------------- topics (Phase 2 additions)


class TopicPatchBody(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    angle: str | None = Field(default=None, max_length=1000)
    description: str | None = Field(default=None, max_length=4000)
    keywords: list[str] | None = None
    category_id: uuid.UUID | None = None
    related_category_ids: list[uuid.UUID] | None = None
    template_id: uuid.UUID | None = None
    config: dict | None = None
    automation: dict | None = None


def _own_topic(db, topic_id: uuid.UUID) -> TopicIdea:
    channel = current_channel(db)
    topic = db.get(TopicIdea, topic_id)
    if topic is None or topic.channel_id != channel.id:
        raise AppError("Topic not found", 404)
    return topic


class TopicSuggestBody(BaseModel):
    category_id: uuid.UUID
    related_category_ids: list[uuid.UUID] = Field(default_factory=list, max_length=4)
    variant: int = Field(default=0, ge=0, le=1000)
    avoid: list[str] = Field(default_factory=list, max_length=30)


@router.post("/topics/suggest")
def post_topic_suggestion(body: TopicSuggestBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    """Draft a title and description from the chosen categories; the user can edit before saving."""
    from app.modules.content_planning.suggest import suggest_topic

    return suggest_topic(
        db, category_id=body.category_id, related_category_ids=body.related_category_ids,
        variant=body.variant, avoid=body.avoid,
    )


@router.patch("/topics/{topic_id}")
def patch_topic(topic_id: uuid.UUID, body: TopicPatchBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    topic = update_topic(db, topic_id, body.model_dump(exclude_unset=True))
    return enrich_topics(db, topic.channel_id, [topic], topic_out)[0]


@router.get("/topics/{topic_id}/config")
def get_topic_config(topic_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    topic = _own_topic(db, topic_id)
    return resolve_config(db, current_channel(db), topic=topic)


@router.get("/topics/{topic_id}/history")
def get_topic_history(topic_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return topic_history(db, topic_id)


@router.get("/topics/{topic_id}/analytics")
def get_topic_analytics(topic_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    topic = _own_topic(db, topic_id)
    channel = current_channel(db)
    row = rollup_map(db, channel.id, "topic").get(str(topic.id))
    base = rollup_map(db, channel.id, "channel").get("all")
    story_rows = rollup_map(db, channel.id, "story")
    topic_stories = stories.list_stories(db, topic_id=topic.id, limit=500)
    return {
        "topic": rollup_out(row) if row else None,
        "channel_baseline": rollup_out(base) if base else None,
        "stories": [
            {
                "story_id": story["id"],
                "title": story["title"],
                "predicted_engagement": story["predicted_engagement"],
                "actual": rollup_out(story_rows[story["id"]]) if story["id"] in story_rows else None,
            }
            for story in topic_stories
            if story["production"].get("stage") == "published" or story["id"] in story_rows
        ],
    }


# ---------------------------------------------------------------- stories


class GenerateStoriesBody(BaseModel):
    count: int = Field(default=1, ge=1, le=stories.MAX_BATCH)
    guidance: str = Field(default="", max_length=1000)
    idempotency_key: str | None = Field(default=None, max_length=80)


class StoryBody(BaseModel):
    title: str | None = Field(default=None, max_length=100)
    summary: str | None = Field(default=None, max_length=1200)
    concept: str | None = Field(default=None, max_length=600)
    hook: str | None = Field(default=None, max_length=300)
    characters: list[dict] | None = None
    setting: str | None = Field(default=None, max_length=600)
    progression: list[str] | None = None
    conflict: str | None = Field(default=None, max_length=600)
    climax: str | None = Field(default=None, max_length=600)
    ending: str | None = Field(default=None, max_length=600)
    estimated_duration_s: int | None = Field(default=None, ge=10, le=3600)
    target_audience: str | None = Field(default=None, max_length=200)
    content_nature: Literal["fiction", "factual", "mixed"] | None = None
    config_overrides: dict | None = None
    template_id: uuid.UUID | None = None  # null: use the topic's, series' or channel default


class RegenerateBody(BaseModel):
    guidance: str = Field(default="", max_length=1000)


class StoryScriptBody(BaseModel):
    video_type: str | None = None
    render_config: dict | None = None


class BulkStoryBody(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=100)
    action: Literal["approve", "reject", "archive", "restore", "script"]


def _story_payload(db, story) -> dict:
    topic = db.get(TopicIdea, story.topic_id)
    return stories.story_out(story, stories.production_stages(db, [story.id]).get(story.id), topic)


@router.get("/episodes-board")
def episodes_board(series_id: uuid.UUID | None = None, no_show: bool = False, db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.modules.episodes.board import build_board

    return build_board(db, series_id, no_show=no_show)


@router.get("/stories")
def get_stories(
    topic_id: uuid.UUID | None = None,
    category_id: uuid.UUID | None = None,
    status: str | None = None,
    stage: str | None = None,
    q: str | None = None,
    series_id: uuid.UUID | None = None,
    limit: int = Query(default=200, ge=1, le=500),
    db=Depends(get_db),
    _user: str = Depends(get_current_user),
):
    from app.modules.episodes.chain import attach_show

    rows = stories.list_stories(db, topic_id=topic_id, category_id=category_id, status=status, stage=stage, query=q,
                                series_id=series_id, limit=limit)
    return attach_show(db, rows)


@router.get("/chain/{kind}/{item_id}")
def get_chain(kind: str, item_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    """Where a video is in the pipeline: show, episode number and the five stages, from any id in the chain."""

    from app.modules.episodes.chain import build_chain

    return build_chain(db, current_channel(db).id, kind, item_id)


@router.get("/topics/{topic_id}/stories")
def get_topic_stories(topic_id: uuid.UUID, status: str | None = None, db=Depends(get_db), _user: str = Depends(get_current_user)):
    _own_topic(db, topic_id)
    return stories.list_stories(db, topic_id=topic_id, status=status, limit=500)


@router.post("/topics/{topic_id}/stories", status_code=201)
def post_manual_story(topic_id: uuid.UUID, body: StoryBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return _story_payload(db, stories.create_manual_story(db, topic_id, body.model_dump(exclude_unset=True)))


@router.post("/topics/{topic_id}/stories/generate", status_code=202)
def post_generate_stories(
    topic_id: uuid.UUID,
    background: BackgroundTasks,
    body: GenerateStoriesBody | None = None,
    db=Depends(get_db),
    _user: str = Depends(get_current_user),
):
    body = body or GenerateStoriesBody()
    run = stories.start_story_run(
        db, topic_id, background, count=body.count, guidance=body.guidance, idempotency_key=body.idempotency_key,
    )
    return stories.run_out(run)


@router.get("/story-runs")
def get_story_runs(topic_id: uuid.UUID | None = None, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return [stories.run_out(run) for run in stories.latest_runs(db, topic_id)]


@router.get("/stories/{story_id}")
def get_story(story_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    story = stories.get_story(db, current_channel(db).id, story_id)
    payload = _story_payload(db, story)
    payload["resolved_config"] = resolve_config(db, current_channel(db), topic=db.get(TopicIdea, story.topic_id), story=story)
    return payload


@router.patch("/stories/{story_id}")
def patch_story(story_id: uuid.UUID, body: StoryBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return _story_payload(db, stories.update_story(db, story_id, body.model_dump(exclude_unset=True)))


@router.post("/stories/{story_id}/regenerate")
def post_regenerate_story(story_id: uuid.UUID, body: RegenerateBody | None = None, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return _story_payload(db, stories.regenerate_story(db, story_id, guidance=(body.guidance if body else "")))


@router.post("/stories/{story_id}/scripts", status_code=202)
def post_story_script(
    story_id: uuid.UUID,
    background: BackgroundTasks,
    body: StoryScriptBody | None = None,
    db=Depends(get_db),
    _user: str = Depends(get_current_user),
):
    story = stories.get_story(db, current_channel(db).id, story_id)
    run = start_draft(
        db, story.topic_id, background, story_id=story.id,
        video_type=body.video_type if body else None, render_config=body.render_config if body else None,
    )
    return draft_run_out(run)


@router.post("/stories/bulk")
def post_bulk_stories(body: BulkStoryBody, background: BackgroundTasks, db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    results = []
    for story_id in body.ids:
        try:
            if body.action == "script":
                story = stories.get_story(db, channel.id, story_id)
                run = start_draft(db, story.topic_id, background, story_id=story.id)
                results.append({"id": str(story_id), "ok": True, "draft_run_id": str(run.id)})
            else:
                stories.change_status(db, story_id, body.action)
                results.append({"id": str(story_id), "ok": True})
        except AppError as exc:
            db.rollback()
            results.append({"id": str(story_id), "ok": False, "error": exc.message})
    return {"action": body.action, "results": results}


@router.post("/stories/{story_id}/{action}")
def post_story_action(
    story_id: uuid.UUID,
    action: Literal["approve", "reject", "archive", "restore"],
    background: BackgroundTasks,
    draft: bool = Query(default=False, description="With approve: queue the script draft in the same step"),
    accept_review: bool = Query(default=False, description="With approve: overrule the story reviewer's kids concern"),
    db=Depends(get_db),
    _user: str = Depends(get_current_user),
):
    story = stories.change_status(db, story_id, action, accept_review=accept_review)
    payload = _story_payload(db, story)
    if action == "approve" and draft:
        run = start_draft(db, story.topic_id, background, story_id=story.id)
        payload = {**payload, "draft_run": draft_run_out(run)}
    return payload


# ---------------------------------------------------------------- analytics intelligence


@router.get("/analytics/rollups")
def get_rollups(dimension: str | None = None, db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    return {"dimensions": DIMENSION_LABELS, "rows": [rollup_out(row) for row in rollups(db, channel.id, dimension)]}


@router.post("/analytics/rollups/refresh")
def refresh_rollups(db=Depends(get_db), _user: str = Depends(get_current_user)):
    return {"groups": compute_rollups(db, current_channel(db))}


@router.get("/analytics/insights")
def get_insights(db=Depends(get_db), _user: str = Depends(get_current_user)):
    return build_insights(db, current_channel(db))


# ---------------------------------------------------------------- automation


@router.get("/automation/settings")
def get_automation_settings(db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    return {
        "settings": channel_automation(channel).model_dump(),
        "daily_script_cap": channel.daily_script_cap,
        "daily_render_cap": channel.daily_render_cap,
        "approval_required": channel.approval_required,
        "month_spend_usd": round(stories.month_spend(db, channel.id), 4),
        "stories_today": stories.stories_today(db, channel.id),
        "pending_stories": stories.pending_story_count(db, channel.id),
    }


@router.patch("/automation/settings")
def patch_automation_settings(body: dict, db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    merged = {**channel_automation(channel).model_dump(), **{k: v for k, v in body.items() if k in ChannelAutomation.model_fields}}
    try:
        channel.automation = ChannelAutomation.model_validate(merged).model_dump()
    except ValueError as exc:
        raise AppError(str(exc).splitlines()[0], 422) from exc
    for key in ("daily_script_cap", "daily_render_cap"):
        if body.get(key) is not None:
            value = int(body[key])
            if not 1 <= value <= (60 if key == "daily_script_cap" else 5):
                raise AppError("Daily caps are 1-60 scripts and 1-5 renders", 422)
            setattr(channel, key, value)
    if body.get("approval_required") is not None:
        channel.approval_required = bool(body["approval_required"])
    db.commit()
    return get_automation_settings(db)


@router.get("/automation/plan")
def get_automation_plan(db=Depends(get_db), _user: str = Depends(get_current_user)):
    return automation.plan(db, current_channel(db))


@router.get("/automation/runs")
def get_automation_runs(db=Depends(get_db), _user: str = Depends(get_current_user)):
    return [automation.run_out(run) for run in automation.latest_runs(db, current_channel(db).id)]


@router.post("/automation/runs", status_code=202)
def post_automation_run(background: BackgroundTasks, db=Depends(get_db), _user: str = Depends(get_current_user)):
    run, created = automation.start_run(db, current_channel(db), trigger="manual")
    if not created:
        raise AppError("An automation run is already in progress", 409)
    from app.modules.work.queue import submit

    run_id = str(run.id)

    def celery() -> None:
        from app.workers.tasks import automation_run_task

        automation_run_task.delay(run_id)

    submit(db, "autopilot", run_id, background=background, celery=celery)
    return automation.run_out(run)
