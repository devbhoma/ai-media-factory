"""Phase 2: the Toon explainer template's characters, captions, transitions and voices."""

from PIL import Image, ImageChops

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
    assert toon_rig.supports(CharacterSpec(id="b", name="Bholu", rig_type="bear"))  # animals are toons too
    assert toon_rig.supports(CharacterSpec(id="r", name="Botu", rig_type="robot"))
    assert not toon_rig.supports(CharacterSpec(id="a", name="Zork", rig_type="alien"))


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


def test_staged_actors_stay_grounded_apart_and_in_frame():
    """A boat pushed both actors to the left edge 0.10 apart; scaled up they overlapped and left the frame."""
    from app.modules.video_types.scene_director import GROUND_Y_MAX, GROUND_Y_MIN, stage_in_foreground

    toon = {"template": {"spec": {"characters": {"source": "procedural_rig"}, "places": {"source": "generated_plate"}}}}
    scene = {"actors": [{"character_id": "a", "x": 0.14, "target_x": 0.14, "y": 0.72, "pose": "work"},
                        {"character_id": "b", "x": 0.24, "target_x": 0.30, "y": 0.72, "pose": "walk"}]}
    stage_in_foreground(scene, toon)
    a, b = scene["actors"]
    assert all(GROUND_Y_MIN <= actor["y"] <= GROUND_Y_MAX for actor in (a, b))
    assert b["x"] - a["x"] >= 0.14 and a["x"] >= 0.12 and b["x"] <= 0.88
    assert round(b["target_x"] - b["x"], 3) == 0.06  # a walk keeps its length
    crowd = {"actors": [{"character_id": c, "x": 0.5, "y": 0.72} for c in "abcde"]}
    stage_in_foreground(crowd, toon)
    xs = [actor["x"] for actor in crowd["actors"]]
    assert xs == sorted(xs) and min(b - a for a, b in zip(xs, xs[1:])) > 0.1


def test_boat_scene_puts_the_sailor_aboard_and_the_other_actor_clear_of_the_path():
    """Episode 191d399c scene 5: Rames sails a boat across the frame; both actors were pushed 0.10 apart."""
    from app.schemas.script import ScriptPayload
    from app.modules.video_rendering.scene_validator import validate_scene_spec
    from app.modules.video_types.scene_director import build_story_blueprint
    from app.modules.script_generation.fallback import build_template_script

    data = build_template_script("Stones by boat on the Nile", "funny_situations", "angle", "General")
    rames = {"id": "rames", "name": "कारीगर रामेस", "role": "worker", "rig_type": "human", "outfit_color": "#B45309"}
    imhotep = {"id": "imhotep", "name": "इंजीनियर इम्होटेप", "role": "engineer", "rig_type": "scientist",
               "outfit_color": "#1D4ED8"}
    data["characters"] = [rames, imhotep]
    scene = {**data["scenes"][0],
             "narration": "मिस्र के इंजीनियरों ने नील नदी के बाढ़ चक्र का उपयोग करके अस्थायी नहरें बनाईं।",
             "action_description": "रामेस नाव को नहर के पानी के साथ आगे बढ़ाता है।",
             "visual_prompt": "Flat 2D toon Rames sailing a boat loaded with a stone block through a water canal.",
             "actors": [{"character_id": "rames", "x": 0.36, "y": 0.72, "pose": "work"},
                        {"character_id": "imhotep", "x": 0.64, "y": 0.72, "pose": "idle"}],
             "props": [{"kind": "boat", "label": "लकड़ी की नाव", "entity_id": "nile_boat", "action": "drive",
                        "from_x": 0.18, "from_y": 0.84, "to_x": 0.78, "to_y": 0.84}]}
    data["scenes"] = [scene] + data["scenes"][1:]
    data["template"] = {"spec": {"characters": {"source": "procedural_rig"}, "places": {"source": "generated_plate"}}}
    parsed, _ = build_story_blueprint(ScriptPayload.model_validate(data), "2d_animated")
    first = parsed.scenes[0]
    boat = next(p for p in first.props if p.kind == "boat")
    assert boat.rider == "rames"
    sailor = next(a for a in first.actors if a.character_id == "rames")
    other = next(a for a in first.actors if a.character_id == "imhotep")
    assert (sailor.x, sailor.target_x) == (boat.from_x, boat.to_x)  # the sailor travels with the boat
    lo, hi = sorted((boat.from_x, boat.to_x))
    assert not (lo - 0.05 <= other.x <= hi + 0.05)  # the other actor waits clear of the boat's path
    issues = validate_scene_spec(parsed, 0, "2d_animated")["issues"]
    assert "Multiple actors overlap horizontally" not in issues
    assert not any("floats off floor" in issue for issue in issues)


def test_narration_is_fitted_to_the_videos_own_limit(monkeypatch, tmp_path):
    """A template asking for 30-55 s got a 57.7 s video: speeding up only ever aimed at 60 s."""
    from types import SimpleNamespace

    from app.modules.video_rendering import service as render

    rates: list[int] = []

    def plan(parsed, *, extra_rate_pct, **_):
        rates.append(extra_rate_pct)
        return [SimpleNamespace(index=i, lines=[SimpleNamespace(prosody=SimpleNamespace())], source="scene") for i in range(8)]

    def duration(_ffprobe, path):
        return 7.0 * 100 / (100 + rates[-1])  # every beat is bound by its speech, faster delivery is shorter

    monkeypatch.setattr(render, "resolve_provider", lambda *a, **k: "edge")
    monkeypatch.setattr(render, "refresh_cast_voice_locks", lambda *a, **k: None)
    monkeypatch.setattr(render, "plan_episode_voice", plan)
    monkeypatch.setattr(render, "render_beat_voice",
                        lambda plan, out, **k: SimpleNamespace(cost=0.0, cache_hits=0, segments=[]))
    monkeypatch.setattr(render, "probe_duration", duration)
    monkeypatch.setattr(render, "align", lambda *a, **k: SimpleNamespace(engine="none", words=[], transcript=""))
    monkeypatch.setattr(render, "record_usage", lambda *a, **k: None)
    monkeypatch.setattr(render, "_report", lambda *a, **k: None)
    monkeypatch.setattr(render, "remember_cast_voices", lambda *a, **k: [])
    parsed = SimpleNamespace(scenes=[SimpleNamespace(duration_seconds=4.0)] * 8)
    episode, channel = SimpleNamespace(id=None), SimpleNamespace(id=None)
    settings = SimpleNamespace(resolved_ffmpeg="ffmpeg", resolved_ffprobe="ffprobe")

    *_, report, _ = render._enhanced_narration(None, episode, channel, parsed, tmp_path, None, settings, "auto", "hi")
    assert report["fit_rate_boost_pct"] == 0  # ~58 s is fine under the 60 s Shorts cap
    rates.clear()
    _, durations, _, report, _ = render._enhanced_narration(None, episode, channel, parsed, tmp_path, None, settings,
                                                            "auto", "hi", max_seconds=55)
    timeline = render.build_timeline([4.0] * 8, durations)
    assert 0 < report["fit_rate_boost_pct"] <= render.MAX_FIT_RATE_PCT
    assert sum(beat.frames for beat in timeline) / render.FPS <= 55


def test_fit_rate_speeds_up_only_what_is_needed():
    from app.modules.video_rendering.service import MAX_FIT_RATE_PCT, _fit_rate_pct

    planned = [4.0] * 8
    assert _fit_rate_pct(planned, [5.0] * 8, 55) == 0  # already fits
    boost = _fit_rate_pct(planned, [7.0] * 8, 55)  # ~58 s
    assert 0 < boost <= MAX_FIT_RATE_PCT
    assert _fit_rate_pct(planned, [7.0 * 100 / (100 + boost)] * 8, 55) == 0
    assert _fit_rate_pct(planned, [12.0] * 8, 55) == 0  # would need to be far too fast: left to QC


def test_large_staged_actors_are_never_framed_in_close_up():
    from app.modules.video_rendering.shots import Cam, plan_shots
    from app.schemas.script import ActorBeat, Scene

    scene = Scene.model_validate({
        "narration": "दादी समझाती हैं कि आसमान नीला क्यों दिखता है और चीकू ध्यान से सुनता है।",
        "visual_prompt": "Dadi explains the sky to Cheeku in the park.", "duration_seconds": 9,
    })
    actors = [ActorBeat(character_id="dadi", x=0.36, y=0.78, scale=1.92, talking=True),
              ActorBeat(character_id="cheeku", x=0.64, y=0.76, scale=1.92)]
    shots = plan_shots(scene, actors, 9 * 30, 30, 1080, 1920, establishing=(Cam(0.5, 0.6, 1.0), Cam(0.5, 0.6, 1.05)),
                       opening=True)
    assert len(shots) > 1 and not any(shot.kind == "close" for shot in shots)
    small = [actor.model_copy(update={"scale": 1.0}) for actor in actors]
    shots = plan_shots(scene, small, 9 * 30, 30, 1080, 1920, establishing=(Cam(0.5, 0.6, 1.0), Cam(0.5, 0.6, 1.05)),
                       opening=True)
    assert any(shot.kind == "close" for shot in shots)  # ordinary staging keeps its close-ups


def test_elephant_has_a_visible_trunk():
    from PIL import Image, ImageDraw

    from app.modules.video_rendering.engines.puppet_2d import draw_character
    from app.schemas.script import CharacterSpec

    elephant = CharacterSpec(id="haathi", name="हाथी", rig_type="elephant", skin_color="#8E9AAF", outfit_color="#8E9AAF")
    img = Image.new("RGB", (400, 400), (255, 255, 255))
    draw_character(ImageDraw.Draw(img), 200, 380, 1.6, elephant, "idle", "happy", "right", 0.0, False)
    # The outlined trunk hangs over the chest; the old fur-coloured line there left only the body outline
    # (about 390 dark pixels in this box, against about 700 with the trunk).
    box = [img.getpixel((x, y)) for x in range(191, 245) for y in range(327, 380)]
    assert sum(1 for px in box if sum(px) < 150) > 550


def test_long_callouts_fit_inside_the_frame(tmp_path):
    import pytest

    from app.modules.video_rendering import word_captions

    fonts = word_captions.caption_fonts()
    if not fonts:
        pytest.skip("no caption font installed")
    words = [[{"word": "नीला", "start": 0.0, "end": 0.4}]]
    label = "क्या सुबह का एक ब्रश काफी है?"
    plan = word_captions.plan_captions(words, _timeline(1), width=540, height=960, callouts=[(0.0, 2.0, label)])
    sprites = word_captions.render_sprites(get_settings().resolved_ffmpeg, word_captions._jobs(plan), fonts, tmp_path)
    box = word_captions.CaptionPainter(plan, sprites, 540, 960)._callout(label)
    assert box.width <= 540 * 0.9


def test_animal_cast_is_drawn_as_toons():
    from app.modules.video_rendering.engines import toon_animals

    owl = CharacterSpec(id="c-e46e13", name="उल्लू दादी", rig_type="owl", skin_color="#F2C9A5", outfit_color="#6B7280",
                        accessory="glasses", appearance_prompt="wise grey owl with round glasses")
    design = toon_animals.animal_design(owl)
    assert design.fur == (107, 114, 128) and design.glasses and design.elder  # grey, not the human skin default
    monkey = CharacterSpec(id="m", name="चीकू", rig_type="monkey", skin_color="#8B5A2B", outfit_color="#DC2626", accessory="scarf")
    assert toon_animals.animal_design(monkey).clothing == "scarf"
    assert toon_animals.animal_design(monkey) == toon_animals.animal_design(monkey)
    for species in toon_animals.SPECIES:
        for facing in ("right", "left"):
            stage = Image.new("RGB", (540, 960), (200, 200, 200))
            toon_rig.draw_toon(stage, 270, 600, 1.4, CharacterSpec(id=species, name=species, rig_type=species), "talk",
                               "excited", facing, 0.5, True, 0.6)
            box = ImageChops.difference(stage, Image.new("RGB", stage.size, (200, 200, 200))).getbbox()
            assert box is not None and box[0] < 270 < box[2], (species, facing)  # drawn around its x


def test_toons_stay_fast_enough_for_long_videos():
    """A 45 s Short has 1350 frames per actor; the faster shrink keeps a toon well under 20 ms."""
    import time

    stage = Image.new("RGB", (1458, 2592), (200, 200, 200))
    for spec in (_girl(), CharacterSpec(id="e", name="हाथी", rig_type="elephant")):
        start = time.perf_counter()
        for i in range(20):
            toon_rig.draw_toon(stage, 700, 1700, 1.92, spec, "talk", "happy", "left", i / 30, True, 0.5)
        assert (time.perf_counter() - start) / 20 < 0.04, spec.rig_type


def test_toon_poses_are_reused_within_an_animation_tick():
    """Poses change 12 times a second; frames within one tick reuse the drawing but still move."""
    toon_rig._SPRITES.clear()
    spec = CharacterSpec(id="b", name="Bholu", rig_type="bear")
    first, second = Image.new("RGB", (540, 960), (200, 200, 200)), Image.new("RGB", (540, 960), (200, 200, 200))
    toon_rig.draw_toon(first, 270, 600, 1.0, spec, "walk", "happy", "right", 0 / 30, False)
    toon_rig.draw_toon(second, 280, 600, 1.0, spec, "walk", "happy", "right", 2 / 30, False)  # same tick, moved 10 px
    assert len(toon_rig._SPRITES) == 1
    assert ImageChops.difference(first.crop((0, 0, 530, 960)), second.crop((10, 0, 540, 960))).getbbox() is None
    toon_rig.draw_toon(second, 280, 600, 1.0, spec, "walk", "happy", "right", 3 / 30, False)  # next tick: new pose
    assert len(toon_rig._SPRITES) == 2


def test_camera_view_matches_pillow_scaling():
    from app.modules.video_rendering.engines.puppet_2d import camera_view

    stage = Image.radial_gradient("L").resize((600, 1000)).convert("RGB")
    for box in ((20, 40, 520, 929), (0, 0, 300, 533), (10, 10, 370, 650)):
        view = camera_view(stage, box, (360, 640))
        assert view.size == (360, 640) and view.mode == "RGB"
        reference = stage.resize((360, 640), Image.Resampling.BILINEAR, box=box)
        assert max(hi for _lo, hi in ImageChops.difference(view, reference).getextrema()) < 24


def test_descriptions_decide_how_people_look():
    def look(rig, words, **kw):
        return toon_rig.design_for(CharacterSpec(id="x", name="x", rig_type=rig, appearance_prompt=words, **kw))

    mira = look("child", "cheerful little girl in a yellow frock with two ponytails")
    assert (mira.outfit, mira.hair, mira.top) == ("frock", "pigtails", (234, 179, 8))  # colour from the words
    raju = look("gamer", "young teenage male gamer with messy hair, yellow hoodie and black gaming headphones")
    assert (raju.outfit, raju.hair, raju.headphones, raju.moustache, raju.headwear) == ("hoodie", "messy", "head", False, "none")
    kabir = look("human", "young man with a blue Nehru jacket over a white shirt", outfit_color="#F8FAFC")
    assert kabir.outfit == "shirt" and kabir.jacket == (37, 99, 235)
    chef = look("human", "male chef wearing a white chef apron and tall white hat", outfit_color="#F8FAFC")
    assert (chef.outfit, chef.headwear, chef.apron, chef.top) == ("coat", "chef", (246, 246, 242), (248, 250, 252))
    mummy = look("human", "Adult woman wearing a green apron over a saree, hair tied in a neat bun", outfit_color="#16A34A")
    assert mummy.outfit == "sari" and mummy.hair == "bun" and mummy.apron != mummy.top  # the apron stays visible
    riya = look("human", "young woman with a red top, denim jeans and a ponytail")
    assert (riya.outfit, riya.hair, riya.bottom) == ("shirt", "ponytail", (52, 78, 128))
    assert look("elder", "old sage with a long white beard").beard
    stage = Image.new("RGB", (540, 960), (200, 200, 200))
    for d in ("frock pigtails", "hoodie headphones around his neck", "chef hat apron", "racing helmet", "long hair kurta beard man"):
        toon_rig.draw_toon(stage, 270, 600, 1.2, CharacterSpec(id=d, name="x", appearance_prompt=d), "walk", "happy", "left", 0.3, True, 0.5)


def test_doodle_comedy_draws_its_places_and_people_without_pictures(tmp_path):
    from app.modules.image_generation.storybook import painted_background
    from app.modules.templates import director
    from app.modules.templates.service import builtin
    from app.schemas.script import StageBackground

    template = builtin("doodle_comedy")
    assert director.toon_style(template) == "doodle" and director.flat_places(template)
    assert director.toon_style(builtin("toon_explainer")) == "toon" and not director.flat_places(builtin("toon_explainer"))
    style = director.place_style(template, {"palette": "dusty blue and sand"})
    for place in (StageBackground(id="a", theme="classroom"), StageBackground(id="b", theme="beach", time_of_day="night")):
        out = painted_background(None, place, tmp_path, width=270, height=480, seed_key="x", **style)  # no image model
        picture = Image.open(out)
        assert picture.size == (270, 480) and len(set(picture.resize((27, 48)).getdata())) > 20
    stage = Image.new("RGB", (540, 960), (236, 226, 204))
    for expression in ("shocked", "angry", "laughing", "confused", "sad", "excited", "skeptical"):
        for spec in (_girl(), CharacterSpec(id="m", name="m", rig_type="monkey")):
            toon_rig.draw_toon(stage, 270, 600, 1.2, spec, "talk", expression, "left", 0.4, True, 0.5, style="doodle")


def test_comedy_sound_effects_are_understood_and_synthesised():
    from app.modules.video_rendering import sfx
    from app.modules.video_rendering.captions import SAMPLE_RATE
    from app.schemas.script import SfxEvent

    cues = [SfxEvent.model_validate({"cue": raw}).cue for raw in ("Boing!", "record scratch", "sad trombone", "ba dum tss",
                                                                  "awkward crickets", "bike horn", "slide whistle", "door slam")]
    assert cues == ["boing", "record_scratch", "sad_trombone", "rimshot", "crickets", "honk", "slide_whistle", "thud"]
    for name in ("boing", "slide_whistle", "rimshot", "record_scratch", "sad_trombone", "crickets", "honk"):
        samples = sfx._synth_sfx(name)
        assert 0.2 < len(samples) / SAMPLE_RATE < 3 and 0.2 < max(abs(v) for v in samples) <= 1.0, name


def test_props_follow_their_actor_when_the_cast_is_staged_large():
    from app.modules.video_types.scene_director import _FEET_UNITS, _UNIT, foreground_staging, stage_in_foreground

    data = {"template": {"spec": {"characters": {"source": "procedural_rig"}, "places": {"source": "flat_stage"}}}}
    assert foreground_staging(data)
    scene = {"actors": [{"character_id": "a", "x": 0.3, "y": 0.7, "pose": "sit"}, {"character_id": "b", "x": 0.7, "y": 0.7}],
             "props": [{"kind": "desk", "from_x": 0.4, "from_y": 0.64, "to_x": 0.4, "to_y": 0.64},
                       {"kind": "cup", "from_x": 0.72, "from_y": 0.3, "to_x": 0.72, "to_y": 0.3}]}
    stage_in_foreground(scene, data)
    a, b = sorted(scene["actors"], key=lambda x: x["x"])
    desk, cup = scene["props"]
    unit = _UNIT * (9 / 16) * a["scale"]
    assert desk["scale"] > 1.5 and cup["scale"] > 1.5  # grown with the cast
    assert abs(desk["from_y"] + 64 / 1450 * (9 / 16) * desk["scale"] - (a["y"] + _FEET_UNITS * unit)) < 0.01  # legs on the floor
    assert b["y"] - 0.6 * unit - 1e-3 <= cup["from_y"] <= b["y"] + 0.6 * unit + 1e-3  # in reach, not above the head


def test_robots_are_toons_built_from_their_description():
    from app.modules.video_rendering.engines.toon_robot import robot_design

    screen = robot_design(CharacterSpec(id="b", name="Botu", rig_type="robot",
                                        appearance_prompt="a silver square-bodied robot with a digital screen face"))
    assert screen.screen_face and screen.square and screen.wheels == ""
    wheel = robot_design(CharacterSpec(id="w", name="Bombi", rig_type="robot", appearance_prompt="robot with a single wheel"))
    assert wheel.wheels == "one" and not wheel.screen_face
    assert robot_design(CharacterSpec(id="r", name="R", rig_type="robot")).body != (242, 201, 165)  # metal, not skin
    for pose, expression in (("celebrate", "laughing"), ("walk", "shocked"), ("point", "angry"), ("sit", "sad")):
        for facing in ("left", "right"):
            stage = Image.new("RGB", (540, 960), (200, 200, 200))
            toon_rig.draw_toon(stage, 270, 600, 1.3, CharacterSpec(id="b", name="Botu", rig_type="robot"), pose, expression,
                               facing, 0.4, True, 0.5)
            box = ImageChops.difference(stage, Image.new("RGB", stage.size, (200, 200, 200))).getbbox()
            assert box is not None and box[0] < 270 < box[2]


def test_a_cast_member_looks_the_same_whatever_id_the_script_gives():
    looks = {
        toon_rig.design_for(CharacterSpec(id=script_id, name="पापा", rig_type="human", cast_id="11abc15e",
                                          appearance_prompt="Indian father with a moustache, checked shirt, glasses"))
        for script_id in ("papa", "पापा", "apa", "char_papa")
    }
    assert len(looks) == 1
