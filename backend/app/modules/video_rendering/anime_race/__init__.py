"""Anime races: our own cars, roads and people, drawn like a cartoon by three.js in a hidden Chrome window on this Mac.

races.py calculates how the cars move, and one set of numbers drives the pictures (web/) and the engines (sound.py).
director.py is the race kit: it turns a short sheet (stories/*.json) into such numbers, so a new race needs no new program.
web/: kit.js has what every race shares, vehicles.js the bikes, truck, off-road car and rover, street.js the auto and the scooter,
lands.js desert, snow, jungle and moon, streets.js village and bazaar, props.js gates, ramps and things on the road, race.js the first two places.
voices.py acts the lines. No subtitles: the voices and the pictures tell the story. The recorder is the block world's."""

from __future__ import annotations

import subprocess
from pathlib import Path

from app.modules.video_rendering import block_world

STAGE = Path(__file__).parent / "web"
VIDEO_TYPE = "anime_race"
COVER = {"mountain": 1.1, "samosa": 14.0, "desert": 2.6, "snow": 24.6, "jungle": 7.4, "moon": 21.9}  # the moment of the preview picture


def known() -> list[str]:
    """Every race that can be made: the hand-made ones and the sheets."""

    from app.modules.video_rendering.anime_race import director, races

    return [*races.RACES, *director.names()]


def source(race: str):
    """What the voices read a race from: its name (hand-made) or its sheet."""

    from app.modules.video_rendering.anime_race import director, races

    return race if race in races.RACES else director.load(race)


def plan_of(race: str, said: dict) -> dict:
    from app.modules.video_rendering.anime_race import director, races

    return races.plan(race, said) if race in races.RACES else director.plan(director.load(race), said)


def make(ffmpeg: str, race: str, work: Path, effect, *, preset: str = "medium", crf: int | str = 17) -> dict:
    """Writes sound.wav and video.mp4 of this race into `work`. `effect` gives the file of a named sound effect."""

    from app.modules.video_rendering.anime_race import sound, voices
    from app.modules.video_rendering.jungle_band.sound import measure

    said = voices.make(ffmpeg, source(race), work / "voices")
    plan = plan_of(race, said)
    raw, audio, video = sound.mix(ffmpeg, plan, work / "voices", effect, work / "raw.wav"), work / "sound.wav", work / "video.mp4"
    subprocess.run([ffmpeg, "-y", "-v", "error", "-i", str(raw), "-af", "loudnorm=I=-14:TP=-1.5:LRA=9", "-ar", "48000", str(audio)], check=True, timeout=300)
    report = block_world.render(ffmpeg, plan, audio, video, preset=preset, crf=crf, stage=STAGE)
    return {"audio": audio, "video": video, "plan": plan, "frames": report["frames"], **measure(ffmpeg, video)}


def covers(race: str, plan: dict) -> tuple:
    """(wide 1280x720, tall 1080x1920): one strong moment of the race."""

    return tuple(block_world.stills({**plan, "width": width, "height": height}, [plan["cover"] if "cover" in plan else COVER[race]], stage=STAGE)[0]
                 for width, height in ((1280, 720), (1080, 1920)))
