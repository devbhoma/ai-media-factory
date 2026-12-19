"""Phase 2: no labelled boxes, no wrong-language picture text, physical placement, 2–3 s shots."""

from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageDraw

from app.modules.video_rendering.engines.entities_2d import draw_entities_front
from app.modules.video_rendering.engines.puppet_2d import draw_prop
from app.modules.video_rendering.shots import Cam, camera_at, plan_shots, supersample_for
from app.modules.video_types.entities import VEHICLE_KINDS, is_undrawable_prop, normalize_prop_kind
from app.modules.video_types.picture_text import enforce_picture_language, fits_language
from app.modules.video_types.scene_director import _reconcile_entity_props
from app.schemas.script import _VALID_PROPS, ActorBeat, PropBeat, Scene, ScriptPayload, SpokenLine, StoryEntity

SMALL = sorted(k for k in _VALID_PROPS if k not in VEHICLE_KINDS and k not in {
    "custom_object", "speech_bubble", "finish_flag", "ramp", "house", "bridge", "tent", "ladder", "trophy", "rock",
    "sword", "shield", "crown", "treasure_chest", "map", "camera", "guitar", "kite", "balloon", "torch", "wheel",
    "fire", "smoke", "explosion", "splash", "debris", "lightning",
})


@pytest.mark.parametrize("name,expected", [
    ("villain sketch", "paper"), ("विलेन स्केच", "paper"), ("satellite tablet", "phone"), ("magic potion", "bottle"),
    ("जादुई बोतल", "bottle"), ("picnic basket", "basket"), ("school bag", "bag"), ("हार्ट इफ़ेक्ट", "heart"),
    ("ancient granary", None), ("स्पार्की पेट", None), ("Sparky the pet", None),
])
def test_model_written_names_map_to_drawable_kinds(name, expected):
    assert normalize_prop_kind(name, _VALID_PROPS - {"custom_object"}) == expected


def test_creature_written_as_prop_is_never_drawn():
    assert is_undrawable_prop("custom_object", "स्पार्की पेट")
    assert PropBeat.model_validate({"kind": "spaceship pet", "label": "Sparky the pet"}).kind == "rocket"  # names a vehicle
    assert PropBeat.model_validate({"kind": "pet", "label": "Sparky the pet"}).kind == "custom_object"


def test_label_names_the_vehicle_better_than_kind():
    assert PropBeat.model_validate({"kind": "car", "label": "trade boat"}).kind == "boat"
    assert StoryEntity.model_validate({"id": "x", "kind": "car", "label": "trade boat"}).kind == "boat"
    assert PropBeat.model_validate({"kind": "custom_object", "label": "villain sketch"}).kind == "paper"
    assert PropBeat.model_validate({"kind": "book", "label": "red car manual"}).kind == "book"  # objects keep their kind


@pytest.mark.parametrize("kind", SMALL)
def test_every_small_prop_has_a_real_drawing(kind):
    image = Image.new("RGB", (729, 1296), (30, 30, 30))
    blank = image.copy()
    draw_prop(ImageDraw.Draw(image), PropBeat(kind=kind, from_x=0.5, from_y=0.6, to_x=0.5, to_y=0.6, trigger_at_pct=0.0),
              729, 1296, 0.5, 0.3)
    box = ImageChops.difference(image, blank).getbbox()
    assert box is not None, f"{kind} draws nothing"
    # Not the old fallback: a ~40 px yellow dot.
    assert (box[2] - box[0]) * (box[3] - box[1]) > 0 and image.getpixel((364, 777)) != (250, 204, 52) or kind in {"coin", "star", "spark", "lightbulb"}


def test_custom_object_draws_nothing():
    image = Image.new("RGB", (729, 1296), (30, 30, 30))
    blank = image.copy()
    prop = PropBeat(kind="custom_object", label="ancient granary", from_x=0.5, from_y=0.7, to_x=0.5, to_y=0.7, trigger_at_pct=0.0)
    draw_entities_front(ImageDraw.Draw(image), [prop], 729, 1296, 0.5, 0.3)
    draw_prop(ImageDraw.Draw(image), prop, 729, 1296, 0.5, 0.3)
    assert ImageChops.difference(image, blank).getbbox() is None


def test_picture_text_follows_spoken_language():
    assert not fits_language("satellite tablet", "hi") and fits_language("सैटेलाइट टैबलेट", "hi")
    assert fits_language("5 km दूर", "hi") and not fits_language("नमस्ते", "en")
    payload = _payload(
        [{"narration": "मीरा ने नक्शा खोला और आगे बढ़ी।", "on_screen_text": "satellite tablet",
          "props": [{"kind": "speech_bubble", "label": "Hello!"}, {"kind": "map"}]}],
        language="hi",
    )
    cleaned, removed = enforce_picture_language(payload)
    scene = cleaned.scenes[0]
    assert scene.on_screen_text == "" and [p.kind for p in scene.props] == ["map"]
    assert removed[:2] == ['scene 1: on-screen text "satellite tablet"', 'scene 1: speech bubble "Hello!"']
    assert all(scene.on_screen_text == "" for scene in cleaned.scenes)  # the template's English captions too


def _payload(scenes: list[dict], language: str = "en") -> ScriptPayload:
    from app.modules.script_generation.fallback import build_template_script

    data = build_template_script("River trip", "what_if", "angle", "Kids")
    data["language"] = language
    for index, changes in enumerate(scenes):
        data["scenes"][index] = {**data["scenes"][index], **changes}
        for line in data["scenes"][index].get("lines") or []:
            line["text"] = changes["narration"]
    data["narration"] = " ".join(scene["narration"] for scene in data["scenes"])
    return ScriptPayload.model_validate(data)


def _place(theme: str, written: list[dict], text: str):
    placed, _expected, _camera = _reconcile_entity_props(
        written, text, registry={}, actors=[], cast_map={}, camera_angle="wide", theme=theme,
    )
    return {p["kind"]: p for p in placed}


def test_car_beside_a_boat_on_a_river_is_not_floated():
    placed = _place("river", [{"kind": "boat"}, {"kind": "car", "label": "red car"}], "The boat sails past a red car")
    assert "boat" in placed and "car" not in placed and placed["custom_object"]["label"] == "red car"


def test_lone_car_at_a_river_drives_on_the_far_bank():
    placed = _place("river", [{"kind": "car"}], "The car drives along the river")
    assert placed["car"]["from_y"] == pytest.approx(0.735) and placed["car"]["scale"] < 1.0


def test_boat_indoors_and_car_underwater_are_listed_not_drawn():
    assert "boat" not in _place("classroom", [{"kind": "boat"}], "a boat in class")
    assert "car" not in _place("underwater", [{"kind": "car"}], "a car under the sea")
    assert "car" in _place("city_street", [{"kind": "car"}], "a car drives")


def test_a_vehicle_only_talked_about_indoors_is_not_parked_in_the_room():
    text = "बेटा बंटी, इस गेम में वो लाल वाली गाड़ी कैसे दौड़ेगी?"
    assert "car" not in _place("modern_room", [], text)
    assert "airplane" not in _place("office", [], "तीनों फ्लाइट्स एक ही रनवे पर उतरना चाहती हैं")
    assert "car" in _place("modern_room", [{"kind": "car", "label": "toy car"}], text)  # the writer asked for it
    assert "car" in _place("city_street", [], "लाल गाड़ी दौड़ रही है")


def _scene(lines=None, duration=9.0, props=None):
    return Scene.model_validate({
        "visual_prompt": "x", "narration": " ".join(l["text"] for l in lines) if lines else "One two three four five six.",
        "duration_seconds": duration, "lines": lines or [], "props": props or [],
    })


ACTORS = [
    ActorBeat(character_id="mira", x=0.4, y=0.7, talking=True, facing="right"),
    ActorBeat(character_id="bolt", x=0.62, y=0.7, talking=False, facing="left"),
]
WIDE = (Cam(0.5, 0.54, 1.02), Cam(0.5, 0.52, 1.12))


def _covers(shots, frames):
    assert shots[0].start == 0 and shots[-1].end == frames
    assert all(a.end == b.start for a, b in zip(shots, shots[1:]))


def test_long_scene_is_cut_into_two_to_three_second_shots():
    shots = plan_shots(_scene(duration=9.0), ACTORS, 270, 30, 1080, 1920, establishing=WIDE)
    _covers(shots, 270)
    assert 3 <= len(shots) <= 4 and shots[0].kind == "establishing"
    assert all(1.2 * 30 <= s.end - s.start <= 4.2 * 30 for s in shots)
    assert len({s.kind for s in shots}) >= 3


def test_cuts_follow_speaker_changes():
    lines = [{"speaker": "mira", "text": "Bolt, look at the river, it is glowing tonight!"},
             {"speaker": "bolt", "text": "Glowing? Rivers do not glow, Mira."},
             {"speaker": "mira", "text": "This one does. Come and see it with me."}]
    shots = plan_shots(_scene(lines), ACTORS, 270, 30, 1080, 1920, establishing=WIDE)
    _covers(shots, 270)
    subjects = [s.subject for s in shots[1:]]
    assert subjects and set(subjects) <= {"mira", "bolt"}


def test_close_up_is_tighter_than_medium_and_drawn_larger():
    shots = plan_shots(_scene(duration=12.0), ACTORS[:1], 360, 30, 1080, 1920, establishing=WIDE)
    zoom = {s.kind: s.begin.zoom for s in shots}
    assert zoom["close"] > zoom["medium"] > zoom["establishing"]
    assert supersample_for(zoom["close"]) > supersample_for(zoom["medium"]) >= 1.0 == supersample_for(1.1)
    shot, cam, cut = camera_at(shots, shots[1].start)
    assert cut and shot is shots[1] and cam.zoom == pytest.approx(shots[1].begin.zoom)


def test_single_shot_when_short_moving_vehicle_or_switched_off():
    assert len(plan_shots(_scene(duration=4.0), ACTORS, 120, 30, 1080, 1920, establishing=WIDE)) == 1
    moving = _scene(props=[{"kind": "car", "action": "drive"}])
    assert len(plan_shots(moving, ACTORS, 270, 30, 1080, 1920, establishing=WIDE)) == 1
    assert len(plan_shots(_scene(), ACTORS, 270, 30, 1080, 1920, establishing=WIDE, mode="single")) == 1


def test_puppet_scene_renders_with_shots(tmp_path: Path):
    from app.modules.video_rendering.engines.puppet_2d import build_stage_background, render_puppet_scene
    from app.modules.video_rendering.probe import probe_duration
    from app.modules.video_types.presets import RenderConfig
    from app.schemas.script import CharacterSpec
    from app.core.config import get_settings

    settings = get_settings()

    config = RenderConfig(width=360, height=640, fps=15)
    scene = _scene(duration=8.0)
    scene.actors = ACTORS
    out = tmp_path / "s.mp4"
    render_puppet_scene(
        ffmpeg=settings.resolved_ffmpeg, out_path=out, scene=scene, scene_index=1, frames=120, config=config,
        cast={a.character_id: CharacterSpec(id=a.character_id, name=a.character_id.title()) for a in ACTORS},
        stage_bg=build_stage_background(360, 640, None),
    )
    assert probe_duration(settings.resolved_ffprobe, out) == pytest.approx(8.0, abs=0.15)


def test_first_scene_opens_close_on_the_first_speaker():
    lines = [{"speaker": "bolt", "text": "Mira! The pencil draws real things!"},
             {"speaker": "mira", "text": "Show me, Bolt, show me right now."},
             {"speaker": "bolt", "text": "Watch this, a whole ladder appears."}]
    shots = plan_shots(_scene(lines), ACTORS, 270, 30, 1080, 1920, establishing=WIDE, opening=True)
    _covers(shots, 270)
    first = shots[0]
    assert first.kind == "close" and first.subject == "bolt"
    assert first.finish.zoom > first.begin.zoom > WIDE[0].zoom  # a push-in, tighter than the stage
    assert all(s.kind != "establishing" for s in shots[:2])
    assert plan_shots(_scene(lines), ACTORS, 270, 30, 1080, 1920, establishing=WIDE)[0].kind == "establishing"


@pytest.mark.parametrize("frames", [60, 100, 270])
def test_opening_close_up_also_for_short_or_uncut_scenes(frames):
    shots = plan_shots(_scene(duration=frames / 30), ACTORS[:1], frames, 30, 1080, 1920, establishing=WIDE, opening=True)
    _covers(shots, frames)
    assert shots[0].kind == "close"
    still = plan_shots(_scene(duration=frames / 30), ACTORS[:1], frames, 30, 1080, 1920, establishing=WIDE,
                       mode="static", opening=True)
    assert [s.kind for s in still] == ["establishing"]


def test_magic_pencil_is_a_drawable_story_prop():
    from app.modules.video_types.scene_director import _place_prop_for_scene
    from app.modules.video_types.semantics import extract_story_props

    assert normalize_prop_kind("जादुई पेंसिल", _VALID_PROPS) == "pencil"
    assert normalize_prop_kind("open the door", _VALID_PROPS) is None
    text = "Cheeku confesses to Golu, holding out the magic pencil with a guilty expression."
    assert extract_story_props(text) == ["pencil"]
    actor = {"character_id": "cheeku", "x": 0.4, "y": 0.7, "facing": "right"}
    placed = _place_prop_for_scene("pencil", [actor], {}, text)
    assert placed["kind"] == "pencil" and placed["label"] == "magic pencil"
    assert placed["from_x"] > 0.4  # in front of the holder, not behind


def test_top_captions_keep_heads_below_them():
    from app.modules.video_rendering.shots import CAPTION_CLEAR, HEAD_UNITS, STAGE_FACTOR, UNIT, VIEW_FACTOR

    big = [a.model_copy(update={"scale": 1.9}) for a in ACTORS]
    plain = plan_shots(_scene(duration=12.0), big, 360, 30, 1080, 1920, establishing=WIDE)
    clear = plan_shots(_scene(duration=12.0), big, 360, 30, 1080, 1920, establishing=WIDE, captions_top=True)
    assert [s.kind for s in plain] == [s.kind for s in clear]
    unit = min(1080, 1920) * STAGE_FACTOR * UNIT * 1.9 / (1920 * STAGE_FACTOR)
    for shot in clear:
        view_h = min(1.0, VIEW_FACTOR / STAGE_FACTOR / shot.begin.zoom)
        top = shot.begin.y - view_h / 2
        head = 0.7 - HEAD_UNITS * unit
        assert (head - top) / view_h >= CAPTION_CLEAR - 1e-6
    # A tight shot is raised; nothing is moved down.
    assert any(c.begin.y < p.begin.y for c, p in zip(clear, plain))
    assert all(c.begin.y <= p.begin.y for c, p in zip(clear, plain))


def test_a_chant_does_not_put_the_deity_in_the_scene():
    from app.modules.video_types.semantics import character_mentioned_in_text

    ram = {"id": "shriram", "name": "श्री राम", "name_variants": ["Ram", "राम"]}
    assert not character_mentioned_in_text(ram, "जय श्री राम! समय कम है, मैं पूरे पर्वत को ही ले चलता हूँ!")
    assert not character_mentioned_in_text(ram, "Hanuman shouts Jai Shri Ram and lifts the mountain.")
    assert character_mentioned_in_text(ram, "श्री राम हनुमान जी को गले लगाते हैं।")
    assert character_mentioned_in_text(ram, "जय श्री राम! प्रभु श्री राम मुस्कुराए।")
