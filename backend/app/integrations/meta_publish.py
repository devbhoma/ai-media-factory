"""Meta Graph API: sign in, and post a video file of this computer to a Facebook Page (as a Reel, or a long one as a video) or to Instagram.

Files go straight to Meta (resumable upload), so nothing has to be reachable from the internet.
Tokens travel in headers or in a form body, never in an address, and never appear in an error message.
"""

import hashlib
import hmac
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx

from app.core.config import get_settings
from app.core.errors import AppError

GRAPH = "https://graph.facebook.com"
UPLOAD = "https://rupload.facebook.com"
# business_management: a Page that belongs to a business portfolio is not listed without it.
SCOPES = ("pages_show_list", "pages_read_engagement", "pages_manage_posts", "instagram_basic", "instagram_content_publish",
          "business_management")
# Seconds between two looks at a video that Meta is preparing.
WAITS = (10, 15, 20, 30, 45, 60, 60, 60)


class MetaError(AppError):
    def __init__(self, message: str, *, code: int | None = None, signed_out: bool = False):
        super().__init__(message, 409 if signed_out else 502)
        self.code, self.signed_out = code, signed_out


class NotAccepted(MetaError):
    """Meta gave this upload up: the next try has to start a new one."""


def configured() -> bool:
    settings = get_settings()
    return bool(settings.meta_app_id and settings.meta_app_secret)


def require_settings() -> None:
    settings = get_settings()
    missing = [name for name, value in (("META_APP_ID", settings.meta_app_id), ("META_APP_SECRET", settings.meta_app_secret)) if not value]
    if missing:
        raise AppError("Missing " + ", ".join(missing) + " in the .env file")


def dialog_url(state: str) -> str:
    require_settings()
    settings = get_settings()
    query = {"client_id": settings.meta_app_id, "redirect_uri": settings.meta_redirect_uri, "state": state, "response_type": "code"}
    if settings.meta_config_id:  # "Facebook Login for Business": the permissions are chosen in the Meta app
        query["config_id"] = settings.meta_config_id
    else:
        query["scope"] = ",".join(SCOPES)
        query["auth_type"] = "rerequest"  # ask again for what was declined the last time
    return f"https://www.facebook.com/{settings.meta_api_version}/dialog/oauth?{urlencode(query)}"


def _read(response: httpx.Response) -> dict:
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    error = body.get("error")
    if response.is_success and not error:
        return body
    if not isinstance(error, dict):
        debug = body.get("debug_info") if isinstance(body.get("debug_info"), dict) else {}
        error = {"message": debug.get("message") or (error if isinstance(error, str) else "")}
    code = error.get("code")
    if code == 190:
        raise MetaError("The Facebook sign-in has ended. Reconnect Facebook and Instagram in Settings.", code=code, signed_out=True)
    text = str(error.get("error_user_msg") or error.get("message") or f"status {response.status_code}")[:300]
    if response.status_code >= 500 or error.get("is_transient"):
        text += " (temporary problem at Meta)"
    raise MetaError(f"Meta refused: {text}", code=code)


class Meta:
    """`token`: a user token while signing in, the Page's token for everything else."""

    def __init__(self, token: str = "", *, transport: httpx.BaseTransport | None = None, sleep=time.sleep):
        self.token, self.sleep = token, sleep
        self.http = httpx.Client(timeout=httpx.Timeout(60, write=300, read=300), transport=transport)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.http.close()

    def _send(self, method: str, url: str, **kwargs) -> dict:
        try:
            response = self.http.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise MetaError(f"Could not reach Meta ({type(exc).__name__})") from None
        return _read(response)

    def call(self, method: str, path: str, _files: dict | None = None, **values) -> dict:
        settings = get_settings()
        proof = hmac.new(settings.meta_app_secret.encode(), self.token.encode(), hashlib.sha256).hexdigest()
        kwargs = {"params": values} if method == "GET" else {"data": values}
        kwargs[next(iter(kwargs))]["appsecret_proof"] = proof
        if _files:
            kwargs["files"] = _files
        return self._send(method, f"{GRAPH}/{settings.meta_api_version}/{path}", headers={"Authorization": f"Bearer {self.token}"}, **kwargs)

    # ---- sign-in

    def _token(self, **values) -> str:
        settings = get_settings()
        body = self._send("POST", f"{GRAPH}/{settings.meta_api_version}/oauth/access_token",
                          data={"client_id": settings.meta_app_id, "client_secret": settings.meta_app_secret, **values})
        if not body.get("access_token"):
            raise MetaError("Meta sent no sign-in")
        return body["access_token"]

    def sign_in(self, code: str) -> str:
        """The long-lived token of the person. The Page tokens it gives do not run out by date."""

        short = self._token(code=code, redirect_uri=get_settings().meta_redirect_uri)
        self.token = self._token(grant_type="fb_exchange_token", fb_exchange_token=short)
        return self.token

    def granted(self) -> set[str]:
        return {row["permission"] for row in self.call("GET", "me/permissions").get("data") or [] if row.get("status") == "granted"}

    def pages(self, *, instagram: bool = True) -> list[dict]:
        found, after = [], {}
        while True:
            body = self.call("GET", "me/accounts", fields="id,name,access_token", limit=100, **after)
            found += [row for row in body.get("data") or [] if row.get("access_token")]
            paging = body.get("paging") or {}
            cursor = (paging.get("cursors") or {}).get("after")
            if not paging.get("next") or not cursor:
                break
            after = {"after": cursor}
        for page in found if instagram else ():
            linked = self.call("GET", str(page["id"]), fields="instagram_business_account{id,username}")
            page["instagram_business_account"] = linked.get("instagram_business_account")
        return found

    # ---- the file

    def send_file(self, url: str, path: str) -> None:
        file = Path(path)
        size = file.stat().st_size
        with file.open("rb") as stream:
            body = self._send("POST", url, content=stream, headers={
                "Authorization": f"OAuth {self.token}", "offset": "0", "file_size": str(size),
                "Content-Length": str(size), "Content-Type": "application/octet-stream"})
        if body.get("success") is not True:
            raise NotAccepted("Meta did not accept the video file")

    # ---- Facebook

    def facebook_start(self, page_id: str) -> str:
        return str(self.call("POST", f"{page_id}/video_reels", upload_phase="start")["video_id"])

    def facebook_send(self, video_id: str, path: str) -> None:
        self.send_file(f"{UPLOAD}/video-upload/{get_settings().meta_api_version}/{video_id}", path)

    def facebook_finish(self, page_id: str, video_id: str, caption: str) -> None:
        self.call("POST", f"{page_id}/video_reels", video_id=video_id, upload_phase="finish", video_state="PUBLISHED", description=caption)

    def facebook_state(self, video_id: str) -> str:
        """out | working | open (sent, not published) | broken"""

        status = self.call("GET", video_id, fields="status").get("status") or {}
        publishing = status.get("publishing_phase") or {}
        phases = [publishing, status.get("processing_phase") or {}, status.get("uploading_phase") or {}]
        if publishing.get("publish_status") == "published" or publishing.get("status") == "completed":
            return "out"
        if status.get("video_status") in ("error", "expired", "upload_failed") or any(p.get("status") == "error" for p in phases):
            return "broken"
        return "open" if publishing.get("status") in (None, "not_started") else "working"

    def facebook_video(self, page_id: str, path: str, title: str, caption: str) -> str:
        """A long or wide video, which cannot be a Reel. One request: it is out as soon as Facebook has prepared it."""

        with Path(path).open("rb") as stream:
            return str(self.call("POST", f"{page_id}/videos", _files={"source": ("video.mp4", stream, "video/mp4")},
                                 title=title, description=caption)["id"])

    def facebook_video_state(self, video_id: str) -> str:
        """out | working | broken"""

        state = (self.call("GET", video_id, fields="status").get("status") or {}).get("video_status")
        return "out" if state == "ready" else "broken" if state in ("error", "expired", "upload_failed") else "working"

    def facebook_find(self, page_id: str, caption: str) -> str | None:
        """The newest video with exactly this text: used when the answer to an upload was lost."""

        for row in self.call("GET", f"{page_id}/videos", type="uploaded", fields="id,description", limit=25).get("data") or []:
            if (row.get("description") or "").strip() == caption.strip():
                return str(row["id"])
        return None

    # ---- Instagram

    def instagram_start(self, account_id: str, caption: str) -> str:
        return str(self.call("POST", f"{account_id}/media", media_type="REELS", upload_type="resumable", caption=caption,
                             share_to_feed="true")["id"])

    def instagram_send(self, container_id: str, path: str) -> None:
        self.send_file(f"{UPLOAD}/ig-api-upload/{get_settings().meta_api_version}/{container_id}", path)

    def instagram_state(self, container_id: str) -> str:
        """IN_PROGRESS | FINISHED (ready to publish) | PUBLISHED | ERROR | EXPIRED"""

        return str(self.call("GET", container_id, fields="status_code").get("status_code") or "IN_PROGRESS")

    def instagram_publish(self, account_id: str, container_id: str) -> str:
        return str(self.call("POST", f"{account_id}/media_publish", creation_id=container_id)["id"])

    def instagram_link(self, media_id: str) -> str | None:
        return self.call("GET", media_id, fields="permalink").get("permalink")

    def instagram_find(self, account_id: str, caption: str) -> dict | None:
        """The newest post with exactly this caption: used when the answer to "publish" was lost."""

        for row in self.call("GET", f"{account_id}/media", fields="id,caption,permalink", limit=10).get("data") or []:
            if (row.get("caption") or "").strip() == caption.strip():
                return row
        return None
