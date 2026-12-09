import asyncio
import os
import re
import shutil
import subprocess
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import httpx

from app.core.config import get_settings

SPEEDS = {"slow": "130", "brisk": "160", "fast": "175"}
NEURAL_RATES = {"slow": "-10%", "brisk": "+8%", "fast": "+15%"}


class VoiceError(RuntimeError):
    pass


def synthesize(
    text: str,
    out_path: Path,
    voice: dict | None = None,
    provider: str = "auto",
    language: str = "en",
) -> tuple[str, float]:
    settings = get_settings()
    voice = voice or {}
    speed = str(voice.get("speed") or "").lower()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    choice = provider or "auto"
    if choice == "azure":
        name = _azure_neural(text, out_path, settings, language, NEURAL_RATES.get(speed, "+0%"))
        return name, len(text) * settings.azure_speech_cost_per_million_chars / 1_000_000
    if choice == "hindi" or (choice == "auto" and language.lower().startswith("hi")):
        _hindi_neural(text, out_path, settings, NEURAL_RATES.get(speed, "+0%"))
        return settings.hindi_voice, 0.0
    if choice in {"auto", "piper"} and settings.piper_model and shutil.which(settings.piper_bin):
        _piper(text, out_path, settings.piper_bin, settings.piper_model)
        return "piper", 0.0
    if choice in {"auto", "espeak"}:
        binary = settings.resolved_espeak
        if Path(binary).exists() or shutil.which(binary):
            _espeak(text, out_path, binary, SPEEDS.get(speed, "150"), settings, language)
            return "espeak-ng", 0.0
    raise VoiceError(
        "No voice is available. Hindi uses the neural narrator; English can use espeak-ng or Piper."
    )


def _azure_neural(text: str, out_path: Path, settings, language: str, rate: str) -> str:
    region = settings.azure_speech_region.strip().lower()
    if not settings.azure_speech_key or not re.fullmatch(r"[a-z0-9]+", region):
        raise VoiceError("Set AZURE_SPEECH_KEY and AZURE_SPEECH_REGION before using Azure Speech")
    name = settings.azure_speech_hi_voice if language.startswith("hi") else settings.azure_speech_en_voice
    locale = "-".join(name.split("-")[:2])
    ssml = (
        f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang={quoteattr(locale)}>'
        f'<voice name={quoteattr(name)}><prosody rate={quoteattr(rate)}>{escape(text)}</prosody></voice></speak>'
    )
    response = httpx.post(
        f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1",
        headers={
            "Ocp-Apim-Subscription-Key": settings.azure_speech_key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm",
            "User-Agent": "AI Media Factory",
        },
        content=ssml.encode("utf-8"),
        timeout=30,
    )
    if response.status_code != 200:
        raise VoiceError(f"Azure Speech returned HTTP {response.status_code}")
    if not response.content.startswith(b"RIFF") or len(response.content) < 44:
        raise VoiceError("Azure Speech did not return a WAV file")
    out_path.write_bytes(response.content)
    return name


def _hindi_neural(text: str, out_path: Path, settings, rate: str) -> None:
    import edge_tts

    spoken = out_path.with_suffix(".spoken.mp3")
    communicate = edge_tts.Communicate(text, settings.hindi_voice, rate=rate)
    try:
        asyncio.run(communicate.save(str(spoken)))
        completed = subprocess.run(
            [settings.resolved_ffmpeg, "-y", "-i", str(spoken), "-c:a", "pcm_s16le", str(out_path)],
            capture_output=True,
            timeout=30,
            check=False,
        )
        if completed.returncode or not out_path.is_file():
            raise VoiceError("Could not decode the Hindi voice recording")
    finally:
        spoken.unlink(missing_ok=True)


def _espeak(text: str, out_path: Path, binary: str, rate: str, settings, language: str) -> None:
    command = [binary]
    if settings.resolved_espeak_data:
        command.extend(["--path", settings.resolved_espeak_data])
    command.extend(["--stdin", "-w", str(out_path), "-s", rate, "-v", "hi" if language.startswith("hi") else "en-us"])
    env = os.environ.copy()
    if settings.resolved_espeak_lib:
        current = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = (
            settings.resolved_espeak_lib + (":" + current if current else "")
        )
    completed = subprocess.run(
        command,
        input=text.encode(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        timeout=120,
        check=False,
    )
    if completed.returncode != 0 or not out_path.exists():
        detail = completed.stderr.decode(errors="replace")[-500:]
        raise VoiceError(detail or "espeak-ng failed")


def _piper(text: str, out_path: Path, binary: str, model: str) -> None:
    completed = subprocess.run(
        [binary, "--model", model, "--output_file", str(out_path)],
        input=text.encode(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=180,
        check=False,
    )
    if completed.returncode != 0 or not out_path.exists():
        detail = completed.stderr.decode(errors="replace")[-500:]
        raise VoiceError(detail or "piper failed")
