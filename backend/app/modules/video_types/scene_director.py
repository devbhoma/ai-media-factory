"""Structured Scene-Level Story Director & Script-to-Animation Blueprint Builder.

Bridges script generation, character profiling, environment selection, prop
grounding, spatial choreography, and animation engines so every generated scene
faithfully represents its narration, characters, actions, and setting.
"""

from __future__ import annotations

from typing import Any

from app.modules.video_types.presets import RenderableVideoType, resolve_video_type
from app.modules.video_types.semantics import (
    ANIMAL_RIGS,
    character_mentioned_in_text,
    extract_story_props,
    infer_accessory_from_text,
    infer_character_colors_from_prompt,
    infer_environment_rich,
    infer_pose_and_expression,
    infer_rig_and_costume,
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
        should_upgrade = (
            (current_theme == "cliff_climb" and not topic_mentions_cliff)
            or (current_theme in {"laboratory", "lab"} and best_theme in {"forest_clinic", "clinic", "hospital"})
            or (current_theme in {"modern_room", "room", "custom"} and best_theme != "modern_room")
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
) -> dict[str, Any]:
    """Anchor a story prop spatially to the character(s) interacting with it."""
    if not actors:
        return PropBeat(kind=kind, from_x=0.44, from_y=0.64, to_x=0.56, to_y=0.60, trigger_at_pct=0.12).model_dump()  # type: ignore[arg-type]

    primary = actors[0]
    secondary = actors[1] if len(actors) > 1 else None

    # Find specific owner for story props (e.g., doctor holds stethoscope/prescription; rabbit holds carrot)
    owner = primary
    receiver = secondary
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
    return PropBeat(kind=kind, from_x=hx, from_y=hy, to_x=hx, to_y=_clamp(hy - 0.02, 0.46, 0.75), trigger_at_pct=0.10).model_dump()  # type: ignore[arg-type]


def reconcile_scene(
    scene: dict[str, Any],
    *,
    scene_index: int,
    total_scenes: int,
    characters: list[dict[str, Any]],
    backgrounds: list[dict[str, Any]],
    video_type: RenderableVideoType,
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
    character_driven = video_type in {"2d_animated", "3d_animated", "cartoon", "hybrid"}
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
    for raw_p in sc.get("props") or []:
        if not isinstance(raw_p, dict):
            continue
        kind = str(raw_p.get("kind") or "")
        # Drop unrelated generic filler props (like auto-injected yellow 'spark' circles!)
        if kind in _GENERIC_FILLER_PROPS:
            continue
        # Drop props that don't relate to the scene text when story-specific props exist
        if story_prop_kinds and kind not in story_prop_kinds and kind not in scene_text.lower():
            continue
        placed = _place_prop_for_scene(kind, sc["actors"], cast_map, scene_text)
        kept_props.append(placed)
        kept_kinds.add(kind)

    for skind in story_prop_kinds:
        if skind not in kept_kinds and len(kept_props) < 2:
            kept_props.append(_place_prop_for_scene(skind, sc["actors"], cast_map, scene_text))
            kept_kinds.add(skind)

    sc["props"] = kept_props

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
        sc["transition_in"] = "zoom_punch" if beat == "climax" else ("whip_pan" if scene_index % 2 == 1 else "fade")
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
    if len(visual_prompt) < 16:
        sc["visual_prompt"] = (
            f"Original {video_type.replace('_', ' ')} scene in {bg_spec.get('description') or bg_spec['theme']}. "
            f"Characters: {char_anchors}. Action: {action_desc or narration[:140]}. No text or watermarks."
        )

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
        )
        reconciled_scenes.append(sc)
        blueprints.append(bp)

    data["scenes"] = reconciled_scenes
    return ScriptPayload.model_validate(data), blueprints
