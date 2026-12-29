import logging
import subprocess
import time
import uuid
import zlib
from datetime import datetime
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from sqlalchemy import delete, select, update

from app.api.serialize import episode_out
from app.core.config import ensure_storage, get_settings
from app.core.tenant import ai_settings, bind_channel_id
from app.core.db import get_session
from app.core.errors import AppError
from app.core.storage_guard import StorageUnavailable, require_storage
from app.core.time import as_utc, iso, ist_day_start, utcnow
from app.models import Asset, Episode, SceneRender, Script, Series, TopicIdea
from app.modules.channels.service import current_channel
from app.integrations.llm import llm_cost, maybe_llm
from app.modules.costs.service import record_usage
from app.modules.image_generation.service import (
    image_provider_for,
    punch_in,
    render_caption_overlay,
)
from app.modules.video_rendering.audio_library import episode_mood, pick_music, pick_sfx_variant
from app.modules.video_rendering.cache import ArtifactCache, engine_code_version, file_hash, stable_hash
from app.modules.video_rendering.captions import BEAT_PAUSE, FPS, build_srt, build_timeline, build_word_srt
from app.modules.image_generation.storybook import painted_background
from app.modules.video_rendering.engines import (
    build_stage_background,
    render_3d_scene,
    render_image_to_video_scene,
    render_motion_graphic_scene,
    render_puppet_scene,
)
from app.modules.video_rendering.ffmpeg_cmds import audio_command, concat_command, narration_command, scene_command
from app.modules.video_rendering.probe import probe_duration, probe_media
from app.modules.video_rendering.progress import RETRY_AFTER, render_progress, render_retry_at
from app.modules.video_rendering import diversity, hero_shots, picture_check as pc
from app.modules.video_rendering.encoder import h264_args
from app.modules.video_rendering.qc import evaluate_qc
from app.realtime import EventType, build_event, publish_event
from app.modules.video_rendering.scene_validator import (
    MAX_SCENE_REGEN_ATTEMPTS,
    repair_scene_for_regeneration,
    validate_rendered_scene_clip,
    validate_scene_spec,
)
from app.modules.video_rendering.sfx import resolve_sfx_path
from app.modules.video_types import default_render_config, get_pipeline_spec, resolve_scene_engine, resolve_video_type
from app.modules.video_types.scene_director import build_story_blueprint
from app.modules.video_types.story_planner import plan_story_assets, validate_character_consistency
from app.modules.voice_generation.alignment import align
from app.modules.voice_generation.performance import plan_episode_voice, render_beat_voice, resolve_provider
from app.modules.voice_generation.service import FALLBACK_PREFIX, synthesize
from app.modules.work.context import checkpoint, progress as work_progress
from app.schemas.script import ScriptPayload, SfxEvent, StageBackground

logger = logging.getLogger(__name__)


class RenderSuperseded(RuntimeError):
    pass


def pictures_for(db, channel, script):
    """The channel, or the show's own picture setting, for image_provider_for."""

    from app.modules.image_generation.service import picture_source

    topic = db.get(TopicIdea, script.topic_id) if script is not None and script.topic_id else None
    series = db.get(Series, topic.series_id) if topic is not None and topic.series_id else None
    return picture_source(channel, series)


def require_pictures(channel, video_type: str | None) -> None:
    """Picture formats never fall back to text cards: refuse before rendering, with what to change."""

    from app.modules.video_types.registry import spec_for

    if not spec_for(video_type).needs_image_provider:
        return
    if not getattr(image_provider_for(channel), "real", False):
        raise AppError(
            f"{spec_for(video_type).label} needs pictures. In Settings, choose Illustrated (free) or OpenAI as the image "
            "provider, or pick a format that draws everything itself (2D character animation).", 422,
        )


def begin_render(db, script_id: uuid.UUID) -> Episode:
    channel = current_channel(db)
    script = db.get(Script, script_id)
    if script is None or script.channel_id != channel.id:
        raise AppError("Script not found", 404)
    if script.status != "approved":
        raise AppError("Approve the script before rendering", 409)
    if script.video_type == "compilation":
        raise AppError("A compilation is rebuilt from its series (Channel → Series → Long video), not rendered here", 409)
    if (script.payload or {}).get("take"):
        raise AppError("This is an old test video. It is kept as it is and cannot be made again", 409)
    if script.video_type not in ("jungle_band", "anime_race") and not (script.payload or {}).get("chapters"):  # a song sheet or a long story: no single script
        parsed = ScriptPayload.model_validate(script.payload)
        if parsed.format != "short":
            raise AppError("Long-form rendering is not in this version", 400)
        require_pictures(pictures_for(db, channel, script), script.video_type or parsed.video_type)
    episode = db.scalars(
        select(Episode).where(Episode.script_id == script.id).with_for_update().execution_options(populate_existing=True)
    ).first()
    if episode is None:
        raise AppError("Episode not found", 404)
    from app.modules.work.queue import open_task

    if episode.state == "rendering" and open_task(db, "render", episode.id) is not None:
        raise AppError("This video is already being made or waits its turn", 409)
    retry_at = render_retry_at(episode)
    if retry_at and utcnow() < retry_at:
        raise AppError("Render already in progress", 409)
    if episode.state not in {"script_approved", "qc_failed", "qc_passed", "approved_for_upload", "rendering"}:
        raise AppError("This episode cannot be rendered from its current state", 409)
    # Where to go back to when the owner stops this render.
    episode.before_render = {"state": episode.state, "error": episode.error}
    episode.render_started_at = utcnow()
    episode.render_progress = render_progress("queued")
    episode.state = "rendering"
    episode.error = None
    db.commit()
    db.refresh(episode)
    publish_event(
        build_event(
            EventType.RENDER_QUEUED,
            channel_id=episode.channel_id,
            entity_type="episode",
            entity_id=episode.id,
            payload=episode_out(episode, script.title),
        )
    )
    return episode


def start_render(db, episode: Episode, *, background=None, by: str = "you") -> None:
    """Queue the render that begin_render prepared."""
    from app.modules.work.queue import submit

    episode_id, started_at = str(episode.id), iso(episode.render_started_at)
    submit(db, "render", episode_id, {"before": getattr(episode, "before_render", None) or {}}, background=background, by=by,
           celery=lambda: enqueue_render(episode_id, started_at))


def enqueue_render(episode_id: str, started_at: str | None) -> None:
    from app.workers.tasks import render_episode

    try:
        render_episode.delay(episode_id, started_at)
    except Exception:
        logger.warning("Could not enqueue render %s", episode_id)
        with get_session() as db:
            episode = db.get(Episode, uuid.UUID(episode_id), with_for_update=True)
            if _is_queued(episode, started_at):
                _fail(db, episode, "The background queue is unavailable. Try rendering again.")


def _is_queued(episode: Episode | None, started_at: str | None) -> bool:
    return bool(
        episode is not None
        and episode.state == "rendering"
        and (started_at is None or iso(episode.render_started_at) == started_at)
        and (episode.render_progress or {}).get("phase") in (None, "queued")
    )


def execute_render(episode_id: str, started_at: str | None = None) -> None:
    with get_session() as db:
        episode = db.get(Episode, uuid.UUID(episode_id), with_for_update=True, populate_existing=True)
        if not _is_queued(episode, started_at):
            return
        attempt_started_at = episode.render_started_at
        bind_channel_id(db, episode.channel_id)
        try:
            try:
                require_storage()
            except StorageUnavailable as exc:
                _fail(db, episode, f"Render paused: {exc}", started_at=attempt_started_at)
                return
            _report(db, episode, "preparing")
            root = ensure_storage()
            with TemporaryDirectory(prefix=f"{episode.id}-", dir=root / "work") as work_dir:
                _render_attempt(db, episode, root, Path(work_dir))
        except RenderSuperseded:
            db.rollback()
        except Exception:
            logger.exception("render failed")
            db.rollback()
            try:
                _fail(db, episode, "Render failed before a quality report was saved", started_at=attempt_started_at)
            except RenderSuperseded:
                db.rollback()


def _update_render(db, episode: Episode, *, started_at: datetime | None = None, **values) -> None:
    changed = db.execute(
        update(Episode)
        .where(
            Episode.id == episode.id,
            Episode.state == "rendering",
            Episode.render_started_at == (started_at or episode.render_started_at),
        )
        .values(updated_at=utcnow(), **values)
    )
    if changed.rowcount != 1:
        raise RenderSuperseded


def _episode_title(db, episode: Episode) -> str | None:
    script = db.get(Script, episode.script_id)
    return script.title if script else None


# Share of a render's time that lies before each step, and how much the step itself takes (percent).
_STEP_SHARE = {"preparing": (0, 2), "narration": (2, 18), "scenes": (20, 65), "assembly": (85, 10), "quality": (95, 5)}
_STEP_LABEL = {"preparing": "Preparing", "narration": "Recording the voices", "scenes": "Making the scenes",
               "assembly": "Joining the video", "quality": "Checking the video"}


def _tell_queue(phase: str, completed: int | None = None, total: int | None = None, **_more) -> None:
    start, share = _STEP_SHARE.get(phase, (0, 0))
    percent = start + (share * min(completed or 0, total) / total if total else 0)
    word = {"narration": "line", "scenes": "scene"}.get(phase)
    detail = f"{word} {min((completed or 0) + 1, total)} of {total}" if total and word else ""
    work_progress(_STEP_LABEL.get(phase, phase), percent, detail)


def _report(db, episode: Episode, phase: str, **details) -> None:
    checkpoint()
    _tell_queue(phase, **details)
    progress = render_progress(phase, **details)
    _update_render(db, episode, render_progress=progress)
    db.commit()
    publish_event(
        build_event(
            EventType.RENDER_PROGRESS,
            channel_id=episode.channel_id,
            entity_type="episode",
            entity_id=episode.id,
            payload={
                "episode_id": str(episode.id),
                "state": "rendering",
                "render_started_at": iso(episode.render_started_at),
                "render_progress": progress,
                "render_retry_at": iso(utcnow() + RETRY_AFTER),
            },
        )
    )


def _render_attempt(db, episode: Episode, root: Path, work: Path) -> None:
    image_provider = None  # set when this format paints pictures; checked for the quota alert
    script = db.get(Script, episode.script_id)
    channel = current_channel(db)
    if script.video_type == "jungle_band":
        from app.modules.video_rendering.jungle_band.episode import render_song

        return render_song(db, episode, script, root, work)
    if script.video_type == "anime_race":
        from app.modules.video_rendering.anime_race.episode import render_race

        return render_race(db, episode, script, root, work)
    if script.video_type == "block_world" and (script.payload or {}).get("chapters"):
        from app.modules.video_rendering.block_world.long import render_story

        return render_story(db, episode, script, root, work)
    parsed = ScriptPayload.model_validate(script.payload)
    settings = ai_settings()
    ffmpeg = settings.resolved_ffmpeg
    ffprobe = settings.resolved_ffprobe
    spoken_lines = [scene.narration for scene in parsed.scenes]
    total = len(spoken_lines)
    resolved_type = resolve_video_type(
        parsed.video_type or getattr(episode, "video_type", None) or getattr(channel, "default_video_type", "2d_animated"),
        series=parsed.series,
        title=parsed.title,
    )
    config = default_render_config(
        parsed.render_config.model_dump() if parsed.render_config else (getattr(episode, "render_config", None) or getattr(channel, "render_config", None)),
        video_type=resolved_type,
    )
    caption_band = str((((parsed.template or {}).get("spec") or {}).get("text") or {}).get("caption_position") or "bottom")
    if caption_band in {"top", "middle", "bottom"}:
        config = config.model_copy(update={"caption_band": caption_band})
    # Narration is fitted to this video's own limit (a template may ask for less than the 60 s Shorts cap).
    max_seconds = float(min(60, config.duration_max_s))
    language = parsed.spoken_language
    voice_choice = channel.voice_provider or "auto"
    if voice_choice == "hindi" and language == "en":
        voice_choice = "auto"
    direction = parsed.voice.model_dump()
    audio = work / "narration.wav"
    voice_clips = []
    speech_durations = []
    voice_cost = 0.0
    enhanced = (getattr(channel, "pipeline_version", None) or "v1") == "v2"
    cache = ArtifactCache(root, enabled=enhanced and settings.render_cache_enabled)
    voice_report: dict | None = None
    voices_used: list[str] = []
    beat_words: list[list[dict]] | None = None
    try:
        _report(db, episode, "narration", completed=0, total=total)
        if enhanced:
            voice_clips, speech_durations, voice_cost, voice_report, beat_words = _enhanced_narration(
                db, episode, channel, parsed, work, cache, settings, voice_choice, language, max_seconds=max_seconds
            )
            timeline = build_timeline([scene.duration_seconds for scene in parsed.scenes], speech_durations)
            timeline_frames = sum(beat.frames for beat in timeline)
            timeline_seconds = timeline_frames / FPS
            if timeline_seconds > max_seconds:
                _fail(db, episode, f"The narrated timeline runs {timeline_seconds:.1f}s even at the fastest clear pace. "
                                   f"Shorten the spoken lines to fit {max_seconds:.0f}s.")
                return
            _run(narration_command(ffmpeg, voice_clips, timeline, str(audio)))
        else:
            narrator_provider, narrator_voice = voice_choice, None
            if settings.narrator_rotation:
                from app.modules.voice_generation.casting import episode_narrator
                from app.modules.voice_generation.service import kokoro_available

                narrator_provider, narrator_voice = episode_narrator(
                    voice_choice, language, str(episode.script_id), _recent_narrators(db, channel.id, episode.id),
                    kokoro_ok=kokoro_available(settings))
            for index, line in enumerate(spoken_lines):
                voice_path = work / f"voice-{index}.wav"
                voice_name, cost = synthesize(line, voice_path, direction, provider=narrator_provider, language=language,
                                              voice_name=narrator_voice)
                voices_used.append(voice_name)
                voice_cost += cost
                record_usage(
                    db, channel_id=channel.id, episode_id=episode.id, provider=voice_name,
                    operation="voice", units=1, estimated_cost_usd=cost, detail={"beat": index + 1},
                )
                duration = probe_duration(ffprobe, voice_path)
                if duration <= 0:
                    raise RuntimeError(f"Beat {index + 1} did not produce playable narration")
                voice_clips.append(str(voice_path))
                speech_durations.append(duration)
                _report(db, episode, "narration", completed=index + 1, total=total)
            planned = [scene.duration_seconds for scene in parsed.scenes]
            boost = _fit_rate_pct(planned, speech_durations, max_seconds)
            if boost:
                # Too long for this video's limit: speak a little faster (same pitch) instead of failing QC later.
                for index, clip in enumerate(voice_clips):
                    faster = work / f"voice-{index}-fit.wav"
                    _run([ffmpeg, "-y", "-loglevel", "error", "-i", clip, "-filter:a", f"atempo={1 + boost / 100:.4f}",
                          str(faster)])
                    voice_clips[index] = str(faster)
                    speech_durations[index] = probe_duration(ffprobe, faster)
            timeline = build_timeline(planned, speech_durations)
            timeline_frames = sum(beat.frames for beat in timeline)
            timeline_seconds = timeline_frames / FPS
            if timeline_seconds > max_seconds:
                _fail(db, episode, f"The narrated timeline runs {timeline_seconds:.1f}s. "
                                   f"Shorten the spoken lines or planned beats to fit {max_seconds:.0f}s.")
                return
            _run(narration_command(ffmpeg, voice_clips, timeline, str(audio)))
    except RenderSuperseded:
        raise
    except Exception as exc:
        _fail(db, episode, f"Voice generation failed: {exc}")
        return

    image_dir = root / "images" / str(episode.id)
    image_dir.mkdir(parents=True, exist_ok=True)
    assets = []
    video = work / "finished.mp4"
    thumbnail = work / "thumbnail.jpg"
    captions = build_word_srt(beat_words, timeline) if enhanced and beat_words else build_srt(spoken_lines, timeline)
    manifest = work / "scenes.ffconcat"
    pipeline_spec = get_pipeline_spec(resolved_type)
    # Templates with word captions burn them in with libass after assembly (proper Hindi shaping), so the
    # scenes leave their drawn subtitle strip out.
    caption_mode = str((((parsed.template or {}).get("spec") or {}).get("text") or {}).get("captions") or "")
    caption_position = str((((parsed.template or {}).get("spec") or {}).get("text") or {}).get("caption_position") or "bottom")
    burn_font = None
    if caption_mode in {"word_pop", "karaoke", "beat_pill"} and enhanced and beat_words and config.show_subtitles:
        from app.modules.video_rendering.word_captions import caption_fonts

        burn_font = caption_fonts(getattr(settings, "caption_font", "") or "")
        if burn_font:  # callouts come with the captions too, so the drawn on-screen text stays off
            config = config.model_copy(update={"show_subtitles": False, "show_on_screen_text": False})
    # Build structured story-level & scene-level mapping guaranteeing original characters,
    # accurate species/colors, grounded staging, matching environments, and story-bound props
    written = [list(scene.props) for scene in parsed.scenes] if resolved_type == "block_world" and parsed.generator == "hand_written" else None
    parsed = plan_story_assets(parsed, resolved_type)
    # What the script itself mapped, before the director fills gaps: shows where context was missing.
    script_mapping = [validate_scene_spec(parsed, i, resolved_type) for i in range(len(parsed.scenes))]
    parsed, story_blueprint = build_story_blueprint(parsed, resolved_type)

    def as_drawn(position: int):
        """The scene as it is drawn. A hand-written story shows only its own things: "who took my crown?" is no
        reason to put a crown on the ground. The checks before and after still work with the filled-in mapping."""
        found = parsed.scenes[position]
        return found if written is None else found.model_copy(update={"props": written[position]})

    cast = {spec.id: spec for spec in parsed.characters}
    stage_bg_cache = {}
    sfx_tracks: list[tuple[str, int, float]] = []
    scene_render_rows: list[SceneRender] = []
    scene_cache_hits = 0
    scene_alignment_reports: list[dict] = []
    try:
        def report_image_wait(wait_seconds: int) -> None:
            _report(db, episode, "scenes", completed=index, total=total, activity="provider_wait", retry_seconds=wait_seconds)

        def build_locked_image_prompt(scene_obj, bg_obj) -> str:
            actor_notes = []
            for a in scene_obj.actors:
                spec = cast.get(a.character_id)
                if spec:
                    actor_notes.append(
                        f"{spec.name} ({spec.appearance_prompt}; rig={spec.rig_type}, costume={spec.costume}, "
                        f"pose={a.pose}, expression={a.expression})"
                    )
            env_note = (bg_obj.prompt or bg_obj.description) if bg_obj else scene_obj.setting_description
            parts = [
                scene_obj.visual_prompt or scene_obj.narration,
                f"Characters: {'; '.join(actor_notes)}" if actor_notes else "",
                f"Environment: {env_note}" if env_note else "",
                f"Action: {scene_obj.action_description}" if scene_obj.action_description else "",
                "Consistent character design, no text, no subtitles, no watermarks.",
            ]
            return " ".join(p for p in parts if p).strip()

        provider = image_provider_for(pictures_for(db, channel, script), on_wait=report_image_wait)
        # Pictures are always cached (any pipeline): a painted place or a storyboard picture is never paid for twice.
        picture_cache = ArtifactCache(root, enabled=settings.render_cache_enabled)
        if picture_cache.enabled:
            provider = _CachedImages(provider, picture_cache)
        image_provider = provider
        if spec_for_type(resolved_type).needs_image_provider and not getattr(provider, "real", False):
            raise RuntimeError("This format needs pictures: choose Illustrated or OpenAI as the image provider in Settings.")
        references = _cast_references(db, channel.id, parsed)
        from app.modules.image_generation.sprites import SpriteBook, sprite_sets_for

        sprite_sets = sprite_sets_for(db, channel.id, parsed.characters)
        sprites = SpriteBook(sprite_sets) if sprite_sets else None
        # Scene cache key part: a new sprite set (or a redrawn variant) must re-render the scene.
        sprite_key = {cid: {name: file_hash(path) for name, path in sorted(v.items())} for cid, v in sorted(sprite_sets.items())}
        painted_places: dict[str, Path] = {}
        cine_state: dict = {"pictures": 0, "designed": 0, "shots": 0, "picture_seconds": 0.0, "designs": {},
                                 "redraws": 0, "checks": []}

        def check_shot(scene_obj, bg_obj, shot, path: Path, scene_index: int) -> dict | None:
            """Picture check of one cinematic shot: its own characters, place and moment."""
            if vision is None or not path.is_file():
                return None
            from app.modules.video_rendering import cinematic as cine

            expected = pc.expectation(scene_obj, cast, bg_obj)
            wanted = {cast[c].name for c in shot.subjects if c in cast}
            expected["characters"] = [c for c in expected["characters"] if c["name"] in wanted]
            expected["action"] = (cine.shot_moment(scene_obj, shot) or expected["action"])[:240]
            if shot.kind != "detail":
                expected["objects"] = []
            with Image.open(path) as image:
                jpeg = pc.image_jpeg(image.convert("RGB"))
            result = pc.check_frame(vision, jpeg, expected, min_score=settings.vision_qc_min_score)
            if result.cost_usd:
                record_usage(db, channel_id=channel.id, episode_id=episode.id, provider="gemini",
                             operation="picture_check", units=1, estimated_cost_usd=result.cost_usd,
                             detail={"scene": scene_index, "shot": shot.kind})
            return result.as_dict()

        def place_style() -> dict:
            """The template's place style and this video's palette and light, for painted places."""
            from app.modules.templates import director

            spec = (parsed.template or {}).get("spec")
            if not spec:
                return {}
            if "look" not in cine_state:
                # The look pinned by the storyboard, so the render paints (and reuses) the same places.
                cine_state["look"] = parsed.look or director.choose_look(
                    spec, str(episode.script_id), _recent_bibles(db, channel.id, episode.id))
            return director.place_style(parsed.template, cine_state["look"])

        def toon_heads() -> tuple[str, ...] | None:
            from app.modules.templates.director import toon_heads as heads_of

            return heads_of(parsed.template)

        from app.modules.templates.director import flat_places as director_flat

        def toon_style() -> str:
            from app.modules.templates.director import toon_style as style_of

            return style_of(parsed.template)

        def planned_shots(scene_obj, scene_index: int, frames: int) -> list:
            """A scene's shots, each with a short English description of what it shows."""
            from app.modules.video_rendering import cinematic as cine

            shots = cine.plan_scene_shots(scene_obj, frames / FPS, scene_index=scene_index, cast_ids=list(cast),
                                          opening=scene_index == 0)
            if getattr(provider, "name", "") in {"local", "local_first"}:
                cine.one_person_each(parsed.scenes, {scene_index: shots}, cast)
            if "writer" not in cine_state:
                cine_state["writer"] = maybe_llm("shot.moments")  # None when no text model is set up
            cine.english_moments(
                cine_state["writer"], scene_obj, shots, cine.prompt_names(cast),
                on_usage=lambda reply: record_usage(
                    db, channel_id=channel.id, episode_id=episode.id, provider=reply.provider, operation="shot_moments",
                    units=reply.input_tokens + reply.output_tokens,
                    estimated_cost_usd=llm_cost(reply.input_tokens, reply.output_tokens, reply.provider, reply.model),
                    detail={"scene": scene_index, "model": reply.model}),
            )
            return shots

        def design_sheets(shots: list) -> float:
            """A reference picture for each character that has none yet."""
            from app.modules.video_rendering import cinematic as cine

            bible, sheets = cine_state["bible"], cine_state["sheets"]
            size, spent = (config.width, config.height), 0.0
            for cid in [c for shot in shots for c in shot.subjects]:
                if cid in sheets or cid not in cast:
                    continue
                if cid in references:  # a locked series cast member keeps its own reference picture
                    sheets[cid] = references[cid]
                    continue
                _report(db, episode, "scenes", completed=index, total=total, activity="designing")
                sheet = image_dir / f"cast-{cid}.png"
                spent += provider.generate(cine.sheet_prompt(cast[cid], bible), sheet, size,
                                           seed=bible.seed + zlib.crc32(cid.encode()) % 100_000)
                sheets[cid] = sheet
                cine_state["designed"] += 1
                cine_state["designs"][cid] = diversity.picture_signature(sheet)
            return spent

        def shot_request(scene_obj, bg_obj, shot) -> tuple[str, list]:
            """The prompt of one shot, and the reference pictures that go with it."""
            from app.modules.video_rendering import cinematic as cine

            sheets = cine_state["sheets"]
            place = ((bg_obj.description or bg_obj.prompt) if bg_obj else "") or scene_obj.setting_description
            shown = [c for c in shot.subjects if c in sheets][:4]
            prompt = cine.shot_prompt(scene_obj, shot, cine_state["bible"], cine.prompt_names(cast), place,
                                      {cid: cine.look(spec) for cid, spec in cast.items()}, referenced=shown)
            return prompt, [sheets[c] for c in shown]  # the characters only: a place reference makes every
            # shot of the scene the same picture again

        def draw_and_check_all(checker) -> float:
            """With a checker on this Mac: draw every shot, check them together, redraw the bad ones, keep the best.
            In rounds, because the picture model and the checking model do not fit in memory at the same time."""
            from app.modules.video_rendering import cinematic as cine

            size, spent, jobs = (config.width, config.height), 0.0, []
            for n, shots in cine_state["plans"].items():
                scene_n = parsed.scenes[n]
                if resolve_scene_engine(resolved_type, scene_n.engine, scene_n.visual_role) != "image_to_video":
                    continue
                bg_n = next((b for b in parsed.stage_backgrounds if b.id == scene_n.background_id), None)
                spent += design_sheets(shots)
                jobs += [{"scene": n, "shot": k, "plan": shot, "bg": bg_n, "best": None, "redrawn": 0,
                          "path": image_dir / f"scene-{n}-shot-{k}.png"} for k, shot in enumerate(shots)]
            pending = jobs
            for attempt in range(1 + pc.LOCAL_MAX_ROUNDS):
                for job in pending:
                    _report(db, episode, "scenes", completed=index, total=total, activity="illustrating")
                    prompt, refs = shot_request(parsed.scenes[job["scene"]], job["bg"], job["plan"])
                    job["try"] = job["path"] if attempt == 0 else job["path"].with_name(job["path"].stem + "-try.png")
                    drawn = time.monotonic()
                    spent += provider.generate(prompt, job["try"], size, references=refs,
                                               seed=cine_state["bible"].seed + job["scene"] * 101 + job["shot"] + attempt * 7919)
                    cine_state["picture_seconds"] += time.monotonic() - drawn
                names = cine.prompt_names(cast)
                for job in pending:
                    _report(db, episode, "scenes", completed=index, total=total, activity="illustrating")
                    with Image.open(job["try"]) as image:
                        jpeg = pc.image_jpeg(image)
                    bg_n = job["bg"]
                    check = pc.check_shot_locally(
                        checker, jpeg, [{"name": names[c], "look": cine.look(cast[c])} for c in job["plan"].subjects if c in cast],
                        ((bg_n.description or bg_n.prompt) if bg_n else "") or parsed.scenes[job["scene"]].setting_description).as_dict()
                    job["redrawn"] = attempt
                    if attempt and check["score"] <= job["best"]["score"]:
                        job["try"].unlink(missing_ok=True)  # the earlier picture was no worse
                    else:
                        if attempt:
                            job["try"].replace(job["path"])
                        job["best"] = check
                pending = [job for job in pending if not job["best"]["passed"]]
                if not pending:
                    break
                if attempt < pc.LOCAL_MAX_ROUNDS:
                    cine_state["redraws"] += len(pending)
            for job in jobs:
                cine_state["checks"].append({"scene_index": job["scene"], "shot": job["shot"], "kind": job["plan"].kind,
                                             "redrawn": job["redrawn"], **job["best"]})
            cine_state["drawn"] = {(job["scene"], job["shot"]) for job in jobs}
            return spent

        def cinematic_scene(scene_obj, scene_index: int, frames: int, bg_obj, clip_path: Path, start_s: float):
            """Cinematic format: per-video look and characters, a new picture every ~2.5 s. Returns (cost, first picture)."""
            from app.modules.video_rendering import cinematic as cine

            if "bible" not in cine_state:
                cine_state["bible"] = cine.choose_bible(str(episode.script_id), _recent_bibles(db, channel.id, episode.id),
                                                        template_spec=(parsed.template or {}).get("spec"))
                cine_state["sheets"] = {}
            bible = cine_state["bible"]
            spent = 0.0
            size = (config.width, config.height)
            if "plans" not in cine_state:
                # Every scene at once, so a local text model loads once instead of taking turns with the picture model.
                _report(db, episode, "scenes", completed=index, total=total, activity="designing")
                cine_state["plans"] = {n: planned_shots(parsed.scenes[n], n, beat_n.frames) for n, beat_n in enumerate(timeline)}
                checker = pc.local_checker(settings)
                if checker is not None:
                    spent += draw_and_check_all(checker)
            shots = cine_state["plans"].get(scene_index) or planned_shots(scene_obj, scene_index, frames)
            spent += design_sheets(shots)
            pictures = []
            _report(db, episode, "scenes", completed=index, total=total, activity="illustrating")
            for n, shot in enumerate(shots):
                path = image_dir / f"scene-{scene_index}-shot-{n}.png"
                if (scene_index, n) in cine_state.get("drawn", ()) and path.is_file():
                    pictures.append((path, shot))
                    continue
                prompt, refs = shot_request(scene_obj, bg_obj, shot)
                for attempt in range(1 + max(0, settings.vision_qc_max_repaints)):
                    drawn = time.monotonic()
                    spent += provider.generate(prompt, path, size, references=refs,
                                               seed=bible.seed + scene_index * 101 + n + attempt * 7919)
                    cine_state["picture_seconds"] += time.monotonic() - drawn
                    check = check_shot(scene_obj, bg_obj, shot, path, scene_index)
                    if check is None or check["passed"] or cine_state["redraws"] >= settings.cinematic_max_redraws \
                            or attempt >= settings.vision_qc_max_repaints:
                        break
                    cine_state["redraws"] += 1  # a shot that fails its check is drawn again with a new seed
                if check is not None:
                    cine_state["checks"].append({"scene_index": scene_index, "shot": n, "kind": shot.kind,
                                                 "redrawn": attempt, **check})
                pictures.append((path, shot))
            cine_state["pictures"] += len(pictures)
            cine_state["shots"] += len(shots)
            _report(db, episode, "scenes", completed=index, total=total, activity="encoding")
            cine.render_shots(ffmpeg, clip_path, pictures, frames, config, subtitle=scene_obj.narration,
                              title_text=title_display, episode_start_s=start_s, on_screen_text=scene_obj.on_screen_text)
            return spent, pictures[0][0]
        vision = pc.checker(settings)
        hero_used, hero_spent, hero_scenes, hero_failures = 0, 0.0, [], []
        picture_checks: list[dict] = []

        def check_clip(scene_obj, bg_obj, clip_path, frames_n) -> dict | None:
            """Picture check of one scene clip (a frame from its establishing shot)."""
            if vision is None:
                return None
            jpeg = pc.frame_jpeg(ffmpeg, clip_path, frames_n * 0.2 / FPS)
            if not jpeg:
                return None
            result = pc.check_frame(vision, jpeg, pc.expectation(scene_obj, cast, bg_obj),
                                    min_score=settings.vision_qc_min_score)
            if result.cost_usd:
                record_usage(db, channel_id=channel.id, episode_id=episode.id, provider="gemini",
                             operation="picture_check", units=1, estimated_cost_usd=result.cost_usd,
                             detail={"scene": index})
            return result.as_dict()

        first_picture = last_picture = None
        clips = []
        title_display = parsed.hook_banner or parsed.title
        for index, beat in enumerate(timeline):
            clip = work / f"scene-{index}.mp4"
            cost = 0.0
            beat_start_s = beat.start_frame / FPS
            beat_voice = voice_clips[index] if index < len(voice_clips) else None
            # Who speaks when, and which words, in this scene's voice: drives per-speaker lip sync.
            beat_speech = None
            if voice_report and index < len(voice_report.get("beats") or []):
                beat_speech = {
                    "segments": [{"speaker": seg.get("speaker"), "start": seg.get("start"), "end": seg.get("end"),
                                  "emotion": seg.get("emotion") or ""}
                                 for seg in voice_report["beats"][index].get("segments") or []],
                    "words": [{"word": w.get("word"), "start": w.get("start"), "end": w.get("end")}
                              for w in ((beat_words or [])[index] if beat_words and index < len(beat_words) else [])],
                }
            attempts_used = 0
            scene_passed = False
            scene_issues: list[str] = []
            pre_report: dict = {}
            post_report: dict = {}
            engine = "2d_puppet"
            scene_key = None
            scene_picture_check: dict | None = None

            for attempt in range(1, MAX_SCENE_REGEN_ATTEMPTS + 1):
                attempts_used = attempt
                # 1. Pre-render contextual validation against script & narration
                pre_report = validate_scene_spec(parsed, index, resolved_type)
                if not pre_report["passed"]:
                    logger.info(
                        "Scene %d failed pre-render alignment (attempt %d): %s — regenerating scene mapping",
                        index + 1, attempt, "; ".join(pre_report["issues"]),
                    )
                    parsed, bp = repair_scene_for_regeneration(parsed, index, resolved_type)
                    if index < len(story_blueprint):
                        story_blueprint[index] = bp
                    cast = {spec.id: spec for spec in parsed.characters}
                    stage_bg_cache.clear()
                    pre_report = validate_scene_spec(parsed, index, resolved_type)

                scene = as_drawn(index)
                engine = resolve_scene_engine(resolved_type, scene.engine, scene.visual_role)
                bg_id = scene.background_id or (parsed.stage_backgrounds[0].id if parsed.stage_backgrounds else "default")
                bg_spec = next((b for b in parsed.stage_backgrounds if b.id == bg_id), None)

                # 2. Render ONLY this scene via its dedicated engine (procedural clips are reused when nothing changed)
                scene_key = None
                if cache.enabled and engine in PROCEDURAL_ENGINES:
                    scene_key = stable_hash(
                        "scene", engine_code_version(), engine, index, beat.frames, beat_start_s, title_display,
                        config.model_dump(), scene.model_dump(), bg_spec.model_dump() if bg_spec else None,
                        {cid: spec.model_dump() for cid, spec in sorted(cast.items())},
                        file_hash(beat_voice), sprite_key, beat_speech,
                    )
                if scene_key and cache.fetch("scenes", scene_key, ".mp4", clip):
                    scene_cache_hits += 1
                    if engine in {"2d_puppet", "cartoon_2d"} and first_picture is None:
                        if bg_id not in stage_bg_cache:
                            stage_bg_cache[bg_id] = build_stage_background(config.width, config.height, bg_spec)
                        thumb_src = image_dir / "stage-bg.png"
                        stage_bg_cache[bg_id].save(thumb_src, format="PNG")
                        first_picture = thumb_src
                elif engine in {"2d_puppet", "cartoon_2d"}:
                    _report(db, episode, "scenes", completed=index, total=total, activity="encoding")
                    if bg_id not in stage_bg_cache:
                        stage_bg_cache[bg_id] = build_stage_background(config.width, config.height, bg_spec)
                    render_puppet_scene(
                        ffmpeg=ffmpeg,
                        out_path=clip,
                        scene=scene,
                        scene_index=index,
                        frames=beat.frames,
                        config=config,
                        cast=cast,
                        stage_bg=stage_bg_cache[bg_id],
                        bg_spec=bg_spec,
                        voice_path=beat_voice,
                        title_text=title_display,
                        episode_start_s=beat_start_s,
                        cartoon_mode=(engine == "cartoon_2d"),
                        sprites=sprites, toon_heads=toon_heads(), toon_style=toon_style(), speech=beat_speech,
                    )
                    if first_picture is None:
                        thumb_src = image_dir / "stage-bg.png"
                        stage_bg_cache[bg_id].save(thumb_src, format="PNG")
                        first_picture = thumb_src
                elif engine == "storybook":
                    place_id = bg_spec.id if bg_spec else "default"
                    if place_id not in painted_places and director_flat(parsed.template):
                        painted_places[place_id] = painted_background(
                            provider, bg_spec or StageBackground(id="default", theme="park"), image_dir,
                            width=config.width, height=config.height, seed_key=str(channel.id), **place_style(),
                        )
                    if place_id not in painted_places:
                        _report(db, episode, "scenes", completed=index, total=total, activity="illustrating")
                        place_costs: list[float] = []
                        painted_places[place_id] = painted_background(
                            provider, bg_spec or StageBackground(id="default", theme="park"), image_dir,
                            width=config.width, height=config.height, seed_key=str(channel.id),
                            costs=place_costs, **place_style(),
                        )
                        cost += sum(place_costs)
                        record_usage(
                            db, channel_id=channel.id, episode_id=episode.id, provider=provider.name, operation="image",
                            units=1, estimated_cost_usd=sum(place_costs),
                            detail={"scene": index, "pipeline": "storybook", "place": place_id},
                        )
                    painted = painted_places[place_id]
                    key = f"painted:{place_id}"
                    if key not in stage_bg_cache:
                        stage_bg_cache[key] = build_stage_background(config.width, config.height, bg_spec, custom_image=painted)
                    _report(db, episode, "scenes", completed=index, total=total, activity="encoding")
                    render_puppet_scene(
                        ffmpeg=ffmpeg, out_path=clip, scene=scene, scene_index=index, frames=beat.frames, config=config,
                        cast=cast, stage_bg=stage_bg_cache[key], bg_spec=bg_spec, voice_path=beat_voice,
                        title_text=title_display, episode_start_s=beat_start_s, background_image=painted,
                        sprites=sprites, toon_heads=toon_heads(), toon_style=toon_style(), speech=beat_speech,
                    )
                    # Picture check; a failing painted place is repainted with a new seed and the scene drawn again.
                    # A drawn (flat) stage has nothing to repaint: no picture check
                    check = None if director_flat(parsed.template) else check_clip(scene, bg_spec, clip, beat.frames)
                    repaints = 0
                    while (check and not check["passed"] and not check.get("skipped")
                           and repaints < settings.vision_qc_max_repaints):
                        repaints += 1
                        _report(db, episode, "scenes", completed=index, total=total, activity="illustrating")
                        Path(painted).unlink(missing_ok=True)
                        place_costs = []
                        painted = painted_background(
                            provider, bg_spec or StageBackground(id="default", theme="park"), image_dir,
                            width=config.width, height=config.height, seed_key=f"{channel.id}:repaint{repaints}",
                            costs=place_costs, **place_style(),
                        )
                        cost += sum(place_costs)
                        painted_places[place_id] = painted
                        stage_bg_cache[key] = build_stage_background(config.width, config.height, bg_spec, custom_image=painted)
                        record_usage(
                            db, channel_id=channel.id, episode_id=episode.id, provider=provider.name, operation="image",
                            units=1, estimated_cost_usd=sum(place_costs),
                            detail={"scene": index, "pipeline": "storybook", "place": place_id, "repaint": repaints},
                        )
                        render_puppet_scene(
                            ffmpeg=ffmpeg, out_path=clip, scene=scene, scene_index=index, frames=beat.frames,
                            config=config, cast=cast, stage_bg=stage_bg_cache[key], bg_spec=bg_spec,
                            voice_path=beat_voice, title_text=title_display, episode_start_s=beat_start_s,
                            background_image=painted, sprites=sprites, toon_heads=toon_heads(), toon_style=toon_style(), speech=beat_speech,
                        )
                        check = check_clip(scene, bg_spec, clip, beat.frames)
                    if check is not None:
                        check["repaints"] = repaints
                        scene_picture_check = check
                    if first_picture is None:
                        first_picture = painted
                    last_picture = painted
                elif engine == "block_world":
                    from app.modules.video_rendering import block_world
                    from app.modules.video_rendering.block_world import director as block_director

                    _report(db, episode, "scenes", completed=index, total=total, activity="encoding")
                    block_world.render(ffmpeg, block_director.scene_plan(
                        scene, cast=cast, background=bg_spec, frames=beat.frames, fps=FPS, width=config.width, height=config.height,
                        speech=(beat_speech or {}).get("segments") or None, voice=beat_voice,
                        sizes=block_director.sizes_before(parsed.scenes, index), seed=f"{episode.id}:{index}"), None, clip,
                        preset=config.ffmpeg_preset, crf=config.ffmpeg_crf)
                elif engine == "3d_scene":
                    _report(db, episode, "scenes", completed=index, total=total, activity="encoding")
                    render_3d_scene(
                        ffmpeg=ffmpeg,
                        out_path=clip,
                        scene=scene,
                        scene_index=index,
                        frames=beat.frames,
                        config=config,
                        cast=cast,
                        bg_spec=bg_spec,
                        voice_path=beat_voice,
                        title_text=title_display,
                        episode_start_s=beat_start_s,
                    )
                elif engine == "image_to_video" and settings.cinematic_shots and provider.name != "placeholder":
                    image_cost, shot_picture = cinematic_scene(scene, index, beat.frames, bg_spec, clip, beat_start_s)
                    cost += image_cost
                    scene_checks = [c for c in cine_state["checks"] if c["scene_index"] == index]
                    if scene_checks:  # every shot was checked already: the weakest one speaks for the scene
                        scene_picture_check = {k: v for k, v in min(scene_checks, key=lambda c: c.get("score", 0)).items()
                                               if k != "scene_index"}
                    record_usage(
                        db, channel_id=channel.id, episode_id=episode.id, provider=provider.name, operation="image",
                        units=1, estimated_cost_usd=image_cost, detail={"scene": index, "pipeline": "cinematic"},
                    )
                    if first_picture is None:
                        first_picture = shot_picture
                    last_picture = shot_picture
                elif engine == "image_to_video":
                    image_path = image_dir / f"scene-{index}.png"
                    if provider.name == "placeholder":
                        painted = build_stage_background(config.width, config.height, bg_spec)
                        painted.save(image_path, format="PNG")
                    else:
                        _report(db, episode, "scenes", completed=index, total=total, activity="illustrating")
                        locked_prompt = build_locked_image_prompt(scene, bg_spec)
                        image_cost = provider.generate(locked_prompt, image_path, (config.width, config.height),
                                                       references=_scene_references(scene, references))
                        cost += image_cost
                        record_usage(
                            db, channel_id=channel.id, episode_id=episode.id, provider=provider.name,
                            operation="image", units=1, estimated_cost_usd=image_cost, detail={"scene": index, "pipeline": "image_to_video", "attempt": attempt},
                        )
                    if first_picture is None:
                        first_picture = image_path
                    last_picture = image_path
                    _report(db, episode, "scenes", completed=index, total=total, activity="encoding")
                    render_image_to_video_scene(
                        ffmpeg=ffmpeg,
                        out_path=clip,
                        source_image=image_path,
                        scene=scene,
                        scene_index=index,
                        frames=beat.frames,
                        config=config,
                        bg_spec=bg_spec,
                        title_text=title_display,
                        episode_start_s=beat_start_s,
                    )
                elif engine == "motion_graphic":
                    _report(db, episode, "scenes", completed=index, total=total, activity="encoding")
                    render_motion_graphic_scene(
                        ffmpeg=ffmpeg,
                        out_path=clip,
                        scene=scene,
                        frames=beat.frames,
                        config=config,
                        title_text=title_display,
                        episode_start_s=beat_start_s,
                    )
                else:
                    image_path = image_dir / f"scene-{index}.png"
                    if scene.visual_role == "punch_in" and last_picture is not None:
                        punch_in(last_picture, image_path)
                    elif scene.visual_role == "graphic" and last_picture is not None:
                        image_path = last_picture
                    else:
                        _report(db, episode, "scenes", completed=index, total=total, activity="illustrating")
                        locked_prompt = build_locked_image_prompt(scene, bg_spec)
                        image_cost = provider.generate(locked_prompt, image_path, (config.width, config.height),
                                                       references=_scene_references(scene, references))
                        cost += image_cost
                        if first_picture is None:
                            first_picture = image_path
                        last_picture = image_path
                        record_usage(
                            db, channel_id=channel.id, episode_id=episode.id, provider=provider.name,
                            operation="image", units=1, estimated_cost_usd=image_cost, detail={"scene": index, "attempt": attempt},
                        )
                    _report(db, episode, "scenes", completed=index, total=total, activity="encoding")
                    overlay = None
                    if config.show_on_screen_text and scene.on_screen_text.strip():
                        overlay = work / f"caption-{index}.png"
                        render_caption_overlay(scene.on_screen_text, overlay)
                    elif config.show_subtitles and scene.narration.strip():
                        overlay = work / f"caption-{index}.png"
                        render_caption_overlay(scene.narration, overlay)
                    _run(scene_command(ffmpeg, str(image_path), str(clip), beat.frames, scene.motion, str(overlay) if overlay else None))

                # 3. Post-render clip validation (timeline sync, non-blank, real motion for animated engines)
                post_report = validate_rendered_scene_clip(
                    ffmpeg,
                    ffprobe,
                    clip,
                    expected_frames=beat.frames,
                    fps=config.fps,
                    require_motion=(engine != "image_ken_burns"),
                )
                scene_issues = [*pre_report.get("issues", []), *post_report.get("issues", [])]
                scene_passed = bool(pre_report.get("passed")) and bool(post_report.get("passed"))
                if scene_key:
                    if post_report.get("passed"):
                        cache.store("scenes", scene_key, ".mp4", clip)
                    else:
                        cache.discard("scenes", scene_key, ".mp4")
                if scene_passed:
                    break
                logger.warning(
                    "Scene %d failed validation on attempt %d/%d (%s) — regenerating scene",
                    index + 1, attempt, MAX_SCENE_REGEN_ATTEMPTS, "; ".join(scene_issues),
                )
                parsed, bp = repair_scene_for_regeneration(parsed, index, resolved_type)
                if index < len(story_blueprint):
                    story_blueprint[index] = bp
                cast = {spec.id: spec for spec in parsed.characters}
                stage_bg_cache.clear()

            scene = as_drawn(index)
            # Hero shot: real motion for an early, wordless scene, within the per-video budget.
            if (hero_shots.enabled(settings) and hero_used < settings.hero_shots and scene_passed
                    and hero_shots.eligible(scene, index)):
                hero_cost = hero_shots.price(settings, hero_shots.seconds_for(beat.frames, config.fps))
                if hero_spent + hero_cost <= settings.hero_shot_budget_usd:
                    _report(db, episode, "scenes", completed=index, total=total, activity="animating")
                    try:
                        hero = hero_shots.make_hero_clip(
                            settings, ffmpeg, clip, scene, frames=beat.frames, fps=config.fps, width=config.width,
                            height=config.height, work=work, index=index,
                            encoder_args=h264_args(ffmpeg, config.ffmpeg_preset, config.ffmpeg_crf),
                        )
                        hero.replace(clip)
                        hero_used += 1
                        hero_spent += hero_cost
                        cost += hero_cost
                        record_usage(db, channel_id=channel.id, episode_id=episode.id, provider="gemini",
                                     operation="hero_shot", units=hero_shots.seconds_for(beat.frames, config.fps),
                                     estimated_cost_usd=hero_cost, detail={"scene": index, "model": settings.hero_shot_model})
                        hero_scenes.append(index)
                    except Exception as exc:  # the drawn scene stays
                        logger.warning("Hero shot for scene %d failed, keeping the drawn scene: %s", index + 1, exc)
                        hero_failures.append(f"scene {index + 1}: {str(exc)[:160]}")
            if scene_picture_check is None and engine != "storybook":
                bg_now = next((b for b in parsed.stage_backgrounds if b.id == scene.background_id), None)
                scene_picture_check = check_clip(scene, bg_now, clip, beat.frames)
            if scene_picture_check is not None:
                picture_checks.append({"scene_index": index, "engine": engine, **scene_picture_check})
            if config.audio_mode != "narration_only":
                if engine == "block_world":
                    from app.modules.video_rendering.block_world.director import sounds

                    scene.sfx.extend(SfxEvent(cue=cue, at_pct=at, volume=loud) for cue, at, loud in sounds(scene))
                for ev in scene.sfx:
                    delay_ms = int(((beat.start_frame + ev.at_pct * beat.frames) / FPS) * 1000)
                    sfx_path = (pick_sfx_variant(root, ev.cue, f"{episode.id}:{index}:{ev.at_pct}") if enhanced else None) or resolve_sfx_path(root, ev.cue)
                    sfx_tracks.append((str(sfx_path), delay_ms, ev.volume))

            if engine in {"image_to_video", "image_based"}:
                img_asset_path = image_dir / f"scene-{index}.png"
                if img_asset_path.is_file():
                    assets.append(Asset(
                        episode_id=episode.id, kind="image", path=str(img_asset_path),
                        estimated_cost_usd=cost, details={"scene": index, "engine": engine},
                    ))

            scene_alignment_reports.append(
                {
                    "scene_index": index,
                    "engine": engine,
                    "passed": scene_passed,
                    "score": pre_report.get("score", 0.0),
                    "attempts": attempts_used,
                    "checks": pre_report.get("checks", {}),
                    "entities_expected": pre_report.get("entities_expected", []),
                    "entities_present": pre_report.get("entities_present", []),
                    "entity_coverage": pre_report.get("entity_coverage", 1.0),
                    "script_score": script_mapping[index].get("score") if index < len(script_mapping) else None,
                    "script_issues": script_mapping[index].get("issues", []) if index < len(script_mapping) else [],
                    "clip_validation": post_report,
                    "picture_check": scene_picture_check,
                    "issues": scene_issues,
                }
            )
            scene_render_rows.append(
                SceneRender(
                    episode_id=episode.id,
                    scene_index=index,
                    engine=engine,
                    status="completed" if scene_passed else "qc_failed",
                    clip_path=str(clip),
                    cost_usd=cost,
                    qc_passed=scene_passed,
                    qc_notes="; ".join(scene_issues) if scene_issues else f"Aligned (score {pre_report.get('score', 100.0)}, motion {post_report.get('motion_delta', 0.0)})",
                    attempts=attempts_used,
                    input_hash=scene_key,
                )
            )
            clips.append(clip.name)

        consistency_report = validate_character_consistency(parsed, resolved_type)

        _report(db, episode, "assembly")
        manifest.write_text("".join(f"file {name}\n" for name in clips), encoding="utf-8")
        picture = work / "picture.mp4"
        _run(concat_command(ffmpeg, str(manifest), str(picture)))
        if burn_font:
            _report(db, episode, "assembly", activity="captions")
            callouts = []
            if (((parsed.template or {}).get("spec") or {}).get("text") or {}).get("callouts"):
                for scene, beat in zip(parsed.scenes, timeline):
                    start = beat.start_frame / FPS
                    callouts.append((start + 0.35, start + beat.frames / FPS - 0.1, scene.on_screen_text or ""))
            picture = _burn_word_captions(ffmpeg, work, picture, beat_words, timeline, config, burn_font,
                                          caption_mode, caption_position, callouts)
        bed = _music_bed(settings)
        music_choice = "default_bed" if bed else "none"
        if enhanced:
            if (parsed.music_mood or "").strip().lower() == "none" or config.audio_mode == "narration_only":
                bed, music_choice = None, "off"
            else:
                bed, music_choice = _episode_music(root, ffmpeg, settings, parsed, episode, bed, timeline_frames / FPS)
        elif bed is None and (parsed.music_mood or "").strip().lower() != "none":
            # Classic pipeline without a fixed bed: this episode's own track, else the mood library.
            bed, music_choice = _episode_music(root, ffmpeg, settings, parsed, episode, None, timeline_frames / FPS)
        _run(audio_command(ffmpeg, str(picture), str(audio), str(video), str(bed) if bed else None, timeline_frames, sfx_tracks=sfx_tracks))
        from app.modules.video_rendering.thumbnail import cover_path, drawn_thumbnail, make_cover, make_thumbnail

        def wide_place(scene_obj, width: int, height: int) -> Path | None:
            """The scene's place for the wide thumbnail: a drawn stage is drawn again at that shape."""
            place = next((b for b in parsed.stage_backgrounds if b.id == scene_obj.background_id), None) or (
                parsed.stage_backgrounds[0] if parsed.stage_backgrounds else StageBackground(id="default", theme="park"))
            if director_flat(parsed.template):
                return painted_background(None, place, work, width=width, height=height, seed_key=str(channel.id), **place_style())
            kept = image_dir / f"place-{place.id}.png"  # painted for an earlier render of this episode
            return painted_places.get(place.id) or (kept if kept.is_file() else None)

        font = getattr(settings, "caption_font", "") or ""
        # The wide one for the portal and long videos, and the tall cover that YouTube shows for a Short.
        shown = parsed.model_copy(update={"scenes": [as_drawn(position) for position in range(total)]})
        for tall, path, make in ((False, thumbnail, make_thumbnail), (True, cover_path(thumbnail), make_cover)):
            if tall and config.width >= config.height:
                continue
            try:
                drawn = drawn_thumbnail(ffmpeg, path, shown, config,
                                        lambda scene_obj: resolve_scene_engine(resolved_type, scene_obj.engine, scene_obj.visual_role),
                                        wide_place, sprites=sprites, toon_heads=toon_heads(), toon_style=toon_style(), font=font, tall=tall)
            except Exception:  # the video is finished: a thumbnail is never a reason to lose it
                logger.exception("Drawing the thumbnail of episode %s failed", episode.id)
                drawn = False
            if not drawn:
                make(ffmpeg, path, parsed.title, first_picture, font)
        _report(db, episode, "quality")
        probe = probe_media(ffprobe, ffmpeg, video)
    except RenderSuperseded:
        raise
    except Exception as exc:
        _fail(db, episode, f"Render failed: {exc}")
        return

    recent = list(db.scalars(
        select(Script.narration).where(
            Script.channel_id == channel.id,
            Script.status == "approved",
            Script.id != script.id,
        )
    ))
    texts = [parsed.title, parsed.narration, parsed.description, parsed.hook or "", parsed.hook_banner or "", " ".join(parsed.tags or [])]
    for scene in parsed.scenes:
        texts.extend([scene.visual_prompt, scene.on_screen_text])
    _image_quota_alert(db, channel, image_provider)
    report = evaluate_qc(
        probe,
        captions,
        parsed.narration,
        recent,
        texts,
        timeline_seconds=timeline_seconds,
        expected_width=config.width,
        expected_height=config.height,
        min_duration=float(config.duration_min_s),
        max_duration=float(config.duration_max_s),
        extra_terms=channel.blocked_terms or [],
        made_for_kids=bool(channel.made_for_kids),
    )
    report["pipeline"] = pipeline_spec
    report["character_consistency"] = consistency_report
    report["story_blueprint"] = story_blueprint
    report["scene_alignment"] = {
        "passed": all(r["passed"] for r in scene_alignment_reports),
        "average_score": round(
            sum(r["score"] for r in scene_alignment_reports) / max(1, len(scene_alignment_reports)), 1
        ),
        "regenerated_scenes": sum(1 for r in scene_alignment_reports if r["attempts"] > 1),
        "script_average_score": round(
            sum(float(r.get("script_score") or 0.0) for r in scene_alignment_reports) / max(1, len(scene_alignment_reports)), 1
        ),
        "story_entities": [e.model_dump() for e in parsed.story_entities],
        "scenes": scene_alignment_reports,
    }
    for r in scene_alignment_reports:
        if not r["passed"]:
            report["failures"].append(
                f"Scene {r['scene_index'] + 1} failed alignment QC after {r['attempts']} attempt(s): {'; '.join(r['issues'])}"
            )
    from app.modules.video_rendering.audio_licences import audio_report

    if hero_scenes or hero_failures:
        report["hero_shots"] = {"scenes": [i + 1 for i in hero_scenes], "cost_usd": round(hero_spent, 4),
                                "failed": hero_failures}

    report["audio_licences"] = audio_report(root, [bed] + [track[0] for track in sfx_tracks])
    if report["audio_licences"]["unlicensed"]:
        report.setdefault("warnings", []).append(
            "No licence recorded for: " + ", ".join(report["audio_licences"]["unlicensed"][:5])
            + f" (add them to {root / 'audio-licenses.json'})"
        )
    if picture_checks:
        report["picture_checks"] = picture_checks
        report["picture_check_summary"] = pc.summarise(picture_checks)
        for item in picture_checks:
            if item.get("franchise_lookalike"):
                report["failures"].append(f"Scene {item['scene_index'] + 1}: a character looks like someone else's character.")
            elif not item.get("passed") and not item.get("skipped"):
                report.setdefault("warnings", []).append(
                    f"Scene {item['scene_index'] + 1} picture check {item.get('score')}/100: "
                    + ("; ".join(item.get("problems") or []) or "doesn't match the script well")
                    + (f" (missing: {', '.join(item['missing'])})" if item.get("missing") else "")
                )
    used = voices_used + list((voice_report or {}).get("voices") or [])
    fallback = [name for name in used if str(name).startswith(FALLBACK_PREFIX) or str(name).endswith("(fallback)")]
    if fallback:
        report.setdefault("warnings", []).append(
            f"The online narrator was down for {len(fallback)} line(s); the offline voice was used instead. "
            "Listen before publishing: the narrator may change mid-video."
        )
    if cine_state.get("bible") is None and "look" in cine_state:
        report["visual_bible"] = {key: value for key, value in cine_state["look"].items() if key != "style_text"}
    if cine_state.get("bible") is not None:
        report["visual_bible"] = cine_state["bible"].as_dict()
        report["cinematic"] = {"shots": cine_state["shots"], "pictures": cine_state["pictures"],
                               "characters_designed": cine_state["designed"], "picture_source": getattr(image_provider, "last_source", ""),
                               "picture_minutes": round(cine_state["picture_seconds"] / 60, 1),
                               "designs": cine_state["designs"], "redrawn": cine_state["redraws"],
                               "shot_checks": pc.summarise(cine_state["checks"]) if cine_state["checks"] else None}
        if cine_state["checks"]:
            report["shot_checks"] = cine_state["checks"]
    report["music"] = {"mood": episode_mood(parsed), "choice": music_choice, "track": bed.name if bed else None}

    narrator = next((name for name in used if name), "")
    if enhanced and voice_report:
        narrator = str((voice_report.get("cast") or {}).get("narrator") or narrator)
    report["fingerprint"] = diversity.fingerprint(report, parsed, narrator=str(narrator).replace(FALLBACK_PREFIX, ""),
                                                  series=_series_key(db, episode))
    repeated = diversity.repeats(report["fingerprint"], _recent_fingerprints(db, channel.id, episode.id))
    if repeated:
        report["diversity_repeats"] = repeated
        report.setdefault("warnings", []).append("Repeats a recent video: " + "; ".join(repeated))
    report["passed"] = not report["failures"]
    if enhanced:
        report["voice"] = voice_report
        report["cache"] = {"scene_clips_reused": scene_cache_hits, "voice_lines_reused": (voice_report or {}).get("cache_hits", 0)}
    report["overlays"] = {
        "show_subtitles": config.show_subtitles or bool(burn_font),
        "captions": caption_mode if burn_font else ("strip" if config.show_subtitles else "none"),
        "show_title": config.show_title,
        "show_on_screen_text": config.show_on_screen_text,
    }

    stem = str(episode.id)
    audio_path = root / "audio" / f"{stem}.wav"
    video_path = root / "rendered" / f"{stem}.mp4"
    caption_path = root / "scripts" / f"{stem}.srt"
    thumbnail_path = root / "thumbnails" / f"{stem}.jpg"
    staged_captions = work / "captions.srt"
    staged_captions.write_text(captions, encoding="utf-8")
    _update_render(
        db, episode,
        video_path=str(video_path), audio_path=str(audio_path),
        caption_path=str(caption_path), thumbnail_path=str(thumbnail_path),
        duration_seconds=probe.duration, qc_report=report,
        state="qc_passed" if report["passed"] else "qc_failed",
        error=None if report["passed"] else "; ".join(report["failures"]),
        render_progress=render_progress("ready" if report["passed"] else "quality"),
    )
    for staged, destination in (
        (audio, audio_path), (video, video_path), (staged_captions, caption_path), (thumbnail, thumbnail_path)
    ):
        staged.replace(destination)
    from app.modules.video_rendering.thumbnail import cover_path

    if cover_path(thumbnail).is_file():
        cover_path(thumbnail).replace(cover_path(thumbnail_path))
    else:
        cover_path(thumbnail_path).unlink(missing_ok=True)  # of an earlier render of this episode

    db.execute(delete(Asset).where(Asset.episode_id == episode.id))
    db.execute(delete(SceneRender).where(SceneRender.episode_id == episode.id))
    for kind, path in (("video", video_path), ("thumbnail", thumbnail_path), ("captions", caption_path)):
        assets.append(Asset(episode_id=episode.id, kind=kind, path=str(path)))
    assets.append(Asset(episode_id=episode.id, kind="audio", path=str(audio_path), estimated_cost_usd=voice_cost))
    db.add_all(assets)
    db.add_all(scene_render_rows)
    db.commit()
    db.refresh(episode)
    publish_event(
        build_event(
            EventType.RENDER_COMPLETED if report["passed"] else EventType.RENDER_FAILED,
            channel_id=episode.channel_id,
            entity_type="episode",
            entity_id=episode.id,
            payload=episode_out(episode, script.title if script else None),
        )
    )
    if report["passed"]:
        # Autopilot release: publish now if allowed, otherwise record why the video waits in the Inbox.
        try:
            from app.modules.autopilot.release import after_render

            after_render(db, episode.id)
        except Exception:
            logger.exception("Release step failed for episode %s; it stays in the Inbox", episode.id)
            db.rollback()


PROCEDURAL_ENGINES = {"2d_puppet", "cartoon_2d", "3d_scene", "motion_graphic"}


class _CachedImages:
    """Reuses a generated picture when the same provider gets the same prompt and size again."""

    def __init__(self, provider, cache: ArtifactCache):
        self._provider = provider
        self._cache = cache
        self.name = provider.name

    def __getattr__(self, item):
        return getattr(self._provider, item)

    def generate(self, prompt: str, out_path: Path, size: tuple[int, int] = (1080, 1920), references=None, seed=None) -> float:
        if self.name == "placeholder":
            return self._provider.generate(prompt, out_path, size)
        refs = [Path(r) for r in references or [] if Path(r).is_file()] if getattr(self._provider, "supports_references", False) else []
        key = stable_hash("image", self.name, getattr(self._provider, "model", ""), prompt, list(size), seed,
                          [file_hash(r) for r in refs])
        if self._cache.fetch("images", key, ".png", out_path):
            return 0.0
        cost = self._provider.generate(prompt, out_path, size, references=refs, seed=seed)
        self._cache.store("images", key, ".png", out_path)
        return cost


MAX_FIT_RATE_PCT = 15  # never speed narration up more than this to fit the Shorts limit


def _fit_rate_pct(planned: list[float], durations: list[float], max_seconds: float) -> int:
    """How much faster (percent) speech must be to fit `max_seconds`; 0 if it fits or cannot fit clearly."""

    seconds = sum(beat.frames for beat in build_timeline(planned, durations)) / FPS
    if seconds <= max_seconds:
        return 0
    # Only beats where speech (not the planned length) sets the duration get shorter when spoken faster.
    speech_bound = sum(d for d, p in zip(durations, planned) if d + BEAT_PAUSE >= p)
    excess = seconds - max_seconds + 0.3
    if speech_bound <= excess:
        return 0
    needed = ceil((speech_bound / (speech_bound - excess) - 1) * 100) + 1
    return needed if needed <= MAX_FIT_RATE_PCT else 0


def refresh_cast_voice_locks(db, channel_id, parsed) -> None:
    """Use the cast's current voice locks, not the copy saved in the script when it was drafted."""

    from app.models import Character

    for spec in parsed.characters:
        if not spec.cast_id:
            continue
        try:
            character = db.get(Character, uuid.UUID(spec.cast_id))
        except ValueError:
            continue
        if character is not None and character.channel_id == channel_id:
            spec.voice_locks = dict(character.voice_locks or {})


def remember_cast_voices(db, channel_id, parsed, voice_cast: dict, *, provider: str, language: str) -> list[str]:
    """Lock the voice each cast member spoke with, the first time they speak with this provider.

    From then on the character sounds the same in every episode (casting reads the lock first).
    Returns the names of the cast members that got a new lock."""

    from app.models import Character
    from app.modules.voice_generation.casting import lock_key, new_voice_locks

    fresh = new_voice_locks(parsed.characters, voice_cast, provider=provider, language=language)
    named = []
    for cast_id, lock in fresh.items():
        try:
            character = db.get(Character, uuid.UUID(cast_id))
        except ValueError:
            continue
        if character is None or character.channel_id != channel_id or not character.is_cast:
            continue
        locks = dict(character.voice_locks or {})
        if locks.get(lock_key(provider, language)):
            continue  # set meanwhile (another render, or the owner)
        locks[lock_key(provider, language)] = {**lock, "locked_at": iso(utcnow()), "source": "first_render"}
        character.voice_locks = locks
        named.append(character.name)
    if named:
        db.commit()
    return named


def _enhanced_narration(db, episode, channel, parsed, work: Path, cache: ArtifactCache, settings, voice_choice: str, language: str,
                        *, max_seconds: float = 60.0):
    """Multi-voice, emotion-directed narration. Speeds delivery up (within clarity limits) if the Short runs long."""
    ffmpeg, ffprobe = settings.resolved_ffmpeg, settings.resolved_ffprobe
    provider = resolve_provider(voice_choice, language, settings)
    refresh_cast_voice_locks(db, channel.id, parsed)
    total = len(parsed.scenes)
    planned = [scene.duration_seconds for scene in parsed.scenes]
    extra_rate = 0
    for attempt in range(2):
        voice_cast: dict = {}
        plans = plan_episode_voice(parsed, provider=provider, language=language, settings=settings,
                                   extra_rate_pct=extra_rate, cast_out=voice_cast)
        clips: list[str] = []
        durations: list[float] = []
        beat_words: list[list[dict]] = []
        beats: list[dict] = []
        cost = 0.0
        hits = 0
        engines: set[str] = set()
        for plan in plans:
            out = work / f"voice-{plan.index}.wav"
            result = render_beat_voice(plan, out, work=work, cache=cache, ffmpeg=ffmpeg, ffprobe=ffprobe)
            duration = probe_duration(ffprobe, out)
            if duration <= 0:
                raise RuntimeError(f"Beat {plan.index + 1} did not produce playable narration")
            cost += result.cost
            hits += result.cache_hits
            record_usage(
                db, channel_id=channel.id, episode_id=episode.id, provider=provider,
                operation="voice", units=len(plan.lines), estimated_cost_usd=result.cost,
                detail={"beat": plan.index + 1, "lines": len(plan.lines), "cached": result.cache_hits, "attempt": attempt + 1},
            )
            alignment = align(str(out), result.segments, language, settings)
            engines.add(alignment.engine)
            clips.append(str(out))
            durations.append(duration)
            beat_words.append(alignment.words)
            beats.append({
                "beat": plan.index + 1,
                "source": plan.source,
                "segments": result.segments,
                "prosody": [vars(line.prosody) for line in plan.lines],
                "transcript": alignment.transcript,
            })
            _report(db, episode, "narration", completed=plan.index + 1, total=total)
        timeline = build_timeline(planned, durations)
        seconds = sum(beat.frames for beat in timeline) / FPS
        if seconds <= max_seconds or attempt == 1:
            break
        needed = _fit_rate_pct(planned, durations, max_seconds)
        if not needed:
            break  # cannot fit within clear speech: report the overrun instead
        extra_rate = needed
    locked = remember_cast_voices(db, channel.id, parsed, voice_cast, provider=provider, language=language)
    report = {
        "pipeline": "v2",
        "provider": provider,
        "voices_locked": locked,
        "speakers": sorted({seg["speaker"] for beat in beats for seg in beat["segments"]}),
        "voices": sorted({seg["voice"] for beat in beats for seg in beat["segments"]}),
        "fit_rate_boost_pct": extra_rate,
        "alignment": sorted(engines),
        "cache_hits": hits,
        "beats": beats,
    }
    return clips, durations, cost, report, beat_words


def _series_key(db, episode) -> str:
    """The real series this episode belongs to (its topic's series), or "" for a one-off video."""

    topic = db.get(TopicIdea, episode.topic_id) if episode.topic_id else None
    return str(topic.series_id) if topic is not None and topic.series_id else ""


def _recent_narrators(db, channel_id, episode_id, limit: int = 4) -> list[str]:
    """Narrator voices of this channel's latest videos, newest first."""

    rows = db.scalars(select(Episode).where(Episode.channel_id == channel_id, Episode.id != episode_id)
                      .order_by(Episode.updated_at.desc()).limit(20)).all()
    names = [((row.qc_report or {}).get("fingerprint") or {}).get("narrator") for row in rows]
    return [name for name in names if name][:limit]


def _recent_fingerprints(db, channel_id, episode_id, limit: int = 5) -> list[dict]:
    rows = db.scalars(select(Episode).where(Episode.channel_id == channel_id, Episode.id != episode_id)
                      .order_by(Episode.updated_at.desc()).limit(30)).all()
    prints = [(row.qc_report or {}).get("fingerprint") for row in rows]
    return [item for item in prints if isinstance(item, dict)][:limit]


def _recent_bibles(db, channel_id, episode_id, limit: int = 8) -> list[dict]:
    """The looks of this channel's latest cinematic videos, newest first (so a new video can differ)."""

    rows = db.scalars(select(Episode).where(Episode.channel_id == channel_id, Episode.id != episode_id)
                      .order_by(Episode.updated_at.desc()).limit(40)).all()
    looks = [(row.qc_report or {}).get("visual_bible") for row in rows]
    return [look for look in looks if isinstance(look, dict)][:limit]


def _episode_music(root: Path, ffmpeg: str, settings, parsed, episode, fallback: Path | None, seconds: float):
    """(track, how it was chosen): a fixed bed wins; then a track generated for this episode; then the library."""

    mood = episode_mood(parsed)
    if fallback is None and settings.music_per_episode:
        try:
            from app.modules.video_rendering.music_gen import episode_track

            return episode_track(root, ffmpeg, mood, str(episode.script_id), seconds + 2.0), f"episode:{mood or 'upbeat'}"
        except Exception:
            logger.warning("Episode music could not be made; using the library", exc_info=True)
    return pick_music(root, mood, str(episode.script_id), fallback)


def _music_bed(settings) -> Path | None:
    if settings.music_bed_path and Path(settings.music_bed_path).is_file():
        return Path(settings.music_bed_path)
    default = settings.storage_path / "music" / "bed.mp3"
    if default.is_file():
        return default
    return None


def _burn_word_captions(ffmpeg: str, work: Path, picture: Path, beat_words, timeline, config, fonts: dict[str, str],
                        mode: str, position: str, callouts: list | None = None) -> Path:
    """The assembled picture with the template's word captions and callouts drawn in."""
    from app.modules.video_rendering import word_captions

    plan = word_captions.plan_captions(beat_words, timeline, width=config.width, height=config.height, mode=mode,
                                       position=position, callouts=callouts)
    return word_captions.burn(ffmpeg, work, picture, plan, fonts, config.width, config.height,
                              h264_args(ffmpeg, config.ffmpeg_preset, config.ffmpeg_crf))


def _run(command: list[str]) -> None:
    completed = subprocess.run(command, capture_output=True, text=True, timeout=180, check=False)
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "ffmpeg failed")[-800:]
        raise RuntimeError(detail)


def _fail(db, episode: Episode, message: str, *, started_at: datetime | None = None) -> None:
    _update_render(
        db, episode, started_at=started_at, state="qc_failed", error=message,
        qc_report={"passed": False, "failures": [message]},
    )
    db.commit()
    db.refresh(episode)
    publish_event(
        build_event(
            EventType.RENDER_FAILED,
            channel_id=episode.channel_id,
            entity_type="episode",
            entity_id=episode.id,
            payload=episode_out(episode, _episode_title(db, episode)),
        )
    )


def approve_for_upload(db, episode_id: uuid.UUID) -> Episode:
    channel = current_channel(db)
    episode = db.get(Episode, episode_id, with_for_update=True, populate_existing=True)
    if episode is None or episode.channel_id != channel.id:
        raise AppError("Episode not found", 404)
    if episode.state != "qc_passed":
        raise AppError("Quality checks must pass before upload approval", 409)
    episode.state = "approved_for_upload"
    db.commit()
    db.refresh(episode)
    publish_event(
        build_event(
            EventType.EPISODE_STATE_CHANGED,
            channel_id=episode.channel_id,
            entity_type="episode",
            entity_id=episode.id,
            payload=episode_out(episode, _episode_title(db, episode)),
        )
    )
    return episode


def spec_for_type(video_type: str | None):
    from app.modules.video_types.registry import spec_for

    return spec_for(video_type)


def _cast_references(db, channel_id, parsed: ScriptPayload) -> dict[str, Path]:
    """{script character id: reference picture} for cast members that have one."""

    from app.models import Character

    names = {spec.name.strip().lower(): spec.id for spec in parsed.characters if spec.locked}
    if not names:
        return {}
    found = {}
    for row in db.scalars(select(Character).where(Character.channel_id == channel_id, Character.is_cast.is_(True))).all():
        char_id = names.get(row.name.strip().lower())
        if char_id and row.reference_sheet_path and Path(row.reference_sheet_path).is_file():
            found[char_id] = Path(row.reference_sheet_path)
    return found


def _scene_references(scene, references: dict[str, Path]) -> list[Path]:
    return [references[a.character_id] for a in scene.actors if a.character_id in references][:4]


def _image_quota_alert(db, channel, provider) -> None:
    """Tell the owner once when their Gemini key can't make pictures and the free illustrator is used instead."""

    if provider is None or not getattr(provider, "api_key", "") or getattr(provider, "last_source", "") != "pollinations":
        return
    from app.modules.ops.alerts import IMAGE_QUOTA, safe_raise_alert

    safe_raise_alert(
        db, kind=IMAGE_QUOTA, channel_id=channel.id, severity="warning",
        message=("Your Gemini key has no image quota, so pictures come from the free illustrator. It works, but it can't "
                 "use your characters' reference pictures and it can be slow. Enable billing for Gemini images, or add an "
                 "OpenAI key, for painted scenes that keep your cast identical."),
    )
