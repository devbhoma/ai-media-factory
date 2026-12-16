"""Score scripts before rendering, to compare pipelines and track progress across phases.

Usage (from backend/):
    ../.venv/bin/python -m scripts.eval_scripts --latest 10           # newest scripts in the database
    ../.venv/bin/python -m scripts.eval_scripts path/to/script.json   # exported script payloads
    ../.venv/bin/python -m scripts.eval_scripts --latest 10 --json > baseline.json

Metrics (higher is better unless noted):
    scenes, planned_s          size of the story
    characters / on_screen     cast defined vs. cast that appears as animated actors
    speakers / dialogue_lines  characters with their own voice lines (enhanced pipeline)
    align_script               scene-to-narration mapping as written by the model (0-100)
    align_final                same after the scene director fills gaps (0-100)
    entity_coverage            share of objects/vehicles/places named in narration that are on screen
    consistency                character consistency score (0-100)
    voices                     distinct voices the enhanced pipeline would use
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.core.config import get_settings
from app.modules.video_rendering.scene_validator import validate_scene_spec
from app.modules.video_types import resolve_video_type
from app.modules.video_types.scene_director import build_story_blueprint
from app.modules.video_types.story_planner import plan_story_assets, validate_character_consistency
from app.modules.voice_generation.performance import plan_episode_voice, resolve_provider
from app.schemas.script import ScriptPayload


def score(payload: dict, *, voice_provider: str = "auto") -> dict:
    parsed = ScriptPayload.model_validate(payload)
    video_type = resolve_video_type(parsed.video_type, series=parsed.series, title=parsed.title)
    raw = [validate_scene_spec(parsed, i, video_type) for i in range(len(parsed.scenes))]
    planned = plan_story_assets(parsed, video_type)
    final_payload, _ = build_story_blueprint(planned, video_type)
    final = [validate_scene_spec(final_payload, i, video_type) for i in range(len(final_payload.scenes))]
    consistency = validate_character_consistency(final_payload, video_type)
    settings = get_settings()
    language = final_payload.spoken_language
    provider = resolve_provider(voice_provider, language, settings)
    plans = plan_episode_voice(final_payload, provider=provider, language=language, settings=settings)
    cast_ids = {c.id for c in final_payload.characters}
    speakers = {line.speaker for plan in plans for line in plan.lines if line.speaker in cast_ids}
    on_screen = {a.character_id for s in final_payload.scenes for a in s.actors}
    mean = lambda xs: round(sum(xs) / max(1, len(xs)), 1)  # noqa: E731
    return {
        "title": final_payload.title[:48],
        "video_type": video_type,
        "scenes": len(final_payload.scenes),
        "planned_s": round(sum(s.duration_seconds for s in final_payload.scenes), 1),
        "characters": len(cast_ids),
        "on_screen": len(on_screen & cast_ids),
        "speakers": len(speakers),
        "dialogue_lines": sum(1 for plan in plans for line in plan.lines if line.speaker in cast_ids),
        "align_script": mean([r["score"] for r in raw]),
        "align_final": mean([r["score"] for r in final]),
        "entity_coverage": round(mean([r["entity_coverage"] * 100 for r in final]) / 100, 2),
        "consistency": consistency["score"],
        "voices": len({line.voice_name for plan in plans for line in plan.lines}),
        "issues": sum(len(r["issues"]) for r in final),
    }


def _load_db(latest: int) -> list[tuple[str, dict]]:
    from sqlalchemy import select

    from app.core.db import get_session, init_engine
    from app.models import Script

    init_engine()
    with get_session() as db:
        rows = db.scalars(select(Script).order_by(Script.created_at.desc()).limit(latest)).all()
        return [(str(row.id), row.payload) for row in rows]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*", type=Path, help="JSON script payload files")
    parser.add_argument("--latest", type=int, default=0, help="score the N newest scripts in the database")
    parser.add_argument("--voice-provider", default="auto")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    args = parser.parse_args(argv)
    items = [(str(f), json.loads(f.read_text(encoding="utf-8"))) for f in args.files]
    if args.latest:
        items += _load_db(args.latest)
    if not items:
        parser.error("give JSON files or --latest N")
    results = []
    for name, payload in items:
        try:
            results.append({"id": name, **score(payload, voice_provider=args.voice_provider)})
        except Exception as exc:  # a broken script should not hide the others' scores
            results.append({"id": name, "error": str(exc)[:200]})
    if args.json:
        json.dump(results, sys.stdout, indent=2, ensure_ascii=False)
        print()
        return 0
    columns = ["title", "scenes", "planned_s", "characters", "on_screen", "speakers", "dialogue_lines",
               "align_script", "align_final", "entity_coverage", "consistency", "voices", "issues"]
    widths = {c: max(len(c), *(len(str(r.get(c, ""))) for r in results)) for c in columns}
    print("  ".join(c.ljust(widths[c]) for c in columns))
    for r in results:
        if "error" in r:
            print(f"{r['id']}: ERROR {r['error']}")
        else:
            print("  ".join(str(r.get(c, "")).ljust(widths[c]) for c in columns))
    ok = [r for r in results if "error" not in r]
    if len(ok) > 1:
        avg = {c: round(sum(float(r[c]) for r in ok) / len(ok), 2) for c in columns[1:]}
        print("  ".join(["AVERAGE".ljust(widths["title"])] + [str(avg[c]).ljust(widths[c]) for c in columns[1:]]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
