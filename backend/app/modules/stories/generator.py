"""Story brief generation. A brief is the cheap step: title, cast, setting and beats, not the full script."""

import json
import re
import zlib

from app.integrations.llm import extract_json

STORY_PROMPT_VERSION = "story-v4"

# A model on this Mac has good premises but lets stories fade out ("the boy is tired"): it needs the ending spelled out.
LOCAL_ENDING_RULES = (
    "Before anything else decide the ending, and make the story lead to it. For comedy: someone gives an order or shows "
    "off, it is taken literally or tested, and in the last beat it comes back on THAT SAME person. climax says exactly "
    "what happens to them; ending is the exact last line, in the story's language, one short comeback said by another "
    "character that repeats or twists the first person's own words. Someone being tired, scared, shocked or confused is "
    "not an ending, and a sound effect is not a joke. For devotional or moral stories: climax is the known event told "
    "concretely, ending is one line with the lesson. Every item must have a different ending."
)

STORY_SYSTEM = (
    "You are the story developer for an original animated YouTube channel. Given one reusable topic, write "
    "N distinct story briefs that could each become its own video. Return a JSON array only, one object per story with: "
    "title (8-90 chars, curiosity-driven, no clickbait lies), summary (2 sentences), concept (the original idea in one line), "
    "hook (the spoken first line, under 2 seconds to grab attention), "
    "characters [{name, kind (human|cartoon|animal|robot|fantasy|talking_object|custom), description (appearance, clothing, colours, personality), role}], "
    "setting (environment and time of day), progression (3-6 short beats), conflict, climax, ending (with the twist if any), "
    "estimated_duration_s, target_audience, suggested_production {production_style, visual_style, character_types}, "
    "content_nature (fiction|factual|mixed), engagement_estimate (0-100, your honest prediction), engagement_rationale, "
    "language (hi|en: the language in production_preferences unless this premise clearly works better in the other one, for example English wordplay or a global tech topic), language_reason (empty when you keep the default). "
    "Rules: every story needs a different take from each other and from avoid_titles. "
    "TOPIC BRIEF: when topic_description describes a specific situation (who, what goes wrong, the joke), every story "
    "tells exactly that situation with those people; vary the turns, jokes and payoff, never swap in a different "
    "premise, place or main character. Only an open topic (a theme with no situation) asks for different premises. "
    "Invent 100% original characters and worlds. Never use trademarked games, franchises, brands, real celebrities, "
    "or copyrighted characters, music, or assets. Follow the production preferences, storytelling styles, character "
    "preferences, duration and audience exactly. For factual or educational topics only state well-established facts and "
    "keep the story clearly framed; for fiction make it obviously fictional. Respect performance_notes as patterns to "
    "borrow, never titles to copy. "
    "SERIES AND CAST: when series is given, every story is an episode of it (same premise, its lesson_focus as the "
    "payoff). When cast is given, the recurring characters are exactly those cast members, by their exact names and "
    "descriptions; add at most one new one-off character only if the story needs it. Never turn a character into an "
    "object or an object into a character. "
    "SHORTS CRAFT: the hook is a spoken line that makes a viewer stay within 2 seconds (a question, a surprise, a "
    "problem); one clear lesson or payoff per story; at most two places; a beginning, a turn and an ending that pays "
    "off the hook. "
    "When made_for_kids is true: gentle, warm and positive; no violence, weapons, fear, romance, or unsafe behaviour "
    "a child could copy; simple words a 5-8 year old understands. "
    "When drawable is given, follow drawable_rule. "
    "VARIETY: avoid_shapes lists conflict+resolution pairs this series used recently; build each story on a "
    "different kind of problem and a different way it is solved. previous_episodes are earlier episodes of the "
    "series: keep the characters consistent with them, never retell one, and you may refer back to them."
)

KINDS = {"human", "cartoon", "animal", "robot", "fantasy", "talking_object", "custom"}

HEROES: dict[str, list[tuple[str, str]]] = {
    "robot": [
        ("Bolt", "a nervous delivery robot with one squeaky wheel and a blue antenna"),
        ("Unit Nine", "an overly polite silver cleaning robot with a mop arm"),
        ("Sprocket", "a tiny orange repair bot who is scared of heights"),
    ],
    "animal": [
        ("Pip", "a stubborn little goat in a red scarf"),
        ("Mango", "a hyperactive squirrel with a backpack of acorns"),
        ("Duma", "a sleepy hippo who hates hurrying"),
    ],
    "human": [
        ("Ravi", "a sleepy night-shift mechanic in grease-stained overalls"),
        ("Mira", "a fearless ten-year-old inventor with taped-up goggles"),
        ("Grandpa Joe", "a retired pilot who still wears his flight jacket"),
    ],
    "cartoon": [
        ("Blip", "a bouncy paper cup with huge eyes"),
        ("Zig", "a zig-zag shaped hero with lightning-fast legs"),
        ("Momo", "a round, cheerful dumpling-shaped buddy"),
    ],
    "fantasy": [
        ("Ember", "a tiny dragon who cannot breathe fire yet"),
        ("Willow", "a forest sprite who glows when nervous"),
        ("Grumble", "a friendly mountain troll who collects teacups"),
    ],
    "talking_object": [
        ("Cone", "a talking traffic cone who wants to be famous"),
        ("Toastie", "a toaster with big dreams and a short temper"),
        ("Tick", "an old alarm clock that is always five minutes late"),
    ],
    "none": [("The World", "no characters; the environment and objects carry the story")],
}

TEMPLATES = [
    "{hero} Takes On {theme}",
    "The Day {hero} Broke Every Rule of {theme}",
    "{hero} and the Impossible {theme} Challenge",
    "Nobody Believed {hero} Could Survive {theme}",
    "{hero} Gets Lost Inside {theme}",
    "{hero}'s Secret {theme} Plan",
    "What {hero} Found at the End of {theme}",
    "{hero} vs the Unbeatable {theme} Champion",
]

TWISTS = [
    "the rival was secretly helping all along",
    "the finish line turns out to be a mirror",
    "it was a training simulation the whole time",
    "the smallest mistake becomes the winning move",
    "the grand prize is a single banana",
    "the audience is asked to pick the ending",
    "the map was upside down from the start",
    "a tiny forgotten ally saves the day",
]

SETTINGS = [
    "a crumbling mountain pass at sunset",
    "a neon city rooftop at night",
    "a muddy jungle trail after heavy rain",
    "a frozen lake under the northern lights",
    "a crowded market street at noon",
    "a giant desert canyon with echoing walls",
    "a floating island workshop above the clouds",
    "a cluttered garage at midnight",
]

_WHAT_IF = re.compile(r"^\s*what\s+if\s+", re.IGNORECASE)


def theme_from(title: str) -> str:
    cleaned = _WHAT_IF.sub("", title).strip().rstrip("?!.")
    words = cleaned.split()
    return " ".join(words[:6]) if words else "the Unknown"


def fallback_briefs(topic_title: str, config: dict, count: int, offset: int) -> list[dict]:
    """Deterministic, varied briefs used when no writing model is configured."""

    seed = zlib.crc32(topic_title.encode("utf-8"))
    kinds = [kind for kind in (config.get("character_types") or []) if kind in HEROES]
    pool = [hero for kind in (kinds or ["robot", "animal", "human", "cartoon", "fantasy", "talking_object"]) for hero in HEROES[kind]]
    theme = theme_from(topic_title)
    low = int(config.get("duration_min_s") or 30)
    high = int(config.get("duration_max_s") or 50)
    briefs = []
    for i in range(count):
        k = offset + i
        name, description = pool[(seed + k) % len(pool)]
        template = TEMPLATES[(seed // 7 + k) % len(TEMPLATES)]
        cycle = k // len(TEMPLATES)  # shift twist/setting each time the templates wrap around
        twist = TWISTS[(seed // 13 + k * 3 + cycle) % len(TWISTS)]
        setting = SETTINGS[(seed // 17 + k * 5 + 3 * cycle) % len(SETTINGS)]
        title = template.format(hero=name, theme=theme)[:100]
        briefs.append(
            {
                "title": title,
                "summary": f"{name}, {description}, faces {theme.lower()} in {setting}. Everything goes wrong until {twist}.",
                "concept": f"{name} tackles {theme.lower()} in {setting}; twist: {twist}.",
                "hook": f"{name} had exactly one chance, and it was already going wrong.",
                "characters": [] if name == "The World" else [
                    {"name": name, "kind": _kind_of(name), "description": description, "role": "protagonist"}
                ],
                "setting": setting,
                "progression": [
                    f"{name} arrives at {setting} full of confidence.",
                    f"The first attempt at {theme.lower()} fails in a funny way.",
                    f"{name} tries a bold new idea.",
                    f"Everything hangs on one last move, and {twist}.",
                ],
                "conflict": f"{name} is the least likely to succeed at {theme.lower()}.",
                "climax": f"One last attempt with everything on the line.",
                "ending": f"Twist: {twist}.",
                "estimated_duration_s": (low + high) // 2,
                "engagement_estimate": 50 + ((seed + k) % 21) - 10,
                "engagement_rationale": "Heuristic estimate; no writing model is configured.",
                "suggested_production": {},
            }
        )
    return briefs


def _kind_of(name: str) -> str:
    for kind, heroes in HEROES.items():
        if any(hero == name for hero, _ in heroes):
            return kind
    return "custom"


def build_prompt(
    *,
    topic_title: str,
    topic_description: str,
    keywords: list[str],
    category_path: list[str],
    content_nature: str,
    config_brief: dict,
    avoid_titles: list[str],
    count: int,
    performance_notes: list[str],
    guidance: str,
    series: dict | None = None,
    cast: list[dict] | None = None,
    drawable: dict | None = None,
    drawable_rule: str = "",
    made_for_kids: bool = False,
    avoid_shapes: list[str] | None = None,
    previous_episodes: list[dict] | None = None,
) -> str:
    return json.dumps(
        {
            "avoid_shapes": avoid_shapes or [],
            "previous_episodes": previous_episodes or [],
            "series": series,
            "cast": cast or [],
            "made_for_kids": made_for_kids,
            "drawable": drawable,
            "drawable_rule": drawable_rule,
            "topic": topic_title,
            "topic_description": topic_description,
            "keywords": keywords,
            "category": " > ".join(category_path),
            "content_nature": content_nature,
            "production_preferences": config_brief,
            "count": count,
            "avoid_titles": avoid_titles[:60],
            "performance_notes": performance_notes,
            "extra_guidance": guidance,
        },
        ensure_ascii=False,
    )


def parse_briefs(text: str) -> list[dict]:
    parsed = extract_json(text)
    if isinstance(parsed, dict):
        parsed = parsed.get("stories") or [parsed]
    if not isinstance(parsed, list):
        raise ValueError("Expected a list of stories")
    return [item for item in parsed if isinstance(item, dict)]


def normalize_characters(items) -> list[dict]:
    characters = []
    for item in items or []:
        if isinstance(item, dict) and str(item.get("name") or "").strip():
            kind = str(item.get("kind") or "custom").strip().lower().replace(" ", "_")
            characters.append(
                {
                    "name": str(item["name"]).strip()[:80],
                    "kind": kind if kind in KINDS else "custom",
                    "description": str(item.get("description") or "")[:400],
                    "role": str(item.get("role") or "")[:60],
                }
            )
    return characters[:8]


def normalize_brief(raw: dict, *, default_nature: str, default_duration: int) -> dict | None:
    title = " ".join(str(raw.get("title") or "").split())[:100]
    if len(title) < 8:
        return None
    characters = normalize_characters(raw.get("characters"))
    progression = raw.get("progression") or []
    if isinstance(progression, str):
        progression = [line.strip() for line in progression.split("\n") if line.strip()]
    try:
        duration = int(float(raw.get("estimated_duration_s") or default_duration))
    except (TypeError, ValueError):
        duration = default_duration
    try:
        engagement = float(raw.get("engagement_estimate") or 50)
    except (TypeError, ValueError):
        engagement = 50.0
    nature = str(raw.get("content_nature") or default_nature).lower()
    production = raw.get("suggested_production") if isinstance(raw.get("suggested_production"), dict) else {}
    return {
        "title": title,
        "summary": str(raw.get("summary") or "")[:1200],
        "concept": str(raw.get("concept") or "")[:600],
        "hook": str(raw.get("hook") or "")[:300],
        "characters": characters,
        "setting": str(raw.get("setting") or "")[:600],
        "progression": [str(beat)[:300] for beat in progression][:8],
        "conflict": str(raw.get("conflict") or "")[:600],
        "climax": str(raw.get("climax") or "")[:600],
        "ending": str(raw.get("ending") or "")[:600],
        "estimated_duration_s": max(10, min(3600, duration)),
        "target_audience": str(raw.get("target_audience") or "")[:200],
        "production_style": {key: production.get(key) for key in ("production_style", "visual_style", "character_types") if production.get(key)},
        "content_nature": nature if nature in {"fiction", "factual", "mixed"} else default_nature,
        "engagement_estimate": max(0.0, min(100.0, engagement)),
        "engagement_rationale": str(raw.get("engagement_rationale") or "")[:400],
        "language": str(raw.get("language") or "").strip().lower()[:8],
        "language_reason": str(raw.get("language_reason") or "")[:300],
    }
