"""Per-scene contextual alignment validation and targeted scene regeneration.

Verifies every scene both semantically (against script, narration, character
profiles, environment, props, and grounding) and visually (post-render clip
duration sync, non-blank output, and real frame-to-frame animation motion).
When a scene fails validation, provides targeted repair/regeneration for ONLY
that failing scene.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from app.modules.video_rendering.probe import probe_duration
from app.modules.video_types.presets import RenderableVideoType
from app.modules.video_types.entities import (
    VEHICLE_KINDS,
    build_entity_registry,
    extract_scene_entities,
    scene_text_of,
    story_vehicle_of,
)
from app.modules.video_types.scene_director import (
    GROUND_Y_MAX,
    GROUND_Y_MIN,
    bind_scene_backgrounds,
    reconcile_backgrounds,
    reconcile_characters,
    reconcile_scene,
    template_transitions,
    story_entity_registry,
)
from app.modules.video_types.semantics import (
    THEME_HINTS,
    theme_supported,
    themes_compatible,
    ANIMAL_RIGS,
    character_mentioned_in_text,
    extract_story_props,
    infer_environment_rich,
    infer_rig_and_costume,
    parse_color_hex,
)
from app.schemas.script import ScriptPayload

MAX_SCENE_REGEN_ATTEMPTS = 3


def validate_scene_spec(
    payload: ScriptPayload,
    scene_index: int,
    video_type: RenderableVideoType,
    registry: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Validate one scene's mapping against its narration, cast, setting, props, and grounding."""
    scene = payload.scenes[scene_index]
    cast = {c.id: c for c in payload.characters}
    cast_dicts = [c.model_dump() for c in payload.characters]
    bg_map = {b.id: b for b in payload.stage_backgrounds}
    character_driven = video_type in {"2d_animated", "3d_animated", "cartoon", "hybrid", "block_world"}

    scene_text = f"{scene.narration}. {scene.action_description}. {scene.visual_prompt}"
    issues: list[str] = []
    checks: dict[str, bool] = {
        "characters_present": True,
        "character_fidelity": True,
        "spatial_grounding": True,
        "environment_match": True,
        "prop_relevance": True,
        "entity_coverage": True,
    }

    # 1. Character presence & no orphan actors
    present_ids = [a.character_id for a in scene.actors]
    present_set = set(present_ids)
    for cid in present_ids:
        if cid not in cast:
            checks["characters_present"] = False
            issues.append(f"Actor '{cid}' is not defined in script characters")

    if character_driven and scene.visual_role != "graphic":
        if not scene.actors:
            checks["characters_present"] = False
            issues.append("No animated characters present in character-driven scene")
        for cdict in cast_dicts:
            if character_mentioned_in_text(cdict, scene_text) and cdict["id"] not in present_set:
                checks["characters_present"] = False
                issues.append(f"Mentioned character '{cdict['name']}' missing from scene actors")

    # 2. Character visual profile fidelity (species/rig & valid hex colors)
    for cid in present_set:
        spec = cast.get(cid)
        if spec is None:
            continue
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
            checks["character_fidelity"] = False
            issues.append(f"Character '{spec.name}' should use '{expected_rig}' rig, not '{spec.rig_type}'")
        for color_field in ("skin_color", "outfit_color", "accent"):
            if not parse_color_hex(getattr(spec, color_field, "")):
                checks["character_fidelity"] = False
                issues.append(f"Character '{spec.name}' has unparsed {color_field}")

    # 3. Spatial grounding & actor separation
    for actor in scene.actors:
        if actor.pose not in {"fly", "climb"} and not (GROUND_Y_MIN <= actor.y <= GROUND_Y_MAX):
            checks["spatial_grounding"] = False
            issues.append(f"Actor '{actor.character_id}' floats off floor plane (y={actor.y:.2f})")
    if len(scene.actors) >= 2:
        if abs(scene.actors[0].x - scene.actors[1].x) < 0.14:
            checks["spatial_grounding"] = False
            issues.append("Multiple actors overlap horizontally")

    # 4. Environment relevance
    bg = bg_map.get(scene.background_id or "") or (payload.stage_backgrounds[0] if payload.stage_backgrounds else None)
    if bg is None and character_driven:
        checks["environment_match"] = False
        issues.append("Scene has no bound environment background")
    elif bg is not None:
        env_text = f"{bg.description} {bg.prompt} {scene.setting_description} {scene.visual_prompt} {scene.narration}"
        inferred_theme, _, _, _ = infer_environment_rich(env_text)
        if bg.theme in {"laboratory", "lab"} and inferred_theme in {"forest_clinic", "clinic", "hospital"}:
            checks["environment_match"] = False
            issues.append(f"Scene describes '{inferred_theme}' but background theme is '{bg.theme}'")
        own_text = f"{bg.description} {bg.prompt} {' '.join(bg.elements)}"
        own_theme, _, _, _ = infer_environment_rich(own_text)
        if (
            own_theme in THEME_HINTS
            and theme_supported(own_theme, own_text)
            and not themes_compatible(bg.theme, own_theme)
            and not theme_supported(bg.theme, own_text)
        ):
            checks["environment_match"] = False
            issues.append(f"Background is described as '{own_theme}' but would render as '{bg.theme}'")
        if bg.theme == "cliff_climb" and not any(w in (payload.topic + " " + payload.title).lower() for w in ("cliff", "climb", "mountain")):
            checks["environment_match"] = False
            issues.append("Unrelated legacy 'cliff_climb' background assigned")

    # 5. Prop relevance (reject unrelated filler props; check key story props)
    prop_kinds = {p.kind for p in scene.props}
    if "spark" in prop_kinds and "spark" not in scene_text.lower():
        checks["prop_relevance"] = False
        issues.append("Unrelated generic 'spark' prop present")
    expected_props = extract_story_props(scene_text, limit=2)
    if expected_props and not (prop_kinds & set(expected_props)):
        checks["prop_relevance"] = False
        issues.append(f"Story prop(s) {expected_props} mentioned in script not mapped in scene")

    # 6. Entity coverage: every vehicle, landmark, object and effect the scene text names must be on screen
    if registry is None:
        registry = build_entity_registry(
            [s.model_dump() for s in payload.scenes],
            story_text=f"{payload.topic} {payload.title}",
            declared=[e.model_dump() for e in payload.story_entities],
        )
    expected_entities = extract_scene_entities(
        scene_text_of(scene.model_dump()), limit=4, story_vehicle=story_vehicle_of(registry)
    )
    from app.modules.video_types.scene_director import only_talked_about_here

    theme = next((bg.theme for bg in payload.stage_backgrounds if bg.id == scene.background_id), "")
    present_kinds = {p.kind for p in scene.props}
    # "घर का ड्रॉइंग रूम" names a house the scene is inside; "इस गेम में लाल गाड़ी" a car in a game.
    expected_entities = [k for k in expected_entities if k in present_kinds or not only_talked_about_here(k, theme)]
    covered = [
        k for k in expected_entities
        if k in present_kinds or (k in VEHICLE_KINDS and present_kinds & VEHICLE_KINDS)
    ]
    coverage = len(covered) / len(expected_entities) if expected_entities else 1.0
    missing_entities = [k for k in expected_entities if k not in covered]
    if missing_entities:
        checks["entity_coverage"] = False
        issues.append(f"Script mentions {missing_entities} but the scene does not show them")
    rider_ids = {p.rider for p in scene.props if p.rider}
    for rid in rider_ids:
        if rid not in present_set:
            checks["entity_coverage"] = False
            issues.append(f"Vehicle rider '{rid}' is not an actor in this scene")

    weights = {name: (coverage if name == "entity_coverage" else (1.0 if ok else 0.0)) for name, ok in checks.items()}
    score = round(100.0 * sum(weights.values()) / max(1, len(weights)), 1)
    return {
        "scene_index": scene_index,
        "passed": len(issues) == 0,
        "score": score,
        "checks": checks,
        "issues": issues,
        "entities_expected": expected_entities,
        "entities_present": sorted(present_kinds),
        "entity_coverage": round(coverage, 3),
    }


def repair_scene_for_regeneration(
    payload: ScriptPayload,
    scene_index: int,
    video_type: RenderableVideoType,
) -> tuple[ScriptPayload, dict[str, Any]]:
    """Regenerate/repair ONLY the failing scene's visual mapping (plus cast/background consistency)."""
    data = payload.model_dump()
    if data.get("characters"):
        data["characters"] = reconcile_characters(
            data["characters"],
            topic=payload.topic,
            title=payload.title,
            series=payload.series,
            video_type=video_type,
        )
    data["stage_backgrounds"] = reconcile_backgrounds(
        data.get("stage_backgrounds") or [],
        topic=payload.topic,
        title=payload.title,
        scenes=data["scenes"],
    )
    registry = story_entity_registry(data)
    bind_scene_backgrounds(data)
    repaired_scene, blueprint = reconcile_scene(
        data["scenes"][scene_index],
        scene_index=scene_index,
        total_scenes=len(data["scenes"]),
        characters=data.get("characters") or [],
        backgrounds=data["stage_backgrounds"],
        video_type=video_type,
        entities=registry,
        transitions=template_transitions(data),
    )
    data["scenes"][scene_index] = repaired_scene
    return ScriptPayload.model_validate(data), blueprint


def _sample_frame_bytes(ffmpeg: str, clip_path: Path, timestamp_s: float) -> bytes | None:
    cmd = [
        ffmpeg, "-v", "error",
        "-ss", f"{max(0.0, timestamp_s):.3f}",
        "-i", str(clip_path),
        "-frames:v", "1",
        "-vf", "scale=64:64",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ]
    res = subprocess.run(cmd, capture_output=True, timeout=15, check=False)
    if res.returncode != 0 or len(res.stdout) < 64 * 64 * 3:
        return None
    return res.stdout[: 64 * 64 * 3]


def validate_rendered_scene_clip(
    ffmpeg: str,
    ffprobe: str,
    clip_path: Path,
    *,
    expected_frames: int,
    fps: int,
    require_motion: bool = True,
) -> dict[str, Any]:
    """Verify rendered scene MP4 matches beat timeline duration, is non-blank, and has real motion."""
    issues: list[str] = []
    expected_s = expected_frames / max(1, fps)

    if not clip_path.is_file() or clip_path.stat().st_size < 1024:
        return {
            "passed": False,
            "duration_seconds": 0.0,
            "expected_seconds": round(expected_s, 3),
            "motion_delta": 0.0,
            "issues": ["Rendered scene clip is missing or empty"],
        }

    actual_s = probe_duration(ffprobe, clip_path)
    if abs(actual_s - expected_s) > 0.15:
        issues.append(f"Clip duration {actual_s:.2f}s mismatches narration beat {expected_s:.2f}s")

    # Sample start, middle, and near-end frames to detect blank frames or frozen video
    f_start = _sample_frame_bytes(ffmpeg, clip_path, min(0.15, expected_s * 0.1))
    f_mid = _sample_frame_bytes(ffmpeg, clip_path, expected_s * 0.5)
    f_end = _sample_frame_bytes(ffmpeg, clip_path, max(0.0, expected_s - 0.18))

    motion_delta = 0.0
    if f_start is None or f_mid is None:
        issues.append("Could not decode frames from rendered scene clip")
    else:
        # Check non-blank (spread between min and max brightness across frame)
        if (max(f_mid) - min(f_mid)) < 12:
            issues.append("Rendered scene frame is blank or flat single color")
        sample_b = f_end or f_mid
        diff_a = sum(abs(a - b) for a, b in zip(f_start, f_mid)) / len(f_start)
        diff_b = sum(abs(a - b) for a, b in zip(f_mid, sample_b)) / len(f_mid)
        motion_delta = round(max(diff_a, diff_b), 2)
        if require_motion and motion_delta < 0.35 and expected_s >= 1.5:
            issues.append(f"Rendered scene appears static (frame motion delta={motion_delta:.2f})")

    return {
        "passed": len(issues) == 0,
        "duration_seconds": round(actual_s, 3),
        "expected_seconds": round(expected_s, 3),
        "motion_delta": motion_delta,
        "issues": issues,
    }
