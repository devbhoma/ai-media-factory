"""The chain endpoint and the show field: any page can say which show a video belongs to and where it is."""

from datetime import timedelta

from app.core.time import utcnow
from app.models import PublishingJob, Series, Story
from app.modules.channels.service import current_channel
from tests.test_autopilot import _auth, _video


def _show(db, topic, name="बंटी का घर"):
    series = Series(channel_id=topic.channel_id, name=name)
    db.add(series)
    db.flush()
    topic.series_id = series.id
    db.commit()
    return series


def test_chain_from_every_id_gives_the_same_pipeline(client, db, tmp_path):
    channel, script, episode = _video(db, tmp_path, state="qc_passed")
    topic_id = script.topic_id
    from app.models import TopicIdea
    topic = db.get(TopicIdea, topic_id)
    series = _show(db, topic)
    story = Story(channel_id=channel.id, topic_id=topic.id, title="A story", status="approved")
    db.add(story)
    db.flush()
    script.story_id = story.id
    db.add(PublishingJob(episode_id=episode.id, channel_id=channel.id, status="uploaded", privacy="scheduled",
                         scheduled_for=utcnow() + timedelta(days=2), youtube_video_id="yt"))
    db.commit()
    headers = _auth(client)

    answers = [client.get(f"/api/chain/{kind}/{item}", headers=headers).json()
               for kind, item in (("topic", topic.id), ("story", story.id), ("script", script.id), ("episode", episode.id))]
    assert all(a["show"] == {"id": str(series.id), "name": series.name} for a in answers)
    assert all(a["ids"] == answers[0]["ids"] for a in answers)
    first = answers[0]
    assert first["episode_no"] == 1 and first["slot"]
    states = {s["key"]: s["state"] for s in first["stages"]}
    # A video that passed checks but is not approved still needs the owner; the job is booked.
    assert states == {"idea": "done", "story": "done", "script": "done", "video": "attention", "publish": "done"}
    assert first["current"] == "video"
    assert first["stages"][3]["href"] == f"/production/{episode.id}"


def test_chain_of_an_idea_with_nothing_made_yet(client, db, tmp_path):
    channel, script, _ = _video(db, tmp_path)
    from app.models import TopicIdea
    fresh = TopicIdea(channel_id=channel.id, cluster_key="fresh", title="New idea", angle="a", series="x",
                      status="new", source_urls=[])
    db.add(fresh)
    db.commit()
    chain = client.get(f"/api/chain/topic/{fresh.id}", headers=_auth(client)).json()
    assert chain["show"] is None and chain["episode_no"] is None
    assert [s["state"] for s in chain["stages"]] == ["attention", "todo", "todo", "todo", "todo"]
    assert client.get("/api/chain/nope/" + str(fresh.id), headers=_auth(client)).status_code == 404


def test_lists_carry_the_show_and_filter_by_it(client, db, tmp_path):
    channel, script, episode = _video(db, tmp_path, key="show-a")
    _, other_script, other_episode = _video(db, tmp_path, key="show-b")
    from app.models import TopicIdea
    series = _show(db, db.get(TopicIdea, script.topic_id))
    headers = _auth(client)

    scripts = client.get("/api/scripts", headers=headers).json()
    assert {s["id"]: (s["show"] or {}).get("name") for s in scripts} == {str(script.id): series.name, str(other_script.id): None}
    only = client.get(f"/api/scripts?series_id={series.id}", headers=headers).json()
    assert [s["id"] for s in only] == [str(script.id)]
    only_videos = client.get(f"/api/episodes?series_id={series.id}", headers=headers).json()
    assert [e["id"] for e in only_videos] == [str(episode.id)] and only_videos[0]["show"]["id"] == str(series.id)
    topics = client.get(f"/api/topics?series_id={series.id}", headers=headers).json()
    assert [t["id"] for t in topics] == [str(script.topic_id)] and topics[0]["show"]["name"] == series.name
    jobs = client.get("/api/publishing/jobs", headers=headers).json()
    assert isinstance(jobs, list)


def test_story_list_has_the_show(client, db, tmp_path):
    channel, script, _ = _video(db, tmp_path, key="story-show")
    from app.models import TopicIdea
    series = _show(db, db.get(TopicIdea, script.topic_id))
    db.add(Story(channel_id=channel.id, topic_id=script.topic_id, title="S", status="approved"))
    db.commit()
    rows = client.get(f"/api/stories?series_id={series.id}", headers=_auth(client)).json()
    assert len(rows) == 1 and rows[0]["show"]["name"] == series.name
    assert client.get(f"/api/stories?series_id={uuid_str()}", headers=_auth(client)).json() == []


def uuid_str():
    import uuid
    return str(uuid.uuid4())


def test_board_can_be_limited_to_one_show(client, db, tmp_path):
    channel, script, _ = _video(db, tmp_path, key="board-a")
    from app.models import TopicIdea
    series = _show(db, db.get(TopicIdea, script.topic_id))
    mine = Story(channel_id=channel.id, topic_id=script.topic_id, title="In the show", status="approved")
    other_topic = TopicIdea(channel_id=channel.id, cluster_key="board-b", title="Other", angle="a", series="x",
                            status="accepted", source_urls=[])
    db.add_all([mine, other_topic])
    db.commit()
    headers = _auth(client)
    every = client.get("/api/episodes-board", headers=headers).json()
    only = client.get(f"/api/episodes-board?series_id={series.id}", headers=headers).json()
    titles = lambda board: {card["title"] for column in board["columns"] for card in column["cards"]}
    assert "In the show" in titles(every) and "Other" in titles(every)
    assert titles(only) == {"In the show"}
