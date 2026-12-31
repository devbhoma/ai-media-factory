"""The race kit: turns a short sheet (who drives what, where, a list of moves and what is said) into a finished race plan.

A sheet is plain data (stories/*.json, or written by the text AI), so a new race needs no new program. Everything that belongs to a
place on the road (bends, jumps, the finish) is kept by distance and not by time: whoever drives over it does the right thing there.

sheet: {"world", "surface", "tune", "speed", "cars": [{"who", "vehicle", "lane", "park", "ahead"}], "beats": [...], "title", ...}
beat:  {"move": one of MOVES, "id", "sec", "lead", "lines": [{"who", "text", "mood", "cutin"}], "cam": ["face:raja", ...], "ahead": {who: metres}, ...}
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d

from app.modules.video_rendering.anime_race import races
from app.modules.video_rendering.anime_race.races import FPS, HZ, SUB, at, build_track, car, clock, keys, lean, say, view

STORIES = Path(__file__).parent / "stories"
# shortest length in seconds, share of the cruising speed, pause before the first line
MOVES = {"stand": (1.0, 0, .15), "start": (1.6, 0, .1), "drive": (1.4, 1, .12), "drift": (2.0, .82, .35), "jump": (2.6, 1.15, .75), "halt": (1.7, 1, .3), "finish": (2.6, 1.05, .55)}
# height of the driver's head, half length, stiffness of the springs, leans like a bike, tilts out of a bend
BODY = {"car": (1.56, 2.2, 70, False, 0), "auto": (1.9, 1.5, 45, False, .20), "scooter": (1.95, 1.0, 60, True, 0), "bike": (1.98, 1.4, 60, True, 0),
        "truck": (2.56, 3.1, 45, False, 0), "offroad": (2.26, 2.0, 50, False, 0), "rover": (1.86, 1.8, 40, False, 0), "tractor": (1.98, 1.9, 45, False, 0),
        "foodtruck": (2.76, 3.1, 45, False, 0), "van": (2.28, 2.2, 50, False, 0), "sub": (2.86, 2.1, 30, False, 0), "robot": (1.92, 2.0, 80, False, 0), "monster": (3.46, 2.4, 40, False, 0), "old": (2.36, 2.2, 45, False, 0)}
SEAT = {"foodtruck": (.36, 1.9), "old": (.16, 0), "van": (0, .7)}  # a driver who does not sit in the middle: metres to the left and forward
CAMS = ("face", "front", "side", "chase", "drift", "low", "air", "land", "stop", "top", "two", "still", "wide", "ahead", "road", "rise", "tiny", "prop", "king")
MOODS = ("determined", "happy", "angry", "laughing", "shocked")
SPEAKERS = ("caller", "gps", "raja", "kabir", "nani", "meter", "turbo", "bhukkad", "bhoot")
LIMIT = 40  # seconds


class SheetError(ValueError):
    """What is wrong with a sheet, in words that the text AI and a person understand."""


def names() -> list[str]:
    return sorted(path.stem for path in STORIES.glob("*.json"))


def load(name: str) -> dict:
    return json.loads((STORIES / f"{name}.json").read_text())


def body(vehicle: str) -> tuple:
    return BODY.get(vehicle.split("-")[0], BODY["car"])


def spoken(sheet: dict) -> list[tuple[str, dict]]:
    """Every line with its key, in order."""
    return [(f"l{i}", line) for i, line in enumerate(line for beat in sheet["beats"] for line in beat.get("lines", []))]


def problems(sheet: dict) -> list[str]:
    """Everything that can be seen without making the race. An empty list means that it can be built."""

    from app.modules.video_rendering.anime_race import voices

    out, cars, beats = [], sheet.get("cars") or [], sheet.get("beats") or []
    drivers = [one.get("who") for one in cars]
    aboard = {*drivers, *(one["rider"] for one in cars if one.get("rider")), *sheet.get("cast", [])}  # cast: seen or heard, but without a car
    things = {one["kind"] for one in sheet.get("props", [])}
    if not 1 <= len(cars) <= 3 or len(set(drivers)) != len(drivers):
        out.append("A race has one to three cars, each with its own driver")
    if not beats:
        out.append("A race needs beats")
    seen: dict[str, str] = {}
    for i, beat in enumerate(beats):
        move, where = beat.get("move"), f"beat {i + 1}"
        if move not in MOVES and not beat.get("again"):
            out.append(f"{where}: there is no move {move}")
        if beat.get("again") and beat["again"] not in seen:
            out.append(f"{where}: it repeats {beat['again']}, which does not come before it")
        if beat.get("lead", drivers[0] if drivers else "") not in drivers:
            out.append(f"{where}: {beat.get('lead')} has no car")
        for who in [*beat.get("ahead", {}), *beat.get("stuck", []), *beat.get("stops", []), *beat.get("tow", {})]:
            if who not in drivers:
                out.append(f"{where}: {who} has no car")
        for cam in beat.get("cam", []):
            name, who, side = (cam.split(":") + ["", ""])[:3]
            if side not in ("", "left", "right") or name not in CAMS or (who not in things if name == "prop" else who and who not in drivers) or (name == "king" and not sheet.get("king")):
                out.append(f"{where}: there is no picture {cam}")
        for line in beat.get("lines", []):
            if line.get("who") not in SPEAKERS or (line["who"] not in ("caller", "gps") and line["who"] not in aboard):
                out.append(f"{where}: {line.get('who')} cannot speak here")
                continue
            if line.get("mood", "happy") not in MOODS:
                out.append(f"{where}: there is no mood {line['mood']}")
            if not str(line.get("text") or "").strip():
                out.append(f"{where}: an empty line")
            elif len(line["text"].split()) > 12:
                out.append(f"{where}: more than 12 words in one line")
            if voices.WHO[line["who"]][0].startswith("ur-"):
                out += [f"{where}: no Urdu spelling of: {part}" for part in voices.parts(line["text"]) if part not in {**voices.URDU, **sheet.get("urdu", {})}]
        if beat.get("id"):
            seen[beat["id"]] = str(move)
    moves = [beat.get("move") for beat in beats if not beat.get("again")]
    if moves.count("finish") != 1:
        out.append("A race has exactly one finish")
    elif any(move != "stand" for move in moves[moves.index("finish") + 1:]):
        out.append("After the finish everybody stands")
    if sum(beat.get("move") == "jump" and beat.get("over") == "gap" for beat in beats) > 1:
        out.append("Only one jump can go over a canyon")
    return out


def _times(sheet: dict, voice: dict) -> tuple[list, list]:
    """(start, end) of every beat, and the spoken lines with their times."""

    t, spans, lines, keyed = 0.0, [], [], iter(spoken(sheet))
    for beat in sheet["beats"]:
        shortest, _, before = MOVES[beat.get("move") or "drive"]
        now = t + beat.get("pre", before)
        for line in beat.get("lines", []):
            key, _ = next(keyed)
            now += line.get("wait", 0)
            lines.append({**say(voice, key, round(now, 2)), "beat": len(spans), "sheet": line})
            now = lines[-1]["end"] + .1
        end = max(t + beat.get("sec", shortest), now + beat.get("post", .12))
        spans.append((round(t, 2), round(end, 2)))
        t = spans[-1][1]
    return spans, lines


def _speed(sheet: dict, spans: list, t, dt):
    """The way of the leading car over the whole race, before anybody drives it again."""

    cruise, points, stopped = sheet.get("speed", 26), [], True
    for beat, (a, b) in zip(sheet["beats"], spans):
        move = "stand" if beat.get("again") else beat["move"]
        v = cruise * MOVES[move][1] * beat.get("pace", 1)
        if move == "start":
            go = beat.get("go", max(.2, b - a - 1.2))
            points += [(a, 0), (a + go, 0), (b, cruise * .72)]
            stopped = False
        elif move == "finish":
            points += [(a + .3, v), (a + .7, v), (a + 1.9, 3), (a + 2.15, 0), (b, 0)]
            stopped = True
        elif move == "halt":  # stops in the middle of the race; a "stand" or a "start" comes next
            points += [(a + .1, v), (a + 1.2, 2), (a + 1.45, 0), (b, 0)]
            stopped = True
        elif move == "stand":
            points += [(a, 0), (b, 0)]
        else:
            points += [(a, v), (b - .25, v)]
            stopped = False
    points.sort(key=lambda one: one[0])
    moving = np.interp(t, [x for x, _ in points], [1 if y else 0 for _, y in points]) > 0  # softening must not let a standing car creep
    return np.clip(keys(points, t, .16), 0, None) * moving


def _between(s, a, b, soft=6.0):
    """1 on the road from a to b, with soft ends."""
    k = np.clip(np.minimum((s - a + soft) / soft, (b + soft - s) / soft), 0, 1)
    return k * k * (3 - 2 * k)


def _stuck(sheet: dict, spans: list, who: str, way, lead_s, t):
    """A car that sinks into the mud stands still until somebody tows it. Returns its way and how deep it is in (0 to 1)."""

    deep = np.zeros_like(way)
    caught = next(((beat, a) for beat, (a, _) in zip(sheet["beats"], spans) if who in [*beat.get("stuck", []), *beat.get("stops", [])]), None)  # "stops": the same, but on hard ground
    if caught is None:
        return way, deep
    i, brake = min(len(t) - 2, int(np.searchsorted(t, caught[1] + .2))), .9
    v0 = max(0, (way[i] - way[i - 1]) * HZ)
    k = np.clip((t - t[i]) / brake, 0, 1)
    out = np.where(t < t[i], way, way[i] + v0 * brake * (k - k * k / 2))
    if who in caught[0].get("stops", []):
        return out, deep
    deep = np.clip((t - t[i] - .35) / .8, 0, 1)
    towed = next(((beat["tow"][who], a) for beat, (a, _) in zip(sheet["beats"], spans) if who in beat.get("tow", {})), None)
    if towed:
        behind, start = towed
        slack = max(0, lead_s[min(len(t) - 1, int(start * HZ))] - out[-1] - behind)  # the tractor is already further on: the rope gets short softly
        k = np.clip((t - start) / 2.4, 0, 1)
        free = gaussian_filter1d(np.maximum(out, np.where(t >= start, lead_s - behind - slack * (1 - k * k * (3 - 2 * k)), 0)), .22 * HZ, mode="nearest")
        out = np.where(t < start - .5, out, free)
        deep *= 1 - np.clip((out - out[min(len(t) - 1, int(start * HZ))]) / 2.5, 0, 1)
    return out, deep * deep * (3 - 2 * deep)


def _spinning(sheet: dict, spans: list, who: str, t):
    """1 while a stuck driver still tries to get out."""

    a = next((a for beat, (a, _) in zip(sheet["beats"], spans) if who in beat.get("stuck", [])), None)
    return np.zeros_like(t) if a is None else np.clip((a + 2.6 - t) / .6, 0, 1)


def _held(sheet: dict, spans: list, rows: list, track, beat: dict, end: float) -> dict:
    """Where on the road a car stands that got stuck in this beat."""

    out, f = {}, min(len(rows[0]) - 1, int(end * FPS))
    for i, one in enumerate(sheet["cars"]):
        if one["who"] in [*beat.get("stuck", []), *beat.get("stops", [])]:
            x, z = rows[i][f][0], rows[i][f][2]
            out[one["who"]] = float(min(range(len(track)), key=lambda k: (track[k][0] - x) ** 2 + (track[k][2] - z) ** 2))
    return out


def plan(sheet: dict, voice: dict, width: int = 1080, height: int = 1920) -> dict:
    """Everything that the page and the sound need, exactly like the hand-made races."""

    wrong = problems(sheet)
    if wrong:
        raise SheetError("; ".join(wrong))
    spans, lines = _times(sheet, voice)
    D = round(math.ceil(spans[-1][1] * FPS) / FPS, 3)
    if D > LIMIT:
        raise SheetError(f"The race would be {D:.0f} seconds long, more than {LIMIT}")
    spans[-1] = (spans[-1][0], D)
    beats, cars = sheet["beats"], sheet["cars"]
    who_of = {one["who"]: i for i, one in enumerate(cars)}
    slow = [(a + .62 * (b - a) * .55, a + (b - a) * .80, .42) for beat, (a, b) in zip(beats, spans) if beat.get("move") == "jump" and not beat.get("again")]
    t, rate, dt = clock(D, slow)
    v = _speed(sheet, spans, t, dt)
    s0 = 70.0
    lead_s = s0 + np.cumsum(v * dt)

    def S(x):
        return float(lead_s[min(len(lead_s) - 1, max(0, int(x * HZ)))])

    # the road, from what the leader does on it
    cuts, bends, jumps, stop, soft_turn = [(0.0, 0.0, 0.0)], [], [], None, 1
    for beat, (a, b) in zip(beats, spans):
        if beat.get("again") or beat["move"] == "stand":
            continue
        x0, x1, move = S(a), S(b), beat["move"]
        if move == "drift":
            c0, c1, turn = S(a + .12 * (b - a)), S(a + .86 * (b - a)), beat.get("turn", 90)
            bends.append((c0, c1, turn))
            cuts += [(c0, 0, 0), (c1, turn, beat.get("climb", 1))]
        elif move == "jump":
            j0, j1 = S(a + .32 * (b - a)), S(a + .80 * (b - a))
            jumps.append((j0, j1, beat.get("over", "ramp"), beat.get("high", 4.6 if beat.get("over") == "gap" else 2.6)))
            cuts += [(j0 - 8, 0, 0), (j1 + 6, 0, 0)]
        elif move == "finish":
            stop = S(b)
            cuts.append((stop + 5, 0, 0))
        elif x1 - x0 > 30:
            soft_turn = -soft_turn
            cuts += [(x0 + 4, 0, 0), (x1 - 4, beat.get("turn", 9 * soft_turn), beat.get("climb", 1))]
    cuts.sort(key=lambda one: one[0])
    pieces, here = [], 0
    for end, turn, climb in cuts:
        if round(end) > here:
            pieces.append((round(end) - here, turn, climb))
            here = round(end)
    track = build_track([*pieces, (120, sheet.get("end_turn", 0), 0)])

    # where everybody is
    ways, deep = [], []
    for one in cars:
        ahead, points, now = one.get("ahead", 0), [], one.get("ahead", 0)
        for beat, (a, b) in zip(beats, spans):
            wish = beat.get("ahead", {}).get(one["who"])
            if wish is not None:
                points += [(a + .1, now), (b - .1, wish)]
                now = wish
            else:
                points += [(a + .1, now), (b - .1, now)]
        way = lead_s + (keys(points, t, .3) if any(x[1] for x in points) else 0)
        if one.get("waits"):  # stands at the start until its own beats come
            way = np.full_like(lead_s, s0 + ahead)
        last = None
        for beat, (a, b) in zip(beats, spans):
            if not beat.get("again") or beat.get("lead") != one["who"]:
                continue
            i = next(k for k, other in enumerate(beats) if other.get("id") == beat["again"])
            (x, y), here_ = spans[i], (t >= a) & (t < b)
            y = {"finish": x + 2.15}.get(beats[i]["move"], y)
            if beat.get("until"):
                y = next(span[1] for span, other in zip(spans, beats) if other.get("id") == beat["until"])
            x += beats[i].get("go", max(.2, spans[i][1] - x - 1.2)) if beats[i]["move"] == "start" else 0
            need = min(b - a, 2.3) if beats[i]["move"] == "finish" else b - a
            way[here_] = np.interp(np.clip((t[here_] - a) / need, 0, 1) * (y - x) + x, t, lead_s)
            last = (b, way[here_][-1])
        if last:
            way[t >= last[0]] = last[1]
        way, sunk = _stuck(sheet, spans, one["who"], way, lead_s, t)
        deep.append(sunk)
        if one.get("waits") or last:
            way = gaussian_filter1d(way, .12 * HZ, mode="nearest")
        if stop is not None and one is not cars[0] and not one.get("waits") and one.get("arrives", True) and not any(one["who"] in beat.get("tow", {}) for beat in beats):
            finish = spans[[beat.get("move") for beat in beats].index("finish")][0]  # rolls to its place beside the leader
            f0 = min(len(t) - 2, int(np.searchsorted(t, finish + one.get("late", 1.2))))
            x0, x1 = way[f0], stop + one.get("rest", 0)
            v0 = min(max(0, (way[f0] - way[f0 - 1]) * HZ), 3 * max(0, x1 - x0) / 2.4)  # keeps its speed, then brakes softly; never past its place
            k = np.clip((t - t[f0]) / 2.4, 0, 1)
            roll_in = x0 + v0 * 2.4 * (k - 2 * k**2 + k**3) + (x1 - x0) * (3 * k**2 - 2 * k**3)
            way = np.where(t < t[f0], way, roll_in)
        ways.append(way)

    rows, loose = [], sheet.get("surface", "asphalt") != "asphalt"
    for one, s, sunk in zip(cars, ways, deep):
        high, _, stiff, leans, tilt = body(one["vehicle"])
        speed, up, aside, swing, tip = np.gradient(s, 1 / HZ) / np.maximum(rate, 1e-3), *_flown(sheet, spans, one, t)
        lane_points = [(a + .1, beat.get("lanes", {}).get(one["who"], None)) for beat, (a, _) in zip(beats, spans)]
        now, points = one.get("lane", 0), []
        for x, wish in lane_points:
            points.append((x, now))
            if wish is not None:
                now = wish
                points.append((x + .9, now))
        lat = keys(sorted(points), t, .3) if len(points) > 1 else np.full_like(t, now)
        slip, smoke, roll = np.zeros_like(t), np.clip(speed / 60, 0, .34) * loose * sheet.get("dust", 1), np.zeros_like(t)
        for c0, c1, turn in bends:
            side, k = math.copysign(1, turn), np.clip((s - c0) / (c1 - c0), 0, 1)
            inside = (s > c0 - 12) & (s < c1 + 10)
            angle = np.interp(k, [0, .10, .24, .84, .95, 1], [0, -8, 34, 40, -6, 0]) * (.55 if leans else 1)
            slip += side * angle * inside
            smoke = np.maximum(smoke, _between(s, c0 + .12 * (c1 - c0), c1 - 2, 3) * (speed > 5))
            lat = lat + side * 1.5 * _between(s, c0 + (c1 - c0) * .4, c1 - (c1 - c0) * .3, (c1 - c0) * .5)
            roll += side * tilt * _between(s, c0 + (c1 - c0) * .3, c1 - (c1 - c0) * .25, 6)
        if stop is not None:
            park, k = one.get("park", 40), np.clip((s - (stop + one.get("rest", 0) - 14)) / 14, 0, 1)
            slip += park * k * k * (3 - 2 * k)
            smoke = np.maximum(smoke, (k > .05) * np.clip((speed - 1.5) / 5, 0, 1))
        lift, pitch = np.zeros_like(t), np.zeros_like(t)
        for j0, j1, over, top in jumps:
            u, flying = np.clip((s - j0) / (j1 - j0), 0, 1), (s >= j0) & (s < j1)
            if over == "gap":
                lift += 4 * top * u * (1 - u)
                pitch += np.where(flying, -.30 * np.cos(np.pi * u), 0)
            else:
                lip = np.clip((s - (j0 - 6)) / 6, 0, 1) * (s < j0)
                lift += 1.2 * lip ** 1.7 + (s >= j0) * (1.2 * (1 - u) + 4 * top * u * (1 - u))
                pitch += -.28 * lip - np.where(flying, .28 * (1 - 1.8 * u), 0)
            smoke = np.maximum(smoke, (s >= j1) * (s < j1 + 7) * (speed > 5))
        lift = np.where(lift + up > .02, lift + up, 0)
        lat = np.clip(gaussian_filter1d(lat, .08 * HZ, mode="nearest"), -5.0, 5.0) + aside
        slip, pitch, smoke = slip + swing, pitch + np.radians(tip), smoke * (up < .05)
        smoke = np.maximum(smoke, np.clip(sunk * 1.4, 0, 1) * _spinning(sheet, spans, one["who"], t))
        slip, smoke = gaussian_filter1d(slip, .05 * HZ, mode="nearest"), gaussian_filter1d(smoke, .03 * HZ, mode="nearest")
        made = np.array(car(track, t, dt, s, lat, slip, smoke, lift, pitch=pitch, roll=roll, stiff=stiff))
        f = np.arange(len(made)) / FPS
        if one.get("reverse"):  # the same way over the road, but the car looks back
            made[:, 3] += math.pi
            made[:, [4, 5, 6, 13, 14]] *= -1
        made[:, 1] -= sunk[::SUB][:len(made)] * .30  # the mud hides the lower half of its wheels
        if loose:
            rough = np.clip(made[:, 8] / 18, 0, 1) * (made[:, 12] < 1)
            made[:, 10] += (.022 * np.sin(f * 23) + .016 * np.sin(f * 37 + 1)) * rough
            made[:, 14] += .018 * np.sin(f * 14 + 2) * rough
        made[:, 10] += .010 * np.sin(f * 62) * (made[:, 8] < 1)  # the engine shakes a standing car
        rows.append(lean(made.tolist()) if leans else np.round(made, 4).tolist())

    where = _places(sheet, spans, S, jumps, stop, track, rows)

    def spot(thing):
        x, y, z, h = track[int(np.clip(round(where(thing["s"])), 0, len(track) - 1))]
        return x + math.cos(h) * thing["lat"], y, z - math.sin(h) * thing["lat"], h

    shots = _shots(sheet, spans, lines, rows, who_of, spot)
    out = _extras(sheet, spans, lines, where, jumps, track, rows)
    return {**dict(name=sheet["name"], world=sheet["world"], look=sheet.get("look", "day"), surface=sheet.get("surface", "asphalt"), tune=sheet.get("tune", "village"), duration=D,
                   tau=np.round(np.cumsum(dt)[::SUB], 4).tolist(), rate=np.round(rate[::SUB], 3).tolist(), track=np.round(track, 3).tolist(), cars=rows,
                   liveries=[one["vehicle"] for one in cars], shots=shots,
                   lines=[{k: x for k, x in line.items() if k not in ("beat", "sheet")} for line in lines]), **out, "width": width, "height": height, "fps": FPS}


def _flown(sheet: dict, spans: list, one: dict, t) -> tuple:
    """What lifts a car off the road (a hand, a kite) or spins it: height, to the side, turned, tipped; "fly": [[when, up, side, turn, tip]]."""

    rows = [[_when(row[0], sheet, spans), *row[1:], *[0] * (5 - len(row))] for row in one.get("fly", [])]
    if not rows:
        return (np.zeros_like(t),) * 4
    up, aside, swing, tip = (keys([(row[0], row[k]) for row in rows], t, .08) for k in (1, 2, 3, 4))
    return np.where(up > .02, up, 0), aside, swing, tip


def _when(value, sheet: dict, spans: list) -> float:
    """"finish+1.2" is 1.2 s after that beat begins; "end" is the end of the race."""

    if isinstance(value, (int, float)):
        return float(value)
    name, sign, more = value.partition("-" if "-" in value else "+")
    begins = spans[-1][1] if name == "end" else next(a for beat, (a, _) in zip(sheet["beats"], spans) if beat.get("id") == name)
    return round(begins + float(f"{sign}{more}" if more else 0), 2)


def _at_thing(sheet: dict, who: str, a: float, b: float, row, m: int, spot) -> dict:
    """A picture of something that stands beside the road, or of the king: from in front of it."""

    thing = sheet["king"] if who == "king" else next(one for one in sheet["props"] if one["kind"] == who)
    (x, y, z, h), high, far = spot(thing), *thing.get("eye", [1.5, 4.2])
    way, out = h + thing.get("turn", 0), []
    for back, side, up in ((far, .16 * far * m, high + .05 * far), (far * .85, .08 * far * m, high + .03 * far), (0, 0, high)):
        dx, dz = x + math.sin(way) * back + math.cos(way) * side - row[0], z + math.cos(way) * back - math.sin(way) * side - row[2]
        out.append([-dx * math.cos(row[11]) + dz * math.sin(row[11]), y + up - row[1], dx * math.sin(row[11]) + dz * math.cos(row[11])])
    return {**view(a, b, 0, out[0], out[2], 50, out[1], out[2], 48, shake=.004, roll=.02 * m), "free": 1}


def _shot(name: str, who: int, a: float, b: float, sheet: dict, rows: list, m: int, turn: float) -> dict:
    """One picture. Places are [left, up, forward] in metres from the car; m mirrors it."""

    H, L, *_ = body(sheet["cars"][who]["vehicle"])
    seat, fore = SEAT.get(sheet["cars"][who]["vehicle"], (0, 0))
    k, x = (H - 1.0) / .56 if H < 1.56 else 1, math.copysign(1, turn or 1)
    small = .82 if L < 1.7 else 1
    if name == "face":
        return view(a, b, who, [seat - 1.45 * m, H + .02, fore + 4.3], [seat, H - .06, fore], 50, [seat - .95 * m, H + .04, fore + 3.5], [seat, H, fore], 47, shake=.014, roll=-.04 * m)
    if name == "tiny":  # for a car that has shrunk to a toy
        return {**view(a, b, who, [-1.9 * m, 1.35, 4.2], [0, .7, 0], 50, [-1.5 * m, 1.2, 3.6], [0, .7, 0], 47, shake=.004, roll=.03 * m), "free": 1}
    if name == "still":
        return view(a, b, who, [seat - 1.2 * m, H + .05, fore + 4.2], [seat, H, fore], 48, [seat - .95 * m, H + .05, fore + 3.7], [seat, H, fore], 46, shake=.003, roll=.03 * m)
    if name == "front":
        return view(a, b, who, [-2.0 * m, .6, L + 5.2], [-.5 * m, H * .72, -1], 57, [1.7 * m, .55, L + 3.0], [0, H * .72, -1], 61, shake=.045, roll=.08 * m, lines=.6)
    if name == "rise":  # up to a car in the air, with what holds it
        return {**view(a, b, who, [-5.6 * m, -1.2, 12.0], [0, H + 1.8, 0], 56, [-4.6 * m, -1.6, 11.0], [0, H + 1.8, 0], 58, shake=.01, roll=-.05 * m), "free": 1}
    if name == "side":
        return view(a, b, who, [3.5 * m, .75, (L + 2.9) * small], [-.2 * m, H * .66, 0], 56, [2.6 * m, .6, (L + 1.9) * small], [0, H * .7, 0], 58, shake=.04, roll=-.08 * m, lines=.4)
    if name == "chase":
        return view(a, b, who, [1.1 * m, H + 1.9, -7.6], [0, 1.0, 16], 58, [.5 * m, H + 1.1, -5.8], [0, .9, 18], 68, shake=.04, roll=.04 * m, lines=.55)
    if name == "drift":
        return view(a, b, who, [-5.4 * x, .8, 7.8 * small], [0, H * .62, 0], 54, [-4.3 * x, .65, 5.0 * small], [0, H * .64, -.2], 56, shake=.03, roll=.09 * x)
    if name == "low":
        return view(a, b, who, [3.4 * x, .5, 6.4 * small], [.3 * x, H * .62, 0], 54, [2.3 * x, .6, 5.0 * small], [.2 * x, H * .66, -.5], 57, shake=.03, roll=-.08 * x)
    if name == "air":
        return view(a, b, who, [-7.4 * m, .4, 7.2 * small], [0, H * .5, 0], 55, [-4.2 * m, .2, 3.8 * small], [0, H * .7, 0], 52, shake=0, roll=-.10 * m)
    if name == "land":
        return view(a, b, who, [3.0 * m, .75, 6.8 * small], [0, H * .62, 0], 56, [3.3 * m, .75, 5.4 * small], [0, H * .68, 0], 53, shake=.05, roll=-.05 * m)
    if name == "top":
        return view(a, b, who, [5.5 * m, 9.5, -8.0], [0, 0, 3], 53, [3.4 * m, 8.0, -9.0], [0, 0, 5], 55, shake=.01, roll=0)
    if name == "stop":
        return view(a, b, who, [-1.4 * m, .85, L + 6.0], [0, H * .68, 0], 58, [-1.2 * m, .95, L + 4.8], [0, H * .72, 0], 52, shake=.03, roll=-.04 * m, fixed=round(b, 2))
    if name == "ahead":  # over the bonnet at what stands in the way, in the middle of the road
        side = float(sheet["cars"][who].get("lane", 0))
        return {**view(a, b, who, [side + 1.5 * m, 1.5, L + .4], [side, 1.35, L + 5.2], 58, [side + 1.1 * m, 1.45, L + 1.0], [side, 1.4, L + 5.2], 52, shake=.004, roll=.02 * m), "free": 1}
    if name == "road":  # straight down the road, for a sign
        side = float(sheet["cars"][who].get("lane", 0))
        return {**view(a, b, who, [side, 1.9, L + .4], [side, 4.0, L + 22], 50, [side, 1.9, L + 1.6], [side, 4.0, L + 22], 46, shake=.004), "free": 1}
    # two and wide look at the middle of everybody who is near
    f = min(len(rows[who]) - 1, int((a + b) / 2 * FPS))
    here = rows[who][f]
    right, ahead = [], []
    for row in rows:
        dx, dz = row[f][0] - here[0], row[f][2] - here[2]
        if math.hypot(dx, dz) < 9:
            right.append(-(dx * math.cos(here[11]) - dz * math.sin(here[11])))
            ahead.append(dx * math.sin(here[11]) + dz * math.cos(here[11]))
    mid, z, spread = float(np.mean(right)), float(np.mean(ahead)), max(right) - min(right)
    back = max(6.4, (spread / 2 + 1.9) / .34) + (3 if name == "wide" else 0)
    return view(a, b, who, [mid + .8 * m, 1.6, z + back], [mid, 1.25, z], 54, [mid + .3 * m, 1.6, z + back - .8], [mid, 1.3, z], 53, shake=.012 if name == "two" else .004, roll=.02 * m)


def _mirrored(shot: dict, name: str) -> dict:
    """A car that drives backwards shows its face to those who come behind."""

    if name in ("face", "still", "front", "side", "drift", "low", "air", "land", "stop", "two", "wide"):
        for end in ("a", "b"):
            shot[end] = {**shot[end], "p": [shot[end]["p"][0], shot[end]["p"][1], -shot[end]["p"][2]], "l": [shot[end]["l"][0], shot[end]["l"][1], -shot[end]["l"][2]]}
    return shot


DEFAULT_CAMS = {"halt": ["front", "stop"], "stand": ["two"], "start": ["front"], "drive": ["side"], "drift": ["drift", "low"], "jump": ["chase", "air", "side", "land"], "finish": ["front", "stop"]}


def _shots(sheet: dict, spans: list, lines: list, rows: list, who_of: dict, spot) -> list[dict]:
    shots, m = [], 1
    for i, (beat, (a, b)) in enumerate(zip(sheet["beats"], spans)):
        said, lead = [line for line in lines if line["beat"] == i], beat.get("lead", sheet["cars"][0]["who"])
        riders = {one.get("rider"): one["who"] for one in sheet["cars"] if one.get("rider")}
        first = next((one["move"] for one in sheet["beats"] if beat.get("again") and one.get("id") == beat["again"]), None)
        move, turn = beat.get("move") or first or "drive", beat.get("turn", 90 if beat.get("move") == "drift" else 0)
        if beat.get("again"):
            turn = next(one.get("turn", 90) for one in sheet["beats"] if one.get("id") == beat["again"])
        cams = beat.get("cam")
        if not cams:
            faces = [f"{'still' if move == 'stand' else 'face'}:{riders.get(one['who'], one['who'])}" for one in said if riders.get(one["who"], one["who"]) in who_of]
            cams = faces if move in ("drive", "stand", "start") and faces and len(faces) == len(said) else DEFAULT_CAMS[move]
        if len(cams) == len(said) and move != "jump":
            marks = [a, *[max(a + .3, round(line["start"] - .08, 2)) for line in said[1:]], b]
        elif move == "jump" and len(cams) == 4:
            marks = [a, *[round(a + (b - a) * k, 2) for k in (.30, .56, .80)], b]
        else:
            marks = [round(a + (b - a) * k / len(cams), 2) for k in range(len(cams))] + [b]
        for cam, x, y in zip(cams, marks, marks[1:]):
            name, who, side = (cam.split(":") + ["", ""])[:3]  # "still:meter:right" looks from that side
            m = {"left": 1, "right": -1}.get(side, m)
            x, y = round(x, 2), round(y, 2)
            if name in ("prop", "king"):
                shots.append(_at_thing(sheet, who or name, x, y, rows[0][min(len(rows[0]) - 1, int((x + y) / 2 * FPS))], m, spot))
                continue
            i = who_of[who or lead]
            shot = _shot(name, i, x, y, sheet, rows, m, turn)
            shots.append(_mirrored(shot, name) if sheet["cars"][i].get("reverse") else shot)
            m = -m
    return shots


def _places(sheet: dict, spans: list, S, jumps: list, stop: float, track, rows: list):
    """A function that turns "finish-22" into metres along the road."""

    places = {"start": S(0), "finish": stop - 9, "stop": stop}
    for beat, (a, b) in zip(sheet["beats"], spans):
        if beat.get("id") and not beat.get("again"):
            places[beat["id"]], places[f"{beat['id']}.end"] = S((a + b) / 2), S(b)
            places.update({f"{beat['id']}.{who}": at_ for who, at_ in _held(sheet, spans, rows, track, beat, b).items()})
    if jumps:
        places["jump"] = (jumps[0][0] + jumps[0][1]) / 2

    def where(value):
        if isinstance(value, (int, float)):
            return float(value)
        name, sign, more = value.partition("+") if "+" in value else value.partition("-")
        return round(places[name] + (float(more) if sign == "+" else -float(more) if more else 0), 2)

    return where


def _extras(sheet: dict, spans: list, lines: list, where, jumps: list, track, rows: list) -> dict:
    """Faces, big pictures of faces, signs, things on the road, sounds and music."""

    beats = sheet["beats"]

    def when(value):
        return _when(value, sheet, spans)

    sheet_end = spans[-1][1]
    moods = {who: [[0, "determined" if who != "raja" else "laughing"]] for one in sheet["cars"] for who in (one["who"], one.get("rider")) if who}
    moods.update({who: [[0, "happy"]] for who in sheet.get("cast", []) if who not in moods})
    cutins, sounds = [], []
    for line in lines:
        mood = line["sheet"].get("mood")
        if mood and line["who"] in moods:
            moods[line["who"]].append([round(line["start"] - .05, 2), mood])
        if line["sheet"].get("cutin"):
            big = line["sheet"]["cutin"] == "big"
            pale = {"pale": 1} if line["sheet"].get("pale") else {}
            cutins.append(dict(who=line["who"], mood=mood or "happy", start=round(line["start"] - .08, 2), end=round(min(line["end"] + .15, sheet_end), 2),
                               side="left" if line["who"] == "raja" else "right", y=line["sheet"].get("y", .30), **pale, **({"big": 1} if big else {})))
    for beat, (a, b) in zip(beats, spans):
        for who, mood in beat.get("moods", {}).items():
            moods[who].append([a, mood])
        for cue, offset, gain in beat.get("sounds", []):
            sounds.append([cue, round(a + offset, 2), gain])
        if beat.get("move") == "jump":
            sounds += [["whoosh", round(a + (b - a) * .32, 2), .5], ["boom", round(a + (b - a) * .80, 2), .8]]
    for one in moods.values():
        one.sort(key=lambda pair: pair[0])
    out: dict = {"moods": moods, "cutins": cutins, "sounds": sorted(sounds, key=lambda one: one[1])}
    gaps = [one for one in jumps if one[2] == "gap"]
    if gaps:
        out["gap"] = [gaps[0][0], gaps[0][1]]
    out["ramps"] = [[j0, 0, 6, 1.2, 9.5] for j0, _, over, _ in jumps if over == "ramp"]
    out["gates"] = [[where(one[0]), *one[1:]] for one in sheet.get("gates", [["finish", "फ़िनिश"]])]
    out["props"] = [{**one, "s": where(one["s"]), **({"from": when(one["from"])} if "from" in one else {}), **({"to": when(one["to"])} if "to" in one else {}), **({"open": [[when(x), when(y)] for x, y in one["open"]]} if "open" in one else {}), **({"walk": [[when(x), where(y), z] for x, y, z in one["walk"]]} if "walk" in one else {})} for one in sheet.get("props", [])]
    out["crowd"] = [[where(a), where(b), count] for a, b, count in sheet.get("crowd", [["finish-22", "finish+16", 90]])]
    out["flash"] = [when(one) for one in sheet.get("flash", [])]
    title = sheet.get("title_card") or {"text": sheet["topic"], "start": .05, "end": 1.5}
    out["title"] = {**title, "start": when(title["start"]), "end": when(title["end"])}
    out["titles"] = [{**one, "start": when(one["start"]), "end": when(one["end"])} for one in sheet.get("titles", [])]
    out["music"] = [when(one) for one in sheet.get("music", [0, "end"])]
    out["cheer"] = [[when(a), b] for a, b in sheet.get("cheer", [])]
    if sheet.get("timer"):
        clock_ = sheet["timer"]
        out["timer"] = {**clock_, "start": when(clock_["start"]), "stop": when(clock_["stop"]), "end": when(clock_.get("end", "end"))}
    if sheet.get("king"):
        out["king"] = {**sheet["king"], "s": where(sheet["king"]["s"]), **({"up": [when(x) for x in sheet["king"]["up"]]} if "up" in sheet["king"] else {})}
    order = [one["who"] for one in sheet["cars"]]  # gear hangs on a car: [{"kind", "who", "from", "to", ...times}]
    out["gear"] = [{k: x if k == "kind" else order.index(x) if k == "who" else when(x) for k, x in one.items()} for one in sheet.get("gear", [])]
    if sheet.get("fare"):
        out["fare"] = [[when(a), b] for a, b in sheet["fare"]]
    if sheet.get("fireworks"):
        a, b, count = sheet["fireworks"]
        out["fireworks"] = [when(a), when(b), count]
    for beat, (a, _) in zip(beats, spans):
        for who, _ in beat.get("tow", {}).items():
            by, it = body(sheet["cars"][0]["vehicle"])[1], body(sheet["cars"][order.index(who)]["vehicle"])[1]
            out["tow"] = {"from": a, "to": sheet_end + 1, "by": 0, "who": order.index(who), "hook": by - .1, "nose": it - .15}
    if sheet.get("flat"):  # no hills beside this piece of the road: a railway crosses it
        out["flat"] = [where(one) for one in sheet["flat"]]
    if "cover" in sheet:
        out["cover"] = when(sheet["cover"])
    if sheet.get("clock"):
        out["clock"] = where(sheet["clock"])
    return out


def doubts(plan_: dict) -> list[str]:
    """What a person would send back in a finished plan: hidden drivers, cars in each other, off the road or jerking."""

    out = unseen(plan_)
    for i, row in enumerate(plan_["cars"]):
        speed = [one[8] for one in row]
        if max(abs(a - b) for a, b in zip(speed, speed[1:])) > 3:
            out.append(f"{plan_['liveries'][i]} jumps instead of driving")
        if max(min(math.hypot(x[0] - p[0], x[2] - p[2]) for p in plan_["track"]) for x in row[::6] if not x[12]) > 5.6:
            out.append(f"{plan_['liveries'][i]} leaves the road")
        for other, name in zip(plan_["cars"][:i], plan_["liveries"]):
            if "monster" in (name, plan_["liveries"][i]):  # so high that a car fits under it
                continue
            if min(math.dist(a[:3], b[:3]) for a, b in zip(row, other)) < 2.2:
                out.append(f"{plan_['liveries'][i]} drives through {name}")
    return out


def unseen(plan_: dict) -> list[str]:
    """Looks through the camera of every shot: is the driver whom it shows in the picture, and is nothing in the way?"""

    out = []
    for shot in plan_["shots"]:
        if shot["end"] - shot["start"] < .25 or shot.get("free"):  # free: it shows something else than a driver
            continue
        for k in (.15, .5, .85):
            now = shot["start"] + (shot["end"] - shot["start"]) * k
            f = min(len(plan_["cars"][0]) - 1, int(now * FPS))
            row = plan_["cars"][shot["who"]][f]
            base = plan_["cars"][shot["who"]][min(len(plan_["cars"][0]) - 1, round(shot["fixed"] * FPS))] if shot.get("fixed") else row
            e = k + (k * k * (3 - 2 * k) - k) * .6
            p, l, fov = ([x + (y - x) * e for x, y in zip(shot["a"][n], shot["b"][n])] for n in ("p", "l")), None, shot["a"]["fov"] + (shot["b"]["fov"] - shot["a"]["fov"]) * e
            eye_, aim_ = p
            eye, aim = _local(base, eye_), _local(row, aim_)
            head = np.array([row[0], row[1] + body(plan_["liveries"][shot["who"]])[0] * .8, row[2]])
            look = (aim - eye) / np.linalg.norm(aim - eye)
            right = np.cross(look, [0, 1, 0])
            right /= np.linalg.norm(right)
            up, d = np.cross(right, look), head - eye
            z, tall = float(d @ look), math.tan(math.radians(fov) / 2) * 1.18
            if z < .8 or abs(float(d @ up)) > z * tall * .98 or abs(float(d @ right)) > z * tall * 9 / 16 * .98:
                out.append(f"The driver is not in the picture at {now:.1f}s")
                break
            for i, others in enumerate(plan_["cars"]):
                other = others[f]
                middle = np.array([other[0], other[1] + .8, other[2]])
                along = np.clip((middle - eye) @ d / (d @ d), 0, .85)
                if i != shot["who"] and np.linalg.norm(eye + d * along - middle) < 1.2:
                    out.append(f"Another car hides the picture at {now:.1f}s")
                    break
    return out


def _local(row, p):
    h = row[11]
    return np.array([row[0] - math.cos(h) * p[0] + math.sin(h) * p[2], row[1] + p[1], row[2] + math.sin(h) * p[0] + math.cos(h) * p[2]])


__all__ = ["LIMIT", "MOVES", "SheetError", "doubts", "load", "names", "plan", "problems", "spoken", "unseen", "races", "at"]
