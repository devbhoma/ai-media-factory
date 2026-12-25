"""Roadmap v2, step 2: meaning-based duplicates, story shapes, episode memory (recorded replies, fake vectors)."""

import json

from app.models import Story, TopicIdea
from app.modules.channels.service import current_channel
from app.modules.series import service as series_service
from app.modules.stories import meaning
from app.modules.stories.review import normalize_review
from app.modules.stories.service import generate_for_topic
from tests.test_writing import ScriptedLLM, _brief, _series_topic


def _unit(*values):
    norm = sum(v * v for v in values) ** 0.5
    return [v / norm for v in values]


# Fake meaning space: anything about treasure points one way, the moon another, kites a third.
def fake_embed(texts):
    out = []
    for text in texts:
        low = text.lower()
        if "treasure" in low or "gold" in low or "खज़ाना" in low:
            out.append(_unit(1, 0.05, 0))
        elif "moon" in low or "चाँद" in low:
            out.append(_unit(0, 1, 0.05))
        else:
            out.append(_unit(0.05, 0, 1))
    return out


def test_shapes_normalise_and_overuse():
    assert meaning.normalize_shape({"conflict": "Lost and found", "resolution": "teamwork", "twist": "x"}) == \
        {"conflict": "lost_and_found", "resolution": "teamwork", "twist": "x"}
    assert meaning.normalize_shape({"conflict": "space war", "resolution": "?"}) == {"conflict": "other", "resolution": "other", "twist": ""}
    assert meaning.normalize_shape("nope") is None
    shapes = [{"conflict": "mystery", "resolution": "cleverness"}, {"conflict": "rescue", "resolution": "teamwork"},
              {"conflict": "rescue", "resolution": "teamwork"}]
    assert meaning.overused(shapes) == ["rescue+teamwork", "mystery+cleverness"]
    assert meaning.repeats_recent({"conflict": "mystery", "resolution": "cleverness"}, shapes)
    assert not meaning.repeats_recent({"conflict": "other", "resolution": "other"}, [{"conflict": "other", "resolution": "other"}])
    review = normalize_review({"score": 50, "shape": {"conflict": "sharing", "resolution": "kindness"}})
    assert review["shape"]["conflict"] == "sharing"


def test_paraphrase_of_a_known_story_is_dropped(db):
    channel = current_channel(db)
    topic, _ = _series_topic(db, channel)
    other_topic = TopicIdea(channel_id=channel.id, cluster_key="old", title="old", angle="a", series="x", status="accepted",
                            source_urls=[])
    db.add(other_topic)
    db.flush()
    db.add(Story(channel_id=channel.id, topic_id=other_topic.id, title="A monkey finds treasure", summary="buried gold"))
    db.commit()
    briefs = [{"title": "Chiku discovers gold under a tree", "summary": "s"}, {"title": "Chiku and the moon", "summary": "s"},
              {"title": "Chiku and the moon again", "summary": "s"}]
    kept, dropped = meaning.screen_briefs(db, channel.id, topic.id, briefs, fake_embed)
    assert [b["title"] for b in kept] == ["Chiku and the moon"] and dropped == 2
    # The old story got its vector stored on the way.
    assert db.query(Story).filter(Story.title == "A monkey finds treasure").one().embedding
    # No embedder (no key): nothing is dropped here, the word checks already ran.
    assert meaning.screen_briefs(db, channel.id, topic.id, briefs, None) == (briefs, 0)

    def broken(_texts):
        from app.integrations.llm import LLMError
        raise LLMError("down", provider="gemini", retryable=True)

    assert meaning.screen_briefs(db, channel.id, topic.id, briefs, broken)[1] == 0


def test_generation_uses_shapes_memory_and_meaning(db, monkeypatch):
    channel = current_channel(db)
    topic, _ = _series_topic(db, channel)
    # Two earlier approved episodes of the series, both "rescue + teamwork".
    for title in ("चीकू ने तोते को बचाया", "चीकू और बाढ़"):
        db.add(Story(channel_id=channel.id, topic_id=topic.id, title=title, summary=f"{title} summary", status="approved",
                     shape={"conflict": "rescue", "resolution": "teamwork", "twist": ""}))
    db.commit()
    monkeypatch.setattr(meaning, "embedder", lambda settings: fake_embed)
    cast = [{"name": "चीकू", "kind": "animal", "description": "d"}]
    briefs = [{**_brief("चीकू और चाँद की दौड़", cast), "summary": "रात में दौड़ और आसमान", "concept": "दूरी"},
              {**_brief("चीकू को खज़ाना मिला", cast), "summary": "नदी किनारे चमकता बक्सा", "concept": "खोज"},
              {**_brief("बरगद के नीचे छिपा खज़ाना", cast), "summary": "पुराने पेड़ की जड़ें", "concept": "नक्शा"}]
    review = [{"index": 0, "score": 70, "shape": {"conflict": "rescue", "resolution": "teamwork"}},
              {"index": 1, "score": 70, "shape": {"conflict": "curiosity", "resolution": "cleverness"}}]
    model = ScriptedLLM(json.dumps(briefs, ensure_ascii=False), json.dumps(review))
    result = generate_for_topic(db, channel, topic, 3, llm=model)
    prompt = json.loads(model.calls[0][1])
    assert prompt["avoid_shapes"] == ["rescue+teamwork"]
    assert {e["title"] for e in prompt["previous_episodes"]} == {"चीकू ने तोते को बचाया", "चीकू और बाढ़"}
    assert "VARIETY" in model.calls[0][0]
    stories = {s.title: s for s in result["stories"]}
    assert set(stories) == {"चीकू और चाँद की दौड़", "चीकू को खज़ाना मिला"}  # the second treasure story meant the same
    assert result["skipped"] >= 1
    moon, treasure = stories["चीकू और चाँद की दौड़"], stories["चीकू को खज़ाना मिला"]
    assert moon.embedding and moon.shape["conflict"] == "rescue"
    assert moon.score_breakdown.get("repeat_shape") and not treasure.score_breakdown.get("repeat_shape")
    assert treasure.priority_score > moon.priority_score


def test_series_topics_skip_same_idea_in_other_words(db, monkeypatch):
    channel = current_channel(db)
    chiku = series_service.create_cast_member(db, channel, {"name": "Chiku", "kind": "animal", "rig_type": "monkey"})
    series = series_service.create_series(db, channel, {"name": "Chiku asks", "pillar": "why_questions", "premise": "p",
                                                        "cast_ids": [str(chiku.id)]})
    db.add(TopicIdea(channel_id=channel.id, cluster_key="x", title="Why does the moon follow us?", angle="", series="x",
                     status="new", source_urls=[]))
    db.commit()
    monkeypatch.setattr(meaning, "embedder", lambda settings: fake_embed)
    reply = json.dumps([{"title": "Is the moon chasing our car?", "angle": "a"},
                        {"title": "Where do kites go at night?", "angle": "b"}])
    result = series_service.generate_topics(db, channel, series.id, 2, llm=ScriptedLLM(reply), suggest=lambda *a, **k: [])
    assert [t.title for t in result["created"]] == ["Where do kites go at night?"]
    assert result["rejected"][0]["reason"].startswith("same idea as")
    assert result["created"][0].embedding


def test_retellings_of_one_canon_are_not_duplicates_across_topics():
    # Episodes of a show about one scripture share names and tone by design: 0.89 is a different episode there.
    assert meaning.is_duplicate(0.89, False)
    assert not meaning.is_duplicate(0.89, False, canon=True)
    assert meaning.is_duplicate(0.96, False, canon=True)
    assert meaning.is_duplicate(0.93, True, canon=True)  # the same topic is still screened as before
