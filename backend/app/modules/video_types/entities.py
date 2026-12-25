"""Story entity layer: the vehicles, objects, structures and effects a script talks about.

Characters already had a structured cast (rigs, colors, costumes). Everything else a story is *about*
(a truck in a swamp race, a rocket, a trophy, flames from an engine) only lived in free text, so the
renderer, which draws structured props only, dropped it. This module turns scene text into
structured, renderable entities:

- ``extract_scene_entities`` finds entities in narration, action and visual text (English and Hindi).
- ``infer_entity_action`` reads what the entity is doing (drive, jump, crash, burn, ...).
- ``build_entity_registry`` keeps one identity per entity across the story (same id, same color),
  and resolves generic words ("the vehicle", "गाड़ी") to the story's established vehicle.

Nothing here is tied to a story category: it is a vocabulary plus generic verb rules.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterable


@dataclass(frozen=True)
class EntityDef:
    kind: str
    group: str  # vehicle | structure | object | effect
    keywords: tuple[str, ...]
    action: str = "none"
    color: str = "#64748B"


# Order inside a group does not matter: matching claims the longest keyword first, so
# "monster truck" wins over "truck", "हवाई जहाज" (airplane) over "जहाज" (ship), "steering wheel" over "wheel".
ENTITY_DEFS: tuple[EntityDef, ...] = (
    # Vehicles
    EntityDef("car", "vehicle", ("car", "race car", "racecar", "sports car", "sedan", "taxi", "cab", "jeep", "suv",
                                 "hatchback", "convertible", "कार", "जीप", "टैक्सी"), "drive", "#DC2626"),
    EntityDef("truck", "vehicle", ("truck", "monster truck", "pickup truck", "lorry", "dump truck",
                                   "fire truck", "fire engine", "off-road truck", "rock crawler", "crawler",
                                   "ट्रक", "लॉरी"), "drive", "#EA580C"),
    EntityDef("bus", "vehicle", ("bus", "school bus", "coach bus", "minibus"), "drive", "#EAB308"),
    EntityDef("motorcycle", "vehicle", ("motorcycle", "motorbike", "dirt bike", "scooter", "moped", "bike race",
                                        "मोटरसाइकिल", "बाइक", "स्कूटर"), "drive", "#1D4ED8"),
    EntityDef("bicycle", "vehicle", ("bicycle", "bmx", "tricycle", "साइकिल"), "drive", "#16A34A"),
    EntityDef("train", "vehicle", ("the train", "a train", "train station", "train tracks", "steam train", "express train", "passenger train", "freight train", "locomotive", "railway", "metro train", "steam engine", "ट्रेन",
                                   "रेलगाड़ी", "रेल"), "drive", "#7C3AED"),
    EntityDef("airplane", "vehicle", ("airplane", "aeroplane", "plane", "jet", "aircraft", "airliner", "glider",
                                      "हवाई जहाज", "विमान"), "fly", "#E2E8F0"),
    EntityDef("helicopter", "vehicle", ("helicopter", "chopper", "हेलीकॉप्टर"), "fly", "#0EA5E9"),
    EntityDef("boat", "vehicle", ("boat", "ship", "yacht", "canoe", "kayak", "sailboat", "ferry", "raft", "submarine",
                                  "नाव", "जहाज", "कश्ती"), "float", "#B45309"),
    EntityDef("rocket", "vehicle", ("rocket", "spaceship", "spacecraft", "space shuttle", "रॉकेट", "अंतरिक्ष यान"),
              "none", "#F8FAFC"),  # stands on its pad until the text says it launches or flies
    EntityDef("tractor", "vehicle", ("tractor", "bulldozer", "excavator", "digger", "forklift", "ट्रैक्टर"),
              "drive", "#65A30D"),
    # Structures / landmarks
    EntityDef("finish_flag", "structure", ("finish line", "finish banner", "finishing line", "checkered flag",
                                           "chequered flag", "checkered", "chequered", "फिनिश लाइन", "फिनिश"),
              "wave", "#111827"),
    EntityDef("ramp", "structure", ("ramp", "jump ramp", "launch ramp", "mud wall", "रैंप"), "none", "#92400E"),
    EntityDef("house", "structure", ("house", "hut", "cottage", "bungalow", "घर", "झोपड़ी", "मकान"), "none", "#F59E0B"),
    EntityDef("bridge", "structure", ("bridge", "पुल"), "none", "#78716C"),
    EntityDef("tent", "structure", ("tent", "camp tent", "तंबू"), "none", "#0D9488"),
    EntityDef("ladder", "structure", ("ladder", "सीढ़ी"), "none", "#A16207"),
    # Objects
    EntityDef("trophy", "object", ("trophy", "championship cup", "winner's cup", "medal", "ट्रॉफी", "पदक"),
              "pulse", "#F59E0B"),
    EntityDef("rock", "object", ("rock", "boulder", "stone", "falling rocks", "sharp rocks", "jagged rocks", "huge rocks",
                                 "पत्थर", "चट्टान"), "none", "#6B7280"),
    EntityDef("sword", "object", ("sword", "तलवार"), "none", "#CBD5E1"),
    EntityDef("shield", "object", ("shield", "ढाल"), "none", "#2563EB"),
    EntityDef("crown", "object", ("crown", "tiara", "मुकुट", "ताज"), "pulse", "#FACC15"),
    EntityDef("treasure_chest", "object", ("treasure chest", "chest of gold", "treasure box", "खजाना", "संदूक"),
              "pulse", "#B45309"),
    EntityDef("map", "object", ("treasure map", "map", "नक्शा"), "none", "#FDE68A"),
    EntityDef("camera", "object", ("photo camera", "video camera", "film camera", "कैमरा"), "none", "#1F2937"),
    EntityDef("guitar", "object", ("guitar", "गिटार"), "none", "#C2410C"),
    EntityDef("kite", "object", ("kite", "पतंग"), "fly", "#EC4899"),
    EntityDef("balloon", "object", ("balloon", "balloons", "गुब्बारा", "गुब्बारे"), "fly", "#EF4444"),
    EntityDef("torch", "object", ("torch", "lantern", "मशाल", "लालटेन"), "pulse", "#F97316"),
    EntityDef("wheel", "object", ("spare tire", "spare tyre", "loose wheel"), "none", "#1F2937"),
    # Effects
    EntityDef("fire", "effect", ("fire", "flames", "flame", "blaze", "burning", "on fire", "inferno", "आग", "लपटें",
                                 "लपट", "जल रहा", "जल रही"), "burn", "#F97316"),
    EntityDef("smoke", "effect", ("smoke", "exhaust", "fumes", "smoky", "धुआं", "धुआँ"), "rise", "#6B7280"),
    EntityDef("explosion", "effect", ("explosion", "explode", "explodes", "exploded", "blast", "blew up", "boom",
                                      "धमाका", "विस्फोट"), "burst", "#F59E0B"),
    EntityDef("splash", "effect", ("splash", "splashes", "splashing", "spray", "muddy spray", "sludge spray",
                                   "mud splash", "छींटे"), "burst", "#78350F"),
    EntityDef("debris", "effect", ("debris", "scrap", "scrap metal", "wreckage", "shatter", "shatters", "disintegrat",
                                   "fragments", "कबाड़", "टुकड़े"), "burst", "#6B7280"),
    EntityDef("lightning", "effect", ("lightning", "thunderbolt", "thunder", "बिजली कड़"), "flash", "#FDE047"),
)

ENTITY_BY_KIND: dict[str, EntityDef] = {d.kind: d for d in ENTITY_DEFS}
ENTITY_KINDS: tuple[str, ...] = tuple(d.kind for d in ENTITY_DEFS)
VEHICLE_KINDS = frozenset(d.kind for d in ENTITY_DEFS if d.group == "vehicle")
EFFECT_KINDS = frozenset(d.kind for d in ENTITY_DEFS if d.group == "effect")
AIR_VEHICLES = frozenset({"airplane", "helicopter", "rocket"})

# Words that mean "the vehicle" without saying which one; parts that imply a vehicle is on screen.
GENERIC_VEHICLE_WORDS: tuple[str, ...] = (
    "vehicle", "the ride", "gaadi", "गाड़ी", "गाडी", "वाहन", "steering wheel", "windshield", "cockpit",
    "dashboard", "axle", "engine hood", "the hood", "bonnet", "tires", "tyres", "tire", "tyre", "wheels",
    "accelerator", "gear shift", "gearbox", "एक्सल", "एक्सीलेटर", "पहिया", "पहिये", "इंजन", "हूड",
)
GENERIC_VEHICLE = "__vehicle__"

ACTIONS = ("none", "drive", "fly", "jump", "crash", "stuck", "float", "burn", "rise", "burst", "flash", "pulse",
           "wave", "fall", "spin")

_ACTION_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("crash", ("crash", "crashes", "crashed", "crashing", "flip", "flips", "flipped", "overturn", "upside down",
               "wreck", "disintegrat", "collide", "collision", "smash", "tumbl", "पलट", "टकरा", "कबाड़")),
    ("jump", ("jump", "jumps", "leap", "leaps", "launch", "launches", "airborne", "in the air", "through the air",
              "over the", "flying leap", "soar", "उछल", "छलांग", "हवा में")),
    ("stuck", ("stuck", "trapped", "sink", "sinks", "sinking", "bogged", "snap", "snaps", "broke", "broken", "stall",
               "stalls", "engulf", "फंस", "फँस", "टूट", "धंस")),
    ("fly", ("fly", "flies", "flying", "takes off", "take off", "took off", "lift off", "lifts off", "lifted off", "blast off",
             "blasts off", "hover", "उड़")),
    ("drive", ("drive", "drives", "driving", "race", "races", "racing", "speed", "speeds", "zoom", "roar", "roars",
               "roaring", "accelerat", "dash", "rush", "charge", "rolls", "cruise", "chase", "pedal", "grip",
               "दौड़", "भाग", "चला", "रफ्तार", "एक्सीलेटर")),
    ("float", ("float", "floats", "sail", "sails", "drift", "तैर")),
    ("fall", ("fall", "falls", "falling", "drop", "drops", "गिर")),
    ("spin", ("spin", "spins", "spinning", "whirl", "घूम")),
)

# Place nouns that contain motion verbs: a rocket "on the launch pad" is not launching.
_PLACE_NOUNS = re.compile(r"launch ?pad|launch site|race ?track|race course|drive ?way|runway|parking (?:lot|spot)|jump ramp")

_COLOR_WORDS: dict[str, str] = {
    "red": "#DC2626", "crimson": "#B91C1C", "orange": "#EA580C", "neon orange": "#FF5722", "yellow": "#EAB308",
    "gold": "#F59E0B", "golden": "#F59E0B", "green": "#16A34A", "lime": "#65A30D", "blue": "#2563EB",
    "navy": "#1E3A8A", "teal": "#0D9488", "cyan": "#06B6D4", "purple": "#7C3AED", "violet": "#7C3AED",
    "pink": "#EC4899", "black": "#1F2937", "white": "#F1F5F9", "silver": "#CBD5E1", "grey": "#6B7280",
    "gray": "#6B7280", "brown": "#92400E", "rusty": "#9A3412", "rusted": "#9A3412", "chrome": "#E2E8F0",
    "लाल": "#DC2626", "नीला": "#2563EB", "नीली": "#2563EB", "पीला": "#EAB308", "पीली": "#EAB308",
    "हरा": "#16A34A", "हरी": "#16A34A", "काला": "#1F2937", "काली": "#1F2937", "सफेद": "#F1F5F9",
}

_THEME_ALIASES: dict[str, str] = {
    "swamp": "swamp", "marsh": "swamp", "bog": "swamp", "bayou": "swamp", "wetland": "swamp", "mud_pit": "swamp",
    "mud": "swamp", "muddy_swamp": "swamp", "iron_swamp": "swamp",
    "race_track": "race_track", "racetrack": "race_track", "race_course": "race_track", "circuit": "race_track",
    "track": "race_track", "speedway": "race_track", "arena_track": "race_track", "rally": "race_track",
    "road": "road", "highway": "road", "freeway": "road", "dirt_road": "road", "countryside_road": "road",
    "off_road": "road", "offroad": "road", "desert_road": "road",
    "stadium": "stadium", "arena": "stadium", "sports_field": "stadium", "football_field": "stadium",
    "cricket_ground": "stadium",
    "harbor": "harbor", "harbour": "harbor", "port": "harbor", "dock": "harbor", "pier": "harbor",
    "airport": "airport", "runway": "airport", "airfield": "airport", "hangar": "airport",
    "city": "city_street", "street": "city_street", "downtown": "city_street", "town": "village",
    "jungle": "forest", "woods": "forest", "sea": "ocean", "lake": "river", "pond": "river",
    "living_room": "modern_room", "bedroom": "modern_room", "home": "modern_room", "house": "modern_room",
    "school": "classroom", "hospital_room": "hospital", "lab_room": "laboratory", "outer_space": "space",
    "snow": "mountain_valley", "mountains": "mountain_valley", "mountain": "mountain_valley",
}

_PROP_ALIASES: dict[str, str] = {
    "vehicle": "car", "automobile": "car", "racecar": "car", "race_car": "car", "sports_car": "car",
    "monster_truck": "truck", "pickup_truck": "truck", "off_road_truck": "truck", "crawler": "truck", "lorry": "truck",
    "motorbike": "motorcycle", "bike": "motorcycle", "scooter": "motorcycle", "cycle": "bicycle",
    "plane": "airplane", "jet": "airplane", "aeroplane": "airplane", "aircraft": "airplane", "chopper": "helicopter",
    "ship": "boat", "yacht": "boat", "canoe": "boat", "spaceship": "rocket", "spacecraft": "rocket",
    "flag": "finish_flag", "finish_line": "finish_flag", "checkered_flag": "finish_flag", "banner": "finish_flag",
    "flames": "fire", "flame": "fire", "blaze": "fire", "exhaust": "smoke", "blast": "explosion",
    "mud": "splash", "mud_splash": "splash", "water_splash": "splash", "scrap": "debris", "scrap_metal": "debris",
    "wreckage": "debris", "boulder": "rock", "stone": "rock", "cup_trophy": "trophy", "medal": "trophy",
    "chest": "treasure_chest", "treasure": "treasure_chest", "lantern": "torch", "tire": "wheel", "tyre": "wheel",
}

_LATIN = re.compile(r"[a-z]")


_DEVANAGARI = "\u0900-\u097F"
# Nouns whose plural is also a common verb ("the boat rocks", "she trains", "it fires").
_NO_PLURAL = frozenset({"rock", "fire", "stone", "map", "torch", "flame"})


def _keyword_pattern(word: str) -> re.Pattern[str]:
    stem = re.escape(word)
    if _LATIN.search(word):
        if word.endswith("disintegrat") or word.endswith("accelerat"):
            return re.compile(rf"(?<![a-z]){stem}[a-z]*")
        if word in _NO_PLURAL:
            return re.compile(rf"(?<![a-z]){stem}(?![a-z])")
        return re.compile(rf"(?<![a-z]){stem}(?:s|es)?(?![a-z])")
    # Hindi: never match inside a longer word ("कार" in "सरकार", "आग" in "आगे", "पुल" in "पुलिस").
    if len(word) <= 3:
        return re.compile(rf"(?<![{_DEVANAGARI}]){stem}(?![{_DEVANAGARI}])")
    return re.compile(rf"(?<![{_DEVANAGARI}]){stem}")


_KEYWORD_TABLE: list[tuple[str, str, re.Pattern[str]]] = sorted(
    [(kw, d.kind, _keyword_pattern(kw.lower())) for d in ENTITY_DEFS for kw in d.keywords]
    + [(kw, GENERIC_VEHICLE, _keyword_pattern(kw.lower())) for kw in GENERIC_VEHICLE_WORDS],
    key=lambda item: -len(item[0]),
)

_GROUP_ORDER = {"vehicle": 0, GENERIC_VEHICLE: 0, "structure": 1, "object": 2, "effect": 3}


_INVISIBLE = re.compile(r"(?:invisible|अदृश्य|ग़ायब|गायब)\s+$")


def _scan(text: str) -> list[tuple[int, str]]:
    """Return (position, kind) for every entity mention, longest keyword first, no overlapping spans."""
    lower = (text or "").lower()
    claimed: list[tuple[int, int]] = []
    found: list[tuple[int, str]] = []
    for _, kind, pattern in _KEYWORD_TABLE:
        for match in pattern.finditer(lower):
            start, end = match.span()
            if any(start < c_end and end > c_start for c_start, c_end in claimed):
                continue
            claimed.append((start, end))
            if not _INVISIBLE.search(lower[:start]):  # drawing an "invisible sword" spoils the joke
                found.append((start, kind))
    found.sort()
    return found


def extract_scene_entities(text: str, *, limit: int = 4, story_vehicle: str | None = None) -> list[str]:
    """Entities a scene's text asks to be seen, most important first (vehicles, landmarks, objects, effects).

    A generic vehicle word resolves to ``story_vehicle`` (the story's established vehicle) or to "car".
    """
    first_seen: dict[str, int] = {}
    found = _scan(text)
    named_vehicles = {kind for _, kind in found if kind in VEHICLE_KINDS}
    for pos, kind in found:
        if kind == GENERIC_VEHICLE:
            # "the vehicle" next to a named one is that same vehicle, not a second one.
            if named_vehicles:
                continue
            kind = story_vehicle or "car"
        first_seen.setdefault(kind, pos)
    ordered = sorted(
        first_seen,
        key=lambda k: (_GROUP_ORDER.get(ENTITY_BY_KIND[k].group, 9), first_seen[k]),
    )
    return ordered[:limit]


def mentions_generic_vehicle(text: str) -> bool:
    return any(kind == GENERIC_VEHICLE for _, kind in _scan(text))


def infer_entity_action(kind: str, text: str) -> str:
    """What an entity is doing in this scene, from generic verbs; falls back to the entity's natural motion."""
    spec = ENTITY_BY_KIND.get(kind)
    if spec is None:
        return "none"
    if spec.group == "effect":
        return spec.action
    lower = _PLACE_NOUNS.sub(" ", (text or "").lower())
    if spec.group == "vehicle":
        for action, words in _ACTION_RULES:
            if any(_keyword_pattern(w.lower()).search(lower) for w in words):
                if action == "fly" and kind not in AIR_VEHICLES and kind not in {"rocket"}:
                    return "jump"
                if action == "float" and kind != "boat":
                    continue
                if action in {"drive", "jump"} and kind in AIR_VEHICLES:
                    return "fly"
                if action == "drive" and kind == "boat":
                    return "float"
                return action
        return spec.action
    if spec.group == "object":
        for action in ("fall", "spin"):
            words = dict(_ACTION_RULES)[action]
            if any(_keyword_pattern(w.lower()).search(lower) for w in words):
                return action
    return spec.action


def infer_entity_color(kind: str, text: str) -> str:
    """A color named right before the entity ("red car", "लाल कार"), else the entity's default."""
    lower = (text or "").lower()
    spec = ENTITY_BY_KIND.get(kind)
    if spec is None:
        return "#64748B"
    for kw in sorted(spec.keywords, key=len, reverse=True):
        idx = lower.find(kw.lower())
        if idx < 0:
            continue
        window = lower[max(0, idx - 28):idx]
        best = None
        for word, hex_value in _COLOR_WORDS.items():
            pos = window.rfind(word)
            if pos >= 0 and (best is None or pos > best[0]):
                best = (pos, hex_value)
        if best:
            return best[1]
    return spec.color


def normalize_prop_kind(raw: Any, valid: Iterable[str]) -> str | None:
    """Map a model-written prop kind ("monster truck", "flames", "Finish-Line") onto the vocabulary."""
    allowed = set(valid)
    text = str(raw or "").strip().lower()
    if not text:
        return None
    key = re.sub(r"[\s\-]+", "_", text)
    if key in allowed:
        return key
    alias = _PROP_ALIASES.get(key)
    if alias in allowed:
        return alias
    if key.endswith("s") and key[:-1] in allowed:
        return key[:-1]
    for _, kind in _scan(text.replace("_", " ")):
        if kind == GENERIC_VEHICLE:
            return "car" if "car" in allowed else None
        if kind in allowed:
            return kind
    from app.modules.video_types.semantics import names_a_creature, prop_kind_from_words

    phrase = text.replace("_", " ")
    small = prop_kind_from_words(phrase)
    if small in allowed:
        return small
    if names_a_creature(phrase):
        return None  # a being, not an object: the caller must not draw it as a prop
    return None


def is_undrawable_prop(kind: str, label: str) -> bool:
    """True for a custom_object (an object no engine can draw) or a 'prop' that is really a creature."""

    from app.modules.video_types.semantics import names_a_creature

    return kind == "custom_object" or (kind not in ENTITY_BY_KIND and names_a_creature(label or ""))


def normalize_theme(raw: Any, valid: Iterable[str]) -> str | None:
    allowed = set(valid)
    key = re.sub(r"[\s\-]+", "_", str(raw or "").strip().lower())
    if key in allowed:
        return key
    alias = _THEME_ALIASES.get(key)
    if alias in allowed:
        return alias
    for part in key.split("_"):
        alias = _THEME_ALIASES.get(part)
        if alias in allowed:
            return alias
    return None


def scene_text_of(scene: dict[str, Any]) -> str:
    return " . ".join(
        str(scene.get(field) or "")
        for field in ("narration", "action_description", "visual_prompt", "setting_description")
    )


def build_entity_registry(
    scenes: list[dict[str, Any]],
    *,
    story_text: str = "",
    declared: list[dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """One identity per story entity: stable id, color and label, plus the scenes it appears in.

    The most mentioned vehicle becomes the story's vehicle; generic mentions ("the vehicle", "गाड़ी",
    "the axle") in later scenes resolve to it, so the same truck appears in every scene it is part of.
    """
    counts: Counter[str] = Counter()
    for _, kind in _scan(story_text):
        if kind in VEHICLE_KINDS:
            counts[kind] += 2
    per_scene_raw: list[list[str]] = []
    for scene in scenes:
        kinds = [kind for _, kind in _scan(scene_text_of(scene))]
        per_scene_raw.append(kinds)
        counts.update(k for k in kinds if k in VEHICLE_KINDS)
    for prop in (p for s in scenes for p in (s.get("props") or []) if isinstance(p, dict)):
        if prop.get("kind") in VEHICLE_KINDS:
            counts[prop["kind"]] += 1
    story_vehicle = counts.most_common(1)[0][0] if counts else None
    if story_vehicle is None and any(GENERIC_VEHICLE in kinds for kinds in per_scene_raw):
        story_vehicle = "car"

    registry: dict[str, dict[str, Any]] = {}
    for item in declared or []:
        kind = item.get("kind")
        if kind in ENTITY_BY_KIND and kind not in registry:
            registry[kind] = {
                "id": str(item.get("id") or f"{kind}_1")[:40],
                "kind": kind,
                "label": str(item.get("label") or "")[:48],
                "color": str(item.get("color") or ENTITY_BY_KIND[kind].color),
                "scenes": [],
            }

    full_text = story_text + " " + " ".join(scene_text_of(s) for s in scenes)
    for index, scene in enumerate(scenes):
        kinds = extract_scene_entities(scene_text_of(scene), limit=5, story_vehicle=story_vehicle)
        for kind in kinds:
            entry = registry.get(kind)
            if entry is None:
                entry = registry[kind] = {
                    "id": f"{kind}_1",
                    "kind": kind,
                    "label": "",
                    "color": infer_entity_color(kind, full_text),
                    "scenes": [],
                }
            if index not in entry["scenes"]:
                entry["scenes"].append(index)
    for entry in registry.values():
        entry["primary"] = entry["kind"] == story_vehicle
    return registry


def story_vehicle_of(registry: dict[str, dict[str, Any]]) -> str | None:
    return next((k for k, v in registry.items() if v.get("primary")), None)


def entity_group(kind: str) -> str:
    spec = ENTITY_BY_KIND.get(kind)
    return spec.group if spec else "object"
