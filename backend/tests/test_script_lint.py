import json

from app.modules.script_generation.fallback import build_template_script
from app.modules.script_generation.lint import lint_script


def _family_script() -> dict:
    payload = build_template_script("Why the moon follows us", "what_if", "the moon", "families")
    payload["characters"] = [{"id": "bunty", "name": "बंटी", "rig_type": "child"},
                             {"id": "mummy", "name": "मम्मी", "rig_type": "human"}]
    payload["stage_backgrounds"] = [{"id": "home", "theme": "modern_room"}, {"id": "street", "theme": "city_street"}]
    for scene in payload["scenes"]:
        scene["background_id"] = "home"
        scene["actors"] = [{"character_id": "bunty"}, {"character_id": "mummy"}]
        scene["lines"] = [{"speaker": "mummy", "text": "बंटी, होमवर्क हुआ?"}, {"speaker": "bunty", "text": "हाँ मम्मी!"}]
    return payload


def test_clean_script_has_no_problems():
    assert lint_script(_family_script(), "hi") == []


def test_lint_finds_what_viewers_notice():
    payload = _family_script()
    payload["title"] = "बंटी की طرف कहानी"
    payload["scenes"][0]["lines"].append({"speaker": "guest_uncle", "text": "नमस्ते!"})
    payload["scenes"][1]["lines"][1] = {"speaker": "bunty", "text": "बंटी, जल्दी आओ!"}
    payload["scenes"][2]["actors"] = [{"character_id": "bunty"}]
    payload["scenes"][3]["props"] = [{"kind": "car"}]
    payload["scenes"][4]["background_id"] = "street"
    payload["scenes"][4]["props"] = [{"kind": "car"}]
    problems = lint_script(payload, "hi")
    text = json.dumps(problems, ensure_ascii=False)
    assert problems[0].startswith("Lines are given to speakers who are not in characters (guest_uncle)")
    assert "title has letters from another script" in text
    assert "Scene 2: बंटी calls out their own name" in text
    assert "Scene 3: मम्मी speaks but is not on stage" in text
    assert "Scene 4: a car inside a modern room" in text and "Scene 5" not in text


def test_speaker_given_by_name_is_accepted():
    payload = _family_script()
    payload["scenes"][0]["lines"][0]["speaker"] = "मम्मी"
    assert lint_script(payload, "hi") == []


def test_comic_timing_gaps():
    from app.modules.voice_generation.performance import LinePlan, PUNCH_GAP_S, REPLY_GAP_S, SPEAKER_GAP_S, line_gap

    def line(speaker, text, emotion=""):
        return LinePlan(speaker, text, "v", None, emotion)

    setup, answer = line("mummy", "होमवर्क हुआ?"), line("bunty", "हाँ मम्मी!")
    assert line_gap(setup, answer, story_beat="rising", punch=False) == REPLY_GAP_S
    assert line_gap(answer, line("mummy", "अच्छा", "deadpan"), story_beat="rising", punch=False) > SPEAKER_GAP_S
    assert line_gap(answer, line("botu", "प्रोसेसिंग"), story_beat="climax", punch=True) == PUNCH_GAP_S
    assert line_gap(answer, line("bunty", "चलो"), story_beat="intro", punch=True) < REPLY_GAP_S


def _in_or_out(cam, actor, reach):
    from app.modules.video_rendering.shots import STAGE_FACTOR, VIEW_FACTOR

    hw = VIEW_FACTOR / STAGE_FACTOR / cam.zoom / 2
    lo, hi = actor.x - reach[0], actor.x + reach[1]
    fully_out = hi <= cam.x - hw + 1e-6 or lo >= cam.x + hw - 1e-6
    fully_in = lo >= cam.x - hw - 1e-6 and hi <= cam.x + hw + 1e-6
    return fully_out or fully_in


def test_close_shots_never_cut_a_bystander_or_their_arm():
    from app.modules.video_rendering.shots import STAGE_FACTOR, VIEW_FACTOR, Cam, _reach, clean_edges
    from app.schemas.script import ActorBeat

    mummy = ActorBeat(character_id="m", x=0.5, scale=1.7)
    for facing in ("right", "left"):
        dadaji = ActorBeat(character_id="d", x=0.3, scale=1.7, facing=facing, pose="point")
        fixed = clean_edges(Cam(0.5, 0.5, 2.2), {"m"}, [mummy, dadaji], 0.5, 1080, 1920)
        assert _in_or_out(fixed, dadaji, _reach(dadaji, 1080, 1920, arms=True)), (facing, fixed)
        hw = VIEW_FACTOR / STAGE_FACTOR / fixed.zoom / 2
        back, front = _reach(mummy, 1080, 1920, arms=False)
        assert fixed.x - hw <= 0.5 - back + 1e-6 and 0.5 + front <= fixed.x + hw + 1e-6
    far = ActorBeat(character_id="f", x=0.86, scale=1.0, facing="left", pose="point")  # points into the shot from the right
    slid = clean_edges(Cam(0.6, 0.5, 2.2), {"m"}, [mummy, far], 0.5, 1080, 1920)
    assert slid.zoom == 2.2 and slid.x != 0.6
    assert _in_or_out(slid, far, _reach(far, 1080, 1920, arms=True))


def test_a_described_room_stays_a_room_when_the_story_mentions_a_robot():
    from app.modules.video_types.scene_director import reconcile_backgrounds

    rooms = reconcile_backgrounds(
        [{"id": "home", "theme": "modern_room", "description": "एक साधारण भारतीय ड्रॉइंग रूम: सोफ़ा, खिड़की और घड़ी"}],
        topic="बोटू रोबोट और वाई-फाई", title="robot game night",
        scenes=[{"narration": "Botu the robot plays the game", "setting_description": "robot lab gadgets"}],
    )
    assert rooms[0]["theme"] == "modern_room"
