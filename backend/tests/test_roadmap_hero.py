"""Roadmap v2, step 4: hero shots from Gemini Omni (recorded replies, no network)."""

import base64
import json

import httpx
import pytest

from app.core.config import get_settings
from app.modules.video_rendering import hero_shots as hs
from app.schemas.script import ActorBeat, Scene


def _scene(talking=False, speaker="narrator"):
    return Scene.model_validate({
        "narration": "The kite flies over the river.", "duration_seconds": 4, "action_description": "kite soars",
        "actors": [ActorBeat(character_id="m", talking=talking).model_dump()],
        "lines": [{"speaker": speaker, "text": "The kite flies."}],
    })


def test_eligibility_seconds_and_price():
    settings = get_settings().model_copy(update={"hero_shots": 1, "gemini_api_key": "k", "hero_shot_cost_per_second": 0.07})
    assert hs.enabled(settings) and not hs.enabled(settings.model_copy(update={"hero_shots": 0}))
    assert not hs.enabled(settings.model_copy(update={"gemini_api_key": ""}))
    assert hs.eligible(_scene(), 0) and not hs.eligible(_scene(), 3)
    assert not hs.eligible(_scene(talking=True), 0) and not hs.eligible(_scene(speaker="m"), 1)
    assert hs.seconds_for(30, 30) == 3 and hs.seconds_for(130, 30) == 5 and hs.seconds_for(900, 30) == 15
    assert hs.price(settings, 4) == pytest.approx(0.28)


def test_request_and_reply_shape():
    body = hs.request_body("gemini-omni-1.2-flash", b"\xff\xd8x", "animate", seconds=4, aspect="9:16", resolution="720p")
    assert body["input"][0] == {"type": "image", "data": base64.b64encode(b"\xff\xd8x").decode(), "mime_type": "image/jpeg"}
    assert body["input"][1] == {"type": "text", "text": "animate"}
    assert body["response_format"] == {"type": "video", "aspect_ratio": "9:16", "resolution": "720p", "duration": "4s"}
    video = base64.b64encode(b"mp4bytes").decode()
    reply = {"status": "completed", "steps": [{"type": "thought"},
                                               {"type": "model_output", "content": [{"type": "video", "mime_type": "video/mp4", "data": video}]}]}
    assert hs.video_from_response(reply) == b"mp4bytes"
    with pytest.raises(RuntimeError, match="no video"):
        hs.video_from_response({"status": "failed", "steps": []})
    assert "mouths stay closed" in hs.prompt_for(_scene())


def test_generate_posts_to_interactions_and_reports_errors():
    seen = []

    def handler(request):
        seen.append((str(request.url), request.headers.get("x-goog-api-key"), json.loads(request.content)))
        if len(seen) == 1:
            data = base64.b64encode(b"clip").decode()
            return httpx.Response(200, json={"steps": [{"type": "model_output", "content": [{"type": "video", "data": data}]}]})
        return httpx.Response(429, text="quota")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    settings = get_settings().model_copy(update={"gemini_api_key": "k", "hero_shot_resolution": "720p"})
    assert hs.generate(settings, b"j", "p", seconds=3, aspect="9:16", client=client) == b"clip"
    assert seen[0][0] == hs.URL and seen[0][1] == "k" and seen[0][2]["model"] == "gemini-omni-1.2-flash"
    with pytest.raises(RuntimeError, match="HTTP 429"):
        hs.generate(settings, b"j", "p", seconds=3, aspect="9:16", client=client)


def test_fit_command_crops_holds_and_drops_audio(tmp_path):
    cmd = hs.fit_command("ffmpeg", tmp_path / "a.mp4", tmp_path / "b.mp4", width=1080, height=1920, frames=120, fps=30,
                         encoder_args=["-c:v", "libx264"])
    vf = cmd[cmd.index("-vf") + 1]
    assert "crop=1080:1920" in vf and "fps=30" in vf and "tpad=stop_mode=clone" in vf
    assert cmd[cmd.index("-frames:v") + 1] == "120" and "-an" in cmd
