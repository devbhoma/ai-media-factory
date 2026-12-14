"""H.264 encoder arguments shared by every engine.

VIDEO_ENCODER=auto uses Apple's hardware encoder (h264_videotoolbox) when FFmpeg was built with it,
which frees the CPU for drawing frames on a Mac mini; elsewhere, or with VIDEO_ENCODER=libx264, the
software encoder with the engine's preset and CRF. Every clip of a video uses the same encoder, so
the final concat (stream copy) stays valid.
"""

from __future__ import annotations

import subprocess
from functools import lru_cache

from app.core.config import get_settings

# Bitrate for the hardware encoder (it has no CRF); generous for 1080x1920 cartoons.
HW_BITRATE = "10M"


@lru_cache(maxsize=8)
def _has_encoder(ffmpeg: str, name: str) -> bool:
    import shutil

    if not ffmpeg or not shutil.which(ffmpeg):
        return False
    try:
        out = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=20)
    except Exception:  # no FFmpeg, a broken build, a test double: software encoding is always safe
        return False
    return any(line.split()[1:2] == [name] for line in out.stdout.splitlines() if line.strip())


def resolved_encoder(ffmpeg: str) -> str:
    choice = (get_settings().video_encoder or "auto").strip().lower()
    if choice in ("libx264", "h264_videotoolbox"):
        return choice
    return "h264_videotoolbox" if _has_encoder(ffmpeg, "h264_videotoolbox") else "libx264"


def h264_args(ffmpeg: str, preset: str = "veryfast", crf: str | int = "20") -> list[str]:
    if resolved_encoder(ffmpeg) == "h264_videotoolbox":
        return ["-c:v", "h264_videotoolbox", "-b:v", HW_BITRATE, "-profile:v", "high", "-allow_sw", "1"]
    return ["-c:v", "libx264", "-preset", str(preset), "-crf", str(crf)]
