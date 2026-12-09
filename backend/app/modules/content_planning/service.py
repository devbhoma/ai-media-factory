from hashlib import sha256
from unicodedata import normalize

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.errors import AppError
from app.core.time import iso
from app.models import Episode, Script, TopicIdea
from app.modules.channels.defaults import DEFAULT_SERIES, LEGACY_SERIES
from app.modules.channels.service import current_channel


def add_topic(db, *, title: str, angle: str, series: str) -> TopicIdea:
    channel = current_channel(db)
    if series not in {*DEFAULT_SERIES, *LEGACY_SERIES}:
        raise AppError("Choose a topic category", 422)
    title = " ".join(title.split())
    key = sha256(normalize("NFKC", title).casefold().encode()).hexdigest()
    exists = db.scalar(select(TopicIdea.id).where(
        TopicIdea.channel_id == channel.id, func.lower(TopicIdea.title) == title.lower(),
    ).limit(1))
    if exists:
        raise AppError("That title is already in Topics", 409)
    topic = TopicIdea(channel_id=channel.id, title=title, angle=angle, series=series, cluster_key=f"manual-{key}")
    db.add(topic)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError("That title is already in Topics", 409) from exc
    return topic


def calendar(db) -> list[dict]:
    channel = current_channel(db)
    scripts = list(
        db.scalars(
            select(Script).where(Script.channel_id == channel.id).order_by(Script.created_at.desc())
        ).all()
    )
    episodes = {
        episode.script_id: episode
        for episode in db.scalars(select(Episode).where(Episode.channel_id == channel.id)).all()
    }
    topics = {
        topic.id: topic
        for topic in db.scalars(select(TopicIdea).where(TopicIdea.channel_id == channel.id)).all()
    }
    items = []
    for script in scripts:
        episode = episodes.get(script.id)
        topic = topics.get(script.topic_id)
        moment = episode.published_at or episode.created_at if episode else script.created_at
        items.append(
            {
                "script_id": str(script.id),
                "episode_id": str(episode.id) if episode else None,
                "topic_id": str(script.topic_id),
                "title": script.title,
                "series": (topic.series if topic else script.payload.get("series")),
                "script_status": script.status,
                "episode_state": episode.state if episode else None,
                "when": iso(moment),
            }
        )
    return items


def accept_topic(db, topic_id):
    channel = current_channel(db)
    topic = db.get(TopicIdea, topic_id, with_for_update=True, populate_existing=True)
    if topic is None or topic.channel_id != channel.id:
        raise AppError("Topic not found", 404)
    if topic.status != "new":
        raise AppError("Only a new topic can be accepted", 409)
    topic.status = "accepted"
    db.commit()
    db.refresh(topic)
    return topic


def dismiss_topic(db, topic_id):
    channel = current_channel(db)
    topic = db.get(TopicIdea, topic_id, with_for_update=True, populate_existing=True)
    if topic is None or topic.channel_id != channel.id:
        raise AppError("Topic not found", 404)
    if topic.status == "scripted":
        raise AppError("This topic already has a script", 409)
    if topic.status == "dismissed":
        return topic
    topic.status = "dismissed"
    db.commit()
    db.refresh(topic)
    return topic
