from io import BytesIO
import wave
from xml.etree import ElementTree

import httpx

from app.core.config import get_settings
from app.modules.voice_generation.hindi import contains_devanagari
from app.modules.voice_generation.service import synthesize


def test_devanagari_detection():
    assert contains_devanagari("गुरुत्वाकर्षण दस सेकंड के लिए गायब हो जाए")
    assert not contains_devanagari("What if gravity faded for ten seconds")


def test_azure_narrator_sends_the_spoken_line_and_locale(monkeypatch, tmp_path):
    settings = get_settings()
    monkeypatch.setattr(settings, "azure_speech_key", "test-key")
    monkeypatch.setattr(settings, "azure_speech_region", "centralindia")
    monkeypatch.setattr(settings, "azure_speech_hi_voice", "hi-IN-SwaraNeural")
    monkeypatch.setattr(settings, "azure_speech_cost_per_million_chars", 10)
    wav = BytesIO()
    with wave.open(wav, "wb") as output:
        output.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        output.writeframes(b"\0" * 100)
    line = "चाय & पानी।"

    def post(url, *, headers, content, timeout):
        assert url == "https://centralindia.tts.speech.microsoft.com/cognitiveservices/v1"
        assert headers["X-Microsoft-OutputFormat"] == "riff-24khz-16bit-mono-pcm"
        root = ElementTree.fromstring(content)
        voice, = root
        prosody, = voice
        assert voice.get("name") == "hi-IN-SwaraNeural"
        assert prosody.get("rate") == "-10%"
        assert prosody.text == line
        return httpx.Response(200, content=wav.getvalue())

    monkeypatch.setattr(httpx, "post", post)
    path = tmp_path / "voice.wav"
    provider, cost = synthesize(line, path, {"speed": "slow"}, provider="azure", language="hi")
    assert provider == "hi-IN-SwaraNeural"
    assert cost == len(line) * 10 / 1_000_000
    assert path.read_bytes() == wav.getvalue()
