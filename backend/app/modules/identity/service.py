"""Accounts, workspaces and invitations. Sign-up is invite-only."""

import hashlib
import re
import secrets
import time
import uuid
from datetime import timedelta

from sqlalchemy import or_, select

from app.core.config import get_settings
from app.core.crypto import encrypt
from app.core.errors import AppError
from app.core.passwords import hash_password, verify_password
from app.core.security import issue_token, read_token
from app.core.tenant import SECRET_NAMES, bind_channel, unbind
from app.core.time import as_utc, iso, utcnow
from app.models import Invitation, Membership, User, Workspace, WorkspaceSecret
from app.modules.channels.service import create_channel
from app.modules.content_library.backfill import ensure_content_library

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_FAILURES = 8
LOCK_SECONDS = 15 * 60
_failures: dict[str, list[float]] = {}


def normalize_email(value: str) -> str:
    email = (value or "").strip().lower()
    if not EMAIL.match(email) or len(email) > 254:
        raise AppError("Enter a valid email address", 422)
    return email


def normalize_phone(value: str) -> str:
    phone = re.sub(r"[\s\-()]", "", value or "")
    if not re.fullmatch(r"\+[1-9]\d{7,14}", phone):
        raise AppError("Enter the phone number with country code, for example +919876543210", 422)
    return phone


def check_password(password: str) -> None:
    if len(password or "") < 8 or password.isdigit() or password.isalpha():
        raise AppError("Use at least 8 characters with letters and numbers", 422)


def user_out(user: User) -> dict:
    return {
        "id": str(user.id), "email": user.email, "phone": user.phone, "full_name": user.full_name,
        "is_admin": user.is_admin, "is_active": user.is_active, "created_at": iso(user.created_at),
        "username": user.full_name,
    }


def token_for(user: User) -> str:
    return issue_token(f"u:{user.id}:{user.token_version}", get_settings().auth_secret)


def user_for_token(db, token: str | None) -> User | None:
    subject = read_token(token or "", get_settings().auth_secret)
    if not subject or not subject.startswith("u:"):
        return None
    _, user_id, version = subject.split(":")
    user = db.get(User, uuid.UUID(user_id))
    if user is None or not user.is_active or user.token_version != int(version):
        return None
    return user


def workspace_of(db, user: User) -> Workspace:
    workspace = db.scalars(
        select(Workspace).join(Membership, Membership.workspace_id == Workspace.id)
        .where(Membership.user_id == user.id).order_by(Membership.created_at.asc())
    ).first()
    if workspace is None:
        raise AppError("Your account has no workspace", 403)
    return workspace


def authenticate(db, identifier: str, password: str) -> User:
    key = (identifier or "").strip().lower()
    now = time.monotonic()
    recent = [t for t in _failures.get(key, []) if now - t < LOCK_SECONDS]
    if len(recent) >= MAX_FAILURES:
        raise AppError("Too many attempts. Wait 15 minutes and try again.", 429)
    phone = re.sub(r"[\s\-()]", "", key)
    user = db.scalars(select(User).where(or_(User.email == key, User.phone == phone))).first()
    if user is None or not user.is_active or not verify_password(password, user.password_hash):
        _failures[key] = [*recent, now]
        raise AppError("Invalid email, phone number or password", 401)
    _failures.pop(key, None)
    return user


def create_user(db, *, email: str, password: str, full_name: str, phone: str | None, is_admin: bool = False) -> User:
    email = normalize_email(email)
    phone = normalize_phone(phone) if phone else None
    check_password(password)
    name = (full_name or "").strip()
    if not name:
        raise AppError("Enter your full name", 422)
    clash = User.email == email if phone is None else or_(User.email == email, User.phone == phone)
    if db.scalars(select(User).where(clash)).first():
        raise AppError("An account with this email or phone number already exists", 409)
    user = User(email=email, phone=phone, full_name=name[:200], password_hash=hash_password(password), is_admin=is_admin)
    db.add(user)
    db.flush()
    return user


def create_workspace(db, user: User) -> Workspace:
    workspace = Workspace(name=f"{user.full_name}'s workspace"[:200])
    db.add(workspace)
    db.flush()
    db.add(Membership(workspace_id=workspace.id, user_id=user.id, role="owner"))
    channel = create_channel(db, workspace.id, name=f"{user.full_name}'s channel"[:200])
    bind_channel(db, channel)
    ensure_content_library(db, channel)
    return workspace


# ---------------------------------------------------------------- invitations

def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def invitation_out(row: Invitation) -> dict:
    status = "accepted" if row.accepted_at else "expired" if as_utc(row.expires_at) < utcnow() else "pending"
    return {"id": str(row.id), "email": row.email, "status": status,
            "expires_at": iso(row.expires_at), "created_at": iso(row.created_at)}


def invite(db, admin: User, email: str) -> dict:
    email = normalize_email(email)
    if db.scalars(select(User).where(User.email == email)).first():
        raise AppError("This email already has an account", 409)
    for row in db.scalars(select(Invitation).where(Invitation.email == email, Invitation.accepted_at.is_(None))):
        db.delete(row)
    token = secrets.token_urlsafe(32)
    row = Invitation(
        email=email, token_hash=_digest(token), invited_by=admin.id,
        expires_at=utcnow() + timedelta(hours=get_settings().invitation_ttl_hours),
    )
    db.add(row)
    db.commit()
    # The token is only ever shown here; the database keeps its hash.
    return {**invitation_out(row), "link": f"{get_settings().frontend_origin}/accept-invite?token={token}"}


def open_invitation(db, token: str) -> Invitation:
    row = db.scalars(select(Invitation).where(Invitation.token_hash == _digest(token or ""))).first()
    if row is None or row.accepted_at or as_utc(row.expires_at) < utcnow():
        raise AppError("This invitation is no longer valid. Ask for a new one.", 404)
    return row


def accept_invitation(db, token: str, *, full_name: str, phone: str, password: str) -> User:
    row = open_invitation(db, token)
    if not phone:
        raise AppError("Enter your phone number", 422)
    unbind(db)
    user = create_user(db, email=row.email, password=password, full_name=full_name, phone=phone)
    row.accepted_at = utcnow()
    create_workspace(db, user)
    db.commit()
    unbind(db)
    return user


# ---------------------------------------------------------------- AI keys

def key_status(db, workspace: Workspace) -> list[dict]:
    stored = set(db.scalars(select(WorkspaceSecret.name).where(WorkspaceSecret.workspace_id == workspace.id)))
    settings = get_settings()
    return [
        {"name": name, "saved": name in stored,
         "from_server": name not in stored and workspace.uses_env_keys and bool(getattr(settings, name))}
        for name in SECRET_NAMES
    ]


def save_keys(db, workspace: Workspace, values: dict[str, str]) -> None:
    """Store or remove keys. An empty string removes one. Values are never sent back to the browser."""
    for name, value in values.items():
        if name not in SECRET_NAMES:
            raise AppError(f"Unknown key: {name}", 422)
        value = (value or "").strip()
        if len(value) > 500:
            raise AppError("That key is too long", 422)
        row = db.scalars(select(WorkspaceSecret).where(
            WorkspaceSecret.workspace_id == workspace.id, WorkspaceSecret.name == name)).first()
        if not value:
            if row:
                db.delete(row)
        elif row:
            row.value, row.updated_at = encrypt(value), utcnow()
        else:
            db.add(WorkspaceSecret(workspace_id=workspace.id, name=name, value=encrypt(value)))
    db.commit()
