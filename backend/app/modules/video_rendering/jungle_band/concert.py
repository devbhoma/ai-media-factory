"""A long video of the jungle band: the long versions of several songs with wordless scenes between them.

Every part is drawn alone and then joined, so memory stays small and one mistake means drawing one part again."""

from __future__ import annotations

import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path

import yaml

from app.modules.video_rendering import jungle_band
from app.modules.video_rendering.jungle_band import sound
from app.modules.video_rendering.jungle_band.song import Song, SongError, load as load_song, load_link

FOLDER = Path(__file__).parent / "concerts"
PAPERS = ("#ff5f6d", "#4cc9f0", "#5cc168", "#ff9f45", "#b07bff")  # the sheet of paper between two parts
FPS = 24


@dataclass
class Concert:
    id: str
    title: str
    parts: list[tuple[str, Song]]  # ("song" or "link", its notes and pictures)

    @property
    def songs(self) -> list[tuple[str, Song]]:
        return [part for part in self.parts if part[0] == "song"]

    @property
    def seconds(self) -> float:
        return sum(frames(part) for _, part in self.parts) / FPS

    def chapters(self) -> str:
        """YouTube chapters. A link belongs to the song after it, so every chapter begins with a small scene."""

        lines, at, start = [], 0.0, 0.0
        for kind, part in self.parts:
            if kind == "song":
                lines.append(f"{int(start) // 60}:{int(start) % 60:02d} {part.title}")
            at += frames(part) / FPS
            start = at if kind == "song" else start
        return "\n".join(lines)


def frames(song: Song) -> int:
    return round(song.seconds * FPS)


def names() -> list[str]:
    return sorted(path.stem for path in FOLDER.glob("*.yaml"))


def load(name: str) -> Concert:
    if name not in names():
        raise SongError(f"No concert called {name}. There are: {', '.join(names())}")
    sheet = yaml.safe_load((FOLDER / f"{name}.yaml").read_text(encoding="utf-8"))
    parts = []
    for part in sheet.get("parts") or []:
        if set(part) == {"song"}:
            parts.append(("song", load_song(part["song"], long=True)))
        elif set(part) == {"link"}:
            parts.append(("link", load_link(part["link"])))
        else:
            raise SongError(f"A part of a concert is a song or a link, not {part}")
    if not any(kind == "song" for kind, _ in parts):
        raise SongError("A concert needs songs")
    return Concert(id=name, title=str(sheet.get("title") or name), parts=parts)


def make(ffmpeg: str, concert: Concert, work: Path, *, report=None, size=jungle_band.WIDE, preset: str = "medium", crf: int | str = 18) -> dict:
    """Writes concert.wav and concert.mp4 into `work`. Returns their paths and what was measured."""

    work.mkdir(parents=True, exist_ok=True)
    made, last = [], len(concert.parts) - 1
    for index, (_, part) in enumerate(concert.parts):
        if report:
            report(index, len(concert.parts))
        folder = work / f"part-{index:02d}"
        folder.mkdir(exist_ok=True)
        wipe = (PAPERS[(index - 1) % len(PAPERS)] if index else "", PAPERS[index % len(PAPERS)] if index < last else "")
        made.append(jungle_band.make(ffmpeg, part, folder, size=size, preset=preset, crf=crf, wipe=wipe))
    audio, video, listing = work / "concert.wav", work / "concert.mp4", work / "parts.txt"
    _join_sounds([(one["audio"], frames(part)) for one, (_, part) in zip(made, concert.parts)], audio)
    listing.write_text("".join(f"file '{one['video']}'\n" for one in made), encoding="utf-8")
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-i", str(audio), "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(video)], check=True, timeout=600)
    return {"audio": audio, "video": video, "frames": sum(one["frames"] for one in made), **sound.measure(ffmpeg, video)}


def _join_sounds(parts: list[tuple[Path, int]], out: Path) -> None:
    """One sound after the other, each exactly as long as its pictures, so nothing drifts."""

    with wave.open(str(out), "wb") as target:
        for index, (path, count) in enumerate(parts):
            with wave.open(str(path), "rb") as source:
                if not index:
                    target.setparams(source.getparams())
                rate, width = source.getframerate(), source.getsampwidth() * source.getnchannels()
                wanted = round(count * rate / FPS)
                data = source.readframes(wanted)
                target.writeframes(data + bytes(wanted * width - len(data)))
