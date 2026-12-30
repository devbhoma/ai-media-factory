"""Back published videos up to Google Drive, then free the disk.

Every night, each video that is on YouTube and still on disk is uploaded to a Drive folder named
"<channel name> - video backups". The app only gets the drive.file permission, so it can see the
files it made and nothing else in the Drive.

A local video is deleted only when all of these are true:
- the episode is public on YouTube;
- Drive holds a copy whose MD5 matches the local file;
- it has been public for `local_video_keep_days`, which leaves time to fix and re-upload;
- it does not still have to go to Facebook or Instagram by itself (publishing/social_auto.py).

Videos of rejected episodes are deleted after `rejected_video_keep_days`, with no backup, because
they were thrown away on purpose. Their narration and scene pictures go with them.

The thumbnail and captions stay on disk: they are small, and the episode page uses them.
"""

import hashlib
import logging
import shutil
from datetime import timedelta
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import issue_token
from app.core.time import as_utc, utcnow
from app.models import Asset, Channel, Episode, OAuthCredential

logger = logging.getLogger(__name__)

PROVIDER = "google_drive"
DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive.file"]
ASSET_KIND = "drive_backup"
ON_YOUTUBE = ("uploaded_private", "unlisted", "scheduled", "public")
FOLDER_MIME = "application/vnd.google-apps.folder"


# ---- connection ---------------------------------------------------------------------------------

def drive_authorization_url(channel_id: str) -> str:
    from app.modules.publishing.oauth import build_flow

    flow = build_flow(DRIVE_SCOPES)
    url, _state = flow.authorization_url(
        access_type="offline",
        prompt="consent select_account",
        state=issue_token(f"gd:{channel_id}", get_settings().auth_secret, ttl_seconds=600),
    )
    return url


def save_drive_token(db, channel_id, credentials: Credentials) -> OAuthCredential:
    row = _credential_row(db, channel_id)
    if row is None:
        row = OAuthCredential(channel_id=channel_id, provider=PROVIDER, access_token="")
        db.add(row)
    row.access_token = credentials.token or ""
    if credentials.refresh_token:
        row.refresh_token = credentials.refresh_token
    expiry = credentials.expiry
    if expiry is not None and expiry.tzinfo is None:
        from datetime import timezone

        expiry = expiry.replace(tzinfo=timezone.utc)
    row.token_expiry = expiry
    row.scopes = list(credentials.scopes or DRIVE_SCOPES)
    row.updated_at = utcnow()
    db.commit()
    return row


def _credential_row(db, channel_id) -> OAuthCredential | None:
    return db.scalars(
        select(OAuthCredential).where(OAuthCredential.channel_id == channel_id, OAuthCredential.provider == PROVIDER)
    ).first()


def drive_connected(db, channel_id) -> bool:
    row = _credential_row(db, channel_id)
    return bool(row and row.refresh_token)


def _drive_service(db, channel_id):
    from googleapiclient.discovery import build

    row = _credential_row(db, channel_id)
    if row is None or not row.refresh_token:
        raise AppError("Connect Google Drive in Settings to back videos up", 400)
    settings = get_settings()
    credentials = Credentials(
        token=row.access_token,
        refresh_token=row.refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=settings.youtube_client_id,
        client_secret=settings.youtube_client_secret,
        scopes=row.scopes or DRIVE_SCOPES,
    )
    expiry = as_utc(row.token_expiry)
    if expiry is not None:
        credentials.expiry = expiry.replace(tzinfo=None)
    if credentials.expired:
        try:
            credentials.refresh(Request())
        except RefreshError as exc:
            raise AppError("Google Drive sign-in expired. Reconnect Google Drive in Settings.", 409) from exc
        save_drive_token(db, channel_id, credentials)
    return build("drive", "v3", credentials=credentials, cache_discovery=False)


# ---- backup -------------------------------------------------------------------------------------

def _md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _backup_asset(db, episode_id) -> Asset | None:
    return db.scalars(select(Asset).where(Asset.episode_id == episode_id, Asset.kind == ASSET_KIND)).first()


def backup_of(db, episode_id) -> Asset | None:
    return _backup_asset(db, episode_id)


def restore(db, episode: Episode) -> Path:
    """Bring a video back from Drive to where it was. The nightly clearing removes it again."""
    from googleapiclient.http import MediaIoBaseDownload

    from app.core.storage_guard import storage_status

    root, asset = get_settings().storage_path, _backup_asset(db, episode.id)
    if asset is None:
        raise AppError("There is no copy of this video in Google Drive", 404)
    disk = storage_status()
    if not disk.ok:
        raise AppError(disk.message or "There is no room for the video", 409)
    path = Path(episode.video_path).resolve() if episode.video_path else root / "rendered" / f"{episode.id}.mp4"
    if root.resolve() not in path.resolve().parents:
        path = root / "rendered" / f"{episode.id}.mp4"
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    request = _drive_service(db, episode.channel_id).files().get_media(fileId=asset.path)
    try:
        with part.open("wb") as handle:
            download, done = MediaIoBaseDownload(handle, request, chunksize=8 * 1024 * 1024), False
            while not done:
                _status, done = download.next_chunk()
        if _md5(part) != (asset.details or {}).get("md5"):
            raise RuntimeError("The file from Google Drive is not the one that was saved")
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)
    if episode.video_path != str(path):
        episode.video_path = str(path)
        db.commit()
    return path


def _folder_id(service, channel: Channel) -> str:
    name = f"{channel.name} - video backups".replace("'", "")
    found = service.files().list(
        q=f"name = '{name}' and mimeType = '{FOLDER_MIME}' and trashed = false",
        spaces="drive", fields="files(id)", pageSize=1,
    ).execute().get("files", [])
    if found:
        return found[0]["id"]
    return service.files().create(body={"name": name, "mimeType": FOLDER_MIME}, fields="id").execute()["id"]


def _file_name(episode: Episode, title: str | None) -> str:
    day = as_utc(episode.published_at or episode.created_at).strftime("%Y-%m-%d")
    clean = "".join(ch for ch in (title or "video") if ch not in '\\/:*?"<>|').strip()[:80]
    return f"{day} {clean} [{episode.youtube_video_id or episode.id}].mp4"


def _local_video(episode: Episode, root: Path) -> Path | None:
    if not episode.video_path:
        return None
    path = Path(episode.video_path).resolve()
    if root.resolve() not in path.parents or not path.is_file():
        return None
    return path


def backup_channel_videos(db, channel: Channel, *, limit: int | None = None) -> dict:
    """Upload every video that is on YouTube, on disk, and not yet on Drive."""
    from googleapiclient.http import MediaFileUpload

    from app.models import Script

    root = get_settings().storage_path
    episodes = db.scalars(
        select(Episode).where(
            Episode.channel_id == channel.id,
            Episode.state.in_(ON_YOUTUBE),
            Episode.youtube_video_id.is_not(None),
        ).order_by(Episode.published_at)
    ).all()
    todo = []
    for episode in episodes:
        local = _local_video(episode, root)
        if local is None or _backup_asset(db, episode.id) is not None:
            continue
        todo.append((episode, local))
    if limit is not None:
        todo = todo[:limit]
    if not todo:
        return {"uploaded": 0, "failed": 0}

    service = _drive_service(db, channel.id)
    folder = _folder_id(service, channel)
    uploaded = failed = 0
    for episode, local in todo:
        script = db.get(Script, episode.script_id)
        local_md5 = _md5(local)
        try:
            media = MediaFileUpload(str(local), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
            request = service.files().create(
                body={"name": _file_name(episode, script.title if script else None), "parents": [folder],
                      "description": f"https://youtube.com/shorts/{episode.youtube_video_id}"},
                media_body=media,
                fields="id, md5Checksum, size, webViewLink",
            )
            response = None
            while response is None:
                _status, response = request.next_chunk()
        except Exception as exc:  # one bad upload must not stop the rest
            logger.warning("Drive backup failed for episode %s: %s", episode.id, exc)
            failed += 1
            continue
        if response.get("md5Checksum") != local_md5:
            logger.warning("Drive copy of episode %s does not match the local file; removing it", episode.id)
            service.files().delete(fileId=response["id"]).execute()
            failed += 1
            continue
        db.add(Asset(
            episode_id=episode.id, kind=ASSET_KIND, path=response["id"],
            details={"md5": local_md5, "size": int(response.get("size") or 0),
                     "link": response.get("webViewLink"), "backed_up_at": utcnow().isoformat()},
        ))
        db.commit()
        uploaded += 1
    return {"uploaded": uploaded, "failed": failed}


# ---- clearing the disk --------------------------------------------------------------------------

def _remove(path: Path) -> int:
    if path.is_file():
        size = path.stat().st_size
        path.unlink()
        return size
    if path.is_dir():
        size = sum(item.stat().st_size for item in path.rglob("*") if item.is_file())
        shutil.rmtree(path, ignore_errors=True)
        return size
    return 0


def clear_local_videos(db, channel_id=None, now=None) -> dict:
    from app.modules.publishing.social_auto import keep_file

    settings = get_settings()
    root = settings.storage_path
    now = now or utcnow()
    freed = 0
    cleared = rejected = 0

    query = select(Episode).where(Episode.state == "public", Episode.published_at.is_not(None),
                                  Episode.published_at < now - timedelta(days=settings.local_video_keep_days))
    if channel_id is not None:
        query = query.where(Episode.channel_id == channel_id)
    for episode in db.scalars(query).all():
        local = _local_video(episode, root)
        backup = _backup_asset(db, episode.id)
        if local is None or backup is None or keep_file(db, episode, now):
            continue
        if backup.details.get("md5") != _md5(local):
            continue  # the file changed after the backup; keep it until it is backed up again
        freed += _remove(local)
        cleared += 1

    query = select(Episode).where(Episode.state == "rejected",
                                  Episode.updated_at < now - timedelta(days=settings.rejected_video_keep_days))
    if channel_id is not None:
        query = query.where(Episode.channel_id == channel_id)
    for episode in db.scalars(query).all():
        touched = 0
        local = _local_video(episode, root)
        if local is not None:
            touched += _remove(local)
        if episode.audio_path:
            audio = Path(episode.audio_path).resolve()
            if root.resolve() in audio.parents:
                touched += _remove(audio)
            episode.audio_path = None
        touched += _remove(root / "images" / str(episode.id))
        if touched:
            freed += touched
            rejected += 1
    db.commit()
    return {"cleared": cleared, "rejected_cleared": rejected, "freed_mb": round(freed / 1_000_000, 1)}


def backup_status(db, channel: Channel) -> dict:
    root = get_settings().storage_path
    on_disk = backed_up = 0
    disk_bytes = 0
    for episode in db.scalars(select(Episode).where(Episode.channel_id == channel.id)).all():
        local = _local_video(episode, root)
        if local is not None:
            on_disk += 1
            disk_bytes += local.stat().st_size
        if _backup_asset(db, episode.id) is not None:
            backed_up += 1
    settings = get_settings()
    return {
        "connected": drive_connected(db, channel.id),
        "videos_on_disk": on_disk,
        "disk_mb": round(disk_bytes / 1_000_000),
        "backed_up": backed_up,
        "keep_days": settings.local_video_keep_days,
        "rejected_keep_days": settings.rejected_video_keep_days,
    }


def backup_and_clear_all(db) -> dict:
    """Nightly: back every connected channel up, then clear what is safe to clear."""
    result = {"uploaded": 0, "failed": 0}
    for channel in db.scalars(select(Channel)).all():
        if not drive_connected(db, channel.id):
            continue
        try:
            part = backup_channel_videos(db, channel)
        except AppError as exc:
            logger.warning("Drive backup skipped for channel %s: %s", channel.id, exc)
            continue
        result["uploaded"] += part["uploaded"]
        result["failed"] += part["failed"]
    result.update(clear_local_videos(db))
    logger.info("Drive backup and disk clearing: %s", result)
    return result
