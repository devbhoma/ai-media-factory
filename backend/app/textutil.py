import re

_WORD = re.compile(r"[a-z0-9\u0900-\u097f]+")

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "your", "you", "are",
    "was", "were", "have", "has", "had", "but", "not", "just", "into", "about",
    "what", "when", "where", "who", "why", "how", "its", "it's", "our", "their",
    "they", "them", "his", "her", "she", "him", "did", "does", "doing", "can",
    "could", "would", "should", "will", "than", "then", "there", "here", "out",
    "off", "over", "under", "after", "before", "because", "while", "which",
    "video", "videos", "shorts", "youtube", "official", "new", "today", "watch",
    "episode", "full", "part",
}

from app.modules.safety.terms import FRANCHISE_TERMS as BLOCKLIST  # noqa: E402  (kept under its old name)

GAMING_HINTS = ("minecraft", "fortnite", "roblox", "noob vs pro", "gameplay")


def contains_devanagari(text: str) -> bool:
    return any("\u0900" <= character <= "\u097f" and character.isalpha() for character in text)


def foreign_letters(text: str) -> str:
    """Letters from neither Devanagari nor the Latin alphabet ("चारों طرف": Urdu letters in a Hindi line)."""
    return "".join(
        ch for ch in text
        if ch.isalpha() and not ("\u0900" <= ch <= "\u097f" or "\ua8e0" <= ch <= "\ua8ff" or ch.isascii()
                                 or "\u00c0" <= ch <= "\u024f")
    )


def tokenize(text: str) -> set[str]:
    return {
        word
        for word in _WORD.findall(text.lower())
        if word not in STOPWORDS and len(word) > 2
    }


def significant_words(text: str) -> list[str]:
    words: list[str] = []
    seen: set[str] = set()
    for word in _WORD.findall(text.lower()):
        if word in STOPWORDS or len(word) <= 2 or word in seen:
            continue
        seen.add(word)
        words.append(word)
    return words


def jaccard(left: set[str], right: set[str]) -> float:
    if not left and not right:
        return 1.0
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def text_similarity(left: str, right: str) -> float:
    return jaccard(tokenize(left), tokenize(right))


def _term_hits(text: str, terms, *, hindi_word_forms: bool = False) -> list[str]:
    """hindi_word_forms: a Hindi term also matches its longer forms (शराब → शराबी), for theme words."""
    lowered = text.lower()
    hits: list[str] = []
    for term in terms:
        term = term.strip().lower()
        if not term:
            continue
        if contains_devanagari(term):
            # Devanagari has no \b word boundaries; never match inside a longer word's middle.
            ending = "" if hindi_word_forms else r"(?![\u0900-\u097F])"
            if re.search(rf"(?<![\u0900-\u097F]){re.escape(term)}{ending}", lowered):
                hits.append(term)
        elif " " in term or "-" in term:
            if term in lowered:
                hits.append(term)
        elif re.search(rf"\b{re.escape(term)}\b", lowered):
            hits.append(term)
    return list(dict.fromkeys(hits))


def find_blocklist(text: str, extra_terms=()) -> list[str]:
    """Franchise, character, game and brand names (built-in list plus a channel's own terms)."""
    return _term_hits(text, tuple(BLOCKLIST) + tuple(extra_terms or ()))


def find_kids_unsafe(text: str) -> list[str]:
    from app.modules.safety.terms import KIDS_UNSAFE_TERMS

    return _term_hits(text, KIDS_UNSAFE_TERMS, hindi_word_forms=True)


def cluster_key_from_title(title: str) -> str:
    tokens = sorted(tokenize(title))
    if not tokens:
        cleaned = re.sub(r"\s+", " ", title.lower()).strip()
        return cleaned[:180]
    return " ".join(tokens[:8])


_TOKEN = re.compile(r"[\w\u0900-\u097F'-]+", re.UNICODE)
# Latin tokens acceptable inside Hindi speech text: units and a few universal abbreviations.
_LATIN_OK_IN_HINDI = frozenset({"ok", "km", "kg", "cm", "mm", "am", "pm"})


def foreign_words(text: str, language: str) -> list[str]:
    """Words written in the wrong script for the language: Latin words in Hindi (and words that mix
    both scripts, like "कैनopy"), or Devanagari in English. The narrator reads these badly."""

    found: list[str] = []
    for token in _TOKEN.findall(text or ""):
        has_dev = any("\u0900" <= ch <= "\u097f" for ch in token)
        has_lat = any(("a" <= ch.lower() <= "z") for ch in token)
        if language == "hi":
            if has_dev and has_lat:
                found.append(token)
            elif has_lat and token.lower() not in _LATIN_OK_IN_HINDI and len(token) > 1:
                found.append(token)
        elif has_dev:
            found.append(token)
    return list(dict.fromkeys(found))
