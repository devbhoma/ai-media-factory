"""Phase 4: story writer knows the series, cast and drawable vocabulary; checklist review; two-step script; language."""

import json

import pytest

from app.core.errors import AppError
from app.integrations.llm import LLMResult
from app.models import TopicIdea
from app.modules.channels.service import current_channel
from app.modules.script_generation.writer import language_problems, merge_written, write_lines
from app.modules.series import service as series_service
from app.modules.stories.review import normalize_review, review_flags
from app.modules.stories.service import generate_for_topic
from app.textutil import foreign_words


class ScriptedLLM:
    """Replies in order; records (system, user) of every call."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def complete(self, system, user):
        self.calls.append((system, user))
        return LLMResult(text=self.replies.pop(0), input_tokens=10, output_tokens=10, model="fake", provider="fake")


def _series_topic(db, channel):
    chiku = series_service.create_cast_member(db, channel, {"name": "चीकू", "kind": "animal", "rig_type": "monkey",
                                                            "description": "small brown monkey, red scarf"})
    series = series_service.create_series(db, channel, {"name": "चीकू के सवाल", "pillar": "why_questions",
                                                        "premise": "Chiku asks why.", "lesson_focus": "one science fact",
                                                        "cast_ids": [str(chiku.id)]})
    topic = TopicIdea(channel_id=channel.id, series_id=series.id, cluster_key="series-moon", title="चाँद हमारे साथ क्यों चलता है?",
                      angle="a", series="why_questions", status="accepted", source_urls=[])
    db.add(topic)
    db.commit()
    return topic, chiku


def _brief(title, characters, hook="क्या चाँद तुम्हारा पीछा करता है?"):
    return {"title": title, "summary": "s. s.", "concept": "c", "hook": hook, "characters": characters,
            "setting": "forest at night", "progression": ["a", "b", "c"], "conflict": "x", "climax": "y", "ending": "z",
            "estimated_duration_s": 40, "engagement_estimate": 95, "engagement_rationale": "self", "content_nature": "fiction"}


def test_wrong_script_words_are_found():
    assert foreign_words("कैनopy का सफर", "hi") == ["कैनopy"]
    assert foreign_words("मीरा ने satellite tablet उठाया, 5 km दूर", "hi") == ["satellite", "tablet"]
    assert foreign_words("Meera smiled. नमस्ते!", "en") == ["नमस्ते"]
    assert foreign_words("चीकू ने चाँद को देखा।", "hi") == []


def test_story_prompt_has_series_cast_and_drawable_and_review_replaces_self_grade(db):
    channel = current_channel(db)
    channel.made_for_kids = True
    db.commit()
    topic, chiku = _series_topic(db, channel)
    briefs = [
        _brief("चाँद और चीकू की दौड़", [{"name": "चीकू", "kind": "animal", "description": "whatever", "role": "lead"}]),
        _brief("चीकू और रहस्यमय बादल", [{"name": "चीकू", "kind": "animal", "description": "x", "role": "lead"},
                                         {"name": "बादल", "kind": "fantasy", "description": "x", "role": "friend"},
                                         {"name": "तारा", "kind": "fantasy", "description": "x", "role": "friend"}]),
    ]
    review = [
        {"index": 0, "hook_fast": True, "places_ok": True, "one_lesson": True, "kid_safe": True, "drawable": True,
         "on_cast": True, "original": True, "score": 80, "note": "Strong hook."},
        {"index": 1, "hook_fast": False, "places_ok": True, "one_lesson": False, "kid_safe": True, "drawable": False,
         "on_cast": False, "original": True, "score": 40, "note": "Two new characters."},
    ]
    model = ScriptedLLM(json.dumps(briefs, ensure_ascii=False), json.dumps(review))
    result = generate_for_topic(db, channel, topic, 2, llm=model)
    story_prompt = json.loads(model.calls[0][1])
    assert story_prompt["series"]["name"] == "चीकू के सवाल" and story_prompt["cast"][0]["name"] == "चीकू"
    assert "places" in story_prompt["drawable"] and story_prompt["drawable_rule"] and story_prompt["made_for_kids"]
    assert "SERIES AND CAST" in model.calls[0][0]
    stories = {s.title: s for s in result["stories"]}
    good, weak = stories["चाँद और चीकू की दौड़"], stories["चीकू और रहस्यमय बादल"]
    assert good.predicted_engagement > weak.predicted_engagement and good.predicted_engagement != 95
    assert good.characters[0]["description"] == "small brown monkey, red scarf"  # the bible wins
    assert good.score_breakdown["writer_estimate"] == 95 and good.score_breakdown["review"]["note"] == "Strong hook."
    assert "review:drawable" in weak.quality_flags and any(f.startswith("off_cast:") for f in weak.quality_flags)


def test_off_brief_story_ranks_last_and_reviewer_sees_the_topic(db):
    channel = current_channel(db)
    topic, _ = _series_topic(db, channel)
    topic.description = "Chiku hides his homework under the bed and the owl finds it"
    db.commit()
    briefs = [_brief("चीकू का होमवर्क", [{"name": "चीकू", "kind": "animal", "description": "d", "role": "lead"}]),
              _brief("चीकू का रोबोट वेटर", [{"name": "चीकू", "kind": "animal", "description": "d", "role": "lead"}])]
    ok = {"hook_fast": True, "places_ok": True, "one_lesson": True, "kid_safe": True, "drawable": True, "on_cast": True,
          "original": True, "score": 70}
    review = [{"index": 0, **ok, "on_brief": True}, {"index": 1, **ok, "on_brief": False, "score": 95}]
    model = ScriptedLLM(json.dumps(briefs, ensure_ascii=False), json.dumps(review))
    stories = {s.title: s for s in generate_for_topic(db, channel, topic, 2, llm=model)["stories"]}
    assert json.loads(model.calls[1][1])["topic"]["brief"].startswith("Chiku hides")
    kept, drifted = stories["चीकू का होमवर्क"], stories["चीकू का रोबोट वेटर"]
    assert "review:on_brief" in drifted.quality_flags and drifted.priority_score < kept.priority_score


def test_review_unavailable_keeps_self_estimate(db):
    channel = current_channel(db)
    topic, _ = _series_topic(db, channel)
    model = ScriptedLLM(json.dumps([_brief("चीकू की पहली उड़ान", [{"name": "चीकू", "kind": "animal", "description": "d"}])],
                                   ensure_ascii=False), "not json")
    story = generate_for_topic(db, channel, topic, 1, llm=model)["stories"][0]
    assert story.predicted_engagement == 95 and story.score_breakdown["review"] is None


def test_review_scoring_and_flags():
    review = normalize_review({"hook_fast": True, "places_ok": True, "one_lesson": True, "kid_safe": False, "drawable": True,
                               "on_cast": True, "original": True, "score": 90})
    assert review["failed"] == ["safe for kids"] and review["score"] == pytest.approx(0.65 * 7 / 8 * 100 + 0.35 * 90, abs=0.1)
    assert review_flags(review, made_for_kids=True) == ["kids:reviewer"]
    assert review_flags(review, made_for_kids=False) == []


WRITTEN = {
    "title": "चाँद हमारे साथ क्यों चलता है?", "hook": "क्या चाँद तुम्हारा पीछा करता है?",
    "description": "d", "tags": ["चाँद"], "cta": "जुड़ें", "thumbnail_concept": "t", "fact_claims": [],
    "characters": [{"name": "चीकू", "role": "lead"}],
    "scenes": [
        {"story_beat": "intro", "place": "forest", "action": "Chiku looks up", "duration_seconds": 5,
         "lines": [{"speaker": "चीकू", "text": "क्या चाँद तुम्हारा पीछा करता है?"}]},
        {"story_beat": "rising", "place": "forest", "action": "Chiku runs", "duration_seconds": 6,
         "lines": [{"speaker": "narrator", "text": "चीकू दौड़ा, पर चाँद वहीं रहा।"}]},
        {"story_beat": "climax", "place": "forest", "action": "Owl explains", "duration_seconds": 6,
         "lines": [{"speaker": "narrator", "text": "उल्लू दादा ने कहा, चाँद बहुत बहुत दूर है।"}]},
        {"story_beat": "resolution", "place": "forest", "action": "Chiku smiles", "duration_seconds": 6,
         "lines": [{"speaker": "चीकू", "text": "चाँद बहुत दूर है, इसलिए साथ चलता दिखता है!"}]},
    ],
}


def test_merge_keeps_every_written_word():
    director = {"title": "changed", "characters": [{"id": "chiku", "name": "चीकू"}],
                "scenes": [{"narration": "बदला हुआ", "actors": [{"character_id": "chiku"}], "visual_prompt": "v"} for _ in range(4)]}
    nested = {**{k: v for k, v in director.items() if k != "scenes"}, "written_script": {"scenes": director["scenes"]}}
    merged = merge_written(json.loads(json.dumps(director)), WRITTEN)
    assert merge_written(json.loads(json.dumps(nested)), WRITTEN)["scenes"] == merged["scenes"]  # as a small model answers
    assert merged["title"] == WRITTEN["title"]
    assert [s["narration"] for s in merged["scenes"]] == [s["lines"][0]["text"] for s in WRITTEN["scenes"]]
    assert merged["scenes"][0]["lines"][0]["speaker"] == "chiku" and merged["scenes"][1]["lines"][0]["speaker"] == "narrator"
    with pytest.raises(ValueError, match="exactly 4 scenes"):
        merge_written({"scenes": [{}, {}]}, WRITTEN)


def test_writer_repairs_mixed_script_then_rejects(db):
    channel = current_channel(db)
    topic = TopicIdea(channel_id=channel.id, cluster_key="k", title="t", angle="a", status="accepted", source_urls=[])
    db.add(topic)
    db.commit()
    mixed = json.loads(json.dumps(WRITTEN))
    mixed["title"] = "कैनopy का सफर"
    mixed["scenes"][1]["lines"][0]["text"] = "चीकू ने satellite देखा।"
    fixed = json.loads(json.dumps(WRITTEN))
    phases = []
    writer = ScriptedLLM(json.dumps(mixed, ensure_ascii=False), json.dumps(fixed, ensure_ascii=False))
    out = write_lines(db, channel.id, topic, writer, {"topic": "t"}, language="hi", video_type="2d_animated", report=phases.append)
    assert language_problems(out, "hi") == [] and phases == ["writing", "revising"]
    assert "satellite" in json.loads(writer.calls[1][1])["words_to_fix"]

    stubborn = ScriptedLLM(json.dumps(mixed, ensure_ascii=False), json.dumps(mixed, ensure_ascii=False))
    with pytest.raises(AppError, match="कैनopy"):
        write_lines(db, channel.id, topic, stubborn, {"topic": "t"}, language="hi", video_type="2d_animated", report=phases.append)


def test_two_step_script_uses_writer_words_and_locks_cast(db):
    from app.modules.script_generation.fallback import build_template_script
    from app.modules.script_generation.service import generate_script

    channel = current_channel(db)
    channel.language = "hi"
    db.commit()
    topic, chiku = _series_topic(db, channel)
    director = build_template_script("चाँद", "why_questions", "a", "Kids")
    director["scenes"] = director["scenes"][:4]
    director["characters"] = [{"id": "chiku", "name": "चीकू", "rig_type": "human", "outfit_color": "#000000"}]
    for scene in director["scenes"]:
        scene["narration"] = "director words that must be replaced"
        scene["duration_seconds"] = 5
    model = ScriptedLLM(json.dumps(WRITTEN, ensure_ascii=False), json.dumps(director, ensure_ascii=False))
    script = generate_script(db, topic.id, llm=model)
    assert "WRITTEN SCRIPT" in model.calls[1][0] and json.loads(model.calls[1][1])["written_script"]["title"] == WRITTEN["title"]
    assert script.title == WRITTEN["title"]
    assert [s["narration"] for s in script.payload["scenes"]] == [s["lines"][0]["text"] for s in WRITTEN["scenes"]]
    cast = script.payload["characters"][0]
    assert cast["rig_type"] == "monkey" and cast["locked"]


def test_busy_story_model_falls_back_and_rests():
    from app.integrations.llm import FallbackLLM, LLMError

    class Busy:
        model, provider, calls = "strong", "gemini", 0

        def complete(self, system, user):
            Busy.calls += 1
            raise LLMError("overloaded", provider="gemini", status=503, retryable=True)

        def close(self):
            pass

    class Fine:
        model, provider = "lite", "gemini"

        def complete(self, system, user):
            return LLMResult(text="ok", input_tokens=1, output_tokens=1, model="lite", provider="gemini")

        def close(self):
            pass

    FallbackLLM._resting.clear()
    client = FallbackLLM(Busy(), Fine())
    assert client.complete("s", "u").model == "lite" and Busy.calls == 1
    assert client.complete("s", "u").model == "lite" and Busy.calls == 1  # resting: not asked again

    class OtherUsersKey(Busy):
        api_key = "someone-else"

    FallbackLLM(OtherUsersKey(), Fine()).complete("s", "u")
    assert Busy.calls == 2  # another key's limit is separate
    FallbackLLM._resting.clear()

    class Broken(Busy):
        def complete(self, system, user):
            raise LLMError("bad key", provider="gemini", status=401, retryable=False)

    with pytest.raises(LLMError, match="bad key"):
        FallbackLLM(Broken(), Fine()).complete("s", "u")


def test_a_local_draft_is_edited_once_and_a_bad_edit_changes_nothing():
    from types import SimpleNamespace

    from app.modules.script_generation import writer as module

    draft = module._validate_written(json.loads(json.dumps(WRITTEN)))
    better = json.loads(json.dumps(WRITTEN))
    better["scenes"][2]["lines"][0].update(text="उल्लू दादा ने समझाया, चाँद लाखों किलोमीटर दूर है।", speaker="नरेटर")
    better["scenes"][2]["story_beat"] = "चमत्कार"

    def edit(reply):
        llm = SimpleNamespace(complete=lambda *a, **k: SimpleNamespace(
            text=reply, input_tokens=1, output_tokens=1, model="m", provider="ollama"))
        old, module._usage = module._usage, lambda *a, **k: None
        try:
            return module._polish(None, None, SimpleNamespace(id="t"), llm, {"topic": "t"}, draft)
        finally:
            module._usage = old

    good = edit(json.dumps({"weak": [3], "scenes": better["scenes"]}, ensure_ascii=False))
    assert "लाखों" in good["scenes"][2]["lines"][0]["text"] and good["title"] == WRITTEN["title"]
    assert good["scenes"][2]["lines"][0]["speaker"] == "narrator" and "story_beat" not in good["scenes"][2]
    assert edit("not json") is draft and edit('{"scenes": []}') is draft


def test_leftover_english_words_are_respelled_without_touching_the_rest():
    from types import SimpleNamespace

    from app.modules.script_generation import writer as module

    written = module._validate_written(json.loads(json.dumps(WRITTEN)))
    written["scenes"][0]["lines"][0]["text"] = "अरे, No Internet आ रहा है!"
    llm = SimpleNamespace(complete=lambda *a, **k: SimpleNamespace(
        text='{"No Internet": "नो इंटरनेट", "x": "still latin"}', input_tokens=1, output_tokens=1, model="m", provider="ollama"))
    old, module._usage = module._usage, lambda *a, **k: None
    try:
        fixed = module._respell(None, None, SimpleNamespace(id="t"), llm, written, ["No Internet"])
    finally:
        module._usage = old
    assert fixed["scenes"][0]["lines"][0]["text"] == "अरे, नो इंटरनेट आ रहा है!"
    assert fixed["scenes"][1:] == written["scenes"][1:] and not language_problems(fixed, "hi")
