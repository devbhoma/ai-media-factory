"""Phase 1: view data is collected without Celery beat, with live counters on day one."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.core.db import get_session
from app.core.time import utcnow
from app.models import APIUsage, Episode, ScheduledJobRun, Script, TopicIdea, VideoAnalytics
from app.modules.analytics.service import collect_channel_analytics
from app.modules.channels.service import current_channel
from app.modules.script_generation.fallback import build_template_script
from app.workers import inline_scheduler
from app.workers.celery_app import celery_app
from tests.conftest import login

IST = ZoneInfo("Asia/Kolkata")


def _published(db, video_id: str, age: timedelta) -> Episode:
    channel = current_channel(db)
    topic = TopicIdea(channel_id=channel.id, cluster_key=f"k-{video_id}", title=f"Topic {video_id}",
                      angle="angle", series="what_if", status="scripted", source_urls=[])
    db.add(topic)
    db.flush()
    payload = build_template_script(topic.title, "what_if", "angle", "General")
    script = Script(channel_id=channel.id, topic_id=topic.id, status="approved", title=payload["title"],
                    narration=payload["narration"], payload=payload, facts_acknowledged=True)
    db.add(script)
    db.flush()
    episode = Episode(channel_id=channel.id, script_id=script.id, topic_id=topic.id, state="public", format="short",
                      youtube_video_id=video_id, published_at=utcnow() - age)
    db.add(episode)
    db.commit()
    return episode


class FakeStats:
    def __init__(self, counters):
        self.counters = counters
        self.calls = []

    def statistics(self, ids):
        self.calls.append(list(ids))
        return {vid: data for vid, data in self.counters.items() if vid in ids}, 1


class FakeAnalytics:
    def fetch(self, video_id, start, end):
        return {"views": 10, "averageViewPercentage": 61.0}


def test_live_counters_on_publish_day_and_refreshed_in_place(db):
    fresh = _published(db, "fresh1", timedelta(hours=3))  # far too new for any settled window
    stats = FakeStats({"fresh1": {"views": 42, "likes": 3, "comments": 1, "privacy": "public"}})
    result = collect_channel_analytics(db, client=FakeAnalytics(), stats_client=stats, now=utcnow())
    assert result["live_updated"] == 1 and result["snapshots_added"] == 0
    row = db.scalars(select(VideoAnalytics).where(VideoAnalytics.episode_id == fresh.id)).one()
    assert row.window == "live" and row.metrics["views"] == 42

    stats.counters["fresh1"] = {"views": 99, "likes": 5, "comments": 2, "privacy": "public"}
    collect_channel_analytics(db, client=FakeAnalytics(), stats_client=stats, now=utcnow())
    rows = db.scalars(select(VideoAnalytics).where(VideoAnalytics.episode_id == fresh.id)).all()
    assert len(rows) == 1 and rows[0].metrics["views"] == 99
    usage = db.scalars(select(APIUsage).where(APIUsage.operation == "videos.list")).all()
    assert sum(item.units for item in usage) == 2


def test_missing_video_keeps_last_counters_and_is_marked(db):
    episode = _published(db, "gone1", timedelta(hours=5))
    stats = FakeStats({"gone1": {"views": 7, "likes": 0, "comments": 0, "privacy": "public"}})
    collect_channel_analytics(db, client=FakeAnalytics(), stats_client=stats, now=utcnow())
    stats.counters = {}
    collect_channel_analytics(db, client=FakeAnalytics(), stats_client=stats, now=utcnow())
    row = db.scalars(select(VideoAnalytics).where(VideoAnalytics.episode_id == episode.id)).one()
    assert row.metrics["views"] == 7 and row.metrics["privacy"] == "unavailable"


def test_live_failure_does_not_block_settled_windows(db):
    _published(db, "old1", timedelta(days=10))

    class Broken:
        def statistics(self, ids):
            raise RuntimeError("network down")

    result = collect_channel_analytics(db, client=FakeAnalytics(), stats_client=Broken(), now=utcnow())
    assert result["snapshots_added"] == 3 and result["failed"] == 1


def test_settled_window_beats_live_in_recommendations():
    from app.modules.analytics.recommendations import Performance, build_recommendations

    live = Performance("e1", "Robot gravity", "what_if", "short", "Hook live", None, 900, None, "live")
    settled = Performance("e1", "Robot gravity", "what_if", "short", "Hook", None, 500, 70.0, "24h")
    recs = build_recommendations([live, settled], min_videos=1)
    seed = next(item for item in recs if item["kind"] == "topic_seed")
    assert seed["payload"]["videos"] == 1
    hook = next(item for item in recs if item["kind"] == "hook")
    assert hook["payload"]["hooks"] == ["Hook"]


# ---- in-process scheduler -------------------------------------------------------------------


def _entries():
    return inline_scheduler.build_entries(celery_app.conf.beat_schedule, celery_app)


def test_scheduler_reads_the_beat_table_without_heartbeats():
    entries = _entries()
    assert "evening-analytics" in entries and "content-automation" in entries and "sweep-stuck-work" in entries
    assert "heartbeat-default" not in entries and "heartbeat-media" not in entries


def test_evening_analytics_runs_at_20_ist_once(db, monkeypatch):
    schedule, _task = _entries()["evening-analytics"]
    tz = IST
    first_seen = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)  # 15:30 IST
    monkeypatch.setattr(inline_scheduler, "_clock", lambda: first_seen)
    assert inline_scheduler.claim(db, "evening-analytics", schedule, tz) is False  # first sight only records
    before = datetime(2026, 12, 13, 14, 20, tzinfo=timezone.utc)  # 19:50 IST
    monkeypatch.setattr(inline_scheduler, "_clock", lambda: before)
    assert inline_scheduler.claim(db, "evening-analytics", schedule, tz) is False
    after = datetime(2026, 12, 13, 14, 31, tzinfo=timezone.utc)  # 20:01 IST
    monkeypatch.setattr(inline_scheduler, "_clock", lambda: after)
    assert inline_scheduler.claim(db, "evening-analytics", schedule, tz) is True
    # A second process (or a reload) at the same moment must not run it again.
    other = get_session()
    try:
        assert inline_scheduler.claim(other, "evening-analytics", schedule, tz) is False
    finally:
        other.close()
    inline_scheduler.finish(db, "evening-analytics")
    later = datetime(2026, 12, 13, 15, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(inline_scheduler, "_clock", lambda: later)
    assert inline_scheduler.claim(db, "evening-analytics", schedule, tz) is False
    next_day = datetime(2026, 12, 14, 14, 31, tzinfo=timezone.utc)
    monkeypatch.setattr(inline_scheduler, "_clock", lambda: next_day)
    assert inline_scheduler.claim(db, "evening-analytics", schedule, tz) is True


def test_stale_running_job_is_retried(db, monkeypatch):
    schedule, _task = _entries()["sweep-stuck-work"]
    start = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
    db.add(ScheduledJobRun(name="sweep-stuck-work", last_run_at=start, started_at=start, status="running", error=""))
    db.commit()
    monkeypatch.setattr(inline_scheduler, "_clock", lambda: start + timedelta(minutes=30))
    assert inline_scheduler.claim(db, "sweep-stuck-work", schedule, IST) is False
    monkeypatch.setattr(inline_scheduler, "_clock", lambda: start + timedelta(hours=4))
    assert inline_scheduler.claim(db, "sweep-stuck-work", schedule, IST) is True


def test_failed_job_is_recorded_and_schedule_continues(db, monkeypatch):
    entries = {name: value for name, value in _entries().items() if name in {"sweep-stuck-work", "storage-cleanup"}}
    start = datetime(2026, 12, 13, 21, 0, tzinfo=timezone.utc)  # 02:30 IST
    for name in entries:
        db.add(ScheduledJobRun(name=name, last_run_at=start, status="ok", error=""))
    db.commit()
    monkeypatch.setattr(inline_scheduler, "_clock", lambda: start + timedelta(hours=1, minutes=1))  # 03:31 IST
    called = []

    def boom():
        called.append("sweep")
        raise RuntimeError("database hiccup")

    tasks = {entries["sweep-stuck-work"][1]: boom, entries["storage-cleanup"][1]: lambda: called.append("clean")}
    ran = inline_scheduler.run_due_jobs(get_session, entries, tasks, IST)
    assert set(ran) == {"sweep-stuck-work", "storage-cleanup"} and set(called) == {"sweep", "clean"}
    db.expire_all()
    failed = db.get(ScheduledJobRun, "sweep-stuck-work")
    assert failed.status == "failed" and "database hiccup" in failed.error
    assert db.get(ScheduledJobRun, "storage-cleanup").status == "ok"


def test_scheduler_only_in_single_process_mode():
    class S:
        run_jobs_inline = True
        inline_scheduler = True
        app_env = "development"

    settings = S()
    assert inline_scheduler.should_run(settings)
    settings.run_jobs_inline = False
    assert not inline_scheduler.should_run(settings)
    settings.run_jobs_inline, settings.inline_scheduler = True, False
    assert not inline_scheduler.should_run(settings)


def test_status_endpoints(client):
    headers = login(client)
    status = client.get("/api/analytics/status", headers=headers)
    assert status.status_code == 200 and status.json()["published_videos"] == 0
    schedule = client.get("/api/admin/schedule", headers=headers).json()
    assert schedule["mode"] in {"api", "off", "celery-beat"}
    assert any(job["name"] == "evening-analytics" for job in schedule["jobs"])


def _http_error(status: int, reason: str, message: str):
    import json

    import httplib2
    from googleapiclient.errors import HttpError

    body = {"error": {"code": status, "message": message, "errors": [{"reason": reason, "domain": "usageLimits", "message": message}]}}
    return HttpError(httplib2.Response({"status": status}), json.dumps(body).encode())


def test_disabled_analytics_api_raises_one_alert_and_stops(db):
    from app.models import SystemAlert

    for index in range(3):
        _published(db, f"old{index}", timedelta(days=10))

    class Disabled:
        calls = 0

        def fetch(self, video_id, start, end):
            Disabled.calls += 1
            raise _http_error(403, "accessNotConfigured", "YouTube Analytics API has not been used in project 1 before or it is disabled.")

    stats = FakeStats({f"old{i}": {"views": i, "likes": 0, "comments": 0, "privacy": "public"} for i in range(3)})
    result = collect_channel_analytics(db, client=Disabled(), stats_client=stats, now=utcnow())
    assert Disabled.calls == 1  # stops at the first, instead of failing every video
    assert result["live_updated"] == 3 and "Analytics API" in result["setup_problem"]
    alert = db.scalars(select(SystemAlert).where(SystemAlert.kind == "analytics_setup")).one()
    assert alert.resolved_at is None and alert.severity == "error"

    collect_channel_analytics(db, client=FakeAnalytics(), stats_client=stats, now=utcnow())
    db.refresh(alert)
    assert alert.resolved_at is not None


def test_quota_and_missing_video_errors_are_not_setup_problems():
    from app.modules.analytics.service import setup_problem

    assert setup_problem(_http_error(403, "quotaExceeded", "The request cannot be completed because you have exceeded your quota.")) is None
    assert setup_problem(_http_error(404, "videoNotFound", "Video not found")) is None
    assert setup_problem(_http_error(403, "insufficientPermissions", "Insufficient Permission")) is not None
