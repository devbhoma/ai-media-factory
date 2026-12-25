"""Idempotent upgrade of Phase 1 data: category tree, topic categories, and a Story for every script."""

import logging

from sqlalchemy import select

from app.core.time import utcnow
from app.models import Category, Channel, Script, Story, TopicIdea
from app.modules.categories.service import CategoryIndex
from app.modules.content_config.service import ensure_starter_templates
from app.modules.content_library.taxonomy import ROOT_META, parse_taxonomy, walk

logger = logging.getLogger(__name__)


def seed_categories(db, channel: Channel) -> int:
    """Give a new channel the starter tree. A channel that already has categories keeps exactly those, so the
    ones its owner removed do not come back at the next start."""

    if db.scalar(select(Category.id).where(Category.channel_id == channel.id).limit(1)):
        return 0
    existing: set[str] = set()
    ids: dict[str, object] = {}
    added = 0
    now = utcnow()
    for root in parse_taxonomy():
        content_type, evergreen, _series = ROOT_META[root.root_number]
        for node in walk([root]):
            if node.slug in existing:
                continue
            parent_slug = node.slug.rsplit("/", 1)[0] if "/" in node.slug else None
            parent_id = ids.get(parent_slug) if parent_slug else None
            if parent_slug and parent_id is None:
                continue
            row = Category(
                channel_id=channel.id, parent_id=parent_id, name=node.name, slug=node.slug, depth=node.depth,
                sort_order=node.sort_order, content_type=content_type, is_evergreen=evergreen, source="seed",
                preferences={}, created_at=now, updated_at=now,
            )
            db.add(row)
            db.flush()
            ids[node.slug] = row.id
            existing.add(node.slug)
            added += 1
    db.commit()
    return added


def map_topic_categories(db, channel: Channel) -> int:
    index = CategoryIndex.load(db, channel.id)
    mapped = 0
    for topic in db.scalars(select(TopicIdea).where(
        TopicIdea.channel_id == channel.id, TopicIdea.category_id.is_(None),
    )).all():
        category = index.match(topic.title, topic.series)
        if category is not None:
            topic.category_id = category.id
            mapped += 1
    db.commit()
    return mapped


def backfill_stories(db, channel: Channel) -> int:
    """Every Phase 1 script becomes the single story of its topic's history."""

    created = 0
    for script in db.scalars(select(Script).where(
        Script.channel_id == channel.id, Script.story_id.is_(None),
    ).order_by(Script.created_at.asc())).all():
        payload = script.payload or {}
        arc = payload.get("story_arc") or {}
        scenes = payload.get("scenes") or []
        story = Story(
            channel_id=channel.id,
            topic_id=script.topic_id,
            status="rejected" if script.status == "rejected" else "approved",
            source="legacy",
            title=(script.title or payload.get("title") or "Untitled story")[:300],
            summary=str(payload.get("description") or "")[:1200],
            hook=str(payload.get("hook") or "")[:300],
            characters=[
                {"name": c.get("name", ""), "kind": "custom", "description": c.get("appearance_prompt") or "", "role": c.get("role") or ""}
                for c in payload.get("characters") or [] if isinstance(c, dict) and c.get("name")
            ],
            setting=str(arc.get("introduction") or "")[:600],
            progression=[str(scene.get("narration") or "")[:300] for scene in scenes if isinstance(scene, dict)][:8],
            conflict=str(arc.get("development") or "")[:600],
            climax=str(arc.get("climax") or "")[:600],
            ending=str(payload.get("ending") or "")[:600],
            estimated_duration_s=int(payload.get("duration_target_seconds") or 40),
            content_nature="factual" if payload.get("fact_claims") else "fiction",
            production_style={}, config_overrides={}, quality_flags=[], score_breakdown={},
            approved_at=script.created_at,
            created_at=script.created_at,
            updated_at=script.updated_at or script.created_at,
        )
        db.add(story)
        db.flush()
        script.story_id = story.id
        script.version = 1
        created += 1
    db.commit()
    return created


def ensure_content_library(db, channel: Channel | None = None) -> dict:
    if channel is None:
        channel = db.scalars(select(Channel).order_by(Channel.created_at.asc())).first()
    if channel is None:
        return {}
    result = {
        "categories_added": seed_categories(db, channel),
        "topics_mapped": map_topic_categories(db, channel),
        "stories_backfilled": backfill_stories(db, channel),
        "templates_added": ensure_starter_templates(db, channel),
    }
    if any(result.values()):
        logger.info("content library upgrade: %s", result)
    return result
