"""Local text model: request shape, errors, memory lock and task routing (no server needed)."""

from types import SimpleNamespace

import httpx
import pytest

from app.core.config import get_settings
from app.integrations import llm
from app.integrations.ai_tasks import clean_routes
from app.integrations.llm import FallbackLLM, LLMError, llm_cost, maybe_llm
from app.integrations.ollama import OllamaLLM


@pytest.fixture
def settings(tmp_path):
    return get_settings().model_copy(update={"gpu_lock_path": str(tmp_path / "gpu.lock"), "gpu_wait_s": 0,
                                             "local_llm_url": "http://ollama.test", "local_llm_context": 9000})


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_a_call_sets_the_context_size_and_is_free(settings):
    import json

    seen = {}

    def reply(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": "नमस्ते"}, "done_reason": "stop",
                                         "prompt_eval_count": 7, "eval_count": 3})

    model = OllamaLLM("m", settings=settings, client=client(reply))
    result = model.complete("sys", "user", temperature=0.2)
    assert result.text == "नमस्ते" and (result.input_tokens, result.output_tokens) == (7, 3)
    assert seen["options"] == {"num_ctx": 9000, "temperature": 0.2} and seen["stream"] is False
    assert model.answered_locally and "format" not in seen
    model.complete("Return one JSON object.", "user")
    assert seen.pop("format") == "json"
    model.complete("Return a JSON array only.", "user")  # Ollama's JSON mode can only answer with an object
    assert "format" not in seen
    assert llm_cost(10**6, 10**6, "ollama", "m") == 0.0


def test_a_cut_off_answer_or_a_stopped_server_is_an_error(settings):
    cut = OllamaLLM("m", settings=settings, client=client(
        lambda r: httpx.Response(200, json={"message": {"content": "{"}, "done_reason": "length"})))
    with pytest.raises(LLMError, match="cut off"):
        cut.complete("s", "u")

    def refuse(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(LLMError, match="make ollama"):
        OllamaLLM("m", settings=settings, client=client(refuse)).complete("s", "u")


def test_it_waits_for_the_picture_model_and_always_frees_the_lock(settings):
    from app.core.gpu import GpuLock

    ok = OllamaLLM("m", settings=settings, client=client(
        lambda r: httpx.Response(200, json={"message": {"content": "ok"}, "done_reason": "stop"})))
    other = GpuLock(settings.gpu_lock_path)
    other.acquire("drawing pictures", 0)
    with pytest.raises(LLMError, match="busy"):
        ok.complete("s", "u")
    other.release()
    ok.complete("s", "u")
    other.acquire("drawing pictures", 0)  # released after the call
    other.release()


@pytest.mark.parametrize("mode,kinds", [
    (None, ["gemini"]), ("cloud_first", ["gemini", "ollama"]), ("local_first", ["ollama", "gemini"]), ("local_only", ["ollama"]),
])
def test_routes_choose_the_order(monkeypatch, mode, kinds):
    keyed = get_settings().model_copy(update={"openai_api_key": "", "gemini_api_key": "k"})
    monkeypatch.setattr(llm, "ai_settings", lambda: keyed)
    monkeypatch.setattr(llm, "ai_routes", lambda: {"localize": mode} if mode else {})
    model = maybe_llm("localize")
    found = [model.primary.provider, model.fallback.provider] if isinstance(model, FallbackLLM) else [model.provider]
    assert found == kinds


def test_used_up_credit_hands_over_to_the_local_model():
    class Empty:
        model, provider = "g", "gemini"

        def complete(self, system, user, **options):
            raise LLMError("credit is used up", provider="gemini", status=402)

    local = SimpleNamespace(model="m", provider="ollama", answered_locally=True, complete=lambda s, u, **o: "written here")
    FallbackLLM._resting.clear()
    chain = FallbackLLM(FallbackLLM(Empty(), Empty()), local)
    assert chain.complete("s", "u", temperature=0.3) == "written here" and chain.answered_locally
    FallbackLLM._resting.clear()


def test_routes_are_checked():
    assert clean_routes({"localize": "local_first", "story": "cloud_only"}) == {"localize": "local_first"}
    with pytest.raises(ValueError):
        clean_routes({"localise": "local_first"})
