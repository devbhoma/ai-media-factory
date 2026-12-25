"""Enhanced voice performance: speaker-attributed lines, per-character voices, emotional delivery.

plan_episode_voice() decides who says what and how; render_beat_voice() records one scene's
lines (cached by content hash) and joins them into the scene's voice track.
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from app.modules.video_rendering.cache import ArtifactCache, stable_hash
from app.modules.video_rendering.probe import probe_duration
from app.modules.voice_generation import service as voice_service
from app.modules.voice_generation.casting import NARRATOR, VOICE_EFFECTS, CastVoice, cast_voices
from app.modules.voice_generation.direction import base_rate_pct, line_prosody
from app.modules.voice_generation.service import Prosody, VoiceError, kokoro_available
from app.schemas.script import ScriptPayload

logger = logging.getLogger(__name__)

VOICE_CACHE_VERSION = "3"  # 2: Kokoro lines honour pitch; 3: lines are trimmed (tighten_line)
SPEAKER_GAP_S = 0.18  # pause when the speaker changes
SAME_SPEAKER_GAP_S = 0.08
# Comic timing: a reply lands after a short beat, a deadpan comeback and a trailing-off line after a longer
# one, and the punchline of the climax after the longest (the "wait for it" pause).
REPLY_GAP_S = 0.3
TRAIL_GAP_S = 0.4
DEADPAN_GAP_S = 0.35
PUNCH_GAP_S = 0.5
_DEADPAN = {"deadpan", "sarcastic", "flat", "dry", "unimpressed", "smug"}
_PUNCH_BEATS = {"climax", "resolution"}


def line_gap(prev: "LinePlan", nxt: "LinePlan", *, story_beat: str | None, punch: bool) -> float:
    """Silence between two lines of one beat."""

    if prev.speaker == nxt.speaker:
        gap = SAME_SPEAKER_GAP_S
    else:
        gap = SPEAKER_GAP_S
        if prev.text.rstrip().endswith(("?", "?")):
            gap = REPLY_GAP_S
    if prev.text.rstrip().endswith(("...", "…")):
        gap = max(gap, TRAIL_GAP_S)
    if (nxt.emotion or "").lower() in _DEADPAN and prev.speaker != nxt.speaker:
        gap = max(gap, DEADPAN_GAP_S)
    if punch and story_beat in _PUNCH_BEATS:
        gap = max(gap, PUNCH_GAP_S)
    return gap


@dataclass(frozen=True)
class LinePlan:
    speaker: str
    text: str
    voice_name: str
    prosody: Prosody
    emotion: str
    effect: str = ""


@dataclass
class BeatVoicePlan:
    index: int
    provider: str
    language: str
    source: str  # "lines" (speaker-attributed) or "narration"
    lines: list[LinePlan] = field(default_factory=list)
    story_beat: str | None = None


@dataclass
class BeatVoiceResult:
    path: Path
    cost: float
    voices: list[str]
    segments: list[dict]  # {"speaker", "text", "voice", "start", "end"} in beat seconds
    cache_hits: int


def _normalize(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text, flags=re.UNICODE).strip().lower()


def resolve_provider(choice: str, language: str, settings) -> str:
    """Pick the concrete provider for the enhanced pipeline from the channel's voice setting."""
    choice = (choice or "auto").lower()
    if choice != "auto":
        return choice
    if settings.azure_speech_key and settings.azure_speech_region:
        return "azure"
    if kokoro_available(settings):
        return "kokoro"
    if language.lower().startswith("hi"):
        return "hindi"
    return "auto"  # classic local chain: Piper, then espeak-ng


def _fallback_provider(provider: str, language: str) -> str | None:
    if provider not in {"azure", "edge", "hindi"}:
        return None  # local providers have nothing better to fall back to
    if kokoro_available():
        return "kokoro"
    return "auto"


def plan_episode_voice(
    payload: ScriptPayload, *, provider: str, language: str, settings, extra_rate_pct: int = 0,
    cast_out: dict | None = None,
) -> list[BeatVoicePlan]:
    beats_lines: list[tuple[str, list]] = []
    speakers: set[str] = set()
    cast_ids = {c.id for c in payload.characters}
    by_name = {" ".join(c.name.lower().split()): c.id for c in payload.characters}
    for scene in payload.scenes:
        # A line whose speaker is the character's name rather than its id is still that character's line.
        lines = [line if line.speaker in cast_ids or line.speaker == NARRATOR
                 else line.model_copy(update={"speaker": by_name.get(" ".join(line.speaker.lower().split()), line.speaker)})
                 for line in scene.lines]
        joined = " ".join(line.text for line in lines)
        # Use the attributed lines only while they still say what the (possibly edited) narration says.
        if lines and _normalize(joined) == _normalize(scene.narration):
            source = "lines"
            for line in lines:
                if line.speaker in cast_ids:
                    speakers.add(line.speaker)
        else:
            source = "narration"
            lines = []
        beats_lines.append((source, lines))

    cast = cast_voices(payload.characters, speakers, provider=provider, language=language, settings=settings)
    if cast_out is not None:
        cast_out.update(cast)
    base_rate = base_rate_pct(payload.voice.speed, settings.narration_pace)
    default_emotion = payload.voice.emotion or ""
    plans: list[BeatVoicePlan] = []
    for index, (scene, (source, lines)) in enumerate(zip(payload.scenes, beats_lines)):
        plan = BeatVoicePlan(index=index, provider=provider, language=language, source=source,
                             story_beat=scene.story_beat)
        if source == "narration":
            narrator = cast[NARRATOR]
            plan.lines.append(LinePlan(
                NARRATOR, scene.narration, narrator.voice_name,
                line_prosody(
                    emotion=default_emotion, intensity=0.5, pace="", story_beat=scene.story_beat,
                    is_narrator=True, base_rate_pct=base_rate, extra_rate_pct=extra_rate_pct,
                ),
                default_emotion,
            ))
        else:
            for line in lines:
                voice: CastVoice = cast.get(line.speaker) or cast[NARRATOR]
                is_narrator = voice.speaker == NARRATOR
                emotion = line.emotion or (default_emotion if is_narrator else "")
                plan.lines.append(LinePlan(
                    voice.speaker, line.text, voice.voice_name,
                    line_prosody(
                        emotion=emotion, intensity=line.intensity, pace=line.pace, story_beat=scene.story_beat,
                        is_narrator=is_narrator, base_rate_pct=base_rate if is_narrator else max(0, base_rate - 3),
                        pitch_offset_pct=voice.pitch_pct, style_override=voice.style,
                        extra_rate_pct=extra_rate_pct + voice.rate_pct,
                    ),
                    emotion, voice.effect,
                ))
        plans.append(plan)
    return plans


def _join_command(ffmpeg: str, clips: list[Path], gaps: list[float], out: Path) -> list[str]:
    command = [ffmpeg, "-y", "-v", "error"]
    filters, labels = [], []
    for i, (clip, gap) in enumerate(zip(clips, gaps)):
        command.extend(["-i", str(clip)])
        pad = f",apad=pad_dur={gap:.3f}" if gap > 0 else ""
        filters.append(f"[{i}:a]aresample=48000,aformat=sample_fmts=s16:channel_layouts=mono{pad}[a{i}]")
        labels.append(f"[a{i}]")
    filters.append(f"{''.join(labels)}concat=n={len(labels)}:v=0:a=1[out]")
    command.extend(["-filter_complex", ";".join(filters), "-map", "[out]", "-c:a", "pcm_s16le", str(out)])
    return command


# Voices pad a line with up to 1.5 s of silence and turn "..." into a 1 s hole. Dialogue sounds slow and the
# timing gaps above stop meaning anything, so every line is trimmed to its speech and long inner pauses capped.
_TIGHTEN = (
    "silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.03,areverse,"
    "silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.12,areverse,"
    "silenceremove=stop_periods=-1:stop_duration=0.45:stop_threshold=-50dB:stop_silence=0.4"
)


def tighten_line(ffmpeg: str, ffprobe: str, clip: Path) -> None:
    """Trim a voiced line in place; keeps the original when trimming fails or would leave almost nothing."""

    trimmed = clip.with_name(clip.stem + ".tight.wav")
    done = subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(clip), "-af", _TIGHTEN, str(trimmed)],
                          capture_output=True, text=True, timeout=60, check=False)
    if done.returncode == 0 and probe_duration(ffprobe, trimmed) >= 0.2:
        trimmed.replace(clip)
    else:
        trimmed.unlink(missing_ok=True)


def add_effect(ffmpeg: str, clip: Path, effect: str) -> None:
    """Puts a character's voice effect on a line in place; the plain voice stays when that fails."""

    changed = clip.with_name(clip.stem + ".effect.wav")
    done = subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(clip), "-af",
                           f"aresample=48000,{VOICE_EFFECTS[effect]},loudnorm=I=-16:TP=-1.5", "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(changed)],
                          capture_output=True, text=True, timeout=60, check=False)
    if done.returncode == 0:
        changed.replace(clip)
    else:
        logger.warning("Voice effect %s failed: %s", effect, done.stderr[-200:])
        changed.unlink(missing_ok=True)


def render_beat_voice(
    plan: BeatVoicePlan, out_path: Path, *, work: Path, cache: ArtifactCache, ffmpeg: str, ffprobe: str
) -> BeatVoiceResult:
    clips: list[Path] = []
    voices: list[str] = []
    durations: list[float] = []
    cost = 0.0
    hits = 0
    for n, line in enumerate(plan.lines):
        clip = work / f"voice-{plan.index}-{n}.wav"
        key = stable_hash("voice", VOICE_CACHE_VERSION, plan.provider, plan.language, line.voice_name, line.text, line.prosody,
                          *([VOICE_EFFECTS[line.effect]] if line.effect in VOICE_EFFECTS else []))
        if cache.fetch("voice", key, ".wav", clip):
            hits += 1
            used = line.voice_name or plan.provider
        else:
            try:
                from app.modules.voice_generation.casting import voice_provider_for

                used, line_cost = voice_service.synthesize(
                    line.text, clip, None, provider=voice_provider_for(line.voice_name, plan.provider),
                    language=plan.language, voice_name=line.voice_name or None, prosody=line.prosody,
                )
            except Exception as exc:
                fallback = _fallback_provider(plan.provider, plan.language)
                if fallback is None:
                    raise
                logger.warning("Voice %s failed for beat %d (%s); falling back to %s", plan.provider, plan.index + 1, exc, fallback)
                used, line_cost = voice_service.synthesize(
                    line.text, clip, None, provider=fallback, language=plan.language, prosody=line.prosody,
                )
                used = f"{used} (fallback)"
                key = None  # never cache a fallback under the planned voice's key
            if str(used).startswith(voice_service.FALLBACK_PREFIX):
                key = None  # the online voice was down inside synthesize: same rule
            cost += line_cost
            if probe_duration(ffprobe, clip) <= 0:
                raise VoiceError(f"Line {n + 1} of beat {plan.index + 1} did not produce playable audio")
            tighten_line(ffmpeg, ffprobe, clip)
            if line.effect in VOICE_EFFECTS:
                add_effect(ffmpeg, clip, line.effect)
            if key:
                cache.store("voice", key, ".wav", clip)
        clips.append(clip)
        voices.append(used)
        durations.append(probe_duration(ffprobe, clip))

    gaps = []
    last = len(plan.lines) - 1
    for n in range(len(plan.lines)):
        if n == last:
            gaps.append(0.0)
        else:
            gaps.append(line_gap(plan.lines[n], plan.lines[n + 1], story_beat=plan.story_beat, punch=n + 1 == last))

    if len(clips) == 1:
        shutil.copyfile(clips[0], out_path)
    else:
        completed = subprocess.run(_join_command(ffmpeg, clips, gaps, out_path), capture_output=True, text=True, timeout=120, check=False)
        if completed.returncode != 0:
            raise VoiceError((completed.stderr or "Could not join the scene's voice lines")[-400:])

    segments, cursor = [], 0.0
    for line, voice, duration, gap in zip(plan.lines, voices, durations, gaps):
        segments.append({"speaker": line.speaker, "text": line.text, "voice": voice, "pitch": line.prosody.pitch_pct,
                         "emotion": line.emotion,
                         "start": round(cursor, 3), "end": round(cursor + duration, 3)})
        cursor += duration + gap
    return BeatVoiceResult(out_path, cost, voices, segments, hits)
