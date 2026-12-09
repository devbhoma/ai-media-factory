from app.schemas.script import ScriptPayload
from app.textutil import significant_words

OPENERS = [
    ("kitchen", "clock", "kettle"),
    ("harbor", "lantern", "tide"),
    ("rooftop", "antenna", "wind"),
    ("library", "lamp", "dust"),
    ("station", "ticket", "echo"),
    ("garden", "hose", "shadow"),
]


def _bucket(title: str) -> tuple[str, str, str]:
    return OPENERS[sum(title.encode()) % len(OPENERS)]


def _strip_what_if(title: str) -> str:
    lowered = title.lower()
    for prefix in ("what if ", "what happens if "):
        if lowered.startswith(prefix):
            rest = title[len(prefix) :].strip()
            return rest or title
    return title


def build_template_script(title: str, series: str, angle: str, audience: str) -> dict:
    place, prop, detail = _bucket(title)
    short_title = " ".join(title.split())
    if len(short_title) > 90:
        short_title = short_title[:87].rstrip() + "..."
    subject = _strip_what_if(short_title)
    if series in {"strange_facts", "science_facts"}:
        hook = f"This sounds fake, but {short_title} starts with one detail."
    elif series in {"funny_situations", "ai_comedy"}:
        hook = f"Nobody expects {short_title} to turn out like this."
    elif series == "mystery":
        hook = f"Nobody can explain {short_title}."
    elif series == "puzzles":
        hook = f"Look once. {short_title}"
    elif series == "future":
        hook = f"Look ahead. {short_title}"
    elif series == "gaming":
        hook = f"The round starts with {short_title}."
    else:
        hook = f"What if {subject} lasted longer than a headline?"
    if len(hook) > 180:
        hook = hook[:177].rstrip() + "..."
    roles = ["image", "graphic", "punch_in"] * 4
    motions = ["zoom_in", "snap", "zoom_out", "pan_left"] * 3
    headlines = [
        "Wait",
        "First hit",
        "Closer",
        "Then",
        "Spreads",
        "Look",
        "Worse",
        "Now",
        "Hold on",
        "See it",
        "The turn",
        "Again",
    ]
    spoken = [
        hook,
        f"First, the {prop} in that {place} reacts to {short_title}.",
        f"Move closer. {short_title} is already changing the {prop}.",
        f"Then {short_title} reaches the {detail}.",
        f"The {detail} spreads through the {place} because of {short_title}.",
        f"Look again. {short_title} does not stay small.",
        f"It gets worse for anyone near that {prop}.",
        f"Now the whole {place} feels {short_title}.",
        f"Hold on. One fix for {short_title} makes the {prop} fail.",
        f"See the {place} after {short_title} lands.",
        f"The turn is the habit {short_title} breaks.",
        f"That is why {short_title} sticks. Watch the next one.",
    ]
    durations = [2.4, 2.6, 2.4, 2.8, 2.8, 2.6, 3.0, 2.8, 2.6, 3.0, 2.8, 2.6]
    scenes = []
    for index, role in enumerate(roles):
        scenes.append(
            {
                "visual_prompt": (
                    f"Original illustration of a {place} with a {prop} showing {short_title}, no text, no logos"
                    if role == "image"
                    else ""
                ),
                "narration": spoken[index],
                "duration_seconds": durations[index],
                "on_screen_text": headlines[index],
                "visual_role": role,
                "motion": motions[index],
            }
        )
    narration = " ".join(scene["narration"] for scene in scenes)
    fact_claims = []
    if series in {"what_if", "strange_facts", "science_facts"}:
        fact_claims = [f"Check the real-world claim behind: {short_title}"]
    tags = significant_words(short_title)[:8] or ["curiosity"]
    yt_title = short_title if len(short_title) >= 8 else hook[:100]
    payload = {
        "topic": title[:300],
        "audience": audience[:200] or "General audience",
        "format": "short",
        "duration_target_seconds": 33,
        "hook": hook,
        "narration": narration,
        "scenes": scenes,
        "voice": {"tone": "curious", "speed": "brisk", "emotion": "engaged"},
        "ending": scenes[-1]["narration"],
        "cta": "Subscribe if you want the next original scenario.",
        "title": yt_title[:100],
        "description": (
            f"{hook} An original short about {short_title}. "
            "Built as curiosity entertainment, not a retelling of someone else's video."
        )[:2000],
        "tags": tags,
        "thumbnail_concept": f"Big text over a {place} illustration featuring a {prop}.",
        "fact_claims": fact_claims,
        "series": series,
        "character": None,
        "generator": "template",
        "angle": angle[:500],
    }
    return ScriptPayload.model_validate(payload).model_dump()
