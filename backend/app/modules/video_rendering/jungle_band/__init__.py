"""The jungle band: clay animals on a paper stage play songs written for them. No words, no text, nothing bought.

song.py reads a song sheet, sound.py calculates the sound, web/band.js draws the pictures in a hidden Chrome window
(the recorder is the block world's). `make` puts them together."""

from __future__ import annotations

from pathlib import Path

from app.modules.video_rendering import block_world
from app.modules.video_rendering.jungle_band import song as songs
from app.modules.video_rendering.jungle_band import sound

STAGE = Path(__file__).parent / "web"
VIDEO_TYPE = "jungle_band"
TALL, WIDE = (1080, 1920), (1920, 1080)


def make(ffmpeg: str, song: songs.Song, work: Path, *, mix: str | None = None, size=TALL, preset: str = "medium", crf: int | str = 17) -> dict:
    """Writes sound.wav and video.mp4 into `work`. Returns their paths and what was measured."""

    audio = sound.write(ffmpeg, song, mix or song.mix, work / "sound.wav")
    video = work / "video.mp4"
    report = block_world.render(ffmpeg, songs.plan(song, width=size[0], height=size[1]), audio, video, preset=preset, crf=crf, stage=STAGE)
    return {"audio": audio, "video": video, "frames": report["frames"], **sound.measure(ffmpeg, video)}


def covers(song: songs.Song) -> tuple:
    """(wide 1280x720, tall 1080x1920): the whole band playing, without words."""

    joined = max(song.enters.values()) + 2
    moment = next((start - .5 for start, _, _ in song.steps if start - .5 > joined), song.end - 1)
    out = []
    for (width, height), camera in (((1280, 720), ([0, 3.9, 12.2], [0, 2.55, 0])), ((1080, 1920), ([0, 4.0, 13.6], [0, 2.95, 0]))):
        plan = {**songs.plan(song, width=width, height=height), "shots": [[0, song.seconds, *camera]]}
        out.append(block_world.stills(plan, [moment], stage=STAGE)[0])
    return tuple(out)
