"""Local picture provider: worker protocol, sizes, references and provider choice (stand-in worker, no model)."""

import json
import sys
from types import SimpleNamespace

import pytest
from PIL import Image

from app.modules.image_generation import local

FAKE_WORKER = '''
import json, sys
from PIL import Image
print("loading weights...", flush=True)
print(json.dumps({"ready": True}), flush=True)
for line in sys.stdin:
    job = json.loads(line)
    if "fail" in job["prompt"]:
        print(json.dumps({"ok": False, "error": "boom"}), flush=True); continue
    Image.new("RGB", (job["width"], job["height"]), (len(job["refs"]) * 60, 90, 120)).save(job["out"])
    with open(job["out"] + ".job.json", "w") as f: json.dump(job, f)
    print(json.dumps({"ok": True, "seconds": 1.5}), flush=True)
'''


@pytest.fixture
def fake_worker(tmp_path, monkeypatch):
    script = tmp_path / "worker.py"
    script.write_text(FAKE_WORKER)
    monkeypatch.setattr(local, "WORKER", script)
    local._Worker._stop()
    settings = SimpleNamespace(local_images_enabled=True, local_image_python=sys.executable, local_image_model="m",
                               local_image_quantize=8, local_image_steps=4, local_image_timeout_s=30,
                               local_image_load_timeout_s=30, local_image_long_side=1344,
                               local_image_model_path="")
    yield settings
    local._Worker._stop()


def test_model_sizes():
    assert local.model_size((1080, 1920)) == (768, 1344)
    assert local.model_size((1920, 1080)) == (1344, 768)
    assert local.model_size((512, 512)) == (1024, 1024)
    assert local.model_size((1080, 1920), 1024) == (576, 1024)
    assert local.model_size((1920, 1080), 1024) == (1024, 576)


def test_generate_with_and_without_references(fake_worker, tmp_path):
    provider = local.LocalImages(fake_worker)
    out = tmp_path / "shot.png"
    assert provider.generate("a girl with a kite in the rain", out, (1080, 1920), seed=5) == 0.0
    assert Image.open(out).size == (1080, 1920) and provider.last_source == "local" and provider.last_seconds == 1.5
    ref = tmp_path / "ref.png"
    Image.new("RGB", (64, 64)).save(ref)
    out2 = tmp_path / "shot2.png"
    provider.generate("the same girl on a bridge", out2, (1080, 1920), references=[ref, tmp_path / "missing.png"], seed=6)
    job = json.loads((tmp_path / "shot2.raw.png.job.json").read_text())
    assert job["refs"] == [str(ref)] and job["prompt"].startswith("Keep every character exactly")
    assert "No letters" in job["prompt"] and job["width"] == 768 and job["steps"] == 4
    with pytest.raises(RuntimeError, match="boom"):
        provider.generate("please fail", tmp_path / "x.png", (1080, 1920))
    provider.generate("still serving after an error", tmp_path / "y.png", (1080, 1920))  # same worker keeps going


def test_not_installed_or_disabled(tmp_path):
    off = SimpleNamespace(local_images_enabled=False, local_image_python=str(tmp_path / "nope"))
    assert not local.local_available(off)
    missing = SimpleNamespace(local_images_enabled=True, local_image_python=str(tmp_path / "nope"))
    assert not local.local_available(missing)
