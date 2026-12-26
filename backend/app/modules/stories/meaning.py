"""Meaning-based variety: paraphrase duplicates (embeddings) and story shapes.

Word overlap misses "a monkey finds treasure" vs "an ape discovers gold" and Hindi vs English
retellings. Multilingual embeddings (Gemini `gemini-embedding-001`, 256 numbers per story) catch them.
Vectors are stored on the story/topic, so each text is embedded once. Cosine over a few hundred rows
in Python is instant; pgvector is only worth it at tens of thousands of rows.

Story shapes (conflict + resolution) are labelled by the checklist review from fixed lists, so they can be
counted: the writer is told which shapes the series used recently and a story repeating a recent shape
is ranked down.

A channel that reviews its stories on this Mac asks the local text model instead (`local_judge`, `same_stories`).
With neither, the meaning checks are skipped and the word checks still run.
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


SAME_STORY_SYSTEM = (
    "You check new episode ideas for a YouTube show against episodes that already exist. Two are the SAME STORY when a "
    "viewer who saw one would say 'I have seen this already': the same main event happens to the same people, even if the "
    "title, words or language differ, or one tells only a part of the other. Sharing characters, a place, a theme or a "
    "moral is NOT enough. A new idea with no event of its own (only praise of someone's qualities) is not the same story as "
    "anything. Return one JSON object only: {\"checks\": [{\"new\": number, \"main_event\": what happens in it, at most 6 words, "
    "\"closest\": number of the closest existing episode or 0, "
    "\"same_story\": true or false}]}, one entry per new idea."
)
KNOWN_FOR_JUDGE = 60
# In the guidance of a story run: the owner picked this very story, so it is not compared with other episodes.
OWNER_CHOSE = "Tell exactly this story"


def local_judge():
    """The Mac's own text model when this channel reviews stories with it, else None. The caller closes it."""
    from app.integrations.llm import maybe_llm

    model = maybe_llm("story.review")
    if getattr(model, "provider", "") == "ollama":
        return model
    if model is not None:
        model.close()
    return None


def same_stories(model, new: list[dict], known: list[dict]) -> dict[int, str]:
    """{position in new: title of the existing or earlier new story it repeats}. Items are {title, text}.

    A small model reads both sides; vectors from it would not separate a retelling from a shared theme."""
    import json

    from app.integrations.llm import extract_json

    if not new or not known:
        return {}
    known = known[:KNOWN_FOR_JUDGE]
    line = lambda number, row: f"{number}. {row['title']}: {' '.join((row.get('text') or '').split())[:260]}"
    prompt = json.dumps({"existing_episodes": [line(i + 1, row) for i, row in enumerate(known)],
                         "new_ideas": [line(i + 1, row) for i, row in enumerate(new)]}, ensure_ascii=False)
    reply = extract_json(model.complete(SAME_STORY_SYSTEM, prompt, temperature=0.1).text)
    checks = reply.get("checks") if isinstance(reply, dict) else reply
    found: dict[int, str] = {}
    for check in checks if isinstance(checks, list) else []:
        try:
            at, closest_at = int(check["new"]) - 1, int(check["closest"]) - 1
        except (KeyError, TypeError, ValueError):
            continue
        if check.get("same_story") is True and 0 <= at < len(new) and 0 <= closest_at < len(known):
            found[at] = known[closest_at]["title"]
    return found


def show_stories(db, channel_id, series_id, *, not_topic=None) -> list[dict]:
    """{title, text} of every episode this show has or plans, newest first: its story when written, else the idea."""
    from app.models import TopicIdea

    topics = db.scalars(select(TopicIdea).where(
        TopicIdea.channel_id == channel_id, TopicIdea.series_id == series_id, TopicIdea.status != "dismissed",
        *([TopicIdea.id != not_topic] if not_topic else []),
    ).order_by(TopicIdea.first_seen_at.desc()).limit(KNOWN_FOR_JUDGE)).all()
    told = {topic_id: summary for topic_id, summary in db.execute(
        select(Story.topic_id, Story.summary).where(Story.topic_id.in_([t.id for t in topics]), Story.status != "rejected")
        .order_by(Story.created_at)).all() if summary}
    return [{"title": t.title, "text": told.get(t.id) or t.angle or t.description or ""} for t in topics]


def repeats(db, channel_id, series_id, new: list[dict], *, topic_id=None) -> dict[int, str] | None:
    """{position: repeated title} from the local model, or None when it is not in use or could not answer."""

    judge = local_judge()
    if judge is None:
        return None
    try:
        known = show_stories(db, channel_id, series_id, not_topic=topic_id)
        if topic_id is not None:  # stories for one idea: also unlike the ones already written for it
            known = [{"title": title, "text": summary or ""} for title, summary in db.execute(
                select(Story.title, Story.summary).where(Story.topic_id == topic_id, Story.status != "rejected")).all()] + known
        return same_stories(judge, new, known)
    except (LLMError, ValueError, TypeError) as exc:
        logger.warning("Repeated-story check unavailable: %s", exc)
        return None
    finally:
        judge.close()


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


def screen_briefs(db, channel_id, topic_id, briefs: list[dict], embed, *, canon: bool = False,
                  series_id=None, owner_chose: bool = False) -> tuple[list[dict], int]:
    """Drop briefs that mean the same as a known story or an earlier brief. Attaches `_embedding`.

    Returns (kept briefs, dropped count). Any embedding failure keeps every brief (the word checks ran already)."""

    if not briefs:
        return briefs, 0
    found = None if owner_chose else repeats(
        db, channel_id, series_id, [{"title": b["title"], "text": b.get("summary") or ""} for b in briefs], topic_id=topic_id)
    if found is not None:
        for at, title in found.items():
            logger.info("Dropped story %r: tells the same story as %r", briefs[at]["title"], title)
        return [brief for at, brief in enumerate(briefs) if at not in found], len(found)
    if embed is None:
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


def screen_topics(db, channel_id, candidates: list[dict], embed, *, series_id=None) -> list[dict]:
    """Mark candidate topics ({title, angle}) that mean the same as an existing topic or an earlier candidate.

    Adds `vector`, `duplicate_of` (title or None) to each candidate. Without embeddings nothing is marked."""

    from app.models import TopicIdea

    if not candidates:
        return candidates
    found = repeats(db, channel_id, series_id, [{"title": c["title"], "text": c.get("angle") or ""} for c in candidates])
    if found is not None:
        for at, candidate in enumerate(candidates):
            candidate["duplicate_of"] = found.get(at)
        return candidates
    if embed is None:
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
