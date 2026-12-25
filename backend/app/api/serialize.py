from pathlib import Path

from sqlalchemy import select

from app.core.time import iso
from app.models import ContentProfile, Episode, PublishingJob, Script, ScriptDraftRun, TopicIdea, TrendSnapshot, TrendSource
from app.modules.channels.service import narration_language
from app.modules.video_rendering.progress import render_retry_at


def source_out(source: TrendSource) -> dict:
    return {"kind": source.kind, "name": source.name, "enabled": source.enabled}


def profile_out(profile: ContentProfile | None) -> dict | None:
    if profile is None:
        return None
    return {
        "niche": profile.niche,
        "series": profile.series or [],
        "audience": profile.audience,
        "default_format": profile.default_format,
        "visual_style": profile.visual_style,
        "voice_style": profile.voice_style,
        "language": profile.language,
    }


def channel_out(channel, profile, sources, youtube_connected: bool) -> dict:
    return {
        "id": str(channel.id),
        "name": channel.name,
        "language": narration_language(channel),
        "made_for_kids": channel.made_for_kids,
        "blocked_terms": channel.blocked_terms or [],
        "approval_required": channel.approval_required,
        "auto_publish_public": channel.auto_publish_public,
        "daily_script_cap": channel.daily_script_cap,
        "daily_render_cap": channel.daily_render_cap,
        "seed_keywords": channel.seed_keywords or [],
        "image_provider": channel.image_provider,
        "ai_routes": channel.ai_routes or {},
        "voice_provider": channel.voice_provider,
        "pipeline_version": getattr(channel, "pipeline_version", None) or "v1",
        "default_video_type": getattr(channel, "default_video_type", "2d_animated") or "2d_animated",
        "render_config": getattr(channel, "render_config", None) or {},
        "youtube_channel_id": channel.youtube_channel_id,
        "youtube_connected": youtube_connected,
        "profile": profile_out(profile),
        "sources": [source_out(source) for source in sources],
        "locks": {
            "made_for_kids": "Uploads are declared as made for kids." if channel.made_for_kids else "Uploads are declared as not made for kids.",
            "auto_publish_public": "Public auto-publish stays off until a format is validated.",
        },
    }


def snapshot_out(snapshot: TrendSnapshot | None) -> dict | None:
    if snapshot is None:
        return None
    return {
        "id": str(snapshot.id),
        "status": snapshot.status,
        "started_at": iso(snapshot.started_at),
        "finished_at": iso(snapshot.finished_at),
        "item_count": snapshot.item_count,
        "topic_count": snapshot.topic_count,
        "warnings": snapshot.warnings or [],
        "error": snapshot.error,
    }


def topic_out(topic: TopicIdea) -> dict:
    breakdown = topic.latest_breakdown or {}
    return {
        "id": str(topic.id),
        "title": topic.title,
        "angle": topic.angle,
        "series": topic.series,
        "format_hint": topic.format_hint,
        "status": topic.status,
        "latest_score": topic.latest_score,
        "decision": breakdown.get("decision"),
        "breakdown": breakdown,
        "source_urls": topic.source_urls or [],
        "cluster_key": topic.cluster_key,
        "is_manual": topic.cluster_key.startswith("manual-"),
        "first_seen_at": iso(topic.first_seen_at),
        "last_seen_at": iso(topic.last_seen_at),
        "category_id": str(topic.category_id) if getattr(topic, "category_id", None) else None,
        "description": getattr(topic, "description", None) or "",
        "keywords": getattr(topic, "keywords", None) or [],
        "template_id": str(topic.template_id) if getattr(topic, "template_id", None) else None,
        "series_id": str(topic.series_id) if getattr(topic, "series_id", None) else None,
        "config": getattr(topic, "config", None) or {},
        "automation": getattr(topic, "automation", None) or {},
        "last_story_at": iso(getattr(topic, "last_story_at", None)),
    }


def _lint(payload: dict | None) -> list[str]:
    from app.modules.script_generation.lint import lint_script

    try:
        return lint_script(payload or {})
    except Exception:  # an older or hand-edited payload that no longer validates has nothing to lint
        return []


def script_out(script: Script, episode: Episode | None = None) -> dict:
    return {
        "id": str(script.id),
        "topic_id": str(script.topic_id),
        "story_id": str(script.story_id) if getattr(script, "story_id", None) else None,
        "version": getattr(script, "version", None) or 1,
        "content_config": getattr(script, "content_config", None) or {},
        "status": script.status,
        "title": script.title,
        "video_type": getattr(script, "video_type", "2d_animated") or "2d_animated",
        "render_config": getattr(script, "render_config", None) or {},
        "facts_acknowledged": script.facts_acknowledged,
        "payload": script.payload,
        "lint": _lint(script.payload),
        "episode_id": str(episode.id) if episode else None,
        "episode_state": episode.state if episode else None,
        "created_at": iso(script.created_at),
        "updated_at": iso(script.updated_at),
    }


def draft_run_out(run: ScriptDraftRun) -> dict:
    return {
        "id": str(run.id),
        "topic_id": str(run.topic_id),
        "story_id": str(run.story_id) if getattr(run, "story_id", None) else None,
        "script_id": str(run.script_id) if run.script_id else None,
        "status": run.status,
        "phase": run.phase,
        "video_type": getattr(run, "video_type", None),
        "render_config": getattr(run, "render_config", None) or {},
        "error": run.error,
        "created_at": iso(run.created_at),
        "updated_at": iso(run.updated_at),
    }


def episode_out(episode: Episode, title: str | None = None) -> dict:
    video_on_disk = bool(episode.video_path) and Path(episode.video_path).is_file()
    return {
        "id": str(episode.id),
        "script_id": str(episode.script_id),
        "topic_id": str(episode.topic_id),
        "state": episode.state,
        "format": episode.format,
        "video_type": getattr(episode, "video_type", "2d_animated") or "2d_animated",
        "render_config": getattr(episode, "render_config", None) or {},
        "title": title,
        "duration_seconds": episode.duration_seconds,
        "qc_report": episode.qc_report,
        "error": episode.error,
        "youtube_video_id": episode.youtube_video_id,
        "published_at": iso(episode.published_at),
        "render_started_at": iso(episode.render_started_at),
        "render_progress": episode.render_progress,
        "render_retry_at": iso(render_retry_at(episode)),
        "created_at": iso(episode.created_at),
        "has_video": video_on_disk,
        # Backed up to Drive and removed from this computer, or deleted after a rejection.
        "video_cleared": bool(episode.video_path) and not video_on_disk,
        "has_thumbnail": bool(episode.thumbnail_path),
        "has_captions": bool(episode.caption_path),
    }


def job_out(job: PublishingJob, *, title: str | None = None, progress: int | None = None, stage: str | None = None) -> dict:
    youtube_url = f"https://www.youtube.com/watch?v={job.youtube_video_id}" if job.youtube_video_id else None
    resolved_progress = progress if progress is not None else (100 if job.status == "uploaded" else 0)
    return {
        "id": str(job.id),
        "episode_id": str(job.episode_id),
        "title": title,
        "status": job.status,
        "privacy": job.privacy,
        "scheduled_for": iso(job.scheduled_for),
        "youtube_video_id": job.youtube_video_id,
        "youtube_url": youtube_url,
        "error": job.error,
        "detail": job.detail,
        "progress": resolved_progress,
        "stage": stage,
        "created_at": iso(job.created_at),
    }


def episodes_by_script(db, script_ids: list) -> dict:
    if not script_ids:
        return {}
    rows = db.scalars(select(Episode).where(Episode.script_id.in_(script_ids))).all()
    return {row.script_id: row for row in rows}
