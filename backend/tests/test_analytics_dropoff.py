"""Where viewers leave, from YouTube's retention curves, and how it reaches the writer."""

from sqlalchemy import select

from app.models import Episode, VideoAnalytics
from app.modules.analytics import dropoff
from app.modules.analytics.insights import build_insights, performance_notes
from app.modules.content_planning.service import add_topic
from tests.test_phase2_intelligence import _library, _publish


def _cliff(at_fraction: float, start: float = 1.1, after: float = 0.4) -> list[dict]:
    """100 points: replays above 1.0 at the start, a cliff at `at_fraction`, then a slow fade."""
    points = []
    for i in range(1, 101):
        x = i / 100
        y = start if x < at_fraction else after - 0.2 * (x - at_fraction)
        points.append({"elapsed": x, "ratio": y})
    return points


def test_video_drop_finds_the_cliff_in_seconds():
    curve = dropoff._curve({"retention": _cliff(0.15)})
    drop = dropoff.video_drop(curve, 40.0)  # cliff at 6 s
    assert 5.0 <= drop["drop_s"] <= 7.0
    assert drop["kept_3s"] == 1.0 and drop["kept_8s"] < 0.4
    assert dropoff.video_drop(curve[:5], 40.0) is None
    assert dropoff.video_drop(curve, 4.0) is None


def test_channel_drop_off_feeds_insights_notes_and_writer(db):
    channel, _index = _library(db)
    topic = add_topic(db, title="Jungle Pencil Mix-Up", accept=True)
    _publish(db, channel, topic, 1000, 2)
    assert dropoff.channel_drop_off(db, channel.id) is None  # no curves yet
    _publish(db, channel, topic, 1200, 2)
    for snap in db.scalars(select(VideoAnalytics).where(VideoAnalytics.channel_id == channel.id)).all():
        snap.metrics = {**snap.metrics, "retention": _cliff(0.14)}
    db.commit()
    drop = dropoff.channel_drop_off(db, channel.id)
    assert drop["videos"] == 4 and 4.5 <= drop["drop_s"] <= 7.0  # 40 s videos, cliff at 5.6 s
    assert 3 <= drop["target_first_scene_s"] <= 6
    rule = dropoff.opening_rule(drop)
    assert f"at most {drop['target_first_scene_s']} seconds" in rule and dropoff.opening_rule(None) == ""

    report = build_insights(db, channel)
    first = report["insights"][0]
    assert first["kind"] == "drop_off" and first["basis"] == "actual" and first["evidence"]["videos"] == 4
    notes = performance_notes(db, channel)
    assert notes[0].startswith("Most viewers leave at about") and "Keep the first scene" in notes[0]


def test_writer_gets_the_opening_rule(db, monkeypatch):
    from app.modules.script_generation import service as script_service

    channel, _index = _library(db)
    monkeypatch.setattr("app.modules.analytics.dropoff.channel_drop_off",
                        lambda _db, _cid: {"drop_s": 5.5, "target_first_scene_s": 4})
    assert "at most 4 seconds" in script_service._opening_rule(db, channel.id)

    def broken(_db, _cid):
        raise RuntimeError("analytics down")

    monkeypatch.setattr("app.modules.analytics.dropoff.channel_drop_off", broken)
    assert script_service._opening_rule(db, channel.id) == ""
