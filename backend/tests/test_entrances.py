from app.modules.video_rendering.entrances import OFF_LEFT, OFF_RIGHT, exit_start, movement_at
from app.modules.video_types.blocking import block_entrances
from app.schemas.script import ActorBeat


def _actor(cid: str, x: float = 0.5, **kw) -> dict:
    return {"character_id": cid, "x": x, "pose": "talk", "expression": "neutral", **kw}


def _scene(action: str, actors: list[dict], place: str = "home") -> dict:
    return {"action_description": action, "visual_prompt": action, "background_id": place, "actors": actors}


def test_action_walks_a_hindi_named_character_in_by_english_name():
    scenes = [
        _scene("Bunty plays on his phone.", [_actor("बंटी")]),
        _scene("Mummy walks in with crossed arms; Bunty freezes.", [_actor("मम्मी", 0.28), _actor("बंटी", 0.72)]),
        _scene("Mummy calls Botu the robot, who rolls in.", [_actor("मम्मी", 0.28), _actor("बोटू", 0.72)]),
    ]
    block_entrances(scenes)
    assert scenes[0]["actors"][0].get("entrance", "") == ""
    assert scenes[1]["actors"][0]["entrance"] == "walk"
    assert not scenes[1]["actors"][1].get("entrance")  # Bunty was already there
    assert not scenes[2]["actors"][0].get("entrance")  # Mummy is still in the room
    assert scenes[2]["actors"][1]["entrance"] == "walk"  # "who rolls in" is Botu


def test_storming_back_runs_and_first_appearance_walks_in():
    scenes = [
        _scene("Bunty sits on the sofa.", [_actor("बंटी")]),
        _scene("Bunty laughs.", [_actor("बंटी")]),
        _scene("Mummy storms back; Bunty hides.", [_actor("मम्मी", 0.2), _actor("बंटी", 0.6)]),
        _scene("Dadaji smiles at everyone.", [_actor("दादाजी", 0.2), _actor("बंटी", 0.6)]),
    ]
    block_entrances(scenes)
    assert scenes[2]["actors"][0]["entrance"] == "run"
    assert scenes[3]["actors"][0]["entrance"] == "walk"  # first time in the room the story is in


def test_exit_and_false_friends():
    scenes = [
        _scene("Papa leaves the phone on the table and returns the remote.", [_actor("पापा")]),
        _scene("Papa sighs and walks out.", [_actor("पापा")]),
        _scene("Papa sits and storms off.", [_actor("पापा", pose="sit")]),
    ]
    block_entrances(scenes)
    assert not scenes[0]["actors"][0].get("exit")
    assert not scenes[0]["actors"][0].get("entrance")
    assert scenes[1]["actors"][0]["exit"] == "walk"
    assert scenes[2]["actors"][0]["exit"] == ""  # seated characters stay put


def test_new_place_does_not_walk_everyone_in():
    scenes = [
        _scene("Bunty at home.", [_actor("बंटी")]),
        _scene("Mummy at the market.", [_actor("मम्मी")], place="market"),
    ]
    block_entrances(scenes)
    assert not scenes[1]["actors"][0].get("entrance")


def test_movement_walks_from_nearest_edge_then_stands_on_mark():
    start = movement_at("a", 0.3, "walk", "", 0.0, 4.0)
    assert start.x == OFF_LEFT and start.pose == "walk" and start.facing == "right"
    mid = movement_at("a", 0.3, "walk", "", 0.4, 4.0)
    assert OFF_LEFT < mid.x < 0.3
    done = movement_at("a", 0.3, "walk", "", 2.0, 4.0)
    assert done.x == 0.3 and not done.moving
    right = movement_at("b", 0.8, "run", "", 0.0, 4.0)
    assert right.x == OFF_RIGHT and right.facing == "left" and right.pose == "run"


def test_exit_waits_for_the_last_line():
    segs = [{"speaker": "a", "start": 0.0, "end": 3.6}]
    assert exit_start("a", "walk", 0.7, 4.0, segs) >= 3.6
    end = movement_at("a", 0.7, "", "walk", 4.0, 4.0, segs)
    assert end.moving and end.x > 0.7 and end.facing == "right"
    assert not movement_at("a", 0.7, "", "walk", 1.0, 4.0, segs).moving


def test_actor_beat_coerces_bad_values():
    beat = ActorBeat.model_validate({"character_id": "a", "entrance": "fly", "exit": None})
    assert beat.entrance == "walk" and beat.exit == ""
