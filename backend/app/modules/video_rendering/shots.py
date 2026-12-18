"""Shot planning: cut one scene into 2–3 second shots without touching its audio.

A scene used to be one slow camera move of 6–10 seconds with a small figure in the middle of a
wide stage. Shorts hold attention by changing the picture every few seconds, so a scene is now
cut into shots (establishing, medium, close-up, reaction, two-shot). Cuts follow speaker changes
in the scene's spoken lines when there are any; long stretches are split evenly. The scene's frame
count is unchanged, so narration, lip-sync and subtitles stay exactly in time.

All positions are in normalised stage coordinates (0..1 of the stage canvas, which is 1.35x the
output frame). A camera is (centre x, centre y, zoom) with the same meaning as CameraKeyframes:
zoom 1.0 shows ~93% of the stage height.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.modules.video_types.entities import VEHICLE_KINDS
from app.schemas.script import ActorBeat, Scene

STAGE_FACTOR = 1.35  # stage canvas / output frame (see build_stage_background)
VIEW_FACTOR = 1.25  # a zoom-1.0 view is 1.25x the output frame
UNIT = 0.115  # character unit = min(stage w, h) * UNIT * scale (see draw_character)
MIN_ZOOM, MAX_ZOOM = 1.0, 4.0
LARGE_ACTOR_SCALE = 1.4  # actors staged at least this large are never framed in close-up
# How much of the frame height the subject fills.
MEDIUM_FILL, CLOSE_FILL = 0.56, 0.66
MOVING_VEHICLE_ACTIONS = {"drive", "jump", "crash", "fly", "float"}


@dataclass(frozen=True)
class Cam:
    x: float
    y: float
    zoom: float


@dataclass(frozen=True)
class Shot:
    start: int  # first frame (inclusive)
    end: int  # last frame (exclusive)
    kind: str  # establishing | medium | close | reaction | two_shot | wide
    begin: Cam
    finish: Cam
    subject: str | None = None  # character id the shot is about


def _ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 0.5 - 0.5 * math.cos(math.pi * t)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _speech_bounds(speech: list[dict], frames: int, fps: int) -> list[tuple[int, int, str | None]]:
    """Cuts on the voice's own line starts: a new speaker gets the shot the moment they start talking."""
    bounds: list[tuple[int, int, str | None]] = []
    for seg in sorted(speech, key=lambda s: float(s.get("start", 0))):
        speaker = seg.get("speaker") or None
        speaker = None if speaker == "narrator" else speaker
        start = 0 if not bounds else min(frames, round(float(seg.get("start", 0)) * fps))
        if bounds and bounds[-1][2] == speaker:
            continue
        if bounds and start <= bounds[-1][0]:
            bounds[-1] = (bounds[-1][0], bounds[-1][1], speaker)
            continue
        if bounds:
            bounds[-1] = (bounds[-1][0], start, bounds[-1][2])
        bounds.append((start, frames, speaker))
    return [b for b in bounds if b[1] > b[0]]


def _segments(scene: Scene, frames: int, fps: int, target_s: float,
              speech: list[dict] | None = None) -> list[tuple[int, int, str | None]]:
    """(start, end, speaker) segments: speaker changes first, then even splits of long stretches."""

    lines = [line for line in scene.lines if line.text.strip()]
    raw: list[tuple[float, str | None]] = []  # (weight, speaker)
    timed = _speech_bounds(speech, frames, fps) if speech else []
    if len(timed) > 1:
        raw = []
    elif len(lines) > 1:
        for line in lines:
            speaker = None if line.speaker == "narrator" else line.speaker
            if raw and raw[-1][1] == speaker:
                raw[-1] = (raw[-1][0] + len(line.text), speaker)
            else:
                raw.append((float(len(line.text)), speaker))
    else:
        raw.append((1.0, None if not lines or lines[0].speaker == "narrator" else lines[0].speaker))
    total = sum(weight for weight, _ in raw) or 1.0
    bounds: list[tuple[int, int, str | None]] = list(timed) if len(timed) > 1 else []
    cursor = 0
    for index, (weight, speaker) in enumerate(raw):
        end = frames if index == len(raw) - 1 else min(frames, cursor + round(frames * weight / total))
        if end > cursor:
            bounds.append((cursor, end, speaker))
        cursor = end
    target = max(1, round(target_s * fps))
    minimum = max(1, round(min(1.2, target_s * 0.5) * fps))
    split: list[tuple[int, int, str | None]] = []
    for start, end, speaker in bounds:
        length = end - start
        parts = max(1, round(length / target)) if length >= 1.6 * target else 1
        for part in range(parts):
            a = start + round(length * part / parts)
            b = start + round(length * (part + 1) / parts)
            split.append((a, b, speaker))
    merged: list[tuple[int, int, str | None]] = []
    for segment in split:
        if merged and (segment[1] - segment[0] < minimum or merged[-1][1] - merged[-1][0] < minimum):
            a, _b, speaker = merged[-1]
            merged[-1] = (a, segment[1], speaker if speaker is not None else segment[2])
        else:
            merged.append(segment)
    return merged


def _actor_at(actor: ActorBeat, pct: float) -> tuple[float, float]:
    e = _ease(pct)
    x = actor.x + ((actor.target_x - actor.x) * e if actor.target_x is not None else 0.0)
    y = actor.y + ((actor.target_y - actor.y) * e if actor.target_y is not None else 0.0)
    return x, y


def _zoom_for_height(view_height: float, out_w: int, out_h: int) -> float:
    """Zoom that shows view_height (normalised stage height) on screen."""

    stage_h = out_h * STAGE_FACTOR
    return _clamp((out_h * VIEW_FACTOR) / max(1e-6, view_height * stage_h), MIN_ZOOM, MAX_ZOOM)


def _frame_on(actor: ActorBeat, pct: float, kind: str, out_w: int, out_h: int) -> Cam:
    x, y = _actor_at(actor, pct)
    stage_w, stage_h = out_w * STAGE_FACTOR, out_h * STAGE_FACTOR
    unit_y = min(stage_w, stage_h) * UNIT * actor.scale / stage_h
    height = 2.4 * unit_y  # head top to feet
    if kind == "close":
        # Head to knees, framed a little above the body centre.
        return Cam(x, y - 0.15 * unit_y, _zoom_for_height(height / CLOSE_FILL * 0.72, out_w, out_h))
    return Cam(x, y + 0.1 * unit_y, _zoom_for_height(height / MEDIUM_FILL, out_w, out_h))


def _two_shot(a: ActorBeat, b: ActorBeat, pct: float, out_w: int, out_h: int) -> Cam:
    (ax, ay), (bx, by) = _actor_at(a, pct), _actor_at(b, pct)
    stage_w, stage_h = out_w * STAGE_FACTOR, out_h * STAGE_FACTOR
    unit_y = min(stage_w, stage_h) * UNIT * max(a.scale, b.scale) / stage_h
    aspect = out_w / out_h
    width_needed = abs(ax - bx) + 0.22  # normalised stage width, with margin for both bodies
    height_from_width = width_needed * stage_w / (aspect * stage_h)
    height = max(2.4 * unit_y * 1.6, height_from_width)
    return Cam((ax + bx) / 2, (ay + by) / 2 + 0.1 * unit_y, _zoom_for_height(height, out_w, out_h))


def _group_shot(actors: list[ActorBeat], pct: float, out_w: int, out_h: int) -> Cam:
    """Everyone in the scene, as large as the frame allows: the opening of a scene in a tall frame.

    A full-stage view put people in the bottom third under an empty wall; this keeps the room behind them
    and makes them the picture."""
    ordered = sorted(actors, key=lambda actor: _actor_at(actor, pct)[0])
    cam = _two_shot(ordered[0], ordered[-1], pct, out_w, out_h)
    # Never closer than a medium shot of the largest of them, so the next shot still reads as a cut in.
    biggest = max(actors, key=lambda actor: actor.scale)
    loosest = _frame_on(biggest, pct, "medium", out_w, out_h).zoom / 1.2
    return Cam(cam.x, cam.y, max(MIN_ZOOM, min(cam.zoom, loosest)))


# How far a toon reaches from its centre, in character units, measured on the rig (engines/toon_rig.py):
# the back of the body, and the front for poses with an arm out. Listeners only change their faces (acting.py),
# so a bystander's arm is out only when their own pose puts it out.
BODY_REACH = 0.6
TIGHTEN_MAX = 1.2  # a shot may go this much closer to leave a bystander out; more would crop heads
# A medium shot shows the whole body with room to spare, so it may go further: in a crowded scene that is what
# keeps a neighbour out, instead of pulling back to the whole room.
MEDIUM_TIGHTEN_MAX = 1.4
# Measured to the outline, plus a margin for the soft edge and the hand's swing.
FRONT_REACH = {"talk": 1.0, "point": 1.2, "examine": 1.08, "hand_over": 1.2, "reach": 1.2, "throw": 1.2,
               "run": 1.04, "walk": 0.8}


def _reach(actor: ActorBeat, out_w: int, out_h: int, *, arms: bool) -> tuple[float, float]:
    """(left, right) extent of the drawn character from its centre, in normalised stage width."""

    stage_w, stage_h = out_w * STAGE_FACTOR, out_h * STAGE_FACTOR
    unit = min(stage_w, stage_h) * UNIT * actor.scale / stage_w
    front = (FRONT_REACH.get(actor.pose, BODY_REACH) if arms else BODY_REACH) * unit
    back = BODY_REACH * unit
    return (back, front) if actor.facing == "right" else (front, back)


def _as_seen(actors: list[ActorBeat], keep: set[str], speech: list[dict] | None, t0: float, t1: float) -> list[ActorBeat]:
    """Bystanders as they look during the shot: a speaker's scripted gesture is down while others talk."""
    from app.modules.video_rendering.acting import GESTURES, lowers_gesture

    if not speech:
        return actors
    seen = []
    for actor in actors:
        down = (actor.character_id not in keep and actor.pose in GESTURES
                and all(lowers_gesture(actor.character_id, t, speech) for t in (t0 + 0.02, (t0 + t1) / 2, max(t0, t1 - 0.02))))
        seen.append(actor.model_copy(update={"pose": "idle"}) if down else actor)
    return seen


def clean_edges(cam: Cam, keep: set[str], actors: list[ActorBeat], pct: float, out_w: int, out_h: int,
                tighten: float = TIGHTEN_MAX) -> Cam:
    """Never leave a character partly in the frame: each bystander, arms included, is fully in or fully out,
    and the shot's own subjects are fully in. A sliver at the edge reads as a mistake.

    Searches the camera positions that line the view up with someone's edge: first at the shot's own zoom,
    then a little closer (up to `tighten`), then wider step by step; the nearest clean position wins."""

    centre = {a.character_id: _actor_at(a, pct)[0] for a in actors}
    body = {a.character_id: _reach(a, out_w, out_h, arms=False) for a in actors}
    reach = {a.character_id: _reach(a, out_w, out_h, arms=True) for a in actors}

    def span(cid: str, table: dict) -> tuple[float, float]:
        left, right = table[cid]
        return centre[cid] - left, centre[cid] + right

    subjects = [span(k, body) for k in keep if k in centre]
    others = [span(c, reach) for c in centre if c not in keep]

    def ok(cx: float, half: float) -> bool:
        lo_v, hi_v = cx - half - 1e-6, cx + half + 1e-6
        if any(lo < lo_v or hi > hi_v for lo, hi in subjects):
            return False
        for lo, hi in others:
            fully_out = hi <= lo_v + 2e-6 or lo >= hi_v - 2e-6
            fully_in = lo >= lo_v and hi <= hi_v
            if not (fully_out or fully_in):
                return False
        return True

    def fit(cx: float, half: float) -> float:
        return _clamp(cx, half, 1 - half) if half < 0.5 else 0.5

    zooms = [cam.zoom] + [cam.zoom * f for f in (1.05, 1.1, 1.15, 1.2, 1.25, 1.3, 1.35) if f < tighten] \
        + [cam.zoom * tighten] + [cam.zoom / f for f in (1.1, 1.2, 1.35, 1.5, 1.75, 2.0, 2.5, 3.0)] + [MIN_ZOOM]
    edges = [e for lo, hi in subjects + others for e in (lo, hi)]
    for zoom in zooms:
        if not MIN_ZOOM - 1e-9 <= zoom <= MAX_ZOOM:
            continue
        half = VIEW_FACTOR / STAGE_FACTOR / zoom / 2
        candidates = {fit(cam.x, half)} | {fit(e + d, half) for e in edges for d in (half, -half)}
        clean = [c for c in candidates if ok(c, half)]
        if clean:
            best = min(clean, key=lambda c: abs(c - cam.x))
            return Cam(best, cam.y, zoom)
    return Cam(fit(cam.x, VIEW_FACTOR / STAGE_FACTOR / cam.zoom / 2), cam.y, cam.zoom)


HEAD_UNITS = 1.7  # head top (hair, bun or antenna included) above the actor's y, in character units
CAPTION_CLEAR = 0.3  # with captions at the top, heads start at least this far down the frame


def below_captions(cam: Cam, subjects: list[ActorBeat], pct: float, out_w: int, out_h: int) -> Cam:
    """Raise the view so the subjects' heads sit under a caption line at the top of the frame.

    Only tight shots need it; the feet may then leave the bottom of the frame, which a close shot allows."""

    if not subjects:
        return cam
    stage_w, stage_h = out_w * STAGE_FACTOR, out_h * STAGE_FACTOR
    head = min(_actor_at(a, pct)[1] - HEAD_UNITS * min(stage_w, stage_h) * UNIT * a.scale / stage_h for a in subjects)
    view_h = min(1.0, VIEW_FACTOR / STAGE_FACTOR / cam.zoom)
    highest = head + (0.5 - CAPTION_CLEAR) * view_h  # the lowest centre that keeps the head clear
    return cam if cam.y <= highest else Cam(cam.x, highest, cam.zoom)


def _clear_captions(shots: list[Shot], actors: list[ActorBeat], frames: int, out_w: int, out_h: int) -> list[Shot]:
    by_id = {actor.character_id: actor for actor in actors}
    out = []
    for shot in shots:
        mid = ((shot.start + shot.end) / 2) / max(1, frames - 1)
        subjects = [by_id[shot.subject]] if shot.subject in by_id else list(actors)
        out.append(Shot(shot.start, shot.end, shot.kind, below_captions(shot.begin, subjects, mid, out_w, out_h),
                        below_captions(shot.finish, subjects, mid, out_w, out_h), shot.subject))
    return out


def has_moving_vehicle(scene: Scene) -> bool:
    return any(p.kind in VEHICLE_KINDS and p.action in MOVING_VEHICLE_ACTIONS for p in scene.props)


def plan_shots(scene: Scene, actors: list[ActorBeat], frames: int, fps: int, out_w: int, out_h: int, *,
               captions_top: bool = False, **kwargs) -> list[Shot]:
    """Shots covering frames [0, frames) exactly (see _plan_shots). captions_top: word captions sit at the top
    of the frame, so each shot keeps its subjects' heads below them."""

    shots = _plan_shots(scene, actors, frames, fps, out_w, out_h, **kwargs)
    return _clear_captions(shots, actors, frames, out_w, out_h) if captions_top else shots


def _plan_shots(
    scene: Scene,
    actors: list[ActorBeat],
    frames: int,
    fps: int,
    out_w: int,
    out_h: int,
    *,
    establishing: tuple[Cam, Cam],
    target_s: float = 2.6,
    mode: str = "dynamic",
    opening: bool = False,
    speech: list[dict] | None = None,
) -> list[Shot]:
    """Shots covering frames [0, frames) exactly, in order, without gaps.

    opening: this is the episode's first scene. Viewers decide to swipe away in the first seconds,
    so it opens close on whoever speaks first (with a quick push-in) instead of a wide stage."""

    single = [Shot(0, frames, "establishing", establishing[0], establishing[1])]
    hook = opening and mode == "dynamic" and bool(actors) and not has_moving_vehicle(scene)
    by_id = {actor.character_id: actor for actor in actors}
    talkers = [actor for actor in actors if actor.talking] or actors

    # Foreground-staged templates already draw people large: a close-up on top of that crops heads and feet
    # (tall rigs like the owl worst), so they are framed with medium shots and two-shots instead.
    large = any(actor.scale >= LARGE_ACTOR_SCALE for actor in actors)
    near = "medium" if large else "close"

    def opening_shot(start: int, end: int, speaker: str | None) -> Shot:
        subject = by_id.get(speaker or "") or talkers[0]
        mid = ((start + end) / 2) / max(1, frames - 1)
        cam = _frame_on(subject, mid, near, out_w, out_h)
        return Shot(start, end, near, Cam(cam.x, cam.y, max(MIN_ZOOM, cam.zoom * 0.9)), cam, subject.character_id)

    # Unless the script asked for a wide shot, a scene opens on its people with a slow push-in. The scene's own
    # camera pans across the whole stage, which in a tall frame leaves people small at the bottom.
    group_opening = mode == "dynamic" and bool(actors) and getattr(scene, "camera_angle", "") != "wide" \
        and not has_moving_vehicle(scene)

    def group_shot(start: int, end: int) -> Shot:
        mid = ((start + end) / 2) / max(1, frames - 1)
        keep = {actor.character_id for actor in actors}
        cam = _group_shot(actors, mid, out_w, out_h)
        begin = clean_edges(Cam(cam.x, cam.y, cam.zoom * 0.96), keep, actors, mid, out_w, out_h)
        finish = clean_edges(Cam(cam.x, cam.y, cam.zoom * 1.04), keep, actors, mid, out_w, out_h)
        return Shot(start, end, "establishing", begin, finish)

    if group_opening:
        single = [group_shot(0, frames)]
    if mode != "dynamic" or not actors or frames < round(1.5 * target_s * fps) or has_moving_vehicle(scene):
        if not hook:
            return single
        cut = round(target_s * fps)
        if frames - cut < fps:
            return [opening_shot(0, frames, None)]
        return [opening_shot(0, cut, None), group_shot(cut, frames) if group_opening
                else Shot(cut, frames, "establishing", establishing[0], establishing[1])]
    segments = _segments(scene, frames, fps, target_s, speech)
    if len(segments) < 2:
        if not hook:
            return single
        segments = [(0, round(target_s * fps), segments[0][2] if segments else None),
                    (round(target_s * fps), frames, None)]
    if large:
        cycle = ("medium", "two_shot", "reaction", "two_shot") if len(actors) >= 2 else ("medium", "wide")
    else:
        cycle = ("medium", "close", "reaction", "two_shot") if len(actors) >= 2 else ("medium", "close", "wide")
    shots: list[Shot] = []
    for index, (start, end, speaker) in enumerate(segments):
        if index == 0 and hook:
            shots.append(opening_shot(start, end, speaker))
            continue
        if index == 0 and group_opening:
            shots.append(group_shot(start, end))
            continue
        if index == 0:
            span = max(1, frames - 1)
            begin, finish = establishing
            # The establishing camera keeps its own move, compressed into this first shot.
            p0, p1 = start / span, end / span
            lerp = lambda a, b, t: a + (b - a) * _ease(t)  # noqa: E731
            shots.append(Shot(start, end, "establishing",
                              Cam(lerp(begin.x, finish.x, p0), lerp(begin.y, finish.y, p0), lerp(begin.zoom, finish.zoom, p0)),
                              Cam(lerp(begin.x, finish.x, p1), lerp(begin.y, finish.y, p1), lerp(begin.zoom, finish.zoom, p1))))
            continue
        kind = cycle[(index - 1) % len(cycle)]
        subject = by_id.get(speaker or "") or talkers[(index - 1) % len(talkers)]
        mid = ((start + end) / 2) / max(1, frames - 1)
        if kind == "reaction":
            others = [actor for actor in actors if actor.character_id != subject.character_id]
            subject = others[(index - 1) % len(others)] if others else subject
            cam = _frame_on(subject, mid, near, out_w, out_h)
        elif kind == "two_shot":
            # The partner is whoever the subject is talking to, else the nearest person: the far side of a crowd
            # would make the shot as wide as the room.
            others = [actor for actor in actors if actor.character_id != subject.character_id]
            sx = _actor_at(subject, mid)[0]
            other = next((actor for actor in others if actor.character_id == subject.interact_with), None) \
                or min(others, key=lambda actor: abs(_actor_at(actor, mid)[0] - sx), default=subject)
            cam = _two_shot(subject, other, mid, out_w, out_h)
        elif kind == "wide":
            cam = Cam(0.5, establishing[0].y, MIN_ZOOM)
        else:
            cam = _frame_on(subject, mid, kind, out_w, out_h)
        # A slow push-in so no shot is a frozen frame; drift toward where the subject is heading.
        drift = 0.012 if subject.facing == "right" else -0.012
        finish = Cam(cam.x + drift, cam.y, min(MAX_ZOOM, cam.zoom * 1.05))
        if kind != "wide":
            keep = {subject.character_id}
            if kind == "two_shot":
                keep.add(other.character_id)
            framed = _as_seen(actors, keep, speech, start / fps, end / fps)
            framing = near if kind == "reaction" else kind
            tighten = MEDIUM_TIGHTEN_MAX if framing == "medium" else TIGHTEN_MAX
            cam = clean_edges(cam, keep, framed, mid, out_w, out_h, tighten)
            finish = clean_edges(Cam(cam.x + drift, cam.y, cam.zoom * 1.05), keep, framed, mid, out_w, out_h, tighten)
        shots.append(Shot(start, end, kind, cam, finish, subject.character_id))
    return shots


def camera_at(shots: list[Shot], frame: int) -> tuple[Shot, Cam, bool]:
    """The camera for a frame, its shot, and whether this frame starts a new shot (a cut)."""

    for shot in shots:
        if shot.start <= frame < shot.end:
            local = (frame - shot.start) / max(1, shot.end - shot.start - 1)
            e = _ease(local)
            cam = Cam(
                shot.begin.x + (shot.finish.x - shot.begin.x) * e,
                shot.begin.y + (shot.finish.y - shot.begin.y) * e,
                shot.begin.zoom + (shot.finish.zoom - shot.begin.zoom) * e,
            )
            return shot, cam, frame == shot.start and shot.start > 0
    last = shots[-1]
    return last, last.finish, False


def supersample_for(zoom: float, limit: float = 2.75) -> float:
    """Stage resolution multiplier for a camera zoom, so a close-up is drawn, not upscaled.

    Quantised to quarter steps so each scene needs only a few stage sizes."""

    if zoom <= 1.35:
        return 1.0
    return min(limit, math.ceil((zoom / 1.45) * 4) / 4)
