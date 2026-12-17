"""Find which cast member a script character is, however the writer spelled the name.

Scripts call the same person "Ravi", "Ravi bhaiya", "Ravi ji" or "रवि". Matching only the exact name let
such a character slip past the cast lock and be drawn (and voiced) as a stranger. Matching goes from the
most to the least certain signal, and an ambiguous loose match (two cast members fit) matches nobody.
"""

from __future__ import annotations

import re
import unicodedata

# Forms of address that are not part of the name (Hindi, Hinglish, English).
HONORIFICS = {
    "bhaiya", "bhaiyya", "bhai", "didi", "di", "ji", "jee", "uncle", "aunty", "auntie", "chacha", "chachi",
    "mama", "mami", "dada", "dadi", "nana", "nani", "kaka", "kaki", "baba", "beta", "sir", "madam", "maam",
    "mr", "mrs", "ms", "miss", "dr", "master", "little", "old", "grandpa", "grandma",
    "भैया", "भइया", "भाई", "दीदी", "जी", "चाचा", "चाची", "मामा", "मामी", "दादा", "दादी", "नाना", "नानी",
    "काका", "काकी", "बाबा", "बेटा", "अंकल", "आंटी", "सर", "मैडम",
}

# Devanagari letters -> a rough Latin consonant skeleton (vowels and vowel signs are dropped).
_DEVA = {
    "क": "k", "ख": "k", "ग": "g", "घ": "g", "ङ": "n", "च": "c", "छ": "c", "ज": "j", "झ": "j", "ञ": "n",
    "ट": "t", "ठ": "t", "ड": "d", "ढ": "d", "ण": "n", "त": "t", "थ": "t", "द": "d", "ध": "d", "न": "n",
    "प": "p", "फ": "p", "ब": "b", "भ": "b", "म": "m", "य": "y", "र": "r", "ल": "l", "व": "v", "श": "s",
    "ष": "s", "स": "s", "ह": "h", "ं": "n", "ँ": "n", "ळ": "l",
}
_DEVA_NUKTA = {"ड": "r", "ढ": "r", "ज": "j", "फ": "p", "क": "k", "ख": "k", "ग": "g"}
_LATIN_PAIRS = (("ch", "c"), ("sh", "s"), ("kh", "k"), ("gh", "g"), ("th", "t"), ("dh", "d"), ("ph", "p"),
                ("bh", "b"), ("jh", "j"), ("ck", "k"), ("w", "v"), ("z", "j"), ("f", "p"), ("q", "k"), ("x", "ks"))


def normalize(name: str) -> str:
    """Lower case, no punctuation, single spaces (keeps Devanagari)."""

    text = unicodedata.normalize("NFC", str(name or "")).lower()
    # Keep letters, digits and combining marks (Hindi vowel signs are marks, which \w does not match).
    text = "".join(ch if unicodedata.category(ch)[0] in "LMN" else " " for ch in text)
    return " ".join(text.split())


def core_name(name: str) -> str:
    """The name without forms of address: "Ravi bhaiya" -> "ravi", "दादी माँ" stays as it is when nothing is left."""

    words = normalize(name).split()
    kept = [w for w in words if w not in HONORIFICS]
    return " ".join(kept or words)


def skeleton(name: str) -> str:
    """Consonant skeleton shared by Latin and Devanagari spellings: "Ravi" and "रवि" both give "rv"."""

    text = core_name(name)
    for pair, single in _LATIN_PAIRS:  # Latin spellings only, before Devanagari is turned into letters
        text = text.replace(pair, single)
    text = unicodedata.normalize("NFD", text)
    out: list[str] = []
    chars = list(text)
    for i, ch in enumerate(chars):
        if ch == "़":  # nukta: handled with the letter before it
            continue
        nukta = i + 1 < len(chars) and chars[i + 1] == "़"
        if nukta and ch in _DEVA_NUKTA:
            out.append(_DEVA_NUKTA[ch])
        elif ch in _DEVA:
            out.append(_DEVA[ch])
        elif "a" <= ch <= "z" or ch == " ":
            out.append(ch)
    latin = "".join(out)
    latin = re.sub(r"[aeiou\s]", "", latin)
    return re.sub(r"(.)\1+", r"\1", latin)


def _names(member) -> list[str]:
    return [member.name, *(getattr(member, "name_variants", None) or [])]


def match_cast(name: str, cast: list, *, character_id: str = ""):
    """The cast member this script character is, or None.

    Order: the cast id the writer echoed; the exact name or a saved variant; the name without forms of
    address; the first name; the spelling skeleton (Latin <-> Devanagari). Loose steps need a single fit."""

    if not cast:
        return None
    if character_id:
        for member in cast:
            if character_id in {str(member.id), (member.slug or "")[:40]}:
                return member
    wanted = normalize(name)
    if not wanted:
        return None
    for member in cast:
        if wanted in {normalize(n) for n in _names(member)}:
            return member
    steps = (
        lambda n: core_name(n),
        lambda n: core_name(n).split()[0] if core_name(n) else "",
        skeleton,
    )
    for key in steps:
        target = key(name)
        if not target or (key is skeleton and len(target) < 2):
            continue
        fits = [m for m in cast if any(key(n) == target for n in _names(m))]
        if len(fits) == 1:
            return fits[0]
        if len(fits) > 1:
            return None  # ambiguous: two cast members fit, so lock neither
    return None
