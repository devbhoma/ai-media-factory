"""Fresh-start cleanup: what to remove and what to keep, with a dry run first.

Kept, always:
- every episode that reached YouTube (video id, publish time or a published state) with its script, story,
  topic, assets, scene renders, publishing jobs and analytics;
- episodes waiting to publish (approved or scheduled) unless the owner includes them explicitly;
- channels, series, cast, categories, templates, accounts, keys, settings, cost history (api_usage).

Removed: every other topic, story, script, draft run and episode, and the files those episodes made.
Files in the media folders that no kept episode points to are listed as orphans (removed with the rest).

`build_report` never writes. `apply_report` deletes only when given the report's confirmation code,
which changes whenever the set of rows to remove changes, so an old approval can't delete new work.
"""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import delete, select

from app.core.config import get_settings
from app.models import (
    Asset, Episode, PublishingJob, SceneRender, Script, ScriptDraftRun, SocialPost, Story, StoryGenerationRun, TopicIdea,
    VideoAnalytics,
)
from app.models.entities import TopicCategory, TopicScore

PUBLISHED_STATES = ("uploaded_private", "unlisted", "scheduled", "public", "published")
# Finished, or on the way to YouTube: the owner decides.
PENDING_STATES = ("approved_for_upload", "qc_passed", "uploading")
PENDING_JOBS = ("pending", "queued", "scheduled", "uploading")
MEDIA_FOLDERS = ("rendered", "thumbnails", "audio", "images", "storyboards")


@dataclass
class CleanupReport:
    channel_id: str
    keep: dict = field(default_factory=dict)
    pending: list[dict] = field(default_factory=list)
    remove: dict = field(default_factory=dict)
    files: list[str] = field(default_factory=list)
    file_mb: float = 0.0
    code: str = ""

    def as_dict(self) -> dict:
        return {
            "channel_id": self.channel_id,
            "keep": self.keep,
            "pending_review": self.pending,
            "remove": {name: len(ids) for name, ids in self.remove.items()},
            "remove_ids": self.remove,
            "files": len(self.files),
            "file_mb": self.file_mb,
            "file_list": self.files,
            "confirmation_code": self.code,
        }


def _published(episode: Episode, jobs: dict) -> bool:
    return bool(
        episode.youtube_video_id or episode.published_at or episode.state in PUBLISHED_STATES
        or any(job.youtube_video_id for job in jobs.get(episode.id, []))
    )


def _pending(episode: Episode, jobs: dict) -> bool:
    return episode.state in PENDING_STATES or any(job.status in PENDING_JOBS for job in jobs.get(episode.id, []))


def _episode_files(root: Path, episode: Episode) -> list[Path]:
    paths = [Path(p) for p in (episode.video_path, episode.thumbnail_path, episode.caption_path, episode.audio_path) if p]
    paths.append(root / "images" / str(episode.id))
    paths.append(root / "thumbnails" / f"{episode.id}-short.jpg")
    return paths


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    if path.is_dir():
        return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())
    return 0


# Topics of a kept series that are still open (a backlog to make), and which stories of them to keep.
OPEN_TOPICS = ("new", "accepted", "storied", "scripted")
KEPT_STORIES = ("approved",)


def build_report(db, channel_id, *, include_pending: bool = False, root: Path | None = None,
                 keep_series: tuple = ()) -> CleanupReport:
    root = root or get_settings().storage_path
    episodes = db.scalars(select(Episode).where(Episode.channel_id == channel_id)).all()
    jobs: dict = {}
    for job in db.scalars(select(PublishingJob).where(PublishingJob.channel_id == channel_id)):
        jobs.setdefault(job.episode_id, []).append(job)

    kept_eps, pending_eps = [], []
    for episode in episodes:
        if _published(episode, jobs):
            kept_eps.append(episode)
        elif _pending(episode, jobs):
            pending_eps.append(episode)
    if not include_pending:
        kept_eps = kept_eps + pending_eps

    kept_ep_ids = {e.id for e in kept_eps}
    kept_script_ids = {e.script_id for e in kept_eps}
    kept_topic_ids = {e.topic_id for e in kept_eps}
    scripts = db.scalars(select(Script).where(Script.channel_id == channel_id)).all()
    kept_story_ids = {s.story_id for s in scripts if s.id in kept_script_ids and s.story_id}
    stories = db.scalars(select(Story).where(Story.channel_id == channel_id)).all()
    topics = db.scalars(select(TopicIdea).where(TopicIdea.channel_id == channel_id)).all()
    # A series the owner is still making: its open topics and their approved stories are the backlog.
    series_ids = {str(value) for value in keep_series}
    backlog = {t.id for t in topics if str(t.series_id or "") in series_ids and t.status in OPEN_TOPICS}
    kept_topic_ids |= backlog
    kept_story_ids |= {s.id for s in stories if s.topic_id in backlog and s.status in KEPT_STORIES}
    story_runs = db.scalars(select(StoryGenerationRun).where(StoryGenerationRun.channel_id == channel_id)).all()
    draft_runs = db.scalars(select(ScriptDraftRun).where(ScriptDraftRun.channel_id == channel_id)).all()

    remove = {
        "episodes": sorted(str(e.id) for e in episodes if e.id not in kept_ep_ids),
        "scripts": sorted(str(s.id) for s in scripts if s.id not in kept_script_ids),
        "stories": sorted(str(s.id) for s in stories if s.id not in kept_story_ids),
        "story_generation_runs": sorted(str(r.id) for r in story_runs if r.topic_id not in kept_topic_ids),
        "script_draft_runs": sorted(str(r.id) for r in draft_runs if r.script_id not in kept_script_ids),
        "topics": sorted(str(t.id) for t in topics if t.id not in kept_topic_ids),
    }

    files: list[Path] = []
    for episode in episodes:
        if episode.id not in kept_ep_ids:
            files.extend(p for p in _episode_files(root, episode) if p.exists() and _inside(p, root))
    for script in scripts:
        if script.id not in kept_script_ids:
            board = root / "storyboards" / str(script.id)
            if board.exists():
                files.append(board)
    # Orphans: media no kept episode points to (old renders of deleted rows, failed attempts).
    referenced: set[Path] = set()
    for episode in kept_eps:
        for path in _episode_files(root, episode):
            referenced.add(path.resolve())
    for script_id in kept_script_ids:
        referenced.add((root / "storyboards" / str(script_id)).resolve())
    # The media folders are shared by every channel in every workspace: another channel's files are never this
    # one's orphans, so look past the workspace scope here.
    everywhere = {"all_workspaces": True}
    for episode in db.scalars(select(Episode).where(Episode.channel_id != channel_id), execution_options=everywhere):
        for path in _episode_files(root, episode):
            referenced.add(path.resolve())
    for script_id in db.scalars(select(Script.id).where(Script.channel_id != channel_id), execution_options=everywhere):
        referenced.add((root / "storyboards" / str(script_id)).resolve())
    listed = {p.resolve() for p in files}
    for folder in MEDIA_FOLDERS:
        base = root / folder
        if not base.is_dir():
            continue
        for item in base.iterdir():
            if item.name.startswith(".") or item.resolve() in referenced or item.resolve() in listed:
                continue
            if any(_inside(ref, item) for ref in referenced if item.is_dir()):
                continue
            files.append(item)
            listed.add(item.resolve())

    report = CleanupReport(
        channel_id=str(channel_id),
        keep={
            "published_episodes": [{"id": str(e.id), "state": e.state, "youtube_video_id": e.youtube_video_id}
                                   for e in kept_eps if e not in pending_eps],
            "scripts": len(kept_script_ids), "stories": len(kept_story_ids), "topics": len(kept_topic_ids),
            "series_backlog_topics": len(backlog),
        },
        pending=[{"id": str(e.id), "state": e.state, "kept": not include_pending} for e in pending_eps],
        remove=remove,
        files=sorted(str(p) for p in files),
        file_mb=round(sum(_size(p) for p in files) / 1_000_000, 1),
    )
    digest = hashlib.sha256(repr((sorted(remove.items()), report.files)).encode()).hexdigest()
    report.code = digest[:8]
    return report


def apply_report(db, channel_id, code: str, *, include_pending: bool = False, root: Path | None = None,
                 keep_series: tuple = ()) -> dict:
    """Delete exactly what a fresh report lists, if the code matches. Rows first (one transaction), then files."""

    root = root or get_settings().storage_path
    report = build_report(db, channel_id, include_pending=include_pending, root=root, keep_series=keep_series)
    if not code or code != report.code:
        raise ValueError("Confirmation code doesn't match the current report: run the dry run again and review it")
    import uuid

    ids = {name: [uuid.UUID(value) for value in values] for name, values in report.remove.items()}
    ep = ids["episodes"]
    if ep:
        for model in (Asset, SceneRender, PublishingJob, SocialPost, VideoAnalytics):
            db.execute(delete(model).where(model.episode_id.in_(ep)))
        db.execute(delete(Episode).where(Episode.id.in_(ep)))
    if ids["script_draft_runs"]:
        db.execute(delete(ScriptDraftRun).where(ScriptDraftRun.id.in_(ids["script_draft_runs"])))
    if ids["scripts"]:
        db.execute(delete(ScriptDraftRun).where(ScriptDraftRun.script_id.in_(ids["scripts"])))
        db.execute(delete(Script).where(Script.id.in_(ids["scripts"])))
    if ids["stories"]:
        db.execute(delete(ScriptDraftRun).where(ScriptDraftRun.story_id.in_(ids["stories"])))
        db.execute(delete(Story).where(Story.id.in_(ids["stories"])))
    if ids["story_generation_runs"]:
        db.execute(delete(StoryGenerationRun).where(StoryGenerationRun.id.in_(ids["story_generation_runs"])))
    if ids["topics"]:
        topic_ids = ids["topics"]
        for model in (TopicScore, TopicCategory):
            db.execute(delete(model).where(model.topic_id.in_(topic_ids)))
        db.execute(delete(ScriptDraftRun).where(ScriptDraftRun.topic_id.in_(topic_ids)))
        db.execute(delete(StoryGenerationRun).where(StoryGenerationRun.topic_id.in_(topic_ids)))
        db.execute(delete(Story).where(Story.topic_id.in_(topic_ids)))
        db.execute(delete(Script).where(Script.topic_id.in_(topic_ids)))
        db.execute(delete(TopicIdea).where(TopicIdea.id.in_(topic_ids)))
    db.commit()

    freed = 0
    for name in report.files:
        path = Path(name)
        if not _inside(path, root):
            continue
        freed += _size(path)
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)
    return {"removed": {k: len(v) for k, v in ids.items()}, "freed_mb": round(freed / 1_000_000, 1)}


__all__ = ["build_report", "apply_report", "CleanupReport"]
