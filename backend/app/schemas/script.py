from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.video_types.presets import RenderConfig, SceneEngine, VideoType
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
    "custom",
]
TimeOfDay = Literal["morning", "day", "sunset", "night"]
WeatherKind = Literal["clear", "clouds", "rain", "snow", "windy", "stars", "bubbles", "sparks"]
CameraAngle = Literal["wide", "medium", "close_up", "low_angle", "over_shoulder", "orbit"]
StoryBeat = Literal["intro", "inciting", "rising", "climax", "resolution"]
SfxCueName = Literal["whoosh", "thud", "pop", "ding", "laugh", "step", "suspense", "success"]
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
]

_VALID_RIGS = set(RigType.__args__)  # type: ignore[attr-defined]
_VALID_POSES = set(Pose.__args__)  # type: ignore[attr-defined]
_VALID_EXPRESSIONS = set(Expression.__args__)  # type: ignore[attr-defined]
_VALID_THEMES = set(EnvironmentTheme.__args__)  # type: ignore[attr-defined]
_VALID_PROPS = set(PropKind.__args__)  # type: ignore[attr-defined]
_VALID_ACCESSORIES = set(AccessoryKind.__args__)  # type: ignore[attr-defined]
_VALID_COSTUMES = set(CostumeKind.__args__)  # type: ignore[attr-defined]
_VALID_HAIR = set(HairStyle.__args__)  # type: ignore[attr-defined]


class StoryArc(BaseModel):
    model_config = ConfigDict(extra="ignore")

    introduction: str = Field(default="", max_length=400)
    development: str = Field(default="", max_length=500)
    climax: str = Field(default="", max_length=400)
    conclusion: str = Field(default="", max_length=400)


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
    personality: str = Field(default="", max_length=160)
    appearance_prompt: str = Field(default="", max_length=400)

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

    @model_validator(mode="before")
    @classmethod
    def coerce_theme(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("theme") not in _VALID_THEMES:
            return {**data, "theme": "modern_room"}
        return data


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

    @model_validator(mode="before")
    @classmethod
    def coerce_pose_expr(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        if out.get("pose") not in _VALID_POSES:
            out["pose"] = "talk"
        if out.get("expression") not in _VALID_EXPRESSIONS:
            out["expression"] = "neutral"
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

    @model_validator(mode="before")
    @classmethod
    def coerce_prop(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("kind") not in _VALID_PROPS:
            return {**data, "kind": "book"}
        return data


class CameraKeyframes(BaseModel):
    model_config = ConfigDict(extra="ignore")

    start_x: float = Field(default=0.5, ge=0.0, le=1.0)
    start_y: float = Field(default=0.5, ge=0.0, le=1.0)
    start_zoom: float = Field(default=1.0, ge=0.8, le=2.2)
    end_x: float = Field(default=0.5, ge=0.0, le=1.0)
    end_y: float = Field(default=0.5, ge=0.0, le=1.0)
    end_zoom: float = Field(default=1.08, ge=0.8, le=2.2)
    shake: float = Field(default=0.0, ge=0.0, le=1.0)


class SfxEvent(BaseModel):
    model_config = ConfigDict(extra="ignore")

    cue: SfxCueName = "pop"
    at_pct: float = Field(default=0.1, ge=0.0, le=0.98)
    volume: float = Field(default=0.55, ge=0.05, le=1.0)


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

    @model_validator(mode="before")
    @classmethod
    def infer_legacy_image_role(cls, value):
        if isinstance(value, dict) and "visual_role" not in value and len(str(value.get("visual_prompt") or "").strip()) >= 8:
            return {**value, "visual_role": "image"}
        return value

    @model_validator(mode="after")
    def image_beats_need_a_subject(self):
        self.narration = self.narration.strip()
        if len(self.narration) < 2:
            raise ValueError("Each beat needs a spoken line")
        if self.visual_role == "image" and not self.actors and len(self.visual_prompt.strip()) < 8:
            self.visual_prompt = f"Original story scene showing: {self.narration[:140]}"
        return self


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
    visual_style: str = Field(default="", max_length=240)
    music_mood: str = Field(default="upbeat_curious", max_length=60)
    story_arc: StoryArc | None = None
    hook_banner: str = Field(default="", max_length=80)
    characters: list[CharacterSpec] = Field(default_factory=list)
    stage_backgrounds: list[StageBackground] = Field(default_factory=list)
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
