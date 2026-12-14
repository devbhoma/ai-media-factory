"""Dedicated Motion Graphics Engine (animated geometric worlds, waves, diagrams, opt-in typography)."""

from __future__ import annotations

import math
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from app.modules.video_rendering.encoder import h264_args
from app.modules.image_generation.service import load_font, wrap_text
from app.modules.video_rendering.overlays import apply_overlays
from app.modules.video_types.presets import RenderConfig
from app.schemas.script import Scene


def render_motion_graphic_scene(
    *,
    ffmpeg: str,
    out_path: Path,
    scene: Scene,
    frames: int,
    config: RenderConfig,
    title_text: str = "",
    hook_banner: str = "",
    episode_start_s: float = 0.0,
) -> None:
    """Render an animated motion graphics scene with geometric animation & strictly opt-in text."""
    w, h, fps = config.width, config.height, config.fps
    resolved_title = title_text or hook_banner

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
            t = f / max(1, fps)
            pop = min(1.0, (f / max(1, int(fps * 0.25))))
            ease_pop = 1.0 - (1.0 - pop) ** 3

            frame = Image.new("RGB", (w, h), (14, 18, 28))
            draw = ImageDraw.Draw(frame)

            # Animated geometric grid
            shift = int((f * 2.5) % 80)
            for gx in range(-80, w + 80, 80):
                draw.line([(gx + shift, 0), (gx + shift, h)], fill=(24, 32, 48), width=2)
            for gy in range(-80, h + 80, 80):
                draw.line([(0, gy + shift), (w, gy + shift)], fill=(24, 32, 48), width=2)

            # Concentric animated orbital rings & data nodes
            cx, cy = w // 2, int(h * 0.46)
            for ring_i, col in enumerate(((56, 189, 248), (245, 158, 11), (168, 85, 247))):
                rad = int(min(w, h) * (0.14 + ring_i * 0.09) * (0.65 + 0.35 * ease_pop))
                draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), outline=col, width=4)
                ang = t * (1.2 + ring_i * 0.5) * (1 if ring_i % 2 == 0 else -1)
                nx = cx + math.cos(ang) * rad
                ny = cy + math.sin(ang) * rad
                draw.ellipse((nx - 12, ny - 12, nx + 12, ny + 12), fill=col)

            # Animated equalizer / visual bars near lower third
            bar_count = 11
            bar_span = int(w * 0.64)
            bar_start = (w - bar_span) // 2
            bar_w = max(8, bar_span // (bar_count * 2))
            for bi in range(bar_count):
                bh = int(30 + abs(math.sin(t * 4.5 + bi * 0.6)) * (h * 0.09) * ease_pop)
                bx = bar_start + bi * (bar_span // bar_count)
                by = int(h * 0.72)
                draw.rounded_rectangle((bx, by - bh, bx + bar_w, by), radius=6, fill=(230, 92, 50))

            # Top accent bar & progress sweep
            draw.rectangle((0, 0, w, 14), fill=(230, 92, 50))
            draw.rectangle((0, h - 12, int(w * pct), h), fill=(56, 189, 248))

            # Render concise card text ONLY if show_on_screen_text is explicitly enabled
            if config.show_on_screen_text and (scene.on_screen_text or "").strip():
                headline = scene.on_screen_text.strip()
                font = load_font(max(38, int(w * 0.072)), headline)
                lines = wrap_text(draw, headline, font, int(w * 0.78), 3)
                text = "\n".join(lines)
                l, top, r, b = draw.multiline_textbbox((0, 0), text, font=font, spacing=14)
                tx = w / 2 - (r + l) / 2
                ty = cy - (b - top) / 2 + int((1.0 - ease_pop) * 44)
                draw.rounded_rectangle((tx + l - 30, ty + top - 20, tx + r + 30, ty + b + 20), radius=20, fill=(10, 14, 22))
                draw.multiline_text((tx, ty), text, font=font, fill=(255, 250, 244), align="center", spacing=14)

            # Unified optional subtitles / title overlays
            apply_overlays(
                frame,
                config=config,
                subtitle_text=scene.narration,
                title_text=resolved_title,
                on_screen_text="",
                elapsed_episode_s=episode_start_s + t,
                scene_pct=pct,
            )
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
        stderr = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
        if proc.wait(timeout=180) != 0:
            raise RuntimeError(stderr[-600:] or "Motion graphics ffmpeg encode failed")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
