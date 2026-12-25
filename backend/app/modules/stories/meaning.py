"""Meaning-based variety: paraphrase duplicates (embeddings) and story shapes.

Word overlap misses "a monkey finds treasure" vs "an ape discovers gold" and Hindi vs English
retellings. Multilingual embeddings (Gemini `gemini-embedding-001`, 256 numbers per story) catch them.
Vectors are stored on the story/topic, so each text is embedded once. Cosine over a few hundred rows
in Python is instant; pgvector is only worth it at tens of thousands of rows.

Story shapes (conflict + resolution) are labelled by the checklist review from fixed lists, so they can be
counted: the writer is told which shapes the series used recently and a story repeating a recent shape
is ranked down. Without a Gemini key everything here is skipped and the word checks still run.
"""

from __future__ import annotations

import logging
from collections import Counter

from sqlalchemy import select

from app.integrations.llm import LLMError, gemini_embed
from app.models import Story

logger = logging.getLogger(__name__)

# Calibrated loosely: paraphrases score ~0.9+, different stories in the same niche ~0.6-0.8.
DUPLICATE_ACROSS_TOPICS = 0.88
DUPLICATE_SAME_TOPIC = 0.92
# Retellings of one canon (a show about the Ramayan) share names and tone by design; a different topic is a
# different episode, so only a near-copy counts as a duplicate across topics.
DUPLICATE_ACROSS_TOPICS_CANON = 0.95
BACKFILL_LIMIT = 200
BATCH = 100

CONFLICTS = (
    "lost_and_found", "rivalry", "fear_to_overcome", "mistake_and_fix", "mystery", "help_someone", "contest",
    "misunderstanding", "learning_a_skill", "sharing", "rescue", "plan_goes_wrong", "curiosity", "other",
)
RESOLUTIONS = (
    "teamwork", "cleverness", "kindness", "honesty", "practice", "apology", "surprise_twist", "bravery",
    "asking_for_help", "patience", "other",
)
RECENT_SHAPES = 8
REPEAT_PENALTY = 12.0


def embedder(settings):
    """texts -> vectors, or None when no key (or the feature is off)."""

    if not settings.gemini_api_key or not settings.embedding_model:
        return None

    def embed(texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH):
            vectors.extend(gemini_embed(settings.gemini_api_key, settings.embedding_model, texts[start:start + BATCH]))
        return vectors

    return embed


def story_text(title: str, summary: str = "", concept: str = "") -> str:
    return " ".join(part.strip() for part in (title, summary, concept) if part and part.strip())[:1500]


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))  # stored vectors are normalised


def ensure_story_vectors(db, channel_id, embed, *, limit: int = BACKFILL_LIMIT) -> int:
    """Embed recent stories that have no vector yet (older rows, or made while offline)."""

    rows = db.scalars(
        select(Story).where(Story.channel_id == channel_id, Story.embedding.is_(None), Story.status != "rejected")
        .order_by(Story.created_at.desc()).limit(limit)
    ).all()
    if not rows:
        return 0
    vectors = embed([story_text(r.title, r.summary, r.concept) for r in rows])
    for row, vector in zip(rows, vectors):
        row.embedding = vector
    db.flush()
    return len(rows)


def known_vectors(db, channel_id, topic_id) -> list[tuple]:
    """(story id, title, vector, same topic) for the channel's stories that have a vector."""

    rows = db.execute(
        select(Story.id, Story.title, Story.embedding, Story.topic_id)
        .where(Story.channel_id == channel_id, Story.embedding.is_not(None), Story.status != "rejected")
        .order_by(Story.created_at.desc()).limit(600)
    ).all()
    return [(sid, title, vec, tid == topic_id) for sid, title, vec, tid in rows if vec]


def closest(vector: list[float], known: list[tuple]) -> tuple[float, object, str, bool]:
    best = (0.0, None, "", False)
    for sid, title, other, same_topic in known:
        score = cosine(vector, other)
        if score > best[0]:
            best = (score, sid, title, same_topic)
    return best


def is_duplicate(score: float, same_topic: bool, canon: bool = False) -> bool:
    across = DUPLICATE_ACROSS_TOPICS_CANON if canon else DUPLICATE_ACROSS_TOPICS
    return score >= (DUPLICATE_SAME_TOPIC if same_topic else across)


def screen_briefs(db, channel_id, topic_id, briefs: list[dict], embed, *, canon: bool = False) -> tuple[list[dict], int]:
    """Drop briefs that mean the same as a known story or an earlier brief. Attaches `_embedding`.

    Returns (kept briefs, dropped count). Any embedding failure keeps every brief (the word checks ran already)."""

    if embed is None or not briefs:
        return briefs, 0
    try:
        ensure_story_vectors(db, channel_id, embed)
        vectors = embed([story_text(b["title"], b.get("summary", ""), b.get("concept", "")) for b in briefs])
    except (LLMError, ValueError) as exc:
        logger.warning("Meaning check unavailable: %s", exc)
        return briefs, 0
    known = known_vectors(db, channel_id, topic_id)
    kept, dropped = [], 0
    for brief, vector in zip(briefs, vectors):
        score, sid, title, same_topic = closest(vector, known)
        if is_duplicate(score, same_topic, canon):
            dropped += 1
            logger.info("Dropped story %r: means the same as %r (%.2f)", brief["title"], title, score)
            continue
        brief["_embedding"] = vector
        brief["_meaning"] = {"closest": title, "similarity": round(score, 3)}
        kept.append(brief)
        known.append((None, brief["title"], vector, True))
    return kept, dropped


# --- shapes ---------------------------------------------------------------------------------------

def normalize_shape(raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    conflict = str(raw.get("conflict") or "").strip().lower().replace(" ", "_")
    resolution = str(raw.get("resolution") or "").strip().lower().replace(" ", "_")
    if conflict not in CONFLICTS:
        conflict = "other"
    if resolution not in RESOLUTIONS:
        resolution = "other"
    return {"conflict": conflict, "resolution": resolution, "twist": str(raw.get("twist") or "")[:120]}


def recent_shapes(db, channel_id, series_id=None, *, limit: int = RECENT_SHAPES) -> list[dict]:
    from app.models import TopicIdea

    query = select(Story.shape).where(Story.channel_id == channel_id, Story.shape.is_not(None), Story.status != "rejected")
    if series_id is not None:
        query = query.join(TopicIdea, TopicIdea.id == Story.topic_id).where(TopicIdea.series_id == series_id)
    rows = db.scalars(query.order_by(Story.created_at.desc()).limit(limit)).all()
    return [row for row in rows if isinstance(row, dict)]


def overused(shapes: list[dict]) -> list[str]:
    """Shapes to avoid: any conflict+resolution pair used twice recently, and the latest one."""

    pairs = Counter(f"{s.get('conflict')}+{s.get('resolution')}" for s in shapes)
    avoid = [pair for pair, n in pairs.items() if n >= 2]
    if shapes:
        latest = f"{shapes[0].get('conflict')}+{shapes[0].get('resolution')}"
        if latest not in avoid:
            avoid.append(latest)
    return avoid


def repeats_recent(shape: dict | None, shapes: list[dict], window: int = 3) -> bool:
    if not shape or shape.get("conflict") == "other":
        return False
    pair = (shape.get("conflict"), shape.get("resolution"))
    return any((s.get("conflict"), s.get("resolution")) == pair for s in shapes[:window])


# --- topics ---------------------------------------------------------------------------------------

TOPIC_DUPLICATE = 0.90


def screen_topics(db, channel_id, candidates: list[dict], embed) -> list[dict]:
    """Mark candidate topics ({title, angle}) that mean the same as an existing topic or an earlier candidate.

    Adds `vector`, `duplicate_of` (title or None) to each candidate. Without embeddings nothing is marked."""

    from app.models import TopicIdea

    if embed is None or not candidates:
        return candidates
    try:
        missing = db.scalars(
            select(TopicIdea).where(TopicIdea.channel_id == channel_id, TopicIdea.embedding.is_(None))
            .order_by(TopicIdea.first_seen_at.desc()).limit(BACKFILL_LIMIT)
        ).all()
        if missing:
            for row, vector in zip(missing, embed([f"{r.title} {r.angle or ''}"[:600] for r in missing])):
                row.embedding = vector
            db.flush()
        vectors = embed([f"{c['title']} {c.get('angle', '')}"[:600] for c in candidates])
    except (LLMError, ValueError) as exc:
        logger.warning("Topic meaning check unavailable: %s", exc)
        return candidates
    known = [(row.title, row.embedding) for row in db.scalars(
        select(TopicIdea).where(TopicIdea.channel_id == channel_id, TopicIdea.embedding.is_not(None))
        .order_by(TopicIdea.first_seen_at.desc()).limit(600)
    ).all()]
    for candidate, vector in zip(candidates, vectors):
        candidate["vector"] = vector
        best_title, best = None, 0.0
        for title, other in known:
            score = cosine(vector, other)
            if score > best:
                best_title, best = title, score
        candidate["duplicate_of"] = best_title if best >= TOPIC_DUPLICATE else None
        if not candidate["duplicate_of"]:
            known.append((candidate["title"], vector))
    return candidates
