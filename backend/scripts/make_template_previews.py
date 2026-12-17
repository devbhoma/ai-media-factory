"""Make the preview pictures of the built-in video templates (shipped with the app; commit them).

Pictures come from the local FLUX model, so making all of them takes a few minutes.

    cd backend && ../.venv/bin/python -m scripts.make_template_previews [slug ...] [--force]

Writes app/modules/templates/builtin/previews/<slug>.jpg (432x768, 9:16).
"""

from __future__ import annotations

import sys
from pathlib import Path

from app.modules.templates.previews import OUT, draw_preview, sample_for
from app.modules.templates.service import builtin as builtin_template
from app.modules.templates.service import load_builtins
from app.modules.templates.spec import TemplateSpec


def make(slug: str, force: bool = False) -> Path | None:
    out = OUT / f"{slug}.jpg"
    if out.is_file() and not force:
        return None
    item = builtin_template(slug)
    if item is None:
        raise SystemExit(f"No built-in template {slug!r}")
    return draw_preview(item["engine"], TemplateSpec.model_validate(item["spec"]), sample_for(slug, item["engine"]), out)


def main(argv: list[str]) -> None:
    force = "--force" in argv
    slugs = [a for a in argv if not a.startswith("--")] or sorted(item["slug"] for item in load_builtins())
    for slug in slugs:
        made = make(slug, force)
        print(f"{slug}: {made or 'kept (use --force to remake)'}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
