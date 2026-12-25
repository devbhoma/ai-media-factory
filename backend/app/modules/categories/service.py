import json
import uuid
from collections import defaultdict

from pydantic import ValidationError
from sqlalchemy import func, select

from app.core.errors import AppError
from app.core.time import utcnow
from app.integrations.llm import extract_json, llm_cost, maybe_llm
from app.models import Category, Channel, TopicCategory, TopicIdea
from app.modules.content_config.schema import ContentConfig
from app.modules.content_library.taxonomy import root_slug_for_series, series_for_root, slugify
from app.modules.costs.service import record_usage
from app.textutil import find_blocklist, tokenize

CONTENT_TYPES = {"entertainment", "education", "factual", "fiction", "interactive", "mixed"}


class CategoryIndex:
    """In-memory view of one channel's category tree. The tree is small enough to load whole."""

    def __init__(self, rows: list[Category]):
        self.by_id: dict[uuid.UUID, Category] = {row.id: row for row in rows}
        self.children: dict[uuid.UUID | None, list[Category]] = defaultdict(list)
        for row in rows:
            self.children[row.parent_id].append(row)
        for siblings in self.children.values():
            siblings.sort(key=lambda row: (row.sort_order, row.name.lower()))
        self.by_slug = {row.slug: row for row in rows}

    @classmethod
    def load(cls, db, channel_id: uuid.UUID) -> "CategoryIndex":
        return cls(list(db.scalars(select(Category).where(Category.channel_id == channel_id)).all()))

    def ancestors(self, category_id: uuid.UUID | None) -> list[Category]:
        chain: list[Category] = []
        seen: set[uuid.UUID] = set()
        current = self.by_id.get(category_id) if category_id else None
        while current is not None and current.id not in seen:
            chain.append(current)
            seen.add(current.id)
            current = self.by_id.get(current.parent_id) if current.parent_id else None
        return list(reversed(chain))

    def root(self, category_id: uuid.UUID | None) -> Category | None:
        chain = self.ancestors(category_id)
        return chain[0] if chain else None

    def descendants(self, category_id: uuid.UUID) -> list[Category]:
        found: list[Category] = []
        stack = list(self.children.get(category_id, []))
        while stack:
            node = stack.pop()
            found.append(node)
            stack.extend(self.children.get(node.id, []))
        return found

    def subtree_ids(self, category_id: uuid.UUID) -> set[uuid.UUID]:
        return {category_id, *(row.id for row in self.descendants(category_id))}

    def path_names(self, category_id: uuid.UUID | None) -> list[str]:
        return [row.name for row in self.ancestors(category_id)]

    def is_active(self, category_id: uuid.UUID | None) -> bool:
        chain = self.ancestors(category_id)
        return bool(chain) and all(row.status == "active" for row in chain)

    def automation_allowed(self, category_id: uuid.UUID | None) -> bool:
        chain = self.ancestors(category_id)
        if not chain:
            return True
        return all(row.status == "active" and row.automation_enabled for row in chain)

    def root_for_series(self, series: str | None) -> Category | None:
        slug = root_slug_for_series(series)
        return self.by_slug.get(slug) if slug else None

    def series_for(self, category_id: uuid.UUID | None, default: str = "what_if") -> str:
        root = self.root(category_id)
        return series_for_root(root.slug if root else None, default)

    def match(self, title: str, series: str | None = None) -> Category | None:
        """Deepest active category whose whole name appears in the title, else the series root."""

        words = _stems(tokenize(title))
        best: Category | None = None
        best_rank = (-1, -1)
        for row in self.by_id.values():
            if row.status != "active" or row.parent_id is None:
                continue
            name_words = _stems(tokenize(row.name))
            if not name_words or not name_words <= words:
                continue
            rank = (row.depth, len(name_words))
            if rank > best_rank:
                best, best_rank = row, rank
        return best or self.root_for_series(series)


def _stems(words: set[str]) -> set[str]:
    return {word[:-1] if len(word) > 4 and word.endswith("s") else word for word in words}


def category_out(row: Category, index: CategoryIndex, topic_counts: dict | None = None, performance: dict | None = None) -> dict:
    return {
        "id": str(row.id),
        "parent_id": str(row.parent_id) if row.parent_id else None,
        "name": row.name,
        "slug": row.slug,
        "depth": row.depth,
        "sort_order": row.sort_order,
        "description": row.description or "",
        "content_type": row.content_type,
        "is_evergreen": row.is_evergreen,
        "status": row.status,
        "automation_enabled": row.automation_enabled,
        "preferences": row.preferences or {},
        "source": row.source,
        "path": index.path_names(row.id),
        "topic_count": (topic_counts or {}).get(row.id, 0),
        "performance": (performance or {}).get(str(row.id)),
    }


def topic_counts(db, channel_id: uuid.UUID) -> dict:
    rows = db.execute(
        select(TopicIdea.category_id, func.count())
        .where(
            TopicIdea.channel_id == channel_id,
            TopicIdea.category_id.is_not(None),
            TopicIdea.status != "dismissed",
        )
        .group_by(TopicIdea.category_id)
    ).all()
    return {category_id: count for category_id, count in rows}


def get_category(db, channel_id: uuid.UUID, category_id: uuid.UUID) -> Category:
    row = db.get(Category, category_id)
    if row is None or row.channel_id != channel_id:
        raise AppError("Category not found", 404)
    return row


def _validate_fields(payload: dict) -> dict:
    cleaned: dict = {}
    if "name" in payload and payload["name"] is not None:
        name = " ".join(str(payload["name"]).split())[:120]
        if len(name) < 2:
            raise AppError("Give the category a name", 422)
        if find_blocklist(name):
            raise AppError("Category names cannot use protected brand or franchise names", 422)
        cleaned["name"] = name
    if payload.get("description") is not None:
        cleaned["description"] = str(payload["description"])[:1000]
    if payload.get("content_type") is not None:
        if payload["content_type"] not in CONTENT_TYPES:
            raise AppError(f"Content type must be one of: {', '.join(sorted(CONTENT_TYPES))}", 422)
        cleaned["content_type"] = payload["content_type"]
    for flag in ("is_evergreen", "automation_enabled"):
        if payload.get(flag) is not None:
            cleaned[flag] = bool(payload[flag])
    if payload.get("sort_order") is not None:
        cleaned["sort_order"] = int(payload["sort_order"])
    if payload.get("preferences") is not None:
        try:
            cleaned["preferences"] = ContentConfig.model_validate(payload["preferences"]).layer()
        except ValidationError as exc:
            raise AppError(_first_error(exc), 422) from exc
    return cleaned


def _first_error(exc: ValidationError) -> str:
    errors = exc.errors(include_url=False, include_input=False, include_context=False)
    return errors[0]["msg"].removeprefix("Value error, ") if errors else "Invalid settings"


def create_category(db, channel: Channel, payload: dict, *, source: str = "manual") -> Category:
    fields = _validate_fields(payload)
    if "name" not in fields:
        raise AppError("Give the category a name", 422)
    index = CategoryIndex.load(db, channel.id)
    parent = None
    if payload.get("parent_id"):
        parent = index.by_id.get(uuid.UUID(str(payload["parent_id"])))
        if parent is None:
            raise AppError("Parent category not found", 404)
        if parent.status != "active":
            raise AppError("Restore the parent category before adding to it", 409)
    slug = f"{parent.slug}/{slugify(fields['name'])}" if parent else slugify(fields["name"])
    if slug in index.by_slug:
        raise AppError("A category with that name already exists here", 409)
    siblings = index.children.get(parent.id if parent else None, [])
    row = Category(
        channel_id=channel.id,
        parent_id=parent.id if parent else None,
        slug=slug,
        depth=(parent.depth + 1) if parent else 0,
        sort_order=fields.pop("sort_order", max((s.sort_order for s in siblings), default=0) + 1),
        content_type=fields.pop("content_type", parent.content_type if parent else "entertainment"),
        is_evergreen=fields.pop("is_evergreen", parent.is_evergreen if parent else True),
        source=source,
        **fields,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update_category(db, channel: Channel, category_id: uuid.UUID, payload: dict) -> Category:
    row = get_category(db, channel.id, category_id)
    fields = _validate_fields(payload)
    index = CategoryIndex.load(db, channel.id)
    move = "parent_id" in payload
    new_parent = row.parent_id
    if move:
        new_parent = uuid.UUID(str(payload["parent_id"])) if payload["parent_id"] else None
        if new_parent is not None:
            if new_parent in index.subtree_ids(row.id):
                raise AppError("A category cannot move inside itself", 409)
            if new_parent not in index.by_id:
                raise AppError("Parent category not found", 404)
    for key, value in fields.items():
        setattr(row, key, value)
    if move or "name" in fields:
        parent = index.by_id.get(new_parent) if new_parent else None
        slug = f"{parent.slug}/{slugify(row.name)}" if parent else slugify(row.name)
        clash = index.by_slug.get(slug)
        if clash is not None and clash.id != row.id:
            raise AppError("A category with that name already exists here", 409)
        _reslug(index, row, parent, slug)
    row.updated_at = utcnow()
    db.commit()
    db.refresh(row)
    return row


def _reslug(index: CategoryIndex, row: Category, parent: Category | None, slug: str) -> None:
    old_prefix = row.slug
    depth_shift = ((parent.depth + 1) if parent else 0) - row.depth
    row.parent_id = parent.id if parent else None
    row.slug = slug
    row.depth += depth_shift
    for child in index.descendants(row.id):
        child.slug = slug + child.slug[len(old_prefix):]
        child.depth += depth_shift


def set_status(db, channel: Channel, category_id: uuid.UUID, status: str) -> Category:
    row = get_category(db, channel.id, category_id)
    index = CategoryIndex.load(db, channel.id)
    if status == "active" and row.parent_id and index.by_id[row.parent_id].status != "active":
        raise AppError("Restore the parent category first", 409)
    now = utcnow()
    for node in [row, *index.descendants(row.id)]:
        node.status = status
        node.updated_at = now
    db.commit()
    db.refresh(row)
    return row


def set_topic_categories(db, topic: TopicIdea, related_ids: list) -> None:
    wanted = {uuid.UUID(str(value)) for value in related_ids or []}
    wanted.discard(topic.category_id)
    valid = set(db.scalars(
        select(Category.id).where(Category.channel_id == topic.channel_id, Category.id.in_(wanted))
    ).all()) if wanted else set()
    if wanted - valid:
        raise AppError("Related category not found", 404)
    existing = {row.category_id: row for row in db.scalars(
        select(TopicCategory).where(TopicCategory.topic_id == topic.id)
    ).all()}
    for category_id, row in existing.items():
        if category_id not in valid:
            db.delete(row)
    for category_id in valid - set(existing):
        db.add(TopicCategory(topic_id=topic.id, category_id=category_id))


def related_category_map(db, topic_ids: list) -> dict:
    if not topic_ids:
        return {}
    result: dict = defaultdict(list)
    for row in db.scalars(select(TopicCategory).where(TopicCategory.topic_id.in_(topic_ids))).all():
        result[row.topic_id].append(row.category_id)
    return result


SUGGEST_SYSTEM = (
    "You design YouTube content taxonomies for an original animated-shorts channel. Return a JSON array only. "
    "Each item has name (2-5 words, Title Case), description (one sentence), rationale (why a broad YouTube audience "
    "would watch it). Suggest specific, distinct subcategories that are not already listed. "
    "Never use trademarked games, franchises, characters, or brands."
)

DISCOVER_SYSTEM = (
    "You extend a YouTube content taxonomy using trend titles and channel performance. Return a JSON array only. "
    "Each item has parent_path (an existing category path from the list, joined with ' > '), name (2-5 words), "
    "description, rationale. Propose only categories that are missing from the tree and that the trends or the "
    "performance data support. Never use trademarked games, franchises, characters, or brands."
)

_FALLBACK_PATTERNS = ("{name} Challenges", "Funny {name}", "{name} Facts", "{name} Stories", "{name} Comparisons", "{name} Mysteries")


def suggest_children(db, channel: Channel, category_id: uuid.UUID, *, count: int = 6, llm="auto") -> dict:
    row = get_category(db, channel.id, category_id)
    index = CategoryIndex.load(db, channel.id)
    existing = {child.name.lower() for child in index.children.get(row.id, [])}
    trend_titles = [
        title for title in db.scalars(
            select(TopicIdea.title)
            .where(TopicIdea.channel_id == channel.id, TopicIdea.category_id.in_(index.subtree_ids(row.id)))
            .order_by(TopicIdea.latest_score.desc())
            .limit(20)
        ).all()
    ]
    model = maybe_llm("category") if llm == "auto" else llm
    if model is None:
        suggestions = [
            {
                "name": pattern.format(name=row.name)[:120],
                "description": f"Template suggestion under {row.name}. Configure a writing model for tailored ideas.",
                "rationale": "Generated without a writing model.",
            }
            for pattern in _FALLBACK_PATTERNS
        ]
        source = "template"
    else:
        try:
            result = model.complete(
                SUGGEST_SYSTEM,
                json.dumps({
                    "category_path": " > ".join(index.path_names(row.id)),
                    "existing_subcategories": sorted(existing),
                    "topics_in_category": trend_titles,
                    "count": count,
                }),
            )
        finally:
            close = getattr(model, "close", None)
            if close:
                close()
        record_usage(
            db, channel_id=channel.id, provider=getattr(result, "provider", "openai"), operation="category_suggest",
            units=result.input_tokens + result.output_tokens,
            estimated_cost_usd=llm_cost(result.input_tokens, result.output_tokens, getattr(result, "provider", None), result.model),
            detail={"model": result.model, "category_id": str(row.id)},
        )
        db.commit()
        suggestions = _clean_suggestions(result.text)
        source = "ai"
    filtered = [
        item for item in suggestions
        if item["name"].lower() not in existing and not find_blocklist(item["name"])
    ][:count]
    return {"category_id": str(row.id), "source": source, "suggestions": filtered}


def discover_categories(db, channel: Channel, *, llm="auto", performance: list[dict] | None = None) -> dict:
    model = maybe_llm("category") if llm == "auto" else llm
    if model is None:
        return {"source": "none", "suggestions": [], "note": "Configure a writing model to discover new categories."}
    index = CategoryIndex.load(db, channel.id)
    paths = [" > ".join(index.path_names(row.id)) for row in index.by_id.values() if row.depth <= 1 and row.status == "active"]
    trends = list(db.scalars(
        select(TopicIdea.title)
        .where(TopicIdea.channel_id == channel.id, TopicIdea.cluster_key.not_like("manual-%"))
        .order_by(TopicIdea.last_seen_at.desc())
        .limit(40)
    ).all())
    try:
        result = model.complete(
            DISCOVER_SYSTEM,
            json.dumps({"tree": sorted(paths), "trend_titles": trends, "performance": performance or [], "count": 8}),
        )
    finally:
        close = getattr(model, "close", None)
        if close:
            close()
    record_usage(
        db, channel_id=channel.id, provider=getattr(result, "provider", "openai"), operation="category_discover",
        units=result.input_tokens + result.output_tokens,
        estimated_cost_usd=llm_cost(result.input_tokens, result.output_tokens, getattr(result, "provider", None), result.model),
        detail={"model": result.model},
    )
    db.commit()
    by_path = {" > ".join(index.path_names(row.id)).lower(): row for row in index.by_id.values()}
    suggestions = []
    for item in _clean_suggestions(result.text, keep=("parent_path",)):
        parent = by_path.get(str(item.get("parent_path", "")).lower())
        if parent is None:
            continue
        existing = {child.name.lower() for child in index.children.get(parent.id, [])}
        if item["name"].lower() in existing or find_blocklist(item["name"]):
            continue
        suggestions.append({**item, "parent_id": str(parent.id), "parent_path": index.path_names(parent.id)})
    return {"source": "ai", "suggestions": suggestions}


def _clean_suggestions(text: str, keep: tuple[str, ...] = ()) -> list[dict]:
    try:
        parsed = extract_json(text)
    except (ValueError, json.JSONDecodeError):
        return []
    if isinstance(parsed, dict):
        parsed = parsed.get("suggestions") or [parsed]
    cleaned = []
    for item in parsed if isinstance(parsed, list) else []:
        if not isinstance(item, dict) or not str(item.get("name") or "").strip():
            continue
        entry = {
            "name": " ".join(str(item["name"]).split())[:120],
            "description": str(item.get("description") or "")[:400],
            "rationale": str(item.get("rationale") or "")[:400],
        }
        for key in keep:
            entry[key] = item.get(key)
        cleaned.append(entry)
    return cleaned
