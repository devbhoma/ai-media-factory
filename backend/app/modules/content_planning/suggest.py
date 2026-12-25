"""Draft a topic title and description from the categories a user picked."""

import json
import re
import uuid
import zlib

from sqlalchemy import select

from app.core.errors import AppError
from app.integrations.llm import extract_json, llm_cost, maybe_llm
from app.models import Category, TopicIdea
from app.modules.categories.service import CategoryIndex
from app.modules.channels.service import current_channel
from app.modules.costs.service import record_usage
from app.textutil import find_blocklist, jaccard

from app.modules.content_planning.service import SIMILAR_TOPIC, _stems

SUGGEST_TOPIC_SYSTEM = (
    "You plan topics for an original animated YouTube Shorts channel. A topic is a reusable theme that many "
    "different short stories can be written under, so it must be broad enough for dozens of stories yet specific "
    "to the given categories. Return a JSON array only, with {count} items. Each item has: title (3-8 words, Title "
    "Case, catchy, no clickbait punctuation), description (2-3 sentences: what stories under this topic are about, "
    "their tone, and what makes them worth watching), keywords (3-6 lowercase search phrases). Every title must be "
    "clearly different from the existing topics listed. Never use trademarked games, franchises, characters, brands "
    "or real people."
)

PATTERNS = {
    "fiction": (
        "{leaf} Adventures", "Unlikely Heroes of {leaf}", "When {leaf} Goes Wrong", "Wild {leaf} Stories",
        "{leaf} Showdowns", "Tiny Underdogs in {leaf}", "Funny {leaf} Mishaps", "{leaf} Gone Wild",
    ),
    "education": (
        "{leaf} Explained in 60 Seconds", "Surprising {leaf} Facts", "How {leaf} Really Works",
        "The Hidden Science of {leaf}", "{leaf}: Myths vs Facts", "Things Nobody Tells You About {leaf}",
    ),
    "interactive": (
        "Can You Survive {leaf}?", "{leaf}: Guess Before the End", "Pick Your Path Through {leaf}",
        "Spot the Twist in {leaf}", "Would You Rather: {leaf}",
    ),
}
PATTERNS["entertainment"] = PATTERNS["fiction"]
PATTERNS["factual"] = PATTERNS["education"]
PATTERNS["mixed"] = PATTERNS["fiction"][:4] + PATTERNS["education"][:3]

TONE = {
    "fiction": "playful, surprising stories with a clear hook, a rising problem and a twist ending",
    "entertainment": "playful, surprising stories with a clear hook, a rising problem and a twist ending",
    "education": "fast, visual explainers that teach one surprising idea per video",
    "factual": "fast, visual explainers that teach one surprising idea per video",
    "interactive": "stories that invite viewers to guess, choose or predict before the reveal",
    "mixed": "story-driven shorts that mix entertainment with one memorable fact",
}


OPENERS = {
    "fiction": "Original short stories about",
    "entertainment": "Original short stories about",
    "education": "Short explainers about",
    "factual": "Short explainers about",
    "interactive": "Interactive shorts built around",
    "mixed": "Story-led shorts about",
}


def _short_name(row: Category) -> str:
    """'Gaming & Game-inspired Stories' -> 'Gaming'; keeps subcategory names as they are."""
    name = re.sub(r"\s+(Stories|Content|Videos)$", "", row.name).strip()
    if row.depth == 0 and " & " in name:
        name = name.split(" & ")[0].strip()
    return name or row.name


def _selected(index: CategoryIndex, category_id: uuid.UUID, related_ids: list) -> tuple[Category, list[Category]]:
    primary = index.by_id.get(category_id)
    if primary is None:
        raise AppError("Category not found", 404)
    if not index.is_active(primary.id):
        raise AppError("Choose an active category", 409)
    related = []
    for raw in related_ids or []:
        row = index.by_id.get(uuid.UUID(str(raw)))
        if row is not None and row.id != primary.id and index.is_active(row.id):
            related.append(row)
    return primary, related[:4]


def _content_type(index: CategoryIndex, row: Category) -> str:
    root = index.root(row.id)
    kind = (row.content_type or (root.content_type if root else None) or "entertainment")
    return kind if kind in PATTERNS else "entertainment"


def _too_close(title: str, taken: list[str]) -> bool:
    mine = _stems(title)
    return title.lower() in {t.lower() for t in taken} or any(jaccard(mine, _stems(other)) >= SIMILAR_TOPIC for other in taken)


def _fallback(index: CategoryIndex, primary: Category, related: list[Category], variant: int, taken: list[str], count: int) -> list[dict]:
    kind = _content_type(index, primary)
    path = index.path_names(primary.id)
    leaf = _short_name(primary)
    parent = path[-2] if len(path) > 1 else None
    patterns = list(PATTERNS[kind])
    if related:
        patterns = [f"{{leaf}} Meets {_short_name(related[0])}"] + patterns
    seed = zlib.crc32(primary.slug.encode("utf-8"))
    results: list[dict] = []
    for step in range(len(patterns) * 2):
        pattern = patterns[(seed + variant + step) % len(patterns)]
        title = pattern.format(leaf=leaf)[:120]
        if _too_close(title, taken + [item["title"] for item in results]):
            continue
        context = f" within {parent}" if parent else ""
        extra = f" They borrow ideas from {', '.join(_short_name(row) for row in related)}." if related else ""
        detail = f" {primary.description.strip()}" if primary.description else ""
        results.append({
            "title": title,
            "description": (
                f"{OPENERS[kind]} {leaf}{context}.{detail} Expect {TONE[kind]}.{extra} "
                "Every story uses its own characters and setting, so the topic can be reused many times."
            ).replace("..", "."),
            "keywords": [leaf.lower()] + ([parent.lower()] if parent else []) + [_short_name(row).lower() for row in related][:3],
        })
        if len(results) >= count:
            break
    return results


def _clean(text: str, taken: list[str]) -> list[dict]:
    try:
        parsed = extract_json(text)
    except (ValueError, json.JSONDecodeError):
        return []
    if isinstance(parsed, dict):
        parsed = parsed.get("topics") or parsed.get("suggestions") or [parsed]
    results: list[dict] = []
    for item in parsed if isinstance(parsed, list) else []:
        if not isinstance(item, dict):
            continue
        title = " ".join(str(item.get("title") or "").split())[:120]
        description = " ".join(str(item.get("description") or "").split())[:1500]
        if len(title) < 3 or find_blocklist(f"{title} {description}"):
            continue
        if _too_close(title, taken + [row["title"] for row in results]):
            continue
        keywords = [" ".join(str(k).split())[:60] for k in item.get("keywords") or [] if str(k).strip()][:6]
        results.append({"title": title, "description": description, "keywords": keywords})
    return results


def suggest_topic(
    db,
    *,
    category_id: uuid.UUID,
    related_category_ids: list | None = None,
    variant: int = 0,
    avoid: list[str] | None = None,
    count: int = 3,
    llm="auto",
) -> dict:
    """Return a few title/description drafts for the chosen categories, unlike any existing topic."""

    channel = current_channel(db)
    index = CategoryIndex.load(db, channel.id)
    primary, related = _selected(index, category_id, related_category_ids or [])
    existing = list(db.scalars(select(TopicIdea.title).where(
        TopicIdea.channel_id == channel.id, TopicIdea.status != "dismissed",
    )).all())
    taken = existing + [str(title) for title in (avoid or [])][:30]

    model = maybe_llm("topic.suggest") if llm == "auto" else llm
    suggestions: list[dict] = []
    source = "template"
    if model is not None:
        siblings = [
            title for title in db.scalars(select(TopicIdea.title).where(
                TopicIdea.channel_id == channel.id, TopicIdea.category_id.in_(index.subtree_ids(primary.id)),
            ).limit(40)).all()
        ]
        try:
            result = model.complete(
                SUGGEST_TOPIC_SYSTEM.format(count=count + 1),
                json.dumps({
                    "category_path": " > ".join(index.path_names(primary.id)),
                    "category_description": primary.description or "",
                    "related_categories": [" > ".join(index.path_names(row.id)) for row in related],
                    "content_type": _content_type(index, primary),
                    "existing_topics_in_category": siblings,
                    "avoid_titles": [str(title) for title in (avoid or [])][:30],
                }),
            )
            record_usage(
                db, channel_id=channel.id, provider=getattr(result, "provider", "openai"), operation="topic_suggest",
                units=result.input_tokens + result.output_tokens,
                estimated_cost_usd=llm_cost(result.input_tokens, result.output_tokens, getattr(result, "provider", None), result.model),
                detail={"model": result.model, "category_id": str(primary.id)},
            )
            db.commit()
            suggestions = _clean(result.text, taken)[:count]
            source = "ai"
        except AppError:
            raise
        except Exception:  # the writing model is optional here; fall back to patterns
            suggestions = []
        finally:
            close = getattr(model, "close", None)
            if close:
                close()
    if not suggestions:
        suggestions = _fallback(index, primary, related, variant, taken, count)
        source = "template"
    if not suggestions:
        raise AppError("Every idea for this category is already a topic. Pick a more specific subcategory.", 409)
    return {
        "category_id": str(primary.id),
        "category_path": index.path_names(primary.id),
        "source": source,
        "suggestions": suggestions,
    }
