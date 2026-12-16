from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.db import get_session
from app.core.tenant import bind_workspace
from app.models import User
from app.modules.identity.service import user_for_token, workspace_of

bearer = HTTPBearer(auto_error=False)


def get_db():
    db = get_session()
    try:
        yield db
    finally:
        db.close()


def signed_in_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db=Depends(get_db),
) -> User:
    """The signed-in user. Also scopes this request's database session to their workspace."""
    token = credentials.credentials if credentials else None
    if not token:
        token = request.cookies.get("mf_session")
    user = user_for_token(db, token)
    if user is None:
        raise HTTPException(status_code=401, detail="Login required")
    bind_workspace(db, workspace_of(db, user).id)
    return user


def get_current_user(user: User = Depends(signed_in_user)) -> str:
    return str(user.id)


def require_admin(user: User = Depends(signed_in_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Only the administrator can do this")
    return user
