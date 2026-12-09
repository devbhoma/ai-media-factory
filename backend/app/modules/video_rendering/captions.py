from dataclasses import dataclass
from math import ceil

FPS = 30
SAMPLE_RATE = 48_000
BEAT_PAUSE = 0.12


@dataclass(frozen=True)
class BeatTiming:
    start_frame: int
    frames: int
    speech_seconds: float


def build_timeline(planned: list[float], speech: list[float]) -> list[BeatTiming]:
    timeline = []
    start_frame = 0
    for planned_seconds, speech_seconds in zip(planned, speech, strict=True):
        frames = ceil(max(planned_seconds, speech_seconds + BEAT_PAUSE) * FPS - 1e-6)
        timeline.append(BeatTiming(start_frame, frames, speech_seconds))
        start_frame += frames
    return timeline


def format_timestamp(seconds: float) -> str:
    if seconds < 0:
        seconds = 0
    whole = int(seconds)
    millis = int(round((seconds - whole) * 1000))
    if millis == 1000:
        whole += 1
        millis = 0
    hours, remainder = divmod(whole, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02}:{minutes:02}:{secs:02},{millis:03}"


def clean_caption(text: str) -> str:
    return " ".join(text.replace("<", " ").replace(">", " ").split())


def build_srt(spoken_lines: list[str], timeline: list[BeatTiming]) -> str:
    blocks = []
    for index, (line, beat) in enumerate(zip(spoken_lines, timeline, strict=True), start=1):
        text = clean_caption(line)
        start = beat.start_frame / FPS
        end = start + beat.speech_seconds
        blocks.append(
            f"{index}\n{format_timestamp(start)} --> {format_timestamp(end)}\n{text}\n"
        )
    return "\n".join(blocks)
