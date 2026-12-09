"""Unified, opt-in overlay engine for Subtitles, Video Titles, and On-Screen Text.

All text overlays remain strictly OFF unless explicitly enabled in RenderConfig.
"""

from __future__ import annotations

from PIL import Image, ImageDraw

from app.modules.image_generation.service import load_font, wrap_text
from app.modules.video_types.presets import RenderConfig


def _hex_rgb(value: str, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    cleaned = (value or "").strip().lstrip("#")
    if len(cleaned) == 6:
        try:
            return int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)
        except ValueError:
            pass
    return fallback


def _position_y(h: int, block_h: int, pos: str) -> int:
    if pos == "top":
        return int(h * 0.08)
    if pos == "middle":
        return int((h - block_h) * 0.5)
    return int(h * 0.84) - block_h


def apply_overlays(
    frame: Image.Image,
    *,
    config: RenderConfig,
    subtitle_text: str = "",
    title_text: str = "",
    on_screen_text: str = "",
    elapsed_episode_s: float = 0.0,
    scene_pct: float = 0.5,
) -> Image.Image:
    """Draw only explicitly enabled overlays (subtitles, title, on-screen text) onto frame."""
    draw_sub = bool(config.show_subtitles and subtitle_text.strip())
    draw_title = bool(config.show_title and title_text.strip() and elapsed_episode_s <= config.title_style.duration_s)
    draw_ost = bool(config.show_on_screen_text and on_screen_text.strip())

    if not (draw_sub or draw_title or draw_ost):
        return frame

    w, h = frame.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # 1. Optional Video Title
    if draw_title:
        ts = config.title_style
        alpha = 1.0
        y_offset = 0
        scale_in = min(1.0, elapsed_episode_s / 0.45) if elapsed_episode_s < 0.45 else 1.0
        fade_out = min(1.0, max(0.0, (ts.duration_s - elapsed_episode_s) / 0.4)) if elapsed_episode_s > ts.duration_s - 0.4 else 1.0
        if ts.animation == "fade":
            alpha = scale_in * fade_out
        elif ts.animation == "slide":
            alpha = fade_out
            y_offset = int((1.0 - scale_in) * -42)
        elif ts.animation == "pop":
            alpha = fade_out
            y_offset = int((1.0 - (1.0 - (1.0 - scale_in) ** 3)) * 28)

        t_color = _hex_rgb(ts.color, (255, 255, 255))
        t_size = max(28, int(w * 0.044))
        font = load_font(t_size, title_text)
        lines = wrap_text(draw, title_text.strip(), font, int(w * 0.80), 2)
        text = "\n".join(lines)
        l, t, r, b = draw.multiline_textbbox((0, 0), text, font=font, spacing=8)
        tw, th = r - l, b - t
        px = w / 2 - (r + l) / 2
        py = _position_y(h, int(th), ts.position) + y_offset
        bg_a = int(205 * max(0.0, min(1.0, alpha)))
        fg_a = int(255 * max(0.0, min(1.0, alpha)))
        draw.rounded_rectangle((px + l - 28, py + t - 16, px + r + 28, py + b + 16), radius=16, fill=(10, 14, 22, bg_a))
        draw.multiline_text((px, py), text, font=font, fill=(*t_color, fg_a), align="center", spacing=8)

    # 2. Optional On-Screen Callout Text
    if draw_ost:
        size = max(30, int(w * 0.048))
        font = load_font(size, on_screen_text)
        lines = wrap_text(draw, on_screen_text.strip(), font, int(w * 0.78), 2)
        text = "\n".join(lines)
        l, t, r, b = draw.multiline_textbbox((0, 0), text, font=font, spacing=10)
        slide_in = min(1.0, scene_pct / 0.14) if scene_pct < 0.14 else 1.0
        px = w / 2 - (r + l) / 2
        py = int(h * (0.20 if draw_sub else 0.74)) - (b - t) + int((1.0 - slide_in) * 20)
        draw.rounded_rectangle((px + l - 24, py + t - 14, px + r + 24, py + b + 14), radius=18, fill=(14, 18, 28, 195))
        draw.multiline_text((px, py), text, font=font, fill=(255, 250, 240, 255), align="center", spacing=10)

    # 3. Optional Subtitles (full style control)
    if draw_sub:
        ss = config.subtitle_style
        scale_factor = w / 1080.0
        size = max(20, int(ss.size * scale_factor))
        font = load_font(size, subtitle_text)
        lines = wrap_text(draw, subtitle_text.strip(), font, int(w * 0.82), 2)
        text = "\n".join(lines)
        l, t, r, b = draw.multiline_textbbox((0, 0), text, font=font, spacing=10)
        bh = int(b - t)
        px = w / 2 - (r + l) / 2
        py = _position_y(h, bh, ss.position)
        fg = _hex_rgb(ss.color, (255, 255, 255))
        outline = _hex_rgb(ss.outline_color, (17, 19, 24))
        bg_alpha = int(255 * max(0.0, min(1.0, ss.bg_opacity)))
        if bg_alpha > 4:
            draw.rounded_rectangle(
                (px + l - 26, py + t - 14, px + r + 26, py + b + 14),
                radius=18,
                fill=(10, 12, 18, bg_alpha),
            )
        # Subtle outline for readability
        for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
            draw.multiline_text((px + dx, py + dy), text, font=font, fill=(*outline, 235), align="center", spacing=10)
        draw.multiline_text((px, py), text, font=font, fill=(*fg, 255), align="center", spacing=10)

    composed = Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")
    frame.paste(composed)
    return frame
