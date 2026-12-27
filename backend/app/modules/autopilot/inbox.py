"""The operator Inbox: everything that needs a human, in one list, plus what autopilot is doing.

Each item has a stable `type` that the dashboard maps to its actions:

    alert            a system problem (expired YouTube login, quota, budget, stuck work)
    review_video     a finished video waiting for "Approve & schedule"
    approve_script   a drafted script autopilot could not approve on its own (or manual mode)
    approve_story    a story brief waiting for approval
    triage_topics    new research topics waiting to be accepted or dismissed (one grouped item)
    failed_render    a render that failed QC or crashed
    failed_upload    an upload that failed
    failed_draft     a script draft that failed
"""

import uuid
from datetime import timedelta

from sqlalchemy import func, select

from app.api.serialize import episode_out
from app.core.time import iso, utcnow
from app.models import Channel, Episode, PublishingJob, Script, ScriptDraftRun, Series, Story, TopicIdea
from app.modules.autopilot.release import doubts, hold_reasons, made_by_schedule, next_publish_slot
from app.modules.content_config.service import channel_automation
from app.modules.ops.alerts import alert_out, open_alerts

# A short headline per alert kind; the full explanation (what happened, what to do) is the detail.
ALERT_TITLES = {
    "youtube_auth": "YouTube sign-in needs attention",
    "youtube_quota": "YouTube upload limit reached",
    "budget": "Monthly budget reached",
    "stuck_work": "Stopped work was recovered",
    "storage": "Storage is running low",
    "worker_down": "Background workers aren't responding",
    "automation_failed": "Autopilot run failed",
    "publish_failed": "A video didn't publish",
    "analytics_setup": "View data needs a Google setting",
    "image_quota": "Pictures come from the free illustrator",
}

RECENT = timedelta(days=14)
LIST_LIMIT = 25
SEVERITY_ORDER = {"error": 0, "warning": 1, "action": 2, "info": 3}


def _titles(db, script_ids) -> dict:
    ids = [sid for sid in script_ids if sid]
    if not ids:
        return {}
    return {row.id: row for row in db.scalars(select(Script).where(Script.id.in_(ids))).all()}


def _first_line(payload: dict) -> str | None:
    scenes = payload.get("scenes") or []
    first = scenes[0] if scenes and isinstance(scenes[0], dict) else {}
    return first.get("narration")


def build_inbox(db, channel: Channel) -> dict:
    now = utcnow()
    settings = channel_automation(channel)
    items: list[dict] = []
    from app.modules.control_room.planner import by_itself, goes_out_alone, stuck_slots

    alone = by_itself(db, channel)

    for alert in open_alerts(db, channel.id):
        items.append({
            "type": "alert", "id": f"alert:{alert.id}", "entity_id": str(alert.id), "severity": alert.severity,
            "title": ALERT_TITLES.get(alert.kind, alert.kind.replace("_", " ").capitalize()), "detail": alert.message,
            "created_at": iso(alert.updated_at),
            "meta": alert_out(alert),
        })

    # Videos ready for release (and approved ones whose upload never started or failed).
    review = list(db.scalars(
        select(Episode).where(Episode.channel_id == channel.id, Episode.state.in_(("qc_passed", "approved_for_upload")))
        .order_by(Episode.updated_at.asc()).limit(LIST_LIMIT)
    ).all())
    failed_jobs = {
        job.episode_id: job for job in db.scalars(
            select(PublishingJob).where(PublishingJob.channel_id == channel.id, PublishingJob.status == "failed")
        ).all()
    }
    scripts = _titles(db, [row.script_id for row in review])
    for episode in review:
        if episode.topic_id in alone:
            continue
        if episode.state == "approved_for_upload" and episode.id not in failed_jobs:
            job = db.scalar(select(PublishingJob).where(PublishingJob.episode_id == episode.id))
            if job is not None and job.status in ("uploading", "uploaded", "pending"):
                continue
        script = scripts.get(episode.script_id)
        payload = (script.payload or {}) if script else {}
        items.append({
            "type": "review_video", "id": f"video:{episode.id}", "entity_id": str(episode.id), "severity": "action",
            "title": script.title if script else "Untitled video",
            "detail": "; ".join(doubts(db, channel, episode) if made_by_schedule(db, episode) else hold_reasons(db, channel, episode)) or "Ready to publish",
            "created_at": iso(episode.updated_at),
            "link": f"/production/{episode.id}",
            "meta": {
                "episode": episode_out(episode, script.title if script else None),
                "language": payload.get("language"),
                "hook": payload.get("hook") or _first_line(payload),
                "fact_claims": payload.get("fact_claims") or [],
                "fact_review": payload.get("fact_review"),
                "qc_warnings": (episode.qc_report or {}).get("warnings") or [],
                "spoken_lines": [scene.get("narration") for scene in (payload.get("scenes") or []) if isinstance(scene, dict)][:12],
            },
        })

    # A show with its own schedule and no video booked for some of its next slots.
    from app.modules.autopilot.show_schedule import empty_slots

    for gap in empty_slots(db, channel, 7, now):
        series = db.get(Series, uuid.UUID(gap["show"]["id"]))
        if goes_out_alone(series):  # its empty times fill themselves; only the ones that cannot need a person
            broken = stuck_slots(db, channel, series.id)
            if broken:
                items.append({
                    "type": "empty_slots", "id": f"gaps:{series.id}", "entity_id": str(series.id), "severity": "action",
                    "title": f"{series.name}: {len(broken)} publish time{'s' if len(broken) != 1 else ''} without a video", "detail": broken[0].note,
                    "created_at": iso(now), "link": "/control-room?tab=production",
                    "meta": {**gap, "slots": [iso(slot.publish_at) for slot in broken]},
                })
            continue
        first = gap["slots"][0]
        items.append({
            "type": "empty_slots", "id": f"gaps:{gap['show']['id']}", "entity_id": gap["show"]["id"], "severity": "action",
            "title": f"{gap['show']['name']}: {len(gap['slots'])} slot{'s' if len(gap['slots']) != 1 else ''} with no video",
            "detail": f"{gap['rule']}. Next empty slot: {first}. Make or book a video for it.",
            "created_at": iso(now), "link": f"/shows/{gap['show']['id']}", "meta": gap,
        })

    # Draft scripts waiting for a human.
    draft_scripts = list(db.scalars(
        select(Script).where(Script.channel_id == channel.id, Script.status == "draft")
        .order_by(Script.created_at.asc()).limit(LIST_LIMIT)
    ).all())
    for script in draft_scripts:
        if script.topic_id in alone:
            continue
        payload = script.payload or {}
        items.append({
            "type": "approve_script", "id": f"script:{script.id}", "entity_id": str(script.id), "severity": "action",
            "title": script.title, "detail": f"{len(payload.get('fact_claims') or [])} fact claim(s) · {payload.get('language') or 'en'}",
            "created_at": iso(script.created_at), "link": f"/scripts/{script.id}",
            "meta": {"fact_claims": payload.get("fact_claims") or [], "language": payload.get("language")},
        })

    # Story briefs waiting for approval.
    draft_story_count = db.scalar(select(func.count()).select_from(Story).where(
        Story.channel_id == channel.id, Story.status == "draft")) or 0
    for story in db.scalars(
        select(Story).where(Story.channel_id == channel.id, Story.status == "draft")
        .order_by(Story.priority_score.desc()).limit(10)
    ).all():
        items.append({
            "type": "approve_story", "id": f"story:{story.id}", "entity_id": str(story.id), "severity": "action",
            "title": story.title, "detail": story.summary[:200] if story.summary else "",
            "created_at": iso(story.created_at), "link": f"/stories/{story.id}",
            "meta": {"flags": story.quality_flags or [], "priority": story.priority_score,
                     "language": (story.config_overrides or {}).get("language")},
        })

    # New topics: one grouped item, not one per topic.
    new_topics = list(db.scalars(
        select(TopicIdea).where(TopicIdea.channel_id == channel.id, TopicIdea.status == "new",
                                ~TopicIdea.cluster_key.like("catalog-%"))
        .order_by(TopicIdea.latest_score.desc()).limit(8)
    ).all())
    new_topic_count = db.scalar(select(func.count()).select_from(TopicIdea).where(
        TopicIdea.channel_id == channel.id, TopicIdea.status == "new", ~TopicIdea.cluster_key.like("catalog-%"))) or 0
    if new_topic_count and not (settings.enabled and settings.auto_accept_topics):
        items.append({
            "type": "triage_topics", "id": "topics:new", "entity_id": None, "severity": "info",
            "title": f"{new_topic_count} new idea(s) from research", "detail": "Accept the good ones; autopilot can do this for you.",
            "created_at": iso(new_topics[0].last_seen_at) if new_topics else iso(now), "link": "/topics?status=new",
            "meta": {"topics": [{"id": str(t.id), "title": t.title, "score": t.latest_score} for t in new_topics]},
        })

    # Failures from the last two weeks.
    failed_eps = list(db.scalars(
        select(Episode).where(Episode.channel_id == channel.id, Episode.state == "qc_failed", Episode.updated_at >= now - RECENT)
        .order_by(Episode.updated_at.desc()).limit(LIST_LIMIT)
    ).all())
    failed_job_episodes = {eid: db.get(Episode, eid) for eid in failed_jobs}
    scripts = _titles(db, [row.script_id for row in failed_eps] + [ep.script_id for ep in failed_job_episodes.values() if ep])
    for episode in failed_eps:
        script = scripts.get(episode.script_id)
        items.append({
            "type": "failed_render", "id": f"render:{episode.id}", "entity_id": str(episode.id), "severity": "error",
            "title": script.title if script else "Render failed", "detail": (episode.error or "Quality checks failed")[:300],
            "created_at": iso(episode.updated_at), "link": f"/production/{episode.id}",
            "meta": {"episode": episode_out(episode, script.title if script else None), "script_id": str(episode.script_id)},
        })
    for episode_id, job in failed_jobs.items():
        episode = failed_job_episodes.get(episode_id)
        script = scripts.get(episode.script_id) if episode else None
        items.append({
            "type": "failed_upload", "id": f"upload:{episode_id}", "entity_id": str(episode_id), "severity": "error",
            "title": script.title if script else "Upload failed", "detail": (job.error or "Upload failed")[:300],
            "created_at": iso(job.updated_at), "link": f"/production/{episode_id}",
            "meta": {"privacy": job.privacy, "scheduled_for": iso(job.scheduled_for)},
        })
    for run in db.scalars(
        select(ScriptDraftRun).where(ScriptDraftRun.channel_id == channel.id, ScriptDraftRun.status == "failed",
                                     ScriptDraftRun.updated_at >= now - timedelta(days=3))
        .order_by(ScriptDraftRun.updated_at.desc()).limit(10)
    ).all():
        topic = db.get(TopicIdea, run.topic_id)
        if topic is not None and (topic.automation or {}).get("slot"):
            continue  # made by schedule: the app goes on by itself, or says so at the publish time
        items.append({
            "type": "failed_draft", "id": f"draft:{run.id}", "entity_id": str(run.id), "severity": "warning",
            "title": "Script draft failed", "detail": (run.error or "")[:300], "created_at": iso(run.updated_at),
            "link": f"/stories/{run.story_id}" if run.story_id else f"/topics/{run.topic_id}",
            "meta": {"topic_id": str(run.topic_id), "story_id": str(run.story_id) if run.story_id else None},
        })

    items.sort(key=lambda item: (SEVERITY_ORDER.get(item["severity"], 9), item["created_at"] or ""))

    upcoming_jobs = list(db.scalars(
        select(PublishingJob).where(PublishingJob.channel_id == channel.id, PublishingJob.scheduled_for >= now)
        .order_by(PublishingJob.scheduled_for.asc()).limit(14)
    ).all())
    upcoming_eps = {job.episode_id: db.get(Episode, job.episode_id) for job in upcoming_jobs}
    upcoming_titles = _titles(db, [ep.script_id for ep in upcoming_eps.values() if ep])
    upcoming = []
    for job in upcoming_jobs:
        episode = upcoming_eps.get(job.episode_id)
        script = upcoming_titles.get(episode.script_id) if episode else None
        upcoming.append({
            "episode_id": str(job.episode_id), "scheduled_for": iso(job.scheduled_for), "status": job.status,
            "privacy": job.privacy, "title": script.title if script else None,
        })
    try:
        next_slot = iso(next_publish_slot(db, channel, now))
    except Exception:
        next_slot = None

    needs_me = sum(1 for item in items if item["type"] != "triage_topics")
    return {
        "items": items,
        "counts": {
            "needs_me": needs_me,
            "review_video": sum(1 for i in items if i["type"] == "review_video"),
            "failures": sum(1 for i in items if i["type"].startswith("failed_")),
            "alerts": sum(1 for i in items if i["type"] == "alert"),
            "draft_stories": draft_story_count,
            "new_topics": new_topic_count,
        },
        "autopilot": {
            "enabled": settings.enabled,
            "auto_publish": settings.auto_publish,
            "publish_privacy": settings.publish_privacy,
            "publish_slots_ist": settings.publish_slots_ist,
            "run_hour_ist": settings.run_hour_ist,
            "fact_check": settings.fact_check,
            "next_slot": next_slot,
        },
        "upcoming": upcoming,
        "generated_at": iso(now),
    }
