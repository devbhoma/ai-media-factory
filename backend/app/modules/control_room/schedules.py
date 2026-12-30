"""Schedules of all shows in one place: Shorts and long videos, the owner's checks, clashes and taking turns.

A show's Shorts days and times stay in series.schedule (its own Schedule tab edits the same field). Switching a
schedule off clears that field and remembers the days in series.automation, so it can be switched on again.
"""

from __future__ import annotations

import uuid
from statistics import median
from types import SimpleNamespace

from sqlalchemy import func, select

from app.core.errors import AppError
from app.core.time import as_utc
from app.models import Channel, Episode, Script, Series, TopicIdea, WorkTask
from app.modules.autopilot.release import SLOT_TOLERANCE
from app.modules.autopilot.show_schedule import DAY_NAMES, describe, normalize_schedule, upcoming_slots
from app.modules.compilations.service import MIN_EPISODES, candidates
from app.modules.new_video.suggest import not_from_schedule
from app.modules.video_types.registry import spec_for

FORMATS = ("short", "long")
SOURCES = ("joined", "prepared")
WEEK = 7 * 24 * 60


def _options(series: Series, fmt: str) -> dict:
    saved = (series.automation or {}).get(fmt) or {}
    return {"check_script": saved.get("check_script", True), "check_video": saved.get("check_video", True),
            "make": bool(saved.get("make")), "kept": saved.get("kept"), "source": saved.get("source", "joined")}


def _schedule(series: Series, fmt: str) -> dict | None:
    return series.schedule if fmt == "short" else series.long_schedule


def plan_out(series: Series, fmt: str) -> dict:
    options, schedule = _options(series, fmt), _schedule(series, fmt)
    shown = schedule or options["kept"] or {"days": [], "times": []}
    out = {"on": bool(schedule), "days": shown["days"], "times": shown["times"], "rule": describe(schedule) if schedule else "Off",
           "check_script": options["check_script"], "check_video": options["check_video"], "make": options["make"]}
    if fmt == "long":
        out["source"] = options["source"]
    return out


def _normal(value: dict | None) -> dict:
    value = value or {}
    schedule = normalize_schedule({"days": value.get("days"), "times": value.get("times")})
    if value.get("on") and schedule is None:
        raise AppError("Pick at least one day and one time, or switch the schedule off", 422)
    if value.get("source") not in (None, *SOURCES):
        raise AppError("Long videos are joined from Shorts or made from a prepared story", 422)
    return {"on": bool(value.get("on")), "schedule": schedule, "make": bool(value.get("make")), "check_script": bool(value.get("check_script", True)),
            "check_video": bool(value.get("check_video", True)), "source": value.get("source") or "joined"}


def makes_itself(series: Series) -> bool:
    """The owner switched on that this show's Shorts are made for its publish times. Long videos: not yet."""

    return series.status == "active" and bool(series.schedule) and _options(series, "short")["make"] and not not_from_schedule(series)


def show(db, channel: Channel, series_id: uuid.UUID) -> Series:
    series = db.get(Series, series_id)
    if series is None or series.channel_id != channel.id:
        raise AppError("Show not found", 404)
    return series


def active_shows(db, channel: Channel) -> list[Series]:
    return list(db.scalars(select(Series).where(Series.channel_id == channel.id, Series.status == "active")
                           .order_by(Series.sort_order, Series.created_at)).all())


# ---------------------------------------------------------------- clashes

def week_minutes(schedule: dict | None) -> list[int]:
    """Every planned time of a week, as minutes since Monday 00:00."""

    if not schedule:
        return []
    return [day * 1440 + int(time[:2]) * 60 + int(time[3:5]) for day in schedule["days"] for time in schedule["times"]]


def clashes(plans: list[tuple[str, str, str, dict | None]]) -> list[dict]:
    """Times that two plans share. `plans`: (show id, show name, format, schedule)."""

    room = int(SLOT_TOLERANCE.total_seconds() // 60)
    slots = [(minute, sid, name, fmt) for sid, name, fmt, schedule in plans for minute in week_minutes(schedule)]
    pairs: dict[tuple, dict] = {}
    for index, (minute, sid, name, fmt) in enumerate(slots):
        for other, oid, oname, ofmt in slots[index + 1:]:
            if (sid, fmt) == (oid, ofmt) and minute == other:
                continue
            apart = abs(minute - other)
            if min(apart, WEEK - apart) > room:
                continue
            row = pairs.setdefault((sid, fmt, oid, ofmt), {
                "a": {"id": sid, "name": name, "format": fmt}, "b": {"id": oid, "name": oname, "format": ofmt}, "slots": []})
            row["slots"].append({"day": minute // 1440, "time": f"{minute % 1440 // 60:02d}:{minute % 60:02d}"})
    out = list(pairs.values())
    for row in out:
        row["slots"].sort(key=lambda slot: (slot["day"], slot["time"]))
        row["when"] = ", ".join(f"{DAY_NAMES[slot['day']]} {slot['time']}" for slot in row["slots"])
        # Two shows can share the days when they have at least one each.
        row["can_take_turns"] = row["a"]["id"] != row["b"]["id"] and row["a"]["format"] == row["b"]["format"] == "short" \
            and len(row["slots"]) >= 2
    return out


def _plans(series_rows: list[Series], replace: dict | None = None) -> list[tuple]:
    replace = replace or {}
    return [(str(series.id), series.name, fmt, replace.get((series.id, fmt), _schedule(series, fmt)))
            for series in series_rows for fmt in FORMATS]


# ---------------------------------------------------------------- effect

def minutes_per_video(db, series: Series, fmt: str) -> int:
    """Mac time of one video: measured on this show's last tasks, else a careful guess."""

    if fmt == "long":
        return 10
    spent: dict[str, list[float]] = {}
    for task in db.scalars(select(WorkTask).where(
            WorkTask.series_id == series.id, WorkTask.status == "done", WorkTask.kind.in_(("render", "script", "story")),
            WorkTask.started_at.is_not(None), WorkTask.finished_at.is_not(None)).order_by(WorkTask.finished_at.desc()).limit(40)):
        spent.setdefault(task.kind, []).append((as_utc(task.finished_at) - as_utc(task.started_at)).total_seconds() / 60)
    latest = db.scalars(select(Script.video_type).join(TopicIdea, TopicIdea.id == Script.topic_id).where(
        TopicIdea.series_id == series.id, Script.video_type.is_not(None), Script.video_type != "compilation")
        .order_by(Script.created_at.desc()).limit(1)).first()
    pictures = bool(latest) and spec_for(latest).needs_image_provider
    guess = {"story": 2, "script": 6, "render": 30 if pictures else 6}
    return max(1, round(sum(median(spent[kind]) if len(spent.get(kind, [])) >= 3 else guess[kind] for kind in guess)))


def effect(db, channel: Channel, series: Series, body: dict) -> dict:
    """What a schedule would mean, before it is saved."""

    wanted = {fmt: _normal(body.get(fmt)) for fmt in FORMATS if body.get(fmt) is not None}
    new = {(series.id, fmt): plan["schedule"] if plan["on"] else None for fmt, plan in wanted.items()}
    rows = active_shows(db, channel)
    if series not in rows:
        rows.append(series)
    counts = {fmt: len(week_minutes(new.get((series.id, fmt), _schedule(series, fmt)))) for fmt in FORMATS}
    minutes = sum(count * minutes_per_video(db, series, fmt) for fmt, count in counts.items())
    mine = [row for row in clashes(_plans(rows, new)) if str(series.id) in (row["a"]["id"], row["b"]["id"])]
    return {"shorts_a_week": counts["short"], "long_a_week": counts["long"], "minutes_a_week": minutes, "clashes": mine}


def save(db, channel: Channel, series: Series, body: dict) -> Series:
    automation = dict(series.automation or {})
    if (body.get("short") or {}).get("make") and not_from_schedule(series):
        raise AppError(not_from_schedule(series), 422)
    for fmt in FORMATS:
        if body.get(fmt) is None:
            continue
        plan = _normal(body[fmt])
        live = plan["schedule"] if plan["on"] else None
        if fmt == "short":
            series.schedule = live
        else:
            series.long_schedule = live
        automation[fmt] = {"check_script": plan["check_script"], "check_video": plan["check_video"], "source": plan["source"],
                           "make": plan["make"], "kept": plan["schedule"]}
    series.automation = automation
    db.commit()
    return series


def turns(a: dict, b: dict) -> tuple[dict, dict]:
    """Share the days both have at the same times: the first, third, ... to a, the others to b. Other days stay."""

    if a["times"] != b["times"]:
        raise AppError("Taking turns needs the same times for both shows. Change the times first.", 422)
    shared = [day for day in a["days"] if day in b["days"]]
    if not shared:
        raise AppError("These two shows are never on the same day at the same time, so there is nothing to share.", 422)
    if len(shared) < 2:
        raise AppError("They share only one day. Move one of them to another day or time.", 422)
    for_a, for_b = set(shared[::2]), set(shared[1::2])
    return ({"days": [d for d in a["days"] if d not in for_b], "times": a["times"]},
            {"days": [d for d in b["days"] if d not in for_a], "times": b["times"]})


def take_turns(db, channel: Channel, first: Series, second: Series, *, save_it: bool) -> dict:
    if first.id == second.id or not first.schedule or not second.schedule:
        raise AppError("Taking turns needs two shows with a schedule", 422)
    one, two = turns(first.schedule, second.schedule)
    if save_it:
        for series, schedule in ((first, one), (second, two)):
            series.schedule = schedule
            kept = _options(series, "short")
            series.automation = {**(series.automation or {}), "short": {**kept, "kept": schedule}}
        db.commit()
    return {"shows": [{"id": str(s.id), "name": s.name, "rule": describe(rule)} for s, rule in ((first, one), (second, two))]}


# ---------------------------------------------------------------- the two tabs

def _slots(db, channel: Channel, series: Series, days: int) -> list[dict]:
    out = []
    for fmt in FORMATS:
        schedule = _schedule(series, fmt)
        if not schedule:
            continue
        # upcoming_slots reads a show's id and schedule: a stand-in gives it the long schedule.
        for slot in upcoming_slots(db, channel, SimpleNamespace(id=series.id, schedule=schedule), days):
            out.append({**slot, "format": fmt})
    return sorted(out, key=lambda slot: slot["at"])


def spare_videos(db, channel: Channel) -> dict:
    """Per show: finished Shorts that passed their checks and are not on YouTube or booked."""

    rows = db.execute(select(TopicIdea.series_id, func.count()).join(Episode, Episode.topic_id == TopicIdea.id).where(
        Episode.channel_id == channel.id, Episode.state.in_(("qc_passed", "approved_for_upload")), Episode.format == "short",
        Episode.youtube_video_id.is_(None)).group_by(TopicIdea.series_id)).all()
    return dict(rows)


def schedule_view(db, channel: Channel) -> dict:
    rows, spare = active_shows(db, channel), spare_videos(db, channel)
    shows = []
    for series in rows:
        shows.append({
            "id": str(series.id), "name": series.name, "short": plan_out(series, "short"), "long": plan_out(series, "long"),
            "joinable": len(candidates(db, channel, series.id)), "join_needs": MIN_EPISODES,
            "note": not_from_schedule(series),
            "spare": spare.get(series.id, 0), "week": _slots(db, channel, series, 7),
        })
    return {"shows": shows, "clashes": clashes(_plans(rows)),
            "totals": {"shorts_a_week": sum(len(week_minutes(s.schedule)) for s in rows),
                       "long_a_week": sum(len(week_minutes(s.long_schedule)) for s in rows),
                       "minutes_a_week": sum(len(week_minutes(_schedule(s, fmt))) * minutes_per_video(db, s, fmt)
                                             for s in rows for fmt in FORMATS)}}


STEPS = ("idea", "story", "script", "video", "checked", "booked")
# Stage of a story on the board: (steps that are done, what it is doing or waiting for)
_STAGE = {"story_review": 1, "not_scripted": 2, "scripting": 2, "script_failed": 2, "script_rejected": 2, "script_draft": 2,
          "script_approved": 3, "rendering": 3, "qc_failed": 3, "ready": 4}


def production_view(db, channel: Channel, days: int = 14) -> dict:
    """The next slots of every show, and every video that is being made."""

    from datetime import datetime

    from app.modules.control_room.planner import slots_out
    from app.modules.episodes.board import build_board

    slots, work = [], slots_out(db, channel)
    for series in active_shows(db, channel):
        for slot in _slots(db, channel, series, days):
            if slot["booked"] and slot["other_show"]:
                continue  # listed with the show that has it
            at = as_utc(datetime.fromisoformat(slot["at"]))
            slots.append({**slot, "show": {"id": str(series.id), "name": series.name},
                          "makes_itself": slot["format"] == "short" and makes_itself(series),
                          "work": None if slot["booked"] or slot["format"] != "short" else work.get((str(series.id), at))})
    slots.sort(key=lambda slot: slot["at"])
    board = build_board(db)
    in_line = dict(db.execute(select(WorkTask.ref_id, WorkTask.status).where(
        WorkTask.kind == "render", WorkTask.status.in_(("waiting", "paused")))).all())
    making = []
    for column in board["columns"]:
        for card in column["cards"]:
            if card["kind"] == "story" and card["stage"] in _STAGE:
                resting = in_line.get(str(card["episode_id"])) if card["stage"] == "rendering" else None
                making.append({"id": card["id"], "title": card["title"], "show": card["series"], "steps_done": _STAGE[card["stage"]],
                               "stage": resting or card["stage"],
                               "stage_label": {"waiting": "Waiting for its turn", "paused": "Paused"}.get(resting, card["stage_label"]), "needs_you": card["needs_you"],
                               "href": f"/production/{card['episode_id']}" if card["episode_id"] and card["stage"] in ("rendering", "qc_failed", "ready") else card["href"],
                               "updated_at": card["updated_at"]})
    making.sort(key=lambda row: (row["steps_done"], row["updated_at"] or ""), reverse=True)
    booked = sum(1 for slot in slots if slot["booked"])
    return {"steps": STEPS, "slots": slots, "making": making[:60], "booked": booked, "empty": len(slots) - booked, "days": days}

