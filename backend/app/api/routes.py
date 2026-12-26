import logging
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, Query, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, func, select

from app.api.deps import get_current_user, get_db
from app.api.serialize import (
    channel_out,
    draft_run_out,
    episode_out,
    episodes_by_script,
    job_out,
    script_out,
    snapshot_out,
    topic_out,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.health import health_status
from app.core.time import iso
from app.models import (
    AIRecommendation,
    Episode,
    PublishingJob,
    Script,
    TopicIdea,
    TrendSnapshot,
    VideoAnalytics,
)
from app.modules.analytics.service import collect_channel_analytics
from app.modules.channels.service import (
    channel_profile,
    channel_sources,
    current_channel,
    update_profile,
    update_settings,
    youtube_connected,
)
from app.modules.content_planning.service import accept_topic, add_topic, calendar, dismiss_topic, enrich_topics
from app.modules.costs.service import cost_summary
from app.modules.publishing.oauth import authorization_url, build_flow, read_any_oauth_state, save_token
from app.modules.publishing.service import (
    get_publish_progress,
    get_publish_settings,
    live_progress_for,
    publish_episode,
    save_custom_thumbnail,
    send_thumbnail_to_youtube,
    start_publish_episode,
    update_publish_settings,
)
from app.modules.script_generation.jobs import latest_drafts, queue_draft, run_draft, start_draft
from app.modules.script_generation.service import approve_script, reject_script, reopen_script, update_script
from app.modules.trend_research.service import start_research
from app.modules.video_rendering.service import approve_for_upload, begin_render, enqueue_render, execute_render
from app.schemas.script import NarrationLanguage

router = APIRouter()
MEDIA_TYPES = {
    "video": "video/mp4",
    "thumbnail": "image/jpeg",
    "captions": "text/plain",
    "audio": "audio/wav",
}


class SettingsBody(BaseModel):
    name: str | None = None
    language: NarrationLanguage | None = None
    seed_keywords: list[str] | None = None
    daily_script_cap: int | None = Field(default=None, ge=1, le=20)
    daily_render_cap: int | None = Field(default=None, ge=1, le=5)
    image_provider: str | None = None
    ai_routes: dict[str, str] | None = None
    voice_provider: str | None = None
    pipeline_version: str | None = None
    default_video_type: str | None = None
    render_config: dict | None = None
    youtube_search_enabled: bool | None = None
    rss_enabled: bool | None = None
    made_for_kids: bool | None = None
    auto_publish_public: bool | None = None
    blocked_terms: list[str] | None = Field(default=None, max_length=200)


class ProfileBody(BaseModel):
    niche: str
    series: list[str]
    audience: str
    visual_style: str
    voice_style: str
    language: str | None = None


class ScriptBody(BaseModel):
    payload: dict


class ManualTopicBody(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=3, max_length=300)
    angle: str = Field(default="", max_length=1000)
    series: str | None = None
    description: str | None = Field(default=None, max_length=4000)
    category_id: uuid.UUID | None = None
    related_category_ids: list[uuid.UUID] | None = None
    keywords: list[str] | None = None
    template_id: uuid.UUID | None = None
    config: dict | None = None
    automation: dict | None = None
    accept: bool = False
    allow_similar: bool = False


class ApproveBody(BaseModel):
    facts_acknowledged: bool = False
    # "Approve & render" in one step.
    render: bool = False


class DraftScriptBody(BaseModel):
    video_type: str | None = None
    render_config: dict | None = None


class PublishBody(BaseModel):
    privacy: str = "private"
    publish_at: datetime | None = None
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    category_id: str | None = None
    async_upload: bool = False


class PublishSettingsBody(BaseModel):
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    category_id: str | None = None


@router.get("/health")
def health():
    body, status = health_status()
    return JSONResponse(content=body, status_code=status)


@router.get("/video-types")
def get_video_types(_user: str = Depends(get_current_user)):
    from app.modules.video_types import PIPELINE_SPECS, VIDEO_TYPE_CATALOG, default_render_config

    return {
        "video_types": VIDEO_TYPE_CATALOG,
        "pipelines": PIPELINE_SPECS,
        "default_render_config": default_render_config().model_dump(),
    }


@router.get("/characters")
def list_characters(db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.models import Character

    channel = current_channel(db)
    rows = db.scalars(
        select(Character).where(Character.channel_id == channel.id).order_by(Character.updated_at.desc())
    ).all()
    return [
        {
            "id": str(row.id),
            "slug": row.slug,
            "name": row.name,
            "rig_type": row.rig_type,
            "palette": row.palette or {},
            "appearance_prompt": row.appearance_prompt,
            "updated_at": iso(row.updated_at),
        }
        for row in rows
    ]


@router.get("/overview")
def overview(db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    snapshot = db.scalars(
        select(TrendSnapshot)
        .where(TrendSnapshot.channel_id == channel.id)
        .order_by(TrendSnapshot.started_at.desc())
    ).first()
    from app.models import Category, Story

    counts = {
        "new_topics": _count(db, TopicIdea, channel.id, TopicIdea.status, "new"),
        "active_topics": db.scalar(select(func.count()).select_from(TopicIdea).where(
            TopicIdea.channel_id == channel.id, TopicIdea.status.in_(("accepted", "scripted")),
        )) or 0,
        "draft_stories": _count(db, Story, channel.id, Story.status, "draft"),
        "approved_stories": _count(db, Story, channel.id, Story.status, "approved"),
        "categories": _count(db, Category, channel.id, Category.status, "active"),
        "accepted": _count(db, TopicIdea, channel.id, TopicIdea.status, "accepted"),
        "draft_scripts": _count(db, Script, channel.id, Script.status, "draft"),
        "ready_to_publish": db.scalar(
            select(func.count())
            .select_from(Episode)
            .where(
                Episode.channel_id == channel.id,
                Episode.state.in_(("qc_passed", "approved_for_upload")),
            )
        )
        or 0,
        "published": db.scalar(
            select(func.count())
            .select_from(Episode)
            .where(
                Episode.channel_id == channel.id,
                Episode.state.in_(("uploaded_private", "unlisted", "scheduled", "public")),
            )
        )
        or 0,
    }
    job = db.scalars(
        select(PublishingJob)
        .where(PublishingJob.channel_id == channel.id, PublishingJob.status == "uploaded")
        .order_by(PublishingJob.created_at.desc())
    ).first()
    recent_rows = db.scalars(
        select(Episode)
        .where(Episode.channel_id == channel.id)
        .order_by(Episode.updated_at.desc())
        .limit(5)
    ).all()
    recent_titles = _titles(db, [row.script_id for row in recent_rows])
    return {
        "channel_id": str(channel.id),
        "channel_name": channel.name,
        "default_video_type": getattr(channel, "default_video_type", "2d_animated") or "2d_animated",
        "snapshot": snapshot_out(snapshot),
        "counts": counts,
        "recent_episodes": [episode_out(row, recent_titles.get(row.script_id)) for row in recent_rows],
        "last_upload": job_out(job) if job else None,
        "month_cost_usd": cost_summary(db, channel.id)["month_to_date_usd"],
        "last_automation": _last_automation(db, channel.id),
    }


def _last_automation(db, channel_id) -> dict | None:
    from app.models import AutomationRun
    from app.modules.automation.service import run_out

    run = db.scalars(
        select(AutomationRun).where(AutomationRun.channel_id == channel_id).order_by(AutomationRun.started_at.desc())
    ).first()
    return run_out(run) if run else None


@router.get("/settings")
def get_settings_view(db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    return channel_out(
        channel,
        channel_profile(db, channel),
        channel_sources(db, channel),
        youtube_connected(db, channel),
    )


@router.patch("/settings")
def patch_settings(body: SettingsBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = update_settings(db, body.model_dump(exclude_unset=True))
    return channel_out(
        channel,
        channel_profile(db, channel),
        channel_sources(db, channel),
        youtube_connected(db, channel),
    )


@router.put("/profile")
def put_profile(body: ProfileBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    profile = update_profile(db, body.model_dump())
    channel = current_channel(db)
    return channel_out(
        channel,
        profile,
        channel_sources(db, channel),
        youtube_connected(db, channel),
    )


@router.post("/research/runs")
def create_research_run(
    background: BackgroundTasks,
    db=Depends(get_db),
    _user: str = Depends(get_current_user),
):
    snapshot = start_research(db, background)
    return snapshot_out(snapshot)


@router.get("/research/runs")
def list_research_runs(
    limit: int = Query(default=10, ge=1, le=50),
    db=Depends(get_db),
    _user: str = Depends(get_current_user),
):
    channel = current_channel(db)
    rows = db.scalars(
        select(TrendSnapshot)
        .where(TrendSnapshot.channel_id == channel.id)
        .order_by(TrendSnapshot.started_at.desc())
        .limit(limit)
    ).all()
    return [snapshot_out(row) for row in rows]


@router.get("/research/runs/{snapshot_id}")
def get_research_run(snapshot_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    snapshot = db.get(TrendSnapshot, snapshot_id)
    if snapshot is None or snapshot.channel_id != channel.id:
        raise AppError("Research run not found", 404)
    return snapshot_out(snapshot)


@router.get("/topics")
def list_topics(
    status: str | None = None,
    category_id: uuid.UUID | None = None,
    q: str | None = None,
    automated: bool | None = None,
    series_id: uuid.UUID | None = None,
    limit: int = Query(default=100, ge=1, le=300),
    db=Depends(get_db),
    _user: str = Depends(get_current_user),
):
    from app.modules.categories.service import CategoryIndex

    channel = current_channel(db)
    query = select(TopicIdea).where(TopicIdea.channel_id == channel.id)
    if status == "active":
        query = query.where(TopicIdea.status.in_(("accepted", "scripted")))
    elif status:
        query = query.where(TopicIdea.status == status)
    else:
        query = query.where(TopicIdea.status != "dismissed")
    if category_id:
        query = query.where(TopicIdea.category_id.in_(CategoryIndex.load(db, channel.id).subtree_ids(category_id)))
    if series_id:
        query = query.where(TopicIdea.series_id == series_id)
    if q:
        needle = f"%{q.strip().lower()}%"
        query = query.where(func.lower(TopicIdea.title).like(needle) | func.lower(TopicIdea.angle).like(needle))
    manual_first = case((TopicIdea.cluster_key.like("manual-%"), 0), else_=1)
    rows = list(db.scalars(query.order_by(manual_first, TopicIdea.latest_score.desc(), TopicIdea.last_seen_at.desc()).limit(limit)).all())
    if automated is not None:
        rows = [row for row in rows if bool((row.automation or {}).get("enabled")) == automated]
    from app.modules.episodes.chain import attach_show

    return attach_show(db, enrich_topics(db, channel.id, rows, topic_out), topic_key="id")


@router.post("/topics", status_code=201)
def post_topic(body: ManualTopicBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    topic = add_topic(db, **body.model_dump())
    return enrich_topics(db, topic.channel_id, [topic], topic_out)[0]


@router.get("/topics/{topic_id}")
def get_topic(topic_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    topic = db.get(TopicIdea, topic_id)
    if topic is None or topic.channel_id != channel.id:
        raise AppError("Topic not found", 404)
    return enrich_topics(db, channel.id, [topic], topic_out)[0]


@router.post("/topics/{topic_id}/accept")
def post_accept(topic_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return topic_out(accept_topic(db, topic_id))


@router.post("/topics/{topic_id}/dismiss")
def post_dismiss(topic_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return topic_out(dismiss_topic(db, topic_id))


@router.post("/topics/{topic_id}/scripts")
def post_script(
    topic_id: uuid.UUID,
    body: DraftScriptBody | None = None,
    db=Depends(get_db),
    _user: str = Depends(get_current_user),
):
    run, created = queue_draft(
        db,
        topic_id,
        video_type=body.video_type if body else None,
        render_config=body.render_config if body else None,
    )
    if not created:
        raise AppError("A draft is already in progress for this topic", 409)
    script = run_draft(db, run.id)
    if script is None:
        raise AppError("This draft could not be started. Try again.", 409)
    episode = episodes_by_script(db, [script.id]).get(script.id)
    return script_out(script, episode)


@router.post("/topics/{topic_id}/script-drafts", status_code=202)
def post_script_draft_run(
    topic_id: uuid.UUID,
    background: BackgroundTasks,
    body: DraftScriptBody | None = None,
    db=Depends(get_db),
    _user: str = Depends(get_current_user),
):
    return draft_run_out(
        start_draft(
            db,
            topic_id,
            background,
            video_type=body.video_type if body else None,
            render_config=body.render_config if body else None,
        )
    )


@router.get("/script-drafts")
def list_script_draft_runs(
    limit: int = Query(default=100, ge=1, le=300), db=Depends(get_db), _user: str = Depends(get_current_user),
):
    return [draft_run_out(run) for run in latest_drafts(db, limit)]


@router.get("/scripts")
def list_scripts(
    status: str | None = None,
    series_id: uuid.UUID | None = None,
    db=Depends(get_db),
    _user: str = Depends(get_current_user),
):
    from app.modules.episodes.chain import attach_show, topics_of_show

    channel = current_channel(db)
    query = select(Script).where(Script.channel_id == channel.id)
    if status:
        query = query.where(Script.status == status)
    if series_id:
        query = query.where(Script.topic_id.in_(topics_of_show(series_id)))
    rows = db.scalars(query.order_by(Script.created_at.desc())).all()
    episodes = episodes_by_script(db, [row.id for row in rows])
    return attach_show(db, [script_out(row, episodes.get(row.id)) for row in rows])


@router.get("/scripts/{script_id}")
def get_script(script_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    script = _own_script(db, script_id)
    episode = episodes_by_script(db, [script.id]).get(script.id)
    return script_out(script, episode)


@router.patch("/scripts/{script_id}")
def patch_script(script_id: uuid.UUID, body: ScriptBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    script = update_script(db, script_id, body.payload)
    episode = episodes_by_script(db, [script.id]).get(script.id)
    return script_out(script, episode)


@router.post("/scripts/{script_id}/approve")
def post_approve(
    script_id: uuid.UUID,
    body: ApproveBody,
    background: BackgroundTasks,
    db=Depends(get_db),
    _user: str = Depends(get_current_user),
):
    script = approve_script(db, script_id, body.facts_acknowledged)
    if body.facts_acknowledged and (script.payload or {}).get("fact_claims"):
        # The operator checked the claims themselves: the release step must not hold the video for them.
        from app.core.time import utcnow as _now

        script.payload = {**(script.payload or {}), "fact_review": {"status": "approved_by_operator", "mode": "operator", "claims": [], "checked_at": iso(_now())}}
        db.commit()
    if body.render:
        episode = begin_render(db, script.id)
        run = execute_render if get_settings().run_jobs_inline else enqueue_render
        background.add_task(run, str(episode.id), iso(episode.render_started_at))
    episode = episodes_by_script(db, [script.id]).get(script.id)
    return script_out(script, episode)


class RewriteBody(BaseModel):
    guidance: str = Field(default="", max_length=300)


@router.post("/scripts/{script_id}/rewrite", status_code=202)
def post_rewrite(script_id: uuid.UUID, background: BackgroundTasks, body: RewriteBody | None = None,
                 db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.modules.script_generation.jobs import rewrite_script

    return draft_run_out(rewrite_script(db, script_id, background, body.guidance.strip() if body else ""))


@router.post("/scripts/{script_id}/reject")
def post_reject(script_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    script = reject_script(db, script_id)
    episode = episodes_by_script(db, [script.id]).get(script.id)
    return script_out(script, episode)


@router.post("/scripts/{script_id}/reopen")
def post_reopen(script_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    script = reopen_script(db, script_id)
    episode = episodes_by_script(db, [script.id]).get(script.id)
    return script_out(script, episode)


@router.get("/calendar")
def get_calendar(db=Depends(get_db), _user: str = Depends(get_current_user)):
    return calendar(db)


@router.post("/scripts/{script_id}/render")
def post_render(
    script_id: uuid.UUID,
    background: BackgroundTasks,
    db=Depends(get_db),
    _user: str = Depends(get_current_user),
):
    episode = begin_render(db, script_id)
    run = execute_render if get_settings().run_jobs_inline else enqueue_render
    background.add_task(run, str(episode.id), iso(episode.render_started_at))
    script = db.get(Script, episode.script_id)
    return episode_out(episode, script.title if script else None)


@router.get("/episodes")
def list_episodes(state: str | None = None, series_id: uuid.UUID | None = None, no_show: bool = False, db=Depends(get_db),
                  _user: str = Depends(get_current_user)):
    from app.modules.episodes.chain import attach_show, topics_of_show

    channel = current_channel(db)
    query = select(Episode).where(Episode.channel_id == channel.id)
    if state:
        query = query.where(Episode.state == state)
    if series_id:
        query = query.where(Episode.topic_id.in_(topics_of_show(series_id)))
    elif no_show:
        query = query.where(Episode.topic_id.in_(select(TopicIdea.id).where(TopicIdea.series_id.is_(None))))
    rows = db.scalars(query.order_by(Episode.created_at.desc())).all()
    titles = _titles(db, [row.script_id for row in rows])
    return attach_show(db, [episode_out(row, titles.get(row.script_id)) for row in rows])


@router.get("/episodes/{episode_id}")
def get_episode(episode_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    episode = _own_episode(db, episode_id)
    script = db.get(Script, episode.script_id)
    return episode_out(episode, script.title if script else None)


@router.get("/episodes/{episode_id}/review")
def get_episode_review(episode_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    """The review checklist: what passed, what to look at, and the cheapest fix for each."""
    from app.modules.video_rendering.review import review_checks, verdict

    episode = _own_episode(db, episode_id)
    script = db.get(Script, episode.script_id)
    checks = review_checks(episode, script)
    return {"verdict": verdict(checks), "checks": checks}


@router.get("/episodes/{episode_id}/scenes")
def get_episode_scenes(episode_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.models import SceneRender

    episode = _own_episode(db, episode_id)
    rows = db.scalars(
        select(SceneRender)
        .where(SceneRender.episode_id == episode.id)
        .order_by(SceneRender.scene_index.asc())
    ).all()
    return [
        {
            "scene_index": row.scene_index,
            "engine": row.engine,
            "status": row.status,
            "cost_usd": row.cost_usd,
            "qc_passed": row.qc_passed,
            "qc_notes": row.qc_notes,
            "attempts": row.attempts,
            "updated_at": iso(row.updated_at),
        }
        for row in rows
    ]


@router.get("/episodes/{episode_id}/media/{kind}")
def episode_media(episode_id: uuid.UUID, kind: str, db=Depends(get_db), _user: str = Depends(get_current_user)):
    episode = _own_episode(db, episode_id)
    path = _media_path(episode, kind)
    return FileResponse(path, media_type=MEDIA_TYPES.get(kind, "application/octet-stream"))


@router.post("/episodes/{episode_id}/approve-upload")
def post_approve_upload(episode_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    episode = approve_for_upload(db, episode_id)
    script = db.get(Script, episode.script_id)
    return episode_out(episode, script.title if script else None)


@router.get("/episodes/{episode_id}/publish/settings")
def get_episode_publish_settings(episode_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return get_publish_settings(db, episode_id)


@router.patch("/episodes/{episode_id}/publish/settings")
def patch_episode_publish_settings(
    episode_id: uuid.UUID,
    body: PublishSettingsBody,
    db=Depends(get_db),
    _user: str = Depends(get_current_user),
):
    return update_publish_settings(
        db,
        episode_id,
        title=body.title,
        description=body.description,
        tags=body.tags,
        category_id=body.category_id,
    )


@router.post("/episodes/{episode_id}/thumbnail")
async def post_episode_thumbnail(
    episode_id: uuid.UUID,
    file: UploadFile = File(...),
    db=Depends(get_db),
    _user: str = Depends(get_current_user),
):
    content = await file.read()
    return save_custom_thumbnail(
        db,
        episode_id,
        content=content,
        content_type=file.content_type,
        filename=file.filename,
    )


@router.post("/episodes/{episode_id}/thumbnail/youtube")
def post_thumbnail_to_youtube(episode_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return send_thumbnail_to_youtube(db, episode_id)


@router.get("/episodes/{episode_id}/publish/status")
def get_episode_publish_status(episode_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return get_publish_progress(db, episode_id)


@router.post("/episodes/{episode_id}/publish")
def post_publish(episode_id: uuid.UUID, body: PublishBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    if body.async_upload:
        job = start_publish_episode(
            db,
            episode_id,
            privacy=body.privacy,
            publish_at=body.publish_at,
            title=body.title,
            description=body.description,
            tags=body.tags,
            category_id=body.category_id,
        )
    else:
        job = publish_episode(
            db,
            episode_id,
            privacy=body.privacy,
            publish_at=body.publish_at,
            title=body.title,
            description=body.description,
            tags=body.tags,
            category_id=body.category_id,
        )
    live = live_progress_for(job.episode_id)
    episode = db.get(Episode, job.episode_id)
    script = db.get(Script, episode.script_id) if episode else None
    return job_out(
        job,
        title=script.title if script else None,
        progress=live.get("progress") if live and job.status == "uploading" else None,
        stage=live.get("stage") if live and job.status == "uploading" else None,
    )


@router.get("/publishing/jobs")
def list_jobs(series_id: uuid.UUID | None = None, db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.modules.episodes.chain import attach_show, topics_of_show

    channel = current_channel(db)
    query = select(PublishingJob).where(PublishingJob.channel_id == channel.id)
    if series_id:
        query = query.where(PublishingJob.episode_id.in_(
            select(Episode.id).where(Episode.topic_id.in_(topics_of_show(series_id)))))
    rows = db.scalars(query.order_by(PublishingJob.created_at.desc())).all()
    episodes = {
        ep.id: ep
        for ep in db.scalars(select(Episode).where(Episode.channel_id == channel.id)).all()
    }
    titles = _titles(db, [ep.script_id for ep in episodes.values()])
    result = []
    for row in rows:
        ep = episodes.get(row.episode_id)
        live = live_progress_for(row.episode_id)
        result.append(
            job_out(
                row,
                title=titles.get(ep.script_id) if ep else None,
                progress=live.get("progress") if live and row.status == "uploading" else None,
                stage=live.get("stage") if live and row.status == "uploading" else None,
            )
        )
    for entry, row in zip(result, rows):
        ep = episodes.get(row.episode_id)
        entry["topic_id"] = str(ep.topic_id) if ep else None
    return attach_show(db, result)


@router.get("/youtube/status")
def youtube_status(db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    return {"connected": youtube_connected(db, channel)}


@router.get("/youtube/oauth/start")
def youtube_start(db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    return {"authorization_url": authorization_url(str(channel.id))}


@router.get("/youtube/oauth/callback")
def youtube_callback(code: str | None = None, state: str | None = None, error: str | None = None, db=Depends(get_db)):
    settings = get_settings()
    if error:
        return RedirectResponse(f"{settings.frontend_origin}/settings?youtube=error")
    kind = "yt"
    try:
        kind, raw_channel = read_any_oauth_state(state or "")
        channel_id = uuid.UUID(raw_channel)
        if kind == "gd":
            from app.modules.ops.drive_backup import DRIVE_SCOPES, save_drive_token

            flow = build_flow(DRIVE_SCOPES)
            flow.fetch_token(code=code)
            save_drive_token(db, channel_id, flow.credentials)
            return RedirectResponse(f"{settings.frontend_origin}/settings?drive=connected")
        flow = build_flow()
        flow.fetch_token(code=code)
        save_token(db, channel_id, flow.credentials)
    except Exception:
        logging.getLogger(__name__).exception("Google OAuth callback failed")
        flag = "drive" if kind == "gd" else "youtube"
        return RedirectResponse(f"{settings.frontend_origin}/settings?{flag}=error")
    return RedirectResponse(f"{settings.frontend_origin}/settings?youtube=connected")


@router.post("/scripts/{script_id}/storyboard")
def post_storyboard(script_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.modules.video_rendering.storyboard import build_storyboard

    try:
        return build_storyboard(db, script_id)
    except RuntimeError as exc:
        raise AppError(f"The storyboard could not be made: {exc}", 502) from exc


@router.get("/scripts/{script_id}/storyboard")
def get_storyboard(script_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.modules.video_rendering.storyboard import read_storyboard

    return read_storyboard(db, script_id)


@router.get("/scripts/{script_id}/storyboard/{name}")
def storyboard_file(script_id: uuid.UUID, name: str, db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.modules.video_rendering.storyboard import storyboard_picture

    return FileResponse(storyboard_picture(db, script_id, name), media_type="image/jpeg")


@router.post("/analytics/collect")
def post_collect(db=Depends(get_db), _user: str = Depends(get_current_user)):
    return collect_channel_analytics(db)


@router.get("/analytics")
def list_analytics(db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    rows = db.scalars(
        select(VideoAnalytics)
        .where(VideoAnalytics.channel_id == channel.id)
        .order_by(VideoAnalytics.captured_at.desc())
    ).all()
    episodes = {
        episode.id: episode
        for episode in db.scalars(select(Episode).where(Episode.channel_id == channel.id)).all()
    }
    titles = _titles(db, [episode.script_id for episode in episodes.values()])
    payload = []
    for row in rows:
        episode = episodes.get(row.episode_id)
        payload.append(
            {
                "id": str(row.id),
                "episode_id": str(row.episode_id),
                "title": titles.get(episode.script_id) if episode else None,
                "window": row.window,
                "metrics": row.metrics,
                "captured_at": iso(row.captured_at),
                "youtube_video_id": row.youtube_video_id,
                "start_date": row.start_date.isoformat(),
                "end_date": row.end_date.isoformat(),
            }
        )
    return payload


@router.get("/analytics/status")
def analytics_status(db=Depends(get_db), _user: str = Depends(get_current_user)):
    from sqlalchemy import func as sqlfunc

    from app.core.config import get_settings
    from app.workers.inline_scheduler import should_run

    channel = current_channel(db)
    counts = dict(db.execute(
        select(VideoAnalytics.window, sqlfunc.count()).where(VideoAnalytics.channel_id == channel.id)
        .group_by(VideoAnalytics.window)
    ).all())
    last = db.scalar(select(sqlfunc.max(VideoAnalytics.captured_at)).where(VideoAnalytics.channel_id == channel.id))
    published = db.scalar(select(sqlfunc.count()).select_from(Episode).where(
        Episode.channel_id == channel.id, Episode.youtube_video_id.is_not(None), Episode.published_at.is_not(None),
    )) or 0
    settings = get_settings()
    automatic = should_run(settings) or not settings.run_jobs_inline
    return {
        "published_videos": published,
        "live_rows": counts.get("live", 0),
        "settled_rows": sum(count for window, count in counts.items() if window != "live"),
        "last_collected_at": iso(last) if last else None,
        "automatic": automatic,
        "schedule": "Every day at 20:00 IST" if automatic else "Only when you press Collect now",
    }


@router.get("/recommendations")
def list_recommendations(db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    rows = db.scalars(
        select(AIRecommendation)
        .where(AIRecommendation.channel_id == channel.id)
        .order_by(AIRecommendation.created_at.desc())
        .limit(12)
    ).all()
    return [
        {
            "id": str(row.id),
            "kind": row.kind,
            "summary": row.summary,
            "payload": row.payload,
            "created_at": iso(row.created_at),
            "source_episode_id": str(row.source_episode_id) if row.source_episode_id else None,
        }
        for row in rows
    ]


@router.get("/costs")
def get_costs(db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    return cost_summary(db, channel.id)


def _count(db, model, channel_id, column, value) -> int:
    return (
        db.scalar(
            select(func.count()).select_from(model).where(model.channel_id == channel_id, column == value)
        )
        or 0
    )


def _own_script(db, script_id: uuid.UUID) -> Script:
    channel = current_channel(db)
    script = db.get(Script, script_id)
    if script is None or script.channel_id != channel.id:
        raise AppError("Script not found", 404)
    return script


def _own_episode(db, episode_id: uuid.UUID) -> Episode:
    channel = current_channel(db)
    episode = db.get(Episode, episode_id)
    if episode is None or episode.channel_id != channel.id:
        raise AppError("Episode not found", 404)
    return episode


def _titles(db, script_ids: list) -> dict:
    if not script_ids:
        return {}
    rows = db.scalars(select(Script).where(Script.id.in_(script_ids))).all()
    return {row.id: row.title for row in rows}


def _media_path(episode: Episode, kind: str) -> Path:
    mapping = {
        "video": episode.video_path,
        "thumbnail": episode.thumbnail_path,
        "captions": episode.caption_path,
        "audio": episode.audio_path,
    }
    raw = mapping.get(kind)
    if not raw:
        raise AppError("Media not found", 404)
    path = Path(raw).resolve()
    root = get_settings().storage_path.resolve()
    if root != path and root not in path.parents:
        raise AppError("Media not found", 404)
    if not path.is_file():
        raise AppError("Media not found", 404)
    return path
