from types import SimpleNamespace

from app.core.config import get_settings
from app.modules.image_generation.service import image_provider_for


def test_gemini_key_selects_illustrated_scenes(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "gemini_api_key", "gemini-test")
    provider = image_provider_for(SimpleNamespace(image_provider="placeholder"))
    assert provider.name == "illustrated"


def test_placeholder_stays_when_no_image_key(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "openai_api_key", "")
    provider = image_provider_for(SimpleNamespace(image_provider="placeholder"))
    assert provider.name == "placeholder"
