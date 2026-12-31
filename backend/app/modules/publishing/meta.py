"""Facebook and Instagram: the connected account, and one video posted as a Reel on each.

Only the owner starts a post, from the video's page. A Reel is public at once: Meta has no private upload here.
Nothing in this file touches the YouTube upload."""

import logging
import re
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import issue_token, read_token
from app.core.time import iso, utcnow
from app.integrations.meta_publish import WAITS, Meta, MetaError, NotAccepted, configured, dialog_url
from app.models import Channel, Episode, Script, SocialAccount, SocialPost

logger = logging.getLogger(__name__)

PLATFORMS = {"facebook": "Facebook", "instagram": "Instagram"}
CAPTION_LIMIT = 2200  # Instagram's; Facebook takes more
HASHTAG_LIMIT = 30
SECONDS = {"facebook": (3, 1200), "instagram": (3, 900)}
REEL_SECONDS = 90  # Facebook: a longer or a wide one goes out as a normal video
SHAPES = ("9:16", "16:9")
MAX_BYTES = 300_000_000  # Instagram
READY = ("approved_for_upload", "uploaded_private", "unlisted", "scheduled", "public")


# ---- the account

def authorization_url(channel_id) -> str:
    return dialog_url(issue_token(f"mt:{channel_id}", get_settings().auth_secret, ttl_seconds=600))


def read_state(state: str | None) -> uuid.UUID:
    subject = read_token(state or "", get_settings().auth_secret) or ""
    if not subject.startswith("mt:"):
        raise AppError("The Facebook connection took too long. Start it again from Settings.", 400)
    return uuid.UUID(subject[3:])


def account_of(db, channel_id) -> SocialAccount | None:
    return db.scalars(select(SocialAccount).where(SocialAccount.channel_id == channel_id)).first()


def _pages(meta: Meta) -> list[dict]:
    granted = meta.granted()
    if not {"pages_show_list", "pages_manage_posts"} <= granted:
        raise AppError("Facebook did not give the permission to post on your Page. Connect again and allow everything it asks.", 409)
    return meta.pages(instagram={"instagram_basic", "instagram_content_publish"} <= granted)


def _use(account: SocialAccount, page: dict) -> None:
    instagram = page.get("instagram_business_account") or {}
    account.page_id, account.page_name, account.page_token = str(page["id"]), page.get("name") or "", page["access_token"]
    account.instagram_id = str(instagram["id"]) if instagram.get("id") else None
    account.instagram_name = instagram.get("username")
    account.updated_at = utcnow()


def connect(db, channel_id, code: str, *, client=Meta) -> str:
    """"connected", or "choose" when the person has several Pages and has to say which one."""

    with client() as meta:
        token = meta.sign_in(code)
        pages = _pages(meta)
    if not pages:
        raise AppError("No Facebook Page was found for this account. Create a Page, or allow it in the Facebook window.", 409)
    account = account_of(db, channel_id)
    if account is None:
        account = SocialAccount(channel_id=channel_id)
        db.add(account)
    account.user_token = token
    # The Page of before stays, when it is still there.
    page = next((row for row in pages if str(row["id"]) == account.page_id), pages[0] if len(pages) == 1 else None)
    if page is not None:
        _use(account, page)
    else:
        account.page_id = account.page_name = account.page_token = account.instagram_id = account.instagram_name = None
    from app.modules.ops.alerts import META_AUTH, resolve_alerts

    resolve_alerts(db, kind=META_AUTH, channel_id=channel_id, commit=False)
    db.commit()
    return "connected" if page is not None else "choose"


def list_pages(db, channel: Channel, *, client=Meta) -> list[dict]:
    account = account_of(db, channel.id)
    if account is None:
        raise AppError("Connect Facebook and Instagram first", 409)
    with client(account.user_token) as meta:
        return [{"id": str(row["id"]), "name": row.get("name") or "",
                 "instagram": (row.get("instagram_business_account") or {}).get("username")} for row in _pages(meta)]


def choose_page(db, channel: Channel, page_id: str, *, client=Meta) -> dict:
    account = account_of(db, channel.id)
    if account is None:
        raise AppError("Connect Facebook and Instagram first", 409)
    with client(account.user_token) as meta:
        page = next((row for row in _pages(meta) if str(row["id"]) == page_id), None)
    if page is None:
        raise AppError("This Page is not available any more", 404)
    _use(account, page)
    db.commit()
    return status(db, channel)


def disconnect(db, channel: Channel) -> dict:
    account = account_of(db, channel.id)
    if account is not None:
        db.delete(account)
        db.commit()
    return status(db, channel)


def status(db, channel: Channel) -> dict:
    account = account_of(db, channel.id)
    return {
        "configured": configured(),
        "signed_in": account is not None,
        "page": {"id": account.page_id, "name": account.page_name} if account and account.page_id else None,
        "instagram": {"id": account.instagram_id, "name": account.instagram_name} if account and account.instagram_id else None,
    }


# ---- one video

def _episode(db, channel: Channel, episode_id) -> Episode:
    episode = db.get(Episode, episode_id)
    if episode is None or episode.channel_id != channel.id:
        raise AppError("Episode not found", 404)
    return episode


def default_caption(script: Script | None) -> str:
    payload = script.payload if script is not None and isinstance(script.payload, dict) else {}
    title = (payload.get("title") or (script.title if script else "") or "").strip()
    text = re.sub(r"#shorts?\b[ \t]*", "", payload.get("description") or "", flags=re.IGNORECASE).strip()
    if "#" not in text:
        tags = ["#" + re.sub(r"[\s#]+", "", str(tag)) for tag in (payload.get("tags") or [])[:5]]
        text = "\n\n".join(part for part in (text, " ".join(tag for tag in tags if len(tag) > 1)) if part)
    return (text if title and text.startswith(title) else "\n\n".join(part for part in (title, text) if part))[:CAPTION_LIMIT]


YOUTUBE_LINE = "▶️ YouTube पर देखें: "


def with_youtube(caption: str, platform: str, episode: Episode, account: SocialAccount | None) -> str:
    """The text with its last line: the video's link on Facebook, the channel's name on Instagram (no link can be tapped there)."""

    kept = "\n".join(line for line in caption.splitlines() if not line.startswith(YOUTUBE_LINE.strip())).strip()
    if episode.state != "public" or not episode.youtube_video_id:
        return kept
    name = ((account.auto or {}).get("youtube") if account else "") or ""
    kind = "shorts/" if upright(episode) and (episode.duration_seconds or 0) <= 180 else "watch?v="
    where = f"https://youtube.com/{kind}{episode.youtube_video_id}" if platform == "facebook" else name
    text = f"{kept}\n\n{YOUTUBE_LINE}{where}".strip()
    return text if where and len(text) <= CAPTION_LIMIT else kept


def upright(episode: Episode) -> bool:
    return (episode.render_config or {}).get("aspect_ratio", "9:16") == "9:16"


def _obstacle(episode: Episode, platform: str) -> str:
    """Why this video cannot go there ("" when it can)."""

    if episode.state not in READY:
        return "Approve the video for upload first."
    if not episode.video_path or not Path(episode.video_path).is_file():
        return "The video file is no longer on this computer."
    low, high = SECONDS[platform]
    if episode.duration_seconds and not low <= episode.duration_seconds <= high:
        return f"{PLATFORMS[platform]} takes videos from {low} to {high} seconds here."
    if (episode.render_config or {}).get("aspect_ratio", "9:16") not in SHAPES:
        return "Only upright (9:16) and wide (16:9) videos can be posted here."
    if Path(episode.video_path).stat().st_size > MAX_BYTES:
        return "The file is too big (over 300 MB)."
    return ""


def post_out(row: SocialPost) -> dict:
    return {"id": str(row.id), "platform": row.platform, "status": row.status, "caption": row.caption, "url": row.url, "error": row.error,
            "posted_at": iso(row.posted_at)}


def _rows(db, episode_id) -> dict[str, SocialPost]:
    return {row.platform: row for row in db.scalars(select(SocialPost).where(SocialPost.episode_id == episode_id)
                                                    .execution_options(populate_existing=True))}


def overview(db, channel: Channel, episode_id) -> dict:
    from app.modules.publishing.audience import declared_made_for_kids

    from app.modules.work.queue import open_task

    episode, rows = _episode(db, channel, episode_id), _rows(db, episode_id)

    def shown(row: SocialPost) -> dict:
        out = post_out(row)
        if row.status == "failed" and open_task(db, "social", row.id) is not None:
            out["status"] = "waiting"  # it tries again by itself; the error says why it waits
        return out

    return {
        "account": status(db, channel),
        "caption": default_caption(db.get(Script, episode.script_id)),
        "caption_limit": CAPTION_LIMIT,
        "for_children": declared_made_for_kids(db, channel, episode)[0],
        "places": [{"platform": key, "name": name, "obstacle": _obstacle(episode, key),
                    "post": shown(rows[key]) if key in rows else None} for key, name in PLATFORMS.items()],
    }


def start(db, channel: Channel, episode_id, platforms: list[str], caption: str, *, background=None, by: str = "you") -> dict:
    from app.modules.publishing.service import metadata_problems
    from app.modules.work.queue import open_task, submit

    episode, caption = _episode(db, channel, episode_id), caption.strip()
    account, rows = account_of(db, channel.id), _rows(db, episode_id)
    chosen = [key for key in PLATFORMS if key in platforms]
    if not chosen:
        raise AppError("Choose Facebook, Instagram or both", 422)
    if len(caption) > CAPTION_LIMIT:
        raise AppError(f"The text is too long (at most {CAPTION_LIMIT} characters)", 422)
    if len(re.findall(r"#\w", caption)) > HASHTAG_LIMIT:
        raise AppError(f"At most {HASHTAG_LIMIT} hashtags", 422)
    problems = metadata_problems(channel, {"description": caption})
    if problems:
        raise AppError("Not posted. The text names " + "; ".join(problems) + ". Change it, then post again.", 422)
    for key in chosen:  # everything is checked before anything starts
        if account is None or not (account.page_id if key == "facebook" else account.instagram_id):
            raise AppError(f"Connect {PLATFORMS[key]} in Settings first", 409)
        obstacle = _obstacle(episode, key)
        if obstacle:
            raise AppError(f"{PLATFORMS[key]}: {obstacle}", 409)
        row = rows.get(key)
        if row is not None and (row.status == "posted" or open_task(db, "social", row.id) is not None):
            raise AppError(f"This video is already {'on' if row.status == 'posted' else 'on its way to'} {PLATFORMS[key]}", 409)
    for key in chosen:
        row = rows.get(key)
        if row is None:
            row = rows[key] = SocialPost(episode_id=episode.id, channel_id=channel.id, platform=key)
            db.add(row)
        if key == "facebook" or not row.publishing:  # on Instagram a text that may already be out is not changed any more
            text = with_youtube(caption, key, episode, account)
            if key == "instagram" and row.caption != text:
                row.upload_id = None  # Instagram ties the text to the upload
            row.caption = text
        row.status, row.error = "waiting", None
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError("This video is being posted already", 409) from None
    for key in chosen:
        submit(db, "social", rows[key].id, {"episode_id": str(episode.id)}, background=background, by=by)
    return overview(db, channel, episode_id)


# ---- the work itself (called by the task queue)

def run(db, post_id, *, client=Meta) -> None:
    """Post one row. Safe to call again after any interruption: it asks Meta what became of the last try first."""

    row = db.get(SocialPost, post_id)
    if row is None or row.status == "posted":
        return
    episode, account = db.get(Episode, row.episode_id), account_of(db, row.channel_id)
    target = (account.page_id if row.platform == "facebook" else account.instagram_id) if account else None
    try:
        if not target:
            raise AppError(f"Connect {PLATFORMS[row.platform]} in Settings first", 409)
        if row.publishing and row.account_id != target:
            raise AppError("The last try went to another account and may be out there. Look there first, then connect that account again.", 409)
        if row.account_id != target:
            row.upload_id, row.account_id = None, target
            db.commit()
        with client(account.page_token) as meta:
            (_facebook if row.platform == "facebook" else _instagram)(db, meta, row, episode)
    except Exception as exc:
        db.rollback()
        row = db.get(SocialPost, post_id)
        if isinstance(exc, NotAccepted):
            row.upload_id, row.publishing = None, False
        row.status = "failed"
        row.error = exc.message if isinstance(exc, AppError) else f"Posting failed: {type(exc).__name__}"
        if not isinstance(exc, AppError):
            logger.exception("Posting %s failed", post_id)
        db.commit()
        if isinstance(exc, MetaError) and exc.signed_out:
            from app.modules.ops.alerts import META_AUTH, safe_raise_alert

            safe_raise_alert(db, kind=META_AUTH, channel_id=row.channel_id, severity="error", message=exc.message)


def _check(episode: Episode, platform: str) -> None:
    obstacle = _obstacle(episode, platform)
    if obstacle:
        raise AppError(obstacle, 409)


def _say(stage: str, percent: int) -> None:
    from app.modules.work.context import progress

    progress(stage, percent)


def _posted(db, row: SocialPost, remote_id: str | None, url: str | None) -> None:
    row.status, row.remote_id, row.url, row.error, row.publishing, row.posted_at = "posted", remote_id, url, None, False, utcnow()
    db.commit()


def _facebook_long(db, meta: Meta, row: SocialPost, episode: Episode) -> None:
    """One request sends and publishes, so a lost answer is looked up on the Page before anything is sent again."""

    if row.publishing and not row.upload_id:
        row.upload_id = meta.facebook_find(row.account_id, row.caption)
        db.commit()
    if not row.upload_id:
        _check(episode, "facebook")
        script = db.get(Script, episode.script_id)
        title = ((script.payload or {}).get("title") or script.title or "")[:250] if script is not None else ""
        row.publishing = True
        db.commit()
        _say("Sending the video to Facebook", 10)
        row.upload_id = meta.facebook_video(row.account_id, episode.video_path, title, row.caption)
        db.commit()
    _say("Facebook prepares the video", 60)
    for seconds in (0, *WAITS):
        meta.sleep(seconds)
        state = meta.facebook_video_state(row.upload_id)
        if state == "out":
            return _posted(db, row, row.upload_id, f"https://www.facebook.com/watch/?v={row.upload_id}")
        if state == "broken":
            raise NotAccepted("Facebook could not prepare this video. Press Post again to send a new one.")
    raise MetaError("Facebook is still preparing the video. Look again in a few minutes: try again only checks, it does not post twice.")


def _facebook(db, meta: Meta, row: SocialPost, episode: Episode) -> None:
    if not upright(episode) or (episode.duration_seconds or 0) > REEL_SECONDS:
        return _facebook_long(db, meta, row, episode)
    state = meta.facebook_state(row.upload_id) if row.publishing and row.upload_id else None
    if state == "broken":
        raise NotAccepted("Facebook could not use the last upload. Press Post again to send a new one.")
    if state is None:
        _check(episode, "facebook")
        _say("Sending the video to Facebook", 10)
        row.upload_id = meta.facebook_start(row.account_id)
        db.commit()
        meta.facebook_send(row.upload_id, episode.video_path)
    if state in (None, "open"):
        row.publishing = True
        db.commit()
        _say("Publishing on Facebook", 60)
        meta.facebook_finish(row.account_id, row.upload_id, row.caption)
    if state != "out":
        for seconds in WAITS:
            meta.sleep(seconds)
            state = meta.facebook_state(row.upload_id)
            if state == "out":
                break
            if state == "broken":
                raise NotAccepted("Facebook could not prepare this video. Press Post again to send a new one.")
        else:
            raise MetaError("Facebook is still preparing the video. Look again in a few minutes: try again only checks, it does not post twice.")
    _posted(db, row, row.upload_id, f"https://www.facebook.com/reel/{row.upload_id}")


def _instagram(db, meta: Meta, row: SocialPost, episode: Episode) -> None:
    state = None
    if row.upload_id:
        try:
            state = meta.instagram_state(row.upload_id)
        except MetaError:
            if row.publishing:  # it may be out: never start over without an answer
                raise
    if state == "PUBLISHED":
        found = meta.instagram_find(row.account_id, row.caption) or {}
        return _posted(db, row, found.get("id"), found.get("permalink"))
    if row.publishing and state in ("ERROR", "EXPIRED"):
        raise NotAccepted("Instagram could not publish the last upload. Press Post again to send a new one.")
    if state != "FINISHED" and not row.publishing:
        _check(episode, "instagram")
        _say("Sending the video to Instagram", 10)
        row.upload_id = meta.instagram_start(row.account_id, row.caption)
        db.commit()
        meta.instagram_send(row.upload_id, episode.video_path)
        state = "IN_PROGRESS"
    _say("Instagram prepares the video", 50)
    for seconds in WAITS if state != "FINISHED" else ():
        meta.sleep(seconds)
        state = meta.instagram_state(row.upload_id)
        if state == "PUBLISHED":
            found = meta.instagram_find(row.account_id, row.caption) or {}
            return _posted(db, row, found.get("id"), found.get("permalink"))
        if state in ("ERROR", "EXPIRED"):
            raise NotAccepted("Instagram could not use this video. Press Post again to send a new one.")
        if state == "FINISHED":
            break
    if state != "FINISHED":
        raise MetaError("Instagram is still preparing the video. Try again in a few minutes.")
    row.publishing = True
    db.commit()
    _say("Publishing on Instagram", 85)
    media_id = meta.instagram_publish(row.account_id, row.upload_id)
    try:
        link = meta.instagram_link(media_id)
    except MetaError:
        link = None  # it is out; only the link is missing
    _posted(db, row, media_id, link)
