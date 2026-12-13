"""Phase 5: storybook format, painted places, cast reference pictures, picture checks, storyboard."""

from pathlib import Path

import pytest
from PIL import Image

from app.core.errors import AppError
from app.models import Script, TopicIdea
from app.modules.channels.service import current_channel
from app.modules.image_generation import service as images
from app.modules.image_generation.service import IllustratedImages, PlaceholderImages
from app.modules.image_generation.storybook import EMPTY, GROUND, background_prompt, reference_prompt, series_seed
from app.modules.series import service as series_service
from app.modules.video_rendering import service as render_service
from app.modules.video_types import resolve_scene_engine
from app.modules.video_types.registry import spec_for
from app.schemas.script import ActorBeat, CharacterSpec, Scene, StageBackground
from tests.conftest import login


class PaintPictures(PlaceholderImages):
    """Offline stand-in for a real image provider: a flat painting in a known colour."""

    name = "paint"
    real = True
    supports_references = True

    def __init__(self):
        self.calls = []

    def generate(self, prompt, out_path, size=(1080, 1920), references=None, seed=None):
        self.calls.append({"prompt": prompt, "size": size, "references": list(references or []), "seed": seed})
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (size[0] // 4, size[1] // 4), (12, 200, 90)).save(out_path)
        return 0.0


def test_storybook_is_a_registered_picture_format():
    assert spec_for("storybook").needs_image_provider
    assert resolve_scene_engine("storybook", "auto", "image") == "storybook"
    assert resolve_scene_engine("storybook", "auto", "graphic") == "motion_graphic"


def test_picture_formats_refuse_text_cards(db, monkeypatch):
    channel = current_channel(db)
    monkeypatch.setattr(render_service, "image_provider_for", lambda ch, on_wait=None: PlaceholderImages())
    with pytest.raises(AppError, match="needs pictures"):
        render_service.require_pictures(channel, "storybook")
    with pytest.raises(AppError, match="needs pictures"):
        render_service.require_pictures(channel, "image_based")
    render_service.require_pictures(channel, "2d_animated")  # draws everything itself
    monkeypatch.setattr(render_service, "image_provider_for", lambda ch, on_wait=None: PaintPictures())
    render_service.require_pictures(channel, "storybook")


def test_painted_place_prompt_is_empty_and_stable():
    bg = StageBackground(id="park", theme="park", time_of_day="morning", weather="clear", description="a sunny park with a pond",
                         elements=["pond", "bench"])
    prompt = background_prompt(bg)
    assert EMPTY in prompt and GROUND in prompt and "sunny park with a pond" in prompt and "pond, bench" in prompt
    assert series_seed("c1", "park", "x") == series_seed("c1", "park", "x") != series_seed("c2", "park", "x")


def test_reference_prompt_uses_the_bible(db):
    channel = current_channel(db)
    chiku = series_service.create_cast_member(db, channel, {"name": "Chiku", "rig_type": "monkey", "description": "small brown monkey",
                                                            "look": {"outfit_color": "#DC2626", "accessory": "scarf"}})
    prompt = reference_prompt(chiku)
    assert "monkey" in prompt and "not a human" in prompt and "red clothes" in prompt and "scarf" in prompt
    assert "#" not in prompt and "One character only" in prompt


def test_no_gemini_quota_is_remembered_and_free_illustrator_gets_a_seed(monkeypatch, tmp_path):
    IllustratedImages._blocked_until.clear()
    gemini_calls, free_calls = [], []

    def fake_gemini(self, prompt, size, references):
        gemini_calls.append(references)
        raise RuntimeError("429 quota: exceeded")

    def fake_free(self, prompt, size, seed=None):
        free_calls.append(seed)
        from io import BytesIO
        buffer = BytesIO()
        Image.new("RGB", (200, 356), (0, 0, 255)).save(buffer, format="PNG")
        return buffer.getvalue()

    monkeypatch.setattr(IllustratedImages, "_gemini", fake_gemini)
    monkeypatch.setattr(IllustratedImages, "_pollinations", fake_free)
    provider = IllustratedImages(api_key="k")
    assert provider.supports_references
    provider.generate("a park", tmp_path / "a.png", references=[tmp_path / "ref.png"], seed=7)
    assert gemini_calls and free_calls == [7] and provider.last_source == "pollinations"
    assert IllustratedImages(api_key="k").gemini_blocked and not IllustratedImages(api_key="k").supports_references
    IllustratedImages(api_key="k").generate("again", tmp_path / "b.png")
    assert len(gemini_calls) == 1  # not asked again while resting
    IllustratedImages._blocked_until.clear()


def test_picture_cache_key_includes_seed_and_references(tmp_path):
    from app.modules.video_rendering.cache import ArtifactCache

    paint = PaintPictures()
    cached = render_service._CachedImages(paint, ArtifactCache(tmp_path, enabled=True))
    ref = tmp_path / "ref.png"
    Image.new("RGB", (4, 4), (1, 2, 3)).save(ref)
    cached.generate("p", tmp_path / "1.png", seed=1)
    cached.generate("p", tmp_path / "2.png", seed=1)
    assert len(paint.calls) == 1  # same words + seed: cached
    cached.generate("p", tmp_path / "3.png", seed=2)
    cached.generate("p", tmp_path / "4.png", seed=2, references=[ref])
    assert len(paint.calls) == 3 and paint.calls[-1]["references"] == [ref]


def _scene():
    return Scene.model_validate({"visual_prompt": "x", "narration": "Chiku waves at Owl and says hello.", "duration_seconds": 8,
                                 "actors": [ActorBeat(character_id="chiku", x=0.42, y=0.7).model_dump(),
                                            ActorBeat(character_id="owl", x=0.62, y=0.7, facing="left").model_dump()]})


def test_storybook_scene_draws_cast_on_the_painted_place(tmp_path):
    from app.modules.video_rendering.engines.puppet_2d import build_stage_background, render_puppet_scene
    from app.modules.video_types.presets import RenderConfig

    painting = tmp_path / "place.png"
    Image.new("RGB", (270, 480), (12, 200, 90)).save(painting)
    config = RenderConfig(width=360, height=640, fps=15)
    cast = {"chiku": CharacterSpec(id="chiku", name="Chiku", rig_type="monkey"), "owl": CharacterSpec(id="owl", name="Owl", rig_type="owl")}
    frames = render_puppet_scene(
        ffmpeg="", out_path=tmp_path / "x.mp4", scene=_scene(), scene_index=0, frames=120, config=config, cast=cast,
        stage_bg=build_stage_background(360, 640, None, custom_image=painting), bg_spec=None, background_image=painting,
        capture=[5, 60, 110],
    )
    assert len(frames) == 3 and frames[0].size == (360, 640)
    corner = frames[0].getpixel((4, 4))
    assert abs(corner[1] - 200) < 30 and corner[0] < 60  # the painting, not the drawn sky
    colours = {frames[0].getpixel((x, y)) for x in range(0, 360, 12) for y in range(300, 640, 12)}
    assert len(colours) > 5  # characters drawn over it


def test_cast_reference_pictures_go_to_painted_scenes(db, tmp_path):
    from app.schemas.script import ScriptPayload
    from app.modules.script_generation.fallback import build_template_script

    channel = current_channel(db)
    chiku = series_service.create_cast_member(db, channel, {"name": "Chiku", "rig_type": "monkey"})
    ref = tmp_path / "chiku.png"
    Image.new("RGB", (4, 4)).save(ref)
    chiku.reference_sheet_path = str(ref)
    db.commit()
    data = build_template_script("Owl story", "what_if", "angle", "Kids")
    data["characters"] = [{"id": "c1", "name": "Chiku", "rig_type": "monkey", "locked": True},
                          {"id": "c2", "name": "Guest", "rig_type": "cat"}]
    data["scenes"][0]["actors"] = [{"character_id": "c1"}, {"character_id": "c2"}]
    parsed = ScriptPayload.model_validate(data)
    refs = render_service._cast_references(db, channel.id, parsed)
    assert refs == {"c1": ref}
    assert render_service._scene_references(parsed.scenes[0], refs) == [ref]


def test_reference_picture_endpoint(client, monkeypatch, tmp_path):
    headers = login(client)
    member = client.post("/api/cast", json={"name": "Meera", "rig_type": "child"}, headers=headers).json()
    assert client.get(f"/api/cast/{member['id']}/reference", headers=headers).status_code == 404
    paint = PaintPictures()
    monkeypatch.setattr(images, "image_provider_for", lambda channel, on_wait=None: paint)
    made = client.post(f"/api/cast/{member['id']}/reference", headers=headers)
    assert made.status_code == 200, made.text
    assert made.json()["reference_image"] and "child" in paint.calls[0]["prompt"]
    picture = client.get(made.json()["reference_image"], headers=headers)
    assert picture.status_code == 200 and picture.headers["content-type"] == "image/png"


def _approved_script(db, video_type: str) -> Script:
    from app.modules.script_generation.service import generate_script

    channel = current_channel(db)
    topic = TopicIdea(channel_id=channel.id, cluster_key=f"k-{video_type}", title="Why do owls hoot at night?", angle="a",
                      series="what_if", status="accepted", source_urls=[])
    db.add(topic)
    db.commit()
    return generate_script(db, topic.id, llm=None, video_type=video_type)


def test_storyboard_for_2d_matches_render_shots(client, db):
    from app.modules.video_rendering.engines.puppet_2d import scene_shots
    from app.modules.video_rendering.storyboard import build_storyboard
    from app.modules.video_types import default_render_config

    script = _approved_script(db, "2d_animated")
    board = build_storyboard(db, script.id)
    assert board["video_type"] == "2d_animated" and len(board["scenes"]) == len(script.payload["scenes"])
    first = board["scenes"][0]
    assert all(shot["picture"] for shot in first["shots"]) and first["lines"]
    config = default_render_config(script.render_config or {}, video_type="2d_animated")
    from app.modules.video_types.story_planner import plan_story_assets
    from app.schemas.script import ScriptPayload

    parsed = plan_story_assets(ScriptPayload.model_validate(script.payload), "2d_animated")
    expected = scene_shots(parsed.scenes[0], 0, max(1, round(parsed.scenes[0].duration_seconds * config.fps)), config,
                           {c.id: c for c in parsed.characters})
    assert [shot["kind"] for shot in first["shots"]] == [shot.kind for shot in expected]
    headers = login(client)
    assert client.get(f"/api/scripts/{script.id}/storyboard", headers=headers).json()["built_at"] == board["built_at"]
    picture = client.get(f"/api/scripts/{script.id}/storyboard/{first['shots'][0]['picture']}", headers=headers)
    assert picture.status_code == 200 and picture.headers["content-type"] == "image/jpeg"
    assert client.get(f"/api/scripts/{script.id}/storyboard/..%2Fstoryboard.json", headers=headers).status_code == 404


def test_storyboard_paints_storybook_places_once(db, monkeypatch):
    from app.modules.video_rendering.storyboard import build_storyboard

    paint = PaintPictures()
    monkeypatch.setattr(images, "image_provider_for", lambda channel, on_wait=None: paint)
    monkeypatch.setattr(render_service, "image_provider_for", lambda channel, on_wait=None: paint)
    script = _approved_script(db, "storybook")
    board = build_storyboard(db, script.id)
    places = {scene.get("background_id") for scene in script.payload["scenes"]}
    assert 1 <= len(paint.calls) <= len(places) and all(EMPTY in call["prompt"] for call in paint.calls)
    assert all(call["size"] == (1080, 1920) for call in paint.calls)  # the render's size, so the render reuses them
    assert any(shot["picture"] for scene in board["scenes"] for shot in scene["shots"] if scene["engine"] == "storybook")
