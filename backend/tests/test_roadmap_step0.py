"""Roadmap v2, step 0: backups, cleanup dry run, test-set sheets, encoder choice."""

import gzip
import subprocess
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models import Episode, Script, Story, TopicIdea
from app.modules.channels.service import current_channel
from app.modules.ops import backup as backup_mod
from app.modules.ops.cleanup import apply_report, build_report
from app.modules.ops.evaluation import compare_runs, contact_sheet, eval_root
from app.modules.script_generation.fallback import build_template_script
from app.modules.video_rendering import encoder


def _make(db, root, key, *, state="draft", youtube_id=None, with_story=False):
    channel = current_channel(db)
    topic = TopicIdea(channel_id=channel.id, cluster_key=key, title=f"Topic {key}", angle="a", series="science_facts",
                      status="scripted", source_urls=[])
    db.add(topic)
    db.flush()
    story = None
    if with_story:
        story = Story(channel_id=channel.id, topic_id=topic.id, title=f"Story {key}")
        db.add(story)
        db.flush()
    payload = build_template_script(topic.title, "science_facts", "a", "General")
    script = Script(channel_id=channel.id, topic_id=topic.id, status="approved", title=payload["title"],
                    narration=payload["narration"], payload=payload, story_id=story.id if story else None)
    db.add(script)
    db.flush()
    video = root / "rendered" / f"{key}.mp4"
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"x" * 2048)
    images = root / "images"
    episode = Episode(channel_id=channel.id, script_id=script.id, topic_id=topic.id, state=state, format="short",
                      video_path=str(video), youtube_video_id=youtube_id)
    db.add(episode)
    db.flush()
    (images / str(episode.id)).mkdir(parents=True, exist_ok=True)
    (images / str(episode.id) / "scene-0.png").write_bytes(b"png")
    db.commit()
    return topic, script, episode, story


def test_cleanup_dry_run_keeps_published_and_pending(db, tmp_path):
    channel = current_channel(db)
    root = tmp_path
    pub = _make(db, root, "pub", state="public", youtube_id="abc123", with_story=True)
    pending = _make(db, root, "pending", state="approved_for_upload")
    draft = _make(db, root, "draft", state="qc_failed", with_story=True)
    loose = TopicIdea(channel_id=channel.id, cluster_key="loose", title="Loose idea", angle="a",
                      series="science_facts", status="new", source_urls=[])
    db.add(loose)
    # A second story under the published topic that never became the video: removed.
    extra = Story(channel_id=channel.id, topic_id=pub[0].id, title="Unused story")
    db.add(extra)
    orphan = root / "thumbnails" / "old.jpg"
    orphan.parent.mkdir(parents=True, exist_ok=True)
    orphan.write_bytes(b"jpg")
    db.commit()

    report = build_report(db, channel.id, root=root)
    data = report.as_dict()
    assert [e["youtube_video_id"] for e in data["keep"]["published_episodes"]] == ["abc123"]
    assert data["pending_review"] == [{"id": str(pending[2].id), "state": "approved_for_upload", "kept": True}]
    assert data["remove_ids"]["episodes"] == [str(draft[2].id)]
    assert set(data["remove_ids"]["topics"]) == {str(draft[0].id), str(loose.id)}
    assert set(data["remove_ids"]["stories"]) == {str(draft[3].id), str(extra.id)}
    assert str(orphan) in data["file_list"]
    assert str(pub[2].video_path) not in data["file_list"]
    # The dry run wrote nothing.
    assert db.get(Episode, draft[2].id) is not None and orphan.is_file()

    with pytest.raises(ValueError):
        apply_report(db, channel.id, "wrong", root=root)
    result = apply_report(db, channel.id, report.code, root=root)
    assert result["removed"]["episodes"] == 1
    db.expire_all()
    assert db.get(Episode, draft[2].id) is None
    assert db.get(TopicIdea, loose.id) is None
    assert db.get(Story, extra.id) is None
    assert db.get(Episode, pub[2].id) is not None and db.get(Story, pub[3].id) is not None
    assert db.get(Episode, pending[2].id) is not None
    assert not orphan.exists() and not (root / "rendered" / "draft.mp4").exists()
    assert (root / "rendered" / "pub.mp4").exists() and (root / "images" / str(pub[2].id)).exists()


def test_cleanup_include_pending_and_stale_code(db, tmp_path):
    channel = current_channel(db)
    pending = _make(db, tmp_path, "pending", state="approved_for_upload")
    code = build_report(db, channel.id, root=tmp_path).code
    report = build_report(db, channel.id, include_pending=True, root=tmp_path)
    assert report.remove["episodes"] == [str(pending[2].id)]
    # A code from a different report (different contents) is refused.
    with pytest.raises(ValueError):
        apply_report(db, channel.id, code, include_pending=True, root=tmp_path)


def test_cleanup_keeps_a_series_backlog(db, tmp_path):
    from app.models import Series

    channel = current_channel(db)
    show = Series(channel_id=channel.id, name="Show")
    db.add(show)
    db.flush()
    backlog = TopicIdea(channel_id=channel.id, cluster_key="backlog", title="Next episode", angle="a",
                        series="family", status="accepted", source_urls=[], series_id=show.id)
    db.add(backlog)
    db.flush()
    approved = Story(channel_id=channel.id, topic_id=backlog.id, title="Approved", status="approved")
    spare = Story(channel_id=channel.id, topic_id=backlog.id, title="Spare draft", status="draft")
    db.add_all([approved, spare])
    db.commit()
    failed = _make(db, tmp_path, "failed", state="qc_failed")

    plain = build_report(db, channel.id, root=tmp_path)
    assert str(backlog.id) in plain.remove["topics"]
    report = build_report(db, channel.id, root=tmp_path, keep_series=(show.id,))
    assert str(backlog.id) not in report.remove["topics"] and str(failed[0].id) in report.remove["topics"]
    assert str(approved.id) not in report.remove["stories"] and str(spare.id) in report.remove["stories"]
    apply_report(db, channel.id, report.code, root=tmp_path, keep_series=(show.id,))
    assert db.get(TopicIdea, backlog.id) is not None and db.get(Story, approved.id) is not None
    assert db.get(Story, spare.id) is None


def test_cleanup_never_lists_another_channels_files(db, tmp_path):
    import uuid

    pub = _make(db, tmp_path, "pub", state="public", youtube_id="abc123")
    draft = _make(db, tmp_path, "draft", state="qc_failed")
    (tmp_path / "storyboards" / str(draft[1].id)).mkdir(parents=True)
    # An empty channel's report shares the media folders: none of these files are its orphans.
    report = build_report(db, uuid.uuid4(), include_pending=True, root=tmp_path)
    assert report.files == []
    assert (tmp_path / "rendered" / "pub.mp4").exists() and pub[2].video_path


def test_backup_writes_gzip_and_keeps_newest(monkeypatch, tmp_path):
    settings = get_settings()
    monkeypatch.setattr(settings, "database_url", "postgresql+psycopg://media:secret@localhost:5533/media_factory")
    monkeypatch.setattr(settings, "storage_root", str(tmp_path))
    monkeypatch.setattr(settings, "backup_keep", 2)
    monkeypatch.setattr(settings, "pg_dump_bin", "/usr/bin/pg_dump")
    seen = {}

    def runner(command, **kwargs):
        seen["command"], seen["env"] = command, kwargs["env"]
        return SimpleNamespace(returncode=0, stdout=b"-- dump\n", stderr=b"")

    from datetime import datetime, timezone

    for hour in (1, 2, 3):
        backup_mod.backup_database(runner=runner, now=datetime(2026, 12, 14, hour, tzinfo=timezone.utc))
    files = sorted((tmp_path / "backups").glob("*.sql.gz"))
    assert [f.name for f in files] == ["media_factory_20261214_020000.sql.gz", "media_factory_20261214_030000.sql.gz"]
    assert gzip.decompress(files[-1].read_bytes()) == b"-- dump\n"
    assert seen["command"][:5] == ["/usr/bin/pg_dump", "-h", "localhost", "-p", "5533"]
    assert seen["env"]["PGPASSWORD"] == "secret"
    assert oct((tmp_path / "backups").stat().st_mode)[-3:] == "700"


def test_backup_failure_and_sqlite_skip(monkeypatch, tmp_path):
    assert backup_mod.backup_database()["skipped"]
    settings = get_settings()
    monkeypatch.setattr(settings, "database_url", "postgresql+psycopg://u:p@h:1/d")
    monkeypatch.setattr(settings, "storage_root", str(tmp_path))
    monkeypatch.setattr(settings, "pg_dump_bin", "pg_dump")
    with pytest.raises(RuntimeError, match="pg_dump failed"):
        backup_mod.backup_database(runner=lambda *a, **k: SimpleNamespace(returncode=1, stdout=b"", stderr=b"denied"))
    assert not list((tmp_path / "backups").glob("*.gz"))


def test_encoder_choice(monkeypatch):
    settings = get_settings()
    encoder._has_encoder.cache_clear()
    import shutil

    monkeypatch.setattr(shutil, "which", lambda name: f"/opt/{name}")
    monkeypatch.setattr(settings, "video_encoder", "auto")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(
        stdout=" V....D h264_videotoolbox    VideoToolbox H.264 Encoder\n V....D libx264  x264\n"))
    assert encoder.h264_args("ffmpeg-a")[:2] == ["-c:v", "h264_videotoolbox"]
    monkeypatch.setattr(settings, "video_encoder", "libx264")
    assert encoder.h264_args("ffmpeg-a", "fast", 23) == ["-c:v", "libx264", "-preset", "fast", "-crf", "23"]
    monkeypatch.setattr(settings, "video_encoder", "auto")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=" V....D libx264  x264\n"))
    assert encoder.h264_args("ffmpeg-b")[1] == "libx264"
    encoder._has_encoder.cache_clear()


def test_contact_sheet_and_compare(tmp_path):
    from PIL import Image

    pics = []
    for i in range(7):
        path = tmp_path / f"p{i}.jpg"
        Image.new("RGB", (360, 640), (i * 30, 80, 120)).save(path)
        pics.append(path)
    sheet = contact_sheet(pics, tmp_path / "sheet.jpg", labels=[f"s{i}" for i in range(7)])
    with Image.open(sheet) as img:
        assert img.size == (6 * 180, 2 * (320 + 18))
    run = eval_root() / "20261214-0000-test"
    run.mkdir(parents=True, exist_ok=True)
    (run / "ratings.json").write_text('{"a": {"rating": 3}, "b": {"rating": 5}, "c": {"rating": null}}')
    row = next(r for r in compare_runs() if r["run"] == run.name)
    assert row == {"run": run.name, "rated": 2, "of": 3, "average": 4.0}


def test_eval_run_builds_storyboard_sheet(db, tmp_path):
    from app.modules.ops.evaluation import run_eval

    _, script, _, _ = _make(db, tmp_path, "evalone")
    result = run_eval(db, [str(script.id)], label="unit")
    entry = result["scripts"][str(script.id)]
    assert "storyboard_error" not in entry, entry
    assert entry["shots"] > 0
    from pathlib import Path

    assert (Path(result["folder"]) / f"{str(script.id)[:8]}-storyboard.jpg").is_file()
    assert (Path(result["folder"]) / "ratings.json").is_file()
