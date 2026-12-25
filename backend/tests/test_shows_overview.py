"""The Shows page: one summary per show, archiving, and removed categories that stay removed."""

from sqlalchemy import func, select

from app.models import Category, TopicIdea
from app.modules.channels.service import current_channel
from app.modules.content_library.backfill import ensure_content_library
from tests.test_autopilot import _auth, _video
from tests.test_episode_chain import _show


def test_each_show_counts_its_own_work_and_the_rest_is_other(client, db, tmp_path):
    channel, script, episode = _video(db, tmp_path, state="qc_passed")
    headers = _auth(client)
    [other] = client.get("/api/shows", headers=headers).json()["shows"]
    assert other["id"] == "other" and other["counts"]["videos"] == 1 and other["counts"]["waiting"] == 1
    assert [e["id"] for e in client.get("/api/episodes?no_show=true", headers=headers).json()] == [str(episode.id)]

    series = _show(db, db.get(TopicIdea, script.topic_id))
    db.add(TopicIdea(channel_id=channel.id, cluster_key="fresh", title="New idea", angle="a", series="x",
                     status="new", source_urls=[], series_id=series.id))
    db.add(TopicIdea(channel_id=channel.id, cluster_key="loose", title="Loose idea", angle="a", series="x",
                     status="new", source_urls=[]))
    db.commit()
    [show] = client.get("/api/shows", headers=headers).json()["shows"]
    assert show["name"] == series.name and show["counts"]["ideas"] == 1
    assert show["counts"]["videos"] == 1 and show["counts"]["published"] == 0
    assert client.get("/api/episodes?no_show=true", headers=headers).json() == []
    loose = client.get("/api/episodes-board?no_show=true", headers=headers).json()["columns"][0]
    assert [card["title"] for card in loose["cards"]] == ["Loose idea"]


def test_a_show_can_be_archived_and_brought_back(client, db, tmp_path):
    _, script, _ = _video(db, tmp_path)
    series = _show(db, db.get(TopicIdea, script.topic_id))
    headers = _auth(client)
    for status in ("archived", "active"):
        assert client.patch(f"/api/series/{series.id}", headers=headers, json={"status": status}).json()["status"] == status
        [show] = client.get("/api/shows", headers=headers).json()["shows"]
        assert show["status"] == status and show["counts"]["videos"] == 1


def test_removed_categories_do_not_come_back_at_the_next_start(db):
    channel = current_channel(db)
    ensure_content_library(db, channel)
    count = select(func.count()).select_from(Category).where(Category.channel_id == channel.id)
    before = db.scalar(count)
    db.delete(db.scalars(select(Category).where(Category.channel_id == channel.id, Category.slug.like("%/%/%/%"))).first())
    db.commit()
    assert ensure_content_library(db, channel)["categories_added"] == 0
    assert db.scalar(count) == before - 1
