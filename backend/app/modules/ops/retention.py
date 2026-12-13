"""Disk retention for published videos.

After a video has been on YouTube for `published_asset_retention_days`, its intermediate narration
audio and generated scene images are deleted. The final MP4, thumbnail and captions are kept so the
episode can still be previewed or re-uploaded. Re-rendering regenerates the deleted pieces.
"""

import logging
import shutil
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from app.core.config import get_settings
from app.core.time import utcnow
from app.models import Episode

logger = logging.getLogger(__name__)
PUBLISHED_STATES = ("uploaded_private", "unlisted", "scheduled", "public")


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def prune_published_assets(db, now=None) -> dict:
    settings = get_settings()
    root = settings.storage_path
    cutoff = (now or utcnow()) - timedelta(days=settings.published_asset_retention_days)
    freed = 0
    episodes = 0
    rows = db.scalars(
        select(Episode).where(
            Episode.state.in_(PUBLISHED_STATES),
            Episode.published_at.is_not(None),
            Episode.published_at < cutoff,
        )
    ).all()
    for episode in rows:
        touched = False
        if episode.audio_path:
            audio = Path(episode.audio_path)
            if audio.is_file() and _inside(audio, root):
                freed += audio.stat().st_size
                audio.unlink()
                touched = True
            episode.audio_path = None
        images = root / "images" / str(episode.id)
        if images.is_dir():
            freed += sum(item.stat().st_size for item in images.rglob("*") if item.is_file())
            shutil.rmtree(images, ignore_errors=True)
            touched = True
        episodes += int(touched)
    db.commit()
    result = {"episodes": episodes, "freed_mb": round(freed / 1_000_000, 1)}
    if episodes:
        logger.info("Published asset retention: %s", result)
    return result
