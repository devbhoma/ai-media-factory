import json
import uuid

import pytest
from sqlalchemy import select

from app.core.errors import AppError
from app.integrations.llm import LLMResult
from app.models import Category, ContentTemplate, Script, Story, TopicIdea
from app.modules.categories import service as categories
from app.modules.channels.service import current_channel
from app.modules.content_config.service import render_config_for, resolve_config
from app.modules.content_library.backfill import ensure_content_library
from app.modules.content_planning.service import add_topic, update_topic
from app.modules.script_generation.jobs import queue_draft, run_draft
from app.modules.script_generation.service import generate_script
from app.modules.stories import service as stories


class FakeLLM:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.calls = []

    def complete(self, system, user):
        self.calls.append((system, user))
        text = self.payloads.pop(0) if self.payloads else "[]"
        return LLMResult(text=text, input_tokens=800, output_tokens=400, model="fake-model", provider="openai")


def _library(db):
    channel = current_channel(db)
    ensure_content_library(db, channel)
    return channel, categories.CategoryIndex.load(db, channel.id)


def _offroad(index):
    return index.by_slug["gaming-game-inspired-stories/racing-vehicle-games/car-racing/off-road-racing"]


def _topic(db, index, **extra):
    return add_topic(
        db,
        title="Extreme Off-road Racing Adventures",
        category_id=_offroad(index).id,
        accept=True,
        **extra,
    )


def test_taxonomy_seed_is_idempotent_and_maps_series(db):
    channel, index = _library(db)
    assert len(index.children[None]) == 35
    assert len(index.by_id) == 1104
    assert ensure_content_library(db, channel)["categories_added"] == 0
    topic = add_topic(db, title="When Robots Run The Office", series="ai_comedy")
    ensure_content_library(db, channel)
    db.refresh(topic)
    assert categories.CategoryIndex.load(db, channel.id).path_names(topic.category_id)[0] == "AI Comedy & Humor"
    path = index.path_names(_offroad(index).id)
    assert path == ["Gaming & Game-inspired Stories", "Racing & Vehicle Games", "Car Racing", "Off-road Racing"]


def test_category_rename_move_archive(db):
    channel, index = _library(db)
    root = index.by_slug["gaming-game-inspired-stories"]
    racing = index.by_slug["gaming-game-inspired-stories/racing-vehicle-games"]
    child = categories.create_category(db, channel, {"name": "Kart Chaos", "parent_id": racing.id})
    assert child.depth == 2 and child.slug.endswith("/kart-chaos")
    with pytest.raises(AppError) as clash:
        categories.create_category(db, channel, {"name": "Kart Chaos", "parent_id": racing.id})
    assert clash.value.status_code == 409
    with pytest.raises(AppError):
        categories.create_category(db, channel, {"name": "Minecraft Builds", "parent_id": racing.id})
    with pytest.raises(AppError) as cycle:
        categories.update_category(db, channel, racing.id, {"parent_id": child.id})
    assert cycle.value.status_code == 409
    categories.update_category(db, channel, racing.id, {"name": "Vehicle Games"})
    fresh = categories.CategoryIndex.load(db, channel.id)
    assert fresh.by_id[child.id].slug == "gaming-game-inspired-stories/vehicle-games/kart-chaos"
    assert fresh.by_id[_offroad(index).id].slug.startswith("gaming-game-inspired-stories/vehicle-games/")
    categories.set_status(db, channel, racing.id, "archived")
    fresh = categories.CategoryIndex.load(db, channel.id)
    assert fresh.by_id[child.id].status == "archived"
    assert not fresh.automation_allowed(child.id)
    with pytest.raises(AppError):
        categories.set_status(db, channel, child.id, "active")
    categories.set_status(db, channel, racing.id, "active")
    assert categories.CategoryIndex.load(db, channel.id).by_id[child.id].status == "active"
    suggestions = categories.suggest_children(db, channel, root.id, llm=None)
    assert suggestions["source"] == "template" and suggestions["suggestions"]


def test_config_layers_and_render_mapping(db):
    channel, index = _library(db)
    gaming = index.by_slug["gaming-game-inspired-stories"]
    categories.update_category(db, channel, gaming.id, {"preferences": {"visual_style": "low_poly_3d", "music": "epic"}})
    template = ContentTemplate(channel_id=channel.id, name="3D shorts", config={
        "production_style": "animation_3d", "character_types": ["cartoon"], "duration_min_s": 30, "duration_max_s": 60,
    })
    db.add(template)
    db.commit()
    topic = _topic(db, index, template_id=template.id, config={"storytelling_styles": ["comedy", "adventure"], "subtitles": True})
    story = stories.create_manual_story(db, topic.id, {
        "title": "A Tiny Car Challenges a Monster Truck", "hook": "Nobody bet on the tiny car.",
        "conflict": "It is a tenth of the size.", "ending": "It wins by driving under the truck.",
        "config_overrides": {"duration_max_s": 45},
    })
    resolved = resolve_config(db, channel, topic=topic, story=story)
    config, sources = resolved["config"], resolved["sources"]
    assert config["visual_style"] == "low_poly_3d" and sources["visual_style"]["kind"] == "category"
    assert config["production_style"] == "animation_3d" and sources["production_style"]["kind"] == "template"
    assert config["video_type"] == "3d_animated"
    assert config["storytelling_styles"] == ["comedy", "adventure"] and sources["subtitles"]["kind"] == "topic"
    assert config["duration_max_s"] == 45 and sources["duration_max_s"]["kind"] == "story"
    render = render_config_for(db, channel, {**config, "narration": False, "duration_min_s": 5, "duration_max_s": 300})
    assert render["audio_mode"] == "sfx_and_music" and render["show_subtitles"] is True
    assert 20 <= render["duration_min_s"] < render["duration_max_s"] <= 60
    with pytest.raises(AppError):
        update_topic(db, topic.id, {"config": {"visual_style": "not-a-style"}})


def test_many_unique_stories_per_topic_and_duplicate_guard(db):
    channel, index = _library(db)
    topic = _topic(db, index)
    first = stories.generate_for_topic(db, channel, topic, 5, llm=None)["stories"]
    second = stories.generate_for_topic(db, channel, topic, 4, llm=None)["stories"]
    titles = [story.title for story in first + second]
    assert len(titles) == 9 and len(set(titles)) == 9
    assert all(story.status == "draft" and story.prompt_version for story in first)
    with pytest.raises(AppError) as duplicate:
        stories.create_manual_story(db, topic.id, {"title": first[0].title, "summary": first[0].summary})
    assert duplicate.value.status_code == 409
    flagged = stories.create_manual_story(db, topic.id, {
        "title": "Mario Races the Desert Cup", "hook": "h", "conflict": "c", "ending": "e",
    })
    assert "copyright:mario" in flagged.quality_flags
    with pytest.raises(AppError):
        stories.change_status(db, flagged.id, "approve")


def test_llm_stories_skip_near_duplicates_and_record_cost(db):
    channel, index = _library(db)
    topic = _topic(db, index)
    existing = stories.create_manual_story(db, topic.id, {
        "title": "The World's Slowest Car Wins the Race", "summary": "A rusty slow car wins by patience.",
        "hook": "h", "conflict": "c", "ending": "e",
    })
    briefs = [
        {"title": "The World's Slowest Car Wins the Race Again", "summary": "A rusty slow car wins by patience.",
         "hook": "x", "conflict": "x", "ending": "x", "engagement_estimate": 90},
        {"title": "A Robot Enters a Human Racing Competition", "summary": "A shy robot joins a muddy race.",
         "characters": [{"name": "Gizmo", "kind": "robot", "description": "chrome, red stripes"}],
         "hook": "The robot was not on the list.", "conflict": "Humans laugh.", "ending": "It wins.", "engagement_estimate": 80},
        {"title": "The Race Car That Got Lost in the Jungle", "summary": "A car takes a wrong turn into vines.",
         "hook": "Wrong turn.", "conflict": "No road.", "ending": "Finds a shortcut.", "engagement_estimate": 60},
    ]
    llm = FakeLLM([json.dumps(briefs)])
    result = stories.generate_for_topic(db, channel, topic, 2, llm=llm)
    titles = {story.title for story in result["stories"]}
    assert result["skipped"] == 1 and existing.title not in titles
    assert "A Robot Enters a Human Racing Competition" in titles
    robot = next(story for story in result["stories"] if story.title.startswith("A Robot"))
    assert robot.characters[0]["kind"] == "robot" and robot.gen_model == "fake-model"
    assert robot.score_breakdown["prediction_basis"] == "ai_prediction" and robot.gen_cost_usd >= 0
    prompt = json.loads(llm.calls[0][1])
    assert existing.title in prompt["avoid_titles"] and prompt["category"].endswith("Off-road Racing")


def test_story_scripts_keep_topic_reusable(db):
    channel, index = _library(db)
    topic = _topic(db, index)
    first, second = stories.generate_for_topic(db, channel, topic, 2, llm=None)["stories"]
    with pytest.raises(AppError):
        queue_draft(db, topic.id, story_id=first.id)
    stories.change_status(db, first.id, "approve")
    stories.change_status(db, second.id, "approve")
    run_a, created_a = queue_draft(db, topic.id, story_id=first.id)
    run_b, created_b = queue_draft(db, topic.id, story_id=second.id)
    assert created_a and created_b and run_a.scope_key != run_b.scope_key
    assert queue_draft(db, topic.id, story_id=first.id)[1] is False
    script_a = run_draft(db, run_a.id, llm=None)
    script_b = run_draft(db, run_b.id, llm=None)
    assert script_a.story_id == first.id and script_b.story_id == second.id
    assert script_a.content_config["production_style"]
    assert db.get(TopicIdea, topic.id).status == "scripted"
    third = stories.generate_for_topic(db, channel, db.get(TopicIdea, topic.id), 1, llm=None)["stories"][0]
    stage = stories.production_stages(db, [first.id, third.id])
    assert stage[first.id]["stage"] == "script_draft" and stage[third.id]["stage"] == "not_scripted"
    with pytest.raises(AppError):
        stories.change_status(db, first.id, "archive")


def test_legacy_topic_script_gets_a_story(db):
    channel, index = _library(db)
    topic = add_topic(db, title="Why Is the Ocean Blue at Night", series="science_facts", accept=True)
    script = generate_script(db, topic.id, llm=None)
    story = db.get(Story, script.story_id)
    assert story.source == "legacy" and story.status == "approved" and script.version == 1


def test_long_form_is_refused_at_script_time(db):
    channel, index = _library(db)
    topic = _topic(db, index, config={"format": "long"})
    story = stories.generate_for_topic(db, channel, topic, 1, llm=None)["stories"][0]
    stories.change_status(db, story.id, "approve")
    with pytest.raises(AppError) as refused:
        generate_script(db, topic.id, llm=None, story_id=story.id)
    assert refused.value.status_code == 422


def test_similar_topic_is_rejected(db):
    _channel, index = _library(db)
    _topic(db, index)
    with pytest.raises(AppError) as similar:
        add_topic(db, title="Extreme Off-road Racing Adventure", category_id=_offroad(index).id)
    assert similar.value.status_code == 409
    assert add_topic(db, title="Extreme Off-road Racing Adventure", category_id=_offroad(index).id, allow_similar=True)


def test_daily_story_cap(db):
    channel, index = _library(db)
    channel.automation = {"daily_story_cap": 3}
    db.commit()
    topic = _topic(db, index)
    stories.generate_for_topic(db, channel, topic, 3, llm=None)
    with pytest.raises(AppError) as capped:
        stories.queue_story_run(db, topic.id, count=1)
    assert capped.value.status_code == 429


def test_topic_suggestion_from_categories(db):
    from app.modules.content_planning.suggest import suggest_topic

    _channel, index = _library(db)
    offroad = _offroad(index)
    first = suggest_topic(db, category_id=offroad.id, llm=None)
    assert first["source"] == "template" and first["category_path"][-1] == "Off-road Racing"
    titles = [item["title"] for item in first["suggestions"]]
    assert len(titles) == 3 and len(set(titles)) == 3
    assert all("Off-road Racing" in item["description"] and item["keywords"] for item in first["suggestions"])
    # A saved topic is never suggested again, and "another idea" moves on.
    add_topic(db, title=titles[0], description=first["suggestions"][0]["description"], category_id=offroad.id, accept=True)
    again = suggest_topic(db, category_id=offroad.id, variant=1, avoid=titles[1:], llm=None)
    assert not {item["title"] for item in again["suggestions"]} & set(titles)
    related = index.by_slug["what-if"] if "what-if" in index.by_slug else index.children[None][0]
    mixed = suggest_topic(db, category_id=offroad.id, related_category_ids=[related.id], llm=None)
    from app.modules.content_planning.suggest import _short_name

    assert any(_short_name(related) in item["description"] for item in mixed["suggestions"])

    llm = FakeLLM([json.dumps([
        {"title": "Mario Kart Mud Madness", "description": "Bad", "keywords": []},
        {"title": "Mud Rally Misfits", "description": "Underdog trucks race through swamps.", "keywords": ["mud rally"]},
    ])])
    ai = suggest_topic(db, category_id=offroad.id, llm=llm)
    assert ai["source"] == "ai" and [item["title"] for item in ai["suggestions"]] == ["Mud Rally Misfits"]
    assert "Off-road Racing" in llm.calls[0][1]


def test_topic_suggestion_api(client, db):
    from tests.conftest import login

    headers = login(client)
    _channel, index = _library(db)
    response = client.post("/api/topics/suggest", headers=headers, json={"category_id": str(_offroad(index).id)})
    assert response.status_code == 200, response.text
    assert response.json()["suggestions"][0]["title"]


def _gemini(responses):
    import httpx
    from app.integrations.llm import GeminiLLM

    calls = []

    def handler(request):
        calls.append(request)
        status, body = responses[min(len(calls) - 1, len(responses) - 1)]
        return httpx.Response(status, json=body)

    return GeminiLLM("key", "gemini-test", client=httpx.Client(transport=httpx.MockTransport(handler))), calls


OVERLOADED = (503, {"error": {"code": 503, "message": "This model is currently experiencing high demand.", "status": "UNAVAILABLE"}})


def test_llm_retries_overload_then_succeeds(monkeypatch):
    from app.integrations import llm as llm_module

    monkeypatch.setattr(llm_module, "RETRY_DELAYS", (0, 0, 0))
    ok = (200, {"candidates": [{"content": {"parts": [{"text": "hello"}]}}], "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 1}})
    model, calls = _gemini([OVERLOADED, OVERLOADED, ok])
    assert model.complete("s", "u").text == "hello" and len(calls) == 3

    model, calls = _gemini([OVERLOADED])
    with pytest.raises(llm_module.LLMError) as failed:
        model.complete("s", "u")
    assert len(calls) == 4 and failed.value.status == 503 and "overloaded" in failed.value.message

    model, calls = _gemini([(404, {"error": {"message": "not found"}})])
    with pytest.raises(llm_module.LLMError) as missing:
        model.complete("s", "u")
    assert len(calls) == 1 and "GEMINI_MODEL" in missing.value.message  # not retried


def test_story_run_reports_provider_error_and_keeps_partial(db, monkeypatch):
    from app.integrations import llm as llm_module

    monkeypatch.setattr(llm_module, "RETRY_DELAYS", (0, 0, 0))
    channel, index = _library(db)
    topic = _topic(db, index)
    model, _calls = _gemini([OVERLOADED])
    run, _ = stories.queue_story_run(db, topic.id, count=2)
    with pytest.raises(AppError):
        stories.run_story_generation(db, run.id, llm=model)
    db.refresh(run)
    assert run.status == "failed" and "overloaded" in run.error and "HTTP 503" in run.error

    class FlakyLLM(FakeLLM):
        def complete(self, system, user):
            if self.calls:
                raise llm_module.LLMError("Gemini is overloaded or temporarily unavailable (HTTP 503).", provider="gemini", status=503)
            return super().complete(system, user)

    one = json.dumps([{
        "title": "The Mud Truck That Refused to Quit", "summary": "A tiny truck enters a swamp rally nobody finishes.",
        "concept": "Underdog rally", "hook": "Nobody finishes this race.", "setting": "a midnight swamp",
        "conflict": "The swamp swallows every truck.", "climax": "The last hill.", "ending": "It floats across.",
        "progression": ["start", "stuck", "idea", "finish"], "characters": [{"name": "Rusty", "kind": "talking_object"}],
        "engagement_estimate": 70,
    }])
    run, _ = stories.queue_story_run(db, topic.id, count=3)
    finished = stories.run_story_generation(db, run.id, llm=FlakyLLM([one]))
    assert finished.status == "partial" and finished.created_count == 1 and "overloaded" in finished.error


def test_failed_script_draft_is_visible_on_story(db):
    from app.models import ScriptDraftRun

    channel, index = _library(db)
    topic = _topic(db, index)
    story = stories.generate_for_topic(db, channel, topic, 1, llm=None)["stories"][0]
    stories.change_status(db, story.id, "approve")
    run, _ = queue_draft(db, topic.id, story_id=story.id)
    assert stories.production_stages(db, [story.id])[story.id]["stage"] == "scripting"
    db.get(ScriptDraftRun, run.id).status = "failed"
    db.get(ScriptDraftRun, run.id).error = "Gemini is overloaded (HTTP 503)."
    db.commit()
    production = stories.production_stages(db, [story.id])[story.id]
    assert production["stage"] == "script_failed"
    assert production["draft"]["status"] == "failed" and "503" in production["draft"]["error"]
    assert [row["id"] for row in stories.list_stories(db, stage="script_failed")] == [str(story.id)]
    stories.update_story(db, story.id, {"hook": "Still editable after a failed draft."})


def test_reviewer_kids_concern_can_be_overruled_but_banned_words_cannot(db):
    channel, index = _library(db)
    topic = _topic(db, index)
    story = stories.generate_for_topic(db, channel, topic, 1, llm=None)["stories"][0]
    story.quality_flags = [*(story.quality_flags or []), "kids:reviewer"]
    story.score_breakdown = {**(story.score_breakdown or {}), "review": {"note": "Not kid safe due to monster army."}}
    db.commit()
    with pytest.raises(AppError) as held:
        stories.change_status(db, story.id, "approve")
    assert held.value.message.startswith(stories.REVIEW_CONCERN) and "monster army" in held.value.message
    approved = stories.change_status(db, story.id, "approve", accept_review=True)
    assert approved.status == "approved" and approved.score_breakdown["review_overruled_at"]

    other = stories.generate_for_topic(db, channel, topic, 1, llm=None)["stories"][0]
    other.title = "Mario Races the Desert Cup"
    other.quality_flags = ["kids:reviewer"]
    db.commit()
    with pytest.raises(AppError) as blocked:
        stories.change_status(db, other.id, "approve", accept_review=True)
    assert "copyright:mario" in blocked.value.message and "kids:reviewer" not in blocked.value.message


def test_approval_rechecks_flags_against_todays_word_list(db):
    channel, index = _library(db)
    topic = _topic(db, index)
    story = stories.generate_for_topic(db, channel, topic, 1, llm=None)["stories"][0]
    story.title = "जब कॉस्मिक विलेन बन गया एक नन्हा पिकाचु जैसा जीव!"
    story.quality_flags = ["review:drawable"]  # written before the Hindi spelling was on the list
    db.commit()
    with pytest.raises(AppError) as blocked:
        stories.change_status(db, story.id, "approve")
    assert "copyright:पिकाचु" in blocked.value.message
    db.refresh(story)
    assert "copyright:पिकाचु" in story.quality_flags and "review:drawable" in story.quality_flags
    assert story.status == "draft"
