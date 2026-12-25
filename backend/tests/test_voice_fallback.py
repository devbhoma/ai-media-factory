"""The online Edge narrator falls back to the offline Kokoro voice, and the episode is flagged."""

import pytest

from app.modules.voice_generation import service as voice


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(voice.time, "sleep", lambda _s: None)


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


def test_a_dropped_line_is_tried_again_in_the_same_voice(tmp_path, monkeypatch):
    calls = []

    def flaky(*_a, **_k):
        calls.append(1)
        if len(calls) < 3:
            raise OSError("connection closed")

    monkeypatch.setattr(voice, "_edge_neural", flaky)
    monkeypatch.setattr(voice, "_kokoro", lambda *a, **k: pytest.fail("the third try worked"))
    name, _cost = voice.synthesize("प्रभु!", tmp_path / "a.wav", provider="hindi", language="hi", voice_name="hi-IN-MadhurNeural")
    assert name == "hi-IN-MadhurNeural" and len(calls) == 3


def test_a_mans_line_never_falls_back_to_a_womans_voice(tmp_path, monkeypatch):
    def down(*_a, **_k):
        raise OSError("down")

    used = []
    monkeypatch.setattr(voice, "_edge_neural", down)
    monkeypatch.setattr(voice, "kokoro_available", lambda _s: True)
    monkeypatch.setattr(voice, "_kokoro", lambda text, out, s, lang, name, prosody: used.append(name) or str(name))
    for name in ("hi-IN-MadhurNeural", "hi-IN-SwaraNeural"):
        voice.synthesize("प्रभु!", tmp_path / "a.wav", provider="hindi", language="hi", voice_name=name)
    assert used == ["hm_omega", None]
