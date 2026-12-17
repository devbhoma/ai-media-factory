"""Checks a written script for mistakes a viewer notices but validation lets through.

Each problem is a short sentence the writer can act on (it is sent back with a retry) and the
script page shows. None of them makes a script invalid: a script that still has one after the
retry is kept and the problem is shown to the person reviewing it.
"""

from __future__ import annotations

import re

from app.schemas.script import ScriptPayload
from app.textutil import foreign_letters

NARRATOR = "narrator"
# Places with a ceiling: a car or a bus there is a mistake, not a joke the renderer can stage.
INDOOR_THEMES = {"modern_room", "kitchen", "library", "classroom", "office", "clinic", "hospital", "forest_clinic",
                 "laboratory", "lab", "cafe", "room", "space_station"}
VEHICLES = {"car", "truck", "bus", "motorcycle", "train", "airplane", "helicopter", "boat", "rocket", "tractor"}
_VOCATIVE = re.compile(r"^\s*([^,!?।:\-—]{1,30})\s*[,!?।:\-—]")


def _norm(text: str) -> str:
    return " ".join(str(text or "").replace("जी", " ").split()).strip().lower()


def lint_script(payload: ScriptPayload | dict, language: str | None = None) -> list[str]:
    parsed = payload if isinstance(payload, ScriptPayload) else ScriptPayload.model_validate(payload)
    language = language or parsed.spoken_language
    problems: list[str] = []
    names = {spec.id: spec.name for spec in parsed.characters}
    by_name = {_norm(spec.name): spec.id for spec in parsed.characters}
    themes = {bg.id: bg.theme for bg in parsed.stage_backgrounds}

    if language == "hi" and foreign_letters(parsed.title):
        problems.append(f"The title has letters from another script ({foreign_letters(parsed.title)[:12]}); "
                        "write it in Devanagari.")
    unknown: list[str] = []
    for number, scene in enumerate(parsed.scenes, 1):
        on_stage = {actor.character_id for actor in scene.actors}
        for line in scene.lines:
            speaker = line.speaker
            if speaker == NARRATOR:
                continue
            if speaker not in names:
                if _norm(speaker) in by_name:
                    speaker = by_name[_norm(speaker)]
                else:
                    if speaker not in unknown:
                        unknown.append(speaker)
                    continue
            if on_stage and speaker not in on_stage:
                problems.append(f"Scene {number}: {names[speaker]} speaks but is not on stage; add them to the "
                                "scene's actors or give the line to someone who is.")
            match = _VOCATIVE.match(line.text)
            if match and _norm(match.group(1)) == _norm(names[speaker]):
                problems.append(f"Scene {number}: {names[speaker]} calls out their own name (\"{line.text[:40]}\"); "
                                "the line probably belongs to someone else.")
        theme = themes.get(scene.background_id or "")
        if theme in INDOOR_THEMES:
            inside = [prop.kind for prop in scene.props if prop.kind in VEHICLES]
            if inside:
                problems.append(f"Scene {number}: a {inside[0]} inside a {theme.replace('_', ' ')}; move the scene "
                                "outdoors or drop the vehicle.")
    if unknown:
        problems.insert(0, "Lines are given to speakers who are not in characters (" + ", ".join(unknown[:4]) +
                        "); use a character id from characters or narrator.")
    return problems
