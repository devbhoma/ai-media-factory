"""Structured Scene-Level Story Director & Script-to-Animation Blueprint Builder.

Bridges script generation, character profiling, environment selection, prop
grounding, spatial choreography, and animation engines so every generated scene
faithfully represents its narration, characters, actions, and setting.
"""

from __future__ import annotations

from typing import Any

from app.modules.video_types.entities import (
    AIR_VEHICLES,
    is_undrawable_prop,
    ENTITY_BY_KIND,
    VEHICLE_KINDS,
    build_entity_registry,
    entity_group,
    extract_scene_entities,
    infer_entity_action,
    scene_text_of,
    story_vehicle_of,
)
from app.modules.video_types.presets import RenderableVideoType, resolve_video_type
from app.modules.video_types.semantics import (
    THEME_HINTS,
    names_a_room,
    ANIMAL_RIGS,
    character_mentioned_in_text,
    extract_story_props,
    infer_accessory_from_text,
    infer_character_colors_from_prompt,
    infer_environment_rich,
    infer_pose_and_expression,
    infer_rig_and_costume,
    theme_supported,
    themes_compatible,
)
from app.schemas.script import (
    ActorBeat,
    CameraKeyframes,
    CharacterSpec,
    PropBeat,
    ScriptPayload,
    SfxEvent,
    StageBackground,
    StoryArc,
)

# Valid ground-plane Y band on the 1.35x stage canvas (horizon sits at 0.72; feet = y + ~0.08)
GROUND_Y_MIN = 0.65
GROUND_Y_MAX = 0.78
ACTOR_MIN_GAP = 0.18  # horizontal distance between two actors' centres so they never overlap
GROUND_Y_DEFAULT = 0.70

_GENERIC_FILLER_PROPS = {"spark", "label_pin"}


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _ground_y(y: float | None, pose: str) -> float:
    """Anchor grounded characters firmly on the stage floor instead of floating on walls."""
    if pose in {"fly", "climb"}:
        return _clamp(y if y is not None else 0.42, 0.24, 0.68)
    if y is None or y < GROUND_Y_MIN or y > GROUND_Y_MAX:
        return 0.71 if pose == "sit" else GROUND_Y_DEFAULT
    return y


def reconcile_characters(
    characters: list[dict[str, Any]],
    *,
    topic: str,
    title: str,
    series: str,
    video_type: RenderableVideoType,
) -> list[dict[str, Any]]:
    """Ensure every character profile has accurate species/rig, costume, hex colors, and canonical prompt."""
    reconciled: list[dict[str, Any]] = []
    for idx, raw in enumerate(characters):
        c = dict(raw)
        if c.get("locked"):
            # Character bible: keep the owner's design exactly; only make sure it validates.
            reconciled.append(CharacterSpec.model_validate(c).model_dump())
            continue
        name = str(c.get("name") or f"Character {idx + 1}").strip()
        role = str(c.get("role") or ("protagonist" if idx == 0 else "companion")).strip()
        appearance = str(c.get("appearance_prompt") or "").strip()
        personality = str(c.get("personality") or "").strip()
        combined = f"{name} {role} {appearance} {personality}"

        rig_type, costume = infer_rig_and_costume(
            name=name,
            role=role,
            appearance_prompt=appearance,
            personality=personality,
            current_rig=str(c.get("rig_type") or "human"),
            current_costume=str(c.get("costume") or "casual"),
        )
        accessory = infer_accessory_from_text(combined, current=str(c.get("accessory") or "none"), costume=costume)
        colors = infer_character_colors_from_prompt(
            appearance_prompt=f"{name} {role} {appearance}",
            rig_type=rig_type,
            costume=costume,
            skin_color=str(c.get("skin_color") or ""),
            outfit_color=str(c.get("outfit_color") or c.get("color") or ""),
            accent=str(c.get("accent") or ""),
            hair_color=str(c.get("hair_color") or ""),
        )

        hair_style = str(c.get("hair_style") or "short")
        if rig_type in ANIMAL_RIGS:
            hair_style = "ears"
        elif rig_type == "robot":
            hair_style = "antenna"

        if not appearance:
            costume_desc = f" wearing {costume.replace('_', ' ')}" if costume not in {"casual", "none"} else ""
            acc_desc = f" with {accessory}" if accessory != "none" else ""
            appearance = (
                f"Original animated {rig_type} character named {name} ({role}), "
                f"skin/fur {colors['skin_color']}, outfit {colors['outfit_color']}{costume_desc}{acc_desc}."
            )

        c.update(
            {
                "name": name,
                "role": role,
                "rig_type": rig_type,
                "costume": costume,
                "hair_style": hair_style,
                "accessory": accessory,
                "appearance_prompt": appearance[:400],
                **colors,
            }
        )
        reconciled.append(CharacterSpec.model_validate(c).model_dump())
    return reconciled


def reconcile_backgrounds(
    backgrounds: list[dict[str, Any]],
    *,
    topic: str,
    title: str,
    scenes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Reconcile environment themes & elements so backgrounds genuinely match the story's setting."""
    story_context = " ".join(
        [topic, title]
        + [f"{s.get('setting_description', '')} {s.get('narration', '')} {s.get('visual_prompt', '')}" for s in scenes]
    )
    inferred_story_theme, inferred_tod, inferred_weather, inferred_elements = infer_environment_rich(story_context)
    topic_mentions_cliff = any(w in (topic + " " + title).lower() for w in ("cliff", "climb", "rock", "mountain"))

    reconciled: list[dict[str, Any]] = []
    for raw in backgrounds:
        bg = dict(raw)
        bg_text = f"{bg.get('description', '')} {bg.get('prompt', '')} {' '.join(bg.get('elements') or [])} {story_context}"
        best_theme, best_tod, best_weather, best_elems = infer_environment_rich(bg_text)
        current_theme = str(bg.get("theme") or "modern_room")

        # Upgrade mismatched themes:
        # - e.g. "animal clinic inside a tree trunk" forced into "laboratory" -> "forest_clinic"
        # - e.g. "cliff_climb" when story isn't about cliffs -> story environment
        own_text = f"{bg.get('description', '')} {bg.get('prompt', '')} {' '.join(bg.get('elements') or [])}"
        own_theme, _, _, own_elems = infer_environment_rich(own_text)
        # The writer described one place but had to pick another theme (e.g. a swamp drawn as a desert).
        described_elsewhere = (
            own_theme in THEME_HINTS
            and theme_supported(own_theme, own_text)
            and not themes_compatible(current_theme, own_theme)
            and not theme_supported(current_theme, own_text)
        )
        if described_elsewhere:
            best_theme, best_elems = own_theme, own_elems
        should_upgrade = (
            described_elsewhere
            or (current_theme == "cliff_climb" and not topic_mentions_cliff)
            or (current_theme in {"laboratory", "lab"} and best_theme in {"forest_clinic", "clinic", "hospital"})
            or (current_theme in {"modern_room", "room", "custom"} and best_theme != "modern_room"
                and not (current_theme != "custom" and names_a_room(own_text)))
            or (current_theme == "forest" and best_theme == "forest_clinic")
        )
        if should_upgrade:
            bg["theme"] = best_theme
            if not bg.get("time_of_day"):
                bg["time_of_day"] = best_tod
            if not bg.get("weather") or (current_theme in {"laboratory", "lab"} and bg.get("weather") == "sparks"):
                bg["weather"] = best_weather
            merged_elems = list(dict.fromkeys([*(bg.get("elements") or []), *best_elems]))[:12]
            bg["elements"] = merged_elems
        else:
            # Still merge any explicitly mentioned scene elements (desk, shelf, plant, etc.)
            existing_elems = list(bg.get("elements") or [])
            if not existing_elems:
                bg["elements"] = best_elems[:12]

        reconciled.append(StageBackground.model_validate(bg).model_dump())

    if not reconciled:
        reconciled.append(
            StageBackground(
                id="env_main",
                theme=inferred_story_theme,  # type: ignore[arg-type]
                time_of_day=inferred_tod,  # type: ignore[arg-type]
                weather=inferred_weather,  # type: ignore[arg-type]
                description=f"Original {inferred_story_theme.replace('_', ' ')} environment for '{title}'.",
                prompt=f"Original animated {inferred_story_theme.replace('_', ' ')} setting, rich storytelling art, no text.",
                elements=inferred_elements,
            ).model_dump()
        )
    return reconciled


def _actor_clause_for(char: dict[str, Any], scene_text: str) -> str:
    """Extract the portion of scene text most relevant to this specific character."""
    # Split on sentence/conjunction boundaries to isolate per-character actions when possible
    parts = [p.strip() for p in scene_text.replace(" और ", ". ").replace(" while ", ". ").replace(" and ", ". ").split(".") if p.strip()]
    matched = [p for p in parts if character_mentioned_in_text(char, p)]
    return " ".join(matched) if matched else scene_text


def _place_prop_for_scene(
    kind: str,
    actors: list[dict[str, Any]],
    cast_map: dict[str, dict[str, Any]],
    scene_text: str,
    near_x: float | None = None,
    holder: str | None = None,
) -> dict[str, Any]:
    """Anchor a story prop spatially to the character(s) interacting with it.

    near_x: where the writer put the prop. The character standing there owns it (Bunty's phone stays with
    Bunty even when Mummy speaks first); without it the scene's first actor does."""
    if not actors:
        return PropBeat(kind=kind, from_x=0.44, from_y=0.64, to_x=0.56, to_y=0.60, trigger_at_pct=0.12).model_dump()  # type: ignore[arg-type]

    primary = actors[0]
    secondary = actors[1] if len(actors) > 1 else None

    # Find specific owner for story props (e.g., doctor holds stethoscope/prescription; rabbit holds carrot)
    owner = primary
    receiver = secondary
    named = next((a for a in actors if holder and a["character_id"] == holder), None)
    if named is not None:  # an earlier pass (or the writer) already said who holds it
        owner = named
        receiver = next((a for a in actors if a is not named), None)
    elif near_x is not None:
        def _ax(a: dict[str, Any]) -> float:
            return float(a.get("target_x") if a.get("target_x") is not None else a.get("x", 0.5))

        closest = min(actors, key=lambda a: abs(_ax(a) - near_x))
        if abs(_ax(closest) - near_x) <= 0.25:
            owner = closest
            receiver = next((a for a in actors if a is not closest), None)
    if kind in {"stethoscope", "prescription", "clipboard", "medicine"}:
        for a in actors:
            spec = cast_map.get(a["character_id"], {})
            if spec.get("costume") in {"doctor_coat", "lab_coat"} or "doctor" in str(spec.get("role", "")).lower() or "डॉक्टर" in str(spec.get("name", "")):
                owner = a
                receiver = next((other for other in actors if other["character_id"] != a["character_id"]), None)
                break
    elif kind == "carrot":
        for a in actors:
            spec = cast_map.get(a["character_id"], {})
            if spec.get("rig_type") == "rabbit" or "patient" in str(spec.get("role", "")).lower() or "खरगोश" in str(spec.get("name", "")):
                owner = a
                break

    ox = float(owner.get("target_x") if owner.get("target_x") is not None else owner.get("x", 0.5))
    oy = float(owner.get("y", GROUND_Y_DEFAULT))
    facing_sign = 1.0 if owner.get("facing", "right") == "right" else -1.0

    if kind == "prescription" and receiver is not None:
        rx = float(receiver.get("target_x") if receiver.get("target_x") is not None else receiver.get("x", 0.5))
        return PropBeat(
            kind="prescription",
            label="carrot_rx" if ("carrot" in scene_text.lower() or "गाजर" in scene_text) else "rx",
            from_x=_clamp(ox + facing_sign * 0.08, 0.14, 0.86),
            from_y=_clamp(oy - 0.03, 0.45, 0.76),
            to_x=_clamp(rx - facing_sign * 0.06, 0.14, 0.86),
            to_y=_clamp(oy - 0.03, 0.45, 0.76),
            trigger_at_pct=0.18,
        ).model_dump()

    if kind == "stethoscope" and receiver is not None:
        rx = float(receiver.get("x", 0.5))
        mid_x = (ox + rx) * 0.5
        return PropBeat(
            kind="stethoscope",
            from_x=_clamp(ox + facing_sign * 0.06, 0.15, 0.85),
            from_y=_clamp(oy + 0.01, 0.52, 0.78),
            to_x=_clamp(mid_x - 0.02, 0.18, 0.82),
            to_y=_clamp(oy + 0.02, 0.52, 0.78),
            trigger_at_pct=0.08,
        ).model_dump()

    if kind in {"bird_injured", "nest"}:
        # Placed on the forest floor / ahead of the walking character
        tx = _clamp(ox + facing_sign * 0.20, 0.22, 0.78)
        return PropBeat(
            kind=kind,  # type: ignore[arg-type]
            from_x=tx,
            from_y=0.76,
            to_x=tx,
            to_y=0.76,
            trigger_at_pct=0.0,
        ).model_dump()

    if kind == "cup":
        # Rests neatly on desk/side of character (never behind head!)
        cx = _clamp(ox + facing_sign * 0.14, 0.16, 0.84)
        return PropBeat(kind="cup", from_x=cx, from_y=0.69, to_x=cx, to_y=0.69, trigger_at_pct=0.0).model_dump()

    # Hand-held / story prop anchored near owner's outstretched hand
    hx = _clamp(ox + facing_sign * 0.07, 0.14, 0.86)
    hy = _clamp(oy - 0.01, 0.50, 0.76)
    lower = scene_text.lower()
    if kind == "pencil" and ("magic" in lower or "जादु" in scene_text):
        return PropBeat(kind="pencil", label="magic pencil", from_x=hx, from_y=hy, to_x=hx, to_y=_clamp(hy - 0.02, 0.46, 0.75),
                        trigger_at_pct=0.10).model_dump()
    return PropBeat(kind=kind, from_x=hx, from_y=hy, to_x=hx, to_y=_clamp(hy - 0.02, 0.46, 0.75), trigger_at_pct=0.10,
                    attach_to=str(owner["character_id"])[:40] if kind in _HELD else None).model_dump()  # type: ignore[arg-type]


# Template camera.transitions names -> scene transition kinds
_TEMPLATE_TRANSITIONS = {"whip": "whip_pan", "zoom_punch": "zoom_punch", "cut": "cut", "fade": "fade", "dissolve": "fade"}


def template_transitions(data: dict[str, Any]) -> list[str] | None:
    """The transitions the script's pinned template allows, if any."""
    template = data.get("template") or {}
    return ((template.get("spec") or {}).get("camera") or {}).get("transitions") or None


def foreground_staging(data: dict[str, Any]) -> bool:
    """Templates that draw their own characters onto a generated place: the place has no floor line we know,
    so characters stand large on the near floor instead of small somewhere mid-picture."""
    spec = (data.get("template") or {}).get("spec") or {}
    return ((spec.get("characters") or {}).get("source") == "procedural_rig"
            and (spec.get("places") or {}).get("source") in {"generated_plate", "flat_stage"})


# Where feet land on the stage (0..1 of its height). A generated picture has no floor line we know, so people
# stand at its near edge. A flat stage draws its floor from 0.70 down: feet at 0.85 keep people on that floor
# with room below them, so the camera can centre on them instead of showing them under a tall empty wall.
FLAT_STAGE_FLOOR = 0.85
PLATE_FLOOR = 0.93


def staging_floor(data: dict[str, Any]) -> float:
    spec = (data.get("template") or {}).get("spec") or {}
    return FLAT_STAGE_FLOOR if (spec.get("places") or {}).get("source") == "flat_stage" else PLATE_FLOOR


_CHAR_HEIGHT_UNITS = 3.3  # a standing character is ~3.3 units tall (see engines/toon_rig.py)
_UNIT = 0.112  # unit = min(stage w, h) * _UNIT * scale
_FEET_UNITS = 1.2  # feet sit 1.2 units below the actor's y


def stage_in_foreground(scene: dict[str, Any], data: dict[str, Any], *, height_frac: float = 0.4,
                        floor: float = PLATE_FLOOR) -> None:
    """Scale actors so a standing character fills ~height_frac of the stage height, feet near `floor`."""
    actors = scene.get("actors") or []
    if not actors:
        return
    aspect = str(((data.get("render_config") or {}).get("aspect_ratio")) or "9:16")
    try:
        aw, ah = (float(v) for v in aspect.split(":"))
    except ValueError:
        aw, ah = 9.0, 16.0
    ratio = min(aw, ah) / ah  # min(stage w, h) / stage h
    crowd = {1: 1.0, 2: 1.0, 3: 0.85}.get(len(actors), 0.72)
    scale = _clamp(max(1.0, height_frac / (_CHAR_HEIGHT_UNITS * _UNIT * ratio)) * crowd, 0.35, 2.2)
    feet_offset = _FEET_UNITS * _UNIT * ratio * scale
    ordered = sorted(actors, key=lambda a: float(a.get("x", 0.5)))
    before = {id(a): (float(a.get("x", 0.5)), float(a.get("y", 0.72))) for a in ordered}
    for index, actor in enumerate(ordered):
        feet = floor - (0.025 if index % 2 else 0.0)  # a little depth between neighbours
        airborne = actor.get("pose") in {"fly", "jump", "climb"}
        if airborne:
            feet -= 0.04
        y = float(actor.get("y", 0.72))
        # Grounded actors stay on the floor plane the validator checks; feet land a hair above `floor`.
        low, high = (0.05, 0.95) if airborne else (GROUND_Y_MIN, GROUND_Y_MAX)
        shift = _clamp(feet - feet_offset, low, high) - y
        actor["y"] = round(_clamp(y + shift, low, high), 3)
        if actor.get("target_y") is not None:
            actor["target_y"] = round(_clamp(float(actor["target_y"]) + shift, low, high), 3)
        actor["scale"] = round(scale, 3)
    # Vehicles grow with the people, so a rider still fits inside and a boat is not a toy next to them.
    for prop in scene.get("props") or []:
        if isinstance(prop, dict) and prop.get("kind") in VEHICLE_KINDS:
            prop["scale"] = round(_clamp(float(prop.get("scale") or 1.0) * min(scale, 1.8), 0.3, 3.0), 3)
    # A rider travels with its vehicle (and the vehicle path already moved bystanders aside): leave riders be.
    riders = {str(p.get("rider")) for p in scene.get("props") or [] if isinstance(p, dict) and p.get("rider")}
    walkers = [a for a in ordered if str(a.get("character_id")) not in riders]
    _clear_of_vehicles(walkers, scene.get("props") or [], [a for a in ordered if a not in walkers])
    _keep_apart_and_in_frame(sorted(walkers, key=lambda a: float(a.get("x", 0.5))), scale)
    for prop in scene.get("props") or []:
        if isinstance(prop, dict) and prop.get("kind") not in ENTITY_BY_KIND:
            _follow_staged_actor(prop, ordered, before, scale, ratio)


_FURNITURE_LEGS = {"desk": 64, "chair": 50}
_HELD = frozenset({"phone", "cup", "book", "apple", "food", "key", "bottle", "paper", "pencil", "clipboard", "carrot",
                   "medicine", "bag", "ball", "box", "gift", "coin", "flower", "laptop", "basket", "umbrella", "bandage"})  # leg length in the prop drawing's units (1/1450 of the stage's short side)


def _follow_staged_actor(prop: dict[str, Any], actors: list[dict[str, Any]], before: dict, scale: float,
                         ratio: float) -> None:
    """A hand-held or furniture prop (phone, book, desk) was placed next to an actor at its old size: keep it
    beside the same actor after staging, grown by the same factor, so it is not left floating at face height.
    Furniture stands on that actor's floor."""
    grow = min(scale, 1.8)
    legs = _FURNITURE_LEGS.get(str(prop.get("kind")))
    holder = next((a for a in actors if prop.get("kind") in _HELD
                   and str(a.get("character_id")) == str(prop.get("attach_to") or "")), None)
    for end in ("from", "to"):
        px, py = float(prop.get(f"{end}_x", 0.5)), float(prop.get(f"{end}_y", 0.62))
        actor = holder or min(actors, key=lambda a: abs(before[id(a)][0] - px))
        ox, oy = before[id(actor)]
        nx, ny = float(actor.get("x", ox)), float(actor.get("y", oy))
        prop[f"{end}_x"] = round(_clamp(nx + (px - ox) * grow, 0.04, 0.96), 3)
        prop[f"{end}_y"] = round(_clamp(ny + (py - oy) * grow, 0.05, 0.95), 3)
        unit = _UNIT * ratio * scale
        if legs:
            feet = ny + _FEET_UNITS * unit
            prop[f"{end}_y"] = round(_clamp(feet - legs / 1450 * ratio * grow, 0.05, 0.95), 3)
        elif str(prop.get("kind")) in _HELD:  # in reach of the hands: between the chest and the hips
            prop[f"{end}_y"] = round(_clamp(float(prop[f"{end}_y"]), ny - 0.6 * unit, ny + 0.6 * unit), 3)
    prop["scale"] = round(_clamp(float(prop.get("scale") or 1.0) * grow, 0.3, 3.0), 3)


def _clear_of_vehicles(actors: list[dict[str, Any]], props: list, riders: list[dict[str, Any]] | None = None) -> None:
    """Bystanders stand beside an enlarged ground vehicle's path, not behind its hull.

    When the frame has no room beside the whole path, bystanders keep a spot at the roomier edge and the
    vehicle's trip is shortened to stop short of them (its rider travels with it)."""
    for prop in props:
        if not isinstance(prop, dict) or prop.get("kind") not in VEHICLE_KINDS or prop.get("kind") in AIR_VEHICLES:
            continue
        reach = 0.12 * float(prop.get("scale") or 1.0)  # about half the vehicle's width
        start, end = float(prop.get("from_x", 0.5)), float(prop.get("to_x", 0.5))
        lo, hi = sorted((start, end))
        in_path = [a for a in actors
                   if lo - reach < float(a.get("x", 0.5)) < hi + reach
                   or lo - reach < float(a.get("target_x") if a.get("target_x") is not None else a.get("x", 0.5)) < hi + reach]
        if not in_path:
            continue
        right = (1.0 - hi) >= lo
        spots = [(0.84 - i * ACTOR_MIN_GAP) if right else (0.16 + i * ACTOR_MIN_GAP) for i in range(len(in_path))]
        for actor, x in zip(in_path, spots):
            actor["x"] = actor["target_x"] = round(x, 3)
            actor["facing"] = "left" if right else "right"
        nearest = min(spots) if right else max(spots)
        clearance = 0.10 + reach
        if right and hi > nearest - clearance:
            limit = max(0.12, nearest - clearance)
            start, end = min(start, limit), min(end, limit)
        elif not right and lo < nearest + clearance:
            limit = min(0.88, nearest + clearance)
            start, end = max(start, limit), max(end, limit)
        else:
            continue
        prop["from_x"], prop["to_x"] = round(start, 3), round(end, 3)
        for rider in riders or []:
            if str(rider.get("character_id")) == str(prop.get("rider")):
                rider["x"], rider["target_x"] = prop["from_x"], prop["to_x"]

def _keep_apart_and_in_frame(ordered: list[dict[str, Any]], scale: float) -> None:
    """Large foreground actors keep their whole body in frame and a clear gap to their neighbour.

    Moves are applied to x and target_x alike, so a walk keeps its length and direction."""
    if not ordered:
        return
    margin = _clamp(0.08 * scale, 0.12, 0.2)
    gap = ACTOR_MIN_GAP
    xs = [float(a.get("x", 0.5)) for a in ordered]
    wanted = list(xs)
    if len(wanted) * gap > 1 - 2 * margin:  # a crowd: spread evenly instead
        step = (1 - 2 * margin) / max(1, len(wanted) - 1)
        wanted = [margin + i * step for i in range(len(wanted))]
    else:
        wanted[0] = max(wanted[0], margin)
        for i in range(1, len(wanted)):
            wanted[i] = max(wanted[i], wanted[i - 1] + gap)
        overflow = wanted[-1] - (1 - margin)
        if overflow > 0:
            wanted = [x - overflow for x in wanted]
    for actor, before, after in zip(ordered, xs, wanted):
        delta = after - before
        if abs(delta) < 1e-6:
            continue
        actor["x"] = round(_clamp(after, 0.05, 0.95), 3)
        if actor.get("target_x") is not None:
            actor["target_x"] = round(_clamp(float(actor["target_x"]) + delta, margin, 1 - margin), 3)


def reconcile_scene(
    scene: dict[str, Any],
    *,
    scene_index: int,
    total_scenes: int,
    characters: list[dict[str, Any]],
    backgrounds: list[dict[str, Any]],
    video_type: RenderableVideoType,
    entities: dict[str, dict[str, Any]] | None = None,
    transitions: list[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Reconcile a single scene against its narration, characters, actions, props, and environment.

    Returns `(updated_scene_dict, scene_mapping_blueprint)`.
    """
    sc = dict(scene)
    cast_map = {c["id"]: c for c in characters}
    cast_ids = list(cast_map.keys())
    bg_map = {b["id"]: b for b in backgrounds}
    bg_ids = list(bg_map.keys())

    narration = str(sc.get("narration") or "").strip()
    action_desc = str(sc.get("action_description") or "").strip()
    visual_prompt = str(sc.get("visual_prompt") or "").strip()
    setting_desc = str(sc.get("setting_description") or "").strip()
    scene_text = f"{narration}. {action_desc}. {visual_prompt}"

    # 1. Bind valid background matching scene setting
    bg_id = sc.get("background_id")
    if not bg_id or bg_id not in bg_map:
        bg_id = bg_ids[-1] if (len(bg_ids) > 1 and scene_index >= total_scenes // 2) else bg_ids[0]
        sc["background_id"] = bg_id
    bg_spec = bg_map[bg_id]
    if not setting_desc:
        sc["setting_description"] = bg_spec.get("description") or bg_spec.get("theme", "modern_room")

    # 2. Reconcile actors against characters mentioned in the scene
    existing_actors: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for raw_actor in sc.get("actors") or []:
        if not isinstance(raw_actor, dict):
            continue
        cid = raw_actor.get("character_id")
        if cid not in cast_map or cid in seen_ids:
            continue
        existing_actors.append(dict(raw_actor))
        seen_ids.add(cid)

    expected_char_ids = [c["id"] for c in characters if character_mentioned_in_text(c, scene_text)]

    # Add any story character explicitly mentioned in narration/action/visual_prompt who was dropped
    for cid in expected_char_ids:
        if cid not in seen_ids:
            char = cast_map[cid]
            clause = _actor_clause_for(char, scene_text)
            pose, expr = infer_pose_and_expression(clause, default_pose="idle", default_expr="happy")
            existing_actors.append(
                ActorBeat(
                    character_id=cid,
                    x=0.66 if existing_actors else 0.38,
                    y=GROUND_Y_DEFAULT,
                    target_x=0.64 if existing_actors else 0.44,
                    target_y=GROUND_Y_DEFAULT,
                    scale=0.95 if char.get("rig_type") in {"rabbit", "bird", "frog", "cat"} else 1.0,
                    facing="left" if existing_actors else "right",
                    pose=pose,  # type: ignore[arg-type]
                    expression=expr,  # type: ignore[arg-type]
                    talking=(sc.get("dialogue_speaker") == cid),
                    interact_with=existing_actors[0]["character_id"] if existing_actors else None,
                ).model_dump()
            )
            seen_ids.add(cid)

    # Guarantee at least one character on character-driven scenes
    character_driven = video_type in {"2d_animated", "3d_animated", "cartoon", "hybrid", "block_world"}
    if character_driven and not existing_actors and cast_ids:
        lead_id = cast_ids[0]
        pose, expr = infer_pose_and_expression(scene_text, default_pose="talk", default_expr="happy")
        existing_actors.append(
            ActorBeat(
                character_id=lead_id,
                x=0.46,
                y=GROUND_Y_DEFAULT,
                target_x=0.52 if pose in {"walk", "run", "hop"} else 0.48,
                target_y=GROUND_Y_DEFAULT,
                scale=1.0,
                facing="right",
                pose=pose,  # type: ignore[arg-type]
                expression=expr,  # type: ignore[arg-type]
                talking=True,
            ).model_dump()
        )

    # 3. Grounding, species proportions, action/pose/expression & spatial facing reconciliation
    for idx, actor in enumerate(existing_actors):
        char = cast_map[actor["character_id"]]
        clause = _actor_clause_for(char, scene_text)
        inferred_pose, inferred_expr = infer_pose_and_expression(
            clause,
            default_pose=str(actor.get("pose") or "idle"),
            default_expr=str(actor.get("expression") or "neutral"),
        )

        # Upgrade generic poses when script explicitly calls for a richer action
        current_pose = str(actor.get("pose") or "idle")
        if inferred_pose in {"hop", "examine", "write", "hand_over", "kneel", "fly", "celebrate"} and current_pose in {"idle", "walk", "work", "talk"}:
            actor["pose"] = inferred_pose
        elif current_pose == "idle" and inferred_pose != "idle":
            actor["pose"] = inferred_pose

        # Upgrade neutral expression when clause has clear emotion
        if str(actor.get("expression") or "neutral") == "neutral" and inferred_expr != "neutral":
            actor["expression"] = inferred_expr

        # Natural scale proportions (smaller animals like rabbits/birds slightly smaller than bears/humans)
        rig = char.get("rig_type", "human")
        if rig in {"rabbit", "bird", "frog", "cat", "owl"} and float(actor.get("scale", 1.0)) >= 0.98:
            actor["scale"] = 0.86
        elif rig in {"bear", "elephant", "lion"} and float(actor.get("scale", 1.0)) <= 1.02:
            actor["scale"] = 1.08

        # Sync talking flag with dialogue / dialogue_speaker
        if str(actor.get("dialogue") or "").strip() or sc.get("dialogue_speaker") == actor["character_id"]:
            actor["talking"] = True

        # Ground Y firmly on the floor plane (fixes floating-on-wall characters!)
        pose_final = str(actor.get("pose") or "idle")
        actor["y"] = _ground_y(actor.get("y"), pose_final)
        actor["target_y"] = _ground_y(actor.get("target_y", actor["y"]), pose_final)

    # Clean non-overlapping spatial staging & mutual facing
    if len(existing_actors) == 1:
        a = existing_actors[0]
        if a["pose"] in {"walk", "run", "hop"}:
            if abs(float(a.get("target_x") or a["x"]) - float(a["x"])) < 0.12:
                a["x"] = 0.28
                a["target_x"] = 0.56
                a["facing"] = "right"
        else:
            a["x"] = _clamp(float(a.get("x", 0.5)), 0.34, 0.66)
            a["target_x"] = _clamp(float(a.get("target_x") if a.get("target_x") is not None else a["x"]), 0.34, 0.66)
    elif len(existing_actors) >= 2:
        # Ensure clean separation and face each other when interacting
        a0, a1 = existing_actors[0], existing_actors[1]
        x0 = float(a0.get("x", 0.36))
        x1 = float(a1.get("x", 0.64))
        if abs(x0 - x1) < 0.22:
            x0, x1 = 0.36, 0.64
        # Keep left actor facing right and right actor facing left so they truly interact
        if x0 <= x1:
            a0["x"], a0["facing"] = _clamp(x0, 0.22, 0.46), "right"
            a1["x"], a1["facing"] = _clamp(x1, 0.54, 0.78), "left"
        else:
            a0["x"], a0["facing"] = _clamp(x0, 0.54, 0.78), "left"
            a1["x"], a1["facing"] = _clamp(x1, 0.22, 0.46), "right"

        # Smooth movement along floor if walking/hopping/approaching, else subtle stay
        for actor in (a0, a1):
            tx = actor.get("target_x")
            if actor["pose"] in {"walk", "run", "hop"}:
                step = 0.10 if actor["facing"] == "right" else -0.10
                actor["target_x"] = _clamp(actor["x"] + step, 0.24, 0.76)
            elif tx is None or abs(float(tx) - actor["x"]) < 0.01:
                actor["target_x"] = actor["x"]
            else:
                actor["target_x"] = _clamp(float(tx), 0.22, 0.78)
        if not a0.get("interact_with"):
            a0["interact_with"] = a1["character_id"]
        if not a1.get("interact_with"):
            a1["interact_with"] = a0["character_id"]

    sc["actors"] = [ActorBeat.model_validate(a).model_dump() for a in existing_actors]

    # 4. Reconcile props: strip unrelated filler props, add story-grounded props anchored to actors!
    story_prop_kinds = extract_story_props(scene_text, limit=2)
    kept_props: list[dict[str, Any]] = []
    kept_kinds: set[str] = set()
    written_entity_props: list[dict[str, Any]] = []
    for raw_p in sc.get("props") or []:
        if not isinstance(raw_p, dict):
            continue
        if str(raw_p.get("kind") or "") in ENTITY_BY_KIND or raw_p.get("kind") == "custom_object":
            written_entity_props.append(raw_p)
            continue
        kind = str(raw_p.get("kind") or "")
        # Drop unrelated generic filler props (like auto-injected yellow 'spark' circles!)
        if kind in _GENERIC_FILLER_PROPS:
            continue
        # Drop props that don't relate to the scene text when story-specific props exist
        if story_prop_kinds and kind not in story_prop_kinds and kind not in scene_text.lower():
            continue
        try:
            near = float(raw_p["from_x"]) if raw_p.get("from_x") is not None else None
        except (TypeError, ValueError):
            near = None
        placed = _place_prop_for_scene(kind, sc["actors"], cast_map, scene_text, near_x=near,
                                       holder=str(raw_p.get("attach_to") or "") or None)
        kept_props.append(placed)
        kept_kinds.add(kind)

    for skind in story_prop_kinds:
        if skind not in kept_kinds and len(kept_props) < 2:
            kept_props.append(_place_prop_for_scene(skind, sc["actors"], cast_map, scene_text))
            kept_kinds.add(skind)

    # 4b. Story entities (vehicles, landmarks, objects, effects) the scene text asks to be seen
    entity_text = scene_text_of(sc)
    registry = entities if entities is not None else build_entity_registry([sc])
    entity_props, expected_entities, entity_camera = _reconcile_entity_props(
        written_entity_props,
        entity_text,
        registry=registry,
        actors=sc["actors"],
        cast_map=cast_map,
        camera_angle=str(sc.get("camera_angle") or "medium"),
        theme=str(bg_spec.get("theme") or ""),
    )
    # Never draw an object no engine knows (it used to become a labelled box) or a creature written as a prop.
    undrawn = [str(item) for item in (sc.get("undrawn") or []) if str(item).strip()]
    drawable = []
    for prop in kept_props + entity_props:
        if is_undrawable_prop(prop["kind"], str(prop.get("label") or "")):
            label = str(prop.get("label") or "").strip()
            if label and label not in undrawn:
                undrawn.append(label)
            continue
        drawable.append(prop)
    sc["props"] = drawable
    sc["undrawn"] = undrawn[:12]
    if entity_camera:
        # Follow the moving vehicle; keep an authored camera's zoom, only re-aim and add impact shake.
        authored = sc.get("camera") if isinstance(sc.get("camera"), dict) else None
        if authored:
            entity_camera = {
                **entity_camera,
                "start_zoom": authored.get("start_zoom", entity_camera["start_zoom"]),
                "end_zoom": authored.get("end_zoom", entity_camera["end_zoom"]),
                "shake": max(float(authored.get("shake") or 0.0), entity_camera["shake"]),
            }
        sc["camera"] = entity_camera

    # 5. Camera framing aligned with camera_angle and grounded actors
    angle = sc.get("camera_angle") or "medium"
    if not sc.get("camera"):
        if angle == "close_up":
            cam = CameraKeyframes(start_x=0.48, start_y=0.56, start_zoom=1.18, end_x=0.50, end_y=0.54, end_zoom=1.30)
        elif angle == "wide":
            cam = CameraKeyframes(start_x=0.47, start_y=0.53, start_zoom=0.98, end_x=0.53, end_y=0.52, end_zoom=1.06)
        elif angle == "low_angle":
            cam = CameraKeyframes(start_x=0.50, start_y=0.60, start_zoom=1.05, end_x=0.50, end_y=0.52, end_zoom=1.16)
        else:
            cam = CameraKeyframes(
                start_x=0.47 if scene_index % 2 == 0 else 0.53,
                start_y=0.54,
                start_zoom=1.02,
                end_x=0.53 if scene_index % 2 == 0 else 0.47,
                end_y=0.52,
                end_zoom=1.12,
            )
        sc["camera"] = cam.model_dump()

    # 6. Transitions & beat-synced SFX
    if scene_index > 0 and sc.get("transition_in", "cut") == "cut":
        beat = sc.get("story_beat") or "rising"
        pick = "zoom_punch" if beat == "climax" else ("whip_pan" if scene_index % 2 == 1 else "fade")
        allowed = {_TEMPLATE_TRANSITIONS.get(t, t) for t in (transitions or [])}
        if allowed and pick not in allowed:
            pick = "whip_pan" if "whip_pan" in allowed and scene_index % 2 == 1 else "cut"
        sc["transition_in"] = pick
    if not sc.get("sfx"):
        beat = sc.get("story_beat") or "rising"
        cue = "whoosh" if scene_index == 0 else ("ding" if beat == "climax" else ("success" if beat == "resolution" else "pop"))
        sc["sfx"] = [SfxEvent(cue=cue, at_pct=0.08, volume=0.45).model_dump()]

    # 7. Enrich visual_prompt with canonical character & environment anchors (for image/I2V/hybrid)
    char_anchors = "; ".join(
        f"{cast_map[a['character_id']]['name']} ({cast_map[a['character_id']]['appearance_prompt']}, pose={a['pose']}, expression={a['expression']})"
        for a in sc["actors"]
        if a["character_id"] in cast_map
    )
    entity_names = [
        f"{p.get('label') or p['kind'].replace('_', ' ')} ({p['action']})" if p.get("action") not in {None, "none"}
        else (p.get("label") or p["kind"].replace("_", " "))
        for p in entity_props
    ]
    if len(visual_prompt) < 16:
        sc["visual_prompt"] = (
            f"Original {video_type.replace('_', ' ')} scene in {bg_spec.get('description') or bg_spec['theme']}. "
            f"Characters: {char_anchors}. Action: {action_desc or narration[:140]}. No text or watermarks."
        )
    missing_names = [n for n, p in zip(entity_names, entity_props) if p["kind"].replace("_", " ") not in sc["visual_prompt"].lower()]
    if missing_names:
        sc["visual_prompt"] = f"{sc['visual_prompt'].rstrip('. ')}. Must show: {', '.join(missing_names)}."

    # 8. Build structured Scene-Level Mapping Blueprint
    blueprint = {
        "scene_index": scene_index,
        "story_beat": sc.get("story_beat") or "rising",
        "narration": narration,
        "duration_seconds": sc.get("duration_seconds"),
        "environment_id": bg_id,
        "environment_theme": bg_spec["theme"],
        "environment_elements": bg_spec.get("elements") or [],
        "characters_expected": expected_char_ids,
        "characters_present": [a["character_id"] for a in sc["actors"]],
        "character_actions": [
            {
                "character_id": a["character_id"],
                "name": cast_map[a["character_id"]]["name"],
                "rig_type": cast_map[a["character_id"]]["rig_type"],
                "costume": cast_map[a["character_id"]].get("costume", "casual"),
                "pose": a["pose"],
                "expression": a["expression"],
                "talking": a["talking"],
                "y_ground": a["y"],
            }
            for a in sc["actors"]
            if a["character_id"] in cast_map
        ],
        "props": [p["kind"] for p in sc["props"]],
        "entities_expected": expected_entities,
        "entities": [
            {
                "kind": p["kind"],
                "entity_id": p.get("entity_id"),
                "action": p.get("action"),
                "rider": p.get("rider"),
                "attach_to": p.get("attach_to"),
            }
            for p in entity_props
        ],
        "camera_angle": angle,
    }
    return sc, blueprint


def build_story_blueprint(
    payload: ScriptPayload,
    video_type: RenderableVideoType | None = None,
) -> tuple[ScriptPayload, list[dict[str, Any]]]:
    """Run full architectural reconciliation across story arc, characters, environments, and scenes."""
    resolved = video_type or resolve_video_type(payload.video_type, series=payload.series, title=payload.title)
    data = payload.model_dump()

    # Story arc
    if not data.get("story_arc") or not data["story_arc"].get("introduction"):
        scenes_raw = data["scenes"]
        mid = max(1, len(scenes_raw) // 2)
        data["story_arc"] = StoryArc(
            introduction=scenes_raw[0]["narration"],
            development=" ".join(s["narration"] for s in scenes_raw[1:mid])[:480] or scenes_raw[0]["narration"],
            climax=scenes_raw[max(mid, len(scenes_raw) - 2)]["narration"],
            conclusion=scenes_raw[-1]["narration"],
        ).model_dump()

    # Characters
    if data.get("characters"):
        data["characters"] = reconcile_characters(
            data["characters"],
            topic=payload.topic,
            title=payload.title,
            series=payload.series,
            video_type=resolved,
        )

    # Environments
    data["stage_backgrounds"] = reconcile_backgrounds(
        data.get("stage_backgrounds") or [],
        topic=payload.topic,
        title=payload.title,
        scenes=data["scenes"],
    )

    # Story entities: one identity (id, color) per vehicle/object across every scene
    registry = story_entity_registry(data)
    data["story_entities"] = [
        {k: v for k, v in entry.items() if k in {"id", "kind", "label", "color", "scenes", "primary"}}
        for entry in list(registry.values())[:16]
    ]

    # Scenes whose own setting names a different place get a matching environment (continuity of time/weather)
    bind_scene_backgrounds(data)

    # Scenes + structured mapping
    blueprints: list[dict[str, Any]] = []
    reconciled_scenes: list[dict[str, Any]] = []
    total = len(data["scenes"])
    for idx, scene in enumerate(data["scenes"]):
        sc, bp = reconcile_scene(
            scene,
            scene_index=idx,
            total_scenes=total,
            characters=data.get("characters") or [],
            backgrounds=data["stage_backgrounds"],
            video_type=resolved,
            entities=registry,
            transitions=template_transitions(data),
        )
        reconciled_scenes.append(sc)
        blueprints.append(bp)

    if foreground_staging(data):
        floor = staging_floor(data)
        for sc in reconciled_scenes:
            stage_in_foreground(sc, data, floor=floor)
    # Who walks in and out of each scene, from the action and where the story already is
    from app.modules.video_types.blocking import block_entrances

    block_entrances(reconciled_scenes, data.get("characters") or [])
    data["scenes"] = reconciled_scenes
    return ScriptPayload.model_validate(data), blueprints


# ---------------------------------------------------------------------------
# Story entities: placement, motion, riders, attached effects, continuity
# ---------------------------------------------------------------------------

VEHICLE_GROUND_Y = 0.80  # wheel line on the 1.35x stage (horizon at 0.72)
MAX_ENTITY_PROPS = 4

_RIDER_ROLE_WORDS = ("driver", "racer", "pilot", "rider", "captain", "astronaut", "trucker", "chauffeur", "sailor",
                     "ड्राइवर", "चालक", "पायलट")
_RIDING_WORDS = ("drive", "drives", "driving", "steer", "steering", "cockpit", "cabin", "behind the wheel", "inside",
                 "grip", "grips", "pedal", "rides", "riding", "pilot", "flies the", "accelerat", "चला", "स्टीयरिंग",
                 "एक्सीलेटर", "sail", "rows the", "rowing", "paddl", "punts", "poles the", "नाव को", "नाव खे", "खेता",
                 "खेती है", "पतवार")
_EXIT_WORDS = ("rolls out", "jumps out", "climbs out", "steps out", "crawls out", "escapes", "ejects", "thrown out",
               "बाहर निकल", "बाहर कूद")
_HANDHELD = {"trophy", "sword", "shield", "crown", "map", "camera", "guitar", "torch", "kite", "balloon", "wheel",
             "custom_object"}
_STRUCTURE_X = {"finish_flag": 0.80, "ramp": 0.50, "house": 0.20, "bridge": 0.50, "tent": 0.24, "ladder": 0.72}
# Where the water surface is on each painted background, so boats float on water instead of sand.
_WATERLINE_Y = {"beach": 0.70, "river": 0.84, "harbor": 0.78, "ocean": 0.80, "underwater": 0.80}
_VEHICLE_SCALE = {"bicycle": 0.72, "motorcycle": 0.8, "bus": 1.25, "train": 1.35, "tractor": 0.95}


# Water backgrounds: where land vehicles can still stand (river: the far bank above the water).
_BANK_Y = {"river": 0.735}
_NO_LAND = {"underwater", "ocean"}


def _is_land_vehicle(kind: str, action: str) -> bool:
    return kind in VEHICLE_KINDS and kind != "boat" and kind not in AIR_VEHICLES and action != "fly"


# Structures that stand outdoors. "घर का ड्रॉइंग रूम" mentions a house, but the scene is inside it.
_OUTDOOR_STRUCTURES = {"house", "bridge", "tent", "finish_flag", "ramp"}


def outdoor_structure_indoors(kind: str, theme: str) -> bool:
    """A house, bridge or tent named in an indoor scene's text: the scene is inside it, nothing to draw."""

    from app.modules.script_generation.lint import INDOOR_THEMES

    return kind in _OUTDOOR_STRUCTURES and theme in INDOOR_THEMES


def _indoors(theme: str) -> bool:
    from app.modules.script_generation.lint import INDOOR_THEMES

    return theme in INDOOR_THEMES


def only_talked_about_here(kind: str, theme: str) -> bool:
    """Named in an indoor scene's text but not to be drawn there unless the writer placed it: a house the
    scene is inside of, or a vehicle that is in a game, on a radar or outside ("the red car in this game")."""

    vehicle_talk = entity_group(kind) == "vehicle" and _indoors(theme) and theme not in _VEHICLE_ROOMS
    return outdoor_structure_indoors(kind, theme) or vehicle_talk


# Indoor sets where a vehicle does belong: a rocket on a space station's launch pad.
_VEHICLE_ROOMS = {"space_station"}


def _vehicle_misplaced(kind: str, action: str, theme: str, scene_kinds: list[str]) -> bool:
    """A vehicle that cannot be drawn on this background without breaking physics."""

    if not theme:
        return False
    if kind == "boat":
        return theme not in _WATERLINE_Y
    if not _is_land_vehicle(kind, action) or theme not in _WATERLINE_Y:
        return False
    if theme in _NO_LAND:
        return True
    # A land vehicle next to a boat on water: the boat is the story's vehicle here.
    return "boat" in scene_kinds


def story_entity_registry(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Registry for a payload dict, honouring entities the writer (or an earlier pass) declared."""
    return build_entity_registry(
        data.get("scenes") or [],
        story_text=f"{data.get('topic', '')} {data.get('title', '')}",
        declared=data.get("story_entities") or [],
    )


def bind_scene_backgrounds(data: dict[str, Any]) -> None:
    """Give a scene whose setting names a different place (a race track after a swamp) its own environment."""
    backgrounds = data.get("stage_backgrounds") or []
    if not backgrounds:
        return
    by_id = {b["id"]: b for b in backgrounds}
    main = backgrounds[0]
    for scene in data.get("scenes") or []:
        setting = f"{scene.get('setting_description', '')} {scene.get('visual_prompt', '')}"
        theme, tod, weather, elements = infer_environment_rich(setting)
        if theme not in THEME_HINTS or not theme_supported(theme, setting):
            continue
        bound = by_id.get(scene.get("background_id") or "") or main
        bound_text = f"{bound.get('description', '')} {bound.get('prompt', '')}"
        if themes_compatible(bound["theme"], theme) or theme_supported(theme, bound_text):
            continue
        match = next((b for b in backgrounds if themes_compatible(b["theme"], theme)), None)
        if match is None:
            if len(backgrounds) >= 6:
                continue
            match = StageBackground(
                id=f"env_{theme}"[:40],
                theme=theme,  # type: ignore[arg-type]
                time_of_day=bound.get("time_of_day") or tod,  # type: ignore[arg-type]
                weather=bound.get("weather") or weather,  # type: ignore[arg-type]
                palette=list(bound.get("palette") or [])[:6],
                description=str(scene.get("setting_description") or "")[:400],
                prompt=f"{theme.replace('_', ' ')} setting, same time of day and weather as the rest of the story",
                elements=elements,
            ).model_dump()
            backgrounds.append(match)
            by_id[match["id"]] = match
        scene["background_id"] = match["id"]
    data["stage_backgrounds"] = backgrounds


def _vehicle_path(kind: str, action: str, text: str) -> tuple[float, float, float, float]:
    lower = text.lower()
    if kind in AIR_VEHICLES or action == "fly":
        if kind == "rocket" and any(w in lower for w in ("launch", "lift", "take off", "takes off", "blast off", "उड़ान")):
            return 0.50, 0.78, 0.52, 0.22
        if kind == "helicopter":
            return 0.38, 0.36, 0.62, 0.30
        return 0.12, 0.34, 0.86, 0.24
    if action == "stuck":
        return 0.50, VEHICLE_GROUND_Y + 0.01, 0.52, VEHICLE_GROUND_Y + 0.015
    if action == "crash":
        return 0.22, VEHICLE_GROUND_Y, 0.66, VEHICLE_GROUND_Y
    if action == "jump":
        return 0.16, VEHICLE_GROUND_Y, 0.84, VEHICLE_GROUND_Y
    if action == "float":
        return 0.30, VEHICLE_GROUND_Y, 0.62, VEHICLE_GROUND_Y
    if action == "drive":
        return 0.18, VEHICLE_GROUND_Y, 0.78, VEHICLE_GROUND_Y
    return 0.56, VEHICLE_GROUND_Y, 0.56, VEHICLE_GROUND_Y


def _pick_rider(
    vehicle_kind: str,
    action: str,
    text: str,
    actors: list[dict[str, Any]],
    cast_map: dict[str, dict[str, Any]],
) -> str | None:
    lower = text.lower()
    if not actors or any(w in lower for w in _EXIT_WORDS):
        return None
    for actor in actors:
        spec = cast_map.get(actor["character_id"], {})
        role = f"{spec.get('role', '')} {spec.get('appearance_prompt', '')}".lower()
        clause = _actor_clause_for(spec, text).lower() if spec else lower
        if any(w in role for w in _RIDER_ROLE_WORDS) or any(w in clause for w in _RIDING_WORDS):
            return actor["character_id"]
    if len(actors) == 1 and vehicle_kind in VEHICLE_KINDS and action in {"drive", "jump", "stuck", "fly", "float"}:
        return actors[0]["character_id"]
    return None


def _reconcile_entity_props(
    written: list[dict[str, Any]],
    text: str,
    *,
    registry: dict[str, dict[str, Any]],
    actors: list[dict[str, Any]],
    cast_map: dict[str, dict[str, Any]],
    camera_angle: str,
    theme: str = "",
) -> tuple[list[dict[str, Any]], list[str], dict[str, Any] | None]:
    """Place every entity the scene mentions, keeping each one's story identity (id, color)."""
    story_vehicle = story_vehicle_of(registry)
    expected = extract_scene_entities(text, limit=MAX_ENTITY_PROPS, story_vehicle=story_vehicle)

    by_kind: dict[str, dict[str, Any]] = {}
    for raw in written:
        kind = str(raw.get("kind") or "")
        if kind not in by_kind:
            by_kind[kind] = dict(raw)
    ordered_kinds = list(dict.fromkeys(expected + [k for k in by_kind if k not in expected]))
    # Keep vehicles first, effects last; never more than MAX_ENTITY_PROPS on screen.
    ordered_kinds.sort(key=lambda k: {"vehicle": 0, "structure": 1, "object": 2, "effect": 3}.get(entity_group(k), 2))
    ordered_kinds = ordered_kinds[:MAX_ENTITY_PROPS]

    vehicle_prop: dict[str, Any] | None = None
    placed: list[dict[str, Any]] = []
    actor_x = [float(a.get("target_x") if a.get("target_x") is not None else a.get("x", 0.5)) for a in actors]
    for kind in ordered_kinds:
        raw = by_kind.get(kind, {})
        entry = registry.get(kind, {})
        action = str(raw.get("action") or "none")
        if action == "none":
            action = infer_entity_action(kind, text) if kind in ENTITY_BY_KIND else "none"
        color = raw.get("color") or entry.get("color") or (ENTITY_BY_KIND[kind].color if kind in ENTITY_BY_KIND else "")
        base = {
            "kind": kind,
            "label": str(raw.get("label") or entry.get("label") or "")[:48],
            "entity_id": raw.get("entity_id") or entry.get("id") or f"{kind}_1",
            "color": color,
            "action": action,
            "trigger_at_pct": 0.0,
            "scale": 1.0,
        }
        group = entity_group(kind)
        if kind not in by_kind and only_talked_about_here(kind, theme):
            continue  # only mentioned in the text: the scene is inside the house, the car is in the game
        if group == "vehicle":
            misplaced = _vehicle_misplaced(kind, action, theme, ordered_kinds)
            if misplaced:
                # Not drawable here (a car on a river, a boat in a classroom): listed as undrawn, never floated.
                placed.append({**base, "kind": "custom_object", "label": base["label"] or kind.replace("_", " "),
                               "action": "none", "from_x": 0.5, "from_y": 0.7, "to_x": 0.5, "to_y": 0.7})
                continue
        if group == "vehicle" and vehicle_prop is None:
            fx, fy, tx, ty = _vehicle_path(kind, action, text)
            scale = _VEHICLE_SCALE.get(kind, 1.0)
            if kind == "boat" and theme in _WATERLINE_Y:
                fy = ty = _WATERLINE_Y[theme]
            elif _is_land_vehicle(kind, action) and theme in _BANK_Y:
                fy = ty = _BANK_Y[theme]  # the far bank, smaller because it is farther away
                scale *= 0.7
            base.update(from_x=fx, from_y=fy, to_x=tx, to_y=ty, scale=scale)
            base["rider"] = _pick_rider(kind, action, text, actors, cast_map)
            vehicle_prop = base
        elif group == "vehicle":
            # A second vehicle (a rival) runs on a parallel, slightly farther lane.
            fx, fy, tx, ty = _vehicle_path(kind, action, text)
            base.update(from_x=max(0.05, fx - 0.10), from_y=fy - 0.04, to_x=max(0.1, tx - 0.12), to_y=ty - 0.04, scale=0.82)
        elif group == "structure":
            x = _STRUCTURE_X.get(kind, 0.7)
            base.update(from_x=x, from_y=VEHICLE_GROUND_Y, to_x=x, to_y=VEHICLE_GROUND_Y)
        elif group == "effect":
            if kind == "lightning":
                base.update(from_x=0.66, from_y=0.12, to_x=0.66, to_y=0.12)
            else:
                anchor_x = vehicle_prop["to_x"] if vehicle_prop else (actor_x[0] + 0.14 if actor_x else 0.5)
                base.update(from_x=anchor_x, from_y=VEHICLE_GROUND_Y, to_x=anchor_x, to_y=VEHICLE_GROUND_Y)
            if vehicle_prop is not None and kind != "lightning":
                base["attach_to"] = vehicle_prop["entity_id"]
            if kind in {"explosion", "debris"} and vehicle_prop is not None and vehicle_prop["action"] == "crash":
                base["trigger_at_pct"] = 0.55
            elif kind == "fire" and vehicle_prop is not None:
                base["trigger_at_pct"] = 0.2
        else:  # objects
            if kind in _HANDHELD and actors and not (vehicle_prop and vehicle_prop.get("rider") == actors[0]["character_id"]):
                index = 0
                named = [i for i, a in enumerate(actors) if raw.get("attach_to") and a["character_id"] == raw.get("attach_to")]
                if named:
                    index = named[0]
                elif raw.get("from_x") is not None:
                    # The writer put it next to someone: that character holds it, not whoever is listed first.
                    near = float(raw["from_x"])
                    index = min(range(len(actors)), key=lambda i: abs(actor_x[i] - near))
                    if abs(actor_x[index] - near) > 0.25:
                        index = 0
                owner = actors[index]
                ox = actor_x[index]
                sign = 1.0 if owner.get("facing", "right") == "right" else -1.0
                hy = _clamp(float(owner.get("y", GROUND_Y_DEFAULT)) - 0.02, 0.5, 0.76)
                base.update(from_x=_clamp(ox + sign * 0.08, 0.12, 0.88), from_y=hy, to_x=_clamp(ox + sign * 0.08, 0.12, 0.88), to_y=hy - 0.02)
                if kind in _HELD and not base.get("attach_to"):
                    base["attach_to"] = str(owner["character_id"])[:40]
                base["trigger_at_pct"] = 0.1
            else:
                x = 0.70 if not actor_x or actor_x[0] < 0.55 else 0.30
                base.update(from_x=x, from_y=VEHICLE_GROUND_Y, to_x=x, to_y=VEHICLE_GROUND_Y)
        placed.append(PropBeat.model_validate(base).model_dump())

    # A rider sits inside the vehicle; other actors step aside so the vehicle's path stays clear.
    if vehicle_prop is not None:
        moving_right = vehicle_prop["to_x"] >= vehicle_prop["from_x"]
        ground_vehicle = vehicle_prop["kind"] not in AIR_VEHICLES and vehicle_prop["action"] != "fly"
        side = 0
        lo_path, hi_path = sorted((vehicle_prop["from_x"], vehicle_prop["to_x"]))
        # Bystanders wait on whichever edge the vehicle's path leaves more room (it may cross the whole frame).
        right_edge = (0.86 - hi_path) >= (lo_path - 0.14) if not (moving_right and hi_path <= 0.72) else True
        for actor in actors:
            if actor["character_id"] == vehicle_prop.get("rider"):
                actor["pose"] = "sit"
                actor["x"] = vehicle_prop["from_x"]
                actor["target_x"] = vehicle_prop["to_x"]
            elif ground_vehicle:
                lo, hi = sorted((vehicle_prop["from_x"], vehicle_prop["to_x"]))
                ax = float(actor.get("target_x") if actor.get("target_x") is not None else actor.get("x", 0.5))
                if lo - 0.12 <= ax <= hi + 0.12:
                    # Neighbours keep the same clear gap as everywhere else (the validator wants >= 0.14).
                    x = (0.86 - side * ACTOR_MIN_GAP) if right_edge else (0.14 + side * ACTOR_MIN_GAP)
                    actor["x"] = actor["target_x"] = x
                    actor["facing"] = "left" if x > 0.5 else "right"
                    side += 1
        # Hand-held objects follow their (possibly moved) holder.
        holder = next((a for a in actors if a["character_id"] != vehicle_prop.get("rider")), None)
        if holder is not None:
            sign = 1.0 if holder.get("facing", "right") == "right" else -1.0
            hx = _clamp(float(holder.get("target_x") if holder.get("target_x") is not None else holder["x"]) + sign * 0.08, 0.12, 0.88)
            for prop in placed:
                if prop["kind"] in _HANDHELD and prop["from_y"] < VEHICLE_GROUND_Y:
                    prop["from_x"] = prop["to_x"] = hx

    camera = None
    if vehicle_prop is not None and vehicle_prop["action"] in {"drive", "jump", "crash", "fly", "stuck", "float"}:
        start_x = _clamp(vehicle_prop["from_x"] + 0.06, 0.36, 0.64)
        end_x = _clamp(vehicle_prop["to_x"] - 0.04, 0.36, 0.64)
        mid_y = _clamp((vehicle_prop["from_y"] + vehicle_prop["to_y"]) / 2 - 0.12, 0.3, 0.66)
        zoom = {"close_up": 1.34, "wide": 0.98, "low_angle": 1.08}.get(camera_angle, 1.06)
        if vehicle_prop["action"] == "stuck":
            start_x = end_x = _clamp(vehicle_prop["from_x"], 0.4, 0.6)
        camera = CameraKeyframes(
            start_x=start_x,
            start_y=mid_y + (0.04 if camera_angle == "low_angle" else 0.0),
            start_zoom=zoom,
            end_x=end_x,
            end_y=mid_y,
            end_zoom=zoom + (0.10 if vehicle_prop["action"] in {"crash", "jump"} else 0.05),
            shake=0.35 if vehicle_prop["action"] in {"crash", "stuck"} else (0.12 if vehicle_prop["action"] == "drive" else 0.0),
        ).model_dump()

    return placed, expected, camera
