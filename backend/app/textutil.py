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

BLOCKLIST = (
    "mickey mouse",
    "peppa pig",
    "tom and jerry",
    "spider-man",
    "spiderman",
    "harry potter",
    "star wars",
    "paw patrol",
    "cocomelon",
    "spongebob",
    "minecraft",
    "fortnite",
    "pokemon",
    "nintendo",
    "disney",
    "marvel",
    "batman",
    "mario",
    "bluey",
    "minions",
)

GAMING_HINTS = ("minecraft", "fortnite", "roblox", "noob vs pro", "gameplay")


def contains_devanagari(text: str) -> bool:
    return any("\u0900" <= character <= "\u097f" and character.isalpha() for character in text)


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


def find_blocklist(text: str) -> list[str]:
    lowered = text.lower()
    hits: list[str] = []
    for term in BLOCKLIST:
        if " " in term or "-" in term:
            if term in lowered:
                hits.append(term)
            continue
        if re.search(rf"\b{re.escape(term)}\b", lowered):
            hits.append(term)
    return hits


def cluster_key_from_title(title: str) -> str:
    tokens = sorted(tokenize(title))
    if not tokens:
        cleaned = re.sub(r"\s+", " ", title.lower()).strip()
        return cleaned[:180]
    return " ".join(tokens[:8])
