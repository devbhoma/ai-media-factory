"""Mood-tagged music and sound-effect library on disk.

Layout (all optional; anything missing falls back to the classic single bed / synthesized cues):

    storage/music/<mood>/*.mp3|wav|m4a|ogg     e.g. music/upbeat/, music/mysterious/, music/epic/
    storage/music/bed.mp3                      classic default bed
    storage/sfx/<cue>/*.wav|mp3                several variants per cue, e.g. sfx/whoosh/
    storage/sfx/<cue>.wav                      classic single file per cue

Choices are deterministic per episode, so a re-render keeps the same music.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

AUDIO_EXTENSIONS = (".mp3", ".wav", ".m4a", ".ogg", ".flac")

# Free-text moods from scripts map onto the library's folders. Folder names are the canonical moods.
MOOD_ALIASES: dict[str, tuple[str, ...]] = {
    "upbeat": ("upbeat", "happy", "cheerful", "energetic", "fun", "bright", "positive", "curious", "upbeat_curious"),
    "playful": ("playful", "funny", "comedy", "comic", "quirky", "silly", "whimsical", "cartoon"),
    "calm": ("calm", "relaxed", "gentle", "peaceful", "soft", "warm", "hopeful", "heartwarming", "lofi"),
    "mysterious": ("mysterious", "mystery", "suspense", "tense", "eerie", "dark", "spooky", "curious_dark", "thriller"),
    "epic": ("epic", "heroic", "cinematic", "dramatic", "adventure", "action", "triumphant", "intense", "battle"),
    "sad": ("sad", "emotional", "melancholy", "somber", "touching", "bittersweet"),
}


def _pick(files: list[Path], seed: str) -> Path | None:
    if not files:
        return None
    files = sorted(files)
    index = int(hashlib.sha256(seed.encode("utf-8")).hexdigest(), 16) % len(files)
    return files[index]


def _audio_files(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS]


def canonical_mood(raw: str | None) -> str | None:
    text = (raw or "").strip().lower()
    if not text or text in {"auto", "none"}:
        return None
    words = set(re.split(r"[^a-z]+", text)) | {text}
    for mood, aliases in MOOD_ALIASES.items():
        if words & set(aliases):
            return mood
    return None


def episode_mood(payload) -> str | None:
    """The script-level mood, else the most common scene mood."""
    mood = canonical_mood(getattr(payload, "music_mood", ""))
    if mood:
        return mood
    counts: dict[str, int] = {}
    for scene in getattr(payload, "scenes", []):
        scene_mood = canonical_mood(getattr(scene, "music_mood", ""))
        if scene_mood:
            counts[scene_mood] = counts.get(scene_mood, 0) + 1
    return max(counts, key=counts.get) if counts else None


def pick_music(storage_root: Path, mood: str | None, seed: str, fallback: Path | None) -> tuple[Path | None, str]:
    """Returns (track, how it was chosen)."""
    music_root = storage_root / "music"
    if mood:
        track = _pick(_audio_files(music_root / mood), seed)
        if track:
            return track, f"mood:{mood}"
    if fallback is not None:
        return fallback, "default_bed"
    track = _pick(_audio_files(music_root), seed)
    return (track, "library") if track else (None, "none")


def pick_sfx_variant(storage_root: Path, cue: str, seed: str) -> Path | None:
    return _pick(_audio_files(storage_root / "sfx" / cue), seed)
