import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.video_types.presets import RenderConfig, SceneEngine, VideoType
from app.modules.video_types.entities import normalize_prop_kind, normalize_theme
from app.modules.video_types.semantics import parse_color_hex, resolve_color_hex
from app.textutil import contains_devanagari

NarrationLanguage = Literal["en", "hi"]
Expression = Literal[
    "neutral",
    "happy",
    "laughing",
    "shocked",
    "angry",
    "skeptical",
    "sad",
    "proud",
    "excited",
    "confused",
    "determined",
]
Pose = Literal[
    "idle",
    "walk",
    "run",
    "sit",
    "climb",
    "jump",
    "hop",
    "wave",
    "point",
    "throw",
    "think",
    "talk",
    "celebrate",
    "fall",
    "carry",
    "work",
    "hug",
    "examine",
    "write",
    "hand_over",
    "kneel",
    "reach",
    "lie_down",
    "fly",
]
RigType = Literal[
    "human",
    "child",
    "elder",
    "doctor",
    "scientist",
    "detective",
    "gamer",
    "stylized_hero",
    "stick_bean",
    "robot",
    "alien",
    "bear",
    "rabbit",
    "bird",
    "owl",
    "lion",
    "tiger",
    "elephant",
    "fox",
    "deer",
    "frog",
    "monkey",
    "cat",
    "dog",
    "crowd",
]
CostumeKind = Literal[
    "casual",
    "doctor_coat",
    "lab_coat",
    "detective_coat",
    "uniform",
    "cape",
    "apron",
    "armor",
    "scarf_outfit",
    "none",
]
HairStyle = Literal["short", "spiky", "bob", "curly", "bun", "cap", "hoodie", "bald", "antenna", "ears"]
AccessoryKind = Literal[
    "none",
    "glasses",
    "stethoscope",
    "backpack",
    "tie",
    "scarf",
    "headphones",
    "hat",
    "cape",
    "badge",
]
EnvironmentTheme = Literal[
    "modern_room",
    "forest",
    "forest_clinic",
    "clinic",
    "hospital",
    "park",
    "garden",
    "river",
    "beach",
    "kitchen",
    "library",
    "market",
    "city_street",
    "classroom",
    "office",
    "space_station",
    "underwater",
    "mountain_valley",
    "desert",
    "village",
    "laboratory",
    "cafe",
    "stage",
    "sky_field",
    "city_night",
    "lab",
    "space",
    "ocean",
    "room",
    "cliff_climb",
    "swamp",
    "race_track",
    "road",
    "stadium",
    "harbor",
    "airport",
    "custom",
]
TimeOfDay = Literal["morning", "day", "sunset", "night"]
WeatherKind = Literal["clear", "clouds", "rain", "snow", "windy", "stars", "bubbles", "sparks"]
CameraAngle = Literal["wide", "medium", "close_up", "low_angle", "over_shoulder", "orbit"]
StoryBeat = Literal["intro", "inciting", "rising", "climax", "resolution"]
SfxCueName = Literal[
    "whoosh", "thud", "pop", "ding", "laugh", "step", "suspense", "success",
    "boing", "slide_whistle", "rimshot", "record_scratch", "sad_trombone", "crickets", "honk",
]
TransitionKind = Literal["cut", "fade", "whip_pan", "zoom_punch"]
PropKind = Literal[
    "stethoscope",
    "prescription",
    "carrot",
    "medicine",
    "bandage",
    "bird_injured",
    "nest",
    "clipboard",
    "desk",
    "chair",
    "apple",
    "food",
    "bag",
    "key",
    "umbrella",
    "plant",
    "lamp",
    "book",
    "phone",
    "cup",
    "ball",
    "box",
    "laptop",
    "lightbulb",
    "heart",
    "exclamation",
    "star",
    "coin",
    "flower",
    "gift",
    "arrow",
    "speech_bubble",
    "label_pin",
    "spark",
    "warning",
    "paper",
    "pencil",
    "bottle",
    "basket",
    # Story entities (vehicles, landmarks, objects, effects): see app/modules/video_types/entities.py
    "car",
    "truck",
    "bus",
    "motorcycle",
    "bicycle",
    "train",
    "airplane",
    "helicopter",
    "boat",
    "rocket",
    "tractor",
    "finish_flag",
    "ramp",
    "house",
    "bridge",
    "tent",
    "ladder",
    "trophy",
    "rock",
    "sword",
    "shield",
    "crown",
    "treasure_chest",
    "map",
    "camera",
    "guitar",
    "kite",
    "balloon",
    "torch",
    "wheel",
    "fire",
    "smoke",
    "explosion",
    "splash",
    "debris",
    "lightning",
    "custom_object",
]
PropAction = Literal[
    "none", "drive", "fly", "jump", "crash", "stuck", "float", "burn", "rise", "burst", "flash", "pulse", "wave", "fall", "spin"
]

_VALID_RIGS = set(RigType.__args__)  # type: ignore[attr-defined]
_VALID_POSES = set(Pose.__args__)  # type: ignore[attr-defined]
_VALID_EXPRESSIONS = set(Expression.__args__)  # type: ignore[attr-defined]
_VALID_THEMES = set(EnvironmentTheme.__args__)  # type: ignore[attr-defined]
_VALID_PROPS = set(PropKind.__args__)  # type: ignore[attr-defined]
_VALID_PROP_ACTIONS = set(PropAction.__args__)  # type: ignore[attr-defined]
_VALID_ACCESSORIES = set(AccessoryKind.__args__)  # type: ignore[attr-defined]
_VALID_COSTUMES = set(CostumeKind.__args__)  # type: ignore[attr-defined]
_VALID_HAIR = set(HairStyle.__args__)  # type: ignore[attr-defined]


def _kind_from_label(kind: Any, label: Any) -> Any:
    """The label is the more specific word: "villain sketch" is a paper, a "trade boat" written as a car is a boat."""

    if not isinstance(label, str) or not label.strip():
        return kind
    from app.modules.video_types.entities import VEHICLE_KINDS

    named = normalize_prop_kind(label, _VALID_PROPS - {"custom_object"})
    if not named or named == kind:
        return kind
    if kind == "custom_object" or kind not in _VALID_PROPS:
        return named
    if kind in VEHICLE_KINDS and named in VEHICLE_KINDS:
        return named
    return kind


class StoryArc(BaseModel):
    model_config = ConfigDict(extra="ignore")

    introduction: str = Field(default="", max_length=400)
    development: str = Field(default="", max_length=500)
    climax: str = Field(default="", max_length=400)
    conclusion: str = Field(default="", max_length=400)


VoiceGender = Literal["female", "male", "neutral", ""]
VoiceAge = Literal["child", "young", "adult", "elder", ""]
LinePace = Literal["slow", "normal", "fast", ""]


class CharacterVoice(BaseModel):
    """How a character sounds. Empty fields are inferred by voice casting."""

    model_config = ConfigDict(extra="ignore")

    gender: VoiceGender = ""
    age: VoiceAge = ""
    voice_id: str = Field(default="", max_length=64)
    pitch: str = Field(default="", max_length=8)
    style: str = Field(default="", max_length=60)

    @model_validator(mode="before")
    @classmethod
    def coerce_voice(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return {}
        out = dict(data)
        gender = str(out.get("gender") or "").strip().lower()
        out["gender"] = {"f": "female", "woman": "female", "girl": "female", "m": "male", "man": "male", "boy": "male"}.get(gender, gender)
        if out["gender"] not in {"female", "male", "neutral", ""}:
            out["gender"] = ""
        age = str(out.get("age") or "").strip().lower()
        out["age"] = {"kid": "child", "teen": "young", "teenager": "young", "old": "elder", "senior": "elder"}.get(age, age)
        if out["age"] not in {"child", "young", "adult", "elder", ""}:
            out["age"] = ""
        pitch = str(out.get("pitch") or "").strip()
        out["pitch"] = pitch if re.fullmatch(r"[+-]\d{1,2}%", pitch) else ""
        for key, limit in (("voice_id", 64), ("style", 60)):
            out[key] = str(out.get(key) or "").strip()[:limit]
        return out


class SpokenLine(BaseModel):
    """One spoken line inside a scene: who says it and how."""

    model_config = ConfigDict(extra="ignore")

    speaker: str = Field(default="narrator", max_length=40)
    text: str = Field(min_length=1, max_length=400)
    emotion: str = Field(default="", max_length=30)
    intensity: float = Field(default=0.5, ge=0.0, le=1.0)
    pace: LinePace = ""

    @model_validator(mode="before")
    @classmethod
    def coerce_line(cls, data: Any) -> Any:
        if isinstance(data, str):
            return {"text": data}
        if not isinstance(data, dict):
            return data
        out = dict(data)
        if not out.get("text"):
            out["text"] = out.get("line") or out.get("dialogue") or out.get("narration") or ""
        out["text"] = str(out["text"]).strip()[:400]
        speaker = str(out.get("speaker") or out.get("character_id") or "narrator").strip()[:40]
        out["speaker"] = speaker or "narrator"
        out["emotion"] = str(out.get("emotion") or "").strip().lower()[:30]
        out["intensity"] = _clamp_float(out.get("intensity", 0.5), 0.0, 1.0, 0.5)
        pace = str(out.get("pace") or "").strip().lower()
        out["pace"] = pace if pace in {"slow", "normal", "fast"} else ""
        return out


class CharacterSpec(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=80)
    role: str = Field(default="protagonist", max_length=60)
    rig_type: RigType = "human"
    costume: CostumeKind = "casual"
    color: str = Field(default="#3B82F6", max_length=32)
    skin_color: str = Field(default="#F2C9A5", max_length=32)
    outfit_color: str = Field(default="", max_length=32)
    accent: str = Field(default="#E65C32", max_length=32)
    hair_style: HairStyle = "short"
    hair_color: str = Field(default="#2B211B", max_length=32)
    accessory: AccessoryKind = "none"
    # Its build in the block world (skin, top, hair, style, extras, scale...: web/world.js Person); empty uses the colours above.
    block: dict = Field(default_factory=dict)
    personality: str = Field(default="", max_length=160)
    appearance_prompt: str = Field(default="", max_length=400)
    voice: CharacterVoice | None = None
    # A cast member from the channel's character bible: its look is fixed and never re-inferred from text.
    locked: bool = False
    # The cast member's id in the character bible, and the voices it always speaks with
    # ({"provider:language": {"voice": ..., "pitch": int, "style": ...}}).
    cast_id: str = Field(default="", max_length=40)
    voice_locks: dict[str, dict] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def coerce_enums(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        if out.get("rig_type") not in _VALID_RIGS:
            out["rig_type"] = "human"
        if out.get("costume") not in _VALID_COSTUMES:
            out["costume"] = "casual"
        if out.get("hair_style") not in _VALID_HAIR:
            out["hair_style"] = "short"
        if out.get("accessory") not in _VALID_ACCESSORIES:
            out["accessory"] = "none"
        # Support accent_color alias if LLM uses it
        if out.get("accent_color") and not parse_color_hex(out.get("accent")):
            out["accent"] = out["accent_color"]
        return out

    @model_validator(mode="after")
    def sync_outfit(self):
        # Convert named colors ("brown", "white", "blue") into crisp #RRGGBB hex
        self.skin_color = resolve_color_hex(self.skin_color, "#F2C9A5")
        raw_outfit = self.outfit_color or self.color
        self.outfit_color = resolve_color_hex(raw_outfit, "#3B82F6")
        self.color = self.outfit_color
        # If LLM accidentally put "Calm Hindi" in accent, replace with a valid contrasting hex color
        self.accent = resolve_color_hex(self.accent, "#0EA5E9" if self.outfit_color == "#F8FAFC" else "#F59E0B")
        self.hair_color = resolve_color_hex(self.hair_color, "#2B211B")
        return self


class StageBackground(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1, max_length=40)
    theme: EnvironmentTheme = "modern_room"
    time_of_day: TimeOfDay = "day"
    weather: WeatherKind = "clouds"
    palette: list[str] = Field(default_factory=list, max_length=6)
    prompt: str = Field(default="", max_length=500)
    description: str = Field(default="", max_length=400)
    elements: list[str] = Field(default_factory=list, max_length=12)
    labels: list[str] = Field(default_factory=list, max_length=8)
    # Block world only: which of its places this is (block_world/director.py PLACES); "" picks from the words.
    place: str = Field(default="", max_length=20)

    @model_validator(mode="before")
    @classmethod
    def coerce_theme(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("theme") not in _VALID_THEMES:
            return {**data, "theme": normalize_theme(data.get("theme"), _VALID_THEMES) or "modern_room"}
        return data


_VALID_SFX_CUES = frozenset({
    "whoosh", "thud", "pop", "ding", "laugh", "step", "suspense", "success",
    "boing", "slide_whistle", "rimshot", "record_scratch", "sad_trombone", "crickets", "honk",
})
_VALID_CAMERA_ANGLES = frozenset({"wide", "medium", "close_up", "low_angle", "over_shoulder", "orbit"})
_VALID_STORY_BEATS = frozenset({"intro", "inciting", "rising", "climax", "resolution"})
_VALID_TRANSITIONS = frozenset({"cut", "fade", "whip_pan", "zoom_punch"})
_VALID_VISUAL_ROLES = frozenset({"image", "graphic", "punch_in"})
_VALID_MOTIONS = frozenset({"zoom_in", "zoom_out", "pan_left", "snap"})


def _clamp_float(value: Any, lo: float, hi: float, default: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, num))


_COMEDY_SFX_WORDS = (
    ("record_scratch", ("scratch", "record stop", "vinyl")),
    ("sad_trombone", ("trombone", "wah wah", "womp", "sad horn", "fail horn")),
    ("slide_whistle", ("slide whistle", "whistle")),
    ("rimshot", ("rimshot", "rim shot", "ba dum", "badum", "drum hit", "punchline")),
    ("crickets", ("cricket", "awkward", "silence")),
    ("boing", ("boing", "spring", "bounce", "bonk")),
    ("honk", ("honk", "horn", "squeak")),
)


def _coerce_sfx_cue(raw: Any) -> str:
    if isinstance(raw, str):
        key = raw.strip().lower().replace(" ", "_").replace("-", "_")
        if key in _VALID_SFX_CUES:
            return key
        key = key.replace("_", " ")
        for cue, words in _COMEDY_SFX_WORDS:  # comedy cues first: "boing" is not a laugh, "scratch" not a whoosh
            if any(w in key for w in words):
                return cue
        if any(w in key for w in ("crash", "boom", "bang", "slam", "hit", "bonk", "fall", "drop", "impact", "thump")):
            return "thud"
        if any(w in key for w in ("swoosh", "whoosh", "wind", "zip", "dash", "slide", "swipe", "fly")):
            return "whoosh"
        if any(w in key for w in ("beep", "bell", "chime", "ring", "ping", "alarm", "alert", "spark")):
            return "ding"
        if any(w in key for w in ("giggle", "chuckle", "haha", "funny", "boing", "squeak", "honk")):
            return "laugh"
        if any(w in key for w in ("walk", "foot", "run", "stomp", "march")):
            return "step"
        if any(w in key for w in ("tense", "dramatic", "gasp", "ominous", "dun", "shock", "glitch", "buzz", "fail", "error")):
            return "suspense"
        if any(w in key for w in ("win", "yay", "cheer", "fanfare", "ta-da", "tada", "level", "victory")):
            return "success"
    return "pop"


class ActorBeat(BaseModel):
    model_config = ConfigDict(extra="ignore")

    character_id: str = Field(min_length=1, max_length=40)
    x: float = Field(default=0.5, ge=0.0, le=1.0)
    y: float = Field(default=0.72, ge=0.05, le=0.95)
    scale: float = Field(default=1.0, ge=0.35, le=2.2)
    facing: Literal["left", "right"] = "right"
    pose: Pose = "idle"
    expression: Expression = "neutral"
    talking: bool = False
    dialogue: str = Field(default="", max_length=240)
    interact_with: str | None = Field(default=None, max_length=40)
    target_x: float | None = Field(default=None, ge=0.0, le=1.0)
    target_y: float | None = Field(default=None, ge=0.05, le=0.95)
    # Walks (or runs) on from the edge at the start of the scene / off at its end; "" stays put.
    entrance: Literal["", "walk", "run"] = ""
    exit: Literal["", "walk", "run"] = ""

    @model_validator(mode="before")
    @classmethod
    def coerce_pose_expr(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        for key in ("entrance", "exit"):
            if out.get(key) not in {None, "", "walk", "run"}:
                out[key] = "walk" if out.get(key) else ""
            elif out.get(key) is None:
                out[key] = ""
        if out.get("pose") not in _VALID_POSES:
            out["pose"] = "talk"
        if out.get("expression") not in _VALID_EXPRESSIONS:
            out["expression"] = "neutral"
        if out.get("facing") not in {"left", "right"}:
            out["facing"] = "right"
        if "x" in out:
            out["x"] = _clamp_float(out["x"], 0.0, 1.0, 0.5)
        if "y" in out:
            out["y"] = _clamp_float(out["y"], 0.05, 0.95, 0.72)
        if "scale" in out:
            out["scale"] = _clamp_float(out["scale"], 0.35, 2.2, 1.0)
        if out.get("target_x") is not None:
            out["target_x"] = _clamp_float(out["target_x"], 0.0, 1.0, 0.5)
        if out.get("target_y") is not None:
            out["target_y"] = _clamp_float(out["target_y"], 0.05, 0.95, 0.72)
        if isinstance(out.get("dialogue"), str):
            out["dialogue"] = out["dialogue"][:240]
        if isinstance(out.get("character_id"), str):
            out["character_id"] = out["character_id"].strip()[:40] or "hero"
        if isinstance(out.get("interact_with"), str):
            out["interact_with"] = out["interact_with"].strip()[:40] or None
        return out


class PropBeat(BaseModel):
    model_config = ConfigDict(extra="ignore")

    kind: PropKind = "book"
    label: str = Field(default="", max_length=48)
    from_x: float = Field(default=0.35, ge=0.0, le=1.0)
    from_y: float = Field(default=0.64, ge=0.0, le=1.0)
    to_x: float = Field(default=0.62, ge=0.0, le=1.0)
    to_y: float = Field(default=0.60, ge=0.0, le=1.0)
    trigger_at_pct: float = Field(default=0.15, ge=0.0, le=0.95)
    # Story-entity fields (all optional; older scripts keep working unchanged)
    entity_id: str | None = Field(default=None, max_length=40)
    action: PropAction = "none"
    color: str = Field(default="", max_length=9)
    scale: float = Field(default=1.0, ge=0.3, le=3.0)
    rider: str | None = Field(default=None, max_length=40)
    attach_to: str | None = Field(default=None, max_length=40)

    @model_validator(mode="before")
    @classmethod
    def coerce_prop(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        out["kind"] = _kind_from_label(out.get("kind"), out.get("label"))
        if out.get("kind") not in _VALID_PROPS:
            raw_kind = out.get("kind")
            mapped = normalize_prop_kind(raw_kind, _VALID_PROPS) or normalize_prop_kind(out.get("label"), _VALID_PROPS)
            if mapped:
                out["kind"] = mapped
            else:
                # Keep an unknown story object visible (labelled) instead of silently turning it into a book.
                out["kind"] = "custom_object"
                if not out.get("label") and isinstance(raw_kind, str):
                    out["label"] = raw_kind.replace("_", " ")
        if out.get("action") not in _VALID_PROP_ACTIONS:
            out["action"] = "none"
        color = parse_color_hex(out.get("color") or "")
        out["color"] = color or ""
        if "scale" in out:
            out["scale"] = _clamp_float(out["scale"], 0.3, 3.0, 1.0)
        for key in ("entity_id", "rider", "attach_to"):
            if isinstance(out.get(key), str):
                out[key] = out[key].strip()[:40] or None
            elif key in out and out[key] is not None:
                out[key] = None
        if isinstance(out.get("label"), str):
            out["label"] = out["label"][:48]
        for key, default in (("from_x", 0.35), ("from_y", 0.64), ("to_x", 0.62), ("to_y", 0.60)):
            if key in out:
                out[key] = _clamp_float(out[key], 0.0, 1.0, default)
        if "trigger_at_pct" in out:
            out["trigger_at_pct"] = _clamp_float(out["trigger_at_pct"], 0.0, 0.95, 0.15)
        return out


class CameraKeyframes(BaseModel):
    model_config = ConfigDict(extra="ignore")

    start_x: float = Field(default=0.5, ge=0.0, le=1.0)
    start_y: float = Field(default=0.5, ge=0.0, le=1.0)
    start_zoom: float = Field(default=1.0, ge=0.8, le=2.2)
    end_x: float = Field(default=0.5, ge=0.0, le=1.0)
    end_y: float = Field(default=0.5, ge=0.0, le=1.0)
    end_zoom: float = Field(default=1.08, ge=0.8, le=2.2)
    shake: float = Field(default=0.0, ge=0.0, le=1.0)

    @model_validator(mode="before")
    @classmethod
    def coerce_camera(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        for key in ("start_x", "start_y", "end_x", "end_y"):
            if key in out:
                out[key] = _clamp_float(out[key], 0.0, 1.0, 0.5)
        if "start_zoom" in out:
            out["start_zoom"] = _clamp_float(out["start_zoom"], 0.8, 2.2, 1.0)
        if "end_zoom" in out:
            out["end_zoom"] = _clamp_float(out["end_zoom"], 0.8, 2.2, 1.08)
        if "shake" in out:
            out["shake"] = _clamp_float(out["shake"], 0.0, 1.0, 0.0)
        return out


class SfxEvent(BaseModel):
    model_config = ConfigDict(extra="ignore")

    cue: SfxCueName = "pop"
    at_pct: float = Field(default=0.1, ge=0.0, le=0.98)
    volume: float = Field(default=0.55, ge=0.05, le=1.0)

    @model_validator(mode="before")
    @classmethod
    def coerce_sfx(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        out["cue"] = _coerce_sfx_cue(out.get("cue"))
        if "at_pct" in out:
            out["at_pct"] = _clamp_float(out["at_pct"], 0.0, 0.98, 0.1)
        if "volume" in out:
            out["volume"] = _clamp_float(out["volume"], 0.05, 1.0, 0.55)
        return out


class SceneEffect(BaseModel):
    """Something magical in a block-world scene (block_world/director.py draws it)."""

    model_config = ConfigDict(extra="ignore")

    kind: Literal["magic_block", "fire", "wind", "lightning", "burst", "dust", "hearts", "confetti", "samosa", "shake",
                  "grow", "shrink", "normal_size"]
    who: str = Field(default="", max_length=40)
    at_pct: float = Field(default=0.3, ge=0.0, le=0.95)


def _clean_effects(raw: Any) -> list[dict]:
    """A writer's effects with unknown kinds left out, so one odd word never costs the whole script."""

    known, out = set(SceneEffect.model_fields["kind"].annotation.__args__), []
    for item in raw if isinstance(raw, list) else []:
        item = {"kind": item} if isinstance(item, str) else item if isinstance(item, dict) else item.model_dump() if isinstance(item, SceneEffect) else {}
        kind = str(item.get("kind") or "").strip().lower().replace(" ", "_").replace("-", "_")
        if kind in known:
            out.append({"kind": kind, "who": str(item.get("who") or item.get("character_id") or "").strip()[:40],
                        "at_pct": _clamp_float(item.get("at_pct", 0.3), 0.0, 0.95, 0.3)})
    return out[:4]


class Scene(BaseModel):
    model_config = ConfigDict(extra="ignore")

    visual_prompt: str = ""
    narration: str = Field(min_length=2, max_length=400)
    duration_seconds: float = Field(ge=1, le=12)
    on_screen_text: str = Field(default="", max_length=120)
    visual_role: Literal["image", "graphic", "punch_in"] = "image"
    motion: Literal["zoom_in", "zoom_out", "pan_left", "snap"] = "zoom_in"
    engine: SceneEngine = "auto"
    story_beat: StoryBeat | None = None
    setting_description: str = Field(default="", max_length=320)
    action_description: str = Field(default="", max_length=320)
    camera_angle: CameraAngle = "medium"
    dialogue_speaker: str | None = Field(default=None, max_length=40)
    music_mood: str = Field(default="", max_length=40)
    background_id: str | None = None
    actors: list[ActorBeat] = Field(default_factory=list)
    props: list[PropBeat] = Field(default_factory=list)
    camera: CameraKeyframes | None = None
    transition_in: TransitionKind = "cut"
    sfx: list[SfxEvent] = Field(default_factory=list)
    # Optional speaker-attributed lines. When their text matches narration, the enhanced
    # pipeline voices each line with its speaker's voice; otherwise narration is used.
    lines: list[SpokenLine] = Field(default_factory=list, max_length=12)
    # Things the scene mentions that no engine can draw (shown in the storyboard and QC, never as boxes).
    undrawn: list[str] = Field(default_factory=list, max_length=12)
    effects: list[SceneEffect] = Field(default_factory=list, max_length=4)

    @model_validator(mode="before")
    @classmethod
    def infer_legacy_image_role(cls, value):
        if not isinstance(value, dict):
            return value
        out = dict(value)
        if "effects" in out:
            out["effects"] = _clean_effects(out["effects"])
        if "visual_role" not in out and len(str(out.get("visual_prompt") or "").strip()) >= 8:
            out["visual_role"] = "image"
        elif out.get("visual_role") not in _VALID_VISUAL_ROLES:
            out["visual_role"] = "image"
        if "motion" in out and out.get("motion") not in _VALID_MOTIONS:
            out["motion"] = "zoom_in"
        if "camera_angle" in out and out.get("camera_angle") not in _VALID_CAMERA_ANGLES:
            angle = str(out.get("camera_angle") or "").lower().replace("-", "_").replace(" ", "_")
            out["camera_angle"] = angle if angle in _VALID_CAMERA_ANGLES else "medium"
        if out.get("story_beat") is not None and out.get("story_beat") not in _VALID_STORY_BEATS:
            out["story_beat"] = None
        if "transition_in" in out and out.get("transition_in") not in _VALID_TRANSITIONS:
            out["transition_in"] = "cut"
        if "duration_seconds" in out:
            out["duration_seconds"] = _clamp_float(out["duration_seconds"], 1.0, 12.0, 4.0)
        if isinstance(out.get("on_screen_text"), str):
            out["on_screen_text"] = out["on_screen_text"][:120]
        if isinstance(out.get("setting_description"), str):
            out["setting_description"] = out["setting_description"][:320]
        if isinstance(out.get("action_description"), str):
            out["action_description"] = out["action_description"][:320]
        if isinstance(out.get("music_mood"), str):
            out["music_mood"] = out["music_mood"][:40]
        if isinstance(out.get("dialogue_speaker"), str):
            out["dialogue_speaker"] = out["dialogue_speaker"][:40]
        lines = out.get("lines")
        if isinstance(lines, list):
            out["lines"] = [line for line in lines if (isinstance(line, str) and line.strip()) or (isinstance(line, dict) and any(str(line.get(k) or "").strip() for k in ("text", "line", "dialogue", "narration")))][:12]
        elif lines is not None:
            out["lines"] = []
        if not str(out.get("narration") or "").strip() and out.get("lines"):
            out["narration"] = " ".join(
                str(line if isinstance(line, str) else (line.get("text") or line.get("line") or line.get("dialogue") or line.get("narration") or "")).strip()
                for line in out["lines"]
            )[:400]
        return out

    @model_validator(mode="after")
    def image_beats_need_a_subject(self):
        self.narration = self.narration.strip()
        if len(self.narration) < 2:
            raise ValueError("Each beat needs a spoken line")
        if self.visual_role == "image" and not self.actors and len(self.visual_prompt.strip()) < 8:
            self.visual_prompt = f"Original story scene showing: {self.narration[:140]}"
        return self


class StoryEntity(BaseModel):
    """A non-character thing the story is about (vehicle, landmark, object), kept identical across scenes."""

    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1, max_length=40)
    kind: PropKind = "custom_object"
    label: str = Field(default="", max_length=48)
    color: str = Field(default="", max_length=9)
    scenes: list[int] = Field(default_factory=list, max_length=12)
    primary: bool = False

    @model_validator(mode="before")
    @classmethod
    def coerce_entity(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        out["kind"] = _kind_from_label(out.get("kind"), out.get("label"))
        if out.get("kind") not in _VALID_PROPS:
            out["kind"] = normalize_prop_kind(out.get("kind"), _VALID_PROPS) or "custom_object"
        out["color"] = parse_color_hex(out.get("color") or "") or ""
        if isinstance(out.get("id"), str):
            out["id"] = out["id"].strip()[:40] or f"{out['kind']}_1"
        elif not out.get("id"):
            out["id"] = f"{out['kind']}_1"
        if isinstance(out.get("label"), str):
            out["label"] = out["label"][:48]
        scenes = out.get("scenes")
        out["scenes"] = [int(i) for i in scenes if isinstance(i, (int, float))][:12] if isinstance(scenes, list) else []
        return out


class VoiceDirection(BaseModel):
    tone: str = Field(min_length=2, max_length=40)
    speed: str = Field(min_length=2, max_length=40)
    emotion: str = Field(min_length=2, max_length=40)


class ScriptPayload(BaseModel):
    """A complete story-driven Short with original cast, environments, choreography, and render settings."""

    model_config = ConfigDict(extra="ignore")

    topic: str = Field(min_length=3, max_length=300)
    audience: str = Field(min_length=3, max_length=200)
    language: NarrationLanguage | None = None
    format: Literal["short", "long"]
    video_type: VideoType = "2d_animated"
    render_config: RenderConfig | None = None
    # The video template pinned when the script was drafted: {id, slug, name, version, engine, level, reason, spec}.
    template: dict | None = None
    # This video's palette and light inside the template (templates/director.py), pinned once chosen so the
    # storyboard and the render paint the same places.
    look: dict | None = None
    visual_style: str = Field(default="", max_length=240)
    music_mood: str = Field(default="upbeat_curious", max_length=60)
    story_arc: StoryArc | None = None
    hook_banner: str = Field(default="", max_length=80)
    characters: list[CharacterSpec] = Field(default_factory=list)
    stage_backgrounds: list[StageBackground] = Field(default_factory=list)
    story_entities: list[StoryEntity] = Field(default_factory=list, max_length=16)
    duration_target_seconds: int = Field(ge=20, le=60)
    hook: str = ""
    narration: str = ""
    scenes: list[Scene] = Field(min_length=4, max_length=12)
    voice: VoiceDirection
    ending: str = ""
    cta: str = Field(min_length=8, max_length=180)
    title: str = Field(min_length=8, max_length=100)
    description: str = Field(min_length=20, max_length=2000)
    tags: list[str] = Field(min_length=1, max_length=15)
    thumbnail_concept: str = Field(min_length=8, max_length=300)
    fact_claims: list[str] = Field(default_factory=list)
    series: str = Field(min_length=2, max_length=40)
    character: str | None = None
    generator: str = "llm"

    @property
    def spoken_language(self) -> NarrationLanguage:
        if self.language:
            return self.language
        hindi_lines = sum(contains_devanagari(scene.narration) for scene in self.scenes)
        return "hi" if hindi_lines * 2 >= len(self.scenes) else "en"

    @model_validator(mode="after")
    def check_short(self):
        if self.format != "short":
            raise ValueError("This version produces Shorts only")
        total = sum(scene.duration_seconds for scene in self.scenes)
        if not 20 <= total <= 60:
            raise ValueError("Planned beat durations must add up to 20–60 seconds")
        if not any(scene.visual_role == "image" or scene.actors for scene in self.scenes):
            raise ValueError("At least one beat needs an illustration or animated actor")
        self.hook = self.scenes[0].narration
        self.narration = " ".join(scene.narration for scene in self.scenes)
        self.ending = self.scenes[-1].narration
        cleaned_tags = []
        for tag in self.tags:
            item = tag.strip()
            if item:
                cleaned_tags.append(item[:30])
        if not cleaned_tags:
            raise ValueError("At least one tag is required")
        self.tags = cleaned_tags
        return self
