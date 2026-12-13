import uuid
from collections import defaultdict
from hashlib import sha256
from unicodedata import normalize

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.errors import AppError
from app.core.time import iso, utcnow
from app.models import ContentTemplate, Episode, Script, Story, TopicIdea
from app.modules.categories.service import CategoryIndex, related_category_map, set_topic_categories
from app.modules.channels.defaults import DEFAULT_SERIES, LEGACY_SERIES
from app.modules.channels.service import current_channel
from app.modules.content_config.schema import TopicAutomation
from app.modules.content_config.service import parse_config
from app.textutil import find_blocklist, jaccard, tokenize

SIMILAR_TOPIC = 0.75
PUBLISHED = ("uploaded_private", "unlisted", "scheduled", "public")


def add_topic(
    db,
    *,
    title: str,
    angle: str = "",
    series: str | None = None,
    description: str | None = None,
    category_id: uuid.UUID | None = None,
    related_category_ids: list | None = None,
    keywords: list | None = None,
    template_id: uuid.UUID | None = None,
    config: dict | None = None,
    automation: dict | None = None,
    accept: bool = False,
    allow_similar: bool = False,
) -> TopicIdea:
    channel = current_channel(db)
    index = CategoryIndex.load(db, channel.id) if category_id else None
    if category_id is not None:
        category = index.by_id.get(category_id)
        if category is None:
            raise AppError("Category not found", 404)
        if category.status != "active":
            raise AppError("Choose an active category", 409)
        series = series or index.series_for(category_id)
    series = series or "what_if"
    if series not in {*DEFAULT_SERIES, *LEGACY_SERIES}:
        raise AppError("Choose a topic category", 422)
    title = " ".join(title.split())
    if find_blocklist(title):
        raise AppError("Topic names cannot use protected brand, game, or character names", 422)
    key = sha256(normalize("NFKC", title).casefold().encode()).hexdigest()
    exists = db.scalar(select(TopicIdea.id).where(
        TopicIdea.channel_id == channel.id, func.lower(TopicIdea.title) == title.lower(),
    ).limit(1))
    if exists:
        raise AppError("That title is already in Topics", 409)
    if not allow_similar:
        _reject_similar(db, channel.id, title)
    topic = TopicIdea(
        channel_id=channel.id, title=title, angle=angle or "", series=series, cluster_key=f"manual-{key}",
        status="accepted" if accept else "new",
        category_id=category_id,
        description=(description or "")[:4000],
        keywords=_clean_keywords(keywords),
        template_id=_template_id(db, channel.id, template_id),
        config=parse_config(config) if config else {},
        automation=TopicAutomation.model_validate(automation or {}).model_dump(),
    )
    db.add(topic)
    try:
        db.flush()
        if related_category_ids:
            set_topic_categories(db, topic, related_category_ids)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError("That title is already in Topics", 409) from exc
    return topic


def _stems(text: str) -> set[str]:
    """Topic words with simple plural endings folded, so "Adventure" matches "Adventures"."""
    return {word[:-1] if word.endswith("s") and not word.endswith("ss") and len(word) > 3 else word for word in tokenize(text)}


def _reject_similar(db, channel_id: uuid.UUID, title: str, exclude: uuid.UUID | None = None) -> None:
    mine = _stems(title)
    for topic_id, other in db.execute(select(TopicIdea.id, TopicIdea.title).where(
        TopicIdea.channel_id == channel_id, TopicIdea.status != "dismissed",
    )).all():
        if topic_id != exclude and jaccard(mine, _stems(other)) >= SIMILAR_TOPIC:
            raise AppError(f"Very similar to the existing topic \"{other}\". Add stories to it instead.", 409)


def _clean_keywords(keywords) -> list[str]:
    cleaned: list[str] = []
    for keyword in keywords or []:
        item = " ".join(str(keyword).split())[:80]
        if item and item.lower() not in {k.lower() for k in cleaned}:
            cleaned.append(item)
    return cleaned[:25]


def _template_id(db, channel_id: uuid.UUID, template_id) -> uuid.UUID | None:
    if not template_id:
        return None
    template = db.get(ContentTemplate, uuid.UUID(str(template_id)))
    if template is None or template.channel_id != channel_id:
        raise AppError("Content profile not found", 404)
    return template.id


def update_topic(db, topic_id: uuid.UUID, payload: dict) -> TopicIdea:
    channel = current_channel(db)
    topic = db.get(TopicIdea, topic_id)
    if topic is None or topic.channel_id != channel.id:
        raise AppError("Topic not found", 404)
    if payload.get("title") is not None:
        title = " ".join(str(payload["title"]).split())
        if len(title) < 3:
            raise AppError("Give the topic a title", 422)
        if find_blocklist(title):
            raise AppError("Topic names cannot use protected brand, game, or character names", 422)
        if title.lower() != topic.title.lower():
            clash = db.scalar(select(TopicIdea.id).where(
                TopicIdea.channel_id == channel.id, func.lower(TopicIdea.title) == title.lower(), TopicIdea.id != topic.id,
            ))
            if clash:
                raise AppError("That title is already in Topics", 409)
        topic.title = title[:300]
    if payload.get("angle") is not None:
        topic.angle = str(payload["angle"])[:1000]
    if payload.get("description") is not None:
        topic.description = str(payload["description"])[:4000]
    if payload.get("keywords") is not None:
        topic.keywords = _clean_keywords(payload["keywords"])
    if "category_id" in payload:
        if payload["category_id"]:
            index = CategoryIndex.load(db, channel.id)
            category_id = uuid.UUID(str(payload["category_id"]))
            if category_id not in index.by_id:
                raise AppError("Category not found", 404)
            topic.category_id = category_id
            topic.series = index.series_for(category_id, topic.series or "what_if")
        else:
            topic.category_id = None
    if payload.get("related_category_ids") is not None:
        set_topic_categories(db, topic, payload["related_category_ids"])
    if "template_id" in payload:
        topic.template_id = _template_id(db, channel.id, payload["template_id"])
    if payload.get("config") is not None:
        topic.config = parse_config(payload["config"])
    if payload.get("automation") is not None:
        merged = {**(topic.automation or {}), **payload["automation"]}
        topic.automation = TopicAutomation.model_validate(merged).model_dump()
    topic.last_seen_at = topic.last_seen_at or utcnow()
    db.commit()
    db.refresh(topic)
    return topic


def topic_stats(db, channel_id: uuid.UUID, topic_ids: list) -> dict:
    if not topic_ids:
        return {}
    stats: dict = defaultdict(lambda: {
        "stories_total": 0, "stories_draft": 0, "stories_approved": 0, "stories_rejected": 0,
        "scripts": 0, "published": 0,
    })
    for topic_id, status, count in db.execute(
        select(Story.topic_id, Story.status, func.count())
        .where(Story.topic_id.in_(topic_ids), Story.status != "archived")
        .group_by(Story.topic_id, Story.status)
    ).all():
        entry = stats[topic_id]
        entry["stories_total"] += count
        if f"stories_{status}" in entry:
            entry[f"stories_{status}"] += count
    for topic_id, count in db.execute(
        select(Script.topic_id, func.count()).where(Script.topic_id.in_(topic_ids)).group_by(Script.topic_id)
    ).all():
        stats[topic_id]["scripts"] = count
    for topic_id, count in db.execute(
        select(Episode.topic_id, func.count())
        .where(Episode.topic_id.in_(topic_ids), Episode.state.in_(PUBLISHED))
        .group_by(Episode.topic_id)
    ).all():
        stats[topic_id]["published"] = count
    return {topic_id: dict(stats[topic_id]) for topic_id in topic_ids}


def enrich_topics(db, channel_id: uuid.UUID, topics: list[TopicIdea], topic_out) -> list[dict]:
    """topic_out plus category path, story counts and measured performance, in a few batched queries."""

    from app.modules.analytics.rollups import rollup_map

    index = CategoryIndex.load(db, channel_id)
    ids = [topic.id for topic in topics]
    stats = topic_stats(db, channel_id, ids)
    related = related_category_map(db, ids)
    performance = rollup_map(db, channel_id, "topic")
    templates = {row.id: row.name for row in db.scalars(select(ContentTemplate).where(ContentTemplate.channel_id == channel_id)).all()}
    result = []
    for topic in topics:
        item = topic_out(topic)
        perf = performance.get(str(topic.id))
        item.update({
            "category_path": index.path_names(topic.category_id),
            "related_categories": [
                {"id": str(category_id), "path": index.path_names(category_id)} for category_id in related.get(topic.id, [])
            ],
            "template_name": templates.get(topic.template_id) if topic.template_id else None,
            "stats": stats.get(topic.id, {}),
            "performance": {
                "videos": perf.sample_count,
                "avg_views": perf.metrics.get("avg_views"),
                "avg_view_percentage": perf.metrics.get("avg_view_percentage"),
                "basis": "actual",
            } if perf else None,
        })
        result.append(item)
    return result


def topic_history(db, topic_id: uuid.UUID) -> list[dict]:
    channel = current_channel(db)
    topic = db.get(TopicIdea, topic_id)
    if topic is None or topic.channel_id != channel.id:
        raise AppError("Topic not found", 404)
    scripts = list(db.scalars(select(Script).where(Script.topic_id == topic.id).order_by(Script.created_at.desc())).all())
    episodes = {row.script_id: row for row in db.scalars(select(Episode).where(Episode.topic_id == topic.id)).all()}
    stories = {row.id: row.title for row in db.scalars(select(Story).where(Story.topic_id == topic.id)).all()}
    return [
        {
            "script_id": str(script.id),
            "story_id": str(script.story_id) if script.story_id else None,
            "story_title": stories.get(script.story_id),
            "title": script.title,
            "version": script.version or 1,
            "script_status": script.status,
            "video_type": script.video_type,
            "episode_id": str(episodes[script.id].id) if script.id in episodes else None,
            "episode_state": episodes[script.id].state if script.id in episodes else None,
            "youtube_video_id": episodes[script.id].youtube_video_id if script.id in episodes else None,
            "published_at": iso(episodes[script.id].published_at) if script.id in episodes else None,
            "created_at": iso(script.created_at),
        }
        for script in scripts
    ]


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


def restore_topic(db, topic_id):
    """Undo a dismissal: the topic goes back to the triage list."""

    channel = current_channel(db)
    topic = db.get(TopicIdea, topic_id, with_for_update=True, populate_existing=True)
    if topic is None or topic.channel_id != channel.id:
        raise AppError("Topic not found", 404)
    if topic.status != "dismissed":
        raise AppError("Only a dismissed topic can be restored", 409)
    topic.status = "new"
    db.commit()
    db.refresh(topic)
    return topic
