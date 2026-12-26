"""Who a video is for, as declared to YouTube, and whether its title is already on the channel.

YouTube's "made for kids" setting is a legal declaration (COPPA): content aimed at children must be declared made
for kids, which turns off comments, notifications and some features. The channel setting is the default; a video
whose story was written for children is still declared made for kids on a general channel."""

import re
import unicodedata

from sqlalchemy import select

from app.models import Channel, Episode, Script, Series, Story, TopicIdea

_KIDS_WORDS = re.compile(
    r"\b(kids?|child|children|toddlers?|preschool(ers?)?|nursery|infants?|babies)\b|बच्च|बालक|बाल\s|शिशु|नन्हे\s*दर्शक",
    re.IGNORECASE,
)
# "4-10 years", "5–8 साल", "ages 3 to 7": an age range that ends below 13 is aimed at children.
_AGE_RANGE = re.compile(r"(\d{1,2})\s*(?:-|–|to|से)\s*(\d{1,2})\s*(?:years?|yrs?|y/o|साल|वर्ष)?", re.IGNORECASE)


def is_kids_audience(text: str | None) -> bool:
    """True when an audience description is aimed at children (under 13)."""

    text = (text or "").strip()
    if not text:
        return False
    if _KIDS_WORDS.search(text):
        return True
    for low, high in _AGE_RANGE.findall(text):
        if int(high) < 13 and int(low) < int(high):
            return True
    return False


def story_for(db, episode: Episode) -> Story | None:
    script = db.get(Script, episode.script_id) if episode.script_id else None
    return db.get(Story, script.story_id) if script is not None and script.story_id else None


def declared_made_for_kids(db, channel: Channel, episode: Episode) -> tuple[bool, str]:
    """What this upload tells YouTube, and why."""

    if channel.made_for_kids:
        return True, "The channel is set to made for kids."
    story = story_for(db, episode)
    if story is not None and is_kids_audience(story.target_audience):
        return True, f"Its story was written for children ({story.target_audience}), so it is declared made for kids."
    # A long video has no story of its own, or a blank one filled in later: what the script says, else what the show says.
    if story is None or not (story.target_audience or "").strip():
        script = db.get(Script, episode.script_id) if episode.script_id else None
        topic = db.get(TopicIdea, episode.topic_id) if episode.topic_id else None
        show = db.get(Series, topic.series_id) if topic is not None and topic.series_id else None
        payload = script.payload if script is not None and isinstance(script.payload, dict) else {}
        audience = payload.get("audience") or (show.audience if show is not None else "")
        if is_kids_audience(audience):
            return True, f"Its show is made for children ({audience}), so it is declared made for kids."
    return False, "Not made for kids (general audience)."


def normalize_title(title: str | None) -> str:
    text = unicodedata.normalize("NFC", title or "").casefold()
    return " ".join(re.sub(r"[^\w\s]", " ", text).split())


def duplicate_on_channel(db, channel: Channel, episode: Episode, title: str) -> Episode | None:
    """Another episode on this channel already on YouTube under the same title."""

    wanted = normalize_title(title)
    if not wanted:
        return None
    rows = db.execute(
        select(Episode, Script.title, Script.payload)
        .join(Script, Script.id == Episode.script_id)
        .where(Episode.channel_id == channel.id, Episode.id != episode.id, Episode.youtube_video_id.is_not(None))
    ).all()
    for other, script_title, payload in rows:
        other_title = (payload or {}).get("title") if isinstance(payload, dict) else None
        if normalize_title(other_title or script_title) == wanted:
            return other
    return None


def audience_audit(db, channel: Channel, youtube) -> dict:
    """Compare YouTube with the database: audience per tracked video, and uploads the database does not know.

    Read-only. `youtube` is a YouTube Data API client signed in as the channel."""

    episodes = db.scalars(select(Episode).where(Episode.channel_id == channel.id,
                                                Episode.youtube_video_id.is_not(None))).all()
    by_id = {episode.youtube_video_id: episode for episode in episodes}
    statuses: dict[str, dict] = {}
    titles: dict[str, str] = {}
    ids = list(by_id)
    for start in range(0, len(ids), 50):
        for item in youtube.videos().list(part="snippet,status", id=",".join(ids[start:start + 50])).execute().get("items") or []:
            statuses[item["id"]] = item.get("status") or {}
            titles[item["id"]] = (item.get("snippet") or {}).get("title") or ""
    mismatched, missing = [], []
    for video_id, episode in by_id.items():
        if video_id not in statuses:
            missing.append({"youtube_video_id": video_id, "episode_id": str(episode.id)})
            continue
        expected, reason = declared_made_for_kids(db, channel, episode)
        actual = bool(statuses[video_id].get("madeForKids"))
        if actual != expected:
            mismatched.append({"youtube_video_id": video_id, "title": titles[video_id], "on_youtube": actual,
                               "expected": expected, "reason": reason})
    untracked = []
    channels = youtube.channels().list(part="contentDetails", mine=True).execute().get("items") or []
    if channels:
        playlist = channels[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        page = youtube.playlistItems().list(part="snippet", playlistId=playlist, maxResults=50).execute()
        for item in page.get("items") or []:
            snippet = item.get("snippet") or {}
            video_id = (snippet.get("resourceId") or {}).get("videoId")
            if video_id and video_id not in by_id:
                untracked.append({"youtube_video_id": video_id, "title": snippet.get("title") or "",
                                  "published_at": snippet.get("publishedAt")})
    return {"mismatched": mismatched, "missing": missing, "untracked": untracked}
