"""The block world draws every frame in order, with the sound, and reports a broken plan."""

import json
import subprocess
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.modules.video_rendering import block_world

pytestmark = pytest.mark.skipif(not any(Path(p).is_file() for p in block_world.CHROME), reason="needs Chrome")


def _plan(**change):
    who = {"skin": "#c98e62", "top": "#e23b3b", "trim": "#a82525", "style": "spikes"}
    return {"width": 270, "height": 480, "fps": 10, "duration": 1.0, "characters": {"a": who}, "captions": [], "banners": [], "speech": [],
            "actions": [{"who": "a", "start": -1, "end": 9, "to": [0, 0, 0]}], "effects": [],
            "shots": [{"start": 0, "end": 1, "from": [0, 1.5, 5], "look": [0, 1.3, 0]}], **change}


def test_every_frame_arrives_and_the_video_has_sound(tmp_path):
    settings = get_settings()
    sound, out = tmp_path / "s.wav", tmp_path / "v.mp4"
    subprocess.run([settings.resolved_ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=duration=1", str(sound)], check=True)
    assert block_world.render(settings.resolved_ffmpeg, _plan(), sound, out)["frames"] == 10
    probe = subprocess.run([settings.resolved_ffprobe, "-v", "error", "-count_frames", "-show_entries", "stream=codec_type,width,height,nb_read_frames",
                            "-of", "json", str(out)], capture_output=True, text=True, check=True)
    streams = {s["codec_type"]: s for s in json.loads(probe.stdout)["streams"]}
    assert (streams["video"]["width"], streams["video"]["height"], streams["video"]["nb_read_frames"]) == (270, 480, "10") and "audio" in streams


def test_a_broken_plan_is_reported():
    with pytest.raises(block_world.BlockWorldError):
        list(block_world.frames_of(_plan(effects=[{"kind": "fire", "start": 0, "end": 1, "who": "nobody"}])))
