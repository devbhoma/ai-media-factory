"""Blocking: who walks into a scene and who walks out of it.

A character enters when the action says so ("Mummy walks in", "Botu rolls in", "दादाजी अंदर आते हैं"), or when
they appear for the first time in a place the story is already in. They leave when the action says they go.
Names in the action may be written in English for a Hindi cast ("Mummy" for "मम्मी"); they are matched by sound.
"""

from __future__ import annotations

import re
from typing import Any

ENTER_WORDS = (
    "walks in", "walk in", "comes in", "come in", "enters", "enter ", "storms in", "storms back", "bursts in",
    "rushes in", "runs in", "rolls in", "marches in", "steps in", "walks back", "comes back", "is back", "returns home", "returns to the", "arrives",
    "barges in", "sneaks in", "tiptoes in", "strolls in", "wanders in", "hurries in", "dashes in", "waddles in",
    "अंदर आ", "कमरे में आ", "आ जाता", "आ जाती", "आ जाते", "आ पहुँच", "आ पहुंच",
)
EXIT_WORDS = (
    "walks out", "walks off", "walks away", "leaves the room", "leaves the house", "leaves the kitchen",
    "leaves home", "leaves the scene", "exits", "runs off", "runs away", "runs out", "storms off",
    "storms out", "rolls away", "rolls off", "heads out", "goes out", "marches off", "stomps off", "rushes out",
    "dashes off", "sneaks out", "tiptoes out", "चला जाता", "चली जाती", "चले जाते", "चला गया", "चली गई", "चले गए",
    "भाग जाता", "भाग जाती", "भाग गया", "भाग गई", "निकल जाता", "निकल जाती", "निकल गया", "निकल गई", "बाहर चल",
)
RUN_WORDS = ("storm", "burst", "rush", "runs", "run ", "barge", "hurr", "dash", "races", "दौड़", "भाग")
# Poses that cannot walk on or off: seated, lying, flying, riding.
STILL_POSES = {"sit", "kneel", "lie_down", "fly", "climb"}

_CLAUSE = re.compile(r"[;,.!?।]|\bthen\b|\band\b|\bwhile\b|\bas\b")

# Devanagari letters to the Latin consonant a name would be spelled with ("मम्मी" ~ "Mummy").
_DEVA = {
    "क": "k", "ख": "k", "ग": "g", "घ": "g", "च": "c", "छ": "c", "ज": "j", "झ": "j", "ट": "t", "ठ": "t", "ड": "d",
    "ढ": "d", "ण": "n", "त": "t", "थ": "t", "द": "d", "ध": "d", "न": "n", "प": "p", "फ": "p", "ब": "b", "भ": "b",
    "म": "m", "र": "r", "ल": "l", "व": "v", "श": "s", "ष": "s", "स": "s", "ं": "n", "ँ": "n", "ज़": "j", "फ़": "p",
    "ड़": "r", "ढ़": "r",
}
_LATIN_PAIRS = (("ch", "c"), ("sh", "s"), ("ph", "p"), ("f", "p"), ("w", "v"), ("z", "j"), ("q", "k"), ("x", "ks"))


def _skeleton_deva(word: str) -> str:
    return "".join(_DEVA.get(ch, "") for ch in word)


def _skeleton_latin(word: str) -> str:
    w = word.lower()
    for a, b in _LATIN_PAIRS:
        w = w.replace(a, b)
    return re.sub(r"[^bcdgjklmnprstv]", "", w)


def _name_keys(character_id: str, name: str) -> tuple[set[str], set[str]]:
    """Exact spellings to look for, and consonant skeletons of the first word of each spelling."""
    spellings = {s.strip() for s in (character_id, name) if s and s.strip()}
    skeletons = set()
    for s in spellings:
        first = s.split()[0]
        sk = _skeleton_deva(first) if re.search(r"[ऀ-ॿ]", first) else _skeleton_latin(first)
        if len(sk) >= 2:
            skeletons.add(sk)
    return {s.lower() for s in spellings}, skeletons


def _mentioned(clause: str, keys: tuple[set[str], set[str]]) -> int:
    """Position of the character's name in the clause, or -1."""
    exact, skeletons = keys
    lower = clause.lower()
    hits = [lower.find(e) for e in exact if e and lower.find(e) >= 0]
    for m in re.finditer(r"[A-Z][a-zA-Z]+", clause):
        if _skeleton_latin(m.group(0)) in skeletons:
            hits.append(m.start())
    return min(hits) if hits else -1


def _style(clause: str, expression: str) -> str:
    lower = clause.lower()
    return "run" if any(w in lower for w in RUN_WORDS) or expression == "angry" else "walk"


def _moves(text: str, actors: list[dict], names: dict[str, str], words: tuple[str, ...],
           newcomers: list[str]) -> dict[str, str]:
    """Characters the text moves (in or out), each with walk/run."""
    keys = {a["character_id"]: _name_keys(a["character_id"], names.get(a["character_id"], "")) for a in actors}
    expression = {a["character_id"]: a.get("expression") or "" for a in actors}
    found: dict[str, str] = {}
    last: str | None = None
    for clause in _CLAUSE.split(text):
        positions = {cid: _mentioned(clause, k) for cid, k in keys.items()}
        positions = {cid: p for cid, p in positions.items() if p >= 0}
        lower = clause.lower()
        verb = next((w for w in words if w in lower), None)
        if verb is None and words is EXIT_WORDS and re.search(r"\bleaves\s*$", lower):
            verb = "leaves"
        if verb is not None:
            before = {cid: p for cid, p in positions.items() if p <= lower.find(verb)}
            who = min(before, key=before.get) if before else (last or (newcomers[0] if len(newcomers) == 1 else None))
            if who is not None:
                found.setdefault(who, _style(clause, expression.get(who, "")))
        if positions:
            last = max(positions, key=positions.get)
    return found


def block_entrances(scenes: list[dict[str, Any]], characters: list[dict[str, Any]] | None = None) -> None:
    """Set each actor's entrance/exit in place, scene by scene."""
    names = {c.get("id", ""): c.get("name", "") for c in characters or []}
    seen: set[str] = set()
    prev_ids: set[str] = set()
    prev_place: str | None = None
    for idx, sc in enumerate(scenes):
        actors = sc.get("actors") or []
        ids = [a["character_id"] for a in actors]
        place = sc.get("background_id")
        same_place = idx > 0 and place == prev_place
        newcomers = [cid for cid in ids if cid not in prev_ids]
        text = " ".join(str(sc.get(k) or "") for k in ("action_description", "visual_prompt"))
        if sc.get("action_description") and sc.get("visual_prompt") == sc.get("action_description"):
            text = str(sc["action_description"])
        entering = _moves(text, actors, names, ENTER_WORDS, newcomers)
        leaving = _moves(text, actors, names, EXIT_WORDS, [])
        for a in actors:
            cid = a["character_id"]
            if a.get("pose") in STILL_POSES:
                a["entrance"] = a["exit"] = ""
                continue
            enters = cid in entering and (cid not in prev_ids or not same_place)
            first_time_here = same_place and cid not in seen and idx > 0
            if enters:
                a["entrance"] = entering[cid]
            elif first_time_here and not a.get("entrance"):
                a["entrance"] = "run" if a.get("expression") == "angry" else "walk"
            if cid in leaving:
                a["exit"] = leaving[cid]
        seen.update(ids)
        prev_ids, prev_place = set(ids), place
