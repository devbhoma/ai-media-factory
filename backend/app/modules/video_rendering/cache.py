"""Content-addressed cache for render artifacts (voice lines, generated images, scene clips).

A cache key is a SHA-256 over everything that affects the output. When nothing changed,
re-rendering an episode reuses voice and pictures instead of paying for them again, and
editing one scene re-renders only that scene.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

CACHE_KINDS = ("voice", "images", "scenes")


def stable_hash(*parts: Any) -> str:
    digest = hashlib.sha256()
    for part in parts:
        if isinstance(part, bytes):
            digest.update(part)
        else:
            digest.update(json.dumps(part, sort_keys=True, default=str, ensure_ascii=False).encode("utf-8"))
        digest.update(b"\x1f")
    return digest.hexdigest()


def file_hash(path: Path | str | None) -> str | None:
    if not path or not Path(path).is_file():
        return None
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


@lru_cache
def engine_code_version() -> str:
    """Hash of the renderer source, so code changes invalidate cached scene clips automatically."""
    base = Path(__file__).resolve().parent
    files = sorted(
        [*base.glob("engines/*.py"), base / "lipsync.py", base / "overlays.py", base / "ffmpeg_cmds.py", base / "captions.py",
         base / "shots.py", base / "encoder.py"]
    )
    digest = hashlib.sha256()
    for path in files:
        if path.is_file():
            digest.update(path.name.encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


class ArtifactCache:
    def __init__(self, root: Path, enabled: bool = True):
        self.root = root / "cache"
        self.enabled = enabled

    def path_for(self, kind: str, key: str, suffix: str) -> Path:
        return self.root / kind / key[:2] / f"{key}{suffix}"

    def fetch(self, kind: str, key: str, suffix: str, destination: Path) -> bool:
        """Copy a cached artifact to destination. Returns False on a miss."""
        if not self.enabled:
            return False
        source = self.path_for(kind, key, suffix)
        if not source.is_file() or source.stat().st_size == 0:
            return False
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        os.utime(source)  # keep recently used entries alive during pruning
        return True

    def store(self, kind: str, key: str, suffix: str, source: Path) -> None:
        if not self.enabled or not source.is_file() or source.stat().st_size == 0:
            return
        target = self.path_for(kind, key, suffix)
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(target.suffix + ".part")
        try:
            shutil.copyfile(source, partial)
            partial.replace(target)
        except OSError:
            logger.warning("Could not store %s in the render cache", source.name)
            partial.unlink(missing_ok=True)

    def discard(self, kind: str, key: str, suffix: str) -> None:
        self.path_for(kind, key, suffix).unlink(missing_ok=True)


OLLAMA_CACHE = Path.home() / "Library" / "Caches" / "ollama" / "kv-v1"  # macOS; not part of the model


def prune_ollama_cache(folder: Path, *, max_age_hours: int, now: float | None = None) -> dict:
    """Delete the text AI's old prompt cache (*.kv). It never removes its unfinished files itself."""
    cutoff = (now or time.time()) - max_age_hours * 3600
    removed = freed = 0
    for path in folder.glob("*/*.kv") if folder.is_dir() else ():
        try:
            stat = path.lstat()
            if path.is_symlink() or stat.st_mtime >= cutoff:
                continue
            path.unlink()
        except OSError:  # Ollama removed it in the same moment
            continue
        removed += 1
        freed += stat.st_size
    return {"removed_files": removed, "freed_mb": round(freed / 1024**2, 1)}


def prune_storage(root: Path, *, cache_max_age_days: int, work_max_age_hours: int, now: float | None = None) -> dict:
    """Delete cache entries unused for cache_max_age_days and work dirs left behind by crashed renders."""
    now = now or time.time()
    removed_files = 0
    freed = 0
    cache_cutoff = now - cache_max_age_days * 86400
    cache_root = root / "cache"
    if cache_root.is_dir():
        for path in cache_root.rglob("*"):
            if path.is_file() and path.stat().st_mtime < cache_cutoff:
                freed += path.stat().st_size
                path.unlink(missing_ok=True)
                removed_files += 1
    removed_dirs = 0
    work_cutoff = now - work_max_age_hours * 3600
    work_root = root / "work"
    if work_root.is_dir():
        for path in work_root.iterdir():
            if path.is_dir() and path.stat().st_mtime < work_cutoff:
                freed += sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
                shutil.rmtree(path, ignore_errors=True)
                removed_dirs += 1
    return {"removed_files": removed_files, "removed_work_dirs": removed_dirs, "freed_mb": round(freed / 1024**2, 1)}
