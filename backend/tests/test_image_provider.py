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


def test_an_empty_gemini_answer_is_tried_again_without_references(monkeypatch, tmp_path):
    import io

    from PIL import Image

    from app.modules.image_generation.service import IllustratedImages

    buffer = io.BytesIO()
    Image.new("RGB", (90, 160), "orange").save(buffer, format="PNG")
    calls = []

    def fake_gemini(self, prompt, size, references):
        calls.append(list(references))
        if references:
            raise RuntimeError("Gemini image model returned no picture (NO_IMAGE)")
        return buffer.getvalue()

    monkeypatch.setattr(IllustratedImages, "_gemini", fake_gemini)
    provider = IllustratedImages(api_key="k-retry-test", cost=0.04)
    ref = tmp_path / "ref.png"
    ref.write_bytes(buffer.getvalue())
    out = tmp_path / "scene.png"
    assert provider.generate("Hanuman lifts the mountain", out, (1080, 1920), references=[ref]) == 0.04
    assert out.is_file() and provider.last_source == "gemini"
    assert calls == [[ref], []]


def test_used_up_credit_moves_on_to_the_next_illustrator(monkeypatch, tmp_path):
    from app.modules.image_generation import local, service

    monkeypatch.setattr(service.httpx, "post", lambda *a, **k: SimpleNamespace(status_code=402, text="credits are depleted"))
    monkeypatch.setattr(local, "local_available", lambda settings=None: True)
    monkeypatch.setattr(local.LocalImages, "generate", lambda self, prompt, out, *a, **k: 0.0)
    provider = service.IllustratedImages(api_key="k-402-test", cost=0.04)
    assert provider.generate("a kite", tmp_path / "a.png") == 0.0
    assert provider.last_source == "local" and provider.gemini_blocked
