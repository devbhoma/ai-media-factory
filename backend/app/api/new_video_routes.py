"""+ New video: start from an idea, follow it to a finished video."""

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import BaseModel, Field

from app.api.deps import get_current_user, get_db
from app.modules.new_video import service, suggest
from app.modules.new_video.service import NewVideoBody

router = APIRouter()


class ChooseBody(BaseModel):
    story_id: uuid.UUID


class NewStoriesBody(BaseModel):
    guidance: str = Field(default="", max_length=300)


@router.get("/new-video/ideas")
def get_saved_ideas(series_id: uuid.UUID | None = None, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return suggest.saved_ideas(db, series_id)


@router.post("/new-video/suggest")
def post_suggest(body: suggest.SuggestBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return suggest.suggest(db, body)


@router.post("/episodes/{episode_id}/publish/suggest")
def post_youtube_text(episode_id: uuid.UUID, body: suggest.YouTubeTextBody, db=Depends(get_db),
                      _user: str = Depends(get_current_user)):
    return suggest.youtube_text(db, episode_id, body)


@router.post("/new-video", status_code=202)
def post_new_video(body: NewVideoBody, background: BackgroundTasks, db=Depends(get_db),
                   _user: str = Depends(get_current_user)):
    return service.create_video(db, background, body)


@router.get("/new-video/{topic_id}")
def get_new_video(topic_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return service.video_status(db, topic_id)


@router.post("/new-video/{topic_id}/stories", status_code=202)
def post_new_stories(topic_id: uuid.UUID, body: NewStoriesBody, background: BackgroundTasks, db=Depends(get_db),
                     _user: str = Depends(get_current_user)):
    return service.new_stories(db, background, topic_id, body.guidance.strip())


@router.post("/new-video/{topic_id}/choose", status_code=202)
def post_choose(topic_id: uuid.UUID, body: ChooseBody, background: BackgroundTasks, db=Depends(get_db),
                _user: str = Depends(get_current_user)):
    return service.choose_story(db, background, topic_id, body.story_id)
