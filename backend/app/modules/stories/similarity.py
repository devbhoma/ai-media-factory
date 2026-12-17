"""Duplicate and near-duplicate detection for story ideas.

Token-set Jaccard is cheap and matches how topics are already deduplicated. Within a topic every
story shares the topic's words, so those are removed before comparing.

Across topics, titles alone miss the same premise reworded, so premises are also compared with
character-trigram cosine similarity: language-agnostic (works for Devanagari), no model download.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass, field

from app.textutil import jaccard, significant_words, tokenize

TOPIC_DUPLICATE = 0.5
TITLE_DUPLICATE = 0.8
PREMISE_DUPLICATE = 0.55
PREMISE_MIN_CHARS = 40
# Indic vowel signs and viramas are combining marks, not \w: keep them, or Hindi words fall apart into single
# letters and every Hindi premise looks alike. Dandas (U+0964/5) are punctuation.
_NON_WORD = re.compile(r"[^\w\u0900-\u0963\u0966-\u0DFF]+", re.UNICODE)


def premise_vector(text: str) -> Counter:
    """Character trigrams of the premise's significant words (stopwords would make every premise alike)."""
    words = " ".join(significant_words(text or ""))
    cleaned = " " + _NON_WORD.sub(" ", words.lower()).strip() + " "
    if len(cleaned) < PREMISE_MIN_CHARS:
        return Counter()
    return Counter(cleaned[i:i + 3] for i in range(len(cleaned) - 2))


def cosine(a: Counter, b: Counter) -> float:
    if not a or not b:
        return 0.0
    dot = sum(count * b.get(gram, 0) for gram, count in a.items())
    norm = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
    return dot / norm if norm else 0.0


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
    premise: Counter = field(default_factory=Counter)


@dataclass
class Verdict:
    duplicate: bool
    similarity: float
    similar_to: object | None
    reason: str = ""


def assess(title: str, premise: str, topic_words: set[str], known: list[Known]) -> Verdict:
    tokens = story_tokens(title, premise, topic_words)
    title_tokens = tokenize(title)
    premise_vec = premise_vector(premise)
    best, best_id, reason = 0.0, None, ""
    for item in known:
        if item.same_topic:
            score = jaccard(tokens, item.tokens)
            limit = TOPIC_DUPLICATE
        else:
            score = jaccard(title_tokens, item.title_tokens)
            limit = TITLE_DUPLICATE
            if item.premise and premise_vec:
                premise_score = cosine(premise_vec, item.premise)
                if premise_score >= PREMISE_DUPLICATE:
                    return Verdict(True, premise_score, item.id, f"Same premise as \"{item.title}\"")
                score = max(score, premise_score * TITLE_DUPLICATE / PREMISE_DUPLICATE * 0.99)
        if score > best:
            best, best_id = score, item.id
        if score >= limit:
            reason = f"Too close to \"{item.title}\""
            return Verdict(True, score, item.id, reason)
    return Verdict(False, best, best_id)
