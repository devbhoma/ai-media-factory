"""Facebook and Instagram, against a pretend Meta: no request leaves this computer."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.core.config import get_settings
from app.core.security import issue_token
from app.core.time import IST
from app.integrations import meta_publish
from app.models import Asset, Episode, PublishingJob, Script, SocialAccount, SocialPost, SystemAlert, VideoAnalytics, WorkTask
from app.modules.publishing import meta, social_auto
from tests.test_autopilot import _auth, _video


class FakeMeta:
    """Keeps what a real Page would keep, so a double post shows up."""

    def __init__(self):
        self.calls, self.files, self.reels, self.media, self.videos = [], [], [], [], []
        self.pages = [{"id": "p1", "name": "VibeNova", "access_token": "page-secret",
                       "instagram_business_account": {"id": "i1", "username": "vibe"}}]
        self.granted = list(meta_publish.SCOPES)
        self.break_after_publish = self.signed_out = self.broken = False
        self.count = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = request.read()
        url = str(request.url)
        assert "-secret" not in url  # no key or token in an address
        path, form = request.url.path, {k: v[0] for k, v in parse_qs(body.decode("utf-8", "ignore")).items()}
        self.calls.append((request.method, path, form))
        answer = lambda data, status=200: httpx.Response(status, json=data)  # noqa: E731
        if path.endswith("/oauth/access_token"):
            return answer({"access_token": "user-secret-long" if form.get("grant_type") else "user-secret-short"})
        if self.signed_out:
            return answer({"error": {"code": 190, "message": "token page-secret is bad"}}, 400)
        if request.url.host == "rupload.facebook.com":
            assert request.headers["Authorization"] == "OAuth page-secret" and request.headers["offset"] == "0"
            assert int(request.headers["file_size"]) == len(body) and "transfer-encoding" not in request.headers
            self.files.append(path)
            return answer({"success": True})
        if path.endswith("/me/permissions"):
            return answer({"data": [{"permission": name, "status": "granted"} for name in self.granted]})
        if path.endswith("/me/accounts"):
            return answer({"data": [{k: v for k, v in page.items() if k != "instagram_business_account"} for page in self.pages]})
        page = next((p for p in self.pages if path.endswith("/" + p["id"])), None)
        if page:
            return answer({"id": page["id"], **{k: v for k, v in page.items() if k == "instagram_business_account"}})
        assert request.headers["Authorization"] == "Bearer page-secret"
        if path.endswith("/p1/video_reels"):
            if form["upload_phase"] == "start":
                self.count += 1
                return answer({"video_id": f"v{self.count}"})
            self.reels.append((form["video_id"], form["description"], form["video_state"]))
        elif path.endswith("/p1/videos") and request.method == "POST":
            assert b"film" in body or len(body) > 100
            self.videos.append({"id": f"L{len(self.videos) + 1}", "description": body.split(b'name="description"\r\n\r\n')[1].split(b"\r\n--")[0].decode()})
            if not self.break_after_publish:
                return answer({"id": self.videos[-1]["id"]})
        elif path.endswith("/p1/videos"):
            return answer({"data": self.videos})
        elif "/v2" in path and path.rsplit("/", 1)[1].startswith("L"):
            return answer({"status": {"video_status": "error" if self.broken else "ready"}})
        elif path.endswith("/i1/media") and request.method == "POST":
            assert form["media_type"] == "REELS" and form["upload_type"] == "resumable"
            self.count += 1
            self.caption = form["caption"]
            return answer({"id": f"c{self.count}"})
        elif path.endswith("/i1/media_publish"):
            self.media.append({"id": f"m{form['creation_id']}", "caption": self.caption, "permalink": "https://www.instagram.com/reel/x/"})
        elif path.endswith("/i1/media"):
            return answer({"data": self.media})
        elif "/v2" in path and path.rsplit("/", 1)[1].startswith("v"):
            if self.broken:
                return answer({"status": {"video_status": "error"}})
            out = any(row[0] == path.rsplit("/", 1)[1] for row in self.reels)
            return answer({"status": {"video_status": "ready", "publishing_phase": {"status": "completed" if out else "not_started"}}})
        elif path.rsplit("/", 1)[1].startswith("c"):
            return answer({"status_code": "ERROR" if self.broken else "PUBLISHED" if self.media else "FINISHED"})
        else:
            return answer({"permalink": self.media[-1]["permalink"]})
        if self.break_after_publish:  # Meta did it, but the answer never came
            self.break_after_publish = False
            raise httpx.ReadTimeout("lost", request=request)
        return answer({"success": True, "id": self.media[-1]["id"] if self.media else ""})


@pytest.fixture
def fake(monkeypatch):
    server = FakeMeta()
    settings = get_settings()
    monkeypatch.setattr(settings, "meta_app_id", "app")
    monkeypatch.setattr(settings, "meta_app_secret", "app-secret")
    monkeypatch.setattr(settings, "meta_config_id", "")
    init = meta_publish.Meta.__init__
    monkeypatch.setattr(meta_publish.Meta, "__init__",
                        lambda self, token="": init(self, token, transport=httpx.MockTransport(server), sleep=lambda _s: None))
    return server


@pytest.fixture
def ready(db, tmp_path, fake):
    channel, _script, episode = _video(db, tmp_path, state="public")
    episode.duration_seconds = 25
    meta.connect(db, channel.id, "code")
    return channel, episode


def _post(client, episode, platforms=("facebook", "instagram"), caption="मज़ेदार रेस #hindi"):
    return client.post(f"/api/episodes/{episode.id}/social", headers=_auth(client), json={"platforms": list(platforms), "caption": caption})


def _row(db, platform):
    db.expire_all()
    return db.query(SocialPost).filter_by(platform=platform).one()


def test_connect_from_settings(client, db, fake):
    headers = _auth(client)
    assert client.get("/api/meta/status", headers=headers).json() == {"configured": True, "signed_in": False, "page": None, "instagram": None}
    url = urlparse(client.get("/api/meta/oauth/start", headers=headers).json()["authorization_url"])
    query = parse_qs(url.query)
    assert url.netloc == "www.facebook.com" and "instagram_content_publish" in query["scope"][0] and "app-secret" not in url.query
    back = client.get("/api/meta/oauth/callback", params={"code": "x", "state": query["state"][0]}, follow_redirects=False)
    assert back.headers["location"].endswith("/settings?meta=connected")
    seen = client.get("/api/meta/status", headers=headers).json()
    assert seen["page"]["name"] == "VibeNova" and seen["instagram"]["name"] == "vibe" and "secret" not in json.dumps(seen)
    raw = db.connection().exec_driver_sql("select user_token, page_token from social_accounts").one()
    assert "secret" not in "".join(raw)  # stored encrypted
    assert client.post("/api/meta/disconnect", headers=headers).json()["signed_in"] is False


def test_a_foreign_or_missing_state_is_refused(client, db, fake):
    for state in ("", "nonsense", issue_token("yt:123", get_settings().auth_secret)):
        back = client.get("/api/meta/oauth/callback", params={"code": "x", "state": state}, follow_redirects=False)
        assert back.headers["location"].endswith("meta=error")
    assert db.query(SocialAccount).count() == 0 and fake.calls == []
    assert client.get("/api/meta/status").status_code == 401


def test_several_pages_ask_which_one(client, db, fake):
    headers = _auth(client)
    fake.pages.append({"id": "p2", "name": "Other", "access_token": "page-secret-2"})
    from app.modules.channels.service import current_channel

    assert meta.connect(db, current_channel(db).id, "code") == "choose"
    assert client.get("/api/meta/status", headers=headers).json()["page"] is None
    pages = client.get("/api/meta/pages", headers=headers).json()
    assert [p["name"] for p in pages] == ["VibeNova", "Other"] and "secret" not in json.dumps(pages)
    assert client.post("/api/meta/page", headers=headers, json={"page_id": "p2"}).json() | {} == {
        "configured": True, "signed_in": True, "page": {"id": "p2", "name": "Other"}, "instagram": None}
    assert client.post("/api/meta/page", headers=headers, json={"page_id": "p9"}).status_code == 404
    db.expire_all()
    assert meta.connect(db, current_channel(db).id, "code") == "connected"  # signing in again keeps the choice


def test_permission_or_page_missing(client, db, fake):
    from app.modules.channels.service import current_channel

    state = lambda: issue_token(f"mt:{current_channel(db).id}", get_settings().auth_secret)  # noqa: E731
    go = lambda: client.get("/api/meta/oauth/callback", params={"code": "x", "state": state()}, follow_redirects=False).headers["location"]  # noqa: E731
    fake.granted = ["pages_show_list"]
    assert go().endswith("meta=permission")
    fake.granted, fake.pages = list(meta_publish.SCOPES), []
    assert go().endswith("meta=no_page")


def test_posts_to_both_and_never_twice(client, db, ready, fake):
    _channel, episode = ready
    response = _post(client, episode)
    assert response.status_code == 200, response.text
    assert fake.reels == [("v1", "मज़ेदार रेस #hindi", "PUBLISHED")] and len(fake.media) == 1 and len(fake.files) == 2
    seen = client.get(f"/api/episodes/{episode.id}/social", headers=_auth(client)).json()
    assert [p["post"]["status"] for p in seen["places"]] == ["posted", "posted"]
    assert seen["places"][0]["post"]["url"] == "https://www.facebook.com/reel/v1"
    assert seen["places"][1]["post"]["url"] == "https://www.instagram.com/reel/x/"
    assert _post(client, episode).status_code == 409 and len(fake.reels) == 1
    assert db.query(PublishingJob).count() == 0 and db.get(Episode, episode.id).state == "public"  # YouTube side untouched


@pytest.mark.parametrize("platform", ["facebook", "instagram"])
def test_a_lost_answer_does_not_post_twice(client, db, ready, fake, platform):
    fake.break_after_publish = True
    _post(client, ready[1], [platform])
    row = _row(db, platform)
    assert row.status == "failed" and row.publishing and "Could not reach Meta" in row.error
    task = db.query(WorkTask).filter_by(kind="social").one()
    assert task.status == "waiting" and task.auto_retries == 1  # by itself, later
    from app.modules.work import queue

    queue.act(db, task.id, "now")
    row = _row(db, platform)
    assert row.status == "posted" and row.url
    assert len(fake.reels) + len(fake.media) == 1 and len(fake.files) == 1


@pytest.mark.parametrize("platform", ["facebook", "instagram"])
def test_a_video_meta_cannot_use_starts_new(client, db, ready, fake, platform):
    fake.broken = True
    _post(client, ready[1], [platform])
    row = _row(db, platform)
    assert row.status == "failed" and row.upload_id is None and not row.publishing
    fake.broken, fake.reels, fake.media = False, [], []
    assert _post(client, ready[1], [platform], "नया").status_code == 200
    row = _row(db, platform)
    assert row.status == "posted" and row.caption == "नया" and len(fake.files) == 2


def test_ended_sign_in_raises_an_alert(client, db, ready, fake):
    fake.signed_out = True
    _post(client, ready[1], ["facebook"])
    row = _row(db, "facebook")
    assert row.status == "failed" and "Reconnect" in row.error and "secret" not in row.error
    assert db.query(SystemAlert).filter_by(kind="meta_auth", resolved_at=None).count() == 1
    fake.signed_out = False
    meta.connect(db, ready[0].id, "code")
    assert db.query(SystemAlert).filter_by(kind="meta_auth", resolved_at=None).count() == 0


def test_what_is_refused_before_anything_is_sent(client, db, ready, fake):
    channel, episode = ready
    before = len(fake.calls)
    assert _post(client, episode, caption="#a " * 31).status_code == 422
    assert _post(client, episode, caption="x" * 2201).status_code == 422
    assert _post(client, episode, caption="Pokemon race").status_code == 422
    episode.duration_seconds = 1300
    db.commit()
    assert "1200 seconds" in _post(client, episode).text  # Facebook's limit; nothing starts, Instagram neither
    episode.duration_seconds, episode.state = 25, "qc_passed"
    db.commit()
    assert _post(client, episode).status_code == 409
    episode.state, episode.video_path = "public", "/nowhere.mp4"
    db.commit()
    assert _post(client, episode).status_code == 409
    meta.disconnect(db, channel)
    assert "Connect Facebook" in _post(client, episode).text
    assert db.query(SocialPost).count() == 0 and len(fake.calls) == before


def test_caption_starts_from_the_youtube_text(db, tmp_path):
    _channel, script, _episode = _video(db, tmp_path)
    script.payload = {**script.payload, "title": "रेस!", "description": "मज़ेदार रेस।\n\n#Shorts #comedy", "tags": ["x"]}
    assert meta.default_caption(script) == "रेस!\n\nमज़ेदार रेस।\n\n#comedy"
    script.payload = {**script.payload, "description": "मज़ेदार।", "tags": ["हिंदी कहानी", "race"]}
    assert meta.default_caption(script) == "रेस!\n\nमज़ेदार।\n\n#हिंदीकहानी #race"


# ---- by itself

def _short(db, tmp_path, key, *, hours_ago, now, **values):
    channel, _script, episode = _video(db, tmp_path, state="public", key=key)
    episode.duration_seconds, episode.youtube_video_id, episode.published_at = 25, f"yt-{key}", now - timedelta(hours=hours_ago)
    for name, value in values.items():
        setattr(episode, name, value)
    db.commit()
    return episode


@pytest.fixture
def auto(db, tmp_path, fake, monkeypatch):
    """Switched on ten days ago; it is noon in India."""
    from app.modules.channels.service import current_channel

    monkeypatch.setattr(social_auto, "_youtube_name", lambda *_a: "@vibe")
    monkeypatch.setattr(social_auto, "_deleted", lambda video_id: video_id == "yt-deleted")
    real = datetime.now(IST)
    noon = real.replace(hour=12, minute=0)  # the last noon that has been: the rows get the real time, and that must not lie before it
    channel, now = current_channel(db), (noon if noon <= real else noon - timedelta(days=1)).astimezone(UTC)
    meta.connect(db, channel.id, "code")
    social_auto.switch(db, channel, True)
    account = db.query(SocialAccount).one()
    account.auto = {**account.auto, "since": (now - timedelta(days=10)).isoformat(), "checked_from": (now - timedelta(days=10)).isoformat()}
    db.commit()
    return channel, now


def _age_posts(db, now):
    for row in db.query(SocialPost):
        row.posted_at = now - timedelta(hours=2)
    db.commit()


def test_a_new_short_goes_out_an_hour_after_youtube(db, tmp_path, fake, auto):
    channel, now = auto
    episode = _short(db, tmp_path, "a", hours_ago=0.5, now=now)
    assert social_auto.fill(db, channel, now) == {"skipped": "nothing to post"}
    later = now + timedelta(minutes=31)
    assert social_auto.fill(db, channel, later)["places"] == ["facebook", "instagram"]
    assert fake.reels[0][1].endswith("https://youtube.com/shorts/yt-a") and fake.media[0]["caption"].endswith("YouTube पर देखें: @vibe")
    assert "http" not in fake.media[0]["caption"]
    _age_posts(db, now)
    assert "skipped" in social_auto.fill(db, channel, later) and len(fake.reels) == len(fake.media) == 1
    assert social_auto.keep_file(db, episode, now) is False


def test_what_stays_out(db, tmp_path, fake, auto):
    channel, now = auto
    _short(db, tmp_path, "endless", hours_ago=2, now=now, duration_seconds=1000)  # Instagram stops at 15 minutes
    _short(db, tmp_path, "square", hours_ago=2, now=now, render_config={"aspect_ratio": "1:1"})
    _short(db, tmp_path, "booked", hours_ago=2, now=now, state="scheduled")
    assert "skipped" in social_auto.fill(db, channel, now) and fake.files == []
    social_auto.switch(db, channel, False)
    _short(db, tmp_path, "ok", hours_ago=2, now=now)
    assert social_auto.fill(db, channel, now) == {"skipped": "off"} and fake.files == []


def test_a_video_deleted_on_youtube_stays_out(db, tmp_path, fake, auto):
    channel, now = auto
    _short(db, tmp_path, "deleted", hours_ago=6, now=now)
    _short(db, tmp_path, "ok", hours_ago=5, now=now)
    assert "episode" in social_auto.fill(db, channel, now)
    assert len(fake.reels) == 1 and fake.reels[0][1].endswith("yt-ok")
    assert db.query(SocialAccount).one().auto["gone"] == ["yt-deleted"] and social_auto.overview(db, channel, now)["new_waiting"] == 0


@pytest.mark.parametrize("status, gone", [(404, True), (200, False), (401, False), (500, False)])
def test_only_not_found_means_deleted(monkeypatch, status, gone):
    monkeypatch.setattr(social_auto.httpx, "get", lambda *_a, **_k: httpx.Response(status))
    assert social_auto._deleted("x") is gone


def test_shows_for_kids_go_too(db, tmp_path, fake, auto):
    channel, now = auto
    kids = _short(db, tmp_path, "kids", hours_ago=2, now=now)
    script = db.get(Script, kids.script_id)
    script.payload = {**script.payload, "audience": "children 4-8 years"}
    db.commit()
    assert social_auto.fill(db, channel, now)["places"] == ["facebook", "instagram"]


@pytest.mark.parametrize("values", [{"duration_seconds": 300, "render_config": {"aspect_ratio": "16:9"}}, {"duration_seconds": 129}])
def test_a_long_video_is_a_normal_video_on_facebook(db, tmp_path, fake, auto, values):
    channel, now = auto
    _short(db, tmp_path, "long", hours_ago=2, now=now, **values)
    fake.break_after_publish = True  # Facebook has it, but the answer never came
    social_auto.fill(db, channel, now)
    assert _row(db, "facebook").status == "failed" and len(fake.videos) == 1 and fake.reels == []
    meta.run(db, _row(db, "facebook").id)
    row = _row(db, "facebook")
    assert row.status == "posted" and row.url == "https://www.facebook.com/watch/?v=L1" and len(fake.videos) == 1  # not sent twice
    assert ("watch?v=yt-long" in row.caption) == (values["duration_seconds"] > 180)
    assert _row(db, "instagram").status == "posted"


def test_old_videos_at_fixed_hours_best_first(db, tmp_path, fake, auto):
    channel, now = auto
    today = now.date()
    for key, views in (("weak", 5), ("best", 900), ("good", 100), ("fair", 50), ("poor", 1)):
        episode = _short(db, tmp_path, key, hours_ago=24 * 20, now=now)
        db.add(VideoAnalytics(episode_id=episode.id, channel_id=channel.id, youtube_video_id=key, window="7d", start_date=today,
                              end_date=today, captured_at=now, metrics={"views": views}))
    db.commit()
    seen = []
    for hour in (7, 8, 9, 10, 12):
        at = now + timedelta(hours=hour - 12)
        social_auto.fill(db, channel, at)
        for row in db.query(SocialPost):  # as if it had gone out in this hour
            row.posted_at, row.created_at = now - timedelta(hours=6), now
        db.commit()
        seen.append([row[1].rsplit("yt-", 1)[1] for row in fake.reels])
    assert seen == [[], ["best"], ["best"], ["best", "good"], ["best", "good", "fair"]]
    assert social_auto.overview(db, channel, now)["old_waiting"] == 2


def test_a_gap_between_two_videos(db, tmp_path, fake, auto):
    channel, now = auto
    _short(db, tmp_path, "a", hours_ago=5, now=now)
    _short(db, tmp_path, "b", hours_ago=4, now=now)
    social_auto.fill(db, channel, now)
    for row in db.query(SocialPost):
        row.posted_at = now
    db.commit()
    assert social_auto.fill(db, channel, now + timedelta(minutes=10)) == {"skipped": "gap"}
    assert "episode" in social_auto.fill(db, channel, now + timedelta(minutes=50)) and len(fake.reels) == 2


def test_it_stops_after_three_errors_and_can_go_on(db, tmp_path, fake, auto):
    channel, now = auto
    fake.broken = True
    for key in ("a", "b"):
        _short(db, tmp_path, key, hours_ago=5, now=now)
        social_auto.fill(db, channel, now)
    assert social_auto.fill(db, channel, now) == {"skipped": "stopped"}
    assert not social_auto.overview(db, channel, now)["on"] and "3 errors" in social_auto.overview(db, channel, now)["stopped"]
    assert db.query(SystemAlert).filter_by(kind="social_auto", resolved_at=None).count() == 1
    fake.broken, fake.reels, fake.media = False, [], []
    assert social_auto.switch(db, channel, True)["on"]
    assert db.query(SystemAlert).filter_by(kind="social_auto", resolved_at=None).count() == 0
    for row in db.query(SocialPost):
        row.created_at = row.updated_at = now
    db.commit()
    assert "skipped" in social_auto.fill(db, channel, now + timedelta(hours=5))
    assert "episode" in social_auto.fill(db, channel, now + timedelta(hours=7))  # the failed one again, later
    assert _row_count(db, "posted") == 2


def _row_count(db, status):
    db.expire_all()
    return db.query(SocialPost).filter_by(status=status).count()


def test_a_refused_text_does_not_block_the_others(db, tmp_path, fake, auto):
    channel, now = auto
    bad = _short(db, tmp_path, "bad", hours_ago=6, now=now)
    script = db.get(Script, bad.script_id)
    script.payload = {**script.payload, "description": "Pokemon race"}
    _short(db, tmp_path, "ok", hours_ago=5, now=now)
    db.commit()
    social_auto.fill(db, channel, now)
    assert _row_count(db, "failed") == 2 and fake.files == []
    social_auto.fill(db, channel, now)
    assert _row_count(db, "posted") == 2


def test_a_file_comes_back_from_drive(db, tmp_path, fake, auto, monkeypatch):
    from app.modules.ops import drive_backup

    channel, now = auto
    path = get_settings().storage_path / "rendered" / "back.mp4"
    episode = _short(db, tmp_path, "gone", hours_ago=24 * 20, now=now, video_path=str(path))
    asset = Asset(episode_id=episode.id, kind="drive_backup", path="f1", details={"md5": hashlib.md5(b"film").hexdigest()})
    db.add(asset)
    db.commit()
    content = {"value": b"wrong"}

    class Files:
        def files(self):
            return self

        def get_media(self, fileId):
            return fileId

    class Download:
        def __init__(self, handle, _request, chunksize):
            self.handle = handle

        def next_chunk(self):
            self.handle.write(content["value"])
            return None, True

    monkeypatch.setattr(drive_backup, "_drive_service", lambda *_a: Files())
    monkeypatch.setattr("googleapiclient.http.MediaIoBaseDownload", Download)
    at = now + timedelta(hours=3)
    assert "skipped" in social_auto.fill(db, channel, at) and not path.exists() and not list(path.parent.glob("*.part"))
    content["value"] = b"film"
    assert "episode" in social_auto.fill(db, channel, at) and path.read_bytes() == b"film" and len(fake.reels) == 1


def test_the_file_stays_until_it_is_posted(db, tmp_path, fake, auto):
    channel, now = auto
    episode = _short(db, tmp_path, "a", hours_ago=30, now=now)
    assert social_auto.keep_file(db, episode, now)
    old = _short(db, tmp_path, "old", hours_ago=24 * 20, now=now)
    assert social_auto.keep_file(db, old, now) and not social_auto.keep_file(db, old, now + timedelta(days=5))  # 14 days from the switch-on
    old.state = "private"
    assert not social_auto.keep_file(db, episode, now + timedelta(days=15))
    social_auto.fill(db, channel, now)
    assert not social_auto.keep_file(db, episode, now)


def test_the_switch_in_settings(client, db, fake, monkeypatch):
    from app.modules.channels.service import current_channel

    monkeypatch.setattr(social_auto, "_youtube_name", lambda *_a: "@vibe")
    headers = _auth(client)
    assert client.get("/api/meta/auto", headers=headers).json()["on"] is False
    assert client.post("/api/meta/auto", headers=headers, json={"on": True}).status_code == 409
    meta.connect(db, current_channel(db).id, "code")
    assert client.post("/api/meta/auto", headers=headers, json={"on": True}).json()["on"] is True
    meta.connect(db, current_channel(db).id, "code")  # signing in again keeps the switch
    assert client.get("/api/meta/auto", headers=headers).json()["on"] is True
    assert client.post("/api/meta/auto", headers=headers, json={"on": False}).json()["on"] is False
