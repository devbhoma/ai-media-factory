"""One episode is a chain: idea (topic) -> story -> script -> video -> publish.

The studio has a page for each link. This module answers "where is this video?" for any id in the chain,
so every page can show the same header (show, episode number, stage rail), and it tells list rows which
show they belong to so lists can be filtered by show.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.core.errors import AppError
from app.core.time import iso
from app.models import ContentTemplate, Episode, PublishingJob, Script, Series, Story, TopicIdea

KINDS = ("topic", "story", "script", "episode")
STAGES = (("idea", "Idea"), ("story", "Story"), ("script", "Script"), ("video", "Video"), ("publish", "Publish"))
VIDEO_DONE = {"qc_passed", "approved_for_upload", "scheduled", "public", "unlisted", "private"}
VIDEO_BAD = {"qc_failed", "failed"}


def show_map(db, topic_ids) -> dict[uuid.UUID, dict]:
    """{topic id: {"id", "name"}} for the topics that belong to a show."""

    ids = {tid for tid in topic_ids if tid}
    if not ids:
        return {}
    rows = db.execute(
        select(TopicIdea.id, Series.id, Series.name)
        .join(Series, Series.id == TopicIdea.series_id)
        .where(TopicIdea.id.in_(ids))
    ).all()
    return {topic_id: {"id": str(series_id), "name": name} for topic_id, series_id, name in rows}


def attach_show(db, rows: list[dict], topic_key: str = "topic_id") -> list[dict]:
    """Add a "show" ({id, name} or None) to every row that has a topic id. Mutates and returns the rows."""

    shows = show_map(db, [_as_uuid(row.get(topic_key)) for row in rows])
    for row in rows:
        row["show"] = shows.get(_as_uuid(row.get(topic_key)))
    return rows


def topics_of_show(series_id: uuid.UUID):
    """A sub-select of the topic ids in a show, for list filters."""

    return select(TopicIdea.id).where(TopicIdea.series_id == series_id)


def _as_uuid(value) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError):
        return None


def build_chain(db, channel_id: uuid.UUID, kind: str, item_id: uuid.UUID) -> dict:
    if kind not in KINDS:
        raise AppError(f"Unknown kind {kind!r}", 404)
    topic = story = script = episode = None
    if kind == "episode":
        episode = db.get(Episode, item_id)
        script = db.get(Script, episode.script_id) if episode else None
    elif kind == "script":
        script = db.get(Script, item_id)
        episode = db.scalars(select(Episode).where(Episode.script_id == item_id)).first() if script else None
    elif kind == "story":
        story = db.get(Story, item_id)
    else:
        topic = db.get(TopicIdea, item_id)
    if script is not None and script.channel_id == channel_id and story is None and script.story_id:
        story = db.get(Story, script.story_id)
    if topic is None:
        topic_id = (episode or script or story).topic_id if (episode or script or story) else None
        topic = db.get(TopicIdea, topic_id) if topic_id else None
    if topic is None or topic.channel_id != channel_id:
        raise AppError("Not found", 404)
    if story is None:
        stories = db.scalars(select(Story).where(Story.topic_id == topic.id, Story.status != "archived")
                             .order_by(Story.created_at.desc())).all()
        with_script = [s for s in stories if db.scalars(select(Script.id).where(Script.story_id == s.id)).first()]
        story = (with_script or stories or [None])[0]
    if script is None and story is not None:
        script = db.scalars(select(Script).where(Script.story_id == story.id).order_by(Script.created_at.desc())).first()
    if episode is None and script is not None:
        episode = db.scalars(select(Episode).where(Episode.script_id == script.id)).first()
    job = db.scalars(select(PublishingJob).where(PublishingJob.episode_id == episode.id)
                     .order_by(PublishingJob.created_at.desc())).first() if episode else None
    series = db.get(Series, topic.series_id) if topic.series_id else None

    number = None
    if series is not None and script is not None:
        order = db.scalars(select(Script.id).join(TopicIdea, TopicIdea.id == Script.topic_id)
                           .where(TopicIdea.series_id == series.id).order_by(Script.created_at, Script.id)).all()
        number = order.index(script.id) + 1 if script.id in order else None

    template_id = ((story.config_overrides or {}).get("template_id") if story else None) or topic.template_id \
        or (series.template_id if series else None)
    template = db.get(ContentTemplate, _as_uuid(template_id)) if _as_uuid(template_id) else None

    stages = _stages(topic, story, script, episode, job)
    return {
        "show": {"id": str(series.id), "name": series.name} if series else None,
        "episode_no": number,
        "title": (script.title if script else None) or (story.title if story else None) or topic.title,
        "template": {"id": str(template.id), "name": template.name} if template else None,
        "slot": iso(job.scheduled_for) if job and job.scheduled_for else None,
        "ids": {"topic": str(topic.id), "story": str(story.id) if story else None,
                "script": str(script.id) if script else None, "episode": str(episode.id) if episode else None},
        "stages": stages,
        "current": next((s["key"] for s in stages if s["state"] in ("attention", "current")), None),
    }


def _stages(topic, story, script, episode, job) -> list[dict]:
    def stage(key, state, href, note=""):
        label = dict(STAGES)[key]
        return {"key": key, "label": label, "state": state, "href": href, "note": note}

    idea_state = "done" if (story or topic.status in ("accepted", "scripted")) else ("todo" if topic.status == "dismissed" else "attention")
    if story is None:
        story_state = "todo"
    elif story.status in ("approved",):
        story_state = "done"
    else:
        story_state = "attention"
    if script is None:
        script_state = "todo"
    elif script.status == "approved":
        script_state = "done"
    elif script.status in ("rejected",):
        script_state = "attention"
    else:
        script_state = "attention"
    if episode is None:
        video_state = "todo"
    elif episode.state in VIDEO_DONE:
        video_state = "done" if episode.state != "qc_passed" else "attention"
    elif episode.state in VIDEO_BAD:
        video_state = "attention"
    else:
        video_state = "current"
    if job is None:
        publish_state = "todo"
    elif job.status == "uploaded":
        publish_state = "done"
    elif job.status == "failed":
        publish_state = "attention"
    else:
        publish_state = "current"
    return [
        stage("idea", idea_state, f"/topics/{topic.id}", topic.status),
        stage("story", story_state, f"/stories/{story.id}" if story else f"/topics/{topic.id}", story.status if story else ""),
        stage("script", script_state, f"/scripts/{script.id}" if script else (f"/stories/{story.id}" if story else f"/topics/{topic.id}"),
              script.status if script else ""),
        stage("video", video_state, f"/production/{episode.id}" if episode else (f"/scripts/{script.id}" if script else f"/topics/{topic.id}"),
              episode.state if episode else ""),
        stage("publish", publish_state, f"/production/{episode.id}" if episode else f"/topics/{topic.id}",
              (iso(job.scheduled_for) if job and job.scheduled_for else (job.status if job else ""))),
    ]
