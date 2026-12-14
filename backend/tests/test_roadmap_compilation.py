"""Roadmap v2, step 5: long-form compilations from a series' finished Shorts."""

import pytest

from app.core.errors import AppError
from app.models import Episode, Script, TopicIdea
from app.modules.channels.service import current_channel
from app.modules.compilations import service as comp
from app.modules.script_generation.fallback import build_template_script
from app.modules.series import service as series_service


def _series_with_shorts(db, tmp_path, n=3, state="public"):
    channel = current_channel(db)
    series = series_service.create_series(db, channel, {"name": "Chiku asks", "pillar": "why_questions", "premise": "p",
                                                        "language": "en"})
    for i in range(n):
        topic = TopicIdea(channel_id=channel.id, series_id=series.id, cluster_key=f"c{i}", title=f"Why {i}?", angle="a",
                          series="x", status="scripted", source_urls=[])
        db.add(topic)
        db.flush()
        payload = build_template_script(f"Why {i}?", "science_facts", "a", "General")
        script = Script(channel_id=channel.id, topic_id=topic.id, status="approved", title=f"Episode {i}",
                        narration="n", payload=payload)
        db.add(script)
        db.flush()
        video = tmp_path / f"v{i}.mp4"
        video.write_bytes(b"x")
        db.add(Episode(channel_id=channel.id, script_id=script.id, topic_id=topic.id, state=state, format="short",
                       video_path=str(video), duration_seconds=40))
    db.commit()
    return channel, series


def test_chapters_and_titles():
    assert comp.chapter_stamp(0) == "0:00" and comp.chapter_stamp(3725) == "1:02:05"
    assert comp.chapters(["A", "B", "C"], [40.0, 35.5, 50]) == "0:00 A\n0:42 B\n1:19 C"


def test_start_compilation_creates_long_episode(db, tmp_path):
    channel, series = _series_with_shorts(db, tmp_path)
    found = comp.candidates(db, channel, series.id)
    assert [c["title"] for c in found] == ["Episode 0", "Episode 1", "Episode 2"]
    episode = comp.start_compilation(db, channel, series.id)
    assert episode.format == "long" and episode.state == "rendering" and episode.video_type == "compilation"
    script = db.get(Script, episode.script_id)
    assert script.title == "Chiku asks | 3 stories in one" and script.payload["compilation"]["titles"][0] == "Episode 0"
    assert db.get(TopicIdea, episode.topic_id).status == "compilation"
    # The compilation itself is not a candidate for the next one, and the normal render refuses it.
    assert len(comp.candidates(db, channel, series.id)) == 3
    from app.modules.video_rendering.service import begin_render

    with pytest.raises(AppError, match="compilation"):
        begin_render(db, script.id)


def test_start_compilation_needs_enough_shorts(db, tmp_path):
    channel, series = _series_with_shorts(db, tmp_path, n=2)
    with pytest.raises(AppError, match="at least 3"):
        comp.start_compilation(db, channel, series.id)


def test_commands_widen_and_cards(tmp_path):
    wide = comp.widen_command("ffmpeg", tmp_path / "a.mp4", tmp_path / "b.mp4")
    graph = wide[wide.index("-filter_complex") + 1]
    assert "boxblur" in graph and "overlay=(W-w)/2:0" in graph and "scale=-2:1080" in graph
    card = comp.card_command("ffmpeg", tmp_path / "c.png", tmp_path / "c.mp4")
    assert "anullsrc=channel_layout=stereo:sample_rate=48000" in card and str(comp.CARD_SECONDS) in card
    out = comp.title_card("चीकू और चाँद", 2, tmp_path / "card.png")
    from PIL import Image

    with Image.open(out) as img:
        assert img.size == (1920, 1080)


def test_compilation_api(client, db, tmp_path):
    from tests.conftest import login

    headers = login(client)
    channel, series = _series_with_shorts(db, tmp_path)
    listing = client.get(f"/api/series/{series.id}/compilation", headers=headers).json()
    assert len(listing["episodes"]) == 3 and listing["min_episodes"] == 3
