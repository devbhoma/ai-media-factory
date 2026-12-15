"""Local picture worker: FLUX.2 Klein 4B on Apple Silicon (mflux / MLX), kept loaded between pictures.

Runs inside its own Python environment (tools/vendor/mflux-venv), so it imports nothing from the app.
Protocol: one JSON request per line on stdin, one JSON reply per line on stdout.

    {"prompt": "...", "width": 768, "height": 1344, "seed": 7, "steps": 4, "refs": ["a.png"], "out": "x.png"}
    -> {"ok": true, "seconds": 21.4}  or  {"ok": false, "error": "..."}

Reference pictures (up to 4) keep a character's design; without them it is plain text-to-image.
"""

import json
import sys
import tempfile
import time
from pathlib import Path

# The model attends over the reference pictures' pixels as well as the new picture's, so a full-size
# reference roughly doubles the work and memory of each step. A third of a megapixel keeps a character's
# face, hair and clothes recognisable at a fraction of the cost.
REFERENCE_AREA = 576 * 576


def small_references(paths: list[Path], folder: Path) -> list[str]:
    from PIL import Image

    out = []
    for index, path in enumerate(paths):
        with Image.open(path) as image:
            image = image.convert("RGB")
            scale = min(1.0, (REFERENCE_AREA / (image.width * image.height)) ** 0.5)
            width = max(16, int(image.width * scale) // 16 * 16)
            height = max(16, int(image.height * scale) // 16 * 16)
            target = folder / f"ref{index}.png"
            image.resize((width, height), Image.LANCZOS).save(target)
        out.append(str(target))
    return out


def main() -> None:
    model_name = sys.argv[1] if len(sys.argv) > 1 else "flux2-klein-4b"
    quantize = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    saved = sys.argv[3] if len(sys.argv) > 3 and sys.argv[3] else None  # already quantized on disk
    import mlx.core as mx
    from mflux.models.common.config.model_config import ModelConfig

    # MLX keeps freed GPU buffers for reuse. Reference pictures change the shapes from job to job, so
    # that cache only grows and pushes a 16 GB Mac into swap. Keep it small and empty it after each job.
    mx.set_cache_limit(1 << 30)
    from mflux.models.flux2.variants import Flux2Klein, Flux2KleinEdit

    # One loaded model serves both kinds of picture. The edit model needs at least one reference, so a
    # text-only picture runs the same loaded weights as the text-to-image class for that one call.
    def text_to_image(model, **kwargs):
        model.__class__ = Flux2Klein
        try:
            return model.generate_image(**kwargs)
        finally:
            model.__class__ = Flux2KleinEdit

    config = ModelConfig.from_name(model_name) if hasattr(ModelConfig, "from_name") else getattr(
        ModelConfig, model_name.replace("-", "_"))()
    model = Flux2KleinEdit(model_config=config, quantize=None if saved else quantize, model_path=saved)
    print(json.dumps({"ready": True, "model": model_name, "quantize": quantize}), flush=True)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        started = time.monotonic()
        try:
            job = json.loads(line)
            refs = [Path(p) for p in job.get("refs") or [] if Path(p).is_file()][:4]
            common = dict(
                seed=int(job.get("seed") or 0),
                prompt=str(job["prompt"]),
                width=int(job.get("width") or 768),
                height=int(job.get("height") or 1344),
                guidance=1.0,
                num_inference_steps=int(job.get("steps") or 4),
                scheduler="flow_match_euler_discrete",
            )
            if refs:
                with tempfile.TemporaryDirectory() as folder:
                    image = model.generate_image(image_paths=small_references(refs, Path(folder)), **common)
            else:
                image = text_to_image(model, **common)
            image.save(path=str(job["out"]), export_json_metadata=False)
            reply = {"ok": True, "seconds": round(time.monotonic() - started, 1),
                     "peak_gb": round(mx.get_peak_memory() / 1e9, 1)}
        except Exception as exc:  # report and keep serving
            reply = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:400]}
        mx.clear_cache()
        mx.reset_peak_memory()
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
