"""Acting: what each character does on each frame, line by line.

The script gives every character one pose and one expression for the whole scene. But every spoken
line carries an emotion, and a scene plays better when the speaker acts that line (an angry line
points, an excited one celebrates, a whine droops) and the others react once it lands (a shout leaves
them shocked, a deadpan punchline leaves them confused). Poses the scene needs for its own sake
(sitting, walking, carrying, handing over) are never replaced.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.modules.voice_generation.direction import normalize_emotion

# Poses an actor may leave to act a line; anything else (sit, walk, carry, hand_over...) is staging.
FREE_POSES = {"idle", "talk", "point", "think", "wave", "celebrate", "examine"}

# emotion -> (expression, pose) while the character says the line. pose None keeps the scene's pose.
SPEAKER_ACTING: dict[str, tuple[str, str | None]] = {
    "angry": ("angry", "point"),
    "frustrated": ("angry", "talk"),
    "shouting": ("angry", "point"),
    "sarcastic": ("skeptical", "talk"),
    "skeptical": ("skeptical", "think"),
    "deadpan": ("neutral", "idle"),  # the joke is that nothing moves
    "serious": ("determined", "talk"),
    "determined": ("determined", "point"),
    "smug": ("proud", "talk"),
    "proud": ("proud", "talk"),
    "excited": ("excited", "celebrate"),
    "joyful": ("happy", "wave"),
    "happy": ("happy", "talk"),
    "cheerful": ("happy", "talk"),
    "laughing": ("laughing", "talk"),
    "surprised": ("shocked", "idle"),
    "shocked": ("shocked", "idle"),
    "scared": ("shocked", "idle"),
    "terrified": ("shocked", "idle"),
    "panicked": ("shocked", "wave"),
    "nervous": ("confused", "think"),
    "whining": ("sad", "think"),
    "sad": ("sad", "idle"),
    "disappointed": ("sad", "idle"),
    "confused": ("confused", "think"),
    "curious": ("confused", "examine"),
    "friendly": ("happy", "talk"),
    "calm": ("neutral", "talk"),
}

# What a line's emotion leaves on the listeners' faces, from just after it ends.
LISTENER_REACTION: dict[str, str] = {
    "angry": "shocked", "shouting": "shocked", "frustrated": "confused",
    "deadpan": "confused", "sarcastic": "skeptical", "smug": "skeptical",
    "excited": "confused", "panicked": "shocked", "shocked": "shocked", "surprised": "shocked",
    "whining": "skeptical", "laughing": "happy", "joyful": "happy",
}
# Gestures the script holds for a whole scene. A speaker keeps one up through their own pauses; once someone else
# starts talking the arm comes down, or a pointing finger stays frozen through everyone else's lines.
GESTURES = {"point", "talk"}
REACT_DELAY_S = 0.12  # a beat after the line, as in a real "take"
REACT_HOLD_S = 1.1  # held through the next line's opening, then the scene's own expression returns


@dataclass(frozen=True)
class Acting:
    pose: str
    expression: str


def _line_at(segments: list[dict], t: float) -> dict | None:
    for seg in segments:
        if float(seg.get("start", 0)) <= t < float(seg.get("end", 0)):
            return seg
    return None


def act(character_id: str, pose: str, expression: str, t: float, segments: list[dict] | None) -> Acting:
    """The pose and expression of one character at time t (seconds into the scene)."""

    if not segments:
        return Acting(pose, expression)
    line = _line_at(segments, t)
    if line is not None and line.get("speaker") == character_id:
        emotion = normalize_emotion(str(line.get("emotion") or ""))
        acted_expression, acted_pose = SPEAKER_ACTING.get(emotion, (expression, None))
        new_pose = acted_pose if acted_pose and pose in FREE_POSES else pose
        if new_pose == "idle" and pose == "talk":
            new_pose = "talk"  # a quiet line is still said with the hands
        return Acting(new_pose, acted_expression)
    if pose in GESTURES and lowers_gesture(character_id, t, segments):
        pose = "idle"
    # Listening: react to the most recent line someone else said, once it has landed.
    for seg in sorted(segments, key=lambda s: float(s.get("end", 0)), reverse=True):
        end = float(seg.get("end", 0))
        if end > t or seg.get("speaker") in (character_id, "narrator", None, ""):
            continue
        if end + REACT_DELAY_S <= t <= end + REACT_DELAY_S + REACT_HOLD_S:
            reaction = LISTENER_REACTION.get(normalize_emotion(str(seg.get("emotion") or "")))
            if reaction:
                return Acting(pose, reaction)
        break
    return Acting(pose, expression)


def lowers_gesture(character_id: str, t: float, segments: list[dict]) -> bool:
    """A speaking character's scripted gesture is down at t: someone else has the floor (or no one has yet)."""
    if not any(seg.get("speaker") == character_id for seg in segments):
        return False  # a silent character's pose is the scene's action
    started = [seg for seg in segments if float(seg.get("start", 0)) <= t]
    if not started:
        return True
    return max(started, key=lambda seg: float(seg.get("start", 0))).get("speaker") != character_id
