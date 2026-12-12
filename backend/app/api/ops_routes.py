"""Operator endpoints: alerts, system status (workers, quota, storage) and manual maintenance."""

import uuid

from fastapi import APIRouter, Depends

from app.api.deps import get_current_user, get_db
from app.core.errors import AppError
from app.modules.channels.service import current_channel
from app.modules.ops.alerts import alert_out, open_alerts, resolve_alert

router = APIRouter()


@router.get("/alerts")
def list_alerts(db=Depends(get_db), _user: str = Depends(get_current_user)):
    channel = current_channel(db)
    return [alert_out(row) for row in open_alerts(db, channel.id)]


@router.post("/alerts/{alert_id}/resolve")
def dismiss_alert(alert_id: uuid.UUID, db=Depends(get_db), _user: str = Depends(get_current_user)):
    alert = resolve_alert(db, alert_id)
    if alert is None:
        raise AppError("Alert not found", 404)
    return alert_out(alert)


@router.get("/ops/status")
def ops_status(db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.core.storage_guard import storage_status
    from app.modules.ops.heartbeat import worker_status
    from app.modules.ops.quota import quota_status

    return {
        "workers": worker_status(),
        "youtube_quota": quota_status(db),
        "storage": storage_status().as_dict(),
    }


@router.post("/ops/sweep")
def run_sweep(db=Depends(get_db), _user: str = Depends(get_current_user)):
    from app.modules.ops.sweeper import sweep_stuck_work

    return sweep_stuck_work(db)
