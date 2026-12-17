from tests.conftest import login

from app.models import Script, TopicIdea
from app.modules.new_video.service import _best_story, render_blockers


def test_new_video_waits_for_me_to_pick_then_writes_the_script(client, db):
    headers = login(client)
    started = client.post("/api/new-video", headers=headers, json={"idea": "Why do cats sleep so much", "ideas": 2})
    assert started.status_code == 202, started.text
    topic_id = started.json()["topic_id"]
    topic = db.get(TopicIdea, __import__("uuid").UUID(topic_id))
    assert topic.status == "accepted"
    assert topic.automation["enabled"] is False  # a one-off: the autopilot leaves it alone

    status = client.get(f"/api/new-video/{topic_id}", headers=headers).json()
    assert status["stage"] == "choose", status
    assert status["stories"] and status["script_id"] is None

    pick = status["stories"][0]["id"]
    chosen = client.post(f"/api/new-video/{topic_id}/choose", headers=headers, json={"story_id": pick})
    assert chosen.status_code == 202, chosen.text
    status = client.get(f"/api/new-video/{topic_id}", headers=headers).json()
    assert status["script_id"], status
    assert status["stage"] == "script"
    assert (status["episode"] or {}).get("state", "draft") == "draft"  # "review": nothing approved without the owner


def test_new_video_best_idea_goes_straight_to_a_script(client, db):
    headers = login(client)
    started = client.post("/api/new-video", headers=headers, json={
        "idea": "The tortoise who wanted to fly", "ideas": 2, "pick_story": "best",
    })
    assert started.status_code == 202, started.text
    status = client.get(f"/api/new-video/{started.json()['topic_id']}", headers=headers).json()
    assert status["script_id"], status
    assert status["topic"]["pick_story"] == "best"


def test_new_video_needs_an_idea_or_topic(client):
    headers = login(client)
    assert client.post("/api/new-video", headers=headers, json={"idea": "x"}).status_code == 422


def test_render_blockers_hold_scripts_with_facts():
    script = Script(payload={"fact_claims": [{"claim": "Cats sleep 16 hours", "source": ""}]})
    assert any("facts" in reason for reason in render_blockers(script))


def test_best_story_skips_blocked_ideas():
    from app.models import Story

    good = Story(title="a", status="draft", priority_score=50, quality_flags=[])
    blocked = Story(title="b", status="draft", priority_score=90, quality_flags=["copyright:x"])
    assert _best_story([good, blocked]) is good


def test_new_video_render_choice_renders_or_says_why_it_waits(client, db):
    headers = login(client)
    started = client.post("/api/new-video", headers=headers, json={
        "idea": "A pigeon who delivers the wrong letters", "ideas": 1, "pick_story": "best", "after_script": "render",
    })
    assert started.status_code == 202, started.text
    status = client.get(f"/api/new-video/{started.json()['topic_id']}", headers=headers).json()
    assert status["script_id"], status
    if status["stage"] == "script":  # held: the owner is told why
        assert status["message"].startswith("Held for your review"), status
    else:
        assert status["stage"] in {"rendering", "review"}, status
        assert status["episode"]["state"] != "draft"


def test_new_video_render_choice_approves_and_renders_a_clean_script(client, db, monkeypatch):
    import app.modules.new_video.service as nv
    import app.modules.video_rendering.service as vr

    rendered = []
    monkeypatch.setattr(nv, "render_blockers", lambda script: [])
    monkeypatch.setattr(vr, "execute_render", lambda episode_id, started_at=None: rendered.append(episode_id))
    original = __import__("app.modules.script_generation.service", fromlist=["approve_script"]).approve_script
    monkeypatch.setattr("app.modules.script_generation.service.approve_script",
                        lambda db, sid, facts_acknowledged: original(db, sid, True))
    headers = login(client)
    started = client.post("/api/new-video", headers=headers, json={
        "idea": "A goat who runs a tea stall", "ideas": 1, "pick_story": "best", "after_script": "render",
    })
    status = client.get(f"/api/new-video/{started.json()['topic_id']}", headers=headers).json()
    assert rendered and status["episode"]["id"] == rendered[0], status
    assert status["stage"] == "rendering"
