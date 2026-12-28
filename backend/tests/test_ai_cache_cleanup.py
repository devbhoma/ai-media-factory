"""The text AI's prompt cache is cleaned: only old *.kv files, nothing else."""

import os
import time

from app.modules.video_rendering.cache import prune_ollama_cache
from app.modules.work.handlers import PERIODIC
from app.workers.celery_app import celery_app


def test_only_old_cache_files_are_deleted(tmp_path):
    space = tmp_path / "kv-v1" / "model"
    space.mkdir(parents=True)
    now = time.time()
    for name, hours in ((".pending-1.kv", 7), ("done.kv", 9), (".pending-2.kv", 1), (".active", 99), ("notes.txt", 99)):
        (space / name).write_bytes(b"x" * 1024)
        os.utime(space / name, (now - hours * 3600,) * 2)
    assert prune_ollama_cache(tmp_path / "kv-v1", max_age_hours=6, now=now)["removed_files"] == 2
    assert sorted(path.name for path in space.iterdir()) == [".active", ".pending-2.kv", "notes.txt"]


def test_a_missing_folder_is_fine(tmp_path):
    assert prune_ollama_cache(tmp_path / "none", max_age_hours=6) == {"removed_files": 0, "freed_mb": 0.0}


def test_the_job_is_scheduled_and_has_a_name():
    entry = celery_app.conf.beat_schedule["ai-cache-cleanup"]
    assert entry["task"] == "app.workers.tasks.prune_ai_cache" and "ai-cache-cleanup" in PERIODIC
