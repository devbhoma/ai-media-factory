"""Voice casting: give the narrator and every speaking character a distinct, fitting voice.

Works from whatever the script says about a character (explicit voice profile, rig, name,
role, appearance) and never depends on a particular story or category.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.modules.voice_generation.direction import PITCH_LIMIT
from app.schemas.script import CharacterSpec

NARRATOR = "narrator"

# What makes a character's voice more than a voice (ffmpeg filters, applied to each finished line).
VOICE_EFFECTS = {
    "giant": "aecho=0.8:0.6:45:0.22,bass=g=5",
    "deep": "bass=g=6",
    "squeaky": "asetrate=48000*1.24,aresample=48000,atempo=0.86",
    "villain": "aecho=0.8:0.7:28|64:0.35|0.2",
    "ghost": "aecho=0.8:0.6:90:0.3,highpass=f=180",
}

# Pools per provider -> language -> (gender, age). Order matters: earlier entries are preferred.
# Azure and Edge share Microsoft neural voice names. Voices that lack a speaking style ignore it.
_MS_POOLS: dict[str, dict[tuple[str, str], list[str]]] = {
    "en": {
        ("female", "adult"): ["en-US-JennyNeural", "en-US-AriaNeural", "en-US-SaraNeural", "en-IN-NeerjaNeural", "en-US-JaneNeural"],
        ("male", "adult"): ["en-US-GuyNeural", "en-US-DavisNeural", "en-US-TonyNeural", "en-IN-PrabhatNeural", "en-US-JasonNeural"],
        ("female", "child"): ["en-US-AnaNeural"],
        ("male", "child"): ["en-US-AnaNeural"],
        ("female", "elder"): ["en-US-NancyNeural", "en-US-JaneNeural"],
        ("male", "elder"): ["en-US-DavisNeural", "en-US-GuyNeural"],
    },
    "hi": {
        ("female", "adult"): ["hi-IN-SwaraNeural"],
        ("male", "adult"): ["hi-IN-MadhurNeural"],
        ("female", "child"): ["hi-IN-SwaraNeural"],
        ("male", "child"): ["hi-IN-SwaraNeural"],
        ("female", "elder"): ["hi-IN-SwaraNeural"],
        ("male", "elder"): ["hi-IN-MadhurNeural"],
    },
}
_KOKORO_POOLS: dict[str, dict[tuple[str, str], list[str]]] = {
    "en": {
        ("female", "adult"): ["af_heart", "af_bella", "af_nicole", "bf_emma", "af_sarah", "bf_isabella"],
        ("male", "adult"): ["am_michael", "am_adam", "bm_george", "am_eric", "bm_lewis", "am_liam"],
        ("female", "child"): ["af_sky", "af_nova"],
        ("male", "child"): ["am_puck", "af_sky"],
        ("female", "elder"): ["bf_alice", "af_sarah"],
        ("male", "elder"): ["bm_daniel", "am_onyx", "bm_fable"],
    },
    "hi": {
        ("female", "adult"): ["hf_alpha", "hf_beta"],
        ("male", "adult"): ["hm_omega", "hm_psi"],
        ("female", "child"): ["hf_beta", "hf_alpha"],
        ("male", "child"): ["hm_psi", "hf_beta"],
        ("female", "elder"): ["hf_beta", "hf_alpha"],
        ("male", "elder"): ["hm_omega", "hm_psi"],
    },
}
_KOKORO_NARRATOR = {"en": "af_heart", "hi": "hf_alpha"}

# Pitch nudges so a shared voice still sounds like a different person (child, elder, creature).
_AGE_PITCH = {"child": 14, "young": 4, "adult": 0, "elder": -6}
# Children also talk a little faster.
_AGE_RATE = {"child": 6}
_RIG_PITCH = {"robot": -4, "alien": 6, "bear": -10, "elephant": -10, "lion": -8, "tiger": -8, "rabbit": 10,
              "bird": 12, "owl": -2, "frog": 6, "monkey": 8, "cat": 8, "dog": 2, "fox": 4, "deer": 4}

_FEMALE = re.compile(r"\b(she|her|girl|woman|women|lady|mother|mom|mum|queen|princess|sister|aunt|grandma|grandmother|daughter|wife|female|maa|didi|beti)\b")
_MALE = re.compile(r"\b(he|his|him|boy|man|men|gentleman|father|dad|king|prince|brother|uncle|grandpa|grandfather|son|husband|male|papa|bhaiya|beta)\b")
_CHILD = re.compile(r"\b(child|kid|little|baby|toddler|boy|girl|young (?:boy|girl)|schoolkid|student|cub|chick|puppy|kitten)\b")
_ELDER = re.compile(r"\b(old|elder|elderly|grandma|grandpa|grandmother|grandfather|wise|ancient|aged|dadi|nani|dada|nana)\b")
_FEMALE_NAME_ENDINGS = ("a", "i", "ee", "ya")


@dataclass(frozen=True)
class CastVoice:
    speaker: str
    voice_name: str
    pitch_pct: int = 0
    style: str = ""
    rate_pct: int = 0
    effect: str = ""


def _profile_text(spec: CharacterSpec) -> str:
    return f"{spec.name} {spec.role} {spec.personality} {spec.appearance_prompt}".lower()


def infer_gender(spec: CharacterSpec) -> str:
    if spec.voice and spec.voice.gender:
        return spec.voice.gender
    text = _profile_text(spec)
    female, male = len(_FEMALE.findall(text)), len(_MALE.findall(text))
    if female != male:
        return "female" if female > male else "male"
    return ""


def infer_age(spec: CharacterSpec) -> str:
    if spec.voice and spec.voice.age:
        return spec.voice.age
    if spec.rig_type == "child":
        return "child"
    if spec.rig_type == "elder":
        return "elder"
    text = _profile_text(spec)
    if _ELDER.search(text):
        return "elder"
    if _CHILD.search(text):
        return "child"
    return "adult"


def _pools(provider: str, language: str) -> dict[tuple[str, str], list[str]] | None:
    lang = "hi" if language.lower().startswith("hi") else "en"
    if provider == "kokoro":
        return _KOKORO_POOLS[lang]
    if provider in {"azure", "edge", "hindi"}:
        return _MS_POOLS[lang]
    return None  # espeak / piper: a single voice, only pitch can vary


def borrow_kokoro(provider: str, language: str) -> bool:
    """Hindi on Edge: characters may also use Kokoro's Hindi voices when Kokoro is installed."""
    if provider != "hindi" or not language.lower().startswith("hi"):
        return False
    from app.modules.voice_generation.service import kokoro_available

    return kokoro_available()


def _speaks_hindi_online(voice_id: str) -> bool:
    """Microsoft voices that can read Devanagari: Hindi's own, the multilingual ones, and Marathi and Nepali."""
    return voice_id.startswith(("hi-IN-", "mr-IN-", "ne-NP-")) or voice_id.endswith("MultilingualNeural")


def voice_provider_for(voice_id: str, provider: str) -> str:
    """The provider that renders this voice: a borrowed Kokoro voice is rendered by Kokoro."""
    if provider != "kokoro" and voice_id and _fits_provider(voice_id, "kokoro"):
        return "kokoro"
    if provider == "kokoro" and _speaks_hindi_online(voice_id) and _fits_provider(voice_id, "hindi"):
        return "hindi"
    return provider


def _usable(voice_id: str, provider: str, language: str) -> bool:
    if _fits_provider(voice_id, provider):
        return True
    if provider == "kokoro":
        return _speaks_hindi_online(voice_id) and language.lower().startswith("hi")
    return _fits_provider(voice_id, "kokoro") and borrow_kokoro(provider, language)


def _fits_provider(voice_id: str, provider: str) -> bool:
    if provider == "kokoro":
        return bool(re.fullmatch(r"[a-z]{2}_[a-z]+", voice_id))
    if provider in {"azure", "edge", "hindi"}:
        return voice_id.endswith("Neural")
    return False


def lock_key(provider: str, language: str) -> str:
    return f"{provider}:{'hi' if language.lower().startswith('hi') else 'en'}"


def voice_lock(spec: CharacterSpec, provider: str, language: str) -> dict | None:
    """The cast member's locked voice for this provider and language, when it is usable there."""

    lock = (spec.voice_locks or {}).get(lock_key(provider, language))
    if not isinstance(lock, dict) or not lock.get("voice"):
        return None
    return lock if _usable(str(lock["voice"]), provider, language) else None


def new_voice_locks(characters: list[CharacterSpec], cast: dict[str, CastVoice], *, provider: str,
                    language: str) -> dict[str, dict]:
    """{cast_id: lock} for cast members who spoke without a lock for this provider: what to save."""

    out: dict[str, dict] = {}
    for spec in characters:
        voice = cast.get(spec.id)
        if not spec.cast_id or voice is None or voice.speaker == NARRATOR or voice_lock(spec, provider, language):
            continue
        if not _usable(voice.voice_name, provider, language):
            continue
        out[spec.cast_id] = {"voice": voice.voice_name, "pitch": voice.pitch_pct, "style": voice.style, "rate": voice.rate_pct}
    return out


def narrator_voice(provider: str, language: str, settings) -> str:
    hindi = language.lower().startswith("hi")
    if provider == "kokoro":
        return _KOKORO_NARRATOR["hi" if hindi else "en"]
    if provider == "azure":
        return settings.azure_speech_hi_voice if hindi else settings.azure_speech_en_voice
    if provider in {"edge", "hindi"}:
        return settings.hindi_voice if hindi else settings.azure_speech_en_voice
    return ""


def cast_voices(
    characters: list[CharacterSpec], speakers: set[str], *, provider: str, language: str, settings
) -> dict[str, CastVoice]:
    """Assign a voice per speaking character. Characters avoid the narrator's voice and each other's when the pool allows."""
    narrator = narrator_voice(provider, language, settings)
    cast: dict[str, CastVoice] = {NARRATOR: CastVoice(NARRATOR, narrator)}
    pools = _pools(provider, language)
    if pools and borrow_kokoro(provider, language):
        # Edge has one Hindi voice per gender: more characters borrow Kokoro's native Hindi voices
        # (rendered by Kokoro, see voice_provider_for) instead of all sharing one timbre.
        kokoro = _KOKORO_POOLS["hi"]
        pools = {key: voices + [v for v in kokoro.get(key, []) if v not in voices] for key, voices in pools.items()}
    elif pools and provider == "kokoro" and language.lower().startswith("hi"):
        # Kokoro has two Hindi voices per gender: a third character borrows Edge's native Hindi voice.
        edge = _MS_POOLS["hi"]
        pools = {key: voices + [v for v in edge.get(key, []) if v not in voices] for key, voices in pools.items()}
    used: dict[str, int] = {narrator: 1} if narrator else {}
    # Cast members with a locked voice for this provider keep it in every episode; they are cast first so
    # nobody else in the video is given that voice.
    for spec in characters:
        lock = voice_lock(spec, provider, language)
        if spec.id in speakers and lock:
            rate = int(lock["rate"]) if lock.get("rate") is not None else _AGE_RATE.get(infer_age(spec), 0)
            cast[spec.id] = CastVoice(spec.id, lock["voice"], int(lock.get("pitch") or 0), str(lock.get("style") or ""), rate,
                                      str(lock.get("effect") or ""))
            used[lock["voice"]] = used.get(lock["voice"], 0) + 1
    alternate = ["female", "male"]
    for index, spec in enumerate(characters):
        if spec.id not in speakers or spec.id in cast:
            continue
        gender = infer_gender(spec)
        if gender not in {"female", "male"}:
            gender = alternate[index % 2]
        age = infer_age(spec)
        pitch = _AGE_PITCH.get(age, 0) + _RIG_PITCH.get(spec.rig_type, 0)
        if spec.voice and spec.voice.pitch:
            pitch = int(spec.voice.pitch.rstrip("%"))
        pitch = max(-PITCH_LIMIT, min(PITCH_LIMIT, pitch))
        style = spec.voice.style if spec.voice else ""
        explicit = spec.voice.voice_id if spec.voice else ""
        if explicit and _usable(explicit, provider, language):
            name = explicit
        elif pools:
            pool = pools.get((gender, "adult" if age == "young" else age)) or pools[(gender, "adult")]
            # Least-used voice first, so distinct characters get distinct voices while any remain.
            name = min(pool, key=lambda v: (used.get(v, 0), pool.index(v)))
        else:
            name = narrator
        if used.get(name, 0) and not (spec.voice and spec.voice.pitch):
            # Same timbre as someone else: shift pitch so the two remain distinguishable.
            pitch = max(-PITCH_LIMIT, min(PITCH_LIMIT, pitch + (6 if used[name] % 2 else -6)))
        used[name] = used.get(name, 0) + 1
        cast[spec.id] = CastVoice(spec.id, name, pitch, style, _AGE_RATE.get(age, 0))
    return cast


# Narrators a video can get, by language: (provider, voice). Hindi: native voices only. Measured 15 Dec 2026
# with Whisper on one Hindi sentence: Edge Swara/Madhur and the four Kokoro voices 1.00; Edge's multilingual
# voices 0.90-0.97 with a foreign accent ("पेड़" -> "पेर"), so they are not narrators.
NARRATOR_POOL = {
    "hi": [("hindi", "hi-IN-SwaraNeural"), ("hindi", "hi-IN-MadhurNeural"), ("kokoro", "hf_alpha"),
           ("kokoro", "hm_omega"), ("kokoro", "hf_beta"), ("kokoro", "hm_psi")],
    "en": [("edge", "en-US-AvaMultilingualNeural"), ("edge", "en-US-BrianMultilingualNeural"),
           ("edge", "en-IN-NeerjaNeural"), ("edge", "en-IN-PrabhatNeural"), ("edge", "en-US-EmmaMultilingualNeural"),
           ("kokoro", "af_heart"), ("kokoro", "am_michael")],
}
ROTATING_PROVIDERS = {"auto", "hindi", "edge", "kokoro"}


def episode_narrator(provider: str, language: str, seed: str, recent: list[str], *, kokoro_ok: bool,
                     avoid: int = 2) -> tuple[str, str | None]:
    """(provider, voice) narrating this video: rotates through the pool, skipping the last `avoid` videos' narrators.

    A paid or single-voice choice (azure, piper, espeak) is kept as it is."""

    import zlib

    if provider not in ROTATING_PROVIDERS:
        return provider, None
    lang = "hi" if language.lower().startswith("hi") else "en"
    pool = [(p, v) for p, v in NARRATOR_POOL[lang] if p != "kokoro" or kokoro_ok]
    if provider == "kokoro" and kokoro_ok:
        pool = [(p, v) for p, v in pool if p == "kokoro"] or pool
    fresh = [item for item in pool if item[1] not in set(recent[:avoid])] or pool
    return fresh[zlib.crc32(seed.encode()) % len(fresh)]
