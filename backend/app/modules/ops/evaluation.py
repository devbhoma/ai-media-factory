"""Test set: the same scripts, looked at the same way, after every change.

A run writes into <storage>/eval/<run>/:
- <script>-storyboard.jpg: every planned shot (same engine and shot plan as the render), in order;
- <script>-video.jpg: 12 frames from the finished video, when the episode has one;
- ratings.json: one entry per script for a 1-5 human score and notes (filled in by hand);
- summary.json: shots, scenes, undrawn things, picture-check scores per script.

`compare_runs` reads every run's ratings, so before/after is one table.
The test set itself is <storage>/eval/testset.json: {"scripts": ["<script id>", ...]}.
"""

from __future__ import annotations

import json
import subprocess
import uuid
from pathlib import Path

from PIL import Image, ImageDraw
from sqlalchemy import select

from app.core.config import ensure_storage, get_settings
from app.core.time import utcnow
from app.models import Episode, Script

SHEET_COLS = 6
TILE_W, TILE_H = 180, 320


def eval_root() -> Path:
    folder = ensure_storage() / "eval"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def load_testset() -> list[str]:
    path = eval_root() / "testset.json"
    if not path.is_file():
        return []
    return [str(item) for item in json.loads(path.read_text(encoding="utf-8")).get("scripts", [])]


def save_testset(script_ids: list[str]) -> Path:
    path = eval_root() / "testset.json"
    path.write_text(json.dumps({"scripts": [str(uuid.UUID(s)) for s in script_ids]}, indent=2), encoding="utf-8")
    return path


def contact_sheet(pictures: list[Path], out: Path, *, cols: int = SHEET_COLS, labels: list[str] | None = None) -> Path | None:
    tiles = [p for p in pictures if p and Path(p).is_file()]
    if not tiles:
        return None
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * TILE_W, rows * (TILE_H + 18)), (18, 20, 26))
    draw = ImageDraw.Draw(sheet)
    for i, path in enumerate(tiles):
        with Image.open(path) as img:
            tile = img.convert("RGB")
            tile.thumbnail((TILE_W, TILE_H))
        x, y = (i % cols) * TILE_W, (i // cols) * (TILE_H + 18)
        sheet.paste(tile, (x + (TILE_W - tile.width) // 2, y))
        label = labels[i] if labels and i < len(labels) else str(i + 1)
        draw.text((x + 4, y + TILE_H + 3), label[:28], fill=(220, 224, 232))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, format="JPEG", quality=85)
    return out


def video_frames(video: Path, folder: Path, count: int = 12) -> list[Path]:
    settings = get_settings()
    from app.modules.video_rendering.probe import probe_duration

    try:
        duration = probe_duration(settings.resolved_ffprobe, video)
    except Exception:
        return []
    frames = []
    for i in range(count):
        at = duration * (i + 0.5) / count
        out = folder / f"frame-{i:02d}.jpg"
        try:
            subprocess.run([settings.resolved_ffmpeg, "-y", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", str(video),
                            "-frames:v", "1", "-vf", f"scale={TILE_W}:-2", str(out)], check=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return frames
        frames.append(out)
    return frames


def run_eval(db, script_ids: list[str] | None = None, *, label: str = "") -> dict:
    from app.modules.video_rendering.storyboard import build_storyboard, storyboard_dir

    ids = script_ids or load_testset()
    if not ids:
        raise ValueError("No test set: pass script ids or save some with --set")
    name = utcnow().strftime("%Y%m%d-%H%M") + (f"-{label}" if label else "")
    folder = eval_root() / name
    folder.mkdir(parents=True, exist_ok=True)
    ratings, summary = {}, {}
    for raw in ids:
        script = db.get(Script, uuid.UUID(raw))
        if script is None:
            summary[raw] = {"error": "script not found"}
            continue
        entry: dict = {"title": script.title}
        try:
            board = build_storyboard(db, script.id)
            pictures, labels = [], []
            for scene in board["scenes"]:
                for shot in scene["shots"]:
                    if shot["picture"]:
                        pictures.append(storyboard_dir(script.id) / shot["picture"])
                        labels.append(f"{scene['index'] + 1}.{shot['kind']}")
            contact_sheet(pictures, folder / f"{raw[:8]}-storyboard.jpg", labels=labels)
            entry.update({
                "scenes": len(board["scenes"]), "shots": len(pictures), "duration_s": board["duration_s"],
                "undrawn": sorted({item for scene in board["scenes"] for item in scene["undrawn"]}),
                "video_type": board["video_type"],
            })
        except Exception as exc:  # one broken script must not stop the run
            entry["storyboard_error"] = str(exc)[:300]
        episode = db.scalars(select(Episode).where(Episode.script_id == script.id)).first()
        if episode and episode.video_path and Path(episode.video_path).is_file():
            tmp = folder / f"{raw[:8]}-frames"
            tmp.mkdir(exist_ok=True)
            frames = video_frames(Path(episode.video_path), tmp)
            if contact_sheet(frames, folder / f"{raw[:8]}-video.jpg"):
                entry["video_sheet"] = True
            checks = (episode.qc_report or {}).get("picture_checks") or []
            if checks:
                scores = [c.get("score", 0) for c in checks if isinstance(c, dict)]
                entry["picture_check_avg"] = round(sum(scores) / len(scores), 1) if scores else None
                entry["picture_check_pass"] = sum(1 for c in checks if c.get("passed")) / len(checks)
        summary[raw] = entry
        ratings[raw] = {"title": entry.get("title", ""), "rating": None, "notes": ""}
    (folder / "ratings.json").write_text(json.dumps(ratings, ensure_ascii=False, indent=2), encoding="utf-8")
    (folder / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"run": name, "folder": str(folder), "scripts": summary}


def compare_runs() -> list[dict]:
    rows = []
    for folder in sorted(p for p in eval_root().iterdir() if p.is_dir()):
        path = folder / "ratings.json"
        if not path.is_file():
            continue
        ratings = json.loads(path.read_text(encoding="utf-8"))
        scores = [v["rating"] for v in ratings.values() if isinstance(v.get("rating"), (int, float))]
        rows.append({"run": folder.name, "rated": len(scores), "of": len(ratings),
                     "average": round(sum(scores) / len(scores), 2) if scores else None})
    return rows
