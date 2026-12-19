"""Weekly growth report: daily snapshots, week-over-week change, plan progress and milestones."""

from datetime import date, datetime, timedelta, timezone

from app.models import ChannelStatsDaily, Series, TopicIdea, VideoAnalytics
from app.modules.analytics.growth import growth_report, snapshot_channel
from app.modules.channels.service import current_channel
from tests.test_autopilot import _auth, _video

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)  # 17:30 IST


class Stats:
    def __init__(self, subscribers, views, videos=40):
        self.totals = {"subscribers": subscribers, "views": views, "videos": videos}

    def channel_totals(self):
        return self.totals


def _snap(db, channel, day, subscribers, views):
    db.add(ChannelStatsDaily(channel_id=channel.id, day=day, subscribers=subscribers, views=views, videos=30,
                             captured_at=NOW))
    db.commit()


def test_snapshot_is_one_row_per_day(db):
    channel = current_channel(db)
    snapshot_channel(db, channel, Stats(10, 1000), now=NOW)
    row = snapshot_channel(db, channel, Stats(12, 1500), now=NOW + timedelta(hours=1))
    rows = db.query(ChannelStatsDaily).filter_by(channel_id=channel.id).all()
    assert len(rows) == 1 and row.subscribers == 12 and row.views == 1500 and row.day == date(2026, 12, 26)


def test_week_change_plan_progress_and_milestones(db, tmp_path):
    channel = current_channel(db)
    show = Series(channel_id=channel.id, name="बंटी का घर")
    db.add(show)
    db.commit()
    channel.automation = {"plan_start": "2026-12-19", "plan_series_id": str(show.id), "plan_episode_target": 30,
                          "plan_subscriber_target": 300, "plan_hit_views": 10000}
    db.commit()
    _snap(db, channel, date(2026, 12, 12), 2, 5_000)
    _snap(db, channel, date(2026, 12, 19), 10, 14_000)
    _snap(db, channel, date(2026, 12, 26), 40, 26_000)

    def published(key, *, days_ago, views, series=True):
        _, _, episode = _video(db, tmp_path, state="public", key=key)
        topic = db.get(TopicIdea, episode.topic_id)
        topic.series_id = show.id if series else None
        episode.youtube_video_id = f"yt-{key}"
        episode.published_at = NOW - timedelta(days=days_ago)
        db.add(VideoAnalytics(episode_id=episode.id, channel_id=channel.id, youtube_video_id=episode.youtube_video_id,
                              window="live", start_date=episode.published_at.date(), end_date=NOW.date(),
                              metrics={"views": views, "likes": 3}))
        db.commit()
        return episode

    published("a", days_ago=2, views=4000)
    published("b", days_ago=5, views=900)
    published("c", days_ago=3, views=12, series=False)
    published("old", days_ago=20, views=1300, series=False)

    report = growth_report(db, channel, now=NOW)
    assert report["totals"]["subscribers"] == 40
    assert report["week"] == {"since": "2026-12-19", "full_period": True, "subscribers": 30, "views": 12_000}
    assert report["previous_week"] == {"subscribers": 8, "views": 9_000}
    assert report["subscribers_per_1000_views"] == 2.5
    assert [row["views"] for row in report["week_videos"]] == [4000, 900, 12]
    assert report["by_series"][0]["series"] == "बंटी का घर" and report["by_series"][0]["average_views"] == 2450
    plan = report["plan"]
    assert plan["day"] == 8 and plan["episodes"]["done"] == 2 and plan["best_video_views"]["now"] == 4000
    assert report["milestones"][0]["subscribers"] == 500 and report["milestones"][0]["views_90d_since"] == "2026-12-12"


def test_growth_endpoint_without_snapshots(client, db):
    headers = _auth(client)
    response = client.get("/api/growth", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["totals"] is None and body["week"] is None and body["plan"] is None
