"""Song sheets of the jungle band: a small YAML file becomes the notes, who joins when, and the camera shots.

A new song needs a new sheet, no new code. See songs/band_aaya.yaml for the format."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

FOLDER = Path(__file__).parent / "songs"
PLAYS = {"elephant": "dholak", "monkey": "tabla", "rabbit": "xylo", "bear": "tuba", "peacock": "flute"}
INSTRUMENTS = (*PLAYS.values(), "clap", "cymbal")
TUNEFUL = ("xylo", "flute")
STEPS = ("clap",)
PLACES = ("jungle",)
KEYS = {"bars", "join", "tune", "by", "under", "chords", "fill", "do", "step", "view"}

# Camera (from, look, to, look to), tuned on the stage of web/band.js.
CLOSE = {
    "elephant": ([-.9, 2.9, 5.2], [0, 2.1, 0], [.3, 2.8, 6.2], [0, 2.1, 0]),
    "monkey": ([-1.9, 1.7, 6.9], [-1.15, 1.05, 2.6], [-1.2, 1.8, 7.3], [-1.12, 1.05, 2.6]),
    "rabbit": ([2.0, 1.9, 6.9], [1.2, 1.1, 2.6], [1.2, 2.1, 7.3], [1.18, 1.1, 2.6]),
    "bear": ([-1.9, 4.6, 3.7], [-1.12, 4.0, -2], [-1.1, 4.8, 4.2], [-1.1, 4.0, -2]),
    "peacock": ([2.0, 4.6, 4.0], [1.35, 4.15, -2], [1.1, 4.8, 4.6], [1.33, 4.1, -2]),
}
MEDIUM = ([0, 3.2, 8.8], [0, 2.4, 0])
FRONT = {"monkey": ([-.4, 3.2, 12.4], [-.35, 2.0, 1], [-.2, 3.2, 11.8], [-.3, 2.0, 1]),
         "rabbit": ([.2, 3.4, 13.2], [0, 2.1, 1], [0, 3.4, 12.6], [0, 2.1, 1])}
WIDE = ([0, 4.4, 15.4], [0, 3.0, 0], [0, 4.2, 14.4], [0, 3.05, 0])
STEP = ([0, 4.2, 15.4], [0, 3.1, 0], [0, 4.2, 14.2], [0, 3.1, 0])
LAST = ([-.6, 4.4, 15.7], [0, 3.1, 0], [0, 4.2, 14.5], [0, 3.1, 0])
WIDE_DROP = .5  # in a wide picture the camera looks a little lower, so the drums in front stay in view


class SongError(ValueError):
    pass


@dataclass
class Song:
    id: str
    title: str
    bpm: float
    sa: int
    mix: str
    place: str
    seconds: float
    end: float                                   # when the last chord falls
    score: dict = field(default_factory=dict)    # instrument -> [[time, ...], ...]
    enters: dict = field(default_factory=dict)   # friend -> time
    steps: list = field(default_factory=list)    # [[from, to, step], ...]
    parts: list = field(default_factory=list)    # [(from, to, words for people), ...]
    views: list = field(default_factory=list)


def names() -> list[str]:
    return sorted(path.stem for path in FOLDER.glob("*.yaml"))


def load(name: str) -> Song:
    path = FOLDER / f"{name}.yaml"
    if name not in names():
        raise SongError(f"No song sheet called {name}. There are: {', '.join(names())}")
    return arrange(name, yaml.safe_load(path.read_text(encoding="utf-8")))


def cells(text: str) -> list:
    out = []
    for word in str(text).split():
        try:
            out.append(word if word in "-." else int(word))
        except ValueError as exc:
            raise SongError(f"A tune holds numbers, '-' and '.', not '{word}'") from exc
    return out


def _line(tune: list, start: float, half: float) -> list:
    notes = []
    for i, cell in enumerate(tune):
        if isinstance(cell, int):
            held = 1
            while i + held < len(tune) and tune[i + held] == "-":
                held += 1
            notes.append([start + i * half, min(held, 4) * half, cell])
    return notes


def arrange(name: str, sheet: dict) -> Song:
    """Checks the sheet and writes out every note, entrance, dance step and shot."""

    bpm = float(sheet.get("bpm") or 0)
    if not 50 <= bpm <= 170:
        raise SongError("bpm must be between 50 and 170")
    if (sheet.get("place") or "jungle") not in PLACES:
        raise SongError(f"Unknown place: {sheet.get('place')}")
    tunes = {key: cells(text) for key, text in (sheet.get("tunes") or {}).items()}
    parts = sheet.get("parts") or []
    if not parts or parts[-1].get("do") != "finale":
        raise SongError("The last part must be the finale")
    beat = 60 / bpm
    bar, half = 4 * beat, beat / 2
    score: dict[str, list] = {key: [] for key in INSTRUMENTS}
    song = Song(id=name, title=str(sheet.get("title") or name), bpm=bpm, sa=int(sheet.get("sa") or 62),
                mix=str(sheet.get("mix") or "classic"), place=str(sheet.get("place") or "jungle"), seconds=0, end=0, score=score)
    here: list[str] = []
    at, bars_done = 0.0, 0
    for index, part in enumerate(parts):
        if unknown := set(part) - KEYS:
            raise SongError(f"Part {index + 1}: unknown {', '.join(sorted(unknown))}")
        bars, do, friend = int(part.get("bars") or 0), part.get("do"), part.get("join")
        if bars < 1:
            raise SongError(f"Part {index + 1} needs a number of bars")
        until = at + bars * bar
        if friend:
            if friend not in PLAYS or friend in here:
                raise SongError(f"Part {index + 1}: {friend} cannot join")
            song.enters[friend] = at - 0.25 if here else -5.0  # the first one is there from the first picture
            here.append(friend)
        if not here:
            raise SongError("Somebody must join in the first part")
        playing = {PLAYS[one] for one in here}
        if do == "finale":
            _finale(score, playing, at)
            song.end = at
        elif do == "step":
            if part.get("step") not in STEPS:
                raise SongError(f"Part {index + 1}: unknown step {part.get('step')}")
            _clapping(score, at, bars, beat)
            song.steps.append([at, until, part["step"]])
        elif do:
            raise SongError(f"Part {index + 1}: unknown {do}")
        else:
            chords = part.get("chords") or [0]
            for n in range(bars):
                _rhythm(score, playing, at + n * bar, beat, int(chords[n % len(chords)]), fill=bool(part.get("fill")) and n == bars - 1)
            for key, who in ((part.get("tune"), part.get("by") or ["xylo"]), (part.get("under"), ["xylo"])):
                if not key:
                    continue
                if key not in tunes:
                    raise SongError(f"Part {index + 1}: no tune called {key}")
                if len(tunes[key]) != bars * 8:
                    raise SongError(f"Tune {key} has {len(tunes[key])} cells; part {index + 1} needs {bars * 8}")
                for instrument in who:
                    if instrument not in TUNEFUL or instrument not in playing:
                        raise SongError(f"Part {index + 1}: {instrument} cannot play the tune here")
                    quiet = key == part.get("under")
                    score[instrument] += [[*note, 0.55 if quiet else 1.0] for note in _line(tunes[key], at, half)]
        song.views += _views(part, here, at, until, bar, first=len(here) == 1)
        song.parts.append((round(at, 3), round(until, 3), _words(part)))
        at, bars_done = until, bars_done + bars
    song.seconds = round(at, 3)
    for notes in score.values():
        notes.sort(key=lambda note: note[0])
    return song


def _rhythm(score, playing, t, beat, chord, *, fill) -> None:
    half = beat / 2
    if "dholak" in playing:
        for i, hits in enumerate(("LR", "L", "R", "r", "R", "r", "LR", "R")):
            score["dholak"] += [[t + i * half, hit.upper(), 1.0 if hit.isupper() else 0.5] for hit in hits]
        if fill:
            score["dholak"] += [[t + 3 * beat + k * half / 2, "LR"[k % 2], 0.65 + k * 0.1] for k in range(4)]
    if "tabla" in playing:
        for i, (hit, level) in enumerate((("R", .9), ("R", .4), ("L", .9), ("R", .5), ("R", .8), ("L", .5), ("R", .7), ("L", .8))):
            score["tabla"].append([t + i * half, hit, level])
            if i in (3, 7):
                score["tabla"].append([t + (i + .5) * half, "R" if hit == "L" else "L", .5] if i == 3 else [t + (i + .5) * half, "R", .5])
    if "tuba" in playing:
        steps = (0, 7, 0, 7) if chord < 5 else (0, -5, 0, 2)
        score["tuba"] += [[t + b * beat, beat * .72, chord + step] for b, step in enumerate(steps)]


def _clapping(score, at, bars, beat) -> None:
    for n in range(bars):
        t = at + n * 4 * beat
        score["clap"] += [[t + b * beat, 1.0] for b in ((0, 1, 2, 2.5, 3) if n % 2 == 0 else (0, 1, 2, 3))]
        score["cymbal"] += [[t + i * beat / 2, 1.0 if i % 2 == 0 else .5] for i in range(8)]
        score["dholak"] += [[t + b * beat, "S", .9] for b in (0, 2)]


def _finale(score, playing, at) -> None:
    for key in ("dholak", "tabla"):
        if key in playing:
            score[key] += [[at, "L", 1.0], [at, "R", 1.0]]
    if "tuba" in playing:
        score["tuba"].append([at, 1.3, 0])
    if "flute" in playing:
        score["flute"].append([at, 1.4, 12, 1.0])
    if "xylo" in playing:
        score["xylo"] += [[at, 1.0, 0, 1.0], [at, 1.0, 12, 1.0]]
    score["cymbal"].append([at, 1.2])


def _views(part, here, at, until, bar, *, first) -> list:
    if part.get("do") == "step":
        return [[at, until, *STEP]]
    if part.get("do") == "finale":
        return [[at, until, *LAST]]
    if part.get("view") == "friends":  # one picture of each friend in turn, half a bar each
        out, n = [], 0
        order = [one for one in ("monkey", "rabbit", "bear", "peacock", "elephant") if one in here]
        while at + n * bar / 2 < until - 0.01:
            out.append([at + n * bar / 2, at + (n + 1) * bar / 2, *CLOSE[order[n % len(order)]]])
            n += 1
        return out
    if not part.get("join"):
        return [[at, until, *LAST]]
    cut = at + (until - at) * (.62 if first or part["join"] == "peacock" else .5)
    after = MEDIUM if first else WIDE if {"bear", "peacock"} & set(here) else FRONT[part["join"]] if part["join"] in FRONT else WIDE
    return [[at, cut, *CLOSE[part["join"]]], [cut, until, *after]]


def _words(part) -> str:
    names_ = {"elephant": "ढोलू हाथी ढोलक", "monkey": "टिपटिप बंदर तबला", "rabbit": "झुनझुन खरगोश ज़ाइलोफ़ोन",
              "bear": "भोंपू भालू ट्यूबा", "peacock": "सुरीला मोर बाँसुरी"}
    if part.get("join"):
        return f"{names_[part['join']]} लेकर आता है"
    return {"step": "सब ताली बजाते, कूदते और घूमते हैं", "finale": "आख़िरी सुर और काग़ज़ की कंफ़ेटी"}.get(part.get("do"), "सब साथ बजाते हैं")


def plan(song: Song, *, width: int = 1080, height: int = 1920, fps: int = 24) -> dict:
    """What web/band.js draws."""

    drop = WIDE_DROP if width > height else 0
    shots = []
    for view in song.views:
        start, until, places = view[0], view[1], view[2:]
        if places[0][2] > 8:  # only the pictures of the whole stage
            places = [p if i % 2 == 0 else [p[0], p[1] - drop, p[2]] for i, p in enumerate(places)]
        shots.append([start, until, *places])
    return {"width": width, "height": height, "fps": fps, "duration": song.seconds, "bpm": song.bpm, "score": song.score,
            "enters": song.enters, "steps": song.steps, "end": song.end, "place": song.place, "shots": shots}
