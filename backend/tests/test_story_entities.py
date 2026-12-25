"""Story entities: what a script mentions (vehicles, landmarks, objects, effects) must reach the screen."""

import io

from PIL import Image

from app.modules.video_rendering.engines import puppet_2d
from app.modules.video_rendering.scene_validator import repair_scene_for_regeneration, validate_scene_spec
from app.modules.video_types.entities import (
    build_entity_registry,
    extract_scene_entities,
    infer_entity_action,
    story_vehicle_of,
)
from app.modules.video_types.presets import RenderConfig
from app.modules.video_types.scene_director import build_story_blueprint
from app.schemas.script import PropBeat, ScriptPayload, StageBackground


def _scene(narration, visual, action, setting, beat="rising", actors=None, props=None):
    return {
        "narration": narration,
        "visual_prompt": visual,
        "action_description": action,
        "setting_description": setting,
        "story_beat": beat,
        "duration_seconds": 7,
        "actors": actors or [],
        "props": props or [],
    }


def _payload(scenes, *, characters, backgrounds, title="An original story for testing", topic="Original story"):
    return ScriptPayload.model_validate(
        {
            "topic": topic,
            "audience": "Families",
            "format": "short",
            "video_type": "2d_animated",
            "characters": characters,
            "stage_backgrounds": backgrounds,
            "duration_target_seconds": 35,
            "scenes": scenes,
            "voice": {"tone": "warm", "speed": "natural", "emotion": "excited"},
            "cta": "Follow for the next story.",
            "title": title,
            "description": "An original animated story made for testing the pipeline.",
            "tags": ["story"],
            "thumbnail_concept": "The hero and the main object",
            "series": "Tests",
        }
    )


DRIVER = {
    "id": "karan", "name": "Karan", "role": "driver", "rig_type": "human", "costume": "uniform",
    "skin_color": "#C48A69", "outfit_color": "#FF5722", "accent": "#212121", "hair_color": "#1A1A1A",
    "appearance_prompt": "Rugged mechanic in an orange jumpsuit",
}


def _swamp_race() -> ScriptPayload:
    """Mirrors the production script whose video showed only a person: no props, a swamp coerced to desert."""
    return _payload(
        [
            _scene("एक ही गियर बचा था, और सामने था मौत का दलदल!",
                   "A rugged driver inside a heavy off-road truck cockpit, black mud splashing outside",
                   "Karan grips the steering wheel tight as thick black mud splashes against the windshield.",
                   "Karan's custom crawler dives into black swamp mud.", "intro",
                   actors=[{"character_id": "karan", "x": 0.5, "y": 0.7, "pose": "work"}]),
            _scene("करन का भारी वाहन दलदल के बीचों-बीच फंस गया, और फ्रंट एक्सल टूट गया!",
                   "Close up of a heavy truck front axle snapping under strain",
                   "The front axle snaps with a sharp metallic crack.",
                   "The Iron Swamp pit where sludge engulfs the crawler's tires.", "inciting",
                   actors=[{"character_id": "karan", "x": 0.5, "y": 0.7, "pose": "think"}]),
            _scene("हूड से लपटें उठने लगीं और गाड़ी आखिरी मिट्टी की दीवार के ऊपर हवा में उछल पड़ी!",
                   "A heavy off-road truck flying through the air over a muddy ramp, flames bursting from the hood",
                   "The crawler launches into a flying leap over the mud wall while flames burst from the hood.",
                   "The Iron Swamp finish line barrier.", "climax",
                   actors=[{"character_id": "karan", "x": 0.5, "y": 0.7, "pose": "celebrate"}]),
            _scene("गाड़ी हवा में पलट गई, लेकिन फिनिश लाइन पार करते ही उसने ट्रॉफी जीत ली!",
                   "A truck crashing into scrap metal across a finish line, glowing trophy nearby",
                   "The truck crosses upside down past the checkered finish banner while Karan safely rolls out.",
                   "The finish line over the debris of the Iron Swamp track.", "resolution",
                   actors=[{"character_id": "karan", "x": 0.5, "y": 0.7, "pose": "celebrate"}]),
        ],
        characters=[DRIVER],
        backgrounds=[{
            "id": "iron_swamp", "theme": "desert", "time_of_day": "night", "weather": "rain",
            "description": "The desolate Iron Swamp during a midnight monsoon with black sludge and metal debris.",
            "prompt": "Dark industrial swamp at midnight, black mud pools, rusted metal scraps",
            "elements": ["Black mud pools", "Rusted iron scraps"],
        }],
        title="The Last Gear Standing in the Iron Swamp",
        topic="Off-road truck racing",
    )


def test_entity_extraction_is_multilingual_and_avoids_false_matches():
    assert extract_scene_entities("A red sports car zooms past the finish line") == ["car", "finish_flag"]
    assert extract_scene_entities("हवाई जहाज बादलों के ऊपर उड़ा") == ["airplane"]
    assert extract_scene_entities("कबीर अपनी नाव लेकर निकला") == ["boat"]
    # Hindi words that merely contain an entity word, and English verbs that look like nouns
    assert extract_scene_entities("सरकार ने आगे कहा कि पुलिस आएगी") == []
    assert extract_scene_entities("She trains every day; the boat rocks gently; her life cycle") == ["boat"]
    # Generic vehicle words resolve to the story's vehicle
    assert extract_scene_entities("करन का भारी वाहन फंस गया", story_vehicle="truck") == ["truck"]
    assert extract_scene_entities("The front axle snaps", story_vehicle="truck") == ["truck"]


def test_entity_actions_come_from_generic_verbs():
    assert infer_entity_action("truck", "the truck crashes and flips upside down") == "crash"
    assert infer_entity_action("car", "the car launches into a flying leap over the ramp") == "jump"
    assert infer_entity_action("truck", "the truck is stuck in the mud") == "stuck"
    assert infer_entity_action("airplane", "the plane races across the sky") == "fly"
    assert infer_entity_action("boat", "the boat drives through the waves") == "float"
    assert infer_entity_action("rocket", "the rocket waits on the launch pad") == "none"
    assert infer_entity_action("rocket", "the rocket lifts off") == "fly"
    assert infer_entity_action("fire", "anything") == "burn"


def test_registry_keeps_one_identity_per_entity_across_scenes():
    payload = _swamp_race()
    registry = build_entity_registry([s.model_dump() for s in payload.scenes], story_text=payload.title)
    assert story_vehicle_of(registry) == "truck"
    assert registry["truck"]["scenes"] == [0, 1, 2, 3]
    assert {"fire", "finish_flag", "trophy"} <= set(registry)


def test_validator_flags_a_script_whose_scenes_drop_their_subjects():
    payload = _swamp_race()
    report = validate_scene_spec(payload, 0, "2d_animated")
    assert not report["passed"]
    assert report["score"] < 100
    assert "truck" in report["entities_expected"]
    assert any("truck" in issue for issue in report["issues"])
    assert any("swamp" in issue and "desert" in issue for issue in report["issues"])


def test_blueprint_maps_every_entity_with_continuity_riders_and_effects():
    payload, blueprints = build_story_blueprint(_swamp_race(), "2d_animated")
    assert payload.stage_backgrounds[0].theme == "swamp"  # described as a swamp, not a desert
    truck = next(e for e in payload.story_entities if e.kind == "truck")
    assert truck.primary and truck.scenes == [0, 1, 2, 3]

    for index, scene in enumerate(payload.scenes):
        vehicles = [p for p in scene.props if p.kind == "truck"]
        assert len(vehicles) == 1, f"scene {index} lost the truck"
        assert vehicles[0].entity_id == truck.id and vehicles[0].color == truck.color
        report = validate_scene_spec(payload, index, "2d_animated")
        assert report["passed"], report["issues"]
        assert report["score"] == 100.0

    first, stuck, jump, crash = payload.scenes
    assert first.props[0].rider == "karan" and first.props[0].action == "drive"
    assert stuck.props[0].action == "stuck"
    assert jump.props[0].action == "jump"
    fire = next(p for p in jump.props if p.kind == "fire")
    assert fire.attach_to == truck.id
    assert crash.props[0].action == "crash" and crash.props[0].rider is None  # "rolls out"
    karan = next(a for a in crash.actors if a.character_id == "karan")
    assert abs(karan.x - 0.5) > 0.2  # stepped out of the vehicle's path
    assert {"finish_flag", "trophy"} <= {p.kind for p in crash.props}
    assert blueprints[2]["entities"][0]["kind"] == "truck"


def test_repair_restores_missing_entities_for_one_scene():
    payload = _swamp_race()
    repaired, blueprint = repair_scene_for_regeneration(payload, 2, "2d_animated")
    assert {"truck", "fire"} <= {p.kind for p in repaired.scenes[2].props}
    assert validate_scene_spec(repaired, 2, "2d_animated")["checks"]["entity_coverage"]
    assert blueprint["entities_expected"][0] == "truck"


def test_entities_are_category_independent():
    pilot = {**DRIVER, "id": "mira", "name": "Mira", "role": "astronaut pilot", "appearance_prompt": "astronaut in a white suit"}
    space = _payload(
        [
            _scene("Mira waits in the rocket on the launch pad.", "Rocket on the launch pad", "Mira checks the controls", "Launch pad", "intro",
                   actors=[{"character_id": "mira", "x": 0.5, "y": 0.7, "pose": "sit"}]),
            _scene("The rocket lifts off in a cloud of smoke!", "Rocket launching with smoke", "The rocket takes off", "Launch pad", "inciting"),
            _scene("A huge boulder tumbles toward her.", "Rocket dodging a boulder", "Mira steers around the boulder", "Deep space", "climax"),
            _scene("Mira lands and raises a golden trophy.", "Astronaut holding a trophy", "Mira waves the trophy", "Moon base", "resolution",
                   actors=[{"character_id": "mira", "x": 0.5, "y": 0.7, "pose": "celebrate"}]),
        ],
        characters=[pilot],
        backgrounds=[{"id": "pad", "theme": "space_station", "time_of_day": "night", "weather": "stars"}],
    )
    out, _ = build_story_blueprint(space, "2d_animated")
    rocket = [p for p in out.scenes[1].props if p.kind == "rocket"][0]
    assert rocket.action == "fly" and rocket.to_y < rocket.from_y  # lifts off upward
    assert any(p.kind == "smoke" and p.attach_to == rocket.entity_id for p in out.scenes[1].props)
    assert out.scenes[0].props[0].action == "none"  # parked on the launch pad, not launching
    assert any(p.kind == "trophy" for p in out.scenes[3].props)

    # Stories without vehicles or objects get no extra entities (no regressions for character stories)
    doctor = {**DRIVER, "id": "bholu", "name": "Bholu", "role": "doctor", "rig_type": "bear", "appearance_prompt": "bear doctor"}
    clinic = _payload(
        [
            _scene("Dr. Bholu listens to the rabbit's heartbeat.", "Bear doctor with stethoscope", "Bholu examines", "Forest clinic", "intro"),
            _scene("He smiles kindly.", "Bear doctor smiling", "Bholu smiles", "Forest clinic", "rising"),
            _scene("The rabbit feels better.", "Happy rabbit", "The rabbit hops", "Forest clinic", "climax"),
            _scene("Everyone is happy.", "Happy friends", "They wave goodbye", "Forest clinic", "resolution"),
        ],
        characters=[doctor],
        backgrounds=[{"id": "clinic", "theme": "forest_clinic"}],
    )
    out, _ = build_story_blueprint(clinic, "2d_animated")
    assert out.story_entities == []
    assert all(p.kind not in {"car", "truck", "fire", "custom_object"} for s in out.scenes for p in s.props)
    assert out.stage_backgrounds[0].theme == "forest_clinic"


def test_schema_maps_writer_kinds_and_never_drops_unknown_objects():
    assert PropBeat(kind="monster truck").kind == "truck"
    assert PropBeat(kind="Flames").kind == "fire"
    assert PropBeat(kind="Finish-Line").kind == "finish_flag"
    unknown = PropBeat(kind="hoverboard")
    assert unknown.kind == "custom_object" and unknown.label == "hoverboard"
    assert StageBackground(id="a", theme="Race Track").theme == "race_track"
    assert StageBackground(id="a", theme="marsh").theme == "swamp"


def test_puppet_engine_draws_vehicle_with_rider(monkeypatch):
    payload, _ = build_story_blueprint(_swamp_race(), "2d_animated")
    scene = payload.scenes[0]
    config = RenderConfig(width=360, height=640, fps=15)
    frames_out: list[bytes] = []

    class FakeProc:
        def __init__(self, *args, **kwargs):
            self.stdin = io.BytesIO()
            self.stdin.close = lambda: frames_out.append(self.stdin.getvalue())  # type: ignore[method-assign]
            self.stderr = None

        def wait(self, timeout=None):
            return 0

        def poll(self):
            return 0

    monkeypatch.setattr(puppet_2d.subprocess, "Popen", FakeProc)
    bg = payload.stage_backgrounds[0]
    stage = puppet_2d.build_stage_background(config.width, config.height, bg)
    puppet_2d.render_puppet_scene(
        ffmpeg="ffmpeg", out_path=None, scene=scene, scene_index=0, frames=6, config=config,  # type: ignore[arg-type]
        cast={c.id: c for c in payload.characters}, stage_bg=stage, bg_spec=bg,
    )
    raw = frames_out[0]
    size = config.width * config.height * 3
    frame = Image.frombytes("RGB", (config.width, config.height), raw[3 * size:4 * size])
    truck_rgb = (0xEA, 0x58, 0x0C)
    near = sum(
        1 for px in frame.getdata()
        if abs(px[0] - truck_rgb[0]) < 30 and abs(px[1] - truck_rgb[1]) < 30 and abs(px[2] - truck_rgb[2]) < 30
    )
    assert near > 400, "the truck should be clearly visible in the frame"


def test_same_premise_with_a_new_title_is_a_duplicate_across_topics():
    from app.modules.stories.similarity import Known, assess, premise_vector
    from app.textutil import tokenize

    old = ("Bolt's Mall Escape", "A nervous delivery robot gets lost in a giant shopping mall and must find its way out before closing time. It discovers the escalator is its greatest enemy.")
    known = [Known("x", old[0], set(), tokenize(old[0]), False, premise_vector(old[1]))]
    reworded = assess("Trapped After Hours", "A nervous delivery robot gets stuck inside a huge shopping mall and has to escape before it closes. The escalator turns out to be its biggest enemy.", set(), known)
    assert reworded.duplicate and "Same premise" in reworded.reason
    different = assess("Ember Bakes", "A tiny dragon who cannot breathe fire enters a baking contest and accidentally toasts the judges bread, winning first prize.", set(), known)
    assert not different.duplicate


def test_an_invisible_thing_is_not_drawn():
    assert "sword" in extract_scene_entities("कबीर तलवार घुमाता है")
    assert extract_scene_entities("अदृश्य तलवार! दुनिया में सिर्फ़ एक!") == []
    assert extract_scene_entities("He holds an invisible sword") == []
