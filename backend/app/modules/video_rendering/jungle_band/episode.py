"""A jungle band song as an episode of the portal: adding it to the show, and making its video."""

from __future__ import annotations

import logging

from sqlalchemy import delete, select

from app.core.errors import AppError
from app.core.tenant import ai_settings
from app.models import Asset, Episode, SceneRender, Script, Series, Story, TopicIdea
from app.modules.video_rendering import jungle_band
from app.modules.video_rendering.jungle_band import concert as concerts
from app.modules.video_rendering.jungle_band import sound
from app.modules.video_rendering.jungle_band.song import SongError, load
from app.modules.video_rendering.progress import render_progress

logger = logging.getLogger(__name__)
SHOW = "धिन चक जंगल बैंड"
CONFIG = {"video_type": jungle_band.VIDEO_TYPE, "aspect_ratio": "9:16", "width": 1080, "height": 1920, "fps": 24, "show_subtitles": False,
          "show_title": False, "show_on_screen_text": False, "audio_mode": "music_only"}
ABOUT = "जंगल के पाँच दोस्त, पाँच बाजे और एक मज़ेदार धुन! ताली बजाओ, कूदो और घूमो। संगीत और किरदार पूरी तरह हमारे अपने हैं।"


def add_song(db, channel, show: Series, name: str, mix: str | None = None) -> Episode:
    """Topic, story, script and an empty episode for a song sheet. One song is one topic; it cannot be added twice."""

    try:
        song = load(name)
    except SongError as exc:
        raise AppError(str(exc), 422) from exc
    if mix and mix not in sound.MIXES:
        raise AppError(f"Unknown sound version {mix}. There are: {', '.join(sound.MIXES)}", 422)
    key = f"jungle-band-{name}"
    if db.scalar(select(TopicIdea.id).where(TopicIdea.channel_id == channel.id, TopicIdea.cluster_key == key)):
        raise AppError(f"The song {name} is already in the portal", 409)
    title, audience = f"{song.title} | {SHOW}", show.audience or "बच्चे 2-6 साल"
    topic = TopicIdea(channel_id=channel.id, cluster_key=key, title=song.title, angle=ABOUT, description=ABOUT, series="kids_music",
                      status="scripted", series_id=show.id)
    db.add(topic)
    db.flush()
    words = [text for _, _, text in song.parts]
    story = Story(channel_id=channel.id, topic_id=topic.id, status="approved", title=song.title, summary=ABOUT, concept=ABOUT, hook=words[0],
                  progression=words, ending=words[-1], setting="काग़ज़ का जंगल", estimated_duration_s=round(song.seconds),
                  target_audience=audience, source="manual")
    db.add(story)
    db.flush()
    script = Script(channel_id=channel.id, topic_id=topic.id, story_id=story.id, status="approved", title=title, narration="",
                    video_type=jungle_band.VIDEO_TYPE, render_config=CONFIG, payload=payload(song, title, audience, mix))
    db.add(script)
    db.flush()
    episode = Episode(channel_id=channel.id, script_id=script.id, topic_id=topic.id, state="script_approved", format="short",
                      video_type=jungle_band.VIDEO_TYPE, render_config=CONFIG)
    db.add(episode)
    db.commit()
    db.refresh(episode)
    return episode


def payload(song, title: str, audience: str, mix: str | None = None) -> dict:
    return {"song": song.id, "mix": mix or song.mix, "topic": song.title, "audience": audience, "language": "hi", "format": "short",
            "video_type": jungle_band.VIDEO_TYPE, "render_config": CONFIG, "title": title, "description": ABOUT, "hook": "", "narration": "",
            "ending": "", "cta": "", "tags": ["kids music", "instrumental", "jungle band", "bachon ka sangeet", "dance"],
            "thumbnail_concept": "पाँचों दोस्त मंच पर", "fact_claims": [], "series": "kids_music", "generator": "song_sheet",
            "characters": [], "stage_backgrounds": [],
            "scenes": [{"narration": "", "duration_seconds": round(until - start, 2), "visual_prompt": text, "action": text}
                       for start, until, text in song.parts]}


def add_concert(db, channel, show: Series, name: str) -> Episode:
    """The rows of a long video: several songs of the show with short scenes between them."""

    try:
        concert = concerts.load(name)
    except SongError as exc:
        raise AppError(str(exc), 422) from exc
    key = f"jungle-band-concert-{name}"
    if db.scalar(select(TopicIdea.id).where(TopicIdea.channel_id == channel.id, TopicIdea.cluster_key == key)):
        raise AppError(f"The concert {name} is already in the portal", 409)
    title = f"{concert.title} | {SHOW}"
    config = {**CONFIG, "aspect_ratio": "16:9", "width": 1920, "height": 1080}
    topic = TopicIdea(channel_id=channel.id, cluster_key=key, title=concert.title, angle=ABOUT, description=ABOUT, series="kids_music",
                      format_hint="long", status="compilation", series_id=show.id)
    db.add(topic)
    db.flush()
    script = Script(channel_id=channel.id, topic_id=topic.id, status="approved", title=title[:100], narration="", video_type=jungle_band.VIDEO_TYPE,
                    render_config=config, payload={**payload(concert.songs[0][1], title[:100], show.audience or "बच्चे 2-6 साल"), "song": "", "mix": "",
                                                   "concert": name, "format": "long", "topic": concert.title, "render_config": config,
                                                   "description": f"{ABOUT}\n\n{concert.chapters()}",
                                                   "scenes": [{"narration": "", "duration_seconds": round(part.seconds, 2), "visual_prompt": part.title, "action": part.title}
                                                              for _, part in concert.parts]})
    db.add(script)
    db.flush()
    episode = Episode(channel_id=channel.id, script_id=script.id, topic_id=topic.id, state="script_approved", format="long",
                      video_type=jungle_band.VIDEO_TYPE, render_config=config)
    db.add(episode)
    db.commit()
    db.refresh(episode)
    return episode


def check(seconds: float, made: dict, probe) -> list[str]:
    """What is wrong with the finished video (nothing, if it is good)."""

    failures = []
    if abs(probe.duration - seconds) > .15:
        failures.append(f"The video is {probe.duration:.1f}s long, the music {seconds:.1f}s")
    if not probe.has_audio:
        failures.append("The video has no sound")
    if abs(made["loudness"] - sound.LOUDNESS) > 1:
        failures.append(f"Loudness is {made['loudness']} LUFS instead of {sound.LOUDNESS}")
    if made["peak"] > -.5:
        failures.append(f"The sound is too close to clipping ({made['peak']} dB)")
    return failures


def render_song(db, episode: Episode, script: Script, root, work) -> None:
    """The jungle band's own way through a render. Autopilot is not asked afterwards: a person listens to every song."""

    from app.api.serialize import episode_out
    from app.modules.video_rendering import service
    from app.modules.video_rendering.probe import probe_media
    from app.modules.video_rendering.thumbnail import cover_path
    from app.realtime import EventType, build_event, publish_event

    settings = ai_settings()
    ffmpeg = settings.resolved_ffmpeg
    try:
        if name := (script.payload or {}).get("concert"):
            concert = concerts.load(name)
            song = concert.songs[0][1]
            made = concerts.make(ffmpeg, concert, work, report=lambda done, total: service._report(db, episode, "scenes", completed=done, total=total))
            seconds, music = concert.seconds, {"concert": name, "songs": [part.id for _, part in concert.songs]}
        else:
            song = load(str((script.payload or {}).get("song") or ""))
            service._report(db, episode, "scenes", completed=0, total=1)
            made = jungle_band.make(ffmpeg, song, work, mix=(script.payload or {}).get("mix"))
            seconds, music = song.seconds, {"song": song.id, "mix": (script.payload or {}).get("mix") or song.mix, "bpm": song.bpm}
        service._report(db, episode, "assembly")
        wide, tall = jungle_band.covers(song)
        service._report(db, episode, "quality")
        probe = probe_media(settings.resolved_ffprobe, ffmpeg, made["video"])
    except service.RenderSuperseded:
        raise
    except Exception as exc:
        logger.exception("jungle band render failed")
        service._fail(db, episode, f"Render failed: {exc}")
        return
    failures = check(seconds, made, probe)
    report = {"passed": not failures, "failures": failures,
              "warnings": ["Kids video: publish it on the kids channel, not on VibeNova"],
              "music": {**music, "loudness": made["loudness"], "peak": made["peak"]},
              "audio_licences": {"files": [], "unlicensed": []},
              "pipeline": {"video_type": jungle_band.VIDEO_TYPE, "render_engine": "three_js_in_local_chrome", "cost_tier": "free"}}
    video, audio = root / "rendered" / f"{episode.id}.mp4", root / "audio" / f"{episode.id}.wav"
    thumbnail = root / "thumbnails" / f"{episode.id}.jpg"
    service._update_render(db, episode, video_path=str(video), audio_path=str(audio), thumbnail_path=str(thumbnail), caption_path=None,
                           duration_seconds=probe.duration, qc_report=report, state="qc_failed" if failures else "qc_passed",
                           error="; ".join(failures) or None, render_progress=render_progress("quality" if failures else "ready"))
    made["video"].replace(video)
    made["audio"].replace(audio)
    wide.save(thumbnail, quality=92)
    tall.save(cover_path(thumbnail), quality=92)
    db.execute(delete(Asset).where(Asset.episode_id == episode.id))
    db.execute(delete(SceneRender).where(SceneRender.episode_id == episode.id))
    db.add_all([Asset(episode_id=episode.id, kind=kind, path=str(path)) for kind, path in (("video", video), ("thumbnail", thumbnail), ("audio", audio))])
    db.commit()
    db.refresh(episode)
    publish_event(build_event(EventType.RENDER_FAILED if failures else EventType.RENDER_COMPLETED, channel_id=episode.channel_id,
                              entity_type="episode", entity_id=episode.id, payload=episode_out(episode, script.title)))
