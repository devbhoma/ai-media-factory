"""Song sheets of the jungle band: a small YAML file becomes the notes, who joins when, the dance steps and the camera shots.

A new song needs a new sheet, no new code. songs/README.md explains the format. A sheet may hold a second list of parts,
`long`, for the concert version. songs/links holds the short wordless scenes between two songs of a concert."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

FOLDER = Path(__file__).parent / "songs"
LINKS = FOLDER / "links"
PLAYS = {"elephant": "dholak", "monkey": "tabla", "rabbit": "xylo", "bear": "tuba", "peacock": "flute"}
INSTRUMENTS = (*PLAYS.values(), "clap", "cymbal", "sfx")
TUNEFUL = ("xylo", "flute")
TOGETHER = ("clap", "puddle", "wheels")      # copy-me parts: everybody puts the instrument down
STEPS = (*TOGETHER, "groove", "sway")        # groove and sway: some dance while the others play
PLACES = ("jungle", "rain", "train", "playground", "night", "dusk")
RHYTHMS = ("kaherwa", "drops", "train", "disco", "lori")
SOUNDS = ("rain", "whistle", "splash", "boing", "steam")
SCENES = ("run", "train", "wake", "dusk")    # what happens in a link, see web/links.js
KEYS = {"bars", "join", "tune", "by", "under", "chords", "fill", "do", "step", "view", "bpm", "dance", "stop", "moves", "sleep",
        "sound", "encore", "soft"}

# Where the friends stand. `tiers` is one above the other for tall pictures, `row` is side by side for wide ones.
TIERS = {"elephant": (0, .85, -.05), "monkey": (-1.18, 0, 2.55), "rabbit": (1.2, 0, 2.55), "bear": (-1.3, 2.6, -1.95), "peacock": (1.3, 2.6, -1.95)}
ROW = {"elephant": (0, .85, -.05), "monkey": (-1.6, 0, 2.3), "rabbit": (1.6, 0, 2.3), "bear": (-3.35, .85, -.1), "peacock": (3.6, .85, -.1)}

# Camera (from, look, to, look to), tuned on the tiers stage of web/band.js.
CLOSE = {
    "elephant": ([-.9, 2.9, 5.2], [0, 2.1, 0], [.3, 2.8, 6.2], [0, 2.1, 0]),
    "monkey": ([-1.9, 1.7, 6.9], [-1.15, 1.05, 2.6], [-1.2, 1.8, 7.3], [-1.12, 1.05, 2.6]),
    "rabbit": ([2.0, 1.9, 6.9], [1.2, 1.1, 2.6], [1.2, 2.1, 7.3], [1.18, 1.1, 2.6]),
    "bear": ([-1.9, 4.6, 3.7], [-1.12, 4.0, -2], [-1.1, 4.8, 4.2], [-1.1, 4.0, -2]),
    "peacock": ([2.0, 4.6, 4.0], [1.35, 4.15, -2], [1.1, 4.8, 4.6], [1.33, 4.1, -2]),
}
VIEWS = {
    "tiers": {
        "medium": ([0, 3.2, 8.8], [0, 2.4, 0]),
        "front:monkey": ([-.4, 3.2, 12.4], [-.35, 2.0, 1], [-.2, 3.2, 11.8], [-.3, 2.0, 1]),
        "front:rabbit": ([.2, 3.4, 13.2], [0, 2.1, 1], [0, 3.4, 12.6], [0, 2.1, 1]),
        "wide": ([0, 4.4, 15.4], [0, 3.0, 0], [0, 4.2, 14.4], [0, 3.05, 0]),
        "step": ([0, 4.2, 15.4], [0, 3.1, 0], [0, 4.2, 14.2], [0, 3.1, 0]),
        "last": ([-.6, 4.4, 15.7], [0, 3.1, 0], [0, 4.2, 14.5], [0, 3.1, 0]),
        "pan": ([-1.4, 3.4, 13.2], [-.4, 2.7, 0], [1.4, 3.9, 13.6], [.4, 2.9, 0]),
        "cover": ([0, 4.0, 13.6], [0, 2.95, 0]),
    },
    "row": {
        "medium": ([0, 2.9, 7.6], [0, 2.1, 0]),
        "front:monkey": ([-1.6, 2.5, 9.4], [-.9, 1.75, 1], [-.9, 2.6, 9.0], [-.6, 1.75, 1]),
        "front:rabbit": ([1.6, 2.6, 9.8], [.5, 1.8, 1], [.6, 2.7, 9.6], [.2, 1.8, 1]),
        "wide": ([0, 3.4, 12.0], [0, 2.05, 0], [0, 3.2, 11.1], [0, 2.05, 0]),
        "step": ([0, 3.3, 11.8], [0, 2.15, 0], [0, 3.2, 10.8], [0, 2.15, 0]),
        "last": ([-.8, 3.4, 12.2], [0, 2.1, 0], [0, 3.2, 11.0], [0, 2.1, 0]),
        "pan": ([-3.0, 2.7, 8.2], [-2.0, 1.9, 0], [3.0, 2.7, 8.2], [2.0, 1.9, 0]),
        "cover": ([0, 3.1, 10.2], [0, 2.1, 0]),
        "link": ([0, 2.9, 11.6], [0, 1.85, 0], [0, 2.8, 11.0], [0, 1.85, 0]),
        "link:near": ([0, 2.9, 10.6], [0, 1.9, 1], [0, 2.8, 9.8], [0, 1.85, 1]),
        "link:far": ([0, 3.1, 13.0], [0, 1.95, 0], [0, 3.0, 12.4], [0, 1.95, 0]),
        "link:sky": ([0, 3.0, 11.8], [0, 2.3, 0], [0, 3.2, 12.4], [0, 2.9, 0]),
    },
}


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
    steps: list = field(default_factory=list)    # [[from, to, step], ...]: everybody dances
    dances: list = field(default_factory=list)   # [[from, to, step, [friends]], ...]: the others play
    freezes: list = field(default_factory=list)  # [[from, to, friend who cannot keep still or ""], ...]
    sleeps: dict = field(default_factory=dict)   # friend -> time
    tempo: list = field(default_factory=list)    # [[time, beats before it, beats a second], ...]
    beats: list = field(default_factory=list)    # the time of every beat
    parts: list = field(default_factory=list)    # [(from, to, words for people), ...]
    views: list = field(default_factory=list)    # [[from, to, name of the view], ...]
    soft: bool = False                           # a quiet ending without confetti
    levels: dict = field(default_factory=dict)   # instrument -> how much louder or softer than in the mix
    scene: str = ""                              # a link: what happens in it


def names() -> list[str]:
    return sorted(path.stem for path in FOLDER.glob("*.yaml"))


def load(name: str, *, long: bool = False) -> Song:
    if name not in names():
        raise SongError(f"No song sheet called {name}. There are: {', '.join(names())}")
    sheet = yaml.safe_load((FOLDER / f"{name}.yaml").read_text(encoding="utf-8"))
    if long:
        if not sheet.get("long"):
            raise SongError(f"The song {name} has no long version")
        sheet = {**sheet, "parts": sheet["long"], "start": sheet.get("long_start", sheet.get("start"))}
    return arrange(name, sheet)


def load_link(name: str) -> Song:
    path = LINKS / f"{name}.yaml"
    if path.parent != LINKS or not path.is_file():
        raise SongError(f"No link called {name}")
    return arrange(name, yaml.safe_load(path.read_text(encoding="utf-8")))


def cells(text: str) -> list:
    out = []
    for word in str(text).split():
        try:
            out.append(word if word in "-." else int(word))
        except ValueError as exc:
            raise SongError(f"A tune holds numbers, '-' and '.', not '{word}'") from exc
    return out


def _line(tune: list, start: float, half: float, longest: int) -> list:
    notes = []
    for i, cell in enumerate(tune):
        if isinstance(cell, int):
            held = 1
            while i + held < len(tune) and tune[i + held] == "-":
                held += 1
            notes.append([start + i * half, min(held, longest) * half, cell])
    return notes


def _friends(value, index: int) -> list[str]:
    friends = [value] if isinstance(value, str) else list(value or [])
    if wrong := [one for one in friends if one not in PLAYS]:
        raise SongError(f"Part {index + 1}: {', '.join(map(str, wrong))} is not in the band")
    return friends


def _speed(value) -> float:
    bpm = float(value or 0)
    if not 50 <= bpm <= 170:
        raise SongError("bpm must be between 50 and 170")
    return bpm


def _choice(sheet: dict, key: str, allowed: tuple, usual: str) -> str:
    value = str(sheet.get(key) or usual)
    if value not in allowed:
        raise SongError(f"Unknown {key}: {value}")
    return value


def arrange(name: str, sheet: dict) -> Song:
    """Checks the sheet and writes out every note, entrance, dance step and shot."""

    bpm, count = _speed(sheet.get("bpm")), int(sheet.get("beats") or 4)
    if count not in (3, 4):
        raise SongError("A bar has 3 or 4 beats")
    rhythm = _choice(sheet, "rhythm", RHYTHMS, "lori" if count == 3 else "kaherwa")
    if (rhythm == "lori") != (count == 3):
        raise SongError("The rhythm lori has 3 beats, the others have 4")
    tunes = {key: cells(text) for key, text in (sheet.get("tunes") or {}).items()}
    parts = sheet.get("parts") or []
    if not parts or parts[-1].get("do") != "finale":
        raise SongError("The last part must be the finale")
    score: dict[str, list] = {key: [] for key in INSTRUMENTS}
    song = Song(id=name, title=str(sheet.get("title") or name), bpm=bpm, sa=int(sheet.get("sa") or 62), mix=str(sheet.get("mix") or "classic"),
                place=_choice(sheet, "place", PLACES, "jungle"), seconds=0, end=0, score=score)
    song.levels = {str(key): float(value) for key, value in (sheet.get("levels") or {}).items()}
    if not set(song.levels) <= set(INSTRUMENTS):
        raise SongError("levels holds instruments: " + ", ".join(INSTRUMENTS))
    if sheet.get("scene"):
        song.scene = _choice(sheet, "scene", SCENES, "")
    here = _friends(sheet.get("start"), -1) if not song.scene else list(PLAYS)
    song.enters = {one: -5.0 for one in here}
    link_plays = {str(one) for one in sheet.get("play") or []}
    if not link_plays <= set(PLAYS.values()):
        raise SongError("play holds instruments: " + ", ".join(PLAYS.values()))
    at, beats_done = 0.0, 0
    for index, part in enumerate(parts):
        if unknown := set(part) - KEYS:
            raise SongError(f"Part {index + 1}: unknown {', '.join(sorted(unknown))}")
        bars, do, friend = int(part.get("bars") or 0), part.get("do"), part.get("join")
        if bars < 1:
            raise SongError(f"Part {index + 1} needs a number of bars")
        if part.get("bpm"):
            bpm = _speed(part["bpm"])
        beat = 60 / bpm
        bar, half = count * beat, beat / 2
        if not song.tempo or song.tempo[-1][2] != 1 / beat:
            song.tempo.append([at, beats_done, 1 / beat])
        song.beats += [at + k * beat for k in range(bars * count)]
        until = at + bars * bar
        alone = not here
        if friend:
            if friend not in PLAYS or friend in here:
                raise SongError(f"Part {index + 1}: {friend} cannot join")
            song.enters[friend] = at - 0.25 if at else -5.0  # who is there from the first picture does not pop up
            here.append(friend)
        if not here:
            raise SongError("Somebody must join in the first part")
        for one in _friends(part.get("sleep"), index):
            if one not in here or one in song.sleeps:
                raise SongError(f"Part {index + 1}: {one} cannot fall asleep")
            song.sleeps[one] = at
        dancers = _friends(part.get("dance"), index)
        if not set(dancers) <= set(here) - set(song.sleeps):
            raise SongError(f"Part {index + 1}: only friends who are awake and on the stage can dance")
        awake = [one for one in here if one not in song.sleeps and one not in dancers]
        playing = link_plays if song.scene else {PLAYS[one] for one in awake}
        stop = int(part.get("stop") or 0)
        if not 0 <= stop < bars or (stop and do):
            raise SongError(f"Part {index + 1}: stop must leave some music")
        if (kind := part.get("sound")) and kind not in SOUNDS:
            raise SongError(f"Part {index + 1}: unknown sound {kind}")
        if kind:
            score["sfx"].append([at, kind, until - at])
        if do == "finale":
            song.end, song.soft = at, bool(part.get("soft"))
            _finale(score, playing, at, soft=song.soft)
            if part.get("encore"):  # the bear did not notice that the song is over
                score["tuba"] += [[at + 2 * beat, beat * .7, 0], [at + 3 * beat, beat * 1.6, -5]]
        elif do == "step":
            if part.get("step") not in TOGETHER:
                raise SongError(f"Part {index + 1}: unknown step {part.get('step')}")
            _together(score, at, bars, beat, count, part["step"])
            song.steps.append([at, until, part["step"]])
        elif do:
            raise SongError(f"Part {index + 1}: unknown {do}")
        else:
            chords, sounding = part.get("chords") or [0], bars - stop
            for n in range(sounding):
                _rhythm(score, playing, at + n * bar, beat, int(chords[n % len(chords)]), rhythm, fill=bool(part.get("fill")) and n == sounding - 1)
            for key, who in ((part.get("tune"), part.get("by") or ["xylo"]), (part.get("under"), ["xylo"])):
                if not key:
                    continue
                if key not in tunes:
                    raise SongError(f"Part {index + 1}: no tune called {key}")
                if len(tunes[key]) != sounding * count * 2:
                    raise SongError(f"Tune {key} has {len(tunes[key])} cells; part {index + 1} needs {sounding * count * 2}")
                for instrument in who:
                    if instrument not in TUNEFUL or instrument not in playing:
                        raise SongError(f"Part {index + 1}: {instrument} cannot play the tune here")
                    quiet = key == part.get("under")
                    score[instrument] += [[*note, 0.55 if quiet else 1.0] for note in _line(tunes[key], at, half, 4 if count == 4 else 6)]
            if dancers:
                step = part.get("step") or "groove"
                if step not in STEPS:
                    raise SongError(f"Part {index + 1}: unknown step {step}")
                song.dances.append([at, until, step, dancers])
            if stop:
                moves = _friends(part.get("moves"), index)
                song.freezes.append([until - stop * bar, until, moves[0] if moves else ""])
                if moves:
                    score["sfx"].append([until - bar * .45, "boing", .5])
        song.views += _views(part, here, at, until, bar, first=alone, link=bool(song.scene))
        song.parts.append((round(at, 3), round(until, 3), _words(part)))
        at, beats_done = until, beats_done + bars * count
    song.seconds = round(at, 3)
    for notes in score.values():
        notes.sort(key=lambda note: note[0])
    return song


# One bar of dholak in half beats: L is the low side, R the high side, a small r a light touch.
DHOLAK = {"kaherwa": ("LR", "L", "R", "r", "R", "r", "LR", "R"), "drops": ("L", "r", "R", "r", "L", "L", "R", "r"),
          "train": ("LR", "r", "R", "r", "LR", "r", "R", "R"), "disco": ("L", "R", "LR", "R", "L", "R", "LR", "R"), "lori": ("L", "", "r", "", "r", "")}
TABLA = {"kaherwa": (("R", .9), ("R", .4), ("L", .9), ("R", .5), ("R", .8), ("L", .5), ("R", .7), ("L", .8)),
         "drops": (("R", .8), None, ("R", .6), ("R", .6), ("L", .8), None, ("R", .7), ("R", .4)),
         "train": (("L", .8), ("R", .5), ("R", .7), ("R", .5), ("L", .8), ("R", .5), ("R", .7), ("R", .5)),
         "disco": (("R", .5), ("L", .8), ("R", .5), ("L", .8), ("R", .5), ("L", .8), ("R", .7), ("L", .9)),
         "lori": (("R", .5), None, ("L", .35), None, ("R", .35), None)}


def _rhythm(score, playing, t, beat, chord, rhythm, *, fill) -> None:
    half = beat / 2
    gentle = .55 if rhythm == "lori" else 1.0
    if "dholak" in playing:
        for i, hits in enumerate(DHOLAK[rhythm]):
            score["dholak"] += [[t + i * half, hit.upper(), (1.0 if hit.isupper() else 0.5) * gentle] for hit in hits]
        if fill:
            score["dholak"] += [[t + 3 * beat + k * half / 2, "LR"[k % 2], 0.65 + k * 0.1] for k in range(4)]
    if "tabla" in playing:
        for i, hit in enumerate(TABLA[rhythm]):
            if hit:
                score["tabla"].append([t + i * half, *hit])
            if rhythm == "kaherwa" and i in (3, 7):
                score["tabla"].append([t + (i + .5) * half, "R" if hit[0] == "L" else "L", .5] if i == 3 else [t + (i + .5) * half, "R", .5])
    if "tuba" in playing:
        steps = (0, 7, 0, 7) if chord < 5 else (0, -5, 0, 2)
        if rhythm == "lori":
            score["tuba"] += [[t, beat * 1.8, chord], [t + 2 * beat, beat * .8, chord + steps[1]]]
        elif rhythm == "disco":  # on the off beats
            score["tuba"] += [[t + (b + .5) * beat, beat * .4, chord + step] for b, step in enumerate(steps)]
        elif rhythm == "train":  # pom, pom-pom
            score["tuba"] += [[t + b * beat, beat * long, chord + step] for b, long, step in ((0, .7, 0), (1, .4, 0), (1.5, .4, 0), (2, .7, steps[1]), (3, .4, 0), (3.5, .4, 0))]
        elif rhythm == "drops":
            score["tuba"] += [[t + b * beat, beat * .5, chord + step] for b, step in ((0, 0), (1.5, steps[1]), (2, 0), (3.5, steps[3]))]
        else:
            score["tuba"] += [[t + b * beat, beat * .72, chord + step] for b, step in enumerate(steps)]


def _together(score, at, bars, beat, count, step) -> None:
    """The copy-me part: only claps, stamps and small sounds, so children hear the step."""

    for n in range(bars):
        t = at + n * count * beat
        if step == "wheels":  # chuk-chuk chuk-chuk
            score["sfx"] += [[t + b * beat, "steam", .5 if b % 1 else 1.0] for b in (0, .5, 1, 1.5, 2, 2.5, 3, 3.5) if b < count]
            score["dholak"] += [[t + b * beat, "S", .8] for b in range(count)]
        else:
            score["clap"] += [[t + b * beat, 1.0] for b in ((0, 1, 2, 2.5, 3) if n % 2 == 0 else (0, 1, 2, 3))]
            score["dholak"] += [[t + b * beat, "S", .9] for b in (0, 2)]
        if step == "puddle":  # they land on the second and the fourth beat
            score["sfx"] += [[t + b * beat, "splash", 1.0] for b in (1, 3)]
        score["cymbal"] += [[t + i * beat / 2, 1.0 if i % 2 == 0 else .5] for i in range(count * 2)]


def _finale(score, playing, at, *, soft) -> None:
    for key in ("dholak", "tabla"):
        if key in playing and not soft:
            score[key] += [[at, "L", 1.0], [at, "R", 1.0]]
    if "tuba" in playing:
        score["tuba"].append([at, 1.3, 0])
    if "flute" in playing:
        score["flute"].append([at, 1.4, 0 if soft else 12, 1.0])
    if "xylo" in playing or soft:
        score["xylo"] += [[at, 1.0, 0, .7 if soft else 1.0], [at + (.12 if soft else 0), 1.0, 12, .7 if soft else 1.0]]
    if not soft:
        score["cymbal"].append([at, 1.2])


def _views(part, here, at, until, bar, *, first, link) -> list:
    asked = part.get("view")
    if link:
        if asked and asked not in VIEWS["row"]:
            raise SongError(f"Unknown view: {asked}")
        return [[at, until, asked or "link"]]
    if asked == "friends":  # one picture of each friend in turn, half a bar each
        out, n = [], 0
        order = [one for one in ("monkey", "rabbit", "bear", "peacock", "elephant") if one in here]
        while at + n * bar / 2 < until - 0.01:
            out.append([at + n * bar / 2, at + (n + 1) * bar / 2, f"close:{order[n % len(order)]}"])
            n += 1
        return out
    if asked in PLAYS:
        cut = at + (until - at) * .55
        return [[at, cut, f"close:{asked}"], [cut, until, "wide"]]
    if asked and asked not in VIEWS["tiers"]:
        raise SongError(f"Unknown view: {asked}")
    if asked:
        return [[at, until, asked]]
    if part.get("do") == "step":
        return [[at, until, "step"]]
    joins = part.get("join")
    if part.get("do") == "finale" or not joins:
        return [[at, until, "last"]]
    cut = at + (until - at) * (.62 if first or joins == "peacock" else .5)
    after = (f"medium:{joins}" if first else "wide" if {"bear", "peacock"} & set(here) or len(here) > 3 or joins == "elephant" else f"front:{joins}")
    return [[at, cut, f"close:{joins}"], [cut, until, after]]


def _words(part) -> str:
    names_ = {"elephant": "ढोलू हाथी ढोलक", "monkey": "टिपटिप बंदर तबला", "rabbit": "झुनझुन खरगोश ज़ाइलोफ़ोन",
              "bear": "भोंपू भालू ट्यूबा", "peacock": "सुरीला मोर बाँसुरी"}
    if part.get("stop"):
        return "संगीत रुका, सब मूर्ति बन गए"
    if part.get("sleep"):
        return "एक-एक करके सबको नींद आ रही है"
    if part.get("dance"):
        return "कुछ दोस्त बजाते हैं, कुछ नाचते हैं"
    if part.get("join"):
        return f"{names_[part['join']]} लेकर आता है"
    if part.get("do") == "step":
        return {"clap": "सब ताली बजाते, कूदते और घूमते हैं", "puddle": "सब पानी में छप-छप कूदते हैं", "wheels": "सबके हाथ रेल के पहिए जैसे घूमते हैं"}[part["step"]]
    if part.get("do") == "finale":
        return "सब सो गए, चाँद मुस्कुराता है" if part.get("soft") else "आख़िरी सुर और काग़ज़ की कंफ़ेटी"
    return "सब साथ बजाते हैं"


def _moved(camera, friend: str, places: dict) -> list:
    shift = [new - old for new, old in zip(places[friend], TIERS[friend])]
    return [[round(value + by, 3) for value, by in zip(point, shift)] for point in camera]


def camera(view: str, layout: str) -> list:
    """The camera of a view: [from, look] or [from, look, to, look to]."""

    places = ROW if layout == "row" else TIERS
    kind, _, friend = view.partition(":")
    if kind == "close" and friend == "elephant" and layout == "row":  # nearer, so nobody in front cuts into the picture
        return [[-.5, 2.9, 4.7], [0, 2.1, 0], [.3, 2.8, 5.0], [0, 2.1, 0]]
    if kind == "close":
        return _moved(CLOSE[friend], friend, places)
    if kind == "medium" and friend and friend != "elephant":  # the first friend alone, seen from a little further
        x, y, z = places[friend]
        return [[x * .8, y + 2.3, z + 7.6], [x * .85, y + 1.35, z]]
    if kind == "medium":
        view = "medium"
    return [list(point) for point in VIEWS[layout][view]]


def plan(song: Song, *, width: int = 1080, height: int = 1920, fps: int = 24, view: str = "", wipe: tuple = ("", "")) -> dict:
    """What web/band.js draws. `view` keeps the camera on one view; `wipe` is the colour of the paper that opens and closes the picture."""

    layout = "row" if width > height or song.scene else "tiers"
    places = ROW if layout == "row" else TIERS
    shots = [[0, song.seconds, *camera(view, layout)]] if view else [[start, until, *camera(name, layout)] for start, until, name in song.views]
    return {"width": width, "height": height, "fps": fps, "duration": song.seconds, "bpm": song.bpm, "tempo": song.tempo, "score": song.score,
            "enters": song.enters, "steps": song.steps, "dances": song.dances, "freezes": song.freezes, "sleeps": song.sleeps, "end": song.end,
            "soft": song.soft, "scene": song.scene, "place": song.place, "layout": layout, "stand": places, "wipe": list(wipe), "shots": shots}
