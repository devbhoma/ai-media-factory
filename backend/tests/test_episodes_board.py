"""Phase 6: the Episodes board groups all work by stage and marks what needs the owner."""

from app.models import Episode, Script, Story, TopicIdea
from app.modules.channels.service import current_channel
from app.modules.episodes.board import build_board
from app.modules.script_generation.fallback import build_template_script
from tests.conftest import login


def _story(db, channel, title, status="draft"):
    topic = TopicIdea(channel_id=channel.id, cluster_key=f"k-{title}", title=f"Topic {title}", angle="a", status="accepted", source_urls=[])
    db.add(topic)
    db.flush()
    story = Story(channel_id=channel.id, topic_id=topic.id, title=title, status=status, hook="h", conflict="c", ending="e",
                  characters=[], quality_flags=[], source="ai", predicted_engagement=70)
    db.add(story)
    db.flush()
    return topic, story


def _script(db, channel, topic, story, status, state=None, video=None):
    payload = build_template_script(topic.title, "what_if", "a", "Kids")
    script = Script(channel_id=channel.id, topic_id=topic.id, story_id=story.id, status=status, title=story.title,
                    narration=payload["narration"], payload=payload, facts_acknowledged=True)
    db.add(script)
    db.flush()
    if state:
        db.add(Episode(channel_id=channel.id, script_id=script.id, topic_id=topic.id, state=state, format="short", youtube_video_id=video))


def test_board_columns_and_needs_you(db):
    channel = current_channel(db)
    db.add(TopicIdea(channel_id=channel.id, cluster_key="idea", title="A fresh idea", status="new", source_urls=[]))
    _story(db, channel, "Review me")
    t2, s2 = _story(db, channel, "Script draft", "approved")
    _script(db, channel, t2, s2, "draft", "draft")
    t3, s3 = _story(db, channel, "Ready video", "approved")
    _script(db, channel, t3, s3, "approved", "qc_passed")
    t4, s4 = _story(db, channel, "Out there", "approved")
    _script(db, channel, t4, s4, "approved", "public", "yt123")
    _story(db, channel, "Rejected", "rejected")
    db.commit()

    board = build_board(db)
    by_key = {column["key"]: column for column in board["columns"]}
    titles = {key: [card["title"] for card in column["cards"]] for key, column in by_key.items()}
    # Topics with an active story are episodes, not ideas; a topic whose only story was rejected needs stories again.
    assert sorted(titles["ideas"]) == ["A fresh idea", "Topic Rejected"]
    assert titles["stories"] == ["Review me"]
    assert titles["scripts"] == ["Script draft"] and titles["videos"] == ["Ready video"] and titles["published"] == ["Out there"]
    assert "Rejected" not in sum(titles.values(), [])
    needs = {card["title"] for column in board["columns"] for card in column["cards"] if card["needs_you"]}
    assert needs == {"A fresh idea", "Review me", "Script draft", "Ready video"} and board["needs_you"] == 4  # accepted topics wait on autopilot
    story_card = by_key["stories"]["cards"][0]
    assert story_card["href"].startswith("/episodes/") and story_card["stage_label"] == "Story to review"


def test_board_route(client):
    headers = login(client)
    response = client.get("/api/episodes-board", headers=headers)
    assert response.status_code == 200 and [c["key"] for c in response.json()["columns"]] == ["ideas", "stories", "scripts", "videos", "published"]
