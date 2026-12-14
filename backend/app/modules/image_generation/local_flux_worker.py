"""Local picture worker: FLUX.2 Klein 4B on Apple Silicon (mflux / MLX), kept loaded between pictures.

Runs inside its own Python environment (tools/vendor/mflux-venv), so it imports nothing from the app.
Protocol: one JSON request per line on stdin, one JSON reply per line on stdout.

    {"prompt": "...", "width": 768, "height": 1344, "seed": 7, "steps": 4, "refs": ["a.png"], "out": "x.png"}
    -> {"ok": true, "seconds": 21.4}  or  {"ok": false, "error": "..."}

Reference pictures (up to 4) keep a character's design; without them it is plain text-to-image.
"""

import json
import sys
import time
from pathlib import Path


def main() -> None:
    model_name = sys.argv[1] if len(sys.argv) > 1 else "flux2-klein-4b"
    quantize = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    from mflux.models.common.config.model_config import ModelConfig
    from mflux.models.flux2.variants import Flux2KleinEdit

    config = ModelConfig.from_name(model_name) if hasattr(ModelConfig, "from_name") else getattr(
        ModelConfig, model_name.replace("-", "_"))()
    model = Flux2KleinEdit(model_config=config, quantize=quantize)
    print(json.dumps({"ready": True, "model": model_name, "quantize": quantize}), flush=True)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        started = time.monotonic()
        try:
            job = json.loads(line)
            refs = [Path(p) for p in job.get("refs") or [] if Path(p).is_file()][:4]
            image = model.generate_image(
                seed=int(job.get("seed") or 0),
                prompt=str(job["prompt"]),
                width=int(job.get("width") or 768),
                height=int(job.get("height") or 1344),
                guidance=1.0,
                image_paths=refs,
                num_inference_steps=int(job.get("steps") or 4),
                scheduler="flow_match_euler_discrete",
            )
            image.save(path=str(job["out"]), export_json_metadata=False)
            reply = {"ok": True, "seconds": round(time.monotonic() - started, 1)}
        except Exception as exc:  # report and keep serving
            reply = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:400]}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
