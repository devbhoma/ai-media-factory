from datetime import timezone
from pathlib import Path

from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload


def upload_video(
    credentials,
    *,
    video_path: str,
    thumbnail_path: str | None,
    title: str,
    description: str,
    tags: list[str],
    made_for_kids: bool,
    privacy: str,
    publish_at,
    category_id: str = "24",
) -> tuple[str, str | None]:
    youtube = build(
        "youtube",
        "v3",
        credentials=credentials,
        cache_discovery=False,
        static_discovery=True,
    )
    status = {
        "privacyStatus": "private",
        "selfDeclaredMadeForKids": bool(made_for_kids),
    }
    # YouTube only accepts publishAt while the video is private. It goes public at that time.
    if privacy == "scheduled" and publish_at is not None:
        moment = publish_at
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        status["publishAt"] = moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:5000],
            "tags": [tag[:30] for tag in tags[:15] if tag],
            "categoryId": category_id,
        },
        "status": status,
    }
    media = MediaFileUpload(video_path, chunksize=1024 * 1024, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        _status, response = request.next_chunk()
    video_id = response["id"]
    warning = None
    if thumbnail_path and Path(thumbnail_path).is_file():
        try:
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(thumbnail_path),
            )
        except Exception as exc:
            warning = f"Video uploaded, but the thumbnail was not set: {exc}"
    return video_id, warning
