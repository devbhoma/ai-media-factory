"""Facebook and Instagram: connect the account, post a video."""

import logging
import uuid
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.api.deps import get_current_user, get_db
from app.core.config import get_settings
from app.modules.channels.service import current_channel
from app.modules.publishing import meta, social_auto

router = APIRouter()
logger = logging.getLogger(__name__)


class PageBody(BaseModel):
    page_id: str = Field(min_length=1, max_length=64)


class AutoBody(BaseModel):
    on: bool


class PostBody(BaseModel):
    platforms: list[Literal["facebook", "instagram"]] = Field(min_length=1, max_length=2)
    caption: str = Field(default="", max_length=5000)


@router.get("/meta/status")
def get_status(db=Depends(get_db), _user: str = Depends(get_current_user)):
    return meta.status(db, current_channel(db))


@router.get("/meta/oauth/start")
def oauth_start(db=Depends(get_db), _user: str = Depends(get_current_user)):
    return {"authorization_url": meta.authorization_url(current_channel(db).id)}


@router.get("/meta/oauth/callback")
def oauth_callback(code: str | None = None, state: str | None = None, error: str | None = None, db=Depends(get_db)):
    """Meta sends the browser back here. The signed state says which channel it is for."""
    flag = "error"
    if code and not error:
        try:
            flag = meta.connect(db, meta.read_state(state), code)
        except Exception as exc:
            db.rollback()
            logger.warning("Meta sign-in did not finish: %s", getattr(exc, "message", type(exc).__name__))
            flag = "no_page" if "No Facebook Page" in str(exc) else "permission" if "permission" in str(exc) else "error"
    return RedirectResponse(f"{get_settings().frontend_origin}/settings?meta={flag}")


@router.get("/meta/pages")
def get_pages(db=Depends(get_db), _user: str = Depends(get_current_user)):
    return meta.list_pages(db, current_channel(db))


@router.post("/meta/page")
def post_page(body: PageBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return meta.choose_page(db, current_channel(db), body.page_id)


@router.post("/meta/disconnect")
def post_disconnect(db=Depends(get_db), _user: str = Depends(get_current_user)):
    return meta.disconnect(db, current_channel(db))


@router.get("/meta/auto")
def get_auto(db=Depends(get_db), _user: str = Depends(get_current_user)):
    return social_auto.overview(db, current_channel(db))


@router.post("/meta/auto")
def post_auto(body: AutoBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return social_auto.switch(db, current_channel(db), body.on)


@router.get("/episodes/{episode_id}/social")
def get_social(episode_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return meta.overview(db, current_channel(db), episode_id)


@router.post("/episodes/{episode_id}/social")
def post_social(episode_id: uuid.UUID, body: PostBody, background: BackgroundTasks, db=Depends(get_db),
                _user: str = Depends(get_current_user)):
    return meta.start(db, current_channel(db), episode_id, body.platforms, body.caption, background=background)
