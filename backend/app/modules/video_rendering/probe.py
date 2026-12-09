import json
import re
import subprocess
from pathlib import Path

from app.modules.video_rendering.qc import Probe


def probe_media(ffprobe: str, ffmpeg: str, path: Path) -> Probe:
    completed = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_streams",
            "-show_format",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr[-400:] or "ffprobe failed")
    payload = json.loads(completed.stdout or "{}")
    duration = float((payload.get("format") or {}).get("duration") or 0)
    width = height = 0
    has_audio = False
    video_duration = audio_duration = None
    for stream in payload.get("streams") or []:
        if stream.get("codec_type") == "video" and width == 0:
            width = int(stream.get("width") or 0)
            height = int(stream.get("height") or 0)
            if stream.get("duration") not in (None, "N/A"):
                video_duration = float(stream["duration"])
        if stream.get("codec_type") == "audio":
            has_audio = True
            if stream.get("duration") not in (None, "N/A"):
                audio_duration = float(stream["duration"])
    return Probe(duration, width, height, has_audio, mean_volume(ffmpeg, path), video_duration, audio_duration)


def probe_duration(ffprobe: str, path: Path) -> float:
    completed = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    try:
        return float(completed.stdout.strip())
    except ValueError:
        return 0.0


def mean_volume(ffmpeg: str, path: Path) -> float | None:
    completed = subprocess.run(
        [ffmpeg, "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    match = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", completed.stderr)
    if not match:
        return None
    return float(match.group(1))
