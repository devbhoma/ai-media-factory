"""Repair small schema slips in model-written scripts instead of discarding the whole draft.

Writing models often pick a near-synonym for an enum ("dusk" for "sunset", "fog" for "clouds") or run a
label a few characters long. Those are fixable; only structural problems should fail a draft.
"""

from typing import Any

from pydantic import BaseModel, ValidationError

TIME_OF_DAY = {
    "dawn": "morning", "sunrise": "morning", "early_morning": "morning", "early morning": "morning",
    "noon": "day", "midday": "day", "afternoon": "day", "daytime": "day", "daylight": "day",
    "dusk": "sunset", "evening": "sunset", "twilight": "sunset", "golden_hour": "sunset", "golden hour": "sunset",
    "sundown": "sunset", "midnight": "night", "nighttime": "night", "late_night": "night", "late night": "night",
}

WEATHER = {
    "sunny": "clear", "fair": "clear", "calm": "clear", "none": "clear", "dry": "clear", "hot": "clear",
    "cloudy": "clouds", "overcast": "clouds", "fog": "clouds", "foggy": "clouds", "mist": "clouds", "misty": "clouds",
    "haze": "clouds", "hazy": "clouds", "smoke": "clouds", "smoky": "clouds", "steam": "clouds", "humid": "clouds",
    "rainy": "rain", "drizzle": "rain", "storm": "rain", "stormy": "rain", "thunderstorm": "rain", "downpour": "rain",
    "mud": "rain", "muddy": "rain", "wet": "rain", "splash": "rain",
    "snowy": "snow", "blizzard": "snow", "ice": "snow", "icy": "snow", "frost": "snow", "sleet": "snow",
    "wind": "windy", "breezy": "windy", "dust": "windy", "dusty": "windy", "sandstorm": "windy", "gale": "windy",
    "starry": "stars", "starlight": "stars", "night_sky": "stars", "aurora": "stars",
    "underwater": "bubbles", "bubbly": "bubbles",
    "lightning": "sparks", "electric": "sparks", "fire": "sparks", "embers": "sparks", "fireworks": "sparks", "magic": "sparks",
}

SYNONYMS = {"time_of_day": TIME_OF_DAY, "weather": WEATHER}

# Weather words that can sit inside longer phrases ("light evening fog"), checked in this order.
_KEYWORDS = {
    "time_of_day": ("night", "sunset", "morning", "day"),
    "weather": ("rain", "snow", "cloud", "wind", "star", "bubble", "spark", "clear"),
}


def _map_enum(field: str, value: Any, allowed: list[str]) -> str | None:
    text = str(value or "").strip().lower().replace("-", "_")
    if text in allowed:
        return text
    mapped = SYNONYMS.get(field, {}).get(text) or SYNONYMS.get(field, {}).get(text.replace("_", " "))
    if mapped in allowed:
        return mapped
    for word in text.replace("_", " ").split():
        mapped = SYNONYMS.get(field, {}).get(word)
        if mapped in allowed:
            return mapped
    for keyword in _KEYWORDS.get(field, ()):
        if keyword in text:
            match = next((item for item in allowed if item.startswith(keyword)), None)
            if match:
                return match
    return None


def _parent(payload: Any, loc: tuple) -> tuple[Any, Any] | None:
    node = payload
    for part in loc[:-1]:
        try:
            node = node[part]
        except (KeyError, IndexError, TypeError):
            return None
    key = loc[-1]
    try:
        node[key]
    except (KeyError, IndexError, TypeError):
        return None
    return node, key


def _trim(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    space = cut.rfind(" ")
    return (cut[:space] if space >= limit * 0.6 else cut).rstrip(" ,;:-")


def repair_once(payload: dict, error: ValidationError) -> list[str]:
    """Fix what can be fixed in place. Returns a note per change; empty means nothing was repairable."""

    notes: list[str] = []
    removals: list[tuple[Any, Any]] = []
    for item in error.errors():
        loc = tuple(part for part in item["loc"] if not (isinstance(part, str) and ("[" in part or part.startswith("function"))))
        if not loc:
            continue
        found = _parent(payload, loc)
        if found is None:
            continue
        node, key = found
        kind = item["type"]
        ctx = item.get("ctx") or {}
        field = key if isinstance(key, str) else ""
        if kind == "literal_error":
            allowed = [part.strip().strip("'") for part in str(ctx.get("expected", "")).replace(" or ", ",").split(",") if part.strip()]
            mapped = _map_enum(field, node[key], allowed)
            if mapped is not None:
                notes.append(f"{'.'.join(map(str, loc))}: {node[key]!r} -> {mapped!r}")
                node[key] = mapped
            elif isinstance(node, dict):
                notes.append(f"{'.'.join(map(str, loc))}: dropped {node[key]!r}")
                removals.append((node, key))
        elif kind == "string_too_long" and isinstance(node[key], str):
            node[key] = _trim(node[key], int(ctx.get("max_length", len(node[key]))))
            notes.append(f"{'.'.join(map(str, loc))}: trimmed")
        elif kind == "too_long" and isinstance(node[key], list):
            node[key] = node[key][: int(ctx.get("max_length", len(node[key])))]
            notes.append(f"{'.'.join(map(str, loc))}: shortened list")
    for node, key in removals:
        node.pop(key, None)
    return notes


def validate_with_repair(model: type[BaseModel], payload: dict, passes: int = 4) -> tuple[BaseModel, list[str]]:
    """Validate, repairing enum synonyms and over-long values between passes. Re-raises if still invalid."""

    notes: list[str] = []
    for attempt in range(passes + 1):
        try:
            return model.model_validate(payload), notes
        except ValidationError as exc:
            if attempt == passes:
                raise
            changed = repair_once(payload, exc)
            if not changed:
                raise
            notes.extend(changed)
    raise AssertionError("unreachable")
