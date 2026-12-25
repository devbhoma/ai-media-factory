"""Storyboard: every shot of a script as a small picture with its lines, before the full render.

A full render takes minutes; a storyboard takes seconds and shows the problems a render would have
(a missing character, an object that can't be drawn, the wrong place). It uses the same scene
planning and the same shot cutting as the render. For the storybook format it paints the places
now; the render then reuses those pictures from the image cache instead of painting them again.
"""

from __future__ import annotations

import json
import re
import shutil
import uuid
from pathlib import Path

from app.modules.costs.service import record_usage
from app.core.config import ensure_storage, get_settings
from app.core.errors import AppError
from app.core.time import iso, utcnow
from app.models import Script
from app.modules.channels.service import current_channel
from app.modules.video_types import default_render_config, resolve_scene_engine
from app.modules.templates.director import choose_look, place_style, toon_heads, toon_style
from app.modules.video_types.scene_director import build_story_blueprint
from app.modules.video_types.story_planner import plan_story_assets
from app.schemas.script import ScriptPayload, StageBackground

THUMB_W, THUMB_H = 360, 640
DRAWN_ENGINES = {"2d_puppet", "cartoon_2d", "storybook"}
_FILE = re.compile(r"^s\d{1,2}-\d{1,2}\.jpg$")


def storyboard_dir(script_id: uuid.UUID) -> Path:
    return ensure_storage() / "storyboards" / str(script_id)


def _script(db, script_id: uuid.UUID) -> Script:
    channel = current_channel(db)
    script = db.get(Script, script_id)
    if script is None or script.channel_id != channel.id:
        raise AppError("Script not found", 404)
    return script


def _pin_look(db, script: Script, parsed: ScriptPayload, channel) -> dict | None:
    """This video's palette and light, chosen once and kept on the script: the render paints the same places."""
    spec = (parsed.template or {}).get("spec")
    if not spec:
        return None
    if parsed.look:
        return parsed.look
    from app.modules.video_rendering.service import _recent_bibles

    look = choose_look(spec, str(script.id), _recent_bibles(db, channel.id, None))
    script.payload = {**(script.payload or {}), "look": look}
    db.commit()
    parsed.look = look
    return look


def build_storyboard(db, script_id: uuid.UUID) -> dict:
    from app.modules.image_generation.service import image_provider_for
    from app.modules.image_generation.storybook import painted_background
    from app.modules.video_rendering.cache import ArtifactCache
    from app.modules.video_rendering.engines.puppet_2d import build_stage_background, render_puppet_scene, scene_shots
    from app.modules.video_rendering.service import _CachedImages, pictures_for, require_pictures

    script = _script(db, script_id)
    channel = current_channel(db)
    video_type = script.video_type or "2d_animated"
    parsed = plan_story_assets(ScriptPayload.model_validate(script.payload), video_type)
    parsed, _blueprint = build_story_blueprint(parsed, video_type)  # same staging as the render
    look = _pin_look(db, script, parsed, channel)
    full = default_render_config(script.render_config or {}, video_type=video_type)
    band = str(((((parsed.template or {}).get("spec") or {}).get("text")) or {}).get("caption_position") or "bottom")
    if band in {"top", "middle", "bottom"}:
        full = full.model_copy(update={"caption_band": band})  # same framing as the render
    thumb = full.model_copy(update={"width": THUMB_W, "height": THUMB_H, "show_subtitles": False, "show_title": False,
                                    "show_on_screen_text": False})
    cast = {spec.id: spec for spec in parsed.characters}
    folder = storyboard_dir(script.id)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)

    provider = None
    notes: list[str] = []
    painted: dict[str, Path] = {}
    if video_type == "storybook":
        source = pictures_for(db, channel, script)
        require_pictures(source, video_type)
        settings = get_settings()
        cache = ArtifactCache(ensure_storage(), enabled=settings.render_cache_enabled)
        provider = image_provider_for(source)
        if cache.enabled:
            provider = _CachedImages(provider, cache)

    from app.modules.image_generation.sprites import SpriteBook, sprite_sets_for

    sprite_sets = sprite_sets_for(db, channel.id, parsed.characters)
    sprites = SpriteBook(sprite_sets) if sprite_sets else None
    scenes_out = []
    start_s = 0.0
    for index, scene in enumerate(parsed.scenes):
        frames = max(1, round(scene.duration_seconds * full.fps))
        engine = resolve_scene_engine(video_type, scene.engine, scene.visual_role)
        bg = next((b for b in parsed.stage_backgrounds if b.id == scene.background_id), None) or (
            parsed.stage_backgrounds[0] if parsed.stage_backgrounds else None)
        shots_out = []
        if engine in DRAWN_ENGINES:
            shots = scene_shots(scene, index, frames, full, cast)
            background = None
            if engine == "storybook":
                place = bg or StageBackground(id="default", theme="park")
                if place.id not in painted:
                    # Same size, prompt and seed as the render, so the render reuses this picture.
                    place_costs: list[float] = []
                    painted[place.id] = painted_background(provider, place, folder, width=full.width, height=full.height,
                                                           seed_key=str(channel.id), costs=place_costs,
                                                           **place_style(parsed.template, look))
                    if sum(place_costs):
                        record_usage(db, channel_id=channel.id, provider=provider.name, operation="image", units=1,
                                     estimated_cost_usd=sum(place_costs),
                                     detail={"pipeline": "storyboard", "place": place.id})
                        db.commit()  # the money is spent even if a later scene fails
                background = painted[place.id]
            stage = build_stage_background(THUMB_W, THUMB_H, bg, custom_image=background)
            moments = [min(frames - 1, (shot.start + shot.end) // 2) for shot in shots]
            pictures = render_puppet_scene(
                ffmpeg="", out_path=folder / "unused.mp4", scene=scene, scene_index=index, frames=frames, config=thumb,
                cast=cast, stage_bg=stage, bg_spec=bg, cartoon_mode=(engine == "cartoon_2d"),
                background_image=background, capture=moments, sprites=sprites,
                toon_heads=toon_heads(parsed.template), toon_style=toon_style(parsed.template),
            ) or []
            for number, (shot, picture) in enumerate(zip(shots, pictures)):
                name = f"s{index}-{number}.jpg"
                picture.convert("RGB").save(folder / name, format="JPEG", quality=82)
                shots_out.append({
                    "kind": shot.kind, "subject": cast[shot.subject].name if shot.subject in cast else None,
                    "start_s": round(start_s + shot.start / full.fps, 2), "end_s": round(start_s + shot.end / full.fps, 2),
                    "picture": name,
                })
        elif engine == "block_world":
            from app.modules.video_rendering import block_world
            from app.modules.video_rendering.block_world import director as blocks

            plan = blocks.scene_plan(scene, cast=cast, background=bg, frames=frames, fps=full.fps, width=THUMB_W, height=THUMB_H,
                                     speech=blocks.rough_speech(scene), sizes=blocks.sizes_before(parsed.scenes, index), seed=f"{script.id}:{index}")
            ends = [min(plan["duration"], shot["end"]) for shot in plan["shots"]]
            pictures = block_world.stills(plan, [(shot["start"] + end) / 2 for shot, end in zip(plan["shots"], ends)])
            for number, (shot, end, picture) in enumerate(zip(plan["shots"], ends, pictures)):
                name = f"s{index}-{number}.jpg"
                picture.save(folder / name, format="JPEG", quality=82)
                shots_out.append({"kind": "shot", "subject": None, "start_s": round(start_s + shot["start"], 2),
                                  "end_s": round(start_s + end, 2), "picture": name})
        else:
            shots_out.append({"kind": "scene", "subject": None, "start_s": round(start_s, 2),
                              "end_s": round(start_s + scene.duration_seconds, 2), "picture": None})
        speakers = {spec.id: spec.name for spec in parsed.characters}
        scenes_out.append({
            "index": index,
            "beat": scene.story_beat,
            "duration_s": scene.duration_seconds,
            "place": (bg.description or bg.theme.replace("_", " ")) if bg else "",
            "engine": engine,
            "lines": [{"speaker": speakers.get(line.speaker, line.speaker), "text": line.text} for line in scene.lines]
                     or [{"speaker": "narrator", "text": scene.narration}],
            "characters": [speakers.get(actor.character_id, actor.character_id) for actor in scene.actors],
            "objects": [prop.label or prop.kind.replace("_", " ") for prop in scene.props],
            "undrawn": scene.undrawn,
            "shots": shots_out,
        })
        start_s += scene.duration_seconds
    if any(scene["undrawn"] for scene in scenes_out):
        notes.append("Some things in the script can't be drawn and will be left out (listed per scene). Edit the script if they matter.")
    if video_type not in {"2d_animated", "cartoon", "storybook", "hybrid", "block_world"}:
        notes.append("This format paints its pictures during the render, so the storyboard shows the shot plan and lines only.")
    board = {"script_id": str(script.id), "video_type": video_type, "built_at": iso(utcnow()),
             "duration_s": round(start_s, 1), "scenes": scenes_out, "notes": notes}
    (folder / "storyboard.json").write_text(json.dumps(board, ensure_ascii=False), encoding="utf-8")
    return board


def read_storyboard(db, script_id: uuid.UUID) -> dict:
    script = _script(db, script_id)
    path = storyboard_dir(script.id) / "storyboard.json"
    if not path.is_file():
        raise AppError("No storyboard yet", 404)
    return json.loads(path.read_text(encoding="utf-8"))


def storyboard_picture(db, script_id: uuid.UUID, name: str) -> Path:
    script = _script(db, script_id)
    if not _FILE.match(name):
        raise AppError("Picture not found", 404)
    path = storyboard_dir(script.id) / name
    if not path.is_file():
        raise AppError("Picture not found", 404)
    return path
