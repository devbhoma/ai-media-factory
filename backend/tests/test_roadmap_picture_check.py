"""Roadmap v2, step 1.3: picture check with a vision model (recorded replies, no network)."""

import json

import httpx
import pytest

from app.integrations.llm import GeminiLLM, LLMError, LLMResult, gemini_embed
from app.modules.video_rendering import picture_check as pc
from app.schemas.script import ActorBeat, CharacterSpec, Scene, StageBackground


class FakeVision:
    model = "gemini-test"

    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []

    def complete(self, system, user, *, images=None, temperature=0.7):
        self.calls.append({"user": user, "images": images, "temperature": temperature})
        if self.error:
            raise self.error
        return LLMResult(text=self.reply, input_tokens=600, output_tokens=60, model=self.model, provider="gemini")


def _scene():
    cast = {"m": CharacterSpec(id="m", name="Mintu", rig_type="monkey", appearance_prompt="small brown monkey, red shirt"),
            "o": CharacterSpec(id="o", name="Ullu", rig_type="owl", appearance_prompt="grey owl with glasses")}
    scene = Scene.model_validate({
        "narration": "Mintu shows Ullu the shiny stone by the river.", "duration_seconds": 4,
        "actors": [ActorBeat(character_id="m").model_dump(), ActorBeat(character_id="o").model_dump()],
        "action_description": "Mintu holds up a stone",
    })
    bg = StageBackground(id="river", theme="riverbank", description="a sunny riverbank with reeds")
    return scene, cast, bg


def test_expectation_and_prompt_name_the_cast_place_and_action():
    scene, cast, bg = _scene()
    expected = pc.expectation(scene, cast, bg)
    assert [c["name"] for c in expected["characters"]] == ["Mintu", "Ullu"]
    assert expected["place"] == "a sunny riverbank with reeds"
    prompt = pc.build_prompt(expected)
    assert "Mintu: small brown monkey, red shirt" in prompt and "riverbank" in prompt and "stray_text" in prompt


def test_check_frame_pass_and_missing_character():
    scene, cast, bg = _scene()
    expected = pc.expectation(scene, cast, bg)
    good = FakeVision(json.dumps({"visible_characters": ["mintu", "Ullu"], "place_matches": True, "stray_text": False,
                                  "franchise_lookalike": False, "problems": [], "score": 86}))
    result = pc.check_frame(good, b"jpeg", expected, min_score=60)
    assert result.passed and result.visible == ["Mintu", "Ullu"] and result.missing == []
    assert good.calls[0]["images"] == [b"jpeg"] and good.calls[0]["temperature"] == 0.1
    assert result.cost_usd > 0

    weak = FakeVision('```json\n{"visible_characters": ["Mintu"], "score": 41, "problems": ["owl missing"]}\n```')
    result = pc.check_frame(weak, b"jpeg", expected, min_score=60)
    assert not result.passed and result.missing == ["Ullu"] and result.problems == ["owl missing"]


def test_check_frame_text_or_franchise_fails_even_with_high_score():
    scene, cast, bg = _scene()
    expected = pc.expectation(scene, cast, bg)
    for flag in ("stray_text", "franchise_lookalike"):
        llm = FakeVision(json.dumps({"visible_characters": ["Mintu", "Ullu"], "score": 95, flag: True}))
        assert not pc.check_frame(llm, b"j", expected, min_score=60).passed


def test_check_frame_outage_never_fails_the_render():
    scene, cast, bg = _scene()
    expected = pc.expectation(scene, cast, bg)
    down = FakeVision(error=LLMError("busy", provider="gemini", status=503, retryable=True))
    result = pc.check_frame(down, b"j", expected, min_score=60)
    assert result.passed and result.skipped
    garbage = FakeVision("I can't see anything")
    assert pc.check_frame(garbage, b"j", expected, min_score=60).skipped


def test_summary():
    checks = [{"score": 80, "passed": True, "repaints": 0}, {"score": 40, "passed": False, "repaints": 1},
              {"score": 0, "passed": True, "skipped": "down"}]
    assert pc.summarise(checks) == {"checked": 2, "passed": 1, "average_score": 60.0, "repainted": 1, "skipped": 1}


def test_checker_needs_key_and_switch():
    from app.core.config import get_settings

    settings = get_settings().model_copy(update={"gemini_api_key": "", "vision_qc_enabled": True})
    assert pc.checker(settings) is None
    settings = settings.model_copy(update={"gemini_api_key": "k", "vision_qc_model": "flash-x"})
    assert pc.checker(settings).model == "flash-x"
    assert pc.checker(settings.model_copy(update={"vision_qc_enabled": False})) is None


def test_gemini_requests_carry_images_and_embeddings():
    seen = []

    def handler(request: httpx.Request):
        body = json.loads(request.content)
        seen.append((str(request.url), body))
        if request.url.path.endswith(":batchEmbedContents"):
            return httpx.Response(200, json={"embeddings": [{"values": [3.0, 4.0]}, {"values": [0.0, 2.0]}]})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "{}"}]}}], "usageMetadata": {}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    llm = GeminiLLM(api_key="k", model="m", client=client)
    llm.complete("sys", "look", images=[b"\xff\xd8abc"], temperature=0.1)
    parts = seen[0][1]["contents"][0]["parts"]
    assert parts[0]["inlineData"]["mimeType"] == "image/jpeg" and parts[-1] == {"text": "look"}
    assert seen[0][1]["generationConfig"]["temperature"] == 0.1

    vectors = gemini_embed("k", "gemini-embedding-001", ["एक बंदर", "a monkey"], client=client)
    assert vectors == [[0.6, 0.8], [0.0, 1.0]]
    request = seen[1][1]["requests"][0]
    assert request["taskType"] == "SEMANTIC_SIMILARITY" and request["outputDimensionality"] == 256
    with pytest.raises(LLMError):
        gemini_embed("k", "m", ["one", "two", "three"], client=client)


def test_check_frame_retries_once_on_a_garbled_reply():
    scene, cast, bg = _scene()
    expected = pc.expectation(scene, cast, bg)

    class Flaky(FakeVision):
        def complete(self, system, user, *, images=None, temperature=0.7):
            result = super().complete(system, user, images=images, temperature=temperature)
            if len(self.calls) == 1:
                return LLMResult(text='{"score": 90\n "x"', input_tokens=600, output_tokens=60, model=self.model, provider="gemini")
            return result

    llm = Flaky(json.dumps({"visible_characters": ["Mintu", "Ullu"], "score": 90}))
    result = pc.check_frame(llm, b"j", expected, min_score=60)
    assert len(llm.calls) == 2 and not result.skipped and result.passed and result.score == 90
    garbage = FakeVision("still not json")
    assert pc.check_frame(garbage, b"j", expected, min_score=60).skipped and len(garbage.calls) == 2
    down = FakeVision(error=LLMError("quota", provider="gemini", status=429, retryable=False))
    pc.check_frame(down, b"j", expected, min_score=60)
    assert len(down.calls) == 1
