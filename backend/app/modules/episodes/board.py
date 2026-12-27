"""The Episodes board: every piece of work on one screen, by stage.

A video used to cross five pages (Topics, Stories, Scripts, Videos, Publishing). The board shows the
whole pipeline at once: ideas waiting for a story, stories to review, scripts, videos and what was
published, with "needs you" marked. A story is the unit of an episode once it exists; a topic without
any story is an idea.
"""

from __future__ import annotations

from sqlalchemy import func, select

from app.core.time import iso
from app.models import Series, Story, TopicIdea
from app.modules.channels.service import current_channel
from app.modules.stories.service import production_stages

COLUMNS = (
    ("ideas", "Ideas"),
    ("stories", "Stories"),
    ("scripts", "Scripts"),
    ("videos", "Videos"),
    ("published", "Published"),
)
STAGE_COLUMN = {
    "not_scripted": "stories", "scripting": "scripts", "script_failed": "stories", "script_rejected": "stories",
    "script_draft": "scripts", "script_approved": "scripts", "rendering": "videos", "qc_failed": "videos",
    "ready": "videos", "published": "published",
}
STAGE_LABEL = {
    "not_scripted": "Approved, no script yet", "scripting": "Writing the script", "script_failed": "Script failed",
    "script_rejected": "Script rejected", "script_draft": "Script to review", "script_approved": "Ready to render",
    "rendering": "Rendering", "qc_failed": "Video failed checks", "ready": "Video ready", "published": "Published",
}
NEEDS_YOU = {"script_failed", "script_draft", "qc_failed", "ready"}
PER_COLUMN = 40


def build_board(db, series_id=None, *, no_show: bool = False) -> dict:
    """The pipeline of the whole channel, of one show, or (no_show) of what belongs to no show."""

    channel = current_channel(db)
    series_names = {row.id: row.name for row in db.scalars(select(Series).where(Series.channel_id == channel.id)).all()}
    columns: dict[str, list[dict]] = {key: [] for key, _ in COLUMNS}
    totals = {key: 0 for key, _ in COLUMNS}

    of_show = (TopicIdea.series_id == series_id,) if series_id else (TopicIdea.series_id.is_(None),) if no_show else ()
    in_show = (Story.topic_id.in_(select(TopicIdea.id).where(*of_show)),) if of_show else ()
    stories = list(db.scalars(
        select(Story).where(Story.channel_id == channel.id, Story.status.in_(("draft", "approved")), *in_show)
        .order_by(Story.updated_at.desc()).limit(400)
    ).all())
    topics = {row.id: row for row in db.scalars(select(TopicIdea).where(
        TopicIdea.channel_id == channel.id, TopicIdea.id.in_({s.topic_id for s in stories} or {None}))).all()} if stories else {}
    stages = production_stages(db, [s.id for s in stories])
    from app.modules.control_room.planner import by_itself

    alone = by_itself(db, channel)
    for story in stories:
        production = stages.get(story.id, {"stage": "not_scripted"})
        stage = production["stage"] if story.status == "approved" else "story_review"
        column = "stories" if stage == "story_review" else STAGE_COLUMN.get(stage, "stories")
        topic = topics.get(story.topic_id)
        totals[column] += 1
        if len(columns[column]) >= PER_COLUMN:
            continue
        columns[column].append({
            "kind": "story", "id": str(story.id), "title": story.title,
            "context": topic.title if topic else "",
            "series": series_names.get(topic.series_id) if topic and topic.series_id else None,
            "stage": stage, "stage_label": "Story to review" if stage == "story_review" else STAGE_LABEL.get(stage, stage),
            "needs_you": (stage == "story_review" or stage in NEEDS_YOU) and not (story.topic_id in alone and stage in ("ready", "script_draft")),
            "score": round(story.predicted_engagement or 0) if story.source == "ai" else None,
            "flags": len(story.quality_flags or []),
            "href": f"/episodes/{story.id}",
            "episode_id": production.get("episode_id"), "youtube_video_id": production.get("youtube_video_id"),
            "updated_at": iso(story.updated_at),
        })

    with_story = select(Story.topic_id).where(Story.channel_id == channel.id, Story.status.in_(("draft", "approved")))
    idea_filter = (TopicIdea.channel_id == channel.id, TopicIdea.status.in_(("new", "accepted")), ~TopicIdea.id.in_(with_story))
    idea_filter = (*idea_filter, *of_show)
    totals["ideas"] = db.scalar(select(func.count()).select_from(TopicIdea).where(*idea_filter)) or 0
    for topic in db.scalars(select(TopicIdea).where(*idea_filter).order_by(
            TopicIdea.status.desc(), TopicIdea.latest_score.desc(), TopicIdea.last_seen_at.desc()).limit(PER_COLUMN)).all():
        columns["ideas"].append({
            "kind": "topic", "id": str(topic.id), "title": topic.title, "context": topic.angle or "",
            "series": series_names.get(topic.series_id) if topic.series_id else None,
            "stage": topic.status, "stage_label": "Accepted: write stories" if topic.status == "accepted" else "New idea",
            "needs_you": topic.status == "new", "score": round(topic.latest_score) if topic.latest_score else None,
            "flags": 0, "href": f"/topics/{topic.id}", "episode_id": None, "youtube_video_id": None,
            "updated_at": iso(topic.last_seen_at),
        })

    return {
        "columns": [{"key": key, "label": label, "total": totals[key], "cards": columns[key],
                     "list_href": {"ideas": "/topics", "stories": "/stories", "scripts": "/scripts",
                                   "videos": "/production", "published": "/publishing"}[key]}
                    for key, label in COLUMNS],
        "needs_you": sum(1 for cards in columns.values() for card in cards if card["needs_you"]),
    }
