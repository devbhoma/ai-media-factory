"""What the animated renderer can actually draw, in words a writer can use.

Story and script writers get this list so they write scenes that can be shown: a story set in a
"satellite control room" with an "ancient granary" used to come out as labelled boxes.
"""

from __future__ import annotations

from functools import lru_cache

from app.modules.video_types.entities import ENTITY_DEFS
from app.schemas.script import EnvironmentTheme, Pose, PropKind, RigType

_NOT_FOR_WRITERS = {"custom_object", "label_pin", "speech_bubble", "spark", "warning", "exclamation", "arrow", "bird_injured", "prescription"}


@lru_cache(maxsize=1)
def drawable_vocabulary() -> dict[str, list[str]]:
    groups = {d.kind: d.group for d in ENTITY_DEFS}
    objects, vehicles, landmarks, effects = [], [], [], []
    for kind in PropKind.__args__:  # type: ignore[attr-defined]
        if kind in _NOT_FOR_WRITERS:
            continue
        group = groups.get(kind, "object")
        name = kind.replace("_", " ")
        {"vehicle": vehicles, "structure": landmarks, "effect": effects}.get(group, objects).append(name)
    return {
        "places": [theme.replace("_", " ") for theme in EnvironmentTheme.__args__],  # type: ignore[attr-defined]
        "characters": [rig.replace("_", " ") for rig in RigType.__args__ if rig not in {"crowd", "stick_bean"}],  # type: ignore[attr-defined]
        "objects": objects,
        "vehicles": vehicles,
        "landmarks": landmarks,
        "effects": effects,
        "actions": [pose.replace("_", " ") for pose in Pose.__args__],  # type: ignore[attr-defined]
    }


def vocabulary_rule(video_type: str) -> str:
    """The instruction that goes with the list; image-based formats can paint anything."""

    if video_type in {"image_based", "image_to_video", "motion_graphics"}:
        return ""
    return (
        "DRAWABLE: the video is animated from a fixed library. Set every scene in one of drawable.places, use only "
        "characters whose body is in drawable.characters, and only objects, vehicles, landmarks and effects from the "
        "drawable lists. If an idea needs something else, change the idea (a 'satellite tablet' becomes a phone, a "
        "'granary' becomes a house). Use at most two places per story."
    )
