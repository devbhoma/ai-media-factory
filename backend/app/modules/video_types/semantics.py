"""Semantic visual mapping utilities for story-driven video generation.

Translates script descriptions (English and Hindi/Devanagari) into concrete,
consistent visual attributes: hex colors, character rigs/species/costumes,
environment themes & elements, story-matched props, actions/poses, expressions,
and character mention detection.
"""

from __future__ import annotations

import re
from typing import Any

# Named color vocabulary (English + Hindi/Devanagari) -> crisp hex
NAMED_COLORS: dict[str, str] = {
    # Neutrals
    "white": "#F8FAFC",
    "snow": "#F8FAFC",
    "ivory": "#FAF5E8",
    "cream": "#F5ECD7",
    "beige": "#E5D3B3",
    "tan": "#D2B48C",
    "silver": "#CBD5E1",
    "light gray": "#CBD5E1",
    "light grey": "#CBD5E1",
    "gray": "#94A3B8",
    "grey": "#94A3B8",
    "dark gray": "#475569",
    "dark grey": "#475569",
    "charcoal": "#334155",
    "black": "#1E222B",
    # Browns
    "light brown": "#B68452",
    "warm brown": "#9C6639",
    "brown": "#8B5A2B",
    "dark brown": "#5C3A21",
    "chocolate": "#6B3E26",
    "chestnut": "#7B3F1D",
    "ginger": "#C86D32",
    "amber": "#D97706",
    "bronze": "#A16227",
    # Warm tones
    "red": "#DC2626",
    "crimson": "#B91C1C",
    "scarlet": "#E11D48",
    "maroon": "#7F1D1D",
    "coral": "#FB7185",
    "pink": "#EC4899",
    "light pink": "#F9A8D4",
    "magenta": "#DB2777",
    "orange": "#EA580C",
    "peach": "#F5CBA7",
    "gold": "#EAB308",
    "golden": "#EAB308",
    "yellow": "#FACC15",
    "light yellow": "#FEF08A",
    # Cool tones
    "green": "#16A34A",
    "light green": "#4ADE80",
    "dark green": "#166534",
    "forest green": "#15803D",
    "emerald": "#10B981",
    "olive": "#65A30D",
    "mint": "#34D399",
    "teal": "#0D9488",
    "cyan": "#06B6D4",
    "turquoise": "#14B8A6",
    "sky blue": "#38BDF8",
    "light blue": "#60A5FA",
    "blue": "#2563EB",
    "royal blue": "#1D4ED8",
    "cobalt": "#2563EB",
    "navy": "#1E3A8A",
    "dark blue": "#1E3A8A",
    "indigo": "#4F46E5",
    "purple": "#7C3AED",
    "violet": "#8B5CF6",
    "lavender": "#A78BFA",
    # Hindi color names
    "सफेद": "#F8FAFC",
    "सफ़ेद": "#F8FAFC",
    "भूरा": "#8B5A2B",
    "काला": "#1E222B",
    "नीला": "#2563EB",
    "लाल": "#DC2626",
    "हरा": "#16A34A",
    "पीला": "#FACC15",
    "नारंगी": "#EA580C",
    "गुलाबी": "#EC4899",
    "बैंगनी": "#7C3AED",
    "सुनहरा": "#EAB308",
}

_HEX6_RE = re.compile(r"^#?[0-9a-fA-F]{6}$")
_HEX3_RE = re.compile(r"^#?[0-9a-fA-F]{3}$")

# Ordered longest-first so "light brown" beats "brown"
_SORTED_COLOR_NAMES = sorted(NAMED_COLORS.keys(), key=len, reverse=True)


def parse_color_hex(value: str | None) -> str | None:
    """Parse a hex string or English/Hindi color word/phrase into #RRGGBB, or None if not a color."""
    if not value:
        return None
    raw = str(value).strip()
    if _HEX6_RE.match(raw):
        return f"#{raw.lstrip('#').upper()}"
    if _HEX3_RE.match(raw):
        short = raw.lstrip("#").upper()
        return f"#{short[0]*2}{short[1]*2}{short[2]*2}"
    lower = raw.lower()
    if lower in NAMED_COLORS:
        return NAMED_COLORS[lower]
    # Look for a standalone color word inside a short phrase (e.g. "warm white coat")
    for name in _SORTED_COLOR_NAMES:
        if any(ord(ch) > 127 for ch in name):
            if name in lower:
                return NAMED_COLORS[name]
        else:
            if re.search(rf"\b{re.escape(name)}\b", lower):
                return NAMED_COLORS[name]
    return None


def resolve_color_hex(value: str | None, fallback: str = "#3B82F6") -> str:
    """Always return a valid #RRGGBB hex string."""
    parsed = parse_color_hex(value)
    if parsed:
        return parsed
    return parse_color_hex(fallback) or "#3B82F6"


def color_to_rgb(value: str | None, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    """Convert any hex string or named color into an (R, G, B) tuple."""
    hex_str = parse_color_hex(value)
    if hex_str and len(hex_str) == 7:
        return int(hex_str[1:3], 16), int(hex_str[3:5], 16), int(hex_str[5:7], 16)
    return fallback


# Species & role keyword tables (English + Hindi)
SPECIES_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("bear", ("bear", "grizzly", "panda", "teddy", "भालू", "रीछ")),
    ("rabbit", ("rabbit", "bunny", "hare", "खरगोश")),
    ("bird", ("bird", "sparrow", "parrot", "pigeon", "crow", "robin", "eagle", "chick", "पक्षी", "चिड़िया", "तोता", "कबूतर")),
    ("owl", ("owl", "उल्लू")),
    ("lion", ("lion", "शेर", "सिंह")),
    ("tiger", ("tiger", "बाघ")),
    ("elephant", ("elephant", "हाथी")),
    ("fox", ("fox", "लोमड़ी")),
    ("deer", ("deer", "fawn", "हिरण")),
    ("frog", ("frog", "toad", "मेंढक")),
    ("monkey", ("monkey", "ape", "chimp", "बंदर")),
    ("cat", ("cat", "kitten", "kitty", "बिल्ली")),
    ("dog", ("dog", "puppy", "pup", "hound", "कुत्ता", "पिल्ला")),
    ("robot", ("robot", "android", "cyborg", "bot", "रोबोट")),
    ("alien", ("alien", "martian", "extraterrestrial", "एलियन")),
]

ANIMAL_RIGS: set[str] = {
    "bear", "rabbit", "bird", "owl", "lion", "tiger", "elephant",
    "fox", "deer", "frog", "monkey", "cat", "dog",
}

ROLE_RIG_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("doctor", ("doctor", "physician", "vet", "veterinarian", "nurse", "surgeon", "डॉक्टर", "चिकित्सक")),
    ("scientist", ("scientist", "professor", "researcher", "chemist", "वैज्ञानिक")),
    ("detective", ("detective", "inspector", "sleuth", "जासूस")),
    ("gamer", ("gamer", "streamer", "esports")),
    ("child", ("boy", "girl", "child", "kid", "student", "schoolboy", "schoolgirl", "लड़का", "लड़की", "बच्चा", "छात्र")),
    ("elder", ("grandfather", "grandmother", "grandpa", "grandma", "elder", "old man", "old woman", "दादा", "दादी", "बूढ़ा")),
]


def _matches_any(text: str, words: tuple[str, ...]) -> bool:
    lower = text.lower()
    for word in words:
        if any(ord(ch) > 127 for ch in word):
            if word in lower:
                return True
        else:
            if re.search(rf"\b{re.escape(word)}\b", lower):
                return True
    return False


def infer_rig_and_costume(
    *,
    name: str = "",
    role: str = "",
    appearance_prompt: str = "",
    personality: str = "",
    current_rig: str = "human",
    current_costume: str = "casual",
) -> tuple[str, str]:
    """Infer accurate rig_type (animal/species first, then human role) + costume."""
    combined = f"{name} {role} {appearance_prompt} {personality}"
    rig = current_rig or "human"
    costume = current_costume or "casual"

    # 1. Explicit species ALWAYS wins over generic human/scientist/cat proxies
    detected_species: str | None = None
    for species, kws in SPECIES_KEYWORDS:
        if _matches_any(combined, kws):
            detected_species = species
            break

    if detected_species:
        rig = detected_species
    elif rig in {"human", "stylized_hero", "stick_bean", ""}:
        for role_rig, kws in ROLE_RIG_KEYWORDS:
            if _matches_any(combined, kws):
                rig = role_rig
                break

    # 2. Costume detection (allows e.g. Bear + doctor_coat!)
    if _matches_any(combined, ("doctor", "clinic", "physician", "vet", "stethoscope", "white coat", "doctor coat", "डॉक्टर", "अस्पताल")):
        costume = "doctor_coat"
    elif _matches_any(combined, ("lab coat", "scientist", "chemist", "वैज्ञानिक")):
        costume = "lab_coat"
    elif _matches_any(combined, ("detective", "trench coat", "जासूस")):
        costume = "detective_coat"
    elif _matches_any(combined, ("cape", "superhero", "hero")):
        costume = "cape"
    elif _matches_any(combined, ("apron", "chef", "cook", "baker", "barista")):
        costume = "apron"
    elif _matches_any(combined, ("uniform", "police", "pilot", "astronaut", "guard")):
        costume = "uniform"
    elif _matches_any(combined, ("scarf", "मफलर", "दुपट्टा")):
        costume = "scarf_outfit"

    return rig, costume


def infer_accessory_from_text(text: str, current: str = "none", costume: str = "casual") -> str:
    """Detect explicit character accessories mentioned in profile/appearance prompt."""
    if _matches_any(text, ("glasses", "spectacles", "chashma", "चश्मा")):
        return "glasses"
    if _matches_any(text, ("scarf", "मफलर")):
        return "scarf"
    if _matches_any(text, ("stethoscope", "स्टेथोस्कोप")):
        return "stethoscope"
    if _matches_any(text, ("headphones", "headset", "earphones")):
        return "headphones"
    if _matches_any(text, ("backpack", "bag", "schoolbag", "बस्ता")):
        return "backpack"
    if _matches_any(text, ("cap", "baseball cap", "टोपी")):
        return "hat"
    if _matches_any(text, ("hat", "fedora", "crown", "helmet")):
        return "hat"
    if _matches_any(text, ("tie", "necktie", "bowtie")):
        return "tie"
    if _matches_any(text, ("cape", "cloak")):
        return "cape"
    if _matches_any(text, ("badge", "medal")):
        return "badge"
    if current and current != "none":
        return current
    if costume == "doctor_coat":
        return "stethoscope"
    return "none"


def infer_character_colors_from_prompt(
    *,
    appearance_prompt: str,
    rig_type: str,
    costume: str,
    skin_color: str,
    outfit_color: str,
    accent: str,
    hair_color: str,
    fallback_outfit: str = "#2563EB",
    fallback_accent: str = "#F59E0B",
) -> dict[str, str]:
    """Extract & normalize real hex colors for skin/fur, outfit, accent, and hair."""
    prompt_lower = (appearance_prompt or "").lower()

    # Look for explicit "<color> <species/fur/skin>" in appearance prompt
    fur_hint: str | None = None
    species_words = (
        "bear|rabbit|bunny|bird|cat|dog|monkey|lion|tiger|fox|elephant|owl|frog|deer|"
        "fur|feathers|skin|भालू|खरगोश|पक्षी|बिल्ली|कुत्ता"
    )
    for cname in _SORTED_COLOR_NAMES:
        if re.search(rf"\b{re.escape(cname)}\s+(?:{species_words})\b", prompt_lower):
            fur_hint = NAMED_COLORS[cname]
            break

    # Look for explicit "<color> <clothing>" in appearance prompt
    outfit_hint: str | None = None
    clothing_words = (
        "coat|doctor coat|lab coat|shirt|jacket|dress|scarf|sweater|hoodie|uniform|t-shirt|vest|suit|apron|robe"
    )
    for cname in _SORTED_COLOR_NAMES:
        if re.search(rf"\b{re.escape(cname)}\s+(?:\w+\s+)?(?:{clothing_words})\b", prompt_lower):
            outfit_hint = NAMED_COLORS[cname]
            break

    # Species-appropriate default fur colors when skin_color is missing/invalid
    species_default_fur = {
        "bear": "#8B5A2B",
        "rabbit": "#F8FAFC",
        "bird": "#38BDF8",
        "owl": "#9C6639",
        "lion": "#D99B38",
        "tiger": "#EA7B24",
        "fox": "#D96426",
        "elephant": "#94A3B8",
        "deer": "#B68452",
        "frog": "#22C55E",
        "monkey": "#9C6639",
        "cat": "#E5A55D",
        "dog": "#C68B59",
        "alien": "#6EE7B7",
        "robot": "#CBD5E1",
    }

    parsed_skin = parse_color_hex(skin_color)
    # If LLM left default human peach skin on an animal, use fur_hint or species default!
    if rig_type in ANIMAL_RIGS and (parsed_skin is None or parsed_skin in {"#F2C9A5", "#F5CBA7"}):
        final_skin = fur_hint or species_default_fur.get(rig_type, "#B68452")
    else:
        final_skin = fur_hint or parsed_skin or species_default_fur.get(rig_type, "#F2C9A5")

    parsed_outfit = parse_color_hex(outfit_color)
    if costume in {"doctor_coat", "lab_coat"} and (parsed_outfit is None or outfit_hint == "#F8FAFC"):
        final_outfit = "#F8FAFC"
    else:
        final_outfit = outfit_hint or parsed_outfit or resolve_color_hex(fallback_outfit, "#2563EB")

    # Guard against LLM putting "Calm Hindi" into `accent`!
    parsed_accent = parse_color_hex(accent)
    if parsed_accent is None:
        # Pick a clean contrasting accent (e.g., teal/blue for white doctor coat, amber otherwise)
        final_accent = "#0EA5E9" if final_outfit == "#F8FAFC" else resolve_color_hex(fallback_accent, "#F59E0B")
    else:
        final_accent = parsed_accent

    parsed_hair = parse_color_hex(hair_color)
    final_hair = parsed_hair or (final_skin if rig_type in ANIMAL_RIGS else "#2B211B")

    return {
        "skin_color": final_skin,
        "outfit_color": final_outfit,
        "color": final_outfit,
        "accent": final_accent,
        "hair_color": final_hair,
    }


# Words that say a place *is* a given theme. Used to infer new themes and to check that a background's
# theme is supported by its own description (a "swamp" described background must not render as a desert).
THEME_HINTS: dict[str, tuple[str, ...]] = {
    "swamp": ("swamp", "marsh", "bog", "bayou", "wetland", "quagmire", "mire", "mud pit", "mud pits", "दलदल"),
    "race_track": ("race track", "racetrack", "race course", "racecourse", "raceway", "speedway",
                   "grand prix", "pit lane", "finish line", "starting grid", "rally stage", "race circuit", "रेस ट्रैक", "फिनिश लाइन"),
    "road": ("highway", "freeway", "road trip", "dirt road", "open road", "country road", "mountain road",
             "off-road trail", "हाईवे", "राजमार्ग"),
    "stadium": ("stadium", "arena", "football field", "cricket ground", "स्टेडियम", "मैदान"),
    "harbor": ("harbor", "harbour", "port", "dock", "docks", "pier", "wharf", "marina", "बंदरगाह"),
    "airport": ("airport", "runway", "airfield", "hangar", "terminal gate", "हवाई अड्डा"),
    "desert": ("desert", "pyramid", "egypt", "sand dune", "dunes", "camel", "sahara", "रेगिस्तान"),
    "forest": ("forest", "jungle", "woods", "जंगल", "वन"),
    "city_street": ("city", "street", "traffic", "downtown", "शहर", "सड़क"),
    "mountain_valley": ("mountain", "everest", "valley", "peak", "पहाड़"),
    "beach": ("beach", "island", "shore", "समुद्र तट"),
    "river": ("river", "lake", "pond", "stream", "waterfall", "नदी", "झील"),
    "space_station": ("space", "planet", "galaxy", "astronaut", "अंतरिक्ष"),
    "underwater": ("underwater", "ocean", "deep sea", "coral", "समुद्र"),
    "village": ("village", "farm", "cottage", "गांव", "खेत"),
}

# A home's rooms: a background described this way stays a room whatever else the story mentions (a robot, a game).
ROOM_WORDS = ("room", "living room", "drawing room", "bedroom", "home", "house", "apartment", "flat", "sofa", "couch",
              "घर", "कमरा", "कमरे", "रूम", "बेडरूम", "सोफ़ा", "सोफा", "बैठक")


def names_a_room(text: str) -> bool:
    return _matches_any(text, ROOM_WORDS)


# Themes that can stand in for each other without the scene being wrong.
THEME_FAMILIES: tuple[frozenset[str], ...] = (
    frozenset({"forest", "park", "garden", "village", "river", "mountain_valley", "sky_field"}),
    frozenset({"beach", "ocean", "underwater", "river", "harbor"}),
    frozenset({"city_street", "city_night", "market", "road"}),
    frozenset({"race_track", "stadium", "road"}),
    frozenset({"space", "space_station"}),
    frozenset({"lab", "laboratory"}),
    frozenset({"clinic", "hospital", "forest_clinic"}),
    frozenset({"modern_room", "room", "office", "library", "kitchen", "classroom", "cafe"}),
)


def themes_compatible(a: str, b: str) -> bool:
    return a == b or any(a in fam and b in fam for fam in THEME_FAMILIES)


def theme_supported(theme: str, text: str) -> bool:
    """True when the text names the theme itself (or has no strong place words that contradict it)."""
    hints = THEME_HINTS.get(theme)
    return bool(hints) and _matches_any(text, hints)


def infer_environment_rich(text: str) -> tuple[str, str, str, list[str]]:
    """Infer an accurate, story-matched environment theme, time_of_day, weather, and elements."""
    lower = text.lower()

    # Compound / specific environments FIRST!
    has_clinic = _matches_any(
        lower,
        ("clinic", "hospital", "doctor", "dispensary", "medical", "patient", "अस्पताल", "क्लिनिक", "डॉक्टर"),
    )
    has_forest = _matches_any(
        lower,
        ("forest", "jungle", "tree trunk", "woods", "treehouse", "जंगल", "पेड़", "वन"),
    )
    if has_clinic and has_forest:
        return "forest_clinic", "day", "clear", ["tree_trunk", "desk", "shelf", "plant", "medical_cross"]
    if has_clinic:
        return "clinic", "day", "clear", ["desk", "shelf", "exam_table", "medical_cross", "plant"]

    if _matches_any(lower, ("space", "mars", "planet", "galaxy", "astronaut", "moon", "rocket", "alien", "cosmos", "अंतरिक्ष", "ग्रह")):
        return "space_station", "night", "stars", ["viewport", "console", "stars", "planet"]
    if _matches_any(lower, THEME_HINTS["airport"]):
        return "airport", "day", "clouds", ["runway", "control_tower", "hangar"]
    if _matches_any(lower, THEME_HINTS["harbor"]):
        return "harbor", "day", "clouds", ["dock", "water", "crates"]
    if _matches_any(lower, THEME_HINTS["swamp"]):
        return "swamp", "sunset", "clouds", ["mud_pools", "dead_trees", "reeds"]
    if _matches_any(lower, ("ocean", "sea", "deep sea", "deep ocean", "submarine", "whale", "shark", "underwater", "fish", "समुद्र", "महासागर")):
        return "underwater", "day", "bubbles", ["coral", "seaweed", "bubbles"]
    if _matches_any(lower, ("beach", "island", "shore", "waves", "समुद्र तट", "किनारा")):
        return "beach", "day", "clouds", ["palms", "waves", "sand"]
    if _matches_any(lower, ("river", "lake", "pond", "stream", "waterfall", "नदी", "तालाब", "झील")):
        return "river", "day", "clouds", ["water", "trees", "stones"]
    if _matches_any(lower, THEME_HINTS["race_track"]):
        return "race_track", "day", "clear", ["track", "stands", "checkered_line"]
    if _matches_any(lower, THEME_HINTS["stadium"]):
        return "stadium", "night", "clear", ["stands", "floodlights", "field"]
    if _matches_any(lower, THEME_HINTS["road"]):
        return "road", "day", "clouds", ["road", "lane_lines", "hills"]
    if _matches_any(lower, ("park", "playground", "garden", "meadow", "बगीचा", "पार्क")):
        return "park", "day", "clouds", ["trees", "bench", "flowers", "path"]
    if has_forest or _matches_any(lower, ("tiger", "lion", "bear", "rabbit", "deer", "monkey", "bird", "nest", "animal", "भालू", "खरगोश", "बंदर", "पक्षी")):
        return "forest", "day", "clouds", ["trees", "bushes", "path", "birds"]
    if _matches_any(lower, ("school", "classroom", "teacher", "exam", "student", "homework", "college", "स्कूल", "कक्षा", "परीक्षा")):
        return "classroom", "morning", "clear", ["chalkboard", "desk", "window"]
    if _matches_any(lower, ("library", "bookstore", "bookshelves", "पुस्तकालय")):
        return "library", "day", "clear", ["shelf", "desk", "lamp", "window"]
    if _matches_any(lower, ("kitchen", "cooking", "bakery", "chef", "रसोई")):
        return "kitchen", "morning", "clear", ["counter", "shelf", "window"]
    if _matches_any(lower, ("lab", "laboratory", "science", "experiment", "robot", "microscope", "virus", "atom", "dna", "वैज्ञानिक", "रोबोट")):
        return "laboratory", "day", "sparks", ["monitors", "beakers", "lights"]
    if _matches_any(lower, ("office", "boss", "meeting", "startup", "coding", "laptop", "ऑफिस", "दफ्तर")):
        return "office", "day", "clear", ["desk", "monitor", "plant", "window"]
    if _matches_any(lower, ("cafe", "coffee", "restaurant", "pizza", "tea", "chai", "कैफे", "चाय")):
        return "cafe", "sunset", "clear", ["counter", "table", "lamps", "window"]
    if _matches_any(lower, ("market", "shop", "store", "bazaar", "बाज़ार", "दुकान")):
        return "market", "day", "clouds", ["stalls", "awnings", "lanterns"]
    if _matches_any(lower, ("village", "farm", "cottage", "ancient", "गांव", "खेत")):
        return "village", "sunset", "windy", ["cottages", "hills", "trees"]
    if _matches_any(lower, ("desert", "pyramid", "egypt", "sand", "camel", "sahara", "रेगिस्तान")):
        return "desert", "sunset", "windy", ["dunes", "sun", "cacti"]
    if _matches_any(lower, ("city", "street", "traffic", "car", "train", "metro", "शहर", "सड़क")):
        return "city_street", "day", "clouds", ["buildings", "streetlamp", "sidewalk"]
    if _matches_any(lower, ("mountain", "snow", "everest", "winter", "arctic", "बर्फ", "पहाड़")):
        return "mountain_valley", "morning", "snow", ["peaks", "pines", "clouds"]
    if _matches_any(lower, ("stage", "concert", "theatre", "theater", "show", "मंच")):
        return "stage", "night", "clear", ["spotlight", "curtain"]
    return "modern_room", "day", "clear", ["desk", "shelf", "window"]


# Explicit story-prop keyword mapping (English + Hindi) — NO random filler props!
# Every kind listed here has its own drawing in the 2D engines. Also used to map a model-written
# prop name ("satellite tablet", "villain sketch", "जादुई बोतल") onto a drawable kind.
PROP_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("stethoscope", ("stethoscope", "heartbeat", "स्टेथोस्कोप", "धड़कन")),
    ("prescription", ("prescription", "recipe", "नुस्खा", "पर्ची")),
    ("paper", ("paper", "letter", "note", "scroll", "sketch", "drawing", "poster", "page", "message", "invitation",
               "card", "certificate", "कागज", "चिट्ठी", "पत्र", "स्केच", "चित्र", "ड्राइंग", "पोस्टर", "संदेश", "कार्ड")),
    ("pencil", ("pencil", "magic pencil", "pen", "crayon", "paintbrush", "paint brush", "marker", "chalk", "wand",
                "magic wand", "पेंसिल", "जादुई पेंसिल", "पेन", "कलम", "ब्रश", "जादुई छड़ी")),
    ("carrot", ("carrot", "carrots", "गाजर")),
    ("medicine", ("medicine", "pill", "syrup", "first aid", "दवा", "दवाई", "गोली")),
    ("bottle", ("bottle", "potion", "jar", "flask", "water bottle", "बोतल", "शीशी", "मर्तबान")),
    ("bandage", ("bandage", "plaster", "injured wing", "injured leg", "hurt leg", "पट्टी", "चोट")),
    ("bird_injured", ("injured bird", "hurt bird", "baby bird", "little bird", "घायल पक्षी", "घायल चिड़िया")),
    ("nest", ("nest", "घोंसला")),
    ("clipboard", ("clipboard", "chart", "file", "report", "checklist")),
    ("cup", ("cup", "mug", "coffee", "tea", "chai", "glass of", "कप", "चाय", "गिलास")),
    ("book", ("book", "notebook", "diary", "textbook", "storybook", "किताब", "पुस्तक", "कॉपी")),
    ("phone", ("phone", "smartphone", "mobile", "tablet", "walkie", "फोन", "मोबाइल", "टैबलेट")),
    ("laptop", ("laptop", "computer", "screen", "monitor", "लैपटॉप", "कंप्यूटर")),
    ("apple", ("apple", "fruit", "mango", "banana", "orange", "berry", "berries", "सेब", "फल", "आम", "केला")),
    ("food", ("pizza", "cake", "bread", "lunch", "dinner", "food", "sweets", "laddoo", "cookie", "sandwich",
              "खाना", "रोटी", "मिठाई", "लड्डू", "बिस्किट")),
    ("basket", ("basket", "picnic basket", "टोकरी")),
    ("flower", ("flower", "rose", "bouquet", "फूल")),
    ("plant", ("plant", "sapling", "seed", "seedling", "pot plant", "पौधा", "बीज")),
    ("gift", ("gift", "present", "उपहार", "तोहफा")),
    ("box", ("box", "parcel", "package", "crate", "carton", "डिब्बा", "बक्सा", "पार्सल")),
    ("bag", ("bag", "backpack", "suitcase", "school bag", "थैला", "बैग", "बस्ता")),
    ("umbrella", ("umbrella", "छाता")),
    ("key", ("key", "keys", "चाबी")),
    ("ball", ("ball", "football", "basketball", "cricket ball", "गेंद")),
    ("coin", ("coin", "gold", "money", "सिक्का", "पैसा", "पैसे")),
    ("star", ("star", "stars", "तारा", "सितारा")),
    ("lamp", ("lamp", "diya", "candle", "दीया", "दीपक", "मोमबत्ती")),
    ("desk", ("desk", "table", "मेज", "टेबल")),
    ("chair", ("chair", "stool", "bench", "कुर्सी", "स्टूल")),
    ("lightbulb", ("idea", "eureka", "brilliant idea", "आइडिया", "तरकीब")),
    ("heart", ("heart", "love", "kindness", "grateful", "हार्ट", "दिल", "प्यार", "दिल से")),
]

# Words that name a living being. A "prop" called "Sparky the pet" is a character the writer
# forgot to cast, never an object to draw as a box.
CREATURE_WORDS: tuple[str, ...] = (
    "pet", "creature", "monster", "puppy", "kitten", "dragon", "animal", "alien", "baby", "friend", "buddy",
    "dog", "cat", "bird", "parrot", "rabbit", "bunny", "monkey", "elephant", "lion", "tiger", "fox", "bear",
    "owl", "frog", "fish", "turtle", "mouse", "squirrel", "cow", "goat", "horse", "duck", "chick", "villain",
    "hero", "robot", "person", "boy", "girl", "kid", "child", "man", "woman", "teacher", "doctor",
    "पालतू", "जीव", "राक्षस", "पिल्ला", "बिल्ली", "कुत्ता", "दोस्त", "पक्षी", "चिड़िया", "तोता", "खरगोश",
    "बंदर", "हाथी", "शेर", "बाघ", "लोमड़ी", "भालू", "उल्लू", "मेंढक", "मछली", "कछुआ", "चूहा", "गिलहरी",
    "गाय", "बकरी", "घोड़ा", "बत्तख", "विलेन", "हीरो", "रोबोट", "बच्चा", "बच्ची", "लड़का", "लड़की",
    "पेट", "क्रीचर", "मॉन्स्टर",
)


def names_a_creature(text: str) -> bool:
    return bool(text) and _matches_any(text, CREATURE_WORDS)


def prop_kind_from_words(text: str) -> str | None:
    """The drawable small-prop kind a free-text name refers to, longest keyword first."""

    if not text:
        return None
    best: tuple[int, str] | None = None
    for kind, kws in PROP_KEYWORDS:
        for word in kws:
            if _matches_any(text, (word,)) and (best is None or len(word) > best[0]):
                best = (len(word), kind)
    return best[1] if best else None


# Words that name an object when they ARE the object's name, but in running narration usually mean
# something else ("take note", "a star player", "the screen went dark"). Not used to add props from narration.
_NAME_ONLY_WORDS = frozenset({
    "note", "page", "message", "card", "screen", "monitor", "star", "stars", "gold", "money", "table", "seed",
    "glass of", "file", "report", "chart", "drawing", "orange", "present", "plaster", "tablet", "box", "पैसे",
    "heart", "दिल", "हार्ट",
})


def extract_story_props(text: str, *, limit: int = 2) -> list[str]:
    """Return ONLY story-grounded prop kinds explicitly referenced in scene text."""
    found: list[str] = []
    for kind, kws in PROP_KEYWORDS:
        if _matches_any(text, tuple(word for word in kws if word not in _NAME_ONLY_WORDS)):
            found.append(kind)
            if len(found) >= limit:
                break
    return found


def infer_pose_and_expression(text: str, *, default_pose: str = "talk", default_expr: str = "neutral") -> tuple[str, str]:
    """Map story verbs & emotions (English + Hindi) to authentic character poses & expressions."""
    lower = text.lower()
    pose = default_pose
    expr = default_expr

    # Action / pose cues (specific first)
    if _matches_any(lower, ("stethoscope", "examine", "checking", "heartbeat", "checkup", "जाँच", "धड़कन", "स्टेथोस्कोप")):
        pose = "examine"
    elif _matches_any(lower, ("write", "writing", "wrote", "prescription", "note", "लिख", "नुस्खा", "पर्ची")):
        pose = "write"
    elif _matches_any(lower, ("give", "gives", "hand", "hands", "offer", "pass", "देता", "दिया")):
        pose = "hand_over"
    elif _matches_any(lower, ("hop", "hopping", "hops", "bounce", "कूद", "उछल")):
        pose = "hop"
    elif _matches_any(lower, ("dance", "dancing", "jump with joy", "celebrate", "cheer", "नाच", "खुशी से")):
        pose = "celebrate"
    elif _matches_any(lower, ("kneel", "bend down", "pick up", "carefully", "झुक", "उठा")):
        pose = "kneel"
    elif _matches_any(lower, ("fly", "flying", "soar", "उड़")):
        pose = "fly"
    elif _matches_any(lower, ("run", "running", "sprint", "chase", "escape", "दौड़", "भाग")):
        pose = "run"
    elif _matches_any(lower, ("walk", "walking", "stroll", "enter", "arrived", "comes in", "चल", "आ पहुँचा", "आता है")):
        pose = "walk"
    elif _matches_any(lower, ("sit", "sitting", "sat", "chair", "behind a wooden desk", "behind a desk", "बैठ", "कुर्सी")):
        pose = "sit"
    elif _matches_any(lower, ("jump", "leap", "छलांग")):
        pose = "jump"
    elif _matches_any(lower, ("point", "discover", "spotted", "notices", "looks at", "दिखा", "देखो")):
        pose = "point"
    elif _matches_any(lower, ("wave", "greet", "hello", "goodbye", "नमस्ते")):
        pose = "wave"
    elif _matches_any(lower, ("hug", "embrace", "गले")):
        pose = "hug"
    elif _matches_any(lower, ("think", "ponder", "wonder", "सोच")):
        pose = "think"

    # Emotion / expression cues
    if _matches_any(lower, ("laugh", "laughing", "hilarious", "funny", "हँस", "हंस")):
        expr = "laughing"
    elif _matches_any(lower, ("shock", "surpris", "amazed", "astonish", "हैरान", "चौंक")):
        expr = "shocked"
    elif _matches_any(lower, ("nervous", "worried", "scared", "afraid", "hurt", "injured", "pain", "sad", "cry", "नर्वस", "चिंता", "चोट", "उदास", "रो")):
        expr = "sad"
    elif _matches_any(lower, ("angry", "furious", "mad", "shout", "गुस्सा")):
        expr = "angry"
    elif _matches_any(lower, ("serious", "focused", "carefully", "determined", "गंभीर", "ध्यान")):
        expr = "determined"
    elif _matches_any(lower, ("confused", "puzzled", "उलझन")):
        expr = "confused"
    elif _matches_any(lower, ("proud", "triumph", "गर्व")):
        expr = "proud"
    elif _matches_any(lower, ("excited", "thrilled", "joy", "delight", "उत्साह")):
        expr = "excited"
    elif _matches_any(lower, ("happy", "smile", "smiling", "glad", "cheerful", "खुश", "मुस्कुरा")):
        expr = "happy"

    return pose, expr


def character_aliases(char: dict[str, Any]) -> list[str]:
    """Build multilingual aliases/tokens that identify a character in scene text."""
    if char.get("block"):  # a block-world cast member: only its own name counts, "giant" or "king" in its role does not
        spoken = str(char.get("name") or "").strip().lower()
        known = str(char.get("id") or "").strip().lower()
        return [alias for alias in dict.fromkeys((spoken, known, known.removeprefix("char_").replace("_", " "))) if len(alias) >= 3]
    aliases: list[str] = []
    for field in ("name", "role", "id"):
        val = str(char.get(field) or "").strip()
        if not val:
            continue
        aliases.append(val.lower())
        for tok in re.split(r"[\s_\-/]+", val.lower()):
            if len(tok) >= 3 and tok not in {"char", "the", "and", "chief", "lead", "protagonist", "companion"}:
                aliases.append(tok)

    rig = str(char.get("rig_type") or "").lower()
    for species, kws in SPECIES_KEYWORDS:
        if species == rig:
            aliases.extend(kws)
    for role_rig, kws in ROLE_RIG_KEYWORDS:
        if role_rig == rig or _matches_any(f"{char.get('name', '')} {char.get('role', '')}", kws):
            aliases.extend(kws)

    if _matches_any(f"{char.get('name', '')} {char.get('role', '')}", ("patient", "मरीज")):
        aliases.extend(("patient", "मरीज"))

    # Deduplicate preserving order
    seen: set[str] = set()
    out: list[str] = []
    for a in aliases:
        if a and a not in seen:
            seen.add(a)
            out.append(a)
    return out


# A chant ("जय श्री राम!", "Jai Hanuman") praises someone; it does not put them in the scene.
_INVOCATION = re.compile(r"(?:जय|jai|jay)\s+(?:(?:श्री|shri|shree|sri)\s+)?[^\s!,.।?]+", re.IGNORECASE)


def character_mentioned_in_text(char: dict[str, Any], text: str) -> bool:
    """Return True if the character is clearly referenced in scene narration/action/visual_prompt."""
    aliases = character_aliases(char)
    return _matches_any(_INVOCATION.sub(" ", text), tuple(aliases))
