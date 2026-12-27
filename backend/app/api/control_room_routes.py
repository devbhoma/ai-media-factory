"""The Control room: administrator only."""

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.deps import get_db, require_admin
from app.core.errors import AppError
from app.models import User
from app.modules.channels.service import current_channel
from app.modules.control_room import planner, schedules, service
from app.modules.work import queue

router = APIRouter(prefix="/control-room")


@router.get("")
def get_overview(db=Depends(get_db), admin: User = Depends(require_admin)):
    return service.overview(db, admin)


@router.get("/system")
def get_system(db=Depends(get_db), admin: User = Depends(require_admin)):
    return service.system(db, admin)


@router.get("/production")
def get_production(db=Depends(get_db), _admin: User = Depends(require_admin)):
    return schedules.production_view(db, current_channel(db))


@router.post("/production/{slot_id}/{action}")
def post_slot(slot_id: uuid.UUID, action: str, db=Depends(get_db), admin: User = Depends(require_admin)):
    channel = current_channel(db)
    title = planner.act(db, channel, slot_id, action)
    queue.log_action(db, admin, f"slot {action}", title)
    return schedules.production_view(db, channel)


# ---------------------------------------------------------------- tasks

@router.get("/tasks/{task_id}")
def get_task(task_id: uuid.UUID, db=Depends(get_db), admin: User = Depends(require_admin)):
    found = service.task_detail(db, admin, task_id)
    if found is None:
        raise AppError("This task is no longer in the list", 404)
    return found


@router.post("/tasks/{task_id}/{action}")
def post_task_action(task_id: uuid.UUID, action: str, db=Depends(get_db), admin: User = Depends(require_admin)):
    task = queue.act(db, task_id, action, admin)
    return {"task": service.task_detail(db, admin, task.id) if task else None}


@router.post("/pause-all")
def post_pause_all(db=Depends(get_db), admin: User = Depends(require_admin)):
    queue.pause_all(db, True, admin)
    return {"paused": True}


@router.post("/resume-all")
def post_resume_all(db=Depends(get_db), admin: User = Depends(require_admin)):
    queue.pause_all(db, False, admin)
    return {"paused": False}


@router.post("/workers/{name}/{action}")
def post_worker(name: str, action: str, db=Depends(get_db), admin: User = Depends(require_admin)):
    queue.worker_action(db, name, action, admin)
    return service.workers(db)


@router.post("/jobs/{name}/{action}")
def post_job(name: str, action: str, db=Depends(get_db), admin: User = Depends(require_admin)):
    queue.periodic_action(db, name, action, admin)
    return {"periodic": service.periodic(db)}


# ---------------------------------------------------------------- schedules

class Plan(BaseModel):
    on: bool = False
    days: list[int] = Field(default_factory=list, max_length=7)
    times: list[str] = Field(default_factory=list, max_length=4)
    check_script: bool = True
    check_video: bool = True
    make: bool = False
    source: str | None = None


class ScheduleBody(BaseModel):
    short: Plan | None = None
    long: Plan | None = None


class TurnsBody(BaseModel):
    first: uuid.UUID
    second: uuid.UUID
    save: bool = False


@router.get("/schedule")
def get_schedule(db=Depends(get_db), _admin: User = Depends(require_admin)):
    return schedules.schedule_view(db, current_channel(db))


@router.post("/schedule/take-turns")
def post_turns(body: TurnsBody, db=Depends(get_db), admin: User = Depends(require_admin)):
    channel = current_channel(db)
    first, second = schedules.show(db, channel, body.first), schedules.show(db, channel, body.second)
    result = schedules.take_turns(db, channel, first, second, save_it=body.save)
    if body.save:
        queue.log_action(db, admin, "take turns", f"{first.name} / {second.name}",
                         "; ".join(f"{row['name']}: {row['rule']}" for row in result["shows"]))
    return result


@router.post("/schedule/{series_id}/preview")
def post_preview(series_id: uuid.UUID, body: ScheduleBody, db=Depends(get_db), _admin: User = Depends(require_admin)):
    channel = current_channel(db)
    return schedules.effect(db, channel, schedules.show(db, channel, series_id), body.model_dump())


@router.put("/schedule/{series_id}")
def put_schedule(series_id: uuid.UUID, body: ScheduleBody, db=Depends(get_db), admin: User = Depends(require_admin)):
    channel = current_channel(db)
    series = schedules.save(db, channel, schedules.show(db, channel, series_id), body.model_dump())
    planner.fill(db, channel)  # a switch that was just turned on starts now, not in five minutes
    queue.log_action(db, admin, "schedule", series.name, "; ".join(
        f"{fmt}: {schedules.plan_out(series, fmt)['rule']}" for fmt in schedules.FORMATS))
    return schedules.schedule_view(db, channel)
