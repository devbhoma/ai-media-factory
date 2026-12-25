"""Cinematic format: per-video look, character sheets, shots from narration length, camera moves."""

from types import SimpleNamespace

from PIL import Image

from app.modules.video_rendering import cinematic as cine
from app.schemas.script import ActorBeat, CharacterSpec, Scene


def _scene(seconds=7.5, beat="intro", lines=None):
    return Scene.model_validate({
        "visual_prompt": "x", "narration": "Meera finds a glowing kite in the rain and Arjun laughs.",
        "duration_seconds": seconds, "story_beat": beat, "action_description": "Meera lifts a glowing kite",
        "actors": [ActorBeat(character_id="meera").model_dump(), ActorBeat(character_id="arjun").model_dump()],
        "lines": lines or [],
    })


def test_bible_avoids_recent_looks_and_series_keep_theirs():
    recent = [{"style": s, "palette": p} for s, p in zip(list(cine.STYLES)[:4], cine.PALETTES[:4])]
    for seed in ("a", "b", "c", "d", "e"):
        bible = cine.choose_bible(seed, recent)
        assert bible.style not in {r["style"] for r in recent} and bible.palette not in {r["palette"] for r in recent}
    assert cine.choose_bible("a", recent) == cine.choose_bible("a", recent)  # same episode, same look
    locked = cine.choose_bible("a", recent, locked={"style": "clay", "palette": "rich jewel tones"})
    assert locked.style == "clay" and locked.palette == "rich jewel tones"
    looks = {cine.choose_bible(str(i), []).style for i in range(40)}
    assert len(looks) >= 6


def test_shot_count_follows_narration_length_not_a_fixed_number():
    ids = ["meera", "arjun"]
    assert len(cine.plan_scene_shots(_scene(), 2.0, scene_index=1, cast_ids=ids)) == 1
    assert len(cine.plan_scene_shots(_scene(), 7.5, scene_index=1, cast_ids=ids)) == 3
    long = cine.plan_scene_shots(_scene(), 14.0, scene_index=1, cast_ids=ids)
    assert len(long) == 6 and long[0].start == 0 and long[-1].end == 1
    assert len({s.kind for s in long}) >= 4 and len({s.move for s in long}) >= 3


def test_shots_follow_the_speaker_and_open_close():
    lines = [{"speaker": "meera", "text": "Arjun, look, the kite is glowing all by itself!"},
             {"speaker": "arjun", "text": "Kites do not glow, Meera. Do they?"}]
    shots = cine.plan_scene_shots(_scene(lines=lines), 5.0, scene_index=0, cast_ids=["meera", "arjun"], opening=True)
    assert shots[0].kind == "close" and shots[0].subjects == ["meera"] and shots[0].speaker == "meera"
    assert shots[0].move == "push_in"
    assert shots[1].speaker == "arjun"


def test_character_sheet_and_shot_prompts():
    bible = cine.choose_bible("x", [])
    spec = CharacterSpec(id="meera", name="Meera", rig_type="human",
                         appearance_prompt="10-year-old girl, curly hair in two puffs, round glasses, yellow raincoat",
                         personality="curious")
    sheet = cine.sheet_prompt(spec, bible)
    assert "curly hair" in sheet and "plain light grey" in sheet and "all of it visible" in sheet and "curious" in sheet
    bare = CharacterSpec(id="b", name="Bolt", rig_type="robot", costume="none", hair_style="none")
    assert cine.character_description(bare).startswith("robot")
    shot = cine.plan_scene_shots(_scene(), 2.0, scene_index=2, cast_ids=["meera", "arjun"])[0]
    prompt = cine.shot_prompt(_scene(), shot, bible, {"meera": "Meera", "arjun": "Arjun"}, "a rainy market lane")
    assert "rainy market lane" in prompt and "Meera" in prompt and cine.STYLES[bible.style] in prompt
    described = cine.shot_prompt(_scene(), shot, bible, {"meera": "Meera", "arjun": "Arjun"}, "a lane",
                                 {"meera": cine.look(spec), "arjun": "a tall boy in a blue cap"})
    assert "yellow raincoat" in described and "curious" not in described  # the look travels, not the personality
    assert "keep exactly the colours of their reference" in described


def test_shots_of_one_scene_ask_for_different_set_ups_and_moments():
    bible = cine.choose_bible("x", [])
    scene = _scene()
    scene.narration = "Meera looks up. The kite is stuck. Arjun laughs. They climb the wall together!"
    shots = cine.plan_scene_shots(scene, 10.0, scene_index=1, cast_ids=["meera", "arjun"])
    prompts = [cine.shot_prompt(scene, s, bible, {"meera": "Meera", "arjun": "Arjun"}, "a lane") for s in shots]
    assert len({p.split(".")[0] for p in prompts}) == len(prompts)  # each opens with its own framing
    assert prompts[0].startswith(cine.FRAMING[shots[0].kind].split(".")[0])
    moments = [cine.shot_moment(scene, s) for s in shots if not s.speaker]
    assert len(set(moments)) > 1


def test_camera_moves_stay_inside_the_picture():
    for move in cine.MOVES:
        for t in (0.0, 0.5, 1.0):
            left, top, right, bottom = cine._camera_box(move, t, 1080, 1920)
            assert -0.01 <= left and -0.01 <= top and right <= 1080.01 and bottom <= 1920.01
    assert cine._camera_box("push_in", 0, 1080, 1920) != cine._camera_box("push_in", 1, 1080, 1920)


def test_render_shots_writes_exact_frames(tmp_path):
    import shutil
    import subprocess

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        import pytest
        pytest.skip("ffmpeg not installed")
    pictures = []
    for i, colour in enumerate([(200, 60, 60), (60, 200, 60)]):
        path = tmp_path / f"p{i}.png"
        Image.new("RGB", (216, 384), colour).save(path)
        pictures.append((path, cine.ShotPlan("medium", "push_in", i / 2, (i + 1) / 2)))
    config = SimpleNamespace(width=216, height=384, fps=10, ffmpeg_preset="ultrafast", ffmpeg_crf=30,
                             show_subtitles=False, show_title=False, show_on_screen_text=False)
    out = tmp_path / "scene.mp4"
    cine.render_shots(ffmpeg, out, pictures, 25, config)
    probe = subprocess.run([shutil.which("ffprobe"), "-v", "error", "-count_frames", "-select_streams", "v:0",
                            "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(out)],
                           capture_output=True, text=True)
    assert probe.stdout.strip() == "25"


def test_hex_colours_become_words():
    assert cine._colour_word("#2563EB") == "blue" and cine._colour_word("#8B5A2B") == "brown"
    assert cine._colour_word("teal") == "teal" and cine._colour_word("#zzzzzz") == ""
    spec = CharacterSpec(id="r", name="Ravi", rig_type="human", costume="lab_coat", outfit_color="#F8FAFC",
                         hair_style="short", hair_color="#1A1A1A")
    text = cine.character_description(spec)
    assert "#" not in text and "white lab coat" in text and "black short hair" in text


def test_character_look_drops_the_writers_drawing_style():
    from app.modules.video_rendering.cinematic import strip_style

    assert strip_style("A hero with a racing helmet, 2D vector style") == "A hero with a racing helmet"
    assert strip_style("A tall robot with a teal chest light, in Pixar-like 3D style.") == "A tall robot with a teal chest light"
    assert strip_style("Girl with a stylish green hat") == "Girl with a stylish green hat"


def test_hindi_narration_never_reaches_the_picture_model_as_a_quote():
    from types import SimpleNamespace

    bible = cine.choose_bible("x", [])
    scene = _scene()
    scene.narration = "मीरा ने ऊपर देखा। पतंग फँस गई!"
    shots = cine.plan_scene_shots(scene, 5.0, scene_index=1, cast_ids=["meera"])
    for shot in shots:
        shot.speaker, shot.line = "", ""
    bare = cine.shot_prompt(scene, shots[0], bible, {"meera": "मीरा"}, "a lane")
    assert "मीरा ने" not in bare and "पतंग" not in bare

    class Writer:
        def complete(self, system, user, **kwargs):
            return SimpleNamespace(text='{"moments": ["Meera looks up at a kite", "The kite is stuck in a tree"]}')

    assert cine.english_moments(Writer(), scene, shots, {"meera": "मीरा"}) == min(2, len(shots))
    assert "Meera looks up at a kite" in cine.shot_prompt(scene, shots[0], bible, {"meera": "Meera"}, "a lane")

    class Broken:
        def complete(self, *a, **k):
            raise RuntimeError("quota")

    assert cine.english_moments(Broken(), scene, shots, {}) == 0


def test_characters_are_named_in_letters_the_picture_model_reads_and_tied_to_their_reference():
    from types import SimpleNamespace

    names = cine.prompt_names({"bal_krishna": SimpleNamespace(name="बाल कृष्ण"), "meera": SimpleNamespace(name="Meera")})
    assert cine.prompt_names({"char_ram": SimpleNamespace(name="श्री राम"), "char_1": SimpleNamespace(name="राजू")}) == \
        {"char_ram": "Ram", "char_1": "Char 1"}
    spec = CharacterSpec(id="ram", name="श्री राम", role="hero",
                         appearance_prompt="श्री राम, Lord Rama, blue-skinned prince, golden crown; outfit #F2C230, skin #3E6FB5, casual")
    assert cine.look(spec) == "Lord Rama, blue-skinned prince, golden crown"
    assert names == {"bal_krishna": "Bal Krishna", "meera": "Meera"}
    bible = cine.VisualBible("cel_2d", "golden-hour ambers", "golden hour backlight", 1)
    shot = cine.ShotPlan("medium", "push_in", 0, 1, ["meera", "bal_krishna"], moment="They smile")
    prompt = cine.shot_prompt(_scene(), shot, bible, names, "a lane", referenced=["meera", "bal_krishna"])
    assert "Meera is the character in reference picture 1 and Bal Krishna is the character in reference picture 2" in prompt
    assert "each appears only once" in prompt and "कृष्ण" not in prompt
    assert "reference picture 1" not in cine.shot_prompt(_scene(), shot, bible, names, "a lane")


class _Judge:
    def __init__(self, **answer):
        self.answer = answer

    def complete(self, system, user, **options):
        import json

        return SimpleNamespace(text=json.dumps(self.answer), input_tokens=1, output_tokens=1, model="m", provider="ollama")


def test_the_local_check_fails_doubles_strangers_and_things_of_another_time():
    from app.modules.video_rendering import picture_check as pc

    cast = [{"name": "Rama", "look": "blue prince"}, {"name": "Lakshmana", "look": "fair prince"}]
    good = {"people": ["a", "b"], "same_character_twice": False, "missing_or_changed": [], "broken_body": False, "wrong_things": []}
    judge = lambda **change: pc.check_shot_locally(_Judge(**{**good, **change}), b"x", cast, "a forest")  # noqa: E731
    assert judge().passed and judge().score == 100
    assert not judge(same_character_twice=True).passed
    assert judge(missing_or_changed=["Rama looks older"]).missing == ["Rama"]
    assert not judge(wrong_things=["neon signs"]).passed and judge(wrong_things=["none"]).passed
    assert judge(people=["a", "b", "c"]).passed  # a passer-by alone is no reason to draw again

    class Broken:
        def complete(self, *a, **k):
            from app.integrations.llm import LLMError
            raise LLMError("off", provider="ollama")
    assert pc.check_shot_locally(Broken(), b"x", cast, "").skipped  # never fails a render


def test_local_pictures_show_one_person_each_and_never_a_disguise_beside_the_true_form():
    def member(cid, name, cast_id):
        return CharacterSpec(id=cid, name=name, rig_type="human", cast_id=cast_id)

    cast = {"ram": member("ram", "Ram", "1"), "laxman": member("laxman", "Laxman", "2"),
            "monk": member("monk", "Monk", "3"), "hanuman": member("hanuman", "Hanuman", "3")}
    scene = _scene(lines=[{"speaker": "narrator", "text": "The monk bows to the two princes and shows his true form."},
                          {"speaker": "hanuman", "text": "My lord, I am your servant Hanuman, take me with you!"}])
    scene.actors = [ActorBeat(character_id=c) for c in ("ram", "laxman", "monk", "hanuman")]
    scene.action_description = "Hanuman bows to Ram and Laxman"
    shots = cine.plan_scene_shots(scene, 10.0, scene_index=1, cast_ids=list(cast))
    cine.one_person_each([None, scene], {1: shots}, cast)
    drawn = [s for s in shots if s.kind != "detail"]
    assert all(s.alone and len(s.subjects) == 1 for s in drawn)
    seen = {s.subjects[0] for s in drawn}
    assert "monk" not in seen and {"ram", "hanuman"} <= seen
    assert all(s.subjects == ["hanuman"] for s in drawn if s.speaker == "hanuman")
    names = {cid: spec.name for cid, spec in cast.items()}
    ram = next(s for s in drawn if s.subjects == ["ram"])
    ram.moment = "Ram smiles at Hanuman"
    prompt = cine.shot_prompt(scene, ram, cine.choose_bible("x", []), names, "a forest", referenced=["ram"])
    assert "Hanuman" not in prompt and "Laxman" not in prompt and "exactly one person" in prompt
    ram.moment = "Ram smiles kindly"
    assert "Ram smiles kindly" in cine.shot_prompt(scene, ram, cine.choose_bible("x", []), names, "a forest")


def test_a_picture_of_one_person_with_two_people_fails():
    from app.modules.video_rendering import picture_check as pc

    answer = {"people": ["a", "b"], "same_character_twice": False, "missing_or_changed": [], "broken_body": False, "wrong_things": []}
    assert not pc.check_shot_locally(_Judge(**answer), b"x", [{"name": "Ram", "look": "blue prince"}], "a forest").passed
