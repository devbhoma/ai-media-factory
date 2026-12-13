"""Phase 3: series with a fixed cast, topics generated inside a series, safety checks."""

import json

import pytest
from sqlalchemy import select

from app.core.errors import AppError
from app.integrations.llm import LLMResult
from app.models import Character, Series, Story, TopicIdea
from app.modules.automation import service as automation
from app.modules.channels.service import current_channel
from app.modules.series import service
from app.modules.stories.service import blocking_flags, quality_flags
from app.textutil import find_blocklist
from tests.conftest import login


class FakeLLM:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def complete(self, system, user):
        self.prompts.append((system, user))
        return LLMResult(text=self.replies.pop(0), input_tokens=10, output_tokens=10, model="fake", provider="fake")


def no_search(seeds, language="hi"):
    return []


def _cast(db, channel, name="Chiku", **extra):
    return service.create_cast_member(db, channel, {
        "name": name, "kind": "animal", "rig_type": "monkey", "description": "a small brown monkey in a red scarf",
        "personality": "curious", "role": "lead", "look": {"outfit_color": "#DC2626", "skin_color": "#8B5A2B"}, **extra,
    })


def _series(db, channel, cast_ids=(), **extra):
    return service.create_series(db, channel, {
        "name": "Chiku Ke Sawal", "pillar": "why_questions", "premise": "Chiku asks why things happen in the forest.",
        "lesson_focus": "one simple science answer", "language": "hi", "seed_keywords": ["बच्चों के सवाल"],
        "cast_ids": [str(c) for c in cast_ids], **extra,
    })


def test_franchise_names_in_hindi_and_channel_terms_are_caught(db):
    assert find_blocklist("जब कॉस्मिक विलेन बन गया एक नन्हा पिकाचु जैसा जीव!") == ["पिकाचु"]
    assert find_blocklist("a frozen lake near the woody hills") == [] and find_blocklist("Mario Kart race") == ["mario", "mario kart"]
    channel = current_channel(db)
    channel.blocked_terms = ["Vibe Bot"]
    channel.made_for_kids = True
    assert service.safety_issues("vibe bot returns", channel)
    assert service.safety_issues("a creepy night in the woods", channel)
    channel.made_for_kids = False
    assert not service.safety_issues("a creepy night in the woods", channel)


def test_kids_flags_block_story_approval(db):
    channel = current_channel(db)
    channel.made_for_kids = True
    story = Story(channel_id=channel.id, title="The bloody forest", hook="h", conflict="c", ending="e", characters=[])
    flags = quality_flags(story, channel)
    assert "kids:bloody" in flags and blocking_flags(Story(quality_flags=flags))


def test_cast_member_look_is_normalised_and_safe(db):
    channel = current_channel(db)
    member = _cast(db, channel, look={"outfit_color": "red", "accent": "Hindi"})
    assert member.is_cast and member.palette["outfit_color"].startswith("#") and member.palette["accent"].startswith("#")
    assert member.appearance_prompt
    with pytest.raises(AppError, match="can't be used"):
        _cast(db, channel, name="Pikachu")
    with pytest.raises(AppError, match="Unknown body type"):
        service.update_cast_member(db, channel, member.id, {"rig_type": "dragon"})


def test_series_with_inline_cast_and_cast_validation(db):
    channel = current_channel(db)
    series = service.create_series(db, channel, {
        "name": "Forest Friends", "premise": "p", "cast": [{"name": "Tara", "rig_type": "rabbit"}, {"name": "Bolt", "rig_type": "robot"}],
    })
    cast = service.series_cast(db, series)
    assert [c.name for c in cast] == ["Tara", "Bolt"] and all(c.is_cast for c in cast)
    with pytest.raises(AppError, match="not found"):
        service.update_series(db, channel, series.id, {"cast_ids": ["00000000-0000-0000-0000-000000000001"]})
    service.delete_cast_member(db, channel, cast[0].id)
    db.refresh(series)
    assert series.cast_ids == [str(cast[1].id)]


def test_topics_are_generated_inside_the_series_and_filtered(db):
    channel = current_channel(db)
    channel.made_for_kids = True
    chiku = _cast(db, channel)
    series = _series(db, channel, [chiku.id])
    db.add(TopicIdea(channel_id=channel.id, cluster_key="old", title="आसमान नीला क्यों है?", status="new", source_urls=[]))
    db.commit()
    reply = json.dumps([
        {"title": "चाँद हमारे साथ क्यों चलता है?", "angle": "Chiku follows the moon", "lesson": "distance", "keywords": ["चाँद"]},
        {"title": "आसमान नीला क्यों है?", "angle": "repeat", "lesson": "", "keywords": []},
        {"title": "पिकाचु बारिश क्यों लाता है?", "angle": "franchise", "lesson": "", "keywords": []},
        {"title": "खून जैसा लाल सूरज", "angle": "unsafe", "lesson": "", "keywords": []},
        {"title": "पत्ते हरे क्यों होते हैं?", "angle": "Chiku and leaves", "lesson": "chlorophyll", "keywords": ["पत्ते"]},
    ], ensure_ascii=False)
    model = FakeLLM(reply)
    result = service.generate_topics(db, channel, series.id, 4, llm=model, suggest=lambda seeds, language: ["बच्चों के सवाल चाँद"])
    titles = [t.title for t in result["created"]]
    assert titles == ["चाँद हमारे साथ क्यों चलता है?", "पत्ते हरे क्यों होते हैं?"]
    assert all(t.series_id == series.id and t.status == "new" for t in result["created"])
    reasons = " ".join(r["reason"] for r in result["rejected"])
    assert "existing topic" in reasons and "पिकाचु" in reasons and "kids channel" in reasons
    prompt = json.loads(model.prompts[0][1])
    assert prompt["cast"][0]["name"] == "Chiku" and prompt["search_suggestions"] == ["बच्चों के सवाल चाँद"]


def test_no_model_gives_a_clear_error(db):
    channel = current_channel(db)
    series = _series(db, channel)
    with pytest.raises(AppError, match="AI key"):
        service.generate_topics(db, channel, series.id, 3, llm=None, suggest=no_search)


def test_lock_cast_overrides_the_writers_design(db):
    channel = current_channel(db)
    chiku = _cast(db, channel)
    payload = {"characters": [{"id": "c1", "name": "chiku", "rig_type": "human", "outfit_color": "#000000"},
                              {"id": "c2", "name": "Guest", "rig_type": "cat"}]}
    locked = service.lock_cast(payload, [chiku])
    assert locked["characters"][0]["rig_type"] == "monkey" and locked["characters"][0]["outfit_color"] == "#DC2626"
    assert locked["characters"][0]["locked"] and "locked" not in locked["characters"][1]

    from app.modules.video_types.scene_director import reconcile_characters

    out = reconcile_characters(locked["characters"], topic="t", title="t", series="s", video_type="2d_animated")
    assert out[0]["rig_type"] == "monkey" and out[0]["outfit_color"] == "#DC2626"


def test_script_sync_never_overwrites_cast(db):
    from app.modules.script_generation.service import _sync_characters
    from app.schemas.script import CharacterSpec

    channel = current_channel(db)
    chiku = _cast(db, channel)

    class Parsed:
        characters = [CharacterSpec(id="x", name="Chiku", rig_type="cat", outfit_color="#00FF00")]

    _sync_characters(db, channel.id, Parsed())
    db.commit()
    db.refresh(chiku)
    assert chiku.rig_type == "monkey"
    assert db.scalars(select(Character).where(Character.channel_id == channel.id)).all() == [chiku]


def test_autopilot_uses_series_topics_instead_of_research(db, monkeypatch):
    channel = current_channel(db)
    chiku = _cast(db, channel)
    series = _series(db, channel, [chiku.id])
    channel.automation = {"enabled": True, "max_topics_per_run": 2}
    db.commit()
    settings = automation.channel_automation(channel)
    assert automation.topic_source(db, channel, settings) == "series"
    titles = ["बारिश क्यों होती है?", "तारे रात में क्यों चमकते हैं?", "मछलियाँ पानी में कैसे साँस लेती हैं?", "इंद्रधनुष कैसे बनता है?"]
    reply = json.dumps([{"title": t, "angle": "idea", "keywords": []} for t in titles], ensure_ascii=False)
    monkeypatch.setattr("app.integrations.search_suggest.suggestions", no_search)
    notes: list[str] = []
    accepted = automation._auto_accept(db, channel, settings, 2, llm=FakeLLM(reply), notes=notes)
    assert len(accepted) == 2 and all(item["source"] == "series" for item in accepted)
    topics = db.scalars(select(TopicIdea).where(TopicIdea.series_id == series.id)).all()
    assert sum(t.status == "accepted" for t in topics) == 2

    series.status = "paused"
    db.commit()
    assert automation.topic_source(db, channel, settings) == "research"


def test_series_api_and_workspace_isolation(client):
    headers = login(client)
    created = client.post("/api/series", json={
        "name": "Moral Stories", "pillar": "moral_story", "premise": "p",
        "cast": [{"name": "Meera", "rig_type": "child", "look": {"outfit_color": "#2563EB"}}],
    }, headers=headers)
    assert created.status_code == 201, created.text
    listing = client.get("/api/series", headers=headers).json()
    assert listing["series"][0]["name"] == "Moral Stories" and listing["cast"][0]["look"]["outfit_color"] == "#2563EB"
    bad = client.post("/api/cast", json={"name": "Doraemon"}, headers=headers)
    assert bad.status_code == 422
    blocked = client.patch("/api/settings", json={"blocked_terms": ["Old Mascot", "old mascot", " "]}, headers=headers)
    assert blocked.status_code == 200, blocked.text
    assert client.post("/api/cast", json={"name": "Old Mascot Jr"}, headers=headers).status_code == 422


def test_kids_check_catches_word_forms_but_not_ordinary_words():
    from app.textutil import find_kids_unsafe

    assert find_kids_unsafe("एक शराबी, नारंगी फर") == ["शराब"]
    assert find_kids_unsafe("बम बम भोले, मम्मी ने चाकू से सेब काटा") == []
    assert find_kids_unsafe("we shoot a video and kiss grandma goodnight") == []
    assert find_kids_unsafe("बम धमाका हुआ") == ["बम धमाका"]
