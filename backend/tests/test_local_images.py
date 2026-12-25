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
                               local_image_model_path="", local_image_min_free_gb=0,
                               gpu_lock_path=str(tmp_path / "gpu.lock"), gpu_wait_s=0.6, local_model_idle_s=60)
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


def test_the_model_unloads_when_idle_and_lets_others_in(fake_worker, tmp_path):


    from app.core.gpu import GpuBusy, GpuLock

    provider = local.LocalImages(fake_worker)
    provider.generate("a kite", tmp_path / "a.png", (512, 512))
    other = GpuLock(fake_worker.gpu_lock_path)
    with pytest.raises(GpuBusy, match="drawing pictures"):
        other.acquire("writing", 0)
    fake_worker.local_model_idle_s = 0.1
    provider.generate("a kite again", tmp_path / "b.png", (512, 512))
    other.acquire("writing", 5)
    assert not local._Worker.loaded()
    with pytest.raises(GpuBusy):
        provider.generate("must wait", tmp_path / "c.png", (512, 512))
    other.release()
    provider.generate("free again", tmp_path / "d.png", (512, 512))



class _Gemini:
    model = "g"
    last_source = "gemini"

    def generate(self, prompt, out_path, size=(1080, 1920), references=None, seed=None):
        Image.new("RGB", (9, 16)).save(out_path)
        return 0.03


def test_local_first_uses_gemini_only_when_the_mac_cannot(fake_worker, tmp_path, monkeypatch):
    from app.modules.image_generation.service import LocalFirstImages

    provider = LocalFirstImages(local.LocalImages(fake_worker), _Gemini(), fake_worker)
    assert provider.generate("a kite", tmp_path / "a.png", (512, 512)) == 0 and provider.last_source == "local"
    assert provider.generate("please fail", tmp_path / "b.png", (512, 512)) == 0.03 and provider.last_source == "gemini"
    local._Worker._stop()
    fake_worker.local_image_min_free_gb = 6
    monkeypatch.setattr(local, "available_memory_gb", lambda: 2.0)
    assert provider.generate("a kite", tmp_path / "c.png", (512, 512)) == 0.03
    alone = LocalFirstImages(local.LocalImages(fake_worker), None, fake_worker)
    with pytest.raises(RuntimeError, match="boom"):
        alone.generate("please fail", tmp_path / "d.png", (512, 512))


def test_a_show_can_have_its_own_picture_source():
    from app.modules.image_generation.service import picture_source

    channel = SimpleNamespace(id=1, image_provider="illustrated")
    assert picture_source(channel, SimpleNamespace(image_provider=None)) is channel
    assert picture_source(channel, SimpleNamespace(image_provider="local")).image_provider == "local"


def test_a_leftover_from_a_stopped_render_is_not_used(fake_worker, tmp_path):
    left = tmp_path / "a.raw.png"
    left.write_bytes(b"old")
    local.LocalImages(fake_worker).generate("boat", tmp_path / "a.png", (512, 512))
    assert Image.open(tmp_path / "a.png").size == (512, 512) and not left.exists()
    assert json.loads((tmp_path / "a.raw.png.job.json").read_text())["prompt"].startswith("boat")
