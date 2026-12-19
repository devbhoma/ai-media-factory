import hashlib
from datetime import timedelta

from app.core.config import get_settings
from app.core.time import utcnow
from app.models import Asset, Episode, OAuthCredential, Script, TopicIdea
from app.modules.channels.service import current_channel
from app.modules.ops import drive_backup


class _Call:
    def __init__(self, result):
        self.result = result

    def execute(self):
        return self.result

    def next_chunk(self):
        return None, self.result


class FakeDrive:
    """Just enough of the Drive v3 client: one folder, files that remember their MD5."""

    def __init__(self, corrupt=False):
        self.files_made = {}
        self.deleted = []
        self.corrupt = corrupt

    def files(self):
        return self

    def list(self, **_kwargs):
        return _Call({"files": [{"id": "folder"}] if "folder" in self.files_made else []})

    def create(self, body, media_body=None, fields=None):
        if media_body is None:
            self.files_made["folder"] = body
            return _Call({"id": "folder"})
        data = open(media_body._filename, "rb").read()
        md5 = "bad" if self.corrupt else hashlib.md5(data).hexdigest()
        file_id = f"f{len(self.files_made)}"
        self.files_made[file_id] = body
        return _Call({"id": file_id, "md5Checksum": md5, "size": str(len(data)), "webViewLink": f"https://drive/{file_id}"})

    def delete(self, fileId):
        self.deleted.append(fileId)
        return _Call({})


def _episode(db, channel, state, *, days_ago, video=True, youtube_id="yt1"):
    root = get_settings().storage_path
    topic = TopicIdea(channel_id=channel.id, title="t", cluster_key=f"t{utcnow().timestamp()}", status="accepted")
    db.add(topic)
    db.flush()
    script = Script(channel_id=channel.id, topic_id=topic.id, title="पिंग 999", narration="", payload={}, status="approved")
    db.add(script)
    db.flush()
    episode = Episode(channel_id=channel.id, script_id=script.id, topic_id=topic.id, state=state,
                      youtube_video_id=youtube_id, published_at=utcnow() - timedelta(days=days_ago))
    db.add(episode)
    db.flush()
    if video:
        path = root / "rendered" / f"{episode.id}.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"video-" + str(episode.id).encode())
        episode.video_path = str(path)
    episode.updated_at = utcnow() - timedelta(days=days_ago)
    db.commit()
    return episode


def _connect(db, channel):
    db.add(OAuthCredential(channel_id=channel.id, provider=drive_backup.PROVIDER, access_token="a", refresh_token="r"))
    db.commit()


def test_backs_up_then_clears_only_old_public_videos(db, monkeypatch):
    channel = current_channel(db)
    _connect(db, channel)
    drive = FakeDrive()
    monkeypatch.setattr(drive_backup, "_drive_service", lambda *_a: drive)
    old = _episode(db, channel, "public", days_ago=5)
    fresh = _episode(db, channel, "public", days_ago=0.5)
    scheduled = _episode(db, channel, "scheduled", days_ago=5)
    waiting = _episode(db, channel, "approved_for_upload", days_ago=5, youtube_id=None)

    result = drive_backup.backup_channel_videos(db, channel)
    assert result == {"uploaded": 3, "failed": 0}
    names = [body["name"] for key, body in drive.files_made.items() if key != "folder"]
    assert all(name.endswith("[yt1].mp4") and "पिंग 999" in name for name in names)
    # A second run uploads nothing again.
    assert drive_backup.backup_channel_videos(db, channel) == {"uploaded": 0, "failed": 0}

    cleared = drive_backup.clear_local_videos(db, channel.id)
    assert cleared["cleared"] == 1
    from pathlib import Path

    assert not Path(old.video_path).exists()
    assert Path(fresh.video_path).exists()      # public only a day: kept
    assert Path(scheduled.video_path).exists()  # not public yet: kept
    assert Path(waiting.video_path).exists()    # not on YouTube: never backed up or cleared


def test_a_copy_that_does_not_match_is_removed_and_the_video_kept(db, monkeypatch):
    channel = current_channel(db)
    _connect(db, channel)
    drive = FakeDrive(corrupt=True)
    monkeypatch.setattr(drive_backup, "_drive_service", lambda *_a: drive)
    episode = _episode(db, channel, "public", days_ago=10)

    assert drive_backup.backup_channel_videos(db, channel) == {"uploaded": 0, "failed": 1}
    assert drive.deleted == ["f1"]
    assert drive_backup.clear_local_videos(db, channel.id)["cleared"] == 0
    from pathlib import Path

    assert Path(episode.video_path).exists()


def test_a_video_changed_after_backup_is_kept(db, monkeypatch):
    channel = current_channel(db)
    episode = _episode(db, channel, "public", days_ago=10)
    db.add(Asset(episode_id=episode.id, kind=drive_backup.ASSET_KIND, path="x", details={"md5": "old"}))
    db.commit()
    assert drive_backup.clear_local_videos(db, channel.id)["cleared"] == 0


def test_rejected_videos_go_after_a_week_without_backup(db):
    channel = current_channel(db)
    old = _episode(db, channel, "rejected", days_ago=8, youtube_id=None)
    recent = _episode(db, channel, "rejected", days_ago=2, youtube_id=None)
    images = get_settings().storage_path / "images" / str(old.id)
    images.mkdir(parents=True)
    (images / "scene.png").write_bytes(b"x")

    result = drive_backup.clear_local_videos(db, channel.id)
    assert result["rejected_cleared"] == 1
    from pathlib import Path

    assert not Path(old.video_path).exists() and not images.exists()
    assert Path(recent.video_path).exists()


def test_nightly_run_skips_channels_without_drive(db, monkeypatch):
    channel = current_channel(db)
    episode = _episode(db, channel, "public", days_ago=10)
    monkeypatch.setattr(drive_backup, "_drive_service", lambda *_a: (_ for _ in ()).throw(AssertionError("no drive")))
    result = drive_backup.backup_and_clear_all(db)
    assert result["uploaded"] == 0 and result["cleared"] == 0
    from pathlib import Path

    assert Path(episode.video_path).exists()


def test_status_and_oauth_state(client, db):
    from tests.conftest import login
    from app.core.security import issue_token
    from app.modules.publishing.oauth import read_any_oauth_state

    headers = login(client)
    status = client.get("/api/drive/status", headers=headers).json()
    assert status["connected"] is False and status["keep_days"] == 1
    token = issue_token("gd:abc", get_settings().auth_secret, ttl_seconds=60)
    assert read_any_oauth_state(token) == ("gd", "abc")
