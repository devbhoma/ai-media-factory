from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from starlette.websockets import WebSocketDisconnect

from app.core.config import get_settings
from app.core.security import issue_ws_ticket, read_ws_ticket
from app.core.time import utcnow
from app.models import Episode, Script, TopicIdea
from app.modules.analytics.service import collect_channel_analytics
from app.modules.channels.service import current_channel
from app.modules.publishing.service import live_progress_for, publish_episode
from app.modules.script_generation import jobs as script_jobs
from app.modules.script_generation.service import approve_script
from app.modules.trend_research.fixtures import FixtureCollector
from app.modules.trend_research.service import open_snapshot, run_snapshot
from app.modules.video_rendering.service import approve_for_upload, begin_render, _fail, _report
from app.realtime import EventType, build_event, event_bus, publish_event
from tests.conftest import login


@pytest.fixture(autouse=True)
def _clean_bus():
    event_bus.reset_memory()
    yield
    event_bus.reset_memory()


def _issue_ticket(client, headers) -> str:
    resp = client.post("/api/auth/ws-ticket", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ticket"]
    assert body["expires_in"] > 0
    return body["ticket"]


def test_ws_ticket_security_and_single_use(client):
    settings = get_settings()
    ticket, nonce = issue_ws_ticket("admin", "chan-1", settings.auth_secret, ttl_seconds=60)
    parsed = read_ws_ticket(ticket, settings.auth_secret)
    assert parsed is not None
    assert parsed["subject"] == "admin"
    assert parsed["channel_id"] == "chan-1"
    assert parsed["nonce"] == nonce

    # Tampered and expired tickets fail validation
    assert read_ws_ticket(ticket + "tamper", settings.auth_secret) is None
    expired, _ = issue_ws_ticket("admin", "chan-1", settings.auth_secret, ttl_seconds=-5)
    assert read_ws_ticket(expired, settings.auth_secret) is None

    # Ticket requires authenticated user
    assert client.post("/api/auth/ws-ticket").status_code == 401

    headers = login(client)
    ws_ticket = _issue_ticket(client, headers)

    # First connection succeeds
    with client.websocket_connect(f"/api/ws?ticket={ws_ticket}") as ws:
        hello = ws.receive_json()
        assert hello["type"] == EventType.WS_CONNECTED
        assert hello["payload"]["user_id"] == client.get("/api/auth/me", headers=headers).json()["id"]

    # Reusing the same ticket fails with 4401 (single-use nonce consumed)
    with client.websocket_connect(f"/api/ws?ticket={ws_ticket}") as ws:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            ws.receive_json()
        assert exc_info.value.code == 4401


def test_ws_rejects_missing_auth_and_forbidden_origin(client):
    # No ticket or cookie -> 4401
    with client.websocket_connect("/api/ws") as ws:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            ws.receive_json()
        assert exc_info.value.code == 4401

    # Forbidden origin rejected before accept (CSWSH protection)
    headers = login(client)
    ws_ticket = _issue_ticket(client, headers)
    with pytest.raises(Exception):
        with client.websocket_connect(
            f"/api/ws?ticket={ws_ticket}",
            headers={"origin": "https://evil.example.com"},
        ):
            pass


def test_ws_heartbeat_and_invalid_json(client):
    headers = login(client)
    ws_ticket = _issue_ticket(client, headers)

    with client.websocket_connect(f"/api/ws?ticket={ws_ticket}") as ws:
        hello = ws.receive_json()
        assert hello["type"] == EventType.WS_CONNECTED

        ws.send_json({"type": "ping", "ts": "2026-12-09T00:00:00Z"})
        pong = ws.receive_json()
        assert pong["type"] == EventType.PONG
        assert pong["payload"]["ts"] == "2026-12-09T00:00:00Z"

        ws.send_text("not-valid-json")
        err = ws.receive_json()
        assert err["type"] == EventType.WS_ERROR


def test_ws_multitab_fanout_and_isolation(client, db):
    headers = login(client)
    channel = current_channel(db)
    t1 = _issue_ticket(client, headers)
    t2 = _issue_ticket(client, headers)

    with client.websocket_connect(f"/api/ws?ticket={t1}") as ws1, client.websocket_connect(
        f"/api/ws?ticket={t2}"
    ) as ws2:
        ws1.receive_json()
        ws2.receive_json()

        # Event for a different channel must NOT leak
        publish_event(
            build_event(
                EventType.RENDER_PROGRESS,
                channel_id=uuid.uuid4(),
                entity_type="episode",
                entity_id=uuid.uuid4(),
                payload={"episode_id": "other-channel"},
            )
        )
        # Event restricted to another user must NOT leak
        publish_event(
            build_event(
                EventType.RENDER_PROGRESS,
                channel_id=channel.id,
                entity_type="episode",
                entity_id=uuid.uuid4(),
                payload={"episode_id": "other-user"},
                target_user_ids=["someone-else"],
            )
        )
        # Event for this channel and user reaches both tabs
        publish_event(
            build_event(
                EventType.RENDER_PROGRESS,
                channel_id=channel.id,
                entity_type="episode",
                entity_id="ep-123",
                payload={"episode_id": "ep-123", "state": "rendering"},
            )
        )

        msg1 = ws1.receive_json()
        msg2 = ws2.receive_json()
        assert msg1["type"] == EventType.RENDER_PROGRESS
        assert msg1["payload"]["episode_id"] == "ep-123"
        assert msg2["event_id"] == msg1["event_id"]
        assert msg2["payload"]["episode_id"] == "ep-123"


def test_ws_replay_since_last_event_id_and_resync_flag(client, db):
    headers = login(client)
    channel = current_channel(db)

    first_id = publish_event(
        build_event(
            EventType.RESEARCH_STARTED,
            channel_id=channel.id,
            entity_type="snapshot",
            entity_id="snap-1",
            payload={"id": "snap-1", "status": "running"},
        )
    )
    second_id = publish_event(
        build_event(
            EventType.RESEARCH_COMPLETED,
            channel_id=channel.id,
            entity_type="snapshot",
            entity_id="snap-1",
            payload={"id": "snap-1", "status": "completed"},
        )
    )

    # Reconnect with cursor = first_id should replay only second_id without resync
    ticket = _issue_ticket(client, headers)
    with client.websocket_connect(f"/api/ws?ticket={ticket}&last_event_id={first_id}") as ws:
        hello = ws.receive_json()
        assert hello["type"] == EventType.WS_CONNECTED
        assert hello["payload"]["replayed_count"] == 1
        assert hello["payload"]["resync_required"] is False
        replayed = ws.receive_json()
        assert replayed["event_id"] == second_id
        assert replayed["type"] == EventType.RESEARCH_COMPLETED

    # Reconnect with stale/unknown cursor should set resync_required = True
    ticket2 = _issue_ticket(client, headers)
    with client.websocket_connect(f"/api/ws?ticket={ticket2}&last_event_id=1-0") as ws:
        hello = ws.receive_json()
        assert hello["type"] == EventType.WS_CONNECTED
        assert hello["payload"]["replayed_count"] == 0
        assert hello["payload"]["resync_required"] is True


def test_workflow_events_emitted_end_to_end(client, db, tmp_path):
    headers = login(client)
    channel = current_channel(db)
    ws_ticket = _issue_ticket(client, headers)

    with client.websocket_connect(f"/api/ws?ticket={ws_ticket}") as ws:
        hello = ws.receive_json()
        assert hello["type"] == EventType.WS_CONNECTED

        # 1. Research events
        snap = open_snapshot(db, channel.id)
        run_snapshot(db, snap.id, collectors=[FixtureCollector()], llm=None)
        ev1 = ws.receive_json()
        ev2 = ws.receive_json()
        assert ev1["type"] == EventType.RESEARCH_STARTED
        assert ev2["type"] == EventType.RESEARCH_COMPLETED
        assert ev2["payload"]["id"] == str(snap.id)

        # 2. Script draft + approval events
        topic = TopicIdea(
            channel_id=channel.id,
            cluster_key="manual-realtime-test",
            title="What if oceans froze for 10 seconds?",
            angle="Fast curiosity short",
            series="what_if",
            status="accepted",
        )
        db.add(topic)
        db.commit()

        run, created = script_jobs.queue_draft(db, topic.id)
        assert created is True
        script = script_jobs.run_draft(db, run.id, llm=None)
        assert script is not None

        draft_events = []
        while True:
            ev = ws.receive_json()
            draft_events.append(ev)
            if ev["type"] == EventType.SCRIPT_DRAFT_COMPLETED:
                break
        draft_types = [e["type"] for e in draft_events]
        assert draft_types[0] == EventType.SCRIPT_DRAFT_QUEUED
        assert EventType.SCRIPT_DRAFT_PROGRESS in draft_types
        assert draft_types[-1] == EventType.SCRIPT_DRAFT_COMPLETED
        assert draft_events[-1]["payload"]["script_id"] == str(script.id)

        approve_script(db, script.id, facts_acknowledged=True)
        ev_script_status = ws.receive_json()
        ev_ep_state = ws.receive_json()
        assert ev_script_status["type"] == EventType.SCRIPT_STATUS_CHANGED
        assert ev_script_status["payload"]["status"] == "approved"
        assert ev_ep_state["type"] == EventType.EPISODE_STATE_CHANGED
        assert ev_ep_state["payload"]["state"] == "script_approved"

        # 3. Render queued, progress, failed, and approval events
        episode = begin_render(db, script.id)
        _report(db, episode, "narration", completed=1, total=3)
        _fail(db, episode, "Simulated render error")

        ev_rq = ws.receive_json()
        ev_rp = ws.receive_json()
        ev_rf = ws.receive_json()
        assert ev_rq["type"] == EventType.RENDER_QUEUED
        assert ev_rp["type"] == EventType.RENDER_PROGRESS
        assert ev_rp["payload"]["render_progress"]["phase"] == "narration"
        assert ev_rp["payload"]["render_progress"]["completed"] == 1
        assert ev_rf["type"] == EventType.RENDER_FAILED
        assert ev_rf["payload"]["state"] == "qc_failed"

        # Transition to qc_passed and approve_for_upload -> publish events
        video_file = tmp_path / "demo.mp4"
        video_file.write_bytes(b"fake-mp4-data")
        ep_row = db.get(Episode, episode.id)
        ep_row.state = "qc_passed"
        ep_row.video_path = str(video_file)
        db.commit()

        approve_for_upload(db, episode.id)
        ev_approved = ws.receive_json()
        assert ev_approved["type"] == EventType.EPISODE_STATE_CHANGED
        assert ev_approved["payload"]["state"] == "approved_for_upload"

        def fake_uploader(**kwargs):
            cb = kwargs.get("progress_callback")
            if cb:
                cb(50, "Uploading video… 50%")
            return "yt-vid-999", None

        publish_episode(
            db,
            episode.id,
            privacy="private",
            publish_at=None,
            uploader=fake_uploader,
        )
        assert live_progress_for(episode.id)["status"] == "uploaded"

        pub_events = []
        while True:
            ev = ws.receive_json()
            pub_events.append(ev)
            if ev["type"] == EventType.EPISODE_STATE_CHANGED:
                break
        pub_types = [e["type"] for e in pub_events]
        assert pub_types[0] == EventType.PUBLISH_STARTED
        assert EventType.PUBLISH_PROGRESS in pub_types
        assert EventType.PUBLISH_COMPLETED in pub_types
        assert pub_events[-1]["payload"]["state"] == "uploaded_private"

        # 4. Analytics event
        class FakeAnalytics:
            def fetch(self, video_id, start, end):
                return {"views": 100, "averageViewPercentage": 80}

        ep_row = db.get(Episode, episode.id)
        ep_row.published_at = utcnow() - timedelta(hours=80)
        db.commit()
        collect_channel_analytics(db, client=FakeAnalytics())
        ev_analytics = ws.receive_json()
        assert ev_analytics["type"] == EventType.ANALYTICS_COLLECTED
        assert ev_analytics["payload"]["snapshots_added"] >= 1


def test_health_includes_realtime_metrics(client):
    res = client.get("/api/health")
    body = res.json()
    assert "realtime" in body
    assert body["realtime"]["bus_mode"] == "memory"
    assert "active_connections" in body["realtime"]
    assert "dropped_messages" in body["realtime"]
