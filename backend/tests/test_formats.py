"""Phase C: the format registry and the performance-aware "auto" format chooser."""

from app.models import PerformanceRollup
from app.modules.channels.service import current_channel
from app.modules.video_types import RENDERABLE_VIDEO_TYPES, resolve_scene_engine, resolve_video_type
from app.modules.video_types.chooser import choose_video_type
from app.modules.video_types.registry import REGISTRY


def test_registry_covers_every_renderable_type_and_keeps_engine_mapping():
    assert set(REGISTRY) == set(RENDERABLE_VIDEO_TYPES)
    assert resolve_scene_engine("hybrid", None, "punch_in") == "image_to_video"
    assert resolve_scene_engine("hybrid", None, "image") == "2d_puppet"
    assert resolve_scene_engine("cartoon", None, "graphic") == "motion_graphic"
    assert resolve_scene_engine("3d_animated", None, "graphic") == "3d_scene"
    assert resolve_scene_engine("2d_animated", "image_ken_burns") == "image_ken_burns"


def test_resolve_video_type_prefers_request_then_series_then_title():
    assert resolve_video_type("motion_graphics", series="mystery") == "motion_graphics"
    assert resolve_video_type("auto", series="mystery") == "image_to_video"
    assert resolve_video_type(None, title="A robot on a distant planet") == "3d_animated"
    assert resolve_video_type(None, series="science_facts") == "hybrid"
    assert resolve_video_type(None, title="Plain title") == "2d_animated"


def _rollup(db, channel, dimension, key, videos, avg_views):
    db.add(PerformanceRollup(channel_id=channel.id, dimension=dimension, key=key, label=key,
                             sample_count=videos, metrics={"avg_views": avg_views}))


def test_chooser_uses_series_fit_without_data(db):
    channel = current_channel(db)
    choice = choose_video_type(db, channel, series="puzzles", seed="s1")
    assert choice == {"video_type": "motion_graphics", "basis": "series_fit",
                      "reason": "Motion graphics suits this series (no format results yet)"}


def test_chooser_exploits_the_best_proven_format(db):
    channel = current_channel(db)
    channel.automation = {"explore_ratio": 0.0}
    _rollup(db, channel, "channel", "all", 10, 1000)
    _rollup(db, channel, "video_type", "image_based", 5, 2500)
    _rollup(db, channel, "video_type", "cartoon", 5, 600)
    _rollup(db, channel, "video_type", "3d_animated", 1, 99999)  # too few videos to trust
    db.commit()
    choice = choose_video_type(db, channel, series="ai_comedy", seed="s2")
    assert choice["video_type"] == "image_based" and choice["basis"] == "performance"
    assert "2.50x" in choice["reason"]


def test_chooser_explores_when_told_to(db):
    channel = current_channel(db)
    channel.automation = {"explore_ratio": 1.0}
    _rollup(db, channel, "channel", "all", 10, 1000)
    _rollup(db, channel, "video_type", "image_based", 5, 2500)
    db.commit()
    choice = choose_video_type(db, channel, series="puzzles", seed="s3")
    assert choice["basis"] == "explore" and choice["video_type"] == "motion_graphics"
