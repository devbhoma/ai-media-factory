"""Nightly database backup: a compressed pg_dump in <storage>/backups, newest BACKUP_KEEP kept.

pg_dump runs on the host when it is installed; otherwise inside the Postgres container
(`docker exec`), which is how the database runs in docker-compose. SQLite (tests) is skipped.
The dump holds OAuth tokens and encrypted keys: the folder is created owner-only.
"""

from __future__ import annotations

import gzip
import logging
import shutil
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlparse

from app.core.config import get_settings
from app.core.time import utcnow

logger = logging.getLogger(__name__)
PREFIX = "media_factory_"


def _dsn_parts(url: str) -> dict:
    parsed = urlparse(url.replace("postgresql+psycopg", "postgresql", 1))
    return {
        "user": unquote(parsed.username or ""),
        "password": unquote(parsed.password or ""),
        "host": parsed.hostname or "localhost",
        "port": str(parsed.port or 5432),
        "db": (parsed.path or "/").lstrip("/"),
    }


def _docker_bin() -> str | None:
    """docker on PATH, or in ~/.local/bin (Colima installs) when a worker starts without the login shell's PATH."""
    found = shutil.which("docker")
    if found:
        return found
    local = Path.home() / ".local" / "bin" / "docker"
    return str(local) if local.is_file() else None


def _docker_container() -> str | None:
    docker = _docker_bin()
    if not docker:
        return None
    settings = get_settings()
    if settings.backup_docker_container:
        return settings.backup_docker_container
    try:
        out = subprocess.run(
            [docker, "ps", "--filter", "ancestor=postgres:16-alpine", "--format", "{{.Names}}"],
            capture_output=True, text=True, timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    names = [line.strip() for line in out.stdout.splitlines() if line.strip()]
    return names[0] if names else None


def dump_command(url: str) -> tuple[list[str], dict]:
    """The pg_dump command (host or container) and the extra environment it needs."""

    parts = _dsn_parts(url)
    host_dump = get_settings().pg_dump_bin or shutil.which("pg_dump")
    if host_dump:
        command = [host_dump, "-h", parts["host"], "-p", parts["port"], "-U", parts["user"], "--no-owner", parts["db"]]
        return command, {"PGPASSWORD": parts["password"]}
    container = _docker_container()
    if container:
        # Inside the container the server listens on its own default port.
        command = [_docker_bin() or "docker", "exec", "-e", f"PGPASSWORD={parts['password']}", container,
                   "pg_dump", "-U", parts["user"], "--no-owner", parts["db"]]
        return command, {}
    raise RuntimeError("No pg_dump found: install PostgreSQL client tools or start the database container")


def prune_backups(folder: Path, keep: int) -> list[str]:
    files = sorted(folder.glob(f"{PREFIX}*.sql.gz"), key=lambda p: p.name, reverse=True)
    removed = []
    for old in files[max(1, keep):]:
        old.unlink(missing_ok=True)
        removed.append(old.name)
    return removed


def backup_database(*, runner=subprocess.run, now=None) -> dict:
    settings = get_settings()
    if not settings.database_url.startswith("postgresql"):
        return {"skipped": "not a PostgreSQL database"}
    folder = settings.storage_path / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    stamp = (now or utcnow()).strftime("%Y%m%d_%H%M%S")
    target = folder / f"{PREFIX}{stamp}.sql.gz"
    partial = target.with_suffix(".part")
    command, env = dump_command(settings.database_url)
    import os

    result = runner(command, capture_output=True, timeout=600, env={**os.environ, **env})
    if result.returncode != 0 or not result.stdout:
        detail = (result.stderr or b"")[-400:]
        raise RuntimeError(f"pg_dump failed: {detail.decode(errors='replace') if isinstance(detail, bytes) else detail}")
    with gzip.open(partial, "wb") as handle:
        handle.write(result.stdout)
    partial.chmod(0o600)
    partial.replace(target)
    removed = prune_backups(folder, settings.backup_keep)
    info = {"file": str(target), "size_mb": round(target.stat().st_size / 1_000_000, 2), "removed": removed}
    logger.info("Database backup: %s", info)
    return info
