"""The jungle band: clay animals on a paper stage play songs written for them. No words, no text, nothing bought.

song.py reads a song sheet, sound.py calculates the sound, web/band.js draws the pictures in a hidden Chrome window
(the recorder is the block world's). `make` puts them together; concert.py joins several songs into a long video."""

from __future__ import annotations

from pathlib import Path

from app.modules.video_rendering import block_world
from app.modules.video_rendering.jungle_band import song as songs
from app.modules.video_rendering.jungle_band import sound

STAGE = Path(__file__).parent / "web"
VIDEO_TYPE = "jungle_band"
TALL, WIDE = (1080, 1920), (1920, 1080)


def make(ffmpeg: str, song: songs.Song, work: Path, *, mix: str | None = None, size=TALL, preset: str = "medium", crf: int | str = 17,
         wipe: tuple = ("", "")) -> dict:
    """Writes sound.wav and video.mp4 into `work`. Returns their paths and what was measured."""

    audio = sound.write(ffmpeg, song, mix or song.mix, work / "sound.wav")
    video = work / "video.mp4"
    report = block_world.render(ffmpeg, songs.plan(song, width=size[0], height=size[1], wipe=wipe), audio, video, preset=preset, crf=crf, stage=STAGE)
    return {"audio": audio, "video": video, "frames": report["frames"], **sound.measure(ffmpeg, video)}


def covers(song: songs.Song) -> tuple:
    """(wide 1280x720, tall 1080x1920): the whole band playing, without words."""

    joined = max(song.enters.values()) + 2
    dance = next((start for start, *_ in (*song.steps, *song.dances) if start - .5 > joined), song.end)
    asleep = min(song.sleeps.values(), default=song.end)
    moment = min(dance - .5, asleep - .5, song.end - 1)
    return tuple(block_world.stills(songs.plan(song, width=width, height=height, view="cover"), [moment], stage=STAGE)[0]
                 for width, height in ((1280, 720), (1080, 1920)))
