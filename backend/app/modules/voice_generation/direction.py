"""Turn a line's emotion, intensity, pace and story position into concrete prosody."""

from __future__ import annotations

import re

from app.modules.voice_generation.service import Prosody

# Highest pitch shift either way, in %: enough for a child's voice, short of a chipmunk.
PITCH_LIMIT = 20

# emotion -> (rate %, pitch %, Azure speaking style). Unknown emotions fall back to neutral delivery.
EMOTION_PROSODY: dict[str, tuple[int, int, str]] = {
    "neutral": (0, 0, ""),
    "happy": (5, 4, "cheerful"),
    "cheerful": (5, 4, "cheerful"),
    "joyful": (6, 5, "cheerful"),
    "laughing": (7, 6, "cheerful"),
    "proud": (2, 3, "cheerful"),
    "excited": (11, 6, "excited"),
    "curious": (3, 3, "friendly"),
    "friendly": (2, 2, "friendly"),
    "hopeful": (0, 2, "hopeful"),
    "surprised": (8, 8, "excited"),
    "shocked": (9, 8, "excited"),
    "scared": (10, 6, "terrified"),
    "afraid": (10, 6, "terrified"),
    "fearful": (10, 6, "terrified"),
    "terrified": (12, 7, "terrified"),
    "nervous": (6, 4, "terrified"),
    "angry": (6, -2, "angry"),
    "frustrated": (4, -1, "angry"),
    "shouting": (6, 4, "shouting"),
    "sad": (-12, -5, "sad"),
    "disappointed": (-8, -4, "sad"),
    "tired": (-12, -4, "sad"),
    "calm": (-6, -2, "calm"),
    "gentle": (-6, 0, "gentle"),
    "whisper": (-8, 0, "whispering"),
    "whispering": (-8, 0, "whispering"),
    "mysterious": (-8, -3, "whispering"),
    "suspense": (-6, -3, ""),
    "serious": (-4, -3, "serious"),
    "determined": (4, -1, "serious"),
    "confused": (-4, 3, ""),
    "skeptical": (-3, 0, "unfriendly"),
    "sarcastic": (-2, 1, "unfriendly"),
    "deadpan": (-8, -4, "serious"),
    "smug": (-4, 2, "cheerful"),
    "panicked": (14, 8, "terrified"),
    "whining": (-4, 6, "sad"),
    "empathetic": (-5, -1, "empathetic"),
}
_ALIASES = {"joy": "joyful", "fear": "scared", "anger": "angry", "sadness": "sad", "surprise": "surprised",
            "tense": "suspense", "dramatic": "suspense", "funny": "laughing", "playful": "happy", "upbeat": "happy",
            "conversational": "friendly", "warm": "friendly", "energetic": "excited", "urgent": "excited",
            "flat": "deadpan", "dry": "deadpan", "unimpressed": "deadpan", "panic": "panicked", "begging": "whining"}
_PACE = {"slow": -10, "normal": 0, "fast": 10}
_BEAT_RATE = {"intro": 3, "inciting": 2, "rising": 3, "climax": 6, "resolution": -4}
_DIRECTION_SPEED = {"slow": -8, "brisk": 6, "fast": 12}


def normalize_emotion(raw: str) -> str:
    key = (raw or "").strip().lower().replace("-", "_")
    key = _ALIASES.get(key, key)
    if key in EMOTION_PROSODY:
        return key
    for word in re.split(r"[^a-z]+", key):
        word = _ALIASES.get(word, word)
        if word in EMOTION_PROSODY:
            return word
    return "neutral"


def line_prosody(
    *,
    emotion: str,
    intensity: float,
    pace: str,
    story_beat: str | None,
    is_narrator: bool,
    base_rate_pct: int,
    pitch_offset_pct: int = 0,
    style_override: str = "",
    extra_rate_pct: int = 0,
) -> Prosody:
    rate, pitch, style = EMOTION_PROSODY[normalize_emotion(emotion)]
    scale = 0.5 + max(0.0, min(1.0, intensity))  # 0.5x .. 1.5x
    rate = rate * scale + _PACE.get(pace, 0) + _BEAT_RATE.get(story_beat or "", 0) + base_rate_pct + extra_rate_pct
    pitch = pitch * scale + pitch_offset_pct
    if is_narrator:
        # Narration stays clear: softer emotion swings than character dialogue.
        pitch *= 0.6
    limit = max(PITCH_LIMIT, abs(pitch_offset_pct))  # a character made deep or squeaky on purpose stays so
    style_degree = round(0.7 + 0.8 * max(0.0, min(1.0, intensity)), 2)
    return Prosody(
        rate_pct=int(round(max(-20, min(30, rate)))),
        pitch_pct=int(round(max(-limit, min(limit, pitch)))),
        style=style_override or style,
        style_degree=style_degree,
    )


def base_rate_pct(direction_speed: str, narration_pace: float) -> int:
    speed = (direction_speed or "").strip().lower()
    if speed in _DIRECTION_SPEED:
        return _DIRECTION_SPEED[speed]
    return int(round((narration_pace - 1.0) * 100))
