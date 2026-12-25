"""Local pictures on this Mac: FLUX.2 Klein 4B (Apache-2.0) through mflux, no API key and no per-picture cost.

The model lives in its own Python environment (tools/vendor/mflux-venv) and is kept loaded in one worker
process (local_flux_worker.py) for the life of the app process, so only the first picture pays the load time.
"""

from __future__ import annotations

import json
import math
import logging
import subprocess
import threading
import time
from pathlib import Path

from app.core.config import get_settings
from app.core.gpu import GpuLock, available_memory_gb

logger = logging.getLogger(__name__)

WORKER = Path(__file__).with_name("local_flux_worker.py")
STYLE_SUFFIX = " No letters, no words, no captions, no watermark, no logo."


def local_python(settings=None) -> Path | None:
    settings = settings or get_settings()
    if settings.local_image_python:
        path = Path(settings.local_image_python)
        return path if path.is_file() else None
    default = Path(__file__).resolve().parents[4] / "tools" / "vendor" / "mflux-venv" / "bin" / "python"
    return default if default.is_file() else None


def local_available(settings=None) -> bool:
    settings = settings or get_settings()
    return bool(settings.local_images_enabled and local_python(settings))


def saved_model(settings=None) -> Path | None:
    """A copy of the model saved already quantized: it loads in a fraction of the time and memory, because
    the full-precision weights (about 16 GB with the text encoder) never have to be read and squeezed."""
    settings = settings or get_settings()
    if settings.local_image_model_path:
        path = Path(settings.local_image_model_path)
    else:
        path = (Path(__file__).resolve().parents[4] / "tools" / "vendor" / "models"
                / f"{settings.local_image_model}-q{settings.local_image_quantize}")
    return path if path.is_dir() and any(path.iterdir()) else None


def memory_problem(settings) -> str:
    """Why a local picture should not start now; empty when it can. A loaded model already has its memory."""
    if _Worker.loaded():
        return ""
    free = available_memory_gb()
    if free is not None and free < settings.local_image_min_free_gb:
        return f"only {free:.1f} GB of memory is available (needs {settings.local_image_min_free_gb:.0f} GB)"
    return ""


def model_size(size: tuple[int, int], long_side: int = 1344) -> tuple[int, int]:
    """The model's drawing size for an output size: same shape, multiples of 16, long side `long_side`."""
    w, h = size
    long_side = max(512, long_side // 16 * 16)
    if w == h:
        side = min(1024, long_side)
        return side, side
    short = max(16, math.ceil(long_side * min(w, h) / max(w, h) / 16) * 16)
    return (short, long_side) if h > w else (long_side, short)


class _Worker:
    """One loaded model per app process; requests are serialised (one picture at a time on the GPU)."""

    _lock = threading.Lock()
    _proc: subprocess.Popen | None = None
    _key: tuple | None = None
    _gpu: GpuLock | None = None
    _idle: threading.Timer | None = None

    @classmethod
    def request(cls, job: dict, *, settings) -> dict:
        with cls._lock:
            if cls._idle is not None:
                cls._idle.cancel()
            proc = cls._ensure(settings)
            assert proc.stdin and proc.stdout
            proc.stdin.write(json.dumps(job) + "\n")
            proc.stdin.flush()
            line = _readline(proc, settings.local_image_timeout_s)
            if line is None:
                cls._stop()
                raise RuntimeError(f"Local picture took longer than {settings.local_image_timeout_s} s")
            cls._unload_when_idle(getattr(settings, "local_model_idle_s", 90))
            return json.loads(line)

    @classmethod
    def _unload_when_idle(cls, seconds: float) -> None:
        """Give the memory back soon after the last picture (the saved copy loads again in seconds)."""
        timer = threading.Timer(seconds, lambda: cls.unload(only=timer))
        timer.daemon = True
        cls._idle = timer
        timer.start()

    @classmethod
    def unload(cls, only: threading.Timer | None = None) -> None:
        with cls._lock:
            if only is None or cls._idle is only:  # a newer picture restarted the clock
                cls._stop()

    @classmethod
    def loaded(cls) -> bool:
        return cls._proc is not None and cls._proc.poll() is None

    @classmethod
    def _ensure(cls, settings) -> subprocess.Popen:
        saved = saved_model(settings)
        key = (str(local_python(settings)), settings.local_image_model, settings.local_image_quantize, str(saved))
        if cls._proc is not None and cls._proc.poll() is None and cls._key == key:
            return cls._proc
        cls._stop()
        python = local_python(settings)
        if python is None:
            raise RuntimeError("The local picture model is not installed (make local-images)")
        gpu = GpuLock(getattr(settings, "gpu_lock_path", "") or None)
        gpu.acquire("drawing pictures", getattr(settings, "gpu_wait_s", 900))
        cls._gpu = gpu
        from app.integrations.ollama import unload as unload_text_model

        unload_text_model(settings)  # both models together do not fit in 16 GB
        started = time.monotonic()
        cls._proc = subprocess.Popen(
            [str(python), str(WORKER), settings.local_image_model, str(settings.local_image_quantize),
             str(saved or "")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1,
        )
        cls._key = key
        ready = _readline(cls._proc, settings.local_image_load_timeout_s)
        if not ready or not json.loads(ready).get("ready"):
            cls._stop()
            raise RuntimeError("The local picture model did not start")
        logger.info("Local picture model loaded in %.0f s", time.monotonic() - started)
        return cls._proc

    @classmethod
    def _stop(cls) -> None:
        if cls._proc is not None:
            try:
                cls._proc.kill()
            except OSError:
                pass
            cls._proc.wait()  # the memory is only free once the process is gone
        if cls._gpu is not None:
            cls._gpu.release()
        cls._proc, cls._key, cls._gpu = None, None, None


def _readline(proc: subprocess.Popen, timeout: float) -> str | None:
    """A line from the worker, skipping library chatter; None on timeout or exit."""

    box: list[str | None] = [None]

    def read() -> None:
        assert proc.stdout
        for line in proc.stdout:
            if line.lstrip().startswith("{"):
                box[0] = line
                return

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(timeout)
    return box[0]


class LocalImages:
    """Text-to-picture and picture-with-references on this Mac."""

    name = "local"
    real = True
    supports_references = True
    cost = 0.0

    def __init__(self, settings=None, on_wait=None):
        self.settings = settings or get_settings()
        self.model = self.settings.local_image_model
        self.last_source = ""
        self.last_seconds = 0.0

    def generate(self, prompt: str, out_path: Path, size: tuple[int, int] = (1080, 1920), references=None, seed=None) -> float:
        from app.modules.image_generation.service import _fit_and_save

        width, height = model_size(size, self.settings.local_image_long_side)
        raw_path = out_path.with_suffix(".raw.png")
        raw_path.unlink(missing_ok=True)  # left by a stopped render: mflux would save beside it and the old one be used
        refs = [str(Path(r)) for r in references or [] if Path(r).is_file()]
        text = " ".join(prompt.split())[:1400]
        if refs:
            text = "Keep every character exactly as in the reference pictures (same face, design, colours and clothes). " + text
        reply = _Worker.request({
            "prompt": text + STYLE_SUFFIX, "width": width, "height": height,
            "seed": int(seed if seed is not None else 0) % 2_147_483_647,
            "steps": self.settings.local_image_steps, "refs": refs, "out": str(raw_path),
        }, settings=self.settings)
        if not reply.get("ok") or not raw_path.is_file():
            raise RuntimeError(f"Local picture failed: {reply.get('error') or 'no file'}")
        _fit_and_save(raw_path.read_bytes(), out_path, size)
        raw_path.unlink(missing_ok=True)
        self.last_source = "local"
        self.last_seconds = float(reply.get("seconds") or 0.0)
        return 0.0
