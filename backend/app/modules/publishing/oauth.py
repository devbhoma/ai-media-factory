import os
from datetime import timezone

from google.oauth2.credentials import Credentials
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import Flow
from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import issue_token, read_token
from app.core.time import as_utc, utcnow
from app.models import OAuthCredential

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/yt-analytics-monetary.readonly",
]


def require_google_settings() -> None:
    settings = get_settings()
    missing = []
    if not settings.youtube_client_id:
        missing.append("YOUTUBE_CLIENT_ID")
    if not settings.youtube_client_secret:
        missing.append("YOUTUBE_CLIENT_SECRET")
    if missing:
        raise AppError("Missing " + ", ".join(missing))
    if settings.youtube_redirect_uri.startswith("http://"):
        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"
    os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"


def build_flow(scopes: list[str] | None = None) -> Flow:
    require_google_settings()
    settings = get_settings()
    return Flow.from_client_config(
        {
            "web": {
                "client_id": settings.youtube_client_id,
                "client_secret": settings.youtube_client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [settings.youtube_redirect_uri],
            }
        },
        scopes=scopes or YOUTUBE_SCOPES,
        redirect_uri=settings.youtube_redirect_uri,
        autogenerate_code_verifier=False,
    )


def authorization_url(channel_id: str) -> str:
    flow = build_flow()
    url, _state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
        state=issue_token(f"yt:{channel_id}", get_settings().auth_secret, ttl_seconds=600),
    )
    return url


def read_oauth_state(state: str) -> str:
    kind, channel_id = read_any_oauth_state(state)
    if kind != "yt":
        raise AppError("YouTube connection expired. Start it again from Settings.", 400)
    return channel_id


def read_any_oauth_state(state: str) -> tuple[str, str]:
    """("yt" or "gd", channel id). Google Drive reuses the YouTube redirect, so the state says which."""
    subject = read_token(state or "", get_settings().auth_secret)
    if not subject or subject.split(":", 1)[0] not in ("yt", "gd") or ":" not in subject:
        raise AppError("Google connection expired. Start it again from Settings.", 400)
    kind, channel_id = subject.split(":", 1)
    return kind, channel_id


def save_token(db, channel_id, credentials: Credentials, *, by_owner: bool = False) -> OAuthCredential:
    row = db.scalars(
        select(OAuthCredential).where(
            OAuthCredential.channel_id == channel_id,
            OAuthCredential.provider == "youtube",
        )
    ).first()
    expiry = credentials.expiry
    if expiry is not None and expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    if row is None:
        row = OAuthCredential(channel_id=channel_id, provider="youtube", access_token="")
        db.add(row)
    row.access_token = credentials.token or ""
    if credentials.refresh_token:
        row.refresh_token = credentials.refresh_token
    row.token_expiry = expiry
    row.scopes = list(credentials.scopes or YOUTUBE_SCOPES)
    row.updated_at = utcnow()
    if by_owner:
        row.signed_in_at = utcnow()
    from app.modules.ops.alerts import YOUTUBE_AUTH, resolve_alerts

    resolve_alerts(db, kind=YOUTUBE_AUTH, channel_id=channel_id, commit=False)
    db.commit()
    db.refresh(row)
    return row


def load_credentials(db, channel_id) -> Credentials:
    require_google_settings()
    row = db.scalars(
        select(OAuthCredential).where(
            OAuthCredential.channel_id == channel_id,
            OAuthCredential.provider == "youtube",
        )
    ).first()
    if row is None:
        raise AppError("Connect YouTube in Settings before uploading or reading analytics", 400)
    settings = get_settings()
    credentials = Credentials(
        token=row.access_token,
        refresh_token=row.refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=settings.youtube_client_id,
        client_secret=settings.youtube_client_secret,
        scopes=row.scopes or YOUTUBE_SCOPES,
    )
    expiry = as_utc(row.token_expiry)
    if expiry is not None:
        credentials.expiry = expiry.replace(tzinfo=None)
    if credentials.expired and credentials.refresh_token:
        try:
            credentials.refresh(Request())
        except RefreshError as exc:
            from app.modules.ops.alerts import YOUTUBE_AUTH, safe_raise_alert

            message = (
                "YouTube sign-in expired or was revoked. Reconnect YouTube in Settings. "
                "If this repeats weekly, publish your Google OAuth app (apps left in 'Testing' get 7-day tokens)."
            )
            safe_raise_alert(db, kind=YOUTUBE_AUTH, channel_id=channel_id, severity="error", message=message,
                             detail={"error": str(exc)[:300]})
            # 409, not 401: the app login is fine, only the YouTube connection needs redoing.
            # A 401 here made the browser treat it as an expired app session and log the user out.
            raise AppError(message, 409) from exc
        except Exception as exc:
            raise AppError(f"Could not reach Google to refresh the YouTube sign-in: {exc}", 503) from exc
        save_token(db, channel_id, credentials)
    return credentials
