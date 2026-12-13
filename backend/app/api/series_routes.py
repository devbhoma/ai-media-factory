import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import get_current_user, get_db
from app.api.serialize import topic_out
from app.core.time import iso
from app.models import Character, Series
from app.modules.channels.service import current_channel
from app.modules.series import service

router = APIRouter()


class Look(BaseModel):
    model_config = ConfigDict(extra="ignore")
    costume: str | None = None
    skin_color: str | None = None
    outfit_color: str | None = None
    accent: str | None = None
    hair_style: str | None = None
    hair_color: str | None = None
    accessory: str | None = None


class Voice(BaseModel):
    gender: Literal["female", "male", "neutral", ""] = ""
    age: Literal["child", "young", "adult", "elder", ""] = ""


class CastBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = Field(default=None, max_length=80)
    kind: str | None = None
    rig_type: str | None = None
    role: str | None = Field(default=None, max_length=60)
    personality: str | None = Field(default=None, max_length=400)
    description: str | None = Field(default=None, max_length=600)
    appearance_prompt: str | None = Field(default=None, max_length=400)
    look: Look | None = None
    voice: Voice | None = None


class SeriesBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = Field(default=None, max_length=120)
    pillar: str | None = None
    premise: str | None = Field(default=None, max_length=1200)
    lesson_focus: str | None = Field(default=None, max_length=600)
    audience: str | None = Field(default=None, max_length=200)
    language: Literal["hi", "en", ""] | None = None
    content_nature: Literal["fiction", "factual", "mixed"] | None = None
    status: Literal["active", "paused"] | None = None
    seed_keywords: list[str] | None = Field(default=None, max_length=12)
    cast_ids: list[uuid.UUID] | None = Field(default=None, max_length=6)
    cast: list[CastBody] | None = Field(default=None, max_length=6)


class CountBody(BaseModel):
    count: int = Field(default=6, ge=1, le=12)


def cast_out(character: Character) -> dict:
    spec = service.cast_spec(character)
    return {
        "id": str(character.id), "name": character.name, "kind": character.kind, "rig_type": character.rig_type,
        "role": character.role, "personality": character.personality, "description": character.description,
        "appearance_prompt": character.appearance_prompt, "voice": character.voice_profile or {},
        "look": {key: getattr(spec, key) for key in service.LOOK_FIELDS},
        "reference_image": f"/api/cast/{character.id}/reference" if character.reference_sheet_path else None,
        "updated_at": iso(character.updated_at),
    }


def series_out(series: Series) -> dict:
    return {
        "id": str(series.id), "name": series.name, "pillar": series.pillar, "premise": series.premise,
        "lesson_focus": series.lesson_focus, "audience": series.audience, "language": series.language,
        "content_nature": series.content_nature, "status": series.status, "seed_keywords": series.seed_keywords or [],
        "cast_ids": series.cast_ids or [], "updated_at": iso(series.updated_at),
    }


def _payload(body: BaseModel) -> dict:
    data = body.model_dump(exclude_unset=True)
    if "cast_ids" in data and data["cast_ids"] is not None:
        data["cast_ids"] = [str(cid) for cid in data["cast_ids"]]
    return data


@router.get("/series")
def get_series_list(db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    return {
        "series": [series_out(row) for row in service.list_series(db, channel)],
        "cast": [cast_out(row) for row in service.list_cast(db, channel)],
        "pillars": list(service.PILLARS),
        "kinds": list(service.KINDS),
    }


@router.post("/series", status_code=201)
def post_series(body: SeriesBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return series_out(service.create_series(db, current_channel(db), _payload(body)))


@router.patch("/series/{series_id}")
def patch_series(series_id: uuid.UUID, body: SeriesBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    data = _payload(body)
    data.pop("cast", None)
    return series_out(service.update_series(db, current_channel(db), series_id, data))


@router.delete("/series/{series_id}", status_code=204)
def remove_series(series_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    service.delete_series(db, current_channel(db), series_id)


@router.post("/series/suggest")
def suggest(body: CountBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return {"ideas": service.suggest_series(db, current_channel(db), body.count)}


@router.post("/series/{series_id}/topics")
def series_topics(series_id: uuid.UUID, body: CountBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    result = service.generate_topics(db, current_channel(db), series_id, body.count)
    return {"created": [topic_out(t) for t in result["created"]], "rejected": result["rejected"], "searches": result["searches"]}


@router.post("/cast", status_code=201)
def post_cast(body: CastBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return cast_out(service.create_cast_member(db, current_channel(db), _payload(body)))


@router.patch("/cast/{character_id}")
def patch_cast(character_id: uuid.UUID, body: CastBody, db=Depends(get_db), _user: str = Depends(get_current_user)):
    return cast_out(service.update_cast_member(db, current_channel(db), character_id, _payload(body)))


@router.delete("/cast/{character_id}", status_code=204)
def remove_cast(character_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    service.delete_cast_member(db, current_channel(db), character_id)


@router.post("/cast/{character_id}/reference")
def make_cast_reference(character_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    """Draw (or redraw) the cast member's reference picture with the channel's image provider."""
    from app.core.errors import AppError
    from app.modules.image_generation.service import image_provider_for
    from app.modules.image_generation.storybook import make_reference

    channel = current_channel(db)
    character = service.get_cast_member(db, channel, character_id)
    provider = image_provider_for(channel)
    if not getattr(provider, "real", False):
        raise AppError("Reference pictures need an image provider: choose Illustrated (free) or OpenAI in Settings.", 422)
    try:
        make_reference(provider, character)
    except RuntimeError as exc:
        raise AppError(f"The picture could not be made: {exc}", 502) from exc
    db.commit()
    db.refresh(character)
    return cast_out(character)


@router.get("/cast/{character_id}/reference")
def cast_reference(character_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    from pathlib import Path

    from app.core.errors import AppError

    character = service.get_cast_member(db, current_channel(db), character_id)
    if not character.reference_sheet_path or not Path(character.reference_sheet_path).is_file():
        raise AppError("No reference picture yet", 404)
    return FileResponse(character.reference_sheet_path, media_type="image/png")
