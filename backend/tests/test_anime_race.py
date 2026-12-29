"""The anime race: the cars move like cars, nothing is written on the screen as a subtitle, and a race goes through the portal."""

import math
from pathlib import Path

import pytest

from app.core.errors import AppError
from app.modules.channels.service import current_channel
from app.modules.video_rendering import anime_race
from app.modules.video_rendering import service as rendering
from app.modules.video_rendering.anime_race import episode as portal
from app.modules.video_rendering.anime_race import races, sound, voices


def _voice(race):
    return {key: {"who": who, "text": "", "seconds": 1.2, "mouth": [0.5] * 36} for key, (who, _) in voices.of(race).items()}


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
    made_here = {"swoosh", "boom", "whoosh", "splash", "bubbles", "fire", "rumble", "clatter", "splats", "birds"}
    assert {cue for cue, *_ in plan["sounds"]} - made_here <= set(sound.EFFECTS[race])  # the licence report reads EFFECTS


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
