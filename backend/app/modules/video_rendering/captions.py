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


def build_word_srt(beat_words: list[list[dict]], timeline: list[BeatTiming], *, max_words: int = 4, max_gap: float = 0.35) -> str:
    """Short caption cues (a few words each) timed from word alignments, for faster-paced Shorts."""
    cues: list[tuple[float, float, str]] = []
    for words, beat in zip(beat_words, timeline, strict=True):
        offset = beat.start_frame / FPS
        beat_end = offset + beat.frames / FPS
        chunk: list[dict] = []

        def flush() -> None:
            if chunk:
                text = clean_caption(" ".join(w["word"] for w in chunk))
                start = offset + chunk[0]["start"]
                end = min(beat_end, offset + chunk[-1]["end"])
                if text and end > start:
                    cues.append((start, end, text))
                chunk.clear()

        for word in words:
            if chunk and (len(chunk) >= max_words or word["start"] - chunk[-1]["end"] > max_gap):
                flush()
            chunk.append(word)
            if word["word"].endswith((".", "!", "?", ",", ";", ":", "।", "—")):
                flush()
        flush()
    blocks = []
    for index, (start, end, text) in enumerate(cues, start=1):
        blocks.append(f"{index}\n{format_timestamp(start)} --> {format_timestamp(end)}\n{text}\n")
    return "\n".join(blocks)


# ---------------------------------------------------------------------------------------------------------
# Burned-in captions (templates' text.captions) group words into short phrases; word_captions.py draws them.


def word_chunks(beat_words: list[list[dict]], timeline: list[BeatTiming], *, max_words: int = 3,
                max_chars: int = 18, max_gap: float = 0.35) -> list[list[dict]]:
    """Words grouped into short on-screen phrases, with absolute times: [[{"word","start","end"}, ...], ...]."""
    chunks: list[list[dict]] = []
    for words, beat in zip(beat_words, timeline, strict=True):
        offset = beat.start_frame / FPS
        beat_end = offset + beat.frames / FPS
        chunk: list[dict] = []

        def flush() -> None:
            if chunk:
                chunks.append(list(chunk))
                chunk.clear()

        for word in words:
            text = clean_caption(str(word.get("word") or ""))
            if not text:
                continue
            item = {"word": text, "start": offset + float(word["start"]), "end": min(beat_end, offset + float(word["end"]))}
            length = sum(len(w["word"]) + 1 for w in chunk) + len(text)
            if chunk and (len(chunk) >= max_words or length > max_chars or item["start"] - chunk[-1]["end"] > max_gap):
                flush()
            chunk.append(item)
            if text.endswith((".", "!", "?", ",", ";", ":", "।", "—")):
                flush()
        flush()
    return chunks
