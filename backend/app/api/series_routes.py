import uuid
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends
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
    name_variants: list[str] | None = Field(default=None, max_length=12)
    voice_locks: dict[str, dict] | None = None


class SeriesBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = Field(default=None, max_length=120)
    pillar: str | None = None
    premise: str | None = Field(default=None, max_length=1200)
    lesson_focus: str | None = Field(default=None, max_length=600)
    audience: str | None = Field(default=None, max_length=200)
    language: Literal["hi", "en", ""] | None = None
    content_nature: Literal["fiction", "factual", "mixed"] | None = None
    status: Literal["active", "paused", "archived"] | None = None
    seed_keywords: list[str] | None = Field(default=None, max_length=12)
    cast_ids: list[uuid.UUID] | None = Field(default=None, max_length=6)
    cast: list[CastBody] | None = Field(default=None, max_length=6)
    template_id: uuid.UUID | None = None
    schedule: dict | None = None
    image_provider: str | None = Field(default=None, max_length=32)


class CountBody(BaseModel):
    count: int = Field(default=6, ge=1, le=12)


def sprites_out(character: Character) -> dict:
    from app.modules.image_generation.sprites import VARIANTS

    data = character.sprite_set or {}
    variants = data.get("variants") or {}
    return {
        "status": data.get("status", "none"), "done": len(variants), "total": len(VARIANTS),
        "error": data.get("error", ""),
        "variants": [{"name": v.name, "url": f"/api/cast/{character.id}/sprites/{v.name}"} for v in VARIANTS
                     if v.name in variants],
    }


def cast_out(character: Character) -> dict:
    spec = service.cast_spec(character)
    return {
        "id": str(character.id), "name": character.name, "kind": character.kind, "rig_type": character.rig_type,
        "role": character.role, "personality": character.personality, "description": character.description,
        "appearance_prompt": character.appearance_prompt, "voice": character.voice_profile or {},
        "name_variants": character.name_variants or [], "voice_locks": character.voice_locks or {},
        "look": {key: getattr(spec, key) for key in service.LOOK_FIELDS},
        "reference_image": f"/api/cast/{character.id}/reference" if character.reference_sheet_path else None,
        "sprites": sprites_out(character),
        "updated_at": iso(character.updated_at),
    }


def series_out(series: Series) -> dict:
    return {
        "id": str(series.id), "name": series.name, "pillar": series.pillar, "premise": series.premise,
        "lesson_focus": series.lesson_focus, "audience": series.audience, "language": series.language,
        "content_nature": series.content_nature, "status": series.status, "seed_keywords": series.seed_keywords or [],
        "cast_ids": series.cast_ids or [], "template_id": str(series.template_id) if series.template_id else None,
        "schedule": series.schedule or None, "image_provider": series.image_provider,
        "updated_at": iso(series.updated_at),
    }


def _payload(body: BaseModel) -> dict:
    data = body.model_dump(exclude_unset=True)
    if "cast_ids" in data and data["cast_ids"] is not None:
        data["cast_ids"] = [str(cid) for cid in data["cast_ids"]]
    return data


@router.get("/shows")
def get_shows(db=Depends(get_db), _user: str = Depends(get_current_user)):
    """Every show with its counts, next slots and what waits for the owner; "other" holds videos without a show."""

    from app.modules.episodes.shows import shows_overview

    return {"shows": shows_overview(db)}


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


@router.get("/series/{series_id}/schedule")
def get_series_schedule(series_id: uuid.UUID, days: int = 14, db=Depends(get_db), _user: str = Depends(get_current_user)):
    """The show's upcoming slots and the video booked on each (or none)."""

    from app.modules.autopilot.show_schedule import describe, upcoming_slots

    channel = current_channel(db)
    series = service.get_series(db, channel, series_id)
    return {"rule": describe(series.schedule), "schedule": series.schedule or None,
            "slots": upcoming_slots(db, channel, series, max(1, min(days, 60)))}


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


def _make_sprites(character_id: str) -> None:
    """Background job: paint the sprite set, saving progress after each variant (a restart resumes)."""

    import logging

    from app.core.db import get_session
    from app.core.tenant import bind_channel_id
    from app.core.time import iso as _iso, utcnow
    from app.modules.costs.service import record_usage
    from app.modules.image_generation.service import image_provider_for
    from app.modules.image_generation.sprites import make_sprite_set
    from app.modules.work.context import checkpoint, progress as work_progress

    db = get_session()
    try:
        character = db.get(Character, uuid.UUID(character_id))
        if character is None:
            return
        channel = bind_channel_id(db, character.channel_id)

        def progress(done: int, total: int, variants: dict) -> None:
            work_progress("Painting the character", 100 * done / max(1, total), f"picture {min(done + 1, total)} of {total}")
            character.sprite_set = {"status": "making", "variants": variants, "done": len(variants), "total": total,
                                    "error": "", "updated_at": _iso(utcnow())}
            db.commit()
            checkpoint()

        try:
            result = make_sprite_set(image_provider_for(channel), character, on_progress=progress)
            character.sprite_set = result
            record_usage(db, channel_id=channel.id, episode_id=None, provider="image", operation="sprite_set",
                         units=len(result["variants"]), estimated_cost_usd=result.get("cost_usd", 0.0),
                         detail={"character": character.name})
        except Exception as exc:  # shown on the cast card; finished variants are kept for the retry
            logging.getLogger(__name__).warning("Sprite set failed for %s: %s", character_id, exc)
            current = dict(character.sprite_set or {})
            current.update({"status": "failed", "error": str(exc)[:400], "updated_at": _iso(utcnow())})
            character.sprite_set = current
        db.commit()
    finally:
        db.close()


@router.post("/cast/{character_id}/sprites")
def make_cast_sprites(character_id: uuid.UUID, background: BackgroundTasks, db=Depends(get_db),
                      _user: str = Depends(get_current_user)):
    """Paint the cast member's sprite set (about 14 pictures, a few minutes) in the background."""
    from app.core.errors import AppError
    from app.core.time import iso as _iso, utcnow
    from app.modules.image_generation.service import image_provider_for

    channel = current_channel(db)
    character = service.get_cast_member(db, channel, character_id)
    if (character.sprite_set or {}).get("status") == "making":
        return cast_out(character)
    if not character.reference_sheet_path:
        raise AppError("Draw the reference picture first: every sprite is painted from it.", 422)
    try:
        provider = image_provider_for(channel)
    except RuntimeError as exc:
        raise AppError(str(exc), 422) from exc
    if not getattr(provider, "supports_references", False):
        raise AppError("Sprite sets need an image provider that follows reference pictures: OpenAI, or Gemini with "
                       "image quota (billing on). The free illustrator can't keep the character the same.", 422)
    current = dict(character.sprite_set or {})
    current.update({"status": "making", "error": "", "updated_at": _iso(utcnow())})
    character.sprite_set = current
    db.commit()
    from app.modules.work.queue import submit

    character_id = str(character.id)
    submit(db, "pictures", character_id, background=background, celery=lambda: _make_sprites(character_id))
    db.refresh(character)
    return cast_out(character)


@router.get("/cast/{character_id}/sprites/{name}")
def cast_sprite(character_id: uuid.UUID, name: str, db=Depends(get_db), _user: str = Depends(get_current_user)):
    from pathlib import Path

    from app.core.errors import AppError

    character = service.get_cast_member(db, current_channel(db), character_id)
    path = ((character.sprite_set or {}).get("variants") or {}).get(name)
    if not path or not Path(path).is_file():
        raise AppError("No such sprite", 404)
    return FileResponse(path, media_type="image/png")


class CompilationBody(BaseModel):
    episode_ids: list[str] | None = Field(default=None, max_length=20)


@router.get("/series/{series_id}/compilation")
def compilation_candidates(series_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    """Finished Shorts of the series that a long video can be made from."""
    from app.modules.compilations.service import MIN_EPISODES, candidates

    channel = current_channel(db)
    service.get_series(db, channel, series_id)
    return {"episodes": candidates(db, channel, series_id), "min_episodes": MIN_EPISODES}


@router.post("/series/{series_id}/compilation")
def make_compilation(series_id: uuid.UUID, body: CompilationBody, background: BackgroundTasks, db=Depends(get_db),
                     _user: str = Depends(get_current_user)):
    """Start a 16:9 long video from the series' finished Shorts; it appears in Episodes for approval."""
    from app.modules.compilations.service import render_compilation, start_compilation

    episode = start_compilation(db, current_channel(db), series_id, body.episode_ids)
    from app.modules.work.queue import submit

    episode_id = str(episode.id)
    submit(db, "compilation", episode_id, background=background, celery=lambda: render_compilation(episode_id))
    return {"episode_id": str(episode.id), "state": episode.state}
