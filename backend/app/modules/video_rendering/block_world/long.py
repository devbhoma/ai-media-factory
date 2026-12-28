"""A long block-world video: one story in chapters, each in its own place, written by hand as a story sheet (stories/*.yaml).

Every chapter is an ordinary block-world script (the same rules, voices and drawing as a Short, but wide), made on its
own and joined at the end. The finished chapters are written into the script, so the portal shows what is said.
"""

from __future__ import annotations

import logging
import wave
from pathlib import Path
from types import SimpleNamespace

import yaml
from sqlalchemy import delete, select

from app.core.errors import AppError
from app.core.tenant import ai_settings
from app.models import Asset, Character, Episode, SceneRender, Script, Series, TopicIdea
from app.modules.video_rendering.captions import FPS, build_timeline, build_word_srt
from app.modules.video_rendering.progress import render_progress
from app.schemas.script import ScriptPayload, SfxEvent

logger = logging.getLogger(__name__)
SHOW = "ब्लॉक वर्ल्ड स्क्वाड"
STORIES = Path(__file__).parent / "stories"
WIDTH, HEIGHT = 1920, 1080
CTA = "अगली कहानी के लिए सब्सक्राइब करें!"
CONFIG = {"video_type": "block_world", "aspect_ratio": "16:9", "width": WIDTH, "height": HEIGHT, "fps": FPS, "audio_mode": "narration_and_sfx",
          "show_subtitles": True, "show_title": False, "show_on_screen_text": False, "caption_style": "none", "duration_min_s": 60, "duration_max_s": 600}
CHAPTER_SECONDS = 75.0  # the longest a chapter may run
TITLE_SECONDS = (0.15, 2.1)  # when the chapter's name is on the picture
MOON_SECONDS = 1.7  # how long a half-moon chapter looks at the sky first
CAPTION_MODE, CAPTION_PLACE = "word_pop", "bottom"


class StoryError(ValueError):
    pass


def names() -> list[str]:
    return sorted(path.stem for path in STORIES.glob("*.yaml"))


def load(name: str) -> dict:
    if name not in names():
        raise StoryError(f"There is no story {name}. There are: {', '.join(names())}")
    sheet = yaml.safe_load((STORIES / f"{name}.yaml").read_text(encoding="utf-8"))
    for key in ("title", "description", "tags", "people", "chapters"):
        if not sheet.get(key):
            raise StoryError(f"{name}: {key} is missing")
    return sheet


def _scene(raw: dict, people: set[str], where: str) -> dict:
    """One scene of the sheet as a script scene. A name that is not in the story is an error, never a silent guess."""

    def known(who: str) -> str:
        if who and who not in people:
            raise StoryError(f"{where}: {who} is not in this story")
        return who

    actors = []
    for number, text in enumerate(raw["do"]):
        who, pose, expression, *extra = text.split()
        moves = dict(item.split("=") for item in extra)
        x = 0.5 if len(raw["do"]) == 1 else 0.12 + 0.76 * number / (len(raw["do"]) - 1)
        actors.append({"character_id": known(who), "x": round(x, 2), "y": 0.72, "pose": pose, "expression": expression,
                       "entrance": moves.get("in", ""), "exit": moves.get("out", "")})
    here = {actor["character_id"] for actor in actors}
    lines = [{"speaker": known(who), "emotion": feeling, "text": text, "intensity": 0.8, "pace": pace[0] if pace else ""}
             for who, feeling, text, *pace in raw["say"]]
    if missing := {line["speaker"] for line in lines} - here:
        raise StoryError(f"{where}: {', '.join(sorted(missing))} speaks but is not in the picture")
    said = " ".join(line["text"] for line in lines)
    return {"narration": said, "lines": lines, "duration_seconds": raw.get("seconds", 3.5), "background_id": "place", "visual_prompt": said,
            "action_description": said[:320], "dialogue_speaker": lines[0]["speaker"], "camera_angle": "wide", "actors": actors,
            "effects": [{"kind": kind, "who": known(who), "at_pct": at} for kind, who, at in raw.get("fx", [])],
            "props": [{"kind": kind, "attach_to": known(who) or None, "action": action, "color": colour, "trigger_at_pct": 0.25, "from_x": 0.5, "to_x": 0.5}
                      for kind, who, action, colour in raw.get("props", [])],
            "sfx": [{"cue": cue, "at_pct": at, "volume": loud} for cue, at, loud in raw.get("sfx", [])]}


def chapters_of(sheet: dict, cast: dict[str, dict], *, audience: str, template: dict | None = None) -> list[dict]:
    """[{title, payload}]: every chapter as a checked script. `cast` gives the character (as in a script) for each short name."""

    out = []
    for number, chapter in enumerate(sheet["chapters"], 1):
        scenes = [_scene(raw, set(cast), f"Chapter {number}, scene {n}") for n, raw in enumerate(chapter["scenes"], 1)]
        used = dict.fromkeys(actor["character_id"] for scene in scenes for actor in scene["actors"])
        payload = ScriptPayload.model_validate({
            "topic": chapter["title"], "audience": audience, "language": "hi", "format": "short", "video_type": "block_world", "render_config": CONFIG,
            "template": template, "music_mood": chapter.get("mood", "playful"), "duration_target_seconds": 45, "scenes": scenes,
            "characters": [{**cast[who], "id": who} for who in used],
            "stage_backgrounds": [{"id": "place", "theme": "village", "place": chapter["place"], "description": chapter["title"]}],
            "voice": {"tone": "energetic", "speed": "normal", "emotion": "excited"}, "cta": CTA, "title": f"{chapter['title']} | {SHOW}"[:100],
            "description": sheet["description"], "tags": sheet["tags"], "thumbnail_concept": chapter["title"].ljust(8, "."), "series": "stories", "generator": "story_sheet"})
        # The castle's door: the scene and the moment (0..1) it falls; in later scenes it lies there already.
        doors = [{"scene": n, "at": raw["door"]} for n, raw in enumerate(chapter["scenes"]) if "door" in raw]
        out.append({"title": chapter["title"], "door": doors[0] if doors else None, "half_moon": bool(chapter.get("half_moon")), "payload": payload.model_dump(mode="json")})
    return out


def payload_of(name: str, sheet: dict, chapters: list[dict], audience: str) -> dict:
    """What the script row holds: the whole story for the portal, and every chapter as its own script."""

    said = [" ".join(scene["narration"] for scene in one["payload"]["scenes"]) for one in chapters]
    people = {c["cast_id"] or c["id"]: c for one in chapters for c in one["payload"]["characters"]}
    return {"story_sheet": name, "chapters": chapters, "cover": sheet.get("cover") or {"chapter": 1, "scene": 1}, "topic": sheet["title"], "audience": audience,
            "language": "hi", "format": "long", "video_type": "block_world", "render_config": CONFIG, "title": f"{sheet['title']} | {SHOW}"[:100],
            "description": sheet["description"].strip(), "hook": chapters[0]["payload"]["scenes"][0]["narration"], "narration": " ".join(said),
            "ending": chapters[-1]["payload"]["scenes"][-1]["narration"], "cta": CTA, "tags": sheet["tags"], "thumbnail_concept": sheet["title"],
            "fact_claims": [], "series": "stories", "generator": "story_sheet", "characters": list(people.values()), "stage_backgrounds": [],
            "scenes": [{"narration": text, "duration_seconds": sum(s["duration_seconds"] for s in one["payload"]["scenes"]), "visual_prompt": one["title"],
                        "action": one["title"]} for one, text in zip(chapters, said)]}


def add_story(db, channel, show: Series, name: str) -> Episode:
    """The rows of a long video. The same story added again gets its new words and keeps its episode."""

    from app.modules.series.service import cast_spec

    try:
        sheet = load(name)
        found = {c.name: c for c in db.scalars(select(Character).where(Character.channel_id == channel.id, Character.is_cast.is_(True)))}
        if missing := [real for real in sheet["people"].values() if real not in found]:
            raise StoryError(f"Not in the cast: {', '.join(missing)}")
        cast = {short: cast_spec(found[real]).model_dump(mode="json") for short, real in sheet["people"].items()}
        audience = show.audience or "पूरा परिवार"
        payload = payload_of(name, sheet, chapters_of(sheet, cast, audience=audience), audience)
    except StoryError as exc:
        raise AppError(str(exc), 422) from exc
    key = f"block-world-long-{name}"
    topic = db.scalars(select(TopicIdea).where(TopicIdea.channel_id == channel.id, TopicIdea.cluster_key == key)).first()
    if topic is not None:
        script = db.scalars(select(Script).where(Script.topic_id == topic.id)).one()
        episode = db.scalars(select(Episode).where(Episode.script_id == script.id)).one()
        if episode.state in {"rendering", "published", "uploading", "scheduled"}:
            raise AppError(f"This video is {episode.state} and cannot be changed now", 409)
        script.payload, script.title, script.narration = payload, payload["title"], payload["narration"]
        db.commit()
        return episode
    topic = TopicIdea(channel_id=channel.id, cluster_key=key, title=sheet["title"], angle=sheet["description"], description=sheet["description"],
                      series="stories", format_hint="long", status="compilation", series_id=show.id)
    db.add(topic)
    db.flush()
    script = Script(channel_id=channel.id, topic_id=topic.id, status="approved", title=payload["title"], narration=payload["narration"],
                    video_type="block_world", render_config=CONFIG, payload=payload)
    db.add(script)
    db.flush()
    episode = Episode(channel_id=channel.id, script_id=script.id, topic_id=topic.id, state="script_approved", format="long",
                      video_type="block_world", render_config=CONFIG)
    db.add(episode)
    db.commit()
    db.refresh(episode)
    return episode



def title_banner(text: str) -> dict:
    return {"text": text, "start": TITLE_SECONDS[0], "end": TITLE_SECONDS[1], "y": 0.11, "colour": "#7a3cff"}


def scene_plans(parsed: ScriptPayload, title: str, timeline, clips: list, voice_report: dict | None, seed: str, door: dict | None = None,
                half_moon: bool = False) -> list[dict]:
    """The drawing plan of every scene of a chapter; its name is on the first one."""

    from app.modules.video_rendering.block_world import director

    cast, plans = {c.id: c for c in parsed.characters}, []
    beats = {b["beat"]: b for b in (voice_report or {}).get("beats") or []}
    for index, (scene, beat) in enumerate(zip(parsed.scenes, timeline, strict=True)):
        speech = (beats.get(index + 1) or {}).get("segments") or director.rough_speech(scene)
        plan = director.scene_plan(scene, cast=cast, background=parsed.stage_backgrounds[0], frames=beat.frames, fps=FPS, width=WIDTH, height=HEIGHT,
                                   speech=speech, voice=clips[index] if clips else None, sizes=director.sizes_before(parsed.scenes, index), seed=f"{seed}:{index}")
        if door and index >= door["scene"]:
            plan["door"] = round(door["at"] * plan["duration"], 3) if index == door["scene"] else -1
        if half_moon:
            plan["half_moon"] = True  # the night place's moon with one half missing
            if not index:  # houses and trees hide the sky, so the chapter opens on the moon itself
                rest = [shot for shot in plan["shots"] if shot["end"] > MOON_SECONDS + director.SHORTEST_SHOT]
                until = max(MOON_SECONDS, rest[0]["start"])
                plan["shots"] = [{"start": 0.0, "end": until, "from": [6.5, 24.5, -31.0], "to": [7.5, 25.0, -34.0], "look": [7.5, 25.0, -52.0]},
                                 {**rest[0], "start": until}, *rest[1:]]
        if not index:
            plan["banners"].append(title_banner(title))
        plans.append(plan)
    return plans


def _join_sounds(parts: list[tuple[Path, int]], out: Path) -> None:
    """One chapter's sound after the other, each exactly as long as its pictures, so nothing drifts."""

    with wave.open(str(out), "wb") as target:
        for index, (path, frames) in enumerate(parts):
            with wave.open(str(path), "rb") as source:
                if not index:
                    target.setparams(source.getparams())
                width, wanted = source.getsampwidth() * source.getnchannels(), round(frames * source.getframerate() / FPS)
                data = source.readframes(wanted)
                target.writeframes(data + bytes(wanted * width - len(data)))


def chapter_list(titles: list[str], starts: list[float]) -> str:
    return "\n".join(f"{int(at // 60)}:{int(at % 60):02d} {title}" for title, at in zip(titles, starts, strict=True))


def _chapter(db, episode, channel, parsed, title: str, number: int, work: Path, root: Path, cache, settings, report, door=None, half_moon=False) -> dict:
    """Voices, pictures, words and sound of one chapter."""

    from app.modules.video_rendering import block_world, service, word_captions
    from app.modules.video_rendering.block_world import director
    from app.modules.video_rendering.cache import file_hash, stable_hash
    from app.modules.video_rendering.encoder import h264_args
    from app.modules.video_rendering.ffmpeg_cmds import audio_command, concat_command, narration_command

    ffmpeg = settings.resolved_ffmpeg
    work.mkdir(parents=True, exist_ok=True)
    clips, durations, cost, voices, words = service._enhanced_narration(
        db, episode, channel, parsed, work, cache, settings, channel.voice_provider or "auto", "hi", max_seconds=CHAPTER_SECONDS)
    timeline = build_timeline([scene.duration_seconds for scene in parsed.scenes], durations)
    frames = sum(beat.frames for beat in timeline)
    if frames / FPS > CHAPTER_SECONDS:
        raise StoryError(f"{title} runs {frames / FPS:.0f} s; a chapter may have {CHAPTER_SECONDS:.0f} s")
    narration, listing, picture, video, sound = (work / n for n in ("narration.wav", "scenes.ffconcat", "picture.mp4", "chapter.mp4", "chapter.wav"))
    service._run(narration_command(ffmpeg, clips, timeline, str(narration)))
    made, tracks, stage = [], [], [file_hash(path) for path in sorted(block_world.WEB.glob("*"))]
    plans = scene_plans(parsed, title, timeline, clips, voices, f"{episode.id}:{number}", door, half_moon)
    for index, (scene, beat, plan) in enumerate(zip(parsed.scenes, timeline, plans, strict=True)):
        report(index)
        clip = work / f"scene-{index}.mp4"
        key = stable_hash("block-scene", stage, plan)
        if not cache.fetch("scenes", key, ".mp4", clip):  # one new line of speech does not draw the whole story again
            block_world.render(ffmpeg, plan, None, clip, preset="medium", crf=18)
            cache.store("scenes", key, ".mp4", clip)
        made.append(clip.name)
        for cue in [*scene.sfx, *(SfxEvent(cue=cue, at_pct=at, volume=loud) for cue, at, loud in director.sounds(scene))]:
            path = service.pick_sfx_variant(root, cue.cue, f"{episode.id}:{number}:{index}:{cue.at_pct}") or service.resolve_sfx_path(root, cue.cue)
            tracks.append((str(path), int((beat.start_frame + cue.at_pct * beat.frames) / FPS * 1000), cue.volume))
    listing.write_text("".join(f"file {name}\n" for name in made), encoding="utf-8")
    service._run(concat_command(ffmpeg, str(listing), str(picture)))
    if fonts := word_captions.caption_fonts(getattr(settings, "caption_font", "") or ""):
        plan = word_captions.plan_captions(words, timeline, width=WIDTH, height=HEIGHT, mode=CAPTION_MODE, position=CAPTION_PLACE)
        picture = word_captions.burn(ffmpeg, work, picture, plan, fonts, WIDTH, HEIGHT, h264_args(ffmpeg, "medium", 18))
    bed, choice = service._episode_music(root, ffmpeg, settings, parsed, SimpleNamespace(script_id=f"{episode.script_id}-{number}"), service._music_bed(settings), frames / FPS)
    service._run(audio_command(ffmpeg, str(picture), str(narration), str(video), str(bed) if bed else None, frames, sfx_tracks=tracks))
    service._run([ffmpeg, "-y", "-i", str(video), "-vn", "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", str(sound)])
    return {"video": video, "audio": sound, "frames": frames, "words": words, "timeline": timeline, "cost": cost, "voices": voices,
            "music": {"choice": choice, "track": bed.name if bed else None}, "files": [bed, *(track[0] for track in tracks)]}


def cover(ffmpeg: str, payload: dict, chapters: list[ScriptPayload], path: Path, font: str) -> None:
    """The wide thumbnail from the scene the sheet names."""

    from app.modules.video_rendering import thumbnail as covers

    chosen = payload.get("cover") or {}
    parsed = chapters[int(chosen.get("chapter", 1)) - 1]
    frame = covers._block_frame(parsed, int(chosen.get("scene", 1)) - 1, covers.drawn_size(False))
    covers.make_thumbnail(ffmpeg, path, covers.picture_title(payload["title"]), frame, font, title_on_top=True)


def render_story(db, episode: Episode, script: Script, root: Path, work: Path) -> None:
    """The long video's own way through a render. Autopilot is not asked afterwards: a person watches it first."""

    from app.api.serialize import episode_out
    from app.modules.channels.service import current_channel
    from app.modules.video_rendering import service
    from app.modules.video_rendering.audio_licences import audio_report
    from app.modules.video_rendering.cache import ArtifactCache
    from app.modules.video_rendering.probe import probe_media
    from app.modules.video_rendering.qc import evaluate_qc
    from app.realtime import EventType, build_event, publish_event

    settings, channel, payload = ai_settings(), current_channel(db), dict(script.payload)
    ffmpeg, cache = settings.resolved_ffmpeg, ArtifactCache(root, enabled=settings.render_cache_enabled)
    titles = [one["title"] for one in payload["chapters"]]
    try:
        chapters = [ScriptPayload.model_validate(one["payload"]) for one in payload["chapters"]]
        total, before, made = sum(len(one.scenes) for one in chapters), 0, []
        for number, (title, parsed) in enumerate(zip(titles, chapters, strict=True), 1):
            made.append(_chapter(db, episode, channel, parsed, title, number, work / f"chapter-{number}", root, cache, settings,
                                 lambda index, start=before: service._report(db, episode, "scenes", completed=start + index, total=total, activity="encoding"),
                                 payload["chapters"][number - 1].get("door"), payload["chapters"][number - 1].get("half_moon", False)))
            before += len(parsed.scenes)
        service._report(db, episode, "assembly")
        audio, video, thumbnail, listing = (work / n for n in ("story.wav", "story.mp4", "thumbnail.jpg", "chapters.txt"))
        _join_sounds([(one["audio"], one["frames"]) for one in made], audio)
        listing.write_text("".join(f"file '{one['video']}'\n" for one in made), encoding="utf-8")
        service._run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-i", str(audio), "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                      "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(video)])
        cover(ffmpeg, payload, chapters, thumbnail, getattr(settings, "caption_font", "") or "")
        service._report(db, episode, "quality")
        probe = probe_media(settings.resolved_ffprobe, ffmpeg, video)
    except service.RenderSuperseded:
        raise
    except Exception as exc:
        logger.exception("long block-world render failed")
        service._fail(db, episode, f"Render failed: {exc}")
        return
    starts, at, whole, words = [], 0, [], []
    for one in made:
        starts.append(at / FPS)
        whole += [type(beat)(at + beat.start_frame, beat.frames, beat.speech_seconds) for beat in one["timeline"]]
        words += one["words"]
        at += one["frames"]
    captions = build_word_srt(words, whole)
    recent = list(db.scalars(select(Script.narration).where(Script.channel_id == channel.id, Script.status == "approved", Script.id != script.id)))
    report = evaluate_qc(probe, captions, payload["narration"], recent, [payload["title"], payload["narration"], payload["description"], *payload["tags"]],
                         timeline_seconds=at / FPS, expected_width=WIDTH, expected_height=HEIGHT, min_duration=CONFIG["duration_min_s"],
                         max_duration=CONFIG["duration_max_s"], extra_terms=channel.blocked_terms or [], made_for_kids=bool(channel.made_for_kids))
    report["audio_licences"] = audio_report(root, [path for one in made for path in one["files"]])
    if report["audio_licences"]["unlicensed"]:
        report.setdefault("warnings", []).append("No licence recorded for: " + ", ".join(report["audio_licences"]["unlicensed"][:5]))
    fallback = [name for one in made for name in one["voices"]["voices"] if str(name).startswith(service.FALLBACK_PREFIX) or str(name).endswith("(fallback)")]
    if fallback:
        report.setdefault("warnings", []).append(f"The online narrator was down in {len(fallback)} chapter(s); listen before publishing.")
    report["chapters"] = [{"title": title, "start": round(start, 2), "seconds": round(one["frames"] / FPS, 2), "music": one["music"]}
                          for title, start, one in zip(titles, starts, made, strict=True)]
    report["pipeline"] = {"video_type": "block_world", "render_engine": "three_js_in_local_chrome", "cost_tier": "free"}
    folders = {"video": root / "rendered" / f"{episode.id}.mp4", "audio": root / "audio" / f"{episode.id}.wav",
               "captions": root / "scripts" / f"{episode.id}.srt", "thumbnail": root / "thumbnails" / f"{episode.id}.jpg"}
    (work / "captions.srt").write_text(captions, encoding="utf-8")
    service._update_render(db, episode, video_path=str(folders["video"]), audio_path=str(folders["audio"]), caption_path=str(folders["captions"]),
                           thumbnail_path=str(folders["thumbnail"]), duration_seconds=probe.duration, qc_report=report,
                           state="qc_passed" if report["passed"] else "qc_failed", error="; ".join(report["failures"]) or None,
                           render_progress=render_progress("ready" if report["passed"] else "quality"))
    for kind, staged in (("video", video), ("audio", audio), ("captions", work / "captions.srt"), ("thumbnail", thumbnail)):
        staged.replace(folders[kind])
    about = payload["description"].split("\n\n0:00")[0]
    script.payload = {**payload, "description": f"{about}\n\n{chapter_list(titles, starts)}"}
    db.execute(delete(Asset).where(Asset.episode_id == episode.id))
    db.execute(delete(SceneRender).where(SceneRender.episode_id == episode.id))
    db.add_all([Asset(episode_id=episode.id, kind=kind, path=str(path), estimated_cost_usd=sum(one["cost"] for one in made) if kind == "audio" else 0)
                for kind, path in folders.items()])
    db.commit()
    db.refresh(episode)
    publish_event(build_event(EventType.RENDER_COMPLETED if report["passed"] else EventType.RENDER_FAILED, channel_id=episode.channel_id,
                              entity_type="episode", entity_id=episode.id, payload=episode_out(episode, script.title)))
