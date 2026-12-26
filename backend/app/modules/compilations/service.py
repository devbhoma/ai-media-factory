"""Long-form compilations: one 16:9 video made from a series' finished Shorts.

Each Short is placed in the middle of a blurred, widened copy of itself (no black bars), with a short
title card before it. The description gets YouTube chapters (0:00 ...) so viewers can jump between
episodes. The result is its own long-form episode (topic + script + episode rows, format "long"), so it
goes through the same approval, calendar and upload as everything else, and stays out of Shorts lists.

Rendering takes a few minutes of FFmpeg work; it runs in the background like a normal render.
"""

from __future__ import annotations

import logging
import subprocess
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw
from sqlalchemy import select

from app.core.config import ensure_storage
from app.core.errors import AppError
from app.core.tenant import ai_settings
from app.core.time import utcnow
from app.models import Episode, Script, Series, TopicIdea
from app.modules.video_rendering.encoder import h264_args
from app.modules.work.context import checkpoint, progress as work_progress

logger = logging.getLogger(__name__)

WIDTH, HEIGHT, FPS = 1920, 1080, 30
CARD_SECONDS = 2.0
MIN_EPISODES = 3
MAX_EPISODES = 20
FINISHED = ("qc_passed", "approved_for_upload", "uploaded_private", "unlisted", "scheduled", "public", "published")


def candidates(db, channel, series_id: uuid.UUID) -> list[dict]:
    """Finished Shorts of the series with a video file, oldest first."""

    rows = db.execute(
        select(Episode, Script.title)
        .join(Script, Script.id == Episode.script_id)
        .join(TopicIdea, TopicIdea.id == Episode.topic_id)
        .where(Episode.channel_id == channel.id, TopicIdea.series_id == series_id, Episode.format == "short",
               Episode.state.in_(FINISHED))
        .order_by(Episode.created_at.asc())
    ).all()
    out = []
    for episode, title in rows:
        if episode.video_path and Path(episode.video_path).is_file():
            out.append({"episode_id": str(episode.id), "title": title or "", "duration_seconds": episode.duration_seconds,
                        "published": bool(episode.youtube_video_id)})
    return out


def chapter_stamp(seconds: float) -> str:
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def chapters(titles: list[str], durations: list[float]) -> str:
    lines, at = [], 0.0
    for title, duration in zip(titles, durations):
        lines.append(f"{chapter_stamp(at)} {title}")
        at += CARD_SECONDS + duration
    return "\n".join(lines)


def texts_for(series: Series, language: str, count: int) -> tuple[str, str]:
    if language == "hi":
        return f"{series.name} | {count} कहानियाँ एक साथ", f"{series.name} की {count} कहानियाँ, एक के बाद एक।"
    return f"{series.name} | {count} stories in one", f"{count} episodes of {series.name}, back to back."


def start_compilation(db, channel, series_id: uuid.UUID, episode_ids: list[str] | None = None) -> Episode:
    """Create the long-form topic, script and episode rows; the caller runs `render_compilation` in the background."""

    from app.modules.channels.service import narration_language

    series = db.get(Series, series_id)
    if series is None or series.channel_id != channel.id:
        raise AppError("Series not found", 404)
    available = {c["episode_id"]: c for c in candidates(db, channel, series_id)}
    chosen = [available[e] for e in (episode_ids or list(available)) if e in available][:MAX_EPISODES]
    if len(chosen) < MIN_EPISODES:
        raise AppError(f"A long video needs at least {MIN_EPISODES} finished Shorts of this series "
                       f"({len(available)} ready).", 422)
    language = series.language or narration_language(channel)
    title, intro = texts_for(series, language, len(chosen))
    topic = TopicIdea(
        channel_id=channel.id, series_id=series.id, cluster_key=f"compilation-{uuid.uuid4().hex[:12]}",
        title=title, angle=intro, series=(series.pillar or "stories")[:40], format_hint="long", status="compilation",
        source_urls=[], latest_score=0, latest_breakdown={"source": "compilation"},
    )
    db.add(topic)
    db.flush()
    payload = {
        "title": title[:100], "description": intro, "tags": [series.name][:1], "format": "long",
        "compilation": {"series_id": str(series.id), "episodes": [c["episode_id"] for c in chosen],
                        "titles": [c["title"] for c in chosen]},
    }
    script = Script(channel_id=channel.id, topic_id=topic.id, status="approved", title=title[:100], narration="",
                    payload=payload, video_type="compilation", facts_acknowledged=True)
    db.add(script)
    db.flush()
    episode = Episode(channel_id=channel.id, script_id=script.id, topic_id=topic.id, state="rendering", format="long",
                      video_type="compilation", render_started_at=utcnow())
    db.add(episode)
    db.commit()
    db.refresh(episode)
    return episode


def title_card(text: str, number: int, out: Path) -> Path:
    """A dark card with the episode number and title. Text is shaped by FFmpeg (HarfBuzz): Pillow here
    cannot shape Devanagari and drew vowel signs in the wrong place."""

    image = Image.new("RGB", (WIDTH, HEIGHT), (18, 20, 28))
    lines = _shaped_lines(text, out.parent)
    if lines is None:
        return _plain_title_card(image, text, number, out)
    number_sprite, line_sprites = lines(str(number), (250, 204, 21), 48), None
    for count in (1, 2, 3):
        line_sprites = [lines(part, (245, 245, 245), 86) for part in _split_words(text, count)]
        if max(sprite.width for sprite in line_sprites) <= WIDTH - 360:
            break
    image.paste(number_sprite, (WIDTH // 2 - number_sprite.width // 2, HEIGHT // 2 - 120 - number_sprite.height // 2),
                number_sprite)
    y = HEIGHT // 2 - 30
    for sprite in line_sprites:
        if sprite.width > WIDTH - 200:
            sprite = sprite.resize((WIDTH - 200, max(1, sprite.height * (WIDTH - 200) // sprite.width)))
        image.paste(sprite, (WIDTH // 2 - sprite.width // 2, y - sprite.height // 2), sprite)
        y += 104
    image.save(out, format="PNG")
    return out


def _split_words(text: str, count: int) -> list[str]:
    """`text` in `count` lines of roughly equal length, broken between words."""

    words = text.split()
    if count <= 1 or len(words) < 2:
        return [text]
    target = len(text) / count
    lines, current = [], []
    for word in words:
        if current and len(" ".join(current + [word])) > target and len(lines) < count - 1:
            lines.append(" ".join(current))
            current = []
        current.append(word)
    lines.append(" ".join(current))
    return lines


def _shaped_lines(text: str, work: Path):
    """A function drawing one shaped line as an RGBA sprite, or None when no caption font is installed."""

    from app.modules.video_rendering import word_captions

    fonts = word_captions.caption_fonts()
    if not fonts:
        return None
    ffmpeg = ai_settings().resolved_ffmpeg
    folder = work / f"card-text-{uuid.uuid4().hex[:8]}"

    def draw(line: str, colour, size: int) -> Image.Image:
        job = word_captions._Job(line, colour, size, max(2, size // 30))
        return word_captions.render_sprites(ffmpeg, [job], fonts, folder)[job]

    return draw


def _plain_title_card(image: Image.Image, text: str, number: int, out: Path) -> Path:
    from app.modules.image_generation.service import load_font, wrap_text

    draw = ImageDraw.Draw(image)
    big = load_font(86, text)
    small = load_font(48, "")
    draw.text((WIDTH // 2, HEIGHT // 2 - 120), f"{number}", font=small, fill=(250, 204, 21), anchor="mm")
    y = HEIGHT // 2 - 30
    for line in wrap_text(draw, text, big, WIDTH - 360, 3):
        draw.text((WIDTH // 2, y), line, font=big, fill=(245, 245, 245), anchor="mm")
        y += 104
    image.save(out, format="PNG")
    return out


def card_command(ffmpeg: str, card: Path, out: Path) -> list[str]:
    return [ffmpeg, "-y", "-loglevel", "error", "-loop", "1", "-t", str(CARD_SECONDS), "-i", str(card),
            "-f", "lavfi", "-t", str(CARD_SECONDS), "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
            "-vf", f"scale={WIDTH}:{HEIGHT},fps={FPS},format=yuv420p", *h264_args(ffmpeg),
            "-c:a", "aac", "-b:a", "160k", "-shortest", str(out)]


def widen_command(ffmpeg: str, source: Path, out: Path) -> list[str]:
    """A vertical Short centred on a blurred, darkened copy of itself, 1920x1080, same audio."""
    graph = (
        f"[0:v]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT},boxblur=24:2,"
        f"eq=brightness=-0.12[bg];"
        f"[0:v]scale=-2:{HEIGHT}[fg];"
        f"[bg][fg]overlay=(W-w)/2:0,fps={FPS},format=yuv420p[v];"
        f"[0:a]aresample=48000,aformat=channel_layouts=stereo[a]"
    )
    return [ffmpeg, "-y", "-loglevel", "error", "-i", str(source), "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
            *h264_args(ffmpeg), "-c:a", "aac", "-b:a", "160k", str(out)]


def render_compilation(episode_id: str) -> None:
    """Background job: build the long video, then mark the episode ready for approval (or failed)."""

    from app.core.db import get_session
    from app.core.tenant import bind_channel_id
    from app.modules.video_rendering.probe import probe_duration, probe_media

    db = get_session()
    try:
        episode = db.get(Episode, uuid.UUID(episode_id))
        if episode is None:
            return
        bind_channel_id(db, episode.channel_id)
        settings = ai_settings()
        ffmpeg, ffprobe = settings.resolved_ffmpeg, settings.resolved_ffprobe
        script = db.get(Script, episode.script_id)
        info = (script.payload or {}).get("compilation") or {}
        try:
            sources = []
            for raw_id in info.get("episodes") or []:
                source = db.get(Episode, uuid.UUID(raw_id))
                if source and source.video_path and Path(source.video_path).is_file():
                    sources.append(source)
            if len(sources) < MIN_EPISODES:
                raise RuntimeError("Some of the chosen Shorts no longer have a video file")
            titles = (info.get("titles") or [])[:len(sources)]
            root = ensure_storage()
            with TemporaryDirectory(dir=root / "work" if (root / "work").is_dir() else None) as tmp:
                work = Path(tmp)
                parts, durations = [], []
                for number, (source, title) in enumerate(zip(sources, titles), start=1):
                    checkpoint()
                    work_progress("Joining the Shorts", 90 * (number - 1) / len(sources), f"video {number} of {len(sources)}")
                    card = work / f"card-{number}.mp4"
                    subprocess.run(card_command(ffmpeg, title_card(title, number, work / f"card-{number}.png"), card),
                                   check=True, capture_output=True, timeout=120)
                    wide = work / f"ep-{number}.mp4"
                    subprocess.run(widen_command(ffmpeg, Path(source.video_path), wide), check=True, capture_output=True,
                                   timeout=900)
                    parts += [card, wide]
                    durations.append(probe_duration(ffprobe, wide))
                    # Progress keeps the stuck-work sweeper from treating a long build as dead.
                    episode.render_progress = {"phase": "compilation", "completed": number, "total": len(sources)}
                    episode.updated_at = utcnow()
                    db.commit()
                checkpoint()
                work_progress("Finishing the long video", 90)
                manifest = work / "parts.txt"
                manifest.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
                out = root / "rendered" / f"{episode.id}.mp4"
                out.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(manifest),
                                "-c", "copy", "-movflags", "+faststart", str(out)], check=True, capture_output=True,
                               timeout=600, cwd=work)
            probe = probe_media(ffprobe, ffmpeg, out)
            thumb = root / "thumbnails" / f"{episode.id}.jpg"
            thumb.parent.mkdir(parents=True, exist_ok=True)
            from app.modules.video_rendering.thumbnail import make_thumbnail

            first_thumb = next((Path(s.thumbnail_path) for s in sources if s.thumbnail_path and Path(s.thumbnail_path).is_file()), None)
            make_thumbnail(ffmpeg, thumb, script.title, first_thumb)
            payload = dict(script.payload or {})
            payload["description"] = f"{payload.get('description', '')}\n\n{chapters(titles, durations)}".strip()
            script.payload = payload
            failures = []
            if probe.width != WIDTH or probe.height != HEIGHT:
                failures.append(f"Resolution must be {WIDTH}x{HEIGHT}.")
            if not probe.has_audio:
                failures.append("Audio track is missing.")
            episode.video_path, episode.thumbnail_path = str(out), str(thumb)
            episode.duration_seconds = probe.duration
            episode.qc_report = {"passed": not failures, "failures": failures,
                                 "compilation": {"episodes": len(sources), "chapters": len(titles)}}
            episode.state = "qc_passed" if not failures else "qc_failed"
            episode.error = "; ".join(failures) or None
        except Exception as exc:
            logger.exception("Compilation %s failed", episode_id)
            episode.state, episode.error = "qc_failed", f"Compilation failed: {str(exc)[:300]}"
        db.commit()
    finally:
        db.close()
