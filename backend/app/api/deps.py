from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings
from app.core.db import get_session
from app.core.security import read_token

bearer = HTTPBearer(auto_error=False)


def get_db():
    db = get_session()
    try:
        yield db
    finally:
        db.close()


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> str:
    settings = get_settings()
    token = credentials.credentials if credentials else None
    if not token:
        token = request.cookies.get("mf_session")
    subject = read_token(token or "", settings.auth_secret)
    if subject != settings.admin_username:
        raise HTTPException(status_code=401, detail="Login required")
    return subject
