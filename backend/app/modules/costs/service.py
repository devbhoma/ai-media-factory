import uuid

from sqlalchemy import select

from app.core.time import as_utc, iso, ist_month_start
from app.models import APIUsage


def record_usage(
    db,
    *,
    channel_id: uuid.UUID,
    provider: str,
    operation: str,
    units: float = 0,
    estimated_cost_usd: float = 0,
    episode_id: uuid.UUID | None = None,
    detail: dict | None = None,
) -> APIUsage:
    row = APIUsage(
        channel_id=channel_id,
        episode_id=episode_id,
        provider=provider,
        operation=operation,
        units=units,
        estimated_cost_usd=round(float(estimated_cost_usd or 0), 6),
        detail={**(detail or {}), "priced": 2},  # 2 = priced from prices.py; older rows: see reprice.py
    )
    db.add(row)
    return row


def cost_summary(db, channel_id: uuid.UUID) -> dict:
    rows = list(
        db.scalars(select(APIUsage).where(APIUsage.channel_id == channel_id)).all()
    )
    start = ist_month_start()
    month_rows = [row for row in rows if as_utc(row.created_at) and as_utc(row.created_at) >= start]
    by_provider: dict[str, dict] = {}
    for row in month_rows:
        bucket = by_provider.setdefault(
            row.provider, {"provider": row.provider, "cost": 0.0, "units": 0.0}
        )
        bucket["cost"] += row.estimated_cost_usd or 0
        bucket["units"] += row.units or 0
    providers = []
    for item in by_provider.values():
        item["cost"] = round(item["cost"], 4)
        item["units"] = round(item["units"], 2)
        providers.append(item)
    providers.sort(key=lambda item: item["cost"], reverse=True)
    recent = sorted(rows, key=lambda row: as_utc(row.created_at) or row.created_at, reverse=True)[:20]
    return {
        "month_to_date_usd": round(sum(item["cost"] for item in providers), 4),
        "by_provider": providers,
        "recent": [
            {
                "id": str(row.id),
                "provider": row.provider,
                "operation": row.operation,
                "units": row.units,
                "estimated_cost_usd": row.estimated_cost_usd,
                "episode_id": str(row.episode_id) if row.episode_id else None,
                "created_at": iso(row.created_at),
                "detail": row.detail,
            }
            for row in recent
        ],
    }
