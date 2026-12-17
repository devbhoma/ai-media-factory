"""A second model checks every story brief against a fixed checklist.

The writer used to grade its own stories ("engagement_estimate"), which says little. A separate,
cheaper call now checks each brief for what makes a Short work and what this channel can produce:
a fast hook, few places, one lesson, kid safety, drawable content, the series cast, originality.
The checklist decides most of the score, so the ranking is explainable.
"""

from __future__ import annotations

import json
import logging

from app.integrations.llm import LLMError, extract_json, llm_cost

logger = logging.getLogger(__name__)

CHECKS = ("hook_fast", "places_ok", "one_lesson", "kid_safe", "drawable", "on_cast", "original", "on_brief")
CHECK_LABELS = {
    "hook_fast": "hook grabs attention in 2 seconds",
    "places_ok": "at most two places",
    "one_lesson": "one clear lesson or payoff",
    "kid_safe": "safe for kids",
    "drawable": "uses only what the renderer can draw",
    "on_cast": "uses the series cast",
    "original": "original idea",
    "on_brief": "tells the story the topic asked for",
}

from app.modules.stories.meaning import CONFLICTS, RESOLUTIONS, normalize_shape

REVIEW_SYSTEM = (
    "You review story briefs for a YouTube Shorts channel before any is produced. Be strict and honest. "
    "Return a JSON array only, one object per brief in the same order: {index, hook_fast, places_ok, one_lesson, "
    "kid_safe, drawable, on_cast, original, on_brief, score, note}. The checks are booleans: hook_fast = the spoken hook makes a "
    "viewer stay within 2 seconds; places_ok = the story needs at most two places; one_lesson = one clear lesson or "
    "payoff; kid_safe = false only for real harm: injury, blood or death shown, genuine horror, cruelty, romance, "
    "or a dangerous act a child could copy; cartoon peril, silly or friendly monsters, villains who are foiled, "
    "chases and slapstick are kid_safe (always true-or-false, even for adult channels); drawable = when a drawable list is given, every character body, object and vehicle the story needs is in "
    "it, and every place too when the list has places (no places list = any place can be painted; true when no list "
    "is given); on_cast = when a cast is given, the recurring characters are that "
    "cast (true when no cast is given); original = not a copy of a known story, film, game or franchise; on_brief = when a topic is given, the "
    "brief tells the situation and joke the topic asks for (same people, same problem, same kind of payoff), not a "
    "different idea that only shares a word with it (true when no topic is given). "
    "score = 0-100, how well this would hold a viewer to the end compared with typical Shorts. note = one short "
    "sentence: the main weakness, or what makes it strong. Also add shape = {conflict, resolution, twist}: conflict is "
    "one of " + ", ".join(CONFLICTS) + "; resolution is one of " + ", ".join(RESOLUTIONS) + "; twist = a few words "
    "for the surprise, or empty."
)


def review_briefs(model, briefs: list[dict], *, made_for_kids: bool, cast: list[str], drawable: dict | None,
                  on_usage=None, topic: dict | None = None) -> list[dict] | None:
    """Per-brief review dicts (same order), or None when the review could not run."""

    if not briefs:
        return []
    payload = {
        "made_for_kids": made_for_kids,
        "cast": cast,
        "drawable": drawable,
        "topic": topic,
        "briefs": [
            {"index": i, "title": b["title"], "hook": b["hook"], "summary": b["summary"], "setting": b["setting"],
             "beats": b["progression"], "ending": b["ending"],
             "characters": [f"{c['name']} ({c['kind']}): {c['description'][:120]}" for c in b["characters"]]}
            for i, b in enumerate(briefs)
        ],
    }
    try:
        result = model.complete(REVIEW_SYSTEM, json.dumps(payload, ensure_ascii=False))
    except LLMError as exc:
        logger.warning("Story review unavailable: %s", exc.message)
        return None
    if on_usage:
        on_usage(result, llm_cost(result.input_tokens, result.output_tokens, getattr(result, "provider", None), result.model))
    try:
        items = extract_json(result.text)
    except (ValueError, TypeError):
        logger.warning("Story review reply could not be read")
        return None
    if isinstance(items, dict):
        items = items.get("reviews") or [items]
    by_index = {}
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict) and isinstance(item.get("index"), (int, float)):
            by_index[int(item["index"])] = item
    reviews = []
    for i in range(len(briefs)):
        item = by_index.get(i)
        reviews.append(normalize_review(item) if item else None)
    return reviews


def normalize_review(item: dict) -> dict:
    checks = {name: bool(item.get(name, True)) for name in CHECKS}
    try:
        score = max(0.0, min(100.0, float(item.get("score") or 0)))
    except (TypeError, ValueError):
        score = 0.0
    passed = sum(checks.values())
    # The checklist carries most of the weight; the reviewer's own number breaks ties.
    combined = round(0.65 * (passed / len(CHECKS)) * 100 + 0.35 * score, 1)
    return {
        "checks": checks,
        "failed": [CHECK_LABELS[name] for name, ok in checks.items() if not ok],
        "reviewer_score": score,
        "score": combined,
        "note": str(item.get("note") or "")[:300],
        "shape": normalize_shape(item.get("shape")),
    }


def review_flags(review: dict | None, *, made_for_kids: bool) -> list[str]:
    if not review:
        return []
    flags = []
    if not review["checks"]["kid_safe"] and made_for_kids:
        flags.append("kids:reviewer")
    for name in ("drawable", "on_cast", "original", "on_brief"):
        if not review["checks"][name]:
            flags.append(f"review:{name}")
    return flags
