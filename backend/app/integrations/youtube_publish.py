from collections.abc import Callable
from datetime import timezone
from pathlib import Path

from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

YOUTUBE_CATEGORIES: list[dict[str, str]] = [
    {"id": "24", "name": "Entertainment"},
    {"id": "27", "name": "Education"},
    {"id": "28", "name": "Science & Technology"},
    {"id": "23", "name": "Comedy"},
    {"id": "22", "name": "People & Blogs"},
    {"id": "26", "name": "Howto & Style"},
    {"id": "1", "name": "Film & Animation"},
    {"id": "20", "name": "Gaming"},
    {"id": "25", "name": "News & Politics"},
    {"id": "10", "name": "Music"},
]

VALID_CATEGORY_IDS = {item["id"] for item in YOUTUBE_CATEGORIES}


class AlreadyOnYouTube(Exception):
    """The channel already has a recent upload with this title."""


def _same_title(a: str, b: str) -> bool:
    from app.modules.publishing.audience import normalize_title

    return bool(normalize_title(a)) and normalize_title(a) == normalize_title(b)


def find_recent_upload(youtube, title: str, *, limit: int = 50) -> str | None:
    """The id of one of the channel's latest uploads with this title (any visibility), if there is one.

    Catches uploads the database does not know about, such as one whose result was never saved."""

    channels = youtube.channels().list(part="contentDetails", mine=True).execute()
    items = channels.get("items") or []
    if not items:
        return None
    playlist = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    page = youtube.playlistItems().list(part="snippet", playlistId=playlist, maxResults=min(limit, 50)).execute()
    for item in page.get("items") or []:
        snippet = item.get("snippet") or {}
        if _same_title(snippet.get("title") or "", title):
            return (snippet.get("resourceId") or {}).get("videoId")
    return None


def audience_warning(declared: bool, status: dict | None) -> str | None:
    """A note when YouTube's audience setting differs from what was declared."""

    if not status or "madeForKids" not in status:
        return None
    actual = bool(status["madeForKids"])
    if actual == bool(declared):
        return None
    if actual:
        return ("YouTube set this video to 'made for kids' although it was declared for a general audience, "
                "so comments and notifications are off. Check the audience in YouTube Studio.")
    return "YouTube shows this video as not made for kids although it was declared made for kids."


def localized_body(body: dict, language: str | None, localizations: dict | None) -> tuple[dict, str]:
    """Add the video's language and its translated titles. YouTube needs defaultLanguage when localizations are sent."""
    part = "snippet,status"
    if language:
        body["snippet"]["defaultLanguage"] = language
        body["snippet"]["defaultAudioLanguage"] = language
        clean = {lang: {"title": str(v.get("title", ""))[:100], "description": str(v.get("description", ""))[:5000]}
                 for lang, v in (localizations or {}).items() if lang != language and isinstance(v, dict) and v.get("title")}
        if clean:
            body["localizations"] = clean
            part = "snippet,status,localizations"
    return body, part


def replace_thumbnail(credentials, video_id: str, thumbnail_path: str) -> str:
    """Put a new thumbnail on a video that is already on YouTube. Returns the video's title there."""

    youtube = build("youtube", "v3", credentials=credentials, cache_discovery=False, static_discovery=True)
    items = youtube.videos().list(part="snippet", id=video_id).execute(num_retries=3).get("items") or []
    if not items:
        raise LookupError("This video is not on YouTube any more")
    youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(thumbnail_path)).execute(num_retries=3)
    return (items[0].get("snippet") or {}).get("title") or ""


def uploaded_video_id(credentials, title: str) -> str | None:
    """The channel's recent video with this title, if any. Raises when YouTube cannot be asked."""

    youtube = build("youtube", "v3", credentials=credentials, cache_discovery=False, static_discovery=True)
    return find_recent_upload(youtube, title[:100])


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
    progress_callback: Callable[[int, str], None] | None = None,
    language: str | None = None,
    localizations: dict | None = None,
    on_uploaded: Callable[[str], None] | None = None,
    must_check: bool = False,
) -> tuple[str, str | None]:
    def _report(pct: int, stage: str) -> None:
        if progress_callback is not None:
            progress_callback(pct, stage)

    _report(5, "Connecting to YouTube…")
    youtube = build(
        "youtube",
        "v3",
        credentials=credentials,
        cache_discovery=False,
        static_discovery=True,
    )
    if privacy == "scheduled":
        privacy_status = "private"
    elif privacy in {"public", "unlisted", "private"}:
        privacy_status = privacy
    else:
        privacy_status = "private"

    status: dict = {
        "privacyStatus": privacy_status,
        "selfDeclaredMadeForKids": bool(made_for_kids),
    }
    # YouTube only accepts publishAt while the video is private. It goes public at that time.
    if privacy == "scheduled" and publish_at is not None:
        moment = publish_at
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        status["publishAt"] = moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    resolved_category = category_id if category_id in VALID_CATEGORY_IDS else "24"
    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:5000],
            "tags": [tag.strip()[:30] for tag in tags[:15] if tag and tag.strip()],
            "categoryId": resolved_category,
        },
        "status": status,
    }
    body, part = localized_body(body, language, localizations)
    try:
        existing = find_recent_upload(youtube, title[:100])
    except Exception:
        if must_check:  # an earlier try may have arrived without us knowing: rather not send than send twice
            raise
        existing = None  # the check must not block a first upload; the database check still ran
    if existing:
        raise AlreadyOnYouTube(f"This channel already has a video with this title: https://youtube.com/watch?v={existing}. "
                               "Not uploaded again. Change the title if this is a different video.")
    _report(10, "Uploading video… 0%")
    media = MediaFileUpload(video_path, chunksize=1024 * 1024, resumable=True)
    request = youtube.videos().insert(part=part, body=body, media_body=media)
    response = None
    while response is None:
        chunk_status, response = request.next_chunk(num_retries=5)
        if chunk_status is not None:
            fraction = max(0.0, min(1.0, float(chunk_status.progress())))
            pct = min(92, max(10, int(fraction * 82) + 10))
            _report(pct, f"Uploading video… {int(fraction * 100)}%")

    video_id = response["id"]
    if on_uploaded is not None:
        on_uploaded(video_id)
    warning = None
    if thumbnail_path and Path(thumbnail_path).is_file():
        _report(95, "Uploading thumbnail…")
        try:
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(thumbnail_path),
            ).execute(num_retries=3)
        except Exception as exc:
            msg = str(exc)
            if "permissions to upload and set custom video thumbnails" in msg or "youtube.thumbnail" in msg:
                warning = (
                    "Video uploaded, but YouTube blocked the custom thumbnail. "
                    "Verify your channel's phone number in YouTube Studio (Settings → Channel → Feature eligibility → Intermediate features) to enable custom thumbnails."
                )
            else:
                warning = f"Video uploaded, but the thumbnail was not set: {msg}"
    try:
        uploaded = youtube.videos().list(part="status", id=video_id).execute().get("items") or []
        audience = audience_warning(made_for_kids, uploaded[0].get("status") if uploaded else None)
    except Exception:
        audience = None
    if audience:
        warning = f"{warning} {audience}" if warning else audience
    _report(100, "Published to YouTube")
    return video_id, warning
