"""Dedicated Image-to-Video Animation Engine (Local 2.5D Multi-Plane Motion + Optional Cloud I2V)."""

from __future__ import annotations

import math
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from app.modules.video_rendering.encoder import h264_args
from app.modules.image_generation.service import cover
from app.modules.video_rendering.overlays import apply_overlays
from app.modules.video_types.presets import RenderConfig
from app.schemas.script import Scene, StageBackground


def _ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 0.5 - 0.5 * math.cos(math.pi * t)


def _draw_25d_atmosphere(frame: Image.Image, weather: str, t: float) -> None:
    """Add real-time 2.5D atmospheric lighting, bokeh, rain, snow, bubbles, or sparks."""
    w, h = frame.size
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    # Volumetric drifting light shaft
    shaft_x = int(w * (0.25 + 0.14 * math.sin(t * 0.9)))
    draw.polygon(
        [(shaft_x, 0), (shaft_x + int(w * 0.24), 0), (shaft_x + int(w * 0.42), h), (shaft_x + int(w * 0.08), h)],
        fill=(255, 244, 212, 22),
    )

    if weather == "rain":
        for i in range(44):
            rx = (i * 89 + int(t * 160)) % w
            ry = (i * 137 + int(t * 680)) % h
            draw.line([(rx, ry), (rx - 9, ry + 32)], fill=(205, 232, 255, 130), width=2)
    elif weather == "snow":
        for i in range(34):
            sx = int((i * 107 + math.sin(t * 2.1 + i) * 32) % w)
            sy = int((i * 149 + t * (85 + (i % 4) * 20)) % h)
            r = 4 + (i % 4) * 2
            draw.ellipse((sx - r, sy - r, sx + r, sy + r), fill=(250, 252, 255, 175))
    elif weather == "bubbles":
        for i in range(18):
            bx = int((i * 127 + math.sin(t * 2.4 + i) * 22) % w)
            by = int(h - ((i * 173 + t * (90 + (i % 3) * 30)) % h))
            r = 6 + (i % 5) * 3
            draw.ellipse((bx - r, by - r, bx + r, by + r), outline=(215, 246, 255, 165), width=2)
    else:
        # Floating cinematic bokeh dust motes / sparks
        for i in range(20):
            mx = int((i * 131 + math.sin(t * 1.4 + i * 1.1) * 44) % w)
            my = int((h - ((i * 157 + t * (42 + (i % 4) * 14)) % h)))
            r = 5 + (i % 5) * 3
            alpha = int(50 + 45 * (0.5 + 0.5 * math.sin(t * 3.0 + i)))
            draw.ellipse((mx - r, my - r, mx + r, my + r), fill=(255, 238, 196, alpha))

    composed = Image.alpha_composite(frame.convert("RGBA"), layer).convert("RGB")
    frame.paste(composed)


def render_image_to_video_scene(
    *,
    ffmpeg: str,
    out_path: Path,
    source_image: Path,
    scene: Scene,
    scene_index: int,
    frames: int,
    config: RenderConfig,
    bg_spec: StageBackground | None = None,
    title_text: str = "",
    episode_start_s: float = 0.0,
) -> None:
    """Bring an original keyframe image to life with 2.5D depth parallax, motion drift & atmospheric FX."""
    w, h, fps = config.width, config.height, config.fps
    canvas_w, canvas_h = int(w * 1.28), int(h * 1.28)
    base = cover(Image.open(source_image), (canvas_w, canvas_h))
    weather = bg_spec.weather if bg_spec else "sparks"

    # Foreground crop slice for subtle 2.5D parallax shift relative to background
    fg_band_y = int(canvas_h * 0.62)
    fg_strip = base.crop((0, fg_band_y, canvas_w, canvas_h))

    command = [
        ffmpeg, "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{w}x{h}", "-r", str(fps), "-i", "pipe:0",
        "-frames:v", str(frames),
        *h264_args(ffmpeg, config.ffmpeg_preset, config.ffmpeg_crf),
        "-pix_fmt", "yuv420p", "-an", str(out_path),
    ]
    proc = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for f in range(frames):
            pct = f / max(frames - 1, 1)
            eased = _ease(pct)
            t = f / max(1, fps)

            # Compose subtle parallax between background and foreground ground plane
            composed_stage = base.copy()
            parallax_dx = int((eased - 0.5) * (canvas_w * 0.055) * (1 if scene_index % 2 == 0 else -1))
            composed_stage.paste(fg_strip, (parallax_dx, fg_band_y))

            # Dynamic camera orbit/breathing curve
            zoom = 1.02 + 0.16 * eased if scene.motion != "zoom_out" else 1.18 - 0.14 * eased
            drift_x = math.sin(t * 1.2 + scene_index) * (canvas_w * 0.014)
            drift_y = math.cos(t * 0.9 + scene_index) * (canvas_h * 0.010)
            cx = canvas_w * (0.47 + 0.06 * eased if scene_index % 2 == 0 else 0.53 - 0.06 * eased) + drift_x
            cy = canvas_h * 0.50 + drift_y

            vw = min(canvas_w, max(64, int(w * 1.18 / zoom)))
            vh = min(canvas_h, max(64, int(h * 1.18 / zoom)))
            left = max(0, min(canvas_w - vw, int(cx - vw / 2)))
            top = max(0, min(canvas_h - vh, int(cy - vh / 2)))
            frame = composed_stage.crop((left, top, left + vw, top + vh)).resize((w, h), Image.Resampling.BILINEAR)

            # Real-time 2.5D atmosphere & volumetric light
            _draw_25d_atmosphere(frame, weather, t + scene_index * 1.5)

            if scene.transition_in == "fade" and f < int(fps * 0.25):
                fade_a = _ease(f / max(1, int(fps * 0.25)))
                frame = Image.blend(Image.new("RGB", (w, h), (10, 12, 18)), frame, fade_a)

            apply_overlays(
                frame,
                config=config,
                subtitle_text=scene.narration,
                title_text=title_text,
                on_screen_text=scene.on_screen_text,
                elapsed_episode_s=episode_start_s + t,
                scene_pct=pct,
            )
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
        stderr = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
        if proc.wait(timeout=180) != 0:
            raise RuntimeError(stderr[-600:] or "Image-to-video ffmpeg encode failed")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
