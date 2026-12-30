"""An anime race as an episode of the portal: the show, adding a race to it, and making its video."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from sqlalchemy import delete, select

from app.core.errors import AppError
from app.core.tenant import ai_settings
from app.models import Asset, Episode, SceneRender, Script, Series, Story, TopicIdea
from app.modules.video_rendering import anime_race
from app.modules.video_rendering.anime_race import director, sound, voices
from app.modules.video_rendering.progress import render_progress

logger = logging.getLogger(__name__)
SHOW = "खटपट ग्रां प्री"
CAST_FROM = "ब्लॉक वर्ल्ड स्क्वाड"
PREMISE = ("कबीर और राजा खटपट की एनीमे रेस: हर वीडियो में एक नई गाड़ी, एक नई जगह, एक नई चुनौती और एक मज़ेदार अंत। "
           "ड्रिफ्ट, छलाँग और स्टंट; राजा हमेशा चाल चलता है और कबीर दिमाग़ से जीतता है। गाड़ियाँ, नाम और जगहें पूरी तरह हमारी अपनी हैं।")
CONFIG = {"video_type": anime_race.VIDEO_TYPE, "aspect_ratio": "9:16", "width": 1080, "height": 1920, "fps": 30, "show_subtitles": False,
          "show_title": False, "show_on_screen_text": False, "audio_mode": "narration_and_sfx"}
SHEETS = {
    "mountain": {"title": "राजा की गाड़ी लटक गई! 🏎️😂", "topic": "टूटा हुआ पुल", "place": "पहाड़ और समुद्र के बीच की सड़क",
                 "about": "राजा खटपट कहता है: इस रेस में कोई रूल नहीं! फिर आता है कबीर का ड्रिफ्ट... और एक टूटा हुआ पुल!"},
    "samosa": {"title": "20 सेकंड में समोसे! 🏎️😂", "topic": "समोसा एक्सप्रेस", "place": "बारिश में चमकता रात का शहर",
               "about": "राजा को बीस सेकंड में समोसे चाहिए। कबीर की गाड़ी, बारिश, ट्रक... और एक चीज़ जो वो भूल गया!"},
    "desert": {"title": "मिर्च वाली बाइक! 🏍️🌶️😂", "topic": "मिर्च वाली बाइक", "place": "रेगिस्तान, जिसके बीच में गहरी खाई है", "tags": ["bike race", "बाइक रेस", "रेगिस्तान"],
               "about": "राजा खटपट ने कबीर की बाइक में मिर्च डाल दी... या किसी और की बाइक में?"},
    "snow": {"title": "100 अंडे और एक ट्रक! 🥚🚚😂", "topic": "अंडा एक्सप्रेस", "place": "बर्फ़ का पहाड़", "tags": ["truck", "ट्रक", "बर्फ़"],
             "about": "राजा को सौ अंडे चाहिए, और एक भी टूटा तो पैसे नहीं! आगे फिसलन है, और पीछे... पीछे मत देखिए।"},
    "jungle": {"title": "नक्शा उल्टा है! 🚙🗺️😂", "topic": "उल्टा नक्शा", "place": "जंगल, कीचड़ और नदी", "tags": ["offroad", "जंगल", "ऑफ़रोड"],
               "about": "राजा के पास सबसे तेज़ गाड़ी है। कबीर के पास नक्शा है। बस एक छोटी सी दिक्कत है।"},
    "moon": {"title": "चाँद पर छलाँग! नीचे कब आएगा? 🌕😂", "topic": "चाँद पर छोटी सी छलाँग", "place": "चाँद", "tags": ["moon", "चाँद", "space race"],
             "about": "चाँद पर पहली रेस! कबीर ने एक छोटी सी छलाँग लगाई... और अब वो नीचे नहीं आ रहा।"}}


def sheet_of(race: str) -> dict:
    """Title, topic, place and what it is about, of a hand-made race or of a sheet."""

    if race not in anime_race.known():
        raise AppError(f"Unknown race {race}. There are: {', '.join(anime_race.known())}", 422)
    return SHEETS[race] if race in SHEETS else director.load(race)


def key_of(race: str) -> str:
    return f"anime-race-{race}"


def next_race(db, channel, day) -> str | None:
    """The next sheet that is not in the portal yet: one written for this day, else the first free one. Sheets of other days wait or are over."""

    there = set(db.scalars(select(TopicIdea.cluster_key).where(TopicIdea.channel_id == channel.id, TopicIdea.cluster_key.like("anime-race-%"))))
    free = [sheet for sheet in map(director.load, director.names()) if key_of(sheet["name"]) not in there and sheet.get("day", str(day)) == str(day)]
    return min(free, key=lambda sheet: ("day" not in sheet, sheet.get("no", 999), sheet["name"]))["name"] if free else None


def show(db, channel) -> Series:
    """The racing show, made when it is not there yet: no publish times, nothing automatic until the owner says so."""

    found = db.scalars(select(Series).where(Series.channel_id == channel.id, Series.name == SHOW)).first()
    if found is not None:
        return found
    from app.models import Character

    block = db.scalars(select(Series).where(Series.channel_id == channel.id, Series.name == CAST_FROM)).first()
    people = {str(one.id): one.name for one in db.scalars(select(Character).where(Character.id.in_(_uuids(block.cast_ids)))).all()} if block else {}
    last = max([one.sort_order or 0 for one in db.scalars(select(Series).where(Series.channel_id == channel.id)).all()], default=0)
    found = Series(channel_id=channel.id, name=SHOW, pillar="stories", premise=PREMISE, audience="पूरा परिवार, रेसिंग और गेम पसंद करने वाले", language="hi",
                   content_nature="fiction", cast_ids=[key for key, name in people.items() if name in ("कबीर", "राजा खटपट")], sort_order=last + 1)
    db.add(found)
    db.commit()
    db.refresh(found)
    return found


def _uuids(values) -> list:
    import uuid

    return [uuid.UUID(str(value)) for value in values or []]


def add_race(db, channel, series: Series, race: str, *, take: str = "") -> Episode:
    """Topic, story, script and an empty episode for a race. `take` marks a kept test video, which is never made again."""

    sheet, key = sheet_of(race), f"{key_of(race)}{'-' + take if take else ''}"
    if db.scalar(select(TopicIdea.id).where(TopicIdea.channel_id == channel.id, TopicIdea.cluster_key == key)):
        raise AppError(f"The race {race} is already in the portal", 409)
    title = f"{'(पुराना टेस्ट) ' if take else ''}{sheet['title']} | {SHOW}"[:100]
    topic = TopicIdea(channel_id=channel.id, cluster_key=key, title=sheet["topic"], angle=sheet["about"], description=sheet["about"], series="stories",
                      format_hint="short", status="scripted", series_id=series.id)
    db.add(topic)
    db.flush()
    said = voices.words(anime_race.source(race))
    story = Story(channel_id=channel.id, topic_id=topic.id, status="approved", title=sheet["topic"], summary=sheet["about"], concept=sheet["about"],
                  hook=said[0], progression=said, ending=said[-1], setting=sheet["place"], estimated_duration_s=24, target_audience=series.audience,
                  source="manual")
    db.add(story)
    db.flush()
    payload = {"race": race, "take": take, "topic": sheet["topic"], "audience": series.audience, "language": "hi", "format": "short",
               "video_type": anime_race.VIDEO_TYPE, "render_config": CONFIG, "title": title, "description": f"{sheet['about']}\n\n#Shorts #racing #anime #comedy",
               "hook": said[0], "narration": " ".join(said), "ending": said[-1], "cta": "", "tags": ["रेसिंग", "एनीमे", "कॉमेडी", *sheet.get("tags", ["ड्रिफ्ट", "car race"]), "anime race", "hindi comedy"],
               "thumbnail_concept": sheet["topic"], "fact_claims": [], "series": "stories", "generator": "race_sheet", "characters": [], "stage_backgrounds": [],
               "scenes": [{"narration": line, "duration_seconds": 2, "visual_prompt": line, "action": line} for line in said]}
    script = Script(channel_id=channel.id, topic_id=topic.id, story_id=story.id, status="approved", title=title, narration=payload["narration"],
                    video_type=anime_race.VIDEO_TYPE, render_config=CONFIG, payload=payload)
    db.add(script)
    db.flush()
    episode = Episode(channel_id=channel.id, script_id=script.id, topic_id=topic.id, state="script_approved", format="short",
                      video_type=anime_race.VIDEO_TYPE, render_config=CONFIG)
    db.add(episode)
    db.commit()
    db.refresh(episode)
    return episode


def check(plan: dict, made: dict, probe) -> list[str]:
    """What is wrong with the finished video (nothing, if it is good)."""

    failures = []
    if abs(probe.duration - plan["duration"]) > .15:
        failures.append(f"The video is {probe.duration:.1f}s long instead of {plan['duration']:.1f}s")
    if not probe.has_audio:
        failures.append("The video has no sound")
    if abs(made["loudness"] + 14) > 1.5:
        failures.append(f"Loudness is {made['loudness']} LUFS instead of -14")
    if made.get("sheet"):
        failures += director.doubts(plan)
    lines = sorted(plan["lines"], key=lambda line: line["start"])
    for one, after in zip(lines, lines[1:]):
        if one["end"] > after["start"] + .25:
            failures.append(f"Two people speak at once at {after['start']:.1f}s")
    if lines[-1]["end"] > plan["duration"]:
        failures.append("The last line is cut off")
    return failures


def store(db, episode: Episode, root: Path, video: Path, audio: Path | None, pictures: tuple, report: dict, seconds: float) -> None:
    """The finished files at their place in the storage, and the episode's row."""

    from app.modules.video_rendering import service
    from app.modules.video_rendering.thumbnail import cover_path

    places = {"video": root / "rendered" / f"{episode.id}.mp4", "thumbnail": root / "thumbnails" / f"{episode.id}.jpg"}
    if audio is not None:
        places["audio"] = root / "audio" / f"{episode.id}.wav"
    for path in places.values():
        path.parent.mkdir(parents=True, exist_ok=True)
    failures = report["failures"]
    service._update_render(db, episode, video_path=str(places["video"]), audio_path=str(places["audio"]) if audio else None,
                           thumbnail_path=str(places["thumbnail"]), caption_path=None, duration_seconds=seconds, qc_report=report,
                           state="qc_failed" if failures else "qc_passed", error="; ".join(failures) or None,
                           render_progress=render_progress("quality" if failures else "ready"))
    shutil.move(str(video), places["video"])
    if audio is not None:
        shutil.move(str(audio), places["audio"])
    pictures[0].save(places["thumbnail"], quality=92)
    pictures[1].save(cover_path(places["thumbnail"]), quality=92)
    db.execute(delete(Asset).where(Asset.episode_id == episode.id))
    db.execute(delete(SceneRender).where(SceneRender.episode_id == episode.id))
    db.add_all([Asset(episode_id=episode.id, kind=kind, path=str(path)) for kind, path in places.items()])
    db.commit()
    db.refresh(episode)


def render_race(db, episode: Episode, script: Script, root: Path, work: Path) -> None:
    """The race's own way through a render. When the show has a schedule, the planner sends the finished video (control_room/planner.py)."""

    from app.api.serialize import episode_out
    from app.modules.video_rendering import service
    from app.modules.video_rendering.audio_licences import audio_report
    from app.modules.video_rendering.probe import probe_media
    from app.modules.video_rendering.sfx import resolve_sfx_path
    from app.realtime import EventType, build_event, publish_event

    settings, race = ai_settings(), str((script.payload or {}).get("race") or "")
    ffmpeg = settings.resolved_ffmpeg
    try:
        service._report(db, episode, "scenes", completed=0, total=1)
        made = anime_race.make(ffmpeg, race, work, lambda cue: resolve_sfx_path(root, cue))
        service._report(db, episode, "quality")
        pictures, probe = anime_race.covers(race, made["plan"]), probe_media(settings.resolved_ffprobe, ffmpeg, made["video"])
    except service.RenderSuperseded:
        raise
    except Exception as exc:
        logger.exception("anime race render failed")
        service._fail(db, episode, f"Render failed: {exc}")
        return
    made["sheet"] = race not in SHEETS
    failures = check(made["plan"], made, probe)
    licences = audio_report(root, [resolve_sfx_path(root, cue) for cue in sound.borrowed(race)])
    report = {"passed": not failures, "failures": failures, "warnings": [], "audio_licences": licences,
              "music": {"own": True, "loudness": made["loudness"], "peak": made["peak"]},
              "pipeline": {"video_type": anime_race.VIDEO_TYPE, "render_engine": "three_js_in_local_chrome", "cost_tier": "free"}}
    if licences["unlicensed"]:
        report["warnings"].append("No licence recorded for: " + ", ".join(licences["unlicensed"][:5]))
    store(db, episode, root, made["video"], made["audio"], pictures, report, probe.duration)
    publish_event(build_event(EventType.RENDER_FAILED if failures else EventType.RENDER_COMPLETED, channel_id=episode.channel_id,
                              entity_type="episode", entity_id=episode.id, payload=episode_out(episode, script.title)))
