import json
import uuid

from app.core.health import check_database, check_redis
from app.core.db import get_engine, get_session
from app.core.time import utcnow
from app.integrations.llm import LLMResult
from app.models import ScriptDraftRun
from app.modules.script_generation import jobs
from app.modules.script_generation.fallback import build_template_script
from tests.conftest import login


def test_health_reports_database(client):
    response = client.get("/api/health")
    body = response.json()
    assert body["database"] is True
    assert "redis" in body
    if body["redis"]:
        assert response.status_code == 200
    else:
        assert response.status_code == 503


def test_database_check_and_closed_redis_port():
    ok, error = check_database(get_engine())
    assert ok and error is None
    redis_ok, _redis_error = check_redis("redis://127.0.0.1:6399/15")
    assert redis_ok is False


def test_login_and_fixture_research(client, db, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "research_fixtures", True)
    denied = client.get("/api/topics")
    assert denied.status_code == 401
    headers = login(client)
    started = client.post("/api/research/runs", headers=headers)
    assert started.status_code == 200
    db.rollback()
    db.expire_all()
    snapshot_id = started.json()["id"]
    from app.modules.trend_research.service import execute_snapshot

    if started.json()["status"] == "running":
        execute_snapshot(snapshot_id)
    db.expire_all()
    topics = client.get("/api/topics", headers=headers)
    assert topics.status_code == 200
    body = topics.json()
    assert len(body) >= 4
    assert any(item["breakdown"].get("momentum") is not None for item in body)
    completed = client.get(f"/api/research/runs/{snapshot_id}", headers=headers).json()
    assert completed["status"] == "completed"
    assert completed["topic_count"] > 0
    again = client.post("/api/research/runs", headers=headers)
    if again.json()["status"] == "running":
        execute_snapshot(again.json()["id"])
    db.expire_all()
    second = client.get("/api/topics", headers=headers).json()
    assert len(second) == len(body)


def test_settings_allow_kids_and_reject_public_autopublish(client):
    headers = login(client)
    kids = client.patch("/api/settings", headers=headers, json={"made_for_kids": True})
    assert kids.status_code == 200 and kids.json()["made_for_kids"] is True
    public = client.patch("/api/settings", headers=headers, json={"auto_publish_public": True})
    assert public.status_code == 400
    renamed = client.patch("/api/settings", headers=headers, json={"name": "Desk Two", "daily_render_cap": 1})
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Desk Two"
    assert renamed.json()["made_for_kids"] is True


def test_add_manual_topic_and_draft_in_background(client, db, monkeypatch, single_step_scripts):
    headers = login(client)
    scheduled = []
    monkeypatch.setattr(jobs, "execute_draft", scheduled.append)
    body = {
        "title": "What if a clock could rewind one minute?",
        "series": "what_if",
        "angle": "Show a missed train and one second chance.",
    }
    created = client.post("/api/topics", headers=headers, json=body)
    assert created.status_code == 201, created.text
    topic = created.json()
    assert topic["is_manual"] and topic["status"] == "new"
    assert topic["angle"] == body["angle"]
    assert client.post("/api/topics", headers=headers, json={**body, "title": body["title"].upper()}).status_code == 409
    assert client.get("/api/topics?limit=1", headers=headers).json()[0]["id"] == topic["id"]
    assert client.post(f"/api/topics/{topic['id']}/accept", headers=headers).status_code == 200

    path = f"/api/topics/{topic['id']}/script-drafts"
    started = client.post(path, headers=headers)
    assert started.status_code == 202, started.text
    run = started.json()
    assert run["status"] == "queued"
    assert client.post(path, headers=headers).json()["id"] == run["id"]
    assert scheduled == [run["id"]]
    assert client.get("/api/script-drafts", headers=headers).json()[0]["phase"] == "queued"

    observed = []

    class Writer:
        def complete(self, system, user):
            with get_session() as progress_db:
                observed.append(progress_db.get(ScriptDraftRun, uuid.UUID(run["id"])).phase)
            text = "Invalid output" if len(observed) == 1 else json.dumps(
                build_template_script(body["title"], body["series"], body["angle"], "General")
            )
            return LLMResult(text, 10, 20, "fixture")

    script = jobs.run_draft(db, uuid.UUID(run["id"]), llm=Writer())
    assert observed == ["writing", "revising"]
    assert jobs.run_draft(db, uuid.UUID(run["id"]), llm=Writer()) is None
    result = client.get("/api/script-drafts", headers=headers).json()[0]
    assert result["status"] == "completed"
    assert result["script_id"] == str(script.id)
    assert client.get(f"/api/scripts/{script.id}", headers=headers).status_code == 200
    assert client.post(f"/api/scripts/{script.id}/reject", headers=headers).status_code == 200
    assert client.get("/api/script-drafts", headers=headers).json() == []


def test_interrupted_draft_can_be_retried(client, db, monkeypatch):
    headers = login(client)
    monkeypatch.setattr(jobs, "execute_draft", lambda _: None)
    topic_id = client.post("/api/topics", headers=headers, json={"title": "Try a fresh draft"}).json()["id"]
    assert client.post(f"/api/topics/{topic_id}/accept", headers=headers).status_code == 200
    path = f"/api/topics/{topic_id}/script-drafts"
    old = client.post(path, headers=headers).json()
    recorded = db.get(ScriptDraftRun, uuid.UUID(old["id"]))
    recorded.updated_at = utcnow() - jobs.DRAFT_TIMEOUT * 2
    db.commit()
    expired = client.get("/api/script-drafts", headers=headers).json()[0]
    assert expired["status"] == "failed"
    assert "Retry" in expired["error"]
    retried = client.post(path, headers=headers).json()
    assert retried["id"] != old["id"]
    assert retried["status"] == "queued"


def test_celery_schedule_is_in_india_time():
    from app.workers.celery_app import celery_app

    schedule = celery_app.conf.beat_schedule
    assert schedule["daily-research"]["schedule"].hour == {6}
    assert schedule["evening-analytics"]["schedule"].hour == {20}
    assert celery_app.conf.timezone == "Asia/Kolkata"
