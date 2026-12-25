"""The 16:9 thumbnail: the characters at an expressive moment, with the title.

Drawn formats (doodle, toon, puppet) are drawn again as one wide frame, so nobody is cut off and no caption
is in the picture. Other formats use a picture of the video; a tall one stands beside the title, because a wide
cut out of it loses somebody's head. The title goes through FFmpeg's drawtext,
because Pillow here cannot shape Hindi (see word_captions).
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from app.modules.image_generation.service import _palette, cover
from app.modules.video_rendering import word_captions

WIDTH, HEIGHT = 1280, 720
TALL = (1080, 1920)  # the cover of a Short: YouTube cuts a wide one down to a strip from its middle
DRAWN = {"2d_puppet", "cartoon_2d", "storybook", "block_world"}
CLOSER = 4 / 3  # drawn frames are made this much larger and cropped to the characters
MARGIN = 48
PERSON = 120  # half the width a standing person needs in a drawn frame
SIZE = 76  # of the title; longer lines are scaled down to fit
ONE_LINE = 26  # characters
PANEL = 540  # width of a tall picture beside the title: its upper three quarters
PANEL_LINE = 15  # characters of a title line beside the picture, and on a tall cover
STRONG = {"shocked": 3, "surprised": 3, "angry": 3, "scared": 3, "crying": 3, "laughing": 3, "excited": 2, "worried": 2,
          "confused": 2, "sad": 2, "happy": 1, "proud": 1}


def best_scenes(scenes) -> list[int]:
    """Scene numbers, best first: two or three people in the picture, with strong faces."""

    def score(index: int) -> float:
        actors = scenes[index].actors
        people = {0: -5, 1: 0, 2: 3, 3: 3}.get(len(actors), 1)
        faces = sum(sorted((STRONG.get(a.expression or "", 0) for a in actors), reverse=True)[:3])
        return people + faces - index * 0.01  # the earlier of two equal scenes: it gives away less

    return sorted(range(len(scenes)), key=score, reverse=True)


def drawn_size(tall: bool = False) -> tuple[int, int]:
    return TALL if tall else (int(WIDTH * CLOSER) // 2 * 2, int(HEIGHT * CLOSER) // 2 * 2)


def _clean(config, width: int, height: int):
    return config.model_copy(update={"width": width, "height": height, "show_subtitles": False, "show_title": False,
                                     "show_on_screen_text": False, "caption_band": "bottom"})


def _widest_shot(scene, scene_index: int, frames: int, config, cast: dict):
    """The shot that shows the most of the scene: the lowest zoom."""

    from app.modules.video_rendering.engines.puppet_2d import scene_shots

    return min(scene_shots(scene, scene_index, frames, config, cast), key=lambda s: max(s.begin.zoom, s.finish.zoom))


def _everybody_inside(parsed, scene_index: int, config) -> bool:
    """Whether the scene's widest shot has every character whole in a tall picture."""

    scene = parsed.scenes[scene_index]
    clean = _clean(config, *TALL)
    shot = _widest_shot(scene, scene_index, max(1, round(scene.duration_seconds * clean.fps)), clean, {c.id: c for c in parsed.characters})
    camera, zoom = (shot.begin.x + shot.finish.x) / 2, (shot.begin.zoom + shot.finish.zoom) / 2
    spots = [x for actor in scene.actors for x in (actor.x, actor.target_x) if x is not None]
    return bool(spots) and all(0.14 <= 0.5 + (x - camera) * zoom <= 0.86 for x in spots)


def drawn_frame(parsed, scene_index: int, config, *, background: Path | None, cartoon_mode: bool = False,
                sprites=None, toon_heads=None, toon_style: str = "toon", tall: bool = False) -> Image.Image | None:
    """One frame of a drawn scene without captions or titles: the characters large, the wall above them free."""

    from app.modules.video_rendering.engines.puppet_2d import build_stage_background, render_puppet_scene

    scene = parsed.scenes[scene_index]
    full_w, full_h = drawn_size(tall)
    wide = _clean(config, full_w, full_h)
    cast = {spec.id: spec for spec in parsed.characters}
    frames = max(1, round(scene.duration_seconds * wide.fps))
    place = next((b for b in parsed.stage_backgrounds if b.id == scene.background_id), None) or (
        parsed.stage_backgrounds[0] if parsed.stage_backgrounds else None)
    shot = _widest_shot(scene, scene_index, frames, wide, cast)
    pictures = render_puppet_scene(
        ffmpeg="", out_path=Path("unused.mp4"), scene=scene, scene_index=scene_index, frames=frames, config=wide, cast=cast,
        stage_bg=build_stage_background(full_w, full_h, place, custom_image=background), bg_spec=place,
        cartoon_mode=cartoon_mode, background_image=background, capture=[min(frames - 1, (shot.start + shot.end) // 2)],
        sprites=sprites, toon_heads=toon_heads, toon_style=toon_style,
    )
    if not pictures:
        return None
    if tall:
        return pictures[0].convert("RGB")
    spots = [actor.x for actor in scene.actors] or [0.5]
    if (max(spots) - min(spots)) * full_w > WIDTH - 2 * PERSON:  # too far apart for the closer crop: everybody, a little smaller
        return pictures[0].convert("RGB").resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
    left = int((min(spots) + max(spots)) / 2 * full_w - WIDTH / 2)
    left = max(0, min(full_w - WIDTH, left))
    return pictures[0].convert("RGB").crop((left, full_h - HEIGHT, left + WIDTH, full_h))


def title_lines(title: str) -> list[str]:
    """The title as one line, or two of about the same length (a break after ":" or "!" wins when it is near the middle)."""

    words = title.split()
    text = " ".join(words)
    if len(text) <= ONE_LINE or len(words) < 2:
        return [text] if text else []

    def uneven(cut: int) -> float:
        first, second = " ".join(words[:cut]), " ".join(words[cut:])
        inside_quotes = first.count("'") % 2 or first.count('"') % 2
        return abs(len(first) - len(second)) - (12 if first[-1] in ":!?।," else 0) + (30 if inside_quotes else 0)

    cut = min(range(1, len(words)), key=uneven)
    return [" ".join(words[:cut]), " ".join(words[cut:])]


def _short_lines(title: str) -> list[str]:
    """The title in short lines of about the same length, for the space beside a tall picture."""

    words = title.split()
    count = min(5, max(1, round(len(" ".join(words)) / PANEL_LINE)))
    lines: list[str] = []
    while words:
        left = count - len(lines)
        if left <= 1:
            lines.append(" ".join(words))
            break
        target = len(" ".join(words)) / left
        take = min(range(1, len(words) + 1), key=lambda n: abs(len(" ".join(words[:n])) - target))
        lines.append(" ".join(words[:take]))
        words = words[take:]
    return lines


def _beside(picture: Image.Image) -> Image.Image:
    """A tall picture large on the right, over a dark, blurred copy of itself."""

    picture = picture.convert("RGB")
    back = ImageEnhance.Brightness(cover(picture, (WIDTH, HEIGHT)).filter(ImageFilter.GaussianBlur(40))).enhance(0.4)
    tall = picture.resize((PANEL, max(HEIGHT, round(picture.height * PANEL / picture.width))), Image.Resampling.LANCZOS)
    back.paste(tall.crop((0, 0, PANEL, HEIGHT)), (WIDTH - PANEL, 0))
    return back


def picture_title(title: str) -> str:
    """The title as it goes on a picture: without the show's name after "|" and without emoji, which the caption font cannot draw."""

    short = "".join(c for c in title.split("|")[0] if not (ord(c) >= 0x1F000 or 0x2600 <= ord(c) <= 0x27BF or ord(c) == 0xFE0F))
    return " ".join(short.split()) or title


def make_thumbnail(ffmpeg: str, path: Path, title: str, picture: Image.Image | Path | None, font: str = "",
                   *, title_on_top: bool = False) -> None:
    """The picture as 1280x720 with the title in one or two big lines, at the bottom or on the wall above the characters.

    A tall picture keeps its people whole: it stands on the right, and the title is on the left."""

    if isinstance(picture, Path):
        picture = Image.open(picture) if picture.is_file() else None
    beside = picture is not None and picture.height * PANEL >= picture.width * HEIGHT
    if beside:
        image = _beside(picture)
    else:
        image = cover(picture, (WIDTH, HEIGHT)) if picture is not None else Image.new("RGB", (WIDTH, HEIGHT), _palette(title)[0])
    lines, fonts = _short_lines(title) if beside else title_lines(title), word_captions.caption_fonts(font)
    room = WIDTH - PANEL if beside else WIDTH
    if lines and fonts:
        jobs = [word_captions._Job(line, word_captions.HIGHLIGHT if number and number >= len(lines) // 2 else word_captions.WHITE, SIZE + 14 if beside else SIZE, 9)
                for number, line in enumerate(lines)]
        with tempfile.TemporaryDirectory() as folder:
            drawn = word_captions.render_sprites(ffmpeg, jobs, fonts, Path(folder))
        sprites = [drawn[job] for job in jobs]
        scale = min(1.0, (room - 2 * MARGIN) / max(sprite.width for sprite in sprites))
        if scale < 1:
            sprites = [s.resize((max(1, int(s.width * scale)), max(1, int(s.height * scale))), Image.Resampling.LANCZOS) for s in sprites]
        gap = 5
        height = sum(s.height for s in sprites) + gap * (len(sprites) - 1)
        top = (HEIGHT - height) // 2 if beside else 14 if title_on_top else HEIGHT - 24 - height
        image = (image if title_on_top or beside else _darken_below(image, top - 50)).convert("RGBA")
        for sprite in sprites:
            image.alpha_composite(sprite, ((room - sprite.width) // 2, top))
            top += sprite.height + gap
        image = image.convert("RGB")
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="JPEG", quality=90)


def make_cover(ffmpeg: str, path: Path, title: str, picture: Image.Image | Path | None, font: str = "",
               *, title_on_top: bool = False) -> None:
    """The tall cover of a Short: the picture with the title in short lines above the characters, or low on a painting."""

    if isinstance(picture, Path):
        picture = Image.open(picture) if picture.is_file() else None
    image = cover(picture, TALL) if picture is not None else Image.new("RGB", TALL, _palette(title)[0])
    lines, fonts = _short_lines(title), word_captions.caption_fonts(font)
    if lines and fonts:
        jobs = [word_captions._Job(line, word_captions.HIGHLIGHT if number and number >= len(lines) // 2 else word_captions.WHITE, 124, 14)
                for number, line in enumerate(lines)]
        with tempfile.TemporaryDirectory() as folder:
            drawn = word_captions.render_sprites(ffmpeg, jobs, fonts, Path(folder))
        sprites = [drawn[job] for job in jobs]
        scale = min(1.0, (TALL[0] - 120) / max(sprite.width for sprite in sprites),
                    (500 if title_on_top else 760) / sum(sprite.height for sprite in sprites))  # heads start about there
        if scale < 1:
            sprites = [s.resize((max(1, int(s.width * scale)), max(1, int(s.height * scale))), Image.Resampling.LANCZOS) for s in sprites]
        height = sum(s.height for s in sprites)
        top = 110 if title_on_top else TALL[1] - 230 - height  # clear of what YouTube writes at the bottom
        image = (image if title_on_top else _darken_below(image, top - 160)).convert("RGBA")
        for sprite in sprites:
            image.alpha_composite(sprite, ((TALL[0] - sprite.width) // 2, top))
            top += sprite.height
        image = image.convert("RGB")
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="JPEG", quality=90)


def cover_path(thumbnail: Path) -> Path:
    """Where the tall cover that belongs to a thumbnail is kept."""

    return thumbnail.with_name(f"{thumbnail.stem}-short.jpg")


def for_youtube(thumbnail: str | None) -> str | None:
    """The file to send: the tall cover of a Short when there is one. A picture the owner chose has none and goes as it is."""

    if thumbnail and (tall := cover_path(Path(thumbnail))).is_file():
        return str(tall)
    return thumbnail


def _darken_below(image: Image.Image, top: int) -> Image.Image:
    """A soft dark fade behind the title, so it reads on any picture."""

    shade = Image.new("L", image.size, 0)
    draw = ImageDraw.Draw(shade)
    width, height = image.size
    span = max(1, height - top)
    for y in range(max(0, top), height):
        draw.line((0, y, width, y), fill=int(185 * min(1.0, (y - top) / (span * 0.45))))
    return Image.composite(Image.new("RGB", image.size, (14, 14, 20)), image, shade)


def _block_frame(parsed, index: int, size: tuple[int, int]) -> Image.Image:
    """The block-world scene drawn again at this shape, everybody in it and room for the title on top."""

    from app.modules.video_rendering import block_world
    from app.modules.video_rendering.block_world import director

    scene = parsed.scenes[index]
    place = next((b for b in parsed.stage_backgrounds if b.id == scene.background_id), None) or (parsed.stage_backgrounds or [None])[0]
    plan = director.scene_plan(scene, cast={c.id: c for c in parsed.characters}, background=place, frames=90, fps=30, width=size[0], height=size[1],
                               sizes=director.sizes_before(parsed.scenes, index), seed=str(index), headroom=True)
    return block_world.stills(plan, [2.7])[0]


def drawn_thumbnail(ffmpeg: str, path: Path, parsed, config, engine_of, background_of, *, sprites=None, toon_heads=None,
                    toon_style: str = "toon", font: str = "", tall: bool = False) -> bool:
    """The thumbnail of a drawn video from its best scene. False when no scene is drawn (nothing is written).

    engine_of(scene) names the scene's engine; background_of(scene, width, height) gives its painted place, or None."""

    size = drawn_size(tall)
    order = best_scenes(parsed.scenes)
    if any(engine_of(parsed.scenes[index]) == "block_world" for index in order):  # somebody giant or tiny is the best picture
        order.sort(key=lambda index: not any(e.kind in {"grow", "shrink"} for e in parsed.scenes[index].effects))
    elif tall:  # the sides are close: scenes that show everybody whole go first
        order.sort(key=lambda index: not _everybody_inside(parsed, index, config))
    for index in order:
        scene = parsed.scenes[index]
        engine = engine_of(scene)
        if engine not in DRAWN or not scene.actors:
            continue
        frame = _block_frame(parsed, index, size) if engine == "block_world" else drawn_frame(parsed, index, config, background=background_of(scene, *size) if engine == "storybook" else None,
                            cartoon_mode=engine == "cartoon_2d", sprites=sprites, toon_heads=toon_heads, toon_style=toon_style, tall=tall)
        if frame is not None:
            (make_cover if tall else make_thumbnail)(ffmpeg, path, picture_title(parsed.title), frame, font, title_on_top=True)
            return True
    return False
