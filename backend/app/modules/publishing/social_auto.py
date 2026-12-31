"""Every public video of the channel goes to Facebook and Instagram by itself.

- A new video goes out about an hour after it is public on YouTube.
- Old videos follow at fixed hours, the ones with the most YouTube views first. A file that is only in Google Drive is
  brought back for it; the nightly job removes it again.
- All shows go, also the ones for kids and the long videos: the owner wants the same videos on all three (31 Dec 2026).

- A video that was deleted on YouTube stays out.

The switch and its state live in SocialAccount.auto: {"on", "since", "stopped", "checked_from", "youtube", "gone"}.
"""

import logging
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from sqlalchemy import select

from app.core.errors import AppError
from app.core.time import IST, as_utc, ist_day_start, iso, utcnow
from app.models import Channel, Episode, Script, SocialAccount, SocialPost, SystemAlert, VideoAnalytics, WorkTask
from app.modules.ops.alerts import META_AUTH, SOCIAL_AUTO, raise_alert, resolve_alerts
from app.modules.publishing import meta

logger = logging.getLogger(__name__)

AFTER_YOUTUBE = timedelta(hours=1)
GAP = timedelta(minutes=45)  # between two videos, so that they do not come in a burst
NEW_FOR = timedelta(days=3)  # later it is an old Short
OLD_HOURS = (8, 10, 12, 13, 15, 16, 19, 21)  # one old video at each, Indian time. With about 6 new ones a day: half of Facebook's 30
KEEP_FILE = timedelta(days=14)
RETRY_AFTER, RETRY_FOR = timedelta(hours=6), timedelta(days=2)
MAX_FAILED = 3


def places(account: SocialAccount | None) -> list[str]:
    if account is None or not account.page_id:
        return []
    return ["facebook", "instagram"] if account.instagram_id else ["facebook"]


def fits(episode: Episode) -> bool:
    """Whether this video may go there at all. Says nothing about its file."""

    low, high = max(s[0] for s in meta.SECONDS.values()), min(s[1] for s in meta.SECONDS.values())
    return bool(
        episode.state == "public" and episode.youtube_video_id and episode.published_at
        and low <= (episode.duration_seconds or 0) <= high
        and (episode.render_config or {}).get("aspect_ratio", "9:16") in meta.SHAPES
    )


def _deleted(video_id: str) -> bool:
    """Only a clear "not found" counts. Without an answer the video is taken as being there."""

    try:
        return httpx.get("https://www.youtube.com/oembed", timeout=15,
                         params={"format": "json", "url": f"https://www.youtube.com/watch?v={video_id}"}).status_code == 404
    except httpx.HTTPError:
        return False


def _here(episode: Episode) -> bool:
    return bool(episode.video_path and Path(episode.video_path).is_file())


def _since(conf: dict) -> datetime:
    return as_utc(datetime.fromisoformat(conf["since"]))


def _is_new(conf: dict, episode: Episode, at: datetime) -> bool:
    return as_utc(episode.published_at) >= max(_since(conf), at - NEW_FOR)


def _open_refs(db, channel_id) -> dict[str, str]:
    return dict(db.execute(select(WorkTask.ref_id, WorkTask.status).where(
        WorkTask.kind == "social", WorkTask.channel_id == channel_id, WorkTask.status.in_(("waiting", "running", "paused")))).all())


def _missing(account: SocialAccount, rows: dict[str, SocialPost], now: datetime, open_refs: dict) -> list[str]:
    """The places this video still has to go to. A failed post is tried again a few times, some hours apart."""

    def due(row: SocialPost | None) -> bool:
        if row is None:
            return True
        return (row.status == "failed" and str(row.id) not in open_refs and as_utc(row.updated_at) < now - RETRY_AFTER
                and as_utc(row.created_at) > now - RETRY_FOR)

    return [place for place in places(account) if due(rows.get(place))]


def _posts(db, channel_id) -> dict:
    found: dict = {}
    for row in db.scalars(select(SocialPost).where(SocialPost.channel_id == channel_id)):
        found.setdefault(row.episode_id, {})[row.platform] = row
    return found


def _views(db, channel_id) -> dict:
    best: dict = {}
    for row in db.scalars(select(VideoAnalytics).where(VideoAnalytics.channel_id == channel_id)):
        best[row.episode_id] = max(best.get(row.episode_id, 0), int((row.metrics or {}).get("views") or 0))
    return best


def _waiting(db, channel: Channel, account: SocialAccount, conf: dict, now: datetime) -> tuple[list, list]:
    """(new Shorts, oldest first; old Shorts, most views first), each as (video, places it still has to go to)."""

    posts, views, open_refs = _posts(db, channel.id), _views(db, channel.id), _open_refs(db, channel.id)
    new, old = [], []
    for episode in db.scalars(select(Episode).where(Episode.channel_id == channel.id, Episode.state == "public",
                                                    Episode.published_at <= now - AFTER_YOUTUBE).order_by(Episode.published_at)):
        missing = _missing(account, posts.get(episode.id, {}), now, open_refs)
        if missing and fits(episode) and episode.youtube_video_id not in (conf.get("gone") or []):
            (new if _is_new(conf, episode, now) else old).append((episode, missing))
    old.sort(key=lambda item: views.get(item[0].id, 0), reverse=True)
    return new, old


def _old_due(db, channel: Channel, conf: dict, now: datetime) -> bool:
    start = ist_day_start(now)
    done = {episode.id for row, episode in db.execute(
        select(SocialPost, Episode).join(Episode, Episode.id == SocialPost.episode_id)
        .where(SocialPost.channel_id == channel.id, SocialPost.created_at >= start)).all()
        if episode.published_at and not _is_new(conf, episode, as_utc(row.created_at))}
    return sum(hour <= now.astimezone(IST).hour for hour in OLD_HOURS) > len(done)


def _with_file(db, items: list) -> tuple[Episode, list[str]] | None:
    """The first video whose file is on this computer or can be brought back from Google Drive."""

    from app.modules.ops.drive_backup import backup_of, restore

    drive, tries = True, 0
    for episode, missing in items:
        if _here(episode):
            return episode, missing
        if not drive or backup_of(db, episode.id) is None:
            continue
        try:
            restore(db, episode)
            return episode, missing
        except AppError as exc:  # not signed in, or no room: only files on this computer are left
            logger.warning("Google Drive gives no files: %s", exc.message)
            drive = False
        except Exception as exc:
            logger.warning("Could not bring back video %s: %s", episode.id, type(exc).__name__)
            tries += 1
            drive = tries < 3
    return None


def _pick(db, account: SocialAccount, items: list) -> tuple[Episode, list[str]] | None:
    """The first video that has a file and is still on YouTube. A deleted one is remembered and not looked at again."""

    items = list(items)
    while (found := _with_file(db, items)) is not None:
        if not _deleted(found[0].youtube_video_id):
            return found
        account.auto = {**account.auto, "gone": [*(account.auto.get("gone") or []), found[0].youtube_video_id]}
        db.commit()
        items = [item for item in items if item[0].id != found[0].id]
    return None


def _stop_after_failures(db, channel: Channel, account: SocialAccount, conf: dict) -> bool:
    query = select(SocialPost).where(SocialPost.channel_id == channel.id, SocialPost.status.in_(("posted", "failed")),
                                     SocialPost.updated_at >= datetime.fromisoformat(conf.get("checked_from") or conf["since"]))
    last = list(db.scalars(query.order_by(SocialPost.updated_at.desc()).limit(MAX_FAILED)))
    if len(last) < MAX_FAILED or any(row.status == "posted" for row in last):
        return False
    message = f"Posting to Facebook and Instagram stopped by itself after {MAX_FAILED} errors in a row. The last one: {last[0].error}"
    account.auto = {**conf, "on": False, "stopped": message}
    db.commit()
    raise_alert(db, kind=SOCIAL_AUTO, channel_id=channel.id, severity="error",
                message=message + " When it is solved, turn it on again in Settings.")
    return True


def fill(db, channel: Channel, now: datetime | None = None) -> dict:
    """One look: starts at most one video."""

    now = now or utcnow()
    account = meta.account_of(db, channel.id)
    conf = (account.auto or {}) if account else {}
    if not conf.get("on") or not places(account):
        return {"skipped": "off"}
    if db.scalars(select(SystemAlert).where(SystemAlert.kind == META_AUTH, SystemAlert.channel_id == channel.id,
                                            SystemAlert.resolved_at.is_(None))).first():
        return {"skipped": "signed out"}
    if any(state != "paused" for state in _open_refs(db, channel.id).values()):
        return {"skipped": "busy"}
    if _stop_after_failures(db, channel, account, conf):
        return {"skipped": "stopped"}
    last = db.scalars(select(SocialPost.posted_at).where(SocialPost.channel_id == channel.id, SocialPost.posted_at.is_not(None))
                      .order_by(SocialPost.posted_at.desc()).limit(1)).first()
    if last and as_utc(last) > now - GAP:
        return {"skipped": "gap"}
    new, old = _waiting(db, channel, account, conf, now)
    found = _pick(db, account, new) or (_pick(db, account, old) if _old_due(db, channel, conf, now) else None)
    if found is None:
        return {"skipped": "nothing to post"}
    episode, missing = found
    for place in missing:
        _send(db, channel, episode, place)
    return {"episode": str(episode.id), "places": missing}


def _send(db, channel: Channel, episode: Episode, place: str) -> None:
    row = db.scalars(select(SocialPost).where(SocialPost.episode_id == episode.id, SocialPost.platform == place)).first()
    caption = (row.caption if row is not None else "") or meta.default_caption(db.get(Script, episode.script_id))
    try:
        meta.start(db, channel, episode.id, [place], caption, by="schedule")
    except AppError as exc:  # refused before anything was sent: keep the reason on the video's page
        db.rollback()
        row = db.scalars(select(SocialPost).where(SocialPost.episode_id == episode.id, SocialPost.platform == place)).first()
        if row is None:
            row = SocialPost(episode_id=episode.id, channel_id=channel.id, platform=place, caption=caption)
            db.add(row)
        if row.status not in ("posted", "posting"):
            row.status, row.error, row.updated_at = "failed", exc.message, utcnow()
        db.commit()


def keep_file(db, episode: Episode, now: datetime | None = None) -> bool:
    """The nightly clearing leaves a video on this computer until it is on Facebook and Instagram. An old one counts from the switch-on."""

    now = now or utcnow()
    account = meta.account_of(db, episode.channel_id)
    conf = (account.auto or {}) if account else {}
    if not conf.get("on") or max(as_utc(episode.published_at), _since(conf)) < now - KEEP_FILE:
        return False
    done = set(db.scalars(select(SocialPost.platform).where(SocialPost.episode_id == episode.id, SocialPost.status == "posted")))
    return not set(places(account)) <= done and fits(episode)


# ---- the switch in Settings

def overview(db, channel: Channel, now: datetime | None = None) -> dict:
    from app.modules.ops.drive_backup import backup_of

    now = now or utcnow()
    account = meta.account_of(db, channel.id)
    conf = (account.auto or {}) if account else {}
    out = {"on": bool(conf.get("on")), "stopped": conf.get("stopped") or "", "old_hours": list(OLD_HOURS),
           "new_waiting": 0, "old_waiting": 0, "no_file": 0, "posted": 0}
    if places(account):
        new, old = _waiting(db, channel, account, {"since": iso(now), **conf}, now)
        ready = [item for item in old if _here(item[0]) or backup_of(db, item[0].id) is not None]
        out |= {"new_waiting": len(new), "old_waiting": len(ready), "no_file": len(old) - len(ready),
                "posted": len({key for key, rows in _posts(db, channel.id).items() if any(r.status == "posted" for r in rows.values())})}
    return out


def switch(db, channel: Channel, on: bool) -> dict:
    account = meta.account_of(db, channel.id)
    if on and not places(account):
        raise AppError("Connect Facebook and Instagram first", 409)
    if account is not None:
        conf, now = dict(account.auto or {}), iso(utcnow())
        if on:
            conf |= {"on": True, "stopped": "", "checked_from": now, "youtube": conf.get("youtube") or _youtube_name(db, channel)}
            conf.setdefault("since", now)
            resolve_alerts(db, kind=SOCIAL_AUTO, channel_id=channel.id, commit=False)
        else:
            conf["on"] = False
        account.auto = conf
        db.commit()
    return overview(db, channel)


def _youtube_name(db, channel: Channel) -> str:
    """The channel's @name on YouTube, for Instagram, where a link in the text cannot be tapped."""

    try:
        from googleapiclient.discovery import build

        from app.modules.publishing.oauth import load_credentials

        youtube = build("youtube", "v3", credentials=load_credentials(db, channel.id), cache_discovery=False)
        rows = youtube.channels().list(part="snippet", mine=True).execute().get("items") or []
        return rows[0]["snippet"].get("customUrl") or rows[0]["snippet"].get("title") or "" if rows else ""
    except Exception as exc:
        logger.warning("Could not read the YouTube name: %s", type(exc).__name__)
        return ""
