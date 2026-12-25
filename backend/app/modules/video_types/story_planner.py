"""Story-driven original cast, environment, choreography planner, and character consistency validator.

Guarantees every video gets topic-derived original characters, story-matched
environments (never hardcoded reference copies), rich multi-actor animation
choreography, structured scene-level mapping, and real semantic consistency validation.
"""

from __future__ import annotations

import hashlib

from app.modules.video_types.presets import RenderableVideoType, resolve_video_type
from app.modules.video_types.scene_director import (
    GROUND_Y_MAX,
    GROUND_Y_MIN,
    build_story_blueprint,
)
from app.modules.video_types.semantics import (
    ANIMAL_RIGS,
    SPECIES_KEYWORDS,
    character_mentioned_in_text,
    infer_environment_rich,
    infer_rig_and_costume,
    parse_color_hex,
)
from app.schemas.script import (
    AccessoryKind,
    CharacterSpec,
    EnvironmentTheme,
    HairStyle,
    RigType,
    ScriptPayload,
    StageBackground,
    TimeOfDay,
    WeatherKind,
)

# Original character name pools & palettes seeded deterministically from the topic
LEAD_NAMES = [
    "Aarav", "Maya", "Kabir", "Zara", "Rohan", "Nia", "Dev", "Tara",
    "Leo", "Mila", "Sora", "Kian", "Ananya", "Vihaan", "Eli", "Riya",
]
COMPANION_NAMES = [
    "Bittu", "Pip", "Momo", "Nova", "Toby", "Koko", "Riku", "Sam",
    "Chintu", "Luna", "Golu", "Vex", "Nori", "Piku", "Ollie", "Zed",
]
OUTFIT_PALETTES = [
    ("#2563EB", "#F59E0B"),  # cobalt & amber
    ("#0F766E", "#FB7185"),  # teal & coral
    ("#7C3AED", "#38BDF8"),  # violet & sky
    ("#DC2626", "#FDE047"),  # crimson & sun
    ("#16A34A", "#F97316"),  # emerald & tangerine
    ("#DB2777", "#60A5FA"),  # magenta & azure
    ("#D97706", "#34D399"),  # ochre & mint
    ("#4F46E5", "#F472B6"),  # indigo & pink
]
SKIN_TONES = ["#F5CBA7", "#E5B28A", "#C98E63", "#9F6B46", "#FAD7BD", "#DDA67B"]
HAIR_COLORS = ["#1E1B18", "#3B281E", "#6B4226", "#1C2541", "#4A2C2A", "#2C2C34"]
HAIR_STYLES: list[HairStyle] = ["short", "spiky", "bob", "curly", "bun", "cap", "hoodie"]
ACCESSORIES: list[AccessoryKind] = ["none", "glasses", "backpack", "scarf", "headphones", "tie", "badge", "hat"]


def _seed_bytes(key: str) -> bytes:
    return hashlib.sha256(key.encode("utf-8", errors="ignore")).digest()


def infer_environment(text: str) -> tuple[EnvironmentTheme, TimeOfDay, WeatherKind, list[str]]:
    """Infer an original story-matched setting from topic/story text (never copies reference cliffs)."""
    theme, tod, weather, elems = infer_environment_rich(text)
    if theme == "modern_room" and not any(
        w in text.lower() for w in ("room", "bedroom", "home", "desk", "house", "कमरा", "घर")
    ):
        choices: list[tuple[EnvironmentTheme, TimeOfDay, WeatherKind, list[str]]] = [
            ("city_street", "day", "clouds", ["buildings", "streetlamp", "trees"]),
            ("cafe", "sunset", "clear", ["table", "lamps", "window"]),
            ("forest", "morning", "clouds", ["trees", "hills", "birds"]),
            ("modern_room", "day", "clear", ["desk", "window", "bookshelf"]),
            ("park", "day", "clouds", ["trees", "bench", "flowers"]),
        ]
        return choices[_seed_bytes(text)[0] % len(choices)]
    return theme, tod, weather, elems  # type: ignore[return-value]


def _infer_rig_types(text: str, video_type: RenderableVideoType) -> tuple[RigType, RigType]:
    lead_rig, _ = infer_rig_and_costume(name=text, role="", appearance_prompt=text, current_rig="human")
    if lead_rig == "human" and video_type == "3d_animated":
        lead_rig = "stylized_hero"

    # Look for a second distinct species in text for companion
    comp_rig: str = "human" if lead_rig != "stylized_hero" else "stylized_hero"
    lower = text.lower()
    for species, kws in SPECIES_KEYWORDS:
        if species != lead_rig and any(k in lower for k in kws):
            comp_rig = species
            break
    return lead_rig, comp_rig  # type: ignore[return-value]


def build_original_characters(topic: str, title: str, series: str, video_type: RenderableVideoType) -> list[CharacterSpec]:
    """Generate 2 distinct, original, topic-matched characters."""
    seed = _seed_bytes(f"{topic}|{title}|{series}")
    lead_rig, comp_rig = _infer_rig_types(f"{topic} {title} {series}", video_type)
    lead_outfit, lead_accent = OUTFIT_PALETTES[seed[0] % len(OUTFIT_PALETTES)]
    comp_outfit, comp_accent = OUTFIT_PALETTES[(seed[0] + 3) % len(OUTFIT_PALETTES)]

    lead = CharacterSpec(
        id="lead",
        name=LEAD_NAMES[seed[1] % len(LEAD_NAMES)],
        role="protagonist",
        rig_type=lead_rig,
        color=lead_outfit,
        outfit_color=lead_outfit,
        skin_color=SKIN_TONES[seed[2] % len(SKIN_TONES)],
        accent=lead_accent,
        hair_style="antenna" if lead_rig == "robot" else ("ears" if lead_rig in ANIMAL_RIGS else HAIR_STYLES[seed[3] % len(HAIR_STYLES)]),
        hair_color=HAIR_COLORS[seed[4] % len(HAIR_COLORS)],
        accessory=ACCESSORIES[seed[5] % len(ACCESSORIES)],
        personality="curious, expressive, resourceful",
        appearance_prompt=f"Original animated {lead_rig} protagonist wearing {lead_outfit} outfit with {lead_accent} accents.",
    )
    companion = CharacterSpec(
        id="companion",
        name=COMPANION_NAMES[seed[6] % len(COMPANION_NAMES)],
        role="companion",
        rig_type=comp_rig,
        color=comp_outfit,
        outfit_color=comp_outfit,
        skin_color=SKIN_TONES[(seed[2] + 2) % len(SKIN_TONES)],
        accent=comp_accent,
        hair_style="antenna" if comp_rig == "robot" else ("ears" if comp_rig in ANIMAL_RIGS else HAIR_STYLES[(seed[3] + 2) % len(HAIR_STYLES)]),
        hair_color=HAIR_COLORS[(seed[4] + 2) % len(HAIR_COLORS)],
        accessory=ACCESSORIES[(seed[5] + 3) % len(ACCESSORIES)],
        personality="witty, reactive, supportive sidekick",
        appearance_prompt=f"Original animated {comp_rig} companion wearing {comp_outfit} outfit with {comp_accent} accents.",
    )
    return [lead, companion]


def build_original_backgrounds(topic: str, title: str, scenes: list) -> list[StageBackground]:
    """Generate 1–2 original story-matched environments derived from the story text."""
    combined = " ".join(
        [topic, title]
        + [getattr(s, "narration", "") + " " + getattr(s, "setting_description", "") for s in scenes]
    )
    theme1, tod1, weather1, elems1 = infer_environment(combined)
    bg1 = StageBackground(
        id="env_main",
        theme=theme1,
        time_of_day=tod1,
        weather=weather1,
        description=f"Original {theme1.replace('_', ' ')} setting tailored to '{title}' ({tod1}, {weather1}).",
        prompt=f"Original animated background of a {theme1.replace('_', ' ')} at {tod1}, vibrant storytelling art, no text or logos.",
        elements=elems1,
    )
    alt_tod: TimeOfDay = "sunset" if tod1 == "day" else ("day" if tod1 == "night" else "morning")
    second_half = " ".join([getattr(s, "narration", "") for s in scenes[len(scenes) // 2 :]])
    theme2, tod2, weather2, elems2 = infer_environment(second_half or combined)
    if theme2 == theme1:
        tod2 = alt_tod
    bg2 = StageBackground(
        id="env_climax",
        theme=theme2,
        time_of_day=tod2,
        weather=weather2,
        description=f"Dynamic {theme2.replace('_', ' ')} scene for the turning point of '{title}' ({tod2}).",
        prompt=f"Original animated background of a {theme2.replace('_', ' ')} at {tod2}, cinematic lighting, no text or logos.",
        elements=elems2,
    )
    return [bg1, bg2]


def plan_story_assets(payload: ScriptPayload, video_type: RenderableVideoType | None = None) -> ScriptPayload:
    """Ensure a ScriptPayload has original cast, story-matched environments, and reconciled choreography."""
    resolved = video_type or resolve_video_type(payload.video_type, series=payload.series, title=payload.title)
    data = payload.model_dump()

    # Build original cast when script has none
    if not data.get("characters"):
        data["characters"] = [
            c.model_dump()
            for c in build_original_characters(payload.topic, payload.title, payload.series, resolved)
        ]

    # Build original backgrounds when script has none
    if not data.get("stage_backgrounds"):
        data["stage_backgrounds"] = [
            b.model_dump()
            for b in build_original_backgrounds(payload.topic, payload.title, payload.scenes)
        ]

    base = ScriptPayload.model_validate(data)
    reconciled, _blueprints = build_story_blueprint(base, resolved)
    from app.modules.video_types.picture_text import enforce_picture_language

    reconciled, _removed = enforce_picture_language(reconciled)
    return reconciled


def validate_character_consistency(payload: ScriptPayload, video_type: RenderableVideoType) -> dict:
    """Validate cast definitions, profile fidelity, cross-scene presence, grounding, and environment fit."""
    issues: list[str] = []
    cast = {c.id: c for c in payload.characters}
    cast_dicts = [c.model_dump() for c in payload.characters]
    character_driven = video_type in {"2d_animated", "3d_animated", "cartoon", "hybrid", "block_world"}

    if character_driven and not cast:
        issues.append("No original character profiles defined for character-driven animation")

    # 1. Profile fidelity checks (species vs rig_type, valid hex colors)
    profile_mismatches = 0
    for spec in payload.characters:
        expected_rig, _ = infer_rig_and_costume(
            name=spec.name,
            role=spec.role,
            appearance_prompt=spec.appearance_prompt,
            personality=spec.personality,
            current_rig=spec.rig_type,
            current_costume=spec.costume,
        )
        # A cast member looks the way the owner set it: "सिंह" in a surname does not make a lion.
        if expected_rig in ANIMAL_RIGS and spec.rig_type != expected_rig and not spec.locked:
            profile_mismatches += 1
            issues.append(f"Character '{spec.name}' describes '{expected_rig}' but rig_type is '{spec.rig_type}'")
        for field_name in ("skin_color", "outfit_color", "accent"):
            val = getattr(spec, field_name, "")
            if not parse_color_hex(val):
                profile_mismatches += 1
                issues.append(f"Character '{spec.name}' has invalid {field_name}: '{val}'")

    # 2. Cross-scene presence, grounding, and orphan check
    orphan_refs: set[str] = set()
    animated_scenes = 0
    seen_characters: set[str] = set()
    missing_mentions = 0
    floating_actors = 0

    for idx, scene in enumerate(payload.scenes):
        if scene.actors:
            animated_scenes += 1
        present_ids = {a.character_id for a in scene.actors}
        for actor in scene.actors:
            seen_characters.add(actor.character_id)
            if actor.character_id not in cast:
                orphan_refs.add(actor.character_id)
            if actor.pose not in {"fly", "climb"} and (actor.y < GROUND_Y_MIN or actor.y > GROUND_Y_MAX):
                floating_actors += 1
                issues.append(f"Scene {idx + 1} actor '{actor.character_id}' is not grounded on floor (y={actor.y:.2f})")

        if character_driven and not scene.actors and scene.visual_role != "graphic":
            issues.append(f"Scene {idx + 1} has no animated actors")

        if character_driven:
            scene_text = f"{scene.narration} {scene.action_description} {scene.visual_prompt}"
            for cdict in cast_dicts:
                if character_mentioned_in_text(cdict, scene_text) and cdict["id"] not in present_ids:
                    missing_mentions += 1
                    issues.append(f"Scene {idx + 1} mentions '{cdict['name']}' in narration/action but omits them from actors")

    if orphan_refs:
        issues.append(f"Undefined character references: {', '.join(sorted(orphan_refs))}")

    bg_ids = {bg.id for bg in payload.stage_backgrounds}
    if character_driven and not bg_ids:
        issues.append("No original environment backgrounds defined")

    total_scenes = max(1, len(payload.scenes))
    score = 100.0
    score -= min(40.0, len(orphan_refs) * 20.0)
    score -= min(30.0, profile_mismatches * 15.0)
    score -= min(25.0, missing_mentions * 10.0)
    score -= min(20.0, floating_actors * 8.0)
    if character_driven:
        coverage = animated_scenes / total_scenes
        if coverage < 0.7:
            score -= (0.7 - coverage) * 50.0
    if not cast and character_driven:
        score -= 40.0
    score = round(max(0.0, min(100.0, score)), 1)

    return {
        "passed": len(issues) == 0,
        "score": score,
        "characters_defined": len(cast),
        "characters_used": len(seen_characters),
        "environments_defined": len(bg_ids),
        "animated_scenes": animated_scenes,
        "total_scenes": len(payload.scenes),
        "issues": issues,
    }
