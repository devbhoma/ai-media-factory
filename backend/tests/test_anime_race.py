"""The anime race: the cars move like cars, nothing is written on the screen as a subtitle, and a race goes through the portal."""

import math
from pathlib import Path

import pytest

from app.core.errors import AppError
from app.modules.channels.service import current_channel
from app.modules.video_rendering import anime_race
from app.modules.video_rendering import service as rendering
from app.modules.video_rendering.anime_race import episode as portal
from app.modules.video_rendering.anime_race import director, races, sound, voices


def _voice(race):
    return {key: {"who": who, "text": "", "seconds": 1.2, "mouth": [0.5] * 36} for key, (who, _) in voices.of(anime_race.source(race)).items()}


@pytest.mark.parametrize("race", list(races.RACES))
def test_the_cars_stay_on_the_road_and_never_drive_through_each_other(race):
    plan = races.plan(race, _voice(race))
    frames = round(plan["duration"] * plan["fps"])
    road = plan["track"]
    assert all(len(rows) == frames for rows in plan["cars"]) and len(plan["tau"]) == frames
    for rows in plan["cars"]:
        for x, y, z, *rest in rows[::5]:
            nearest = min(road, key=lambda p: (p[0] - x) ** 2 + (p[2] - z) ** 2)
            assert math.hypot(nearest[0] - x, nearest[2] - z) < 5.6  # half of the road is 6.4 m
            assert y > nearest[1] - .1
    if len(plan["cars"]) == 2:
        assert min(math.hypot(a[0] - b[0], a[2] - b[2]) for a, b in zip(*plan["cars"])) > 2.2
    shots = plan["shots"]
    assert shots[0]["start"] == 0 and shots[-1]["end"] == pytest.approx(plan["duration"])
    assert all(a["end"] == b["start"] for a, b in zip(shots, shots[1:]))  # no hole between two pictures


def test_every_line_belongs_to_one_race_and_the_king_can_read_his():
    assert sum(len(voices.of(race)) for race in races.RACES) == len(voices.LINES)
    assert set(races.RACES) == set(portal.SHEETS) == set(anime_race.COVER) == set(sound.EFFECTS)
    for who, phrases in voices.LINES.values():
        if voices.WHO[who][0].startswith("ur-"):  # this voice reads Urdu letters, not Hindi ones
            assert all(one[0] in voices.URDU for one in phrases)


@pytest.mark.parametrize("race", [race for race in races.RACES if race in sound.TUNES])
def test_a_race_ends_before_a_minute_and_names_its_borrowed_sounds(race):
    plan = races.plan(race, _voice(race))
    assert plan["duration"] < 40
    assert {cue for cue, *_ in plan["sounds"]} - sound.MADE_HERE <= set(sound.EFFECTS[race])  # the licence report reads EFFECTS


def test_nothing_spoken_is_written_on_the_screen():
    page = (anime_race.STAGE / "race.js").read_text()
    assert "line.text" not in page and "words" not in page.split("function draw(f)")[1]


def test_a_race_is_added_once_and_a_kept_test_video_is_not_made_again(db):
    channel = current_channel(db)
    show = portal.show(db, channel)
    assert portal.show(db, channel).id == show.id and not show.schedule and not show.automation  # nothing goes out by itself
    portal.add_race(db, channel, show, "samosa")
    with pytest.raises(AppError):
        portal.add_race(db, channel, show, "samosa")
    old = portal.add_race(db, channel, show, "samosa", take="test")
    with pytest.raises(AppError, match="kept as it is"):
        rendering.begin_render(db, old.script_id)


def test_the_form_says_why_it_cannot_start_a_race(db):
    from app.modules.new_video.suggest import not_from_form

    assert "race" in not_from_form(portal.show(db, current_channel(db)))


@pytest.mark.parametrize("name", director.names())
def test_a_race_sheet_becomes_a_good_race(name):
    sheet = director.load(name)
    assert sheet["name"] == name and director.problems(sheet) == []
    plan = director.plan(sheet, _voice(name))
    frames = round(plan["duration"] * plan["fps"])
    assert all(len(rows) == frames for rows in plan["cars"]) and plan["duration"] <= director.LIMIT
    assert director.doubts(plan) == []
    assert 0 < plan["cover"] < plan["duration"] and set(sheet) >= {"title", "topic", "place", "about", "tags"}
    assert {cue for cue, *_ in plan["sounds"]} - sound.MADE_HERE <= set(sound.borrowed(name))


def test_a_wrong_sheet_says_what_is_wrong():
    sheet = director.load("meter")
    sheet["beats"][0]["move"] = "fly"
    sheet["beats"][1]["lines"][0]["who"] = "nani"
    found = " ".join(director.problems(sheet))
    assert "no move fly" in found and "nani cannot speak" in found
    with pytest.raises(director.SheetError):
        director.plan(sheet, {})


def _ways(name):
    sheet = director.load(name)
    plan = director.plan(sheet, _voice(name))
    return sheet, plan, {one["who"]: rows for one, rows in zip(sheet["cars"], plan["cars"])}


def test_a_car_can_drive_backwards():
    sheet, _, rows = _ways("reverse")
    for one in sheet["cars"]:
        ax, _, az, h, *_ = rows[one["who"]][30]
        bx, _, bz, *_ = rows[one["who"]][33]
        forward = (bx - ax) * math.sin(h) + (bz - az) * math.cos(h)
        assert (forward < 0) == bool(one.get("reverse"))


def test_a_car_can_be_lifted_off_the_road():
    for name in ("kitchen", "kite"):
        _, plan, rows = _ways(name)
        assert max(row[1] for row in rows["raja"]) > max(p[1] for p in plan["track"]) + 2
        assert director.doubts(plan) == []


def test_a_halt_really_stops_the_car():
    sheet, plan, rows = _ways("robot")
    assert any(beat["move"] == "halt" for beat in sheet["beats"])
    standing = [row[8] < .5 for row in rows[sheet["cars"][0]["who"]]]
    assert any(standing) and not standing[30]


def test_every_day_of_january_has_a_race(db):
    channel, show, given = current_channel(db), None, []
    show = portal.show(db, channel)
    for done in ("newyear", "nani", "meter", "tractor", "cow", "parking"):
        portal.add_race(db, channel, show, done)
    for day in range(7, 32):
        name = portal.next_race(db, channel, f"2027-01-{day:02d}")
        portal.add_race(db, channel, show, name)
        given.append(name)
    assert given == ["kitchen", "foodtruck", "robot", "volcano", "octopus", "ghost", "reverse", "kite", "breaker", "horn", "wash", "cable", "peel", "train",
                     "sorry", "magnet", "baraat", "heater", "vanish", "republic", "tyres", "challan", "turtle", "monster", "honest"]
    assert portal.next_race(db, channel, "2027-02-01") is None


def test_a_car_that_stops_on_the_way_stays_there():
    for name in ("horn", "cable", "monster"):
        sheet, _, rows = _ways(name)
        assert any("raja" in beat.get("stops", []) for beat in sheet["beats"])
        last = rows["raja"][-1]
        assert math.hypot(last[0] - rows["raja"][-60][0], last[2] - rows["raja"][-60][2]) < .1
        assert math.hypot(last[0] - rows["kabir"][-1][0], last[2] - rows["kabir"][-1][2]) > 4


def test_a_sheet_for_one_day_waits_for_it(db):
    channel = current_channel(db)
    assert portal.next_race(db, channel, "2027-01-01") == "newyear"
    assert portal.next_race(db, channel, "2027-01-05") == "meter"
    portal.add_race(db, channel, portal.show(db, channel), "meter")
    assert portal.next_race(db, channel, "2027-01-05") == "nani"


def test_the_schedule_makes_races_and_uses_finished_ones_first(db, monkeypatch):
    from datetime import datetime, timezone

    from app.models import Episode, ProductionSlot, TopicIdea
    from app.modules.control_room import planner, schedules

    channel = current_channel(db)
    series, started = portal.show(db, channel), []
    monkeypatch.setattr(planner, "_start_render", lambda db, script_id, background=None: started.append(script_id))
    spare = portal.add_race(db, channel, series, "nani")
    spare.state = "qc_passed"
    db.commit()
    portal.add_race(db, channel, series, "samosa", take="test").state = "qc_passed"  # an old test never goes out
    body = {"on": True, "days": list(range(7)), "times": ["08:00"], "make": True, "check_script": False, "check_video": False}
    schedules.save(db, channel, series, {"short": body})
    assert schedules.makes_itself(series)
    planner.fill(db, channel, datetime(2027, 1, 4, 6, tzinfo=timezone.utc))
    rows = db.query(ProductionSlot).filter_by(series_id=series.id).order_by(ProductionSlot.publish_at).all()
    given = [db.get(TopicIdea, row.topic_id).cluster_key if row.topic_id else None for row in rows]
    assert given[:2] == ["anime-race-nani", "anime-race-meter"] and "anime-race-newyear" not in given
    assert started and db.query(Episode).filter_by(script_id=started[0]).one().topic_id == rows[1].topic_id
    assert all(row.status == "stuck" and "race sheet" in row.note for row, key in zip(rows, given) if key is None)
