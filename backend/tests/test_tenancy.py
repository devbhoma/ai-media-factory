"""One user must never see or change another user's data."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text, update

from app.core.errors import AppError
from app.core.tenant import ai_settings, bind_channel, unbind
from app.core.time import utcnow
from app.models import (
    Character,
    Series,
    AutomationRun, Category, Channel, ContentTemplate, Episode, OAuthCredential, ProductionSlot, PublishingJob, Script,
    Story, SystemAlert, TopicIdea, TrendSnapshot, User, WorkTask,
)
from app.modules.channels.service import current_channel, seed_if_needed
from app.modules.identity import service as identity
from tests.conftest import login

# A second account with one record of every addressable kind.
PARAMS = ("topic_id", "script_id", "episode_id", "story_id", "category_id", "template_id", "snapshot_id", "alert_id", "run_id",
          "series_id", "character_id", "task_id", "slot_id")
SECRET = "OTHER-USERS-PRIVATE-TEXT"


def _invite(client, admin_headers, email, phone):
    link = client.post("/api/admin/invitations", headers=admin_headers, json={"email": email}).json()["link"]
    token = link.split("token=")[1]
    assert client.get(f"/api/invitations/{token}").json() == {"email": email}
    response = client.post("/api/invitations/accept", json={
        "token": token, "full_name": "Second Person", "phone": phone, "password": "second-pass-1"})
    assert response.status_code == 200, response.text
    return token, response.json()


def _seed_private_records(db, email):
    user = db.scalars(select(User).where(User.email == email)).one()
    unbind(db)
    channel = db.scalars(select(Channel).where(Channel.workspace_id == identity.workspace_of(db, user).id)).one()
    topic = TopicIdea(channel_id=channel.id, cluster_key="secret", title=SECRET, angle=SECRET, series="s",
                      status="new", source_urls=[])
    snapshot = TrendSnapshot(channel_id=channel.id, status="completed", warnings=[])
    template = ContentTemplate(channel_id=channel.id, name=SECRET, config={})
    category = Category(channel_id=channel.id, name=SECRET, slug="secret-cat")
    alert = SystemAlert(channel_id=channel.id, kind="stuck_work", message=SECRET)
    run = AutomationRun(channel_id=channel.id, run_date=__import__("datetime").date.today(), status="completed")
    character = Character(channel_id=channel.id, slug="secret-cast", name=SECRET, is_cast=True, palette={}, appearance_prompt=SECRET)
    series = Series(channel_id=channel.id, name=SECRET, premise=SECRET, cast_ids=[], seed_keywords=[])
    db.add_all([topic, snapshot, template, category, alert, run, character, series])
    db.flush()
    story = Story(channel_id=channel.id, topic_id=topic.id, title=SECRET)
    db.add(story)
    db.flush()
    script = Script(channel_id=channel.id, topic_id=topic.id, story_id=story.id, title=SECRET, payload={})
    db.add(script)
    db.flush()
    episode = Episode(channel_id=channel.id, topic_id=topic.id, script_id=script.id, state="qc_passed")
    db.add(episode)
    db.flush()
    db.add(PublishingJob(channel_id=channel.id, episode_id=episode.id, status="failed", error=SECRET))
    task = WorkTask(channel_id=channel.id, series_id=series.id, kind="render", lane="heavy", subject=f"episode:{episode.id}",
                    ref_id=str(episode.id), title=SECRET, status="failed", error=SECRET, log=SECRET,
                    progress={"label": "Rendering", "detail": SECRET}, history=[{"at": "2026-12-26T00:00:00+00:00", "text": SECRET}])
    slot = ProductionSlot(channel_id=channel.id, series_id=series.id, topic_id=topic.id, status="stuck", note=SECRET,
                          publish_at=utcnow() + timedelta(days=1))
    db.add_all([task, slot])
    db.commit()
    return dict(zip(PARAMS, (str(x.id) for x in (topic, script, episode, story, category, template, snapshot, alert, run, series, character, task, slot))))


@pytest.fixture
def two_users(client, db):
    admin = login(client)
    _invite(client, admin, "second@example.com", "+919111111111")
    ids = _seed_private_records(db, "second@example.com")
    client.cookies.clear()
    return admin, ids


def _routes(app):
    for path, operations in app.openapi()["paths"].items():
        if path.startswith("/api/"):
            yield path, [method.upper() for method in operations]


def test_no_route_reaches_another_workspace(client, db, two_users):
    admin, ids = two_users
    other = login(client, "second@example.com", "second-pass-1")
    client.cookies.clear()
    assert SECRET in client.get(f"/api/topics/{ids['topic_id']}", headers=other).text
    client.cookies.clear()

    checked, accepted = 0, []
    for template, methods in _routes(client.app):
        path = template
        if path == "/api/health" or path.startswith(("/api/auth/", "/api/invitations", "/api/admin/")):
            continue
        for name in PARAMS:
            path = path.replace("{" + name + "}", ids[name])
        path = path.replace("{kind}", "video").replace("{action}", "approve").replace("{name}", "s0-0.jpg")
        path = path.replace("{item_id}", ids["topic_id"])
        assert "{" not in path, f"add an id for {template}"
        for method in methods:
            body = {"ids": [ids["topic_id"]], "action": "dismiss"} if method in {"POST", "PATCH", "PUT"} else None
            response = client.request(method, path, headers=admin, json=body)
            assert SECRET not in response.text, f"{method} {template} leaked another workspace's data"
            assert response.status_code < 500, f"{method} {template}: {response.status_code} {response.text[:200]}"
            if template == "/api/control-room/tasks/{task_id}" and method == "GET":
                continue  # one queue for the whole computer: the administrator sees that the work is there, not what it is
            if "{" in template and response.status_code < 300:
                accepted.append(f"{method} {template} {response.text[:120]}")
            checked += 1
    assert checked > 80
    # The chain endpoint answers for every kind of id, and none of them reaches the other workspace.
    for kind, key in (("topic", "topic_id"), ("story", "story_id"), ("script", "script_id"), ("episode", "episode_id")):
        response = client.get(f"/api/chain/{kind}/{ids[key]}", headers=admin)
        assert response.status_code == 404 and SECRET not in response.text, f"chain/{kind} reached another workspace"
    assert not accepted, "routes that accepted another workspace's id:\n" + "\n".join(accepted)

    # Nothing of the second user's changed.
    db.expire_all()
    unbind(db)
    assert db.get(TopicIdea, uuid.UUID(ids["topic_id"])).status == "new"
    assert db.get(Story, uuid.UUID(ids["story_id"])).status == "draft"
    assert db.get(Script, uuid.UUID(ids["script_id"])).status == "draft"
    assert db.get(Episode, uuid.UUID(ids["episode_id"])).state == "qc_passed"
    assert db.get(SystemAlert, uuid.UUID(ids["alert_id"])).resolved_at is None


def test_each_user_starts_with_their_own_empty_channel(client, two_users):
    admin, _ = two_users
    other = login(client, "+91 91111 11111", "second-pass-1")  # phone number works as the sign-in name
    mine, theirs = client.get("/api/settings", headers=admin).json(), client.get("/api/settings", headers=other).json()
    assert mine["id"] != theirs["id"]
    assert theirs["youtube_connected"] is False
    assert client.get("/api/categories", headers=other).status_code == 200
    assert client.get("/api/admin/users", headers=other).status_code == 403


def test_invitations_work_once_and_disabled_users_lose_access(client, db):
    admin = login(client)
    token, joined = _invite(client, admin, "once@example.com", "+919222222222")
    again = client.post("/api/invitations/accept", json={
        "token": token, "full_name": "X", "phone": "+919333333333", "password": "second-pass-1"})
    assert again.status_code == 404
    session = {"Authorization": f"Bearer {joined['token']}"}
    client.cookies.clear()
    assert client.get("/api/auth/me", headers=session).status_code == 200
    client.patch(f"/api/admin/users/{joined['id']}", headers=admin, json={"is_active": False})
    client.cookies.clear()
    assert client.get("/api/auth/me", headers=session).status_code == 401


def test_ai_keys_are_private_and_encrypted(client, db, two_users, monkeypatch):
    from app.core.config import get_settings

    admin, _ = two_users
    monkeypatch.setattr(get_settings(), "gemini_api_key", "server-key")
    other = login(client, "second@example.com", "second-pass-1")
    client.cookies.clear()

    saved = client.put("/api/workspace/keys", headers=other, json={"keys": {"openai_api_key": "sk-their-own"}})
    assert saved.status_code == 200 and "sk-their-own" not in saved.text
    stored = db.execute(text("select value from workspace_secrets")).scalar()
    assert stored.startswith("enc1:") and "sk-their-own" not in stored

    for email, expected in (("second@example.com", ("sk-their-own", "")), ("admin@example.com", ("", "server-key"))):
        user = db.scalars(select(User).where(User.email == email)).one()
        unbind(db)
        bind_channel(db, db.scalars(select(Channel).where(
            Channel.workspace_id == identity.workspace_of(db, user).id)).one())
        assert (ai_settings().openai_api_key, ai_settings().gemini_api_key) == expected


def test_youtube_tokens_are_encrypted_at_rest(db):
    channel = current_channel(db)
    db.add(OAuthCredential(channel_id=channel.id, provider="youtube", access_token="ya29.plain", refresh_token="1//r"))
    db.commit()
    raw = db.execute(text("select access_token, refresh_token from oauth_credentials")).one()
    assert all(value.startswith("enc1:") for value in raw)
    db.expire_all()
    assert db.scalars(select(OAuthCredential)).one().access_token == "ya29.plain"


def test_unbound_session_cannot_pick_a_channel(db):
    unbind(db)
    with pytest.raises(AppError):
        current_channel(db)


def test_database_filter_hides_other_workspaces_even_without_route_checks(client, db, two_users):
    _, ids = two_users
    db.expunge_all()
    bind_channel(db, seed_if_needed(db))
    for model, key in ((TopicIdea, "topic_id"), (Story, "story_id"), (Script, "script_id"), (Episode, "episode_id"),
                       (Category, "category_id"), (ContentTemplate, "template_id"), (TrendSnapshot, "snapshot_id"),
                       (SystemAlert, "alert_id"), (AutomationRun, "run_id")):
        assert db.get(model, uuid.UUID(ids[key])) is None, model.__name__
        assert not db.scalars(select(model).where(model.id == uuid.UUID(ids[key]))).all(), model.__name__
    assert db.scalar(select(func.count()).select_from(PublishingJob)) == 0
    changed = db.execute(update(TopicIdea).where(TopicIdea.id == uuid.UUID(ids["topic_id"])).values(title="x"))
    assert changed.rowcount == 0
    db.rollback()
