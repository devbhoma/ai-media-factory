"""New video page: suggestions, one-box rewrites, regenerating later steps, and ideas kept ready."""

import json
import uuid

import pytest
from sqlalchemy import select

from app.core.errors import AppError
from app.integrations.llm import LLMError, LLMResult
from app.models import Episode, Script, Story, StoryGenerationRun, TopicIdea
from app.modules.channels.service import current_channel
from app.modules.new_video import suggest as s
from app.modules.new_video.service import story_guidance
from tests.conftest import login
from tests.test_series import FakeLLM, _cast, _series, no_search

GOOD = [
    {"title": "बोटू का सच वाला कैमरा 📸", "angle": "बंटी अपना स्कोर छिपाता है, पर बोटू सब दिखा देता है।", "lesson": "x", "keywords": []},
    {"title": "मम्मी की शॉपिंग लिस्ट", "angle": "Botu brings the wrong things.", "lesson": "x", "keywords": []},
    {"title": "दादाजी और उड़ने वाली कुर्सी", "angle": "दादाजी की कुर्सी छत पर पहुँच जाती है।", "lesson": "x", "keywords": []},
]


def show(db, **extra):
    channel = current_channel(db)
    return channel, _series(db, channel, [_cast(db, channel).id], **extra)


def test_ideas_are_hindi_without_emoji_follow_the_hint_and_save_nothing(db):
    channel, series = show(db)
    model = FakeLLM(json.dumps(GOOD, ensure_ascii=False))
    before = db.query(TopicIdea).count()
    out = s.suggest(db, s.SuggestBody(series_id=series.id, hint="exams", avoid=["पुराना विचार"]), llm=model, search=no_search)
    assert [o["title"] for o in out["options"]] == ["बोटू का सच वाला कैमरा", "दादाजी और उड़ने वाली कुर्सी"]  # English one dropped
    assert db.query(TopicIdea).count() == before
    prompt = json.loads(model.prompts[0][1])
    assert "exams" in prompt["owner_hint"] and "पुराना विचार" in prompt["avoid_titles"]


def test_clean_title_keeps_hindi_joiners():
    assert s.clean_title("🔥 क्\u200dया हुआ? ❤️") == "क्\u200dया हुआ?"


def test_rewriting_one_box_leaves_the_other_alone(db):
    channel, series = show(db)
    reply = json.dumps([{"title": "एकदम नया नाम", "angle": "मॉडल ने कहानी भी बदल दी।"}], ensure_ascii=False)
    body = dict(series_id=series.id, title="पुराना नाम", description="बंटी रिमोट छिपाता है।")
    title = s.suggest(db, s.SuggestBody(what="title", **body), llm=FakeLLM(reply))["options"][0]
    assert title == {"title": "एकदम नया नाम", "description": "बंटी रिमोट छिपाता है।"}
    text = s.suggest(db, s.SuggestBody(what="description", **body), llm=FakeLLM(reply))["options"][0]
    assert text == {"title": "पुराना नाम", "description": "मॉडल ने कहानी भी बदल दी।"}


def test_fill_writes_both_from_a_few_words(db):
    channel, series = show(db)
    reply = json.dumps([{"title": "परीक्षा और मोबाइल", "angle": "बंटी किताब में मोबाइल छिपाता है।"}], ensure_ascii=False)
    model = FakeLLM(reply)
    out = s.suggest(db, s.SuggestBody(series_id=series.id, what="fill", title="bunty exam mobile"), llm=model)
    assert out["options"][0]["title"] == "परीक्षा और मोबाइल" and "bunty exam mobile" in model.prompts[0][1]


@pytest.mark.parametrize("body", [{"what": "fill"}, {"what": "title"}, {"what": "description"}])
def test_nothing_to_work_from_is_explained(db, body):
    with pytest.raises(AppError) as error:
        s.suggest(db, s.SuggestBody(**body), llm=FakeLLM())
    assert error.value.status_code == 422


def test_bad_replies_and_a_stopped_model_are_clear_errors(db):
    channel, series = show(db)
    for reply in ("not json", "[]", json.dumps([{"title": "पिकाचु आया", "angle": "पिकाचु नाचता है"}], ensure_ascii=False)):
        with pytest.raises(AppError, match="[Tt]ry again"):
            s.suggest(db, s.SuggestBody(series_id=series.id, what="fill", title="कुछ मज़ेदार"), llm=FakeLLM(reply))

    class Down:
        def complete(self, *_a):
            raise LLMError("The local text model is not running.", provider="ollama")

    with pytest.raises(AppError, match="not running"):
        s.suggest(db, s.SuggestBody(series_id=series.id), llm=Down(), search=no_search)


def test_a_busy_mac_is_said_quickly(db, monkeypatch):
    from app.core.config import get_settings
    from app.core.gpu import GpuLock

    channel, series = show(db)
    monkeypatch.setattr(s, "WAIT_FOR_MAC_S", 0)
    render = GpuLock(get_settings().gpu_lock_path)
    render.acquire("pictures", 1)
    model = FakeLLM("[]")
    model.provider = "ollama"
    try:
        with pytest.raises(AppError, match="busy making a video"):
            s.suggest(db, s.SuggestBody(series_id=series.id), llm=model, search=no_search)
    finally:
        render.release()


def test_jungle_band_is_not_started_from_the_form(client, db):
    from app.modules.video_rendering.jungle_band.episode import SHOW

    channel, series = show(db, name=SHOW)
    headers = login(client)
    assert "music sheets" in client.get(f"/api/new-video/ideas?series_id={series.id}", headers=headers).json()["blocked"]
    assert client.post("/api/new-video/suggest", headers=headers, json={"series_id": str(series.id)}).status_code == 409
    assert client.post("/api/new-video", headers=headers, json={"idea": "नया गाना", "series_id": str(series.id)}).status_code == 409


def _start(client, headers, **body):
    started = client.post("/api/new-video", headers=headers, json={"ideas": 1, "pick_story": "best", **body})
    assert started.status_code == 202, started.text
    return started.json()["topic_id"]


def test_the_chosen_text_reaches_the_story_writer(client, db):
    headers = login(client)
    topic_id = _start(client, headers, idea="The goat who sold tea", description="A goat opens a stall and drinks all the tea.",
                      guidance="a rainy day")
    topic = db.get(TopicIdea, uuid.UUID(topic_id))
    assert topic.angle == topic.description == "A goat opens a stall and drinks all the tea."
    run = db.scalars(select(StoryGenerationRun).where(StoryGenerationRun.topic_id == topic.id)).one()
    assert "drinks all the tea" in run.guidance and "a rainy day" in run.guidance and run.requested == 1
    assert client.get(f"/api/new-video/{topic_id}", headers=headers).json()["stage"] == "script"
    assert story_guidance("t", "", "only this") == "only this"


def test_a_saved_idea_can_be_edited_and_used(client, db):
    channel = current_channel(db)
    topic = TopicIdea(channel_id=channel.id, cluster_key="k", title="Old name", angle="Old text", status="new", source_urls=[])
    db.add(topic)
    db.commit()
    headers = login(client)
    ideas = client.get("/api/new-video/ideas", headers=headers).json()["ideas"]
    assert [i["title"] for i in ideas] == ["Old name"] and ideas[0]["description"] == "Old text"
    _start(client, headers, topic_id=str(topic.id), idea="Better name", description="A cat learns to swim.")
    db.expire_all()
    assert (topic.title, topic.angle) == ("Better name", "A cat learns to swim.")
    assert client.get("/api/new-video/ideas", headers=headers).json()["ideas"] == []  # started: no longer offered


def test_script_is_written_again_and_the_old_one_kept_until_then(client, db, monkeypatch):
    headers = login(client)
    topic_id = _start(client, headers, idea="The clock that ran backwards", after_script="render")
    old = client.get(f"/api/new-video/{topic_id}", headers=headers).json()["script_id"]
    script = db.get(Script, uuid.UUID(old))
    assert script.status == "draft"

    import app.modules.script_generation.jobs as jobs

    real = jobs.generate_script

    def broken(*args, **kwargs):
        raise AppError("The model stopped.", 503)

    monkeypatch.setattr(jobs, "generate_script", broken)
    assert client.post(f"/api/scripts/{old}/rewrite", headers=headers, json={"guidance": "funnier"}).status_code == 202
    status = client.get(f"/api/new-video/{topic_id}", headers=headers).json()
    assert status["script_id"] == old and status["stage"] == "script" and "old one is kept" in status["message"]

    seen = {}

    def watched(*args, **kwargs):
        seen.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(jobs, "generate_script", watched)
    assert client.post(f"/api/scripts/{old}/rewrite", headers=headers, json={"guidance": "funnier"}).status_code == 202
    status = client.get(f"/api/new-video/{topic_id}", headers=headers).json()
    assert status["script_id"] != old and status["stage"] == "script"  # waits for the owner, never rendered by itself
    assert seen["guidance"] == "funnier" and seen["render_config"] is None
    db.expire_all()
    assert script.status == "rejected"
    assert db.scalars(select(Episode).where(Episode.script_id == script.id)).one().state == "rejected"
    assert client.post(f"/api/scripts/{old}/rewrite", headers=headers).status_code == 409


def test_new_story_replaces_a_draft_script_but_not_an_approved_one(client, db):
    headers = login(client)
    topic_id = _start(client, headers, idea="A robot learns to cook")
    first = client.get(f"/api/new-video/{topic_id}", headers=headers).json()["script_id"]
    again = client.post(f"/api/new-video/{topic_id}/stories", headers=headers, json={"guidance": "more jokes"})
    assert again.status_code == 202, again.text
    status = client.get(f"/api/new-video/{topic_id}", headers=headers).json()
    assert status["script_id"] and status["script_id"] != first
    assert db.query(Story).filter(Story.topic_id == uuid.UUID(topic_id)).count() == 2
    script = db.get(Script, uuid.UUID(status["script_id"]))
    script.status = "approved"
    db.commit()
    assert client.post(f"/api/new-video/{topic_id}/stories", headers=headers, json={}).status_code == 409


def test_new_story_while_choosing_waits_for_me(client, db):
    headers = login(client)
    topic_id = _start(client, headers, idea="The lost umbrella", pick_story="me")
    client.post(f"/api/new-video/{topic_id}/stories", headers=headers, json={})
    status = client.get(f"/api/new-video/{topic_id}", headers=headers).json()
    assert status["stage"] == "choose" and len(status["stories"]) == 2


def test_youtube_text_is_suggested_until_the_upload(client, db):
    headers = login(client)
    topic_id = _start(client, headers, idea="The penguin postman")
    episode = db.get(Episode, uuid.UUID(client.get(f"/api/new-video/{topic_id}", headers=headers).json()["episode"]["id"]))
    title = db.get(Script, episode.script_id).title
    make = lambda what, reply: s.youtube_text(db, episode.id, s.YouTubeTextBody(what=what), llm=FakeLLM(json.dumps(reply)))
    assert make("title", {"title": "The penguin who lost a letter 🐧"}) == {"title": "The penguin who lost a letter"}
    assert make("tags", {"tags": ["#penguin", "funny penguin", "cartoon"]}) == {"tags": ["penguin", "funny penguin", "cartoon"]}
    assert make("description", {"description": "A penguin loses the post.\n#fun #penguin #cartoon"})["description"].count("\n") == 1
    with pytest.raises(AppError, match="Try again"):
        make("title", {"title": ""})
    assert db.get(Script, episode.script_id).title == title  # nothing saved
    episode.youtube_video_id = "abc123"
    db.commit()
    with pytest.raises(AppError, match="YouTube Studio"):
        make("title", {"title": "Another good title"})


def test_ideas_are_kept_ready_only_on_the_local_model_and_when_idle(db, monkeypatch):
    channel, series = show(db)
    s._last_try.clear()
    model = FakeLLM(json.dumps(GOOD, ensure_ascii=False))
    assert "only on this Mac" in s.keep_ideas_ready(db, channel, llm=model, search=no_search)["skipped"]
    model.provider = "ollama"
    monkeypatch.setattr(s, "_busy", lambda _db: True)
    assert s.keep_ideas_ready(db, channel, llm=model, search=no_search) == {"skipped": "busy"}
    monkeypatch.setattr(s, "_busy", lambda _db: False)
    made = s.keep_ideas_ready(db, channel, llm=model, search=no_search)
    assert made["created"] == 3 and len(s.saved_ideas(db, series.id)["ideas"]) == 3
    assert "skipped" in s.keep_ideas_ready(db, channel, llm=model, search=no_search)  # enough now, and not asked twice
