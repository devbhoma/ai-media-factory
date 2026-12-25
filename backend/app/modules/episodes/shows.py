"""Every show at a glance: how many ideas, scripts and videos it has, and what waits for the owner.

A show is a `Series`. Videos made before shows existed belong to none; they are summed up under the key "other".
"""

from __future__ import annotations

from sqlalchemy import func, select

from app.models import Episode, Series, TopicIdea
from app.modules.autopilot.show_schedule import describe, upcoming_slots
from app.modules.channels.service import current_channel
from app.modules.episodes.board import build_board

OTHER = "other"
WAITING = ("qc_passed", "qc_failed", "failed")
# A script waiting for its first render already has an episode row; it is not a video yet.
NOT_A_VIDEO = ("draft", "script_approved")


def shows_overview(db) -> list[dict]:
    channel = current_channel(db)
    states: dict = {}
    for series_id, state, count in db.execute(
        select(TopicIdea.series_id, Episode.state, func.count())
        .join(TopicIdea, TopicIdea.id == Episode.topic_id)
        .where(Episode.channel_id == channel.id).group_by(TopicIdea.series_id, Episode.state)
    ).all():
        states.setdefault(series_id, {})[state] = count
    covers: dict = {}
    for series_id, episode_id in db.execute(
        select(TopicIdea.series_id, Episode.id).join(TopicIdea, TopicIdea.id == Episode.topic_id)
        .where(Episode.channel_id == channel.id, Episode.thumbnail_path.is_not(None)).order_by(Episode.created_at.desc())
    ).all():
        covers.setdefault(series_id, []).append(str(episode_id))

    rows = list(db.scalars(select(Series).where(Series.channel_id == channel.id)
                           .order_by(Series.sort_order, Series.created_at)).all())
    out = [_show(db, channel, row, states.get(row.id, {}), covers.get(row.id, [])) for row in rows]
    if None in states:
        out.append(_show(db, channel, None, states[None], covers.get(None, [])))
    return out


def _show(db, channel, series: Series | None, states: dict, covers: list[str]) -> dict:
    board = build_board(db, series.id if series else None, no_show=series is None)
    totals = {column["key"]: column["total"] for column in board["columns"]}
    slots = []
    if series is not None and series.status == "active" and (series.schedule or {}).get("days"):
        slots = upcoming_slots(db, channel, series, 14)
    return {
        "id": str(series.id) if series else OTHER,
        "name": series.name if series else "Other videos",
        "premise": series.premise if series else "Videos made before shows, or without one.",
        "status": series.status if series else "active",
        "rule": describe(series.schedule) if series else "",
        "counts": {
            "ideas": totals["ideas"] + totals["stories"],
            "scripts": totals["scripts"],
            "videos": sum(n for state, n in states.items() if state not in NOT_A_VIDEO),
            "published": states.get("public", 0) + states.get("unlisted", 0),
            "scheduled": states.get("scheduled", 0),
            "waiting": sum(states.get(state, 0) for state in WAITING),
        },
        "covers": covers[:3],
        "next_video": next((slot for slot in slots if slot["booked"] and not slot["other_show"]), None),
        "next_empty": next((slot["at"] for slot in slots if not slot["booked"]), None),
    }
