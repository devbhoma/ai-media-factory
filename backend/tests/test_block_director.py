from pathlib import Path

import pytest

from app.modules.video_rendering.block_world import director
from app.modules.voice_generation.casting import CastVoice, cast_voices, voice_provider_for
from app.schemas.script import CharacterSpec, Scene, StageBackground

CAST = {cid: CharacterSpec(id=cid, name=cid, block={"skin": "#ffffff", "top": "#ff0000", "scale": scale, "wide": wide})
        for cid, scale, wide in (("a", 1, 1), ("b", 1.7, 1.3), ("c", 0.6, 1), ("d", 1.5, 1.45))}


def make(people="abcd", effects=(), props=(), **actor):
    return Scene(narration="कुछ हुआ", duration_seconds=6, effects=list(effects), props=list(props),
                 actors=[{"character_id": cid, "x": 0.1 + n * 0.25, **actor} for n, cid in enumerate(people)])


def plan(scene, speech=(), width=1080, height=1920, **more):
    return director.scene_plan(scene, cast=CAST, background=StageBackground(id="x", place="lava"), frames=180, fps=30, width=width, height=height,
                               speech=list(speech), **more)


@pytest.mark.parametrize("size", [(1080, 1920), (1920, 1080)])
@pytest.mark.parametrize("people", ["a", "ab", "bd", "abcd"])
def test_everybody_is_inside_the_wide_shot(people, size):
    made = plan(make(people), width=size[0], height=size[1])
    assert made["place"] == "lava" and set(made["characters"]) == set(people)
    assert director.outside(made) == []


def test_the_speaker_is_shown_and_no_shot_is_too_short():
    talk = [{"speaker": "a", "start": 0, "end": 2.5, "emotion": "scared"}, {"speaker": "b", "start": 2.8, "end": 3.1}, {"speaker": "c", "start": 3.3, "end": 5}]
    made = plan(make("abc"), talk)
    starts = [shot["start"] for shot in made["shots"]]
    assert starts == sorted(starts) and starts[0] == 0
    assert all(b - a >= 0.85 for a, b in zip(starts, starts[1:]))
    spot = [a["to"][0] for a in made["actions"] if a["who"] == "c" and a.get("to")][-1]
    assert any(3.2 <= shot["start"] < 5 and abs(shot["look"][0] - spot) < 0.01 for shot in made["shots"])
    assert [s["who"] for s in made["speech"]] == ["a", "b", "c"]


def test_magic_sizes_stay_until_a_scene_undoes_them():
    scenes = [make("ab", [{"kind": "grow", "who": "a"}]), make("ab"), make("ab", [{"kind": "normal_size", "who": "a"}]), make("ab")]
    assert [director.sizes_before(scenes, n).get("a", 1.0) for n in range(4)] == [1.0, director.GROWN, director.GROWN, 1.0]


def test_odd_effects_and_people_never_break_a_scene():
    scene = make("ab", [{"kind": "Magic Block", "at_pct": 9}, {"kind": "earthquake"}, "fire", {"kind": "samosa", "who": "nobody"}],
                 [{"kind": "ball"}, {"kind": "food", "attach_to": "b"}, {"kind": "treasure_chest", "attach_to": "a"}])
    assert [e.kind for e in scene.effects] == ["magic_block", "fire", "samosa"]
    made = plan(scene)
    assert all(e.get("at") or e.get("who") in "ab" for e in made["effects"] if e["kind"] not in {"flash", "shake"})
    assert {t["kind"] for t in made["things"]} == {"ball", "treasure_chest"}
    assert director.sounds(scene)[0][0] == "whoosh" or director.sounds(scene)


def test_effect_and_thing_names_match_the_schema_and_the_page():
    from app.schemas.script import SceneEffect

    assert set(SceneEffect.model_fields["kind"].annotation.__args__) == set(director.EFFECTS)
    page = (Path(director.__file__).parent / "web" / "world.js").read_text()
    places = page.split("const PLACES = {")[1].split("\n};")[0]
    assert all(f"  {name}: {{" in places for name in director.PLACES)
    assert all(f'"{kind}"' in page or kind == "box" for kind in director.THINGS)


@pytest.mark.parametrize("words,place", [("a volcano cave", "lava"), ("chocolate house", "candy"), ("old haunted palace", "night"), ("a street", "village")])
def test_a_place_is_found_from_the_words(words, place):
    assert director.place_of(StageBackground(id="p", theme="village", description=words)) == place


def test_a_locked_voice_keeps_its_effect_and_deep_pitch():
    from types import SimpleNamespace

    from app.modules.voice_generation.direction import line_prosody

    voice = "ko-KR-HyunsuMultilingualNeural"
    spec = CharacterSpec(id="m", name="M", voice_locks={"kokoro:hi": {"voice": voice, "pitch": -28, "rate": -4, "effect": "deep"}})
    cast = cast_voices([spec], {"m"}, provider="kokoro", language="hi", settings=SimpleNamespace(hindi_voice="hi-IN-SwaraNeural"))
    assert cast["m"] == CastVoice("m", voice, -28, "", -4, "deep")
    assert voice_provider_for(voice, "kokoro") == "hindi"
    line = line_prosody(emotion="sad", intensity=1, pace="", story_beat=None, is_narrator=False, base_rate_pct=0, pitch_offset_pct=-28)
    assert line.pitch_pct == -28
