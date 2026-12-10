"""Duplicate and near-duplicate detection for story ideas.

Token-set Jaccard is cheap and matches how topics are already deduplicated. Within a topic every
story shares the topic's words, so those are removed before comparing.
"""

from dataclasses import dataclass

from app.textutil import jaccard, tokenize

TOPIC_DUPLICATE = 0.5
TITLE_DUPLICATE = 0.8


def story_tokens(title: str, premise: str, topic_words: set[str]) -> set[str]:
    return tokenize(f"{title} {premise}") - topic_words


def fingerprint(title: str) -> str:
    return " ".join(sorted(tokenize(title)))[:200]


@dataclass
class Known:
    id: object
    title: str
    tokens: set[str]
    title_tokens: set[str]
    same_topic: bool


@dataclass
class Verdict:
    duplicate: bool
    similarity: float
    similar_to: object | None
    reason: str = ""


def assess(title: str, premise: str, topic_words: set[str], known: list[Known]) -> Verdict:
    tokens = story_tokens(title, premise, topic_words)
    title_tokens = tokenize(title)
    best, best_id, reason = 0.0, None, ""
    for item in known:
        if item.same_topic:
            score = jaccard(tokens, item.tokens)
            limit = TOPIC_DUPLICATE
        else:
            score = jaccard(title_tokens, item.title_tokens)
            limit = TITLE_DUPLICATE
        if score > best:
            best, best_id = score, item.id
        if score >= limit:
            reason = f"Too close to \"{item.title}\""
            return Verdict(True, score, item.id, reason)
    return Verdict(False, best, best_id)
