"""Roadmap v2, step 1: cast sprite sets (cut out locally) drawn by the 2D engine."""

from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from app.models import Character
from app.modules.channels.service import current_channel
from app.modules.image_generation import sprites as sp
from app.modules.video_rendering.engines.cutout import draw_sprite_actor

BODY = (230, 120, 30)


def _figure(path: Path, size=(540, 960), *, colour=BODY, white_belly=True) -> None:
    """A cartoon-ish figure: bold dark outline, coloured body, a white belly inside the outline."""
    img = Image.new("RGB", size, (252, 252, 250))
    d = ImageDraw.Draw(img)
    w, h = size
    d.ellipse((w * 0.3, h * 0.15, w * 0.7, h * 0.4), fill=colour, outline=(20, 20, 20), width=8)
    d.rectangle((w * 0.33, h * 0.4, w * 0.67, h * 0.85), fill=colour, outline=(20, 20, 20), width=8)
    if white_belly:
        d.ellipse((w * 0.42, h * 0.5, w * 0.58, h * 0.7), fill=(255, 255, 255), outline=(20, 20, 20), width=4)
    img.save(path)


def test_cut_out_removes_border_background_keeps_white_inside(tmp_path):
    src = tmp_path / "fig.png"
    _figure(src)
    with Image.open(src) as img:
        cut = sp.cut_out(img)
    assert cut.mode == "RGBA"
    # Cropped to the figure (plus a small margin).
    assert cut.width < 540 * 0.5 and cut.height < 960 * 0.8
    alpha = cut.getchannel("A")
    assert alpha.getpixel((0, 0)) == 0  # background gone
    cx = cut.width // 2
    belly_y = int(cut.height * ((0.6 - 0.15) / 0.7))
    assert alpha.getpixel((cx, belly_y)) > 200  # white inside the outline is kept
    assert cut.getpixel((cx, belly_y))[:3] == (255, 255, 255)


def test_cut_out_empty_picture_fails(tmp_path):
    with pytest.raises(RuntimeError):
        sp.cut_out(Image.new("RGB", (200, 300), (250, 250, 250)))


def test_choose_variant():
    every = {v.name: "x" for v in sp.VARIANTS}
    assert sp.choose_variant(every, "idle", "sad", mouth_open=False) == "idle_sad"
    assert sp.choose_variant(every, "talk", "happy", mouth_open=True) == "talk_happy"
    assert sp.choose_variant(every, "talk", "angry", mouth_open=False) == "idle_angry"
    assert sp.choose_variant(every, "talk", "neutral", mouth_open=True) == "talk_neutral"
    assert sp.choose_variant(every, "walk", "happy", mouth_open=False) == "walk"
    assert sp.choose_variant(every, "hop", "excited", mouth_open=False) == "jump"
    assert sp.choose_variant(every, "examine", "neutral", mouth_open=False) == "think"
    assert sp.choose_variant(every, "idle", "laughing", mouth_open=False) == "idle_happy"
    assert sp.choose_variant({"idle_neutral": "x"}, "run", "angry", mouth_open=True) == "idle_neutral"
    assert sp.choose_variant({}, "idle", "neutral", mouth_open=False) is None


class FakeProvider:
    name = "fake"
    real = True
    supports_references = True
    last_source = "gemini"

    def __init__(self, fail_after=None):
        self.calls = []
        self.fail_after = fail_after

    def generate(self, prompt, out_path, size=(1080, 1920), references=None, seed=None):
        self.calls.append({"prompt": prompt, "references": references, "size": size})
        if self.fail_after is not None and len(self.calls) > self.fail_after:
            self.last_source = "pollinations"
        _figure(Path(out_path), size=(540, 960))
        return 0.04


def _cast_member(db, tmp_path, name="Mintu"):
    channel = current_channel(db)
    ref = tmp_path / "ref.png"
    _figure(ref)
    character = Character(channel_id=channel.id, slug=name.lower(), name=name, rig_type="monkey", is_cast=True,
                          palette={"skin_color": "#8B5A2B"}, reference_sheet_path=str(ref))
    db.add(character)
    db.commit()
    return character


def test_make_sprite_set_paints_every_variant_from_reference(db, tmp_path):
    character = _cast_member(db, tmp_path)
    provider = FakeProvider()
    seen = []
    result = sp.make_sprite_set(provider, character, on_progress=lambda n, total, v: seen.append(n))
    assert result["status"] == "ready" and len(result["variants"]) == len(sp.VARIANTS)
    assert result["cost_usd"] == pytest.approx(0.04 * len(sp.VARIANTS))
    assert seen[-1] == len(sp.VARIANTS)
    assert all(call["references"] == [character.reference_sheet_path] for call in provider.calls)
    assert all("facing to the right" in call["prompt"] and "white background" in call["prompt"] for call in provider.calls)
    for path in result["variants"].values():
        with Image.open(path) as img:
            assert img.mode == "RGBA" and img.getchannel("A").getpixel((0, 0)) == 0
    # Running again only fills what's missing.
    character.sprite_set = result
    again = sp.make_sprite_set(FakeProvider(), character)
    assert again["variants"] == result["variants"]


def test_make_sprite_set_refusals(db, tmp_path):
    character = _cast_member(db, tmp_path)
    plain = FakeProvider()
    plain.supports_references = False
    with pytest.raises(RuntimeError, match="reference pictures"):
        sp.make_sprite_set(plain, character)
    with pytest.raises(RuntimeError, match="free illustrator"):
        sp.make_sprite_set(FakeProvider(fail_after=2), character)
    character.reference_sheet_path = None
    with pytest.raises(RuntimeError, match="reference picture first"):
        sp.make_sprite_set(FakeProvider(), character)


def test_sprite_sets_for_matches_locked_cast_by_name(db, tmp_path):
    from app.schemas.script import CharacterSpec

    character = _cast_member(db, tmp_path)
    character.sprite_set = sp.make_sprite_set(FakeProvider(), character)
    db.commit()
    specs = [CharacterSpec(id="c1", name="mintu", locked=True), CharacterSpec(id="c2", name="Mintu", locked=False),
             CharacterSpec(id="c3", name="Other", locked=True)]
    found = sp.sprite_sets_for(db, character.channel_id, specs)
    assert list(found) == ["c1"]
    character.sprite_set = {**character.sprite_set, "status": "making"}
    db.commit()
    assert sp.sprite_sets_for(db, character.channel_id, specs) == {}


def test_draw_sprite_actor_stands_on_ground_talks_and_flips(db, tmp_path):
    character = _cast_member(db, tmp_path)
    variants = sp.make_sprite_set(FakeProvider(), character)["variants"]
    book = sp.SpriteBook({"c1": variants})
    stage = Image.new("RGB", (720, 1280), (40, 120, 200))
    name = draw_sprite_actor(stage, book, "c1", 360, 900, 1.0, "talk", "neutral", "left", 0.0, True, 0.8)
    assert name == "talk_neutral"
    unit = min(stage.size) * 0.115
    feet = 900 + 1.24 * unit
    # Body colour just above the feet, background colour above the head.
    above_feet = [stage.getpixel((x, int(feet - unit * 0.3))) for x in range(300, 420, 4)]
    assert any(abs(p[0] - BODY[0]) < 20 and abs(p[1] - BODY[1]) < 20 for p in above_feet)
    assert stage.getpixel((360, int(900 - 1.6 * unit))) == (40, 120, 200)
    assert draw_sprite_actor(stage, book, "c1", 360, 900, 1.0, "talk", "neutral", "right", 0.0, True, 0.1) == "idle_neutral"
    assert draw_sprite_actor(stage, book, "c1", 360, 900, 1.0, "talk", "neutral", "right", 0.0, False, 0.9) == "idle_neutral"


def test_puppet_engine_uses_sprites_for_cast(db, tmp_path):
    from app.modules.script_generation.fallback import build_template_script
    from app.modules.video_rendering.engines.puppet_2d import build_stage_background, render_puppet_scene
    from app.modules.video_types import default_render_config
    from app.modules.video_types.story_planner import plan_story_assets
    from app.schemas.script import ScriptPayload

    payload = ScriptPayload.model_validate(build_template_script("A monkey learns to share", "science_facts", "a", "General"))
    parsed = plan_story_assets(payload, "2d_animated")
    scene = next(s for s in parsed.scenes if s.actors)
    cid = scene.actors[0].character_id
    character = _cast_member(db, tmp_path)
    book = sp.SpriteBook({cid: sp.make_sprite_set(FakeProvider(), character)["variants"]})
    config = default_render_config({}, video_type="2d_animated").model_copy(update={"width": 360, "height": 640})
    cast = {spec.id: spec for spec in parsed.characters}
    stage = build_stage_background(360, 640, None)
    kwargs = dict(ffmpeg="", out_path=tmp_path / "x.mp4", scene=scene, scene_index=0, frames=30, config=config,
                  cast=cast, stage_bg=stage, capture=[10])
    plain = render_puppet_scene(**kwargs)[0]
    with_sprites = render_puppet_scene(**kwargs, sprites=book)[0]
    count = lambda img: sum(1 for p in img.getdata() if abs(p[0] - BODY[0]) < 12 and abs(p[1] - BODY[1]) < 12 and abs(p[2] - BODY[2]) < 12)
    assert count(with_sprites) > count(plain) + 200


def test_sprite_endpoint_needs_reference_and_provider(client, db, tmp_path):
    from tests.conftest import login

    headers = login(client)
    character = _cast_member(db, tmp_path)
    character.reference_sheet_path = None
    db.commit()
    response = client.post(f"/api/cast/{character.id}/sprites", headers=headers)
    assert response.status_code == 422 and "reference picture" in response.json()["detail"]
    listing = client.get("/api/series", headers=headers).json()
    card = next(c for c in listing["cast"] if c["id"] == str(character.id))
    assert card["sprites"]["status"] == "none" and card["sprites"]["total"] == len(sp.VARIANTS)


def test_storybook_writers_may_use_any_place():
    from app.modules.video_types.vocabulary import drawable_vocabulary, vocabulary_rule

    assert "places" in drawable_vocabulary("2d_animated")
    painted = drawable_vocabulary("storybook")
    assert "places" not in painted and painted["characters"] and painted["vehicles"]
    assert "any place" in vocabulary_rule("storybook")
    assert "one of drawable.places" in vocabulary_rule("2d_animated")
    assert vocabulary_rule("image_based") == ""
    # The cached default still has places (the storybook copy didn't change it).
    assert "places" in drawable_vocabulary()
