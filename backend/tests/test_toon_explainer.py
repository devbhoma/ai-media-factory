"""Phase 2: the Toon explainer template's characters, captions, transitions and voices."""

from PIL import Image

from app.core.config import get_settings
from app.modules.video_rendering.captions import BeatTiming, word_chunks
from app.modules.video_rendering.engines import toon_rig
from app.modules.video_types.scene_director import reconcile_scene, template_transitions
from app.modules.voice_generation import casting
from app.schemas.script import CharacterSpec


def _girl():
    return CharacterSpec(id="pinky", name="Pinky", rig_type="child", outfit_color="pink", hair_style="bob",
                         appearance_prompt="young girl in a pink frock")


def _dadi():
    return CharacterSpec(id="dadi", name="Dadi", rig_type="elder", outfit_color="yellow", hair_style="bun",
                         appearance_prompt="grandmother in a yellow sari")


def test_toon_design_is_stable_and_follows_the_spec():
    assert toon_rig.design_for(_girl()) == toon_rig.design_for(_girl())
    girl, dadi = toon_rig.design_for(_girl()), toon_rig.design_for(_dadi())
    assert girl.age == "child" and girl.gender == "female" and girl.hair == "bob"
    assert dadi.age == "elder" and dadi.outfit == "sari" and dadi.hair == "bun"
    assert girl.height < dadi.height
    # A form of address is not part of the name: "Sharma ji" is not read as a woman's name.
    assert toon_rig.design_for(CharacterSpec(id="s", name="Sharma ji", rig_type="human")).gender == "male"
    assert not toon_rig.supports(CharacterSpec(id="b", name="Bholu", rig_type="bear"))


def test_toon_draws_every_pose_and_mirrors():
    for pose in ("idle", "talk", "point", "wave", "walk", "jump", "sit", "think", "celebrate"):
        right = Image.new("RGB", (540, 960), (200, 200, 200))
        left = right.copy()
        toon_rig.draw_toon(right, 270, 500, 1.0, _dadi(), pose, "happy", "right", 0.4, True, 0.6)
        toon_rig.draw_toon(left, 270, 500, 1.0, _dadi(), pose, "happy", "left", 0.4, True, 0.6)
        assert right.getbbox() and right.tobytes() != Image.new("RGB", (540, 960), (200, 200, 200)).tobytes()
        assert right.tobytes() != left.tobytes()


def _timeline(n, seconds=3.0):
    return [BeatTiming(start_frame=int(i * seconds * 30), frames=int(seconds * 30), speech_seconds=seconds) for i in range(n)]


def test_word_captions_highlight_the_spoken_word(tmp_path):
    import pytest

    from app.modules.video_rendering import word_captions

    words = [[{"word": "दादी,", "start": 0.0, "end": 0.4}, {"word": "ये", "start": 0.45, "end": 0.6},
              {"word": "कुकर", "start": 0.62, "end": 1.0}, {"word": "हर", "start": 1.02, "end": 1.2},
              {"word": "बार", "start": 1.22, "end": 1.5}, {"word": "डिग्री", "start": 1.52, "end": 2.1}]]
    chunks = word_chunks(words, _timeline(1))
    assert len(chunks[0]) == 1  # the comma closes the first phrase
    assert all(len(c) <= 3 for c in chunks)
    later = word_chunks(words + words, _timeline(2))
    assert later[-1][-1]["start"] == 3.0 + 1.52  # the second beat's words are placed at the beat's start

    fonts = word_captions.caption_fonts()
    if not fonts:
        pytest.skip("no caption font installed")
    plan = word_captions.plan_captions(words, _timeline(1), width=540, height=960, callouts=[(0.2, 2.5, "120°C")])
    sprites = word_captions.render_sprites(get_settings().resolved_ffmpeg, word_captions._jobs(plan), fonts, tmp_path)
    painter = word_captions.CaptionPainter(plan, sprites, 540, 960)
    frame = Image.new("RGB", (540, 960), (90, 120, 90))
    painter.paint(frame, 0.8)  # "कुकर" is being spoken
    colours = {c for _n, c in frame.getcolors(540 * 960)}
    assert any(r > 240 and 190 < g < 230 and b < 60 for r, g, b in colours)  # highlighted word
    assert any(r > 200 and g < 90 and b < 100 for r, g, b in colours)  # callout box
    blank = Image.new("RGB", (540, 960), (90, 120, 90))
    painter.paint(blank, 2.9)  # after the last word and callout: nothing drawn
    assert blank.getcolors() == [(540 * 960, (90, 120, 90))]


def test_scene_transitions_follow_the_template():
    data = {"template": {"spec": {"camera": {"transitions": ["cut", "whip", "zoom_punch"]}}}}
    allowed = template_transitions(data)
    chars = [{"id": "pinky", "name": "Pinky", "rig_type": "child", "appearance_prompt": "girl"}]
    picked = set()
    for index in range(1, 6):
        scene = {"narration": "Pinky asks why.", "story_beat": "rising", "characters": ["pinky"]}
        out, _ = reconcile_scene(scene, scene_index=index, total_scenes=6, characters=chars,
                                 backgrounds=[{"id": "kitchen", "theme": "kitchen"}], video_type="storybook",
                                 transitions=allowed)
        picked.add(out["transition_in"])
    assert "fade" not in picked and picked <= {"cut", "whip_pan", "zoom_punch"}


def test_hindi_cast_borrows_kokoro_voices_when_edge_runs_out(monkeypatch):
    monkeypatch.setattr("app.modules.voice_generation.service.kokoro_available", lambda settings=None: True)
    cast = casting.cast_voices([_girl(), _dadi()], {"pinky", "dadi"}, provider="hindi", language="hi",
                               settings=get_settings())
    voices = {cast[k].voice_name for k in (casting.NARRATOR, "pinky", "dadi")}
    assert len(voices) == 3  # narrator, child and grandmother all sound different
    assert casting.voice_provider_for(cast["pinky"].voice_name, "hindi") == "kokoro"
    assert casting.voice_provider_for("hi-IN-SwaraNeural", "hindi") == "hindi"
    monkeypatch.setattr("app.modules.voice_generation.service.kokoro_available", lambda settings=None: False)
    cast = casting.cast_voices([_girl(), _dadi()], {"pinky", "dadi"}, provider="hindi", language="hi",
                               settings=get_settings())
    assert {cast["pinky"].voice_name, cast["dadi"].voice_name} == {"hi-IN-SwaraNeural"}


def test_kokoro_hindi_cast_gives_three_speakers_three_voices():
    cast = casting.cast_voices([_girl(), _dadi()], {"pinky", "dadi"}, provider="kokoro", language="hi",
                               settings=get_settings())
    voices = [cast[k].voice_name for k in (casting.NARRATOR, "pinky", "dadi")]
    assert len(set(voices)) == 3
    assert casting.voice_provider_for("hi-IN-SwaraNeural", "kokoro") == "hindi"
    assert casting.voice_provider_for("hf_beta", "kokoro") == "kokoro"


def test_toon_templates_stage_characters_large_on_the_near_floor():
    from app.modules.video_types.scene_director import foreground_staging, stage_in_foreground

    toon = {"template": {"spec": {"characters": {"source": "procedural_rig"}, "places": {"source": "generated_plate"}}}}
    assert foreground_staging(toon) and not foreground_staging({"template": {"spec": {}}})
    scene = {"actors": [{"character_id": "a", "x": 0.3, "y": 0.6, "scale": 1.0},
                        {"character_id": "b", "x": 0.7, "y": 0.62, "scale": 1.0, "target_y": 0.64}]}
    stage_in_foreground(scene, toon)
    a, b = scene["actors"]
    assert a["scale"] > 1.5 and a["scale"] == b["scale"]
    assert 0.74 < a["y"] < 0.82 and a["y"] != b["y"]  # feet on the near floor, a little depth between them
    assert b["target_y"] == round(0.64 + (b["y"] - 0.62), 3)
    landscape = {"actors": [{"character_id": "a", "x": 0.5, "y": 0.6, "scale": 1.0}]}
    stage_in_foreground(landscape, {**toon, "render_config": {"aspect_ratio": "16:9"}})
    assert landscape["actors"][0]["scale"] < 1.3  # wide frames need less enlarging
