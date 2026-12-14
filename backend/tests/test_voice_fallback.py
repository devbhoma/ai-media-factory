"""The online Edge narrator falls back to the offline Kokoro voice, and the episode is flagged."""

import pytest

from app.modules.voice_generation import service as voice


def test_edge_outage_uses_kokoro_and_marks_the_name(tmp_path, monkeypatch):
    def down(*_a, **_k):
        raise OSError("network unreachable")

    spoken = []
    monkeypatch.setattr(voice, "_edge_neural", down)
    monkeypatch.setattr(voice, "kokoro_available", lambda _s: True)
    monkeypatch.setattr(voice, "_kokoro", lambda text, out, s, lang, name, prosody: spoken.append((text, lang)) or "hf_alpha")
    name, cost = voice.synthesize("नमस्ते दोस्तों!", tmp_path / "a.wav", provider="hindi", language="hi")
    assert name == voice.FALLBACK_PREFIX + "hf_alpha" and cost == 0.0
    assert spoken == [("नमस्ते दोस्तों!", "hi")]


def test_edge_outage_without_kokoro_still_fails(tmp_path, monkeypatch):
    def down(*_a, **_k):
        raise OSError("network unreachable")

    monkeypatch.setattr(voice, "_edge_neural", down)
    monkeypatch.setattr(voice, "kokoro_available", lambda _s: False)
    with pytest.raises(OSError):
        voice.synthesize("hello", tmp_path / "a.wav", provider="edge", language="en")


def test_edge_working_is_unchanged(tmp_path, monkeypatch):
    monkeypatch.setattr(voice, "_edge_neural", lambda *a, **k: None)
    monkeypatch.setattr(voice, "_kokoro", lambda *a, **k: pytest.fail("Kokoro must not run when Edge works"))
    name, _cost = voice.synthesize("नमस्ते", tmp_path / "a.wav", provider="hindi", language="hi")
    assert not name.startswith(voice.FALLBACK_PREFIX)
