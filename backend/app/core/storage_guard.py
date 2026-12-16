"""Checks that the storage location is mounted, writable and has room before heavy work starts.

On a Mac mini with an external SSD, an unmounted drive must pause jobs with a clear message
instead of failing halfway or silently writing gigabytes onto the internal disk.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from app.core.config import get_settings


class StorageUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class StorageStatus:
    ok: bool
    path: str
    free_gb: float | None
    message: str | None = None

    def as_dict(self) -> dict:
        body = {"ok": self.ok, "path": self.path, "free_gb": self.free_gb}
        if self.message:
            body["message"] = self.message
        return body


def _within(path: Path, parent: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(parent.resolve(strict=False))
        return True
    except ValueError:
        return False


def storage_status(settings=None) -> StorageStatus:
    settings = settings or get_settings()
    root = settings.storage_path
    volume = (settings.storage_volume or "").strip()
    if volume:
        volume_path = Path(volume)
        if not os.path.ismount(volume_path):
            return StorageStatus(False, str(root), None, f"The storage drive {volume} is not mounted. Connect it and try again.")
        if not _within(root, volume_path):
            return StorageStatus(False, str(root), None, f"STORAGE_ROOT must be inside STORAGE_VOLUME ({volume}).")
    probe = root
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        free_gb = round(shutil.disk_usage(probe).free / 1024**3, 1)
    except OSError as exc:
        return StorageStatus(False, str(root), None, f"Storage is not readable: {exc}")
    if not os.access(probe, os.W_OK):
        return StorageStatus(False, str(root), free_gb, f"Storage at {probe} is not writable.")
    if free_gb < settings.min_free_storage_gb:
        return StorageStatus(
            False, str(root), free_gb,
            f"Only {free_gb} GB free on the storage drive (minimum {settings.min_free_storage_gb} GB). Free space or clear the cache.",
        )
    return StorageStatus(True, str(root), free_gb)


def require_storage(settings=None) -> None:
    status = storage_status(settings)
    if not status.ok:
        raise StorageUnavailable(status.message or "Storage is unavailable")
