"""Turns one script scene into a block-world plan: who stands where, what they do, what happens, what the camera shows.

Everything comes from fixed building blocks (places, moves, effects, things), so any script can be drawn. The camera
distance is worked out from the people in the scene, so everybody is inside the wide shot and the speaker is always
in the picture.
"""

from __future__ import annotations

import math
import re
import zlib
from pathlib import Path

PLACES = {
    "village": "a sunny block village with houses, trees and a path",
    "playground": "a colourful playground with a slide, swings and a football goal",
    "night": "a haunted castle at night with lanterns and a big moon",
    "lava": "a dark cave land with a volcano and rivers of lava",
    "snow": "a snow land with an igloo, a snowman and icy paths",
    "candy": "a candy land with lollipop trees and a chocolate house",
    "desert": "a golden desert with a huge stepped temple",
    "space": "the moon with a rocket, a base and stars",
}
_PLACE_WORDS = (
    ("lava", r"lava|volcano|magma|लावा|ज्वालामुखी"), ("candy", r"candy|chocolate|lollipop|sweet land|मिठाई|चॉकलेट"),
    ("space", r"\bmoon\b|space|planet|चाँद|चांद|अंतरिक्ष"), ("snow", r"snow|\bice\b|icy|igloo|बर्फ"),
    ("night", r"haunted|castle|palace|ghost|भूतिया|महल"), ("desert", r"desert|pyramid|temple|रेगिस्तान|मंदिर"),
    ("playground", r"playground|swing|football|slide|खेल का मैदान|झूला|फुटबॉल"),
)
_THEME_PLACE = {"park": "playground", "stadium": "playground", "race_track": "playground", "desert": "desert", "space": "space",
                "space_station": "space", "city_night": "night", "mountain_valley": "snow"}

EFFECTS = ("magic_block", "fire", "wind", "lightning", "burst", "dust", "hearts", "confetti", "samosa", "shake", "grow", "shrink", "normal_size")
THINGS = ("ball", "sword", "treasure_chest", "rocket", "gift", "coin", "map", "crown", "apple", "key", "box", "balloon", "star", "trophy")
_ALIASES = {"book": "map", "paper": "map", "bag": "box", "food": "samosa", "shield": "sword"}

_DO = {"walk": "walk", "run": "run", "climb": "cheer", "jump": "cheer", "hop": "cheer", "celebrate": "cheer", "wave": "wave", "point": "point",
       "throw": "power", "think": "show", "fall": "fall", "lie_down": "fall", "carry": "hold", "work": "touch", "hug": "give", "examine": "touch",
       "write": "touch", "hand_over": "give", "reach": "touch", "fly": "fly"}
_FACE = {"neutral": "happy", "happy": "happy", "laughing": "laugh", "excited": "laugh", "shocked": "shocked", "confused": "shocked",
         "angry": "angry", "skeptical": "proud", "determined": "proud", "proud": "proud", "sad": "sad"}
_VOICE_FACE = {"happy": "happy", "excited": "laugh", "laughing": "laugh", "curious": "happy", "surprised": "shocked", "shocked": "shocked",
               "scared": "scared", "afraid": "scared", "sad": "sad", "angry": "angry", "determined": "proud", "proud": "proud", "whisper": "scared"}
_SOUND = {"magic_block": "ding", "fire": "whoosh", "wind": "whoosh", "lightning": "ding", "burst": "pop", "dust": "thud", "confetti": "success",
          "samosa": "pop", "shake": "thud", "grow": "slide_whistle", "shrink": "slide_whistle", "hearts": "ding"}
GROWN, SHRUNK, MAX_PEOPLE = 2.3, 0.4, 5  # how tall somebody becomes (scale), whoever it is
HEIGHT = 1.98  # of a person of scale 1, hair included
_VIEW = math.tan(math.radians(25))  # half of the camera's upright angle
SHORTEST_SHOT, LONGEST_SHOT = 0.9, 3.2
WIDE_ROOM = 1.45  # a wide picture has room at the sides: people stand this much further apart, so nobody hides a friend


def place_of(background, scene=None) -> str:
    """The script's own choice, else what the words say, else what the theme is nearest to."""

    chosen = str(getattr(background, "place", "") or "")
    if chosen in PLACES:
        return chosen
    text = " ".join(str(getattr(background, key, "") or "") for key in ("id", "description", "prompt"))
    for words in (text, str(getattr(scene, "setting_description", "") or "")):
        for place, pattern in _PLACE_WORDS:
            if re.search(pattern, words, re.IGNORECASE):
                return place
    if getattr(background, "time_of_day", "") == "night":
        return "night"
    return _THEME_PLACE.get(str(getattr(background, "theme", "") or ""), "village")


def look_of(spec) -> dict:
    """How a character is built: its own block design, else one made from its colours."""

    own = dict(getattr(spec, "block", None) or {})
    if own:
        return own
    style = {"spiky": "spikes", "cap": "cap", "bun": "buns", "bob": "ponytail", "curly": "spikes"}.get(spec.hair_style, "flat")
    look = {"skin": spec.skin_color, "top": spec.outfit_color, "trim": spec.accent, "accent": spec.accent, "hair": spec.hair_color, "style": style}
    if spec.accessory == "glasses":
        look["face"] = "glasses"
    if spec.accessory in {"cape", "scarf"}:
        look["extras"] = [spec.accessory]
    if spec.rig_type == "child":
        look["scale"] = 0.82
    return look


def mouth_levels(voice: Path | str | None, fps: int) -> list[float]:
    """How far the mouth is open in every frame, 0 to 1, from the loudness of a WAV file."""

    if not voice:
        return []
    import wave

    import numpy as np

    with wave.open(str(voice)) as clip:
        data = np.frombuffer(clip.readframes(clip.getnframes()), np.int16).reshape(-1, clip.getnchannels()).mean(axis=1)
        size = max(1, clip.getframerate() // fps)
    loud = [float(np.sqrt((data[i:i + size] ** 2.0).mean())) for i in range(0, len(data), size)]
    top = sorted(loud)[int(len(loud) * 0.92)] if loud else 0
    return [round(min(1.0, value / top) ** 0.8, 2) if value > top * 0.12 else 0.0 for value in loud] if top else [0.0] * len(loud)


def rough_speech(scene) -> list[dict]:
    """Who speaks when, before there is a voice (storyboard): the lines share the scene by their length."""

    lines, total, at, out = scene.lines, sum(len(line.text) for line in scene.lines) or 1, 0.0, []
    for line in lines:
        length = scene.duration_seconds * len(line.text) / total
        out.append({"speaker": line.speaker, "start": at, "end": at + length, "emotion": line.emotion})
        at += length
    return out


def effects_of(scene, people: list[str], speaker: str) -> list[dict]:
    """The scene's effects with a valid person and moment, in order of time."""

    out = []
    for effect in getattr(scene, "effects", None) or []:
        who = effect.who if effect.who in people else speaker
        out.append({"kind": effect.kind, "who": who, "at": effect.at_pct})
    have = {item["kind"] for item in out}
    for prop in [] if out else scene.props:  # the script's own choice of magic wins over guesses from its props
        kind = {"fire": "fire", "torch": "fire", "lightning": "lightning", "explosion": "burst", "smoke": "dust", "debris": "dust", "splash": "burst",
                "food": "samosa", "heart": "hearts"}.get(prop.kind)
        if kind and kind not in have:
            owner = next((x for x in (prop.attach_to, prop.rider) if x in people), speaker)
            out.append({"kind": kind, "who": owner, "at": prop.trigger_at_pct})
            have.add(kind)
    return sorted((item for item in out if item["who"]), key=lambda item: item["at"])


# What an action says -> the effect that shows it. Used when a writer describes magic but lists no effect.
_SAID = (
    ("normal_size", r"back to (?:his|her|its|their|the)?\s*normal|normal size"),
    ("grow", r"\bgrow(?:s|ing)?\b|\b(?:becomes?|turns?|turning)\b[^.]{0,20}\b(?:giant|huge|massive|enormous|big)\b"),
    ("shrink", r"\bshr(?:inks?|unk|inking)\b|\b(?:becomes?|turns?|turning)\b[^.]{0,20}\b(?:tiny|small)\b"),
    ("lightning", r"\blightning\b|\belectric"),
    ("magic_block", r"\b(?:magic(?:al)?|glowing|mysterious)\b[^.]{0,12}\bblock\b"),
    ("fire", r"\bbreathes? fire\b|\bflames?\b"),
    ("shake", r"\b(?:ground|earth|village|castle)\b[^.]{0,20}\b(?:shak|trembl|quak)|\bearthquake\b"),
    ("samosa", r"\bsamosas?\b"),
    ("dust", r"\bpuff\b|\bsmoke\b"),
    ("confetti", r"\bcelebrat|\bconfetti\b|\bparty\b"),
)
_ONCE = {"grow", "shrink", "normal_size", "magic_block"}


def add_missing_effects(payload) -> int:
    """Gives scenes the effects their own action text describes. Scenes with effects of their own stay as they are."""

    from app.schemas.script import SceneEffect

    names = {c.id: {c.name.lower(), c.id.lower().removeprefix("char_").replace("_", " ")} for c in payload.characters}
    seen = {(e.kind, e.who) for scene in payload.scenes for e in scene.effects if e.kind in _ONCE}
    added = 0
    for scene in payload.scenes:
        if scene.effects:
            continue
        text = f"{scene.action_description}. {scene.setting_description}".lower()
        present = [a.character_id for a in scene.actors]
        for kind, pattern in _SAID:
            found = re.search(pattern, text)
            if not found or len(scene.effects) >= 2:
                continue
            before = [(hit.start(), cid) for cid, known in names.items() for name in known if name
                      for hit in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text[:found.end()])]
            who = max(before)[1] if before else scene.dialogue_speaker if scene.dialogue_speaker in names else present[0] if present else ""
            key = (kind, "" if kind == "magic_block" else who)
            if kind in _ONCE and (key in seen or (kind, who) in seen):
                continue
            seen.add(key)
            scene.effects.append(SceneEffect(kind=kind, who=who, at_pct=0.7 if kind == "magic_block" else 0.35))
            added += 1
    return added


def sizes_before(scenes, index: int) -> dict[str, str]:
    """Magic lasts: somebody made big stays big in the next scenes until a scene makes them normal again."""

    sizes: dict[str, str] = {}
    for scene in scenes[:index]:
        for effect in getattr(scene, "effects", None) or []:
            if effect.kind in {"grow", "shrink", "normal_size"} and effect.who:
                sizes[effect.who] = effect.kind
    return sizes


def sounds(scene) -> list[tuple[str, float, float]]:
    """(sound, moment 0..1, loudness) for effects the script gave no sound of its own."""

    if scene.sfx:
        return []
    return [(_SOUND[e.kind], e.at_pct, 0.5) for e in (getattr(scene, "effects", None) or []) if e.kind in _SOUND][:3]


def _times(look: dict, kind: str) -> float:
    """How much bigger or smaller magic makes this person: a giant is a giant even when it was tiny before."""

    own = float(look.get("scale") or 1)
    return {"grow": max(1.35, GROWN / own), "shrink": min(0.6, SHRUNK / own)}.get(kind, 1.0)


def _stand(people: list[str], looks: dict, sizes: dict[str, float], order: dict[str, float], lying: set[str]) -> dict[str, list[float]]:
    """Places people side by side in the script's order; with three or more the taller ones stand a step back."""

    people = sorted(people, key=lambda who: order[who])
    tall = {who: float(looks[who].get("scale") or 1) * sizes.get(who, 1.0) for who in people}
    width = {who: 1.12 * max(0.75, float(looks[who].get("wide") or 1) * tall[who]) * (1.6 if who in lying else 1.0) for who in people}
    back = set(sorted(people, key=lambda who: -tall[who])[: len(people) // 2]) if len(people) >= 3 else set()
    at, spots = 0.0, {}
    for number, who in enumerate(people):
        if number:
            before = people[number - 1]
            gap = (width[before] + width[who]) / 2
            at += gap * (0.85 if (before in back) != (who in back) else 1.0)
        spots[who] = at
    middle = (min(spots[w] - width[w] / 2 for w in people) + max(spots[w] + width[w] / 2 for w in people)) / 2
    return {who: [round(spots[who] - middle, 3), 0.0, -1.2 if who in back else 0.0] for who in people}


def _cuts(duration: float, talk: list[dict], people: list[str], extra: list[float]) -> list[tuple[float, str]]:
    """[(start, "wide" or a person)]: everybody first, then whoever speaks, never a shot too short to read."""

    cuts: list[tuple[float, str]] = [(0.0, "wide")]

    def cut(at: float, target: str) -> None:
        last, now = cuts[-1]
        if target != now and at - last >= SHORTEST_SHOT - 0.001 and duration - at >= SHORTEST_SHOT * 0.8:
            cuts.append((round(at, 3), target))

    for part in talk:
        cut(max(part["start"] - 0.08, cuts[-1][0] + SHORTEST_SHOT), part["who"])
    if talk:
        cut(talk[-1]["end"] + 0.1, "wide")
    for at in extra:  # something big happens: show everybody
        inside = [n for n, (start, _) in enumerate(cuts) if start <= at][-1]
        end = cuts[inside + 1][0] if inside + 1 < len(cuts) else duration
        if cuts[inside][1] != "wide" and at - cuts[inside][0] >= SHORTEST_SHOT and end - at >= SHORTEST_SHOT:
            cuts.insert(inside + 1, (round(at - 0.05, 3), "wide"))
    out: list[tuple[float, str]] = []
    for number, (start, target) in enumerate(cuts):
        end = cuts[number + 1][0] if number + 1 < len(cuts) else duration
        out.append((start, target))
        parts = math.ceil((end - start) / LONGEST_SHOT)
        others = [who for who in people if who != target]
        for part in range(1, parts):  # a long line: look at somebody who listens, then back
            other = (others[(number + part) % len(others)] if others else people[0]) if target != "wide" else people[(number + part) % len(people)]
            if target != "wide" and not others:
                other = "wide"
            out.append((round(start + (end - start) * part / parts, 3), other if part % 2 else target))
    return out


def scene_plan(scene, *, cast: dict, background, frames: int, fps: int, width: int, height: int, speech: list[dict] | None = None,
               voice: Path | str | None = None, sizes: dict[str, str] | None = None, seed: str = "", headroom: bool = False) -> dict:
    """The plan web/world.js draws. `headroom` leaves the upper part free for a title (thumbnails)."""

    length, seed_n = frames / fps, zlib.crc32(seed.encode())
    talk = [{"who": s["speaker"], "start": float(s["start"]), "end": min(length, float(s["end"])), "emotion": s.get("emotion") or ""}
            for s in speech or [] if s.get("speaker") in cast and float(s["start"]) < length]
    actors = {a.character_id: a for a in scene.actors if a.character_id in cast}
    people = list(dict.fromkeys([t["who"] for t in talk] + list(actors)))[:MAX_PEOPLE] or list(cast)[:1]
    if not people:
        raise ValueError("A block-world scene needs at least one character")
    looks = {who: look_of(cast[who]) for who in people}
    speaker = talk[0]["who"] if talk else people[0]
    effects = effects_of(scene, people, speaker)
    now = {who: _times(looks[who], (sizes or {}).get(who, "")) for who in people}
    largest = dict(now)
    for e in effects:
        if e["kind"] == "grow":
            largest[e["who"]] = max(largest[e["who"]], _times(looks[e["who"]], "grow"))
        if e["kind"] == "normal_size":
            largest[e["who"]] = max(largest[e["who"]], 1.0)
    spots = _stand(people, looks, largest, {who: actors[who].x if who in actors else 0.5 + n * 0.01 for n, who in enumerate(people)},
                   {who for who, a in actors.items() if _DO.get(a.pose) == "fall"})
    if width > height:
        for spot in spots.values():
            spot[0] = round(spot[0] * WIDE_ROOM, 3)
    tall = {who: HEIGHT * float(looks[who].get("scale") or 1) * largest[who] for who in people}

    actions: list[dict] = []
    for who in people:
        actor, spot = actors.get(who), spots[who]
        pose = actor.pose if actor else "talk"
        do, mood = _DO.get(pose, ""), _FACE.get(actor.expression if actor else "neutral", "happy")
        if pose == "fly":
            spot[1] = 0.8
        arrive = min(1.0, length * 0.4)
        moves = bool(actor and actor.entrance) or do in {"walk", "run"}
        start = [spot[0] + (-4.0 if spot[0] < 0 else 4.0), spot[1], spot[2]] if actor and actor.entrance else [spot[0], spot[1], spot[2] - 3.2]
        turn = 0.0 if len(people) == 1 else max(-0.45, min(0.45, -spot[0] * 0.28))
        actions.append({"who": who, "start": -1, "end": length + 1, "to": start if moves else spot, "turn": turn, "size": now[who], "mood": mood})
        if moves:
            actions.append({"who": who, "start": 0, "end": arrive, "from": start, "to": spot, "do": "run" if do == "run" or actor.entrance == "run" else "walk",
                            "turn": (math.pi / 2 if spot[0] < 0 else -math.pi / 2) * 0.8 if actor.entrance else 0})
            actions.append({"who": who, "start": arrive, "end": length + 1, "turn": turn})
        elif do:
            until = length + 1 if do in {"fly", "hold", "fall"} else min(length + 1, max(1.8, length * 0.6))
            actions.append({"who": who, "start": 0.0 if do in {"fly", "hold"} else 0.15, "end": until, "do": do})
        elif pose in {"sit", "kneel"}:
            actions.append({"who": who, "start": -1, "end": length + 1, "do": "sit", "sit": True})
        if actor and actor.exit and length > 2:
            gone = [spot[0] + (-6 if spot[0] < 0 else 6), spot[1], spot[2]]
            actions.append({"who": who, "start": length - 0.8, "end": length + 0.2, "to": gone, "do": "run", "turn": math.copysign(1.3, gone[0])})
    for part in talk:
        face = _VOICE_FACE.get(str(part["emotion"]).lower())
        if face:
            actions.append({"who": part["who"], "start": part["start"], "end": part["end"], "mood": face})
        for who in people:  # listeners turn to whoever speaks
            if who != part["who"]:
                side = spots[part["who"]][0] - spots[who][0]
                actions.append({"who": who, "start": max(0.0, part["start"]), "end": part["end"], "head": max(-0.6, min(0.6, side * 0.4))})

    out: list[dict] = []
    big: list[float] = []
    for e in effects:
        at, who, kind = round(e["at"] * length, 3), e["who"], e["kind"]
        till = length + 1
        if kind == "magic_block":
            line = sorted(spot[0] for spot in spots.values())
            gaps = sorted(((a + b) / 2 for a, b in zip(line, line[1:])), key=abs) or [line[0] + 1.0]
            gap = gaps[0]  # between two people, so it hides nobody
            pop = max(at, 0.6)
            out += [{"kind": "magic", "start": 0, "end": min(till, pop + 0.35), "at": [gap, 0.62, 1.0], "pop": pop, "size": 0.78},
                    {"kind": "flash", "start": pop + 0.3, "end": pop + 0.55}, {"kind": "burst", "start": pop + 0.3, "end": pop + 1.2, "at": [gap, 1.0, 1.2]}]
            big.append(pop)
        elif kind in {"grow", "shrink", "normal_size"}:
            actions.append({"who": who, "start": at, "end": till, "size": _times(looks[who], kind)})
            out.append({"kind": "burst", "start": at, "end": at + 0.9, "who": who})
            big.append(at)
        elif kind == "samosa":
            actions.append({"who": who, "start": at, "end": till, "do": "hold"})
            out.append({"kind": "food", "start": at, "end": till, "who": who, "size": 0.9})
        elif kind in {"fire", "lightning"}:
            actions.append({"who": who, "start": at, "end": min(till, at + 3.5), "do": "power"})
            out.append({"kind": kind, "start": at, "end": min(till, at + 3.5), "who": who})
        elif kind == "shake":
            out.append({"kind": "shake", "start": at, "end": at + 0.7, "power": 0.16})
            big.append(at)
        else:
            out.append({"kind": kind, "start": at, "end": at + {"burst": 0.9, "dust": 0.9}.get(kind, till), "who": who})

    things, held = [], {item["who"] for item in out if item["kind"] == "food"}
    for prop in scene.props:
        kind = _ALIASES.get(prop.kind, prop.kind)
        if kind not in THINGS or len(things) >= 4:
            continue
        owner = next((x for x in (prop.attach_to, prop.rider) if x in people), None)
        if owner is None and actors and prop.action == "none":
            owner = next((who for who, a in actors.items() if who in people and who not in held and a.pose in {"carry", "hand_over", "examine", "throw"}), None)
        thing = {"kind": kind, "start": 0, "end": length + 1, "colour": prop.color or ""}
        if owner and owner not in held and kind not in {"rocket", "treasure_chest"}:
            held.add(owner)
            actions.append({"who": owner, "start": 0, "end": length + 1, "do": "hold"})
            things.append({**thing, "who": owner})
        else:
            half = max(1.2, max(abs(s[0]) for s in spots.values()))
            place = [round((prop.from_x - 0.5) * 2 * half, 2), 0.0, 0.95]
            goal = [round((prop.to_x - 0.5) * 2 * half, 2), 0.0, 0.95]
            if owner:
                place[0] = goal[0] = round(spots[owner][0] + 0.75, 2)
            if kind == "rocket":
                place, goal = [half + 1.2, 0.0, -3.0], [half + 1.2, 0.0, -3.0]
            begin = round(prop.trigger_at_pct * length, 3)
            things.append({**thing, "at": place, "to": goal, "from_t": begin, "to_t": min(length, begin + 1.2), "do": prop.action})

    # The camera: far enough for everybody, or close to one person.
    top = max(spots[w][1] + tall[w] for w in people)
    half = max(abs(spots[w][0]) + 0.62 * float(looks[w].get("wide") or 1) * tall[w] / HEIGHT for w in people)
    front = max(spots[w][2] for w in people)
    room = 3.2 if headroom else 1.5
    far = min(11.5, max(half / (_VIEW * width / height * 0.94), (top + room) / (2 * _VIEW), 4.2))
    aim = far * _VIEW - 0.55 if headroom else top * 0.5 + 0.3
    side = 1 if seed_n % 2 else -1
    cuts = [(0.0, "wide")] if headroom else _cuts(length, talk, people, big)
    shots = []
    for number, (start, target) in enumerate(cuts):
        end = cuts[number + 1][0] if number + 1 < len(cuts) else length + 1
        lean = 0.35 * side * (1 if number % 2 else -1)
        if target == "wide":
            shots.append({"start": start, "end": end, "from": [lean, aim + 0.25, front + far + 0.45], "to": [lean * 0.3, aim + 0.2, front + far], "look": [0, aim, 0]})
        else:
            x, y, z = spots[target]
            changes = [_times(looks[target], e["kind"]) for e in effects if e["who"] == target and e["kind"] in {"grow", "shrink", "normal_size"}
                       and e["at"] * length <= start + 0.5]
            size = HEIGHT * float(looks[target].get("scale") or 1) * (changes[-1] if changes else now[target])
            away = max(2.9, 1.7 + size * 1.12)
            eye = y + size * 0.66
            shots.append({"start": start, "end": end, "from": [x + lean * 1.6, eye + 0.12, z + away + 0.3], "to": [x + lean, eye + 0.05, z + away - 0.1],
                          "look": [x, eye, z]})
    levels = mouth_levels(voice, fps)
    lines = [{"who": t["who"], "start": t["start"], "end": t["end"], "level": levels[int(t["start"] * fps): int(t["end"] * fps) + 1] or [0.5, 0.0, 0.8, 0.2]}
             for t in talk]
    return {"width": width, "height": height, "fps": fps, "duration": length, "place": place_of(background, scene), "characters": looks,
            "actions": actions, "effects": out, "things": things, "shots": shots, "speech": lines, "captions": [], "banners": []}


def outside(plan: dict) -> list[str]:
    """People who are not fully inside the first wide shot (checked by the tests)."""

    shot, wrong = plan["shots"][0], []
    camera, ratio = shot["to"], plan["width"] / plan["height"]
    for who, look in plan["characters"].items():
        spot = [a["to"] for a in plan["actions"] if a["who"] == who and a.get("to")][-1]
        depth = camera[2] - spot[2]
        reach = depth * _VIEW * ratio
        if abs(spot[0] - camera[0]) + 0.45 * float(look.get("wide") or 1) * float(look.get("scale") or 1) > reach * 1.02:
            wrong.append(who)
    return wrong
