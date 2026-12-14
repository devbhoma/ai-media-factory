"""Hero shots: a few seconds of real motion from a cloud image-to-video model, for an early scene.

The scene is rendered as usual first; its first frame (place + cast, exactly as drawn) is sent to
Gemini Omni (`gemini-omni-1.2-flash`, Interactions API) with the scene's action as the prompt. The
returned clip replaces the scene: scaled to the frame, trimmed to the scene's length, its own audio
removed (narration, music and effects are ours). Only scenes where nobody speaks are used, since
the generated mouths can't follow our voice track.

Off unless HERO_SHOTS > 0. Each shot is priced up front (seconds x HERO_SHOT_COST_PER_SECOND) and
skipped when the video's HERO_SHOT_BUDGET_USD would be exceeded. Any failure keeps the normal scene.
Note (Dec 2026): the Veo 3.1 previews were shut down in the Gemini API on 22 Oct 2026; Omni replaced them.
"""

from __future__ import annotations

import base64
import logging
import math
import subprocess
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
MIN_S, MAX_S = 3, 15
EARLY_SCENES = 3


def enabled(settings) -> bool:
    return bool(settings.hero_shots > 0 and settings.gemini_api_key and settings.hero_shot_model)


def eligible(scene, index: int) -> bool:
    """An early scene with characters or action in view and nobody speaking."""
    if index >= EARLY_SCENES:
        return False
    if any(actor.talking for actor in scene.actors) or any(line.speaker != "narrator" for line in scene.lines):
        return False
    return bool(scene.actors or scene.props or scene.action_description)


def seconds_for(frames: int, fps: int) -> int:
    return max(MIN_S, min(MAX_S, math.ceil(frames / max(1, fps))))


def price(settings, seconds: int) -> float:
    return round(seconds * settings.hero_shot_cost_per_second, 4)


def prompt_for(scene) -> str:
    action = (scene.action_description or scene.narration or "").strip()[:400]
    return " ".join((
        "Animate this exact children's cartoon picture. Keep every character's design, colours and the place exactly as drawn;",
        "same flat cartoon style, no new characters, no text.",
        f"What happens: {action}." if action else "Gentle lively motion in the scene.",
        "Smooth natural motion, small camera move. Characters do not speak; mouths stay closed.",
    ))


def request_body(model: str, image_jpeg: bytes, prompt: str, *, seconds: int, aspect: str, resolution: str) -> dict:
    return {
        "model": model,
        "input": [
            {"type": "image", "data": base64.b64encode(image_jpeg).decode(), "mime_type": "image/jpeg"},
            {"type": "text", "text": prompt},
        ],
        "response_format": {"type": "video", "aspect_ratio": aspect, "resolution": resolution, "duration": f"{seconds}s"},
    }


def video_from_response(payload: dict) -> bytes:
    for step in payload.get("steps") or []:
        if not isinstance(step, dict) or step.get("type") != "model_output":
            continue
        for part in step.get("content") or []:
            if isinstance(part, dict) and part.get("type") == "video" and part.get("data"):
                return base64.b64decode(part["data"])
    status = payload.get("status") or "no video in the reply"
    raise RuntimeError(f"The video model returned no video ({status})")


def generate(settings, image_jpeg: bytes, prompt: str, *, seconds: int, aspect: str,
             client: httpx.Client | None = None) -> bytes:
    body = request_body(settings.hero_shot_model, image_jpeg, prompt, seconds=seconds, aspect=aspect,
                        resolution=settings.hero_shot_resolution)
    own = client is None
    client = client or httpx.Client(timeout=settings.hero_shot_timeout_s)
    try:
        response = client.post(URL, headers={"x-goog-api-key": settings.gemini_api_key}, json=body)
    finally:
        if own:
            client.close()
    if response.status_code >= 400:
        raise RuntimeError(f"Video model HTTP {response.status_code}: {response.text[:200]}")
    return video_from_response(response.json())


def fit_command(ffmpeg: str, source: Path, out: Path, *, width: int, height: int, frames: int, fps: int,
                encoder_args: list[str]) -> list[str]:
    """Scale/crop to the frame, hold the last frame if the clip is short, cut to the scene, no audio."""
    vf = (f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},fps={fps},"
          f"tpad=stop_mode=clone:stop_duration=2")
    return [ffmpeg, "-y", "-loglevel", "error", "-i", str(source), "-vf", vf, "-frames:v", str(frames), "-an",
            *encoder_args, "-pix_fmt", "yuv420p", str(out)]


def make_hero_clip(settings, ffmpeg: str, clip: Path, scene, *, frames: int, fps: int, width: int, height: int,
                   work: Path, index: int, encoder_args: list[str], client=None) -> Path:
    """Write the hero version of a rendered scene clip; returns its path (the caller swaps it in)."""
    from app.modules.video_rendering.picture_check import frame_jpeg

    start = frame_jpeg(ffmpeg, clip, 0.05, width=min(width, 1080))
    if not start:
        raise RuntimeError("Could not read the scene's first frame")
    seconds = seconds_for(frames, fps)
    raw = generate(settings, start, prompt_for(scene), seconds=seconds, aspect="9:16" if height >= width else "16:9",
                   client=client)
    source = work / f"hero-{index}-raw.mp4"
    source.write_bytes(raw)
    out = work / f"hero-{index}.mp4"
    subprocess.run(fit_command(ffmpeg, source, out, width=width, height=height, frames=frames, fps=fps,
                               encoder_args=encoder_args), check=True, capture_output=True, timeout=300)
    return out
