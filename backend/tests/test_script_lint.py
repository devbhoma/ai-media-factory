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
