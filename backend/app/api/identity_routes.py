"""Sign-in, invitations, users and each workspace's own AI keys."""

import uuid

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import get_current_user, get_db, require_admin, signed_in_user
from app.core.errors import AppError
from app.core.passwords import hash_password, verify_password
from app.core.time import iso
from app.models import Invitation, ScheduledJobRun, User
from app.modules.identity import service as identity

router = APIRouter()


class LoginBody(BaseModel):
    identifier: str = Field(max_length=254)
    password: str = Field(max_length=200)


class AcceptBody(BaseModel):
    token: str = Field(max_length=200)
    full_name: str = Field(max_length=200)
    phone: str = Field(max_length=30)
    password: str = Field(max_length=200)


class InviteBody(BaseModel):
    email: str = Field(max_length=254)


class PasswordBody(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(max_length=200)


class ActiveBody(BaseModel):
    is_active: bool


class KeysBody(BaseModel):
    keys: dict[str, str]


def _start_session(response: Response, user: User) -> dict:
    token = identity.token_for(user)
    response.set_cookie("mf_session", token, httponly=True, samesite="lax", max_age=14 * 24 * 3600, path="/")
    return {"ok": True, "token": token, **identity.user_out(user)}


@router.post("/auth/login")
def login(body: LoginBody, response: Response, db=Depends(get_db)):
    return _start_session(response, identity.authenticate(db, body.identifier, body.password))


@router.post("/auth/logout")
def logout(response: Response, _user: str = Depends(get_current_user)):
    response.delete_cookie("mf_session", path="/")
    return {"ok": True}


@router.get("/auth/me")
def me(user: User = Depends(signed_in_user), db=Depends(get_db)):
    workspace = identity.workspace_of(db, user)
    return {**identity.user_out(user), "workspace": {"id": str(workspace.id), "name": workspace.name}}


@router.post("/auth/password")
def change_password(body: PasswordBody, response: Response, user: User = Depends(signed_in_user), db=Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise AppError("Current password is wrong", 400)
    identity.check_password(body.new_password)
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1
    db.commit()
    return _start_session(response, user)


@router.get("/invitations/{token}")
def read_invitation(token: str, db=Depends(get_db)):
    return {"email": identity.open_invitation(db, token).email}


@router.post("/invitations/accept")
def accept(body: AcceptBody, response: Response, db=Depends(get_db)):
    user = identity.accept_invitation(
        db, body.token, full_name=body.full_name, phone=body.phone, password=body.password
    )
    return _start_session(response, user)


@router.get("/admin/users")
def list_users(db=Depends(get_db), _admin: User = Depends(require_admin)):
    users = db.scalars(select(User).order_by(User.created_at.asc())).all()
    invitations = db.scalars(select(Invitation).where(Invitation.accepted_at.is_(None))).all()
    return {"users": [identity.user_out(u) for u in users],
            "invitations": [identity.invitation_out(i) for i in invitations]}


@router.post("/admin/invitations", status_code=201)
def create_invitation(body: InviteBody, db=Depends(get_db), admin: User = Depends(require_admin)):
    return identity.invite(db, admin, body.email)


@router.delete("/admin/invitations/{invitation_id}")
def revoke_invitation(invitation_id: uuid.UUID, db=Depends(get_db), _admin: User = Depends(require_admin)):
    row = db.get(Invitation, invitation_id)
    if row is None:
        raise AppError("Invitation not found", 404)
    db.delete(row)
    db.commit()
    return {"ok": True}


@router.patch("/admin/users/{user_id}")
def set_active(user_id: uuid.UUID, body: ActiveBody, db=Depends(get_db), admin: User = Depends(require_admin)):
    user = db.get(User, user_id)
    if user is None:
        raise AppError("User not found", 404)
    if user.id == admin.id:
        raise AppError("You cannot disable your own account", 409)
    user.is_active = body.is_active
    user.token_version += 1
    db.commit()
    return identity.user_out(user)


@router.get("/workspace/keys")
def get_keys(user: User = Depends(signed_in_user), db=Depends(get_db)):
    return identity.key_status(db, identity.workspace_of(db, user))


@router.put("/workspace/keys")
def put_keys(body: KeysBody, user: User = Depends(signed_in_user), db=Depends(get_db)):
    workspace = identity.workspace_of(db, user)
    identity.save_keys(db, workspace, body.keys)
    return identity.key_status(db, workspace)


@router.get("/admin/schedule")
def schedule_status(db=Depends(get_db), _admin: User = Depends(require_admin)):
    """Periodic jobs and their last run (filled only when the API runs the schedule itself)."""

    from app.core.config import get_settings
    from app.workers.celery_app import celery_app
    from app.workers.inline_scheduler import SKIP, should_run

    settings = get_settings()
    runs = {row.name: row for row in db.scalars(select(ScheduledJobRun)).all()}
    jobs = []
    for name, entry in celery_app.conf.beat_schedule.items():
        if name in SKIP:
            continue
        row = runs.get(name)
        jobs.append({
            "name": name,
            "schedule": str(entry["schedule"]),
            "last_run_at": iso(row.last_run_at) if row else None,
            "finished_at": iso(row.finished_at) if row and row.finished_at else None,
            "status": row.status if row else "never",
            "error": row.error if row else "",
        })
    mode = "api" if should_run(settings) else ("off" if settings.run_jobs_inline else "celery-beat")
    return {"mode": mode, "jobs": jobs}
