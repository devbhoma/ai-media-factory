"""The repeated-story check on this Mac's own text model."""

import json

from app.models import Story, TopicIdea
from app.modules.new_video.service import story_guidance
from app.modules.stories import meaning
from app.integrations.llm import LLMError
from tests.test_new_video_suggest import show
from tests.test_series import FakeLLM, no_search
from app.modules.series import service as shows


class Judge(FakeLLM):
    provider = "ollama"

    def complete(self, system, user, **_options):
        return super().complete(system, user)

    def close(self):
        pass


def check(*rows):
    return json.dumps({"checks": [{"new": n, "main_event": "x", "closest": c, "same_story": same} for n, c, same in rows]})


def seed(db):
    channel, series = show(db)
    topic = TopicIdea(channel_id=channel.id, series_id=series.id, cluster_key="j", title="जामवंत और हनुमान", angle="idea text",
                      status="scripted", source_urls=[])
    db.add(topic)
    db.flush()
    db.add(Story(channel_id=channel.id, topic_id=topic.id, title="s", summary="जामवंत शक्ति याद दिलाते हैं", status="approved"))
    db.commit()
    return channel, series, topic


def test_a_retold_idea_is_dropped_and_a_new_one_kept(db, monkeypatch):
    channel, series, topic = seed(db)
    judge = Judge(check((1, 1, True), (2, 1, False)))
    monkeypatch.setattr(meaning, "local_judge", lambda: judge)
    ideas = json.dumps([{"title": "अपार बल की याद", "angle": "एक कथा"}, {"title": "अंगद का पैर", "angle": "कोई हिला नहीं पाता"}], ensure_ascii=False)
    made = shows.generate_topics(db, channel, series.id, 2, llm=FakeLLM(ideas), suggest=no_search)
    assert [t.title for t in made["created"]] == ["अंगद का पैर"]
    assert "जामवंत और हनुमान" in made["rejected"][0]["reason"]
    assert "शक्ति याद दिलाते" in judge.prompts[0][1]  # compared with the written story, not only the idea


def test_odd_answers_never_drop_an_idea():
    new, known = [{"title": "a", "text": ""}], [{"title": "k", "text": ""}]
    for rows in ([(1, 9, True)], [(5, 1, True)], [(1, 0, True)], [("x", 1, True)], [(1, 1, "maybe")]):
        assert meaning.same_stories(Judge(check(*rows)), new, known) == {}
    assert meaning.same_stories(Judge('{"checks": null}'), new, known) == {}
    assert meaning.same_stories(None, new, []) == {}


def test_a_stopped_model_keeps_the_ideas(db, monkeypatch):
    channel, series, topic = seed(db)

    class Down(Judge):
        def complete(self, *_a, **_k):
            raise LLMError("not running", provider="ollama")

    for judge in (Down(), Judge("no json")):
        monkeypatch.setattr(meaning, "local_judge", lambda judge=judge: judge)
        assert len(meaning.screen_topics(db, channel.id, [{"title": "a", "angle": "b"}], None, series_id=series.id)) == 1


def test_stories_are_checked_unless_the_owner_chose_the_story(db, monkeypatch):
    channel, series, topic = seed(db)
    briefs = [{"title": "नया", "summary": "वही कथा"}]
    monkeypatch.setattr(meaning, "local_judge", lambda: Judge(check((1, 1, True))))
    assert meaning.screen_briefs(db, channel.id, topic.id, briefs, None, series_id=series.id) == ([], 1)
    assert meaning.screen_briefs(db, channel.id, topic.id, briefs, None, series_id=series.id, owner_chose=True) == (briefs, 0)
    assert meaning.OWNER_CHOSE in story_guidance("t", "what happens", "")


def test_no_local_model_means_no_local_check():
    assert meaning.local_judge() is None
