"""Thumbnails show the characters, with a title that Hindi readers can read."""

from types import SimpleNamespace

from PIL import Image, ImageChops

from app.core.config import get_settings
from app.modules.image_generation.storybook import painted_background
from app.modules.video_rendering import thumbnail
from app.modules.video_types import default_render_config
from app.schemas.script import CharacterSpec, StageBackground


def _scene(*actors):
    return SimpleNamespace(actors=[SimpleNamespace(expression=e) for e in actors])


def test_the_scene_with_people_and_strong_faces_wins():
    scenes = [_scene(), _scene("happy"), _scene("neutral", "neutral"), _scene("shocked", "angry"), _scene("shocked", "angry")]
    assert thumbnail.best_scenes(scenes)[0] == 3
    assert thumbnail.best_scenes(scenes)[-1] == 0


def test_title_breaks_near_the_middle_and_never_inside_quotes():
    assert thumbnail.title_lines("छोटा शीर्षक!") == ["छोटा शीर्षक!"]
    assert thumbnail.title_lines("पापा का 'मैं ठीक कर दूँगा': जब किचन बना स्विमिंग पूल!")[0].endswith(":")
    assert all(line.count("'") % 2 == 0 for line in thumbnail.title_lines("बंटी का 'स्टडी मोड' और बोटू का सच!"))
    assert thumbnail.title_lines("") == []


def test_a_drawn_video_gets_its_characters_and_not_an_empty_room(tmp_path):
    from app.schemas.script import ActorBeat, Scene

    place = StageBackground(id="room", theme="modern_room", description="living room", elements=["sofa"])
    scene = Scene(narration="अरे!", visual_prompt="two people in a room", on_screen_text="अरे", duration_seconds=3, background_id="room",
                  actors=[ActorBeat(character_id="a", x=0.35, expression="shocked"), ActorBeat(character_id="b", x=0.65, expression="angry")])
    parsed = SimpleNamespace(title="पापा का क्रिकेट कोच और बोटू का 'एक्शन'!", scenes=[scene], stage_backgrounds=[place],
                             characters=[CharacterSpec(id="a", name="A", rig_type="child"), CharacterSpec(id="b", name="B", rig_type="human")])

    def room(_scene, width, height):
        return painted_background(None, place, tmp_path, width=width, height=height, seed_key="x", source="flat_stage")

    out = tmp_path / "thumb.jpg"
    config = default_render_config({}, video_type="storybook")
    assert thumbnail.drawn_thumbnail(get_settings().resolved_ffmpeg, out, parsed, config, lambda s: "storybook", room, toon_heads=("bean",))
    picture = Image.open(out).convert("RGB")
    assert picture.size == (1280, 720)
    empty = Image.open(room(None, 1280, 720)).convert("RGB").resize((1280, 720))
    lower = (0, 300, 1280, 720)
    changed = ImageChops.difference(picture.crop(lower), empty.crop(lower)).convert("L").point(lambda v: 255 if v > 60 else 0)
    assert changed.histogram()[255] > 20_000  # people, not an empty room
    assert thumbnail.drawn_thumbnail(get_settings().resolved_ffmpeg, out, parsed, config, lambda s: "storybook", room, toon_heads=("bean",), tall=True)
    assert Image.open(out).size == thumbnail.TALL
    assert not thumbnail.drawn_thumbnail(get_settings().resolved_ffmpeg, out, parsed, config, lambda s: "image_to_video", room)


def test_a_tall_picture_stands_whole_beside_the_title(tmp_path):
    source, out = tmp_path / "shot.png", tmp_path / "thumb.jpg"
    picture = Image.new("RGB", (1080, 1920), (30, 120, 200))
    picture.paste((250, 20, 20), (0, 0, 1080, 200))  # the top of the picture, where a crown is
    picture.save(source)
    thumbnail.make_thumbnail(get_settings().resolved_ffmpeg, out, "जब हनुमान जी ने पूरे पर्वत को उठाकर बचाए लक्ष्मण जी के प्राण!", source)
    made = Image.open(out)
    assert made.size == (1280, 720)
    assert made.getpixel((1000, 40))[0] > 220 and made.getpixel((1000, 600))[2] > 170
    lines = thumbnail._short_lines("जब हनुमान जी ने पूरे पर्वत को उठाकर बचाए लक्ष्मण जी के प्राण!")
    assert 3 <= len(lines) <= 5 and " ".join(lines).endswith("प्राण!")
    assert thumbnail._short_lines("") == []


def test_a_wide_picture_fills_the_thumbnail(tmp_path):
    source, out = tmp_path / "shot.png", tmp_path / "thumb.jpg"
    Image.new("RGB", (1920, 1080), (30, 120, 200)).save(source)
    thumbnail.make_thumbnail(get_settings().resolved_ffmpeg, out, "जब हनुमान जी ने पर्वत उठाया!", source)
    picture = Image.open(out)
    assert picture.size == (1280, 720)
    assert picture.getpixel((20, 20))[2] > 170


def test_a_video_on_youtube_gets_the_saved_thumbnail(db, tmp_path, monkeypatch):
    import pytest
    from sqlalchemy import select

    from app.core.errors import AppError
    from app.models import APIUsage
    from app.modules.publishing import service as publishing
    from tests.test_qc_and_publish import _ready_episode

    sent = []
    monkeypatch.setattr(publishing, "load_credentials", lambda *_: "login")
    monkeypatch.setattr(publishing, "replace_thumbnail", lambda login, video, path: sent.append((video, path)) or "Title")
    episode, _ = _ready_episode(db, tmp_path)
    picture = tmp_path / "t.jpg"
    Image.new("RGB", (1280, 720)).save(picture)
    episode.thumbnail_path = str(picture)
    with pytest.raises(AppError) as early:
        publishing.send_thumbnail_to_youtube(db, episode.id)
    assert early.value.status_code == 409 and not sent
    episode.youtube_video_id = "abc"
    db.commit()
    assert publishing.send_thumbnail_to_youtube(db, episode.id)["title"] == "Title"
    assert sent == [("abc", str(picture))]
    cover = tmp_path / "t-short.jpg"
    Image.new("RGB", thumbnail.TALL).save(cover)
    assert publishing.send_thumbnail_to_youtube(db, episode.id) and sent[-1] == ("abc", str(cover))  # a Short's tall cover wins
    assert db.scalars(select(APIUsage).where(APIUsage.operation == "thumbnails.set")).first().units == 50
