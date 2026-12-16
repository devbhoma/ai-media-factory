import json

import pytest
from sqlalchemy import select

from app.core.errors import AppError
from app.integrations.llm import LLMResult
from app.models import Episode, Script, TopicIdea
from app.modules.channels.service import current_channel, update_settings
from app.modules.script_generation.fallback import build_template_script
from app.modules.script_generation.service import approve_script, generate_script, reopen_script, update_script
from app.modules.trend_research.fixtures import FixtureCollector
from app.modules.trend_research.service import open_snapshot, run_snapshot
from app.schemas.script import ScriptPayload
from app.textutil import text_similarity


def _accept_first(db, series_contains: str) -> TopicIdea:
    channel = current_channel(db)
    snapshot = open_snapshot(db, channel.id)
    run_snapshot(db, snapshot.id, collectors=[FixtureCollector()], llm=None)
    topic = db.scalars(
        select(TopicIdea).where(TopicIdea.title.ilike(f"%{series_contains}%"))
    ).first()
    topic.status = "accepted"
    db.commit()
    return topic


def test_template_scripts_for_different_topics_are_not_duplicates():
    ocean = build_template_script("Five strange facts about the deep ocean", "strange_facts", "angle", "General")
    robot = build_template_script("The funniest robot in the office", "funny_situations", "angle", "General")
    ScriptPayload.model_validate(ocean)
    ScriptPayload.model_validate(robot)
    assert ocean["fact_claims"]
    assert robot["fact_claims"] == []
    assert text_similarity(ocean["narration"], robot["narration"]) < 0.72
    assert text_similarity(ocean["narration"], ocean["narration"]) >= 0.72
    pressure = "समुंदर की गहराई में एक भयानक दबाव छिपा है। कोक की कैन पिचक जाती है।"
    gravity = "अगर गुरुत्वाकर्षण दस सेकंड के लिए बंद हो जाए तो सब कुछ तैरने लगेगा।"
    assert text_similarity(pressure, gravity) < 0.72
    assert text_similarity(pressure, pressure) >= 0.72


def test_fact_claims_block_approval_until_acknowledged(db):
    topic = _accept_first(db, "ocean")
    script = generate_script(db, topic.id, llm=None)
    assert script.payload["generator"] == "template"
    with pytest.raises(AppError):
        approve_script(db, script.id, facts_acknowledged=False)
    approved = approve_script(db, script.id, facts_acknowledged=True)
    episode = db.scalars(select(Episode).where(Episode.script_id == approved.id)).one()
    assert approved.status == "approved"
    assert episode.state == "script_approved"
    episode.state = "qc_failed"
    episode.qc_report = {"passed": False, "failures": ["The spoken timeline ran long."]}
    db.commit()
    draft = reopen_script(db, script.id)
    assert draft.status == "draft"
    assert draft.facts_acknowledged is False
    assert episode.state == "draft"
    assert episode.qc_report is None
    assert approve_script(db, script.id, facts_acknowledged=True).status == "approved"


def test_daily_script_cap(db):
    channel = current_channel(db)
    channel.daily_script_cap = 1
    db.commit()
    first = _accept_first(db, "ocean")
    generate_script(db, first.id, llm=None)
    other = db.scalars(select(TopicIdea).where(TopicIdea.title.ilike("%robot%"))).one()
    other.status = "accepted"
    db.commit()
    with pytest.raises(AppError) as raised:
        generate_script(db, other.id, llm=None)
    assert raised.value.status_code == 429


def test_draft_can_be_edited_and_revalidated(db):
    topic = _accept_first(db, "robot")
    script = generate_script(db, topic.id, llm=None)
    payload = dict(script.payload)
    with pytest.raises(AppError, match="Edit the spoken lines"):
        update_script(db, script.id, {**payload, "narration": "Only change the combined narration."})
    payload["title"] = "The office robot takes Monday off"
    payload["scenes"] = list(payload["scenes"])
    payload["scenes"][0] = dict(payload["scenes"][0])
    opening = "The office robot took Monday off."
    payload["scenes"][0]["narration"] = opening
    updated = update_script(db, script.id, payload)
    assert updated.title == "The office robot takes Monday off"
    assert updated.facts_acknowledged is False
    assert updated.payload["hook"] == opening
    assert updated.narration == " ".join(scene["narration"] for scene in payload["scenes"])
    assert db.scalar(select(Script).where(Script.id == script.id)).status == "draft"


@pytest.mark.parametrize("artwork", ["all_graphics", "unlabeled_art", "empty_image_prompt"])
def test_hindi_draft_recovers_incomplete_artwork_and_preserves_spoken_lines(db, artwork, single_step_scripts):
    update_settings(db, {"language": "hi", "voice_provider": "auto"})
    topic = _accept_first(db, "robot")
    draft = build_template_script(topic.title, "funny_situations", "angle", "General")
    for scene in draft["scenes"]:
        scene["narration"] = "रोबोट ने आज छुट्टी ली।"
        scene["visual_role"] = "graphic"
        scene["visual_prompt"] = ""
    if artwork == "unlabeled_art":
        draft["scenes"][2].pop("visual_role")
        draft["scenes"][2]["image_prompt"] = "A robot waving goodbye from the office doorway"
    if artwork == "empty_image_prompt":
        draft["scenes"][2]["visual_role"] = "image"
        draft["scenes"][2]["visual_prompt"] = "  "

    class Writer:
        calls = 0

        def complete(self, system, user):
            self.calls += 1
            assert "everyday Devanagari" in system
            assert json.loads(user)["language"] == "Hindi (Devanagari)"
            return LLMResult(json.dumps(draft), 100, 100, "test")

    writer = Writer()
    script = generate_script(db, topic.id, llm=writer)
    assert writer.calls == 1
    assert script.payload["language"] == "hi"
    scenes = script.payload["scenes"]
    assert scenes[0]["visual_role"] == "image"
    assert scenes[0]["narration"] in scenes[0]["visual_prompt"]
    assert scenes[1]["visual_role"] == "graphic"
    if artwork == "unlabeled_art":
        assert scenes[2]["visual_role"] == "image"
        assert scenes[2]["visual_prompt"] == draft["scenes"][2]["image_prompt"]
    if artwork == "empty_image_prompt":
        assert scenes[2]["visual_role"] == "image"
        assert scenes[2]["narration"] in scenes[2]["visual_prompt"]
    assert script.payload["hook"] == draft["scenes"][0]["narration"]
    approved = approve_script(db, script.id, facts_acknowledged=True)
    assert approved.narration == " ".join(scene["narration"] for scene in draft["scenes"])


def test_unusable_model_draft_returns_readable_validation_error(db, single_step_scripts):
    topic = _accept_first(db, "robot")
    draft = build_template_script(topic.title, "funny_situations", "angle", "General")
    draft["scenes"] = []

    class Writer:
        def complete(self, system, user):
            assert "input_value" not in user
            return LLMResult(json.dumps(draft), 100, 100, "test")

    with pytest.raises(AppError) as failed:
        generate_script(db, topic.id, llm=Writer())
    assert "at least 4 items" in failed.value.message
    assert "input_value" not in failed.value.message
    assert "pydantic.dev" not in failed.value.message


def test_script_repair_maps_enum_synonyms_and_trims():
    from app.modules.script_generation.fallback import build_template_script
    from app.modules.script_generation.repair import validate_with_repair
    from app.schemas.script import ScriptPayload

    payload = build_template_script("Mud Monsters Night Rally", "gaming", "angle", "General")
    payload["stage_backgrounds"] = [
        {"id": "swamp", "theme": "forest", "time_of_day": "dusk", "weather": "thick fog", "description": "Iron swamp"},
        {"id": "pit", "theme": "desert", "time_of_day": "Midnight", "weather": "mud", "description": "Pit lane"},
        {"id": "x", "theme": "forest", "time_of_day": "teatime", "weather": "volcanic"},
    ]
    payload["music_mood"] = "dark, pounding, industrial engine-driven rhythm that builds to a triumphant finale"
    parsed, notes = validate_with_repair(ScriptPayload, payload)
    backgrounds = parsed.stage_backgrounds
    assert (backgrounds[0].time_of_day, backgrounds[0].weather) == ("sunset", "clouds")
    assert (backgrounds[1].time_of_day, backgrounds[1].weather) == ("night", "rain")
    assert (backgrounds[2].time_of_day, backgrounds[2].weather) == ("day", "clouds")  # unknown -> schema default
    assert len(parsed.music_mood) <= 60 and notes
