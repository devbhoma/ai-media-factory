"""Walking into and out of a scene.

An actor with an entrance starts just past the frame edge nearest their mark and walks (or runs) to it;
with an exit they leave by the nearest edge at the end of the scene, after their last line.
"""

from __future__ import annotations

from dataclasses import dataclass

OFF_LEFT, OFF_RIGHT = -0.14, 1.14
SPEED = {"walk": 0.55, "run": 1.0}  # stage widths per second
MIN_MOVE_S, MAX_MOVE_S = 0.6, 1.5
MAX_SHARE = 0.4  # a walk never takes more than this share of the scene


@dataclass(frozen=True)
class Movement:
    x: float
    pose: str | None = None  # walk/run while moving, None once on the mark
    facing: str | None = None
    moving: bool = False


def _ease(p: float) -> float:
    p = max(0.0, min(1.0, p))
    return p * p * (3 - 2 * p)


def _edge(x: float) -> float:
    return OFF_LEFT if x < 0.5 else OFF_RIGHT


def move_seconds(style: str, distance: float, scene_seconds: float) -> float:
    seconds = abs(distance) / SPEED.get(style, SPEED["walk"])
    seconds = max(MIN_MOVE_S, min(MAX_MOVE_S, seconds))
    return min(seconds, max(0.2, scene_seconds * MAX_SHARE))


def exit_start(character_id: str, style: str, x: float, scene_seconds: float, segments: list[dict] | None) -> float:
    """When the exit begins: late in the scene, but never before the actor's own last line ends."""
    seconds = move_seconds(style, _edge(x) - x, scene_seconds)
    start = scene_seconds - seconds
    for seg in segments or []:
        if seg.get("speaker") == character_id:
            start = max(start, float(seg.get("end") or 0.0))
    return min(start, max(0.0, scene_seconds - 0.25))


def movement_at(character_id: str, x: float, entrance: str, exit: str, t: float, scene_seconds: float,
                segments: list[dict] | None = None) -> Movement:
    """Where the actor stands at time t, and how they move, given their mark x."""
    if entrance:
        edge = _edge(x)
        seconds = move_seconds(entrance, x - edge, scene_seconds)
        if t < seconds:
            p = _ease(t / seconds)
            return Movement(edge + (x - edge) * p, entrance, "right" if x > edge else "left", True)
    if exit:
        start = exit_start(character_id, exit, x, scene_seconds, segments)
        if t >= start:
            edge = _edge(x)
            seconds = max(0.2, min(move_seconds(exit, edge - x, scene_seconds), scene_seconds - start))
            p = _ease((t - start) / seconds)
            return Movement(x + (edge - x) * p, exit, "right" if edge > x else "left", True)
    return Movement(x)
