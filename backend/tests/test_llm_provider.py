from app.core.config import get_settings
from app.integrations.llm import maybe_llm


def test_gemini_is_used_when_the_openai_key_is_empty(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "openai_api_key", "")
    monkeypatch.setattr(settings, "gemini_api_key", "gemini-test")
    monkeypatch.setattr(settings, "gemini_model", "gemini-3.5-flash-lite")
    client = maybe_llm()
    assert client is not None
    assert client.provider == "gemini"
    assert client.model == "gemini-3.5-flash-lite"
    client.close()


def test_openai_is_used_when_its_key_is_set(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "openai_api_key", "sk-test")
    monkeypatch.setattr(settings, "gemini_api_key", "gemini-test")
    client = maybe_llm()
    assert client is not None
    assert client.provider == "openai"
    assert client.model == settings.openai_model
    client.close()
