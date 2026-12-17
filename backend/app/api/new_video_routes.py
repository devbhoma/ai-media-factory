"""+ New video: start from an idea, follow it to a finished video."""

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import BaseModel

from app.api.deps import get_current_user, get_db
from app.modules.new_video import service
from app.modules.new_video.service import NewVideoBody

router = APIRouter()


class ChooseBody(BaseModel):
    story_id: uuid.UUID


@router.post("/new-video", status_code=202)
def post_new_video(body: NewVideoBody, background: BackgroundTasks, db=Depends(get_db),
                   _user: str = Depends(get_current_user)):
    return service.create_video(db, background, body)


@router.get("/new-video/{topic_id}")
def get_new_video(topic_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return service.video_status(db, topic_id)


@router.post("/new-video/{topic_id}/choose", status_code=202)
def post_choose(topic_id: uuid.UUID, body: ChooseBody, background: BackgroundTasks, db=Depends(get_db),
                _user: str = Depends(get_current_user)):
    return service.choose_story(db, background, topic_id, body.story_id)
