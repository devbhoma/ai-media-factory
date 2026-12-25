"""The template style spec: everything that makes one video template look, move and sound like itself.

A template = an engine (which renderer draws the frames) + this spec (what they look like). Every field
has a default, so a spec only states what makes it different. Per-video variety happens inside the spec's
pools (palettes, lighting, story patterns): the look of a video is always its template's look.

Version this schema with SCHEMA_VERSION; stored specs are validated (and upgraded) on load.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = 1

# Engine -> the renderer's video type. toon_on_plate is the storybook renderer (painted place per
# location, characters drawn on top), driven by the template's place and character rules.
ENGINE_VIDEO_TYPE = {
    "toon_on_plate": "storybook",
    "cinematic": "image_to_video",
    "motion_graphics": "motion_graphics",
    "puppet_2d": "2d_animated",
    "cartoon_2d": "cartoon",
    "scene_3d": "3d_animated",
    "block_world": "block_world",
}
Engine = Literal["toon_on_plate", "cinematic", "motion_graphics", "puppet_2d", "cartoon_2d", "scene_3d", "block_world"]


class _Section(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Look(_Section):
    art_style: str = Field(default="clean modern 2D animation style, bold flat colours", max_length=400)
    avoid: str = Field(default="text, letters, watermark, logo", max_length=300)
    palettes: list[str] = Field(default_factory=lambda: ["warm afternoon colours", "cool blues and greens"], max_length=12)
    lighting: list[str] = Field(default_factory=lambda: ["soft daylight"], max_length=10)
    line: Literal["thick_black", "thin", "none", "doodle"] = "thin"


class CharacterGrammar(_Section):
    """A design language for new characters (never a copy of an existing character)."""

    heads: list[str] = Field(default_factory=lambda: ["round"], max_length=8)
    face_set: str = Field(default="expressive", max_length=60)
    limbs: str = Field(default="normal", max_length=40)
    identity_from: list[str] = Field(default_factory=lambda: ["outfit", "hair", "accessory", "skin_tone"], max_length=8)
    description: str = Field(default="", max_length=400)  # the design language in words, for picture prompts


class Characters(_Section):
    source: Literal["procedural_rig", "reference_sheet", "sprite_set", "none"] = "procedural_rig"
    grammar: CharacterGrammar = Field(default_factory=CharacterGrammar)
    expressions: list[str] = Field(default_factory=lambda: ["neutral", "happy", "surprised", "worried", "laughing"], max_length=12)
    min_new_per_video: int = Field(default=1, ge=0, le=6)


class Places(_Section):
    source: Literal["generated_plate", "generated_per_shot", "flat_stage", "procedural"] = "generated_plate"
    style: str = Field(default="painted background, no people", max_length=400)
    per_place: int = Field(default=1, ge=1, le=4)
    depth_parallax: bool = True
    cutaway_allowed: bool = False


class Camera(_Section):
    shot_mix: dict[str, float] = Field(default_factory=lambda: {"wide": 0.3, "medium": 0.4, "close": 0.2, "detail": 0.1})
    avg_shot_s: float = Field(default=2.5, ge=1.0, le=8.0)
    moves: list[str] = Field(default_factory=lambda: ["push_in", "pull_out", "pan_left", "pan_right", "drift"], max_length=10)
    transitions: list[str] = Field(default_factory=lambda: ["cut"], max_length=8)
    first_change_by_s: float = Field(default=1.5, ge=0.5, le=5.0)


class Motion(_Section):
    character: list[str] = Field(default_factory=lambda: ["idle_breathe", "talk", "gesture", "walk"], max_length=12)
    effects: list[str] = Field(default_factory=list, max_length=12)


class Text(_Section):
    captions: Literal["word_pop", "karaoke", "beat_pill", "none"] = "word_pop"
    caption_position: Literal["top", "middle", "bottom"] = "bottom"
    callouts: list[str] = Field(default_factory=list, max_length=8)  # label_pill, ruler, arrow, number_counter


class Audio(_Section):
    narration: bool = True
    voice_style: str = Field(default="", max_length=200)
    emotion: Literal["calm", "expressive", "dramatic"] = "expressive"
    music_moods: list[str] = Field(default_factory=lambda: ["curious", "playful"], max_length=10)
    sfx_density: Literal["low", "medium", "high"] = "medium"


class Story(_Section):
    patterns: list[str] = Field(default_factory=list, max_length=12)
    hooks: list[str] = Field(default_factory=lambda: ["question", "surprising_number"], max_length=10)
    guidance: str = Field(default="", max_length=800)  # plain-words instructions to the story and script writer


class FormatRule(_Section):
    aspect: Literal["9:16", "16:9", "1:1"] = "9:16"
    seconds: tuple[int, int] = (30, 55)


class Formats(_Section):
    short: FormatRule | None = Field(default_factory=FormatRule)
    long: FormatRule | None = None


class Quality(_Section):
    style_match_min: int = Field(default=70, ge=0, le=100)
    max_pictures: int = Field(default=30, ge=0, le=200)


class TemplateSpec(_Section):
    schema_version: int = SCHEMA_VERSION
    look: Look = Field(default_factory=Look)
    characters: Characters = Field(default_factory=Characters)
    places: Places = Field(default_factory=Places)
    camera: Camera = Field(default_factory=Camera)
    motion: Motion = Field(default_factory=Motion)
    text: Text = Field(default_factory=Text)
    audio: Audio = Field(default_factory=Audio)
    story: Story = Field(default_factory=Story)
    formats: Formats = Field(default_factory=Formats)
    quality: Quality = Field(default_factory=Quality)

    @field_validator("schema_version")
    @classmethod
    def _known_version(cls, value: int) -> int:
        if value > SCHEMA_VERSION:
            raise ValueError(f"Template spec version {value} is newer than this app understands ({SCHEMA_VERSION})")
        return SCHEMA_VERSION


# Fields a topic or story may override on top of its template (everything else belongs to the template).
OVERRIDABLE = {"duration_min_s", "duration_max_s", "music", "subtitles", "voice_style", "narration_style",
               "language", "target_audience", "objectives", "custom_characters", "format"}


def content_config_of(engine: str, spec: TemplateSpec) -> dict:
    """The template as a content-config layer (the settings chain that writing and rendering already read)."""

    from app.modules.content_config.options import VIDEO_TYPE_TO_STYLE

    video_type = ENGINE_VIDEO_TYPE.get(engine, "storybook")
    short = spec.formats.short or spec.formats.long or FormatRule()
    return {
        "production_style": VIDEO_TYPE_TO_STYLE.get(video_type),
        "format": "short" if spec.formats.short else "long",
        "duration_min_s": short.seconds[0],
        "duration_max_s": short.seconds[1],
        "aspect_ratio": short.aspect,
        "narration": spec.audio.narration,
        "sound_effects": spec.audio.sfx_density != "low",
        "subtitles": spec.text.captions != "none",
        "voice_style": spec.audio.voice_style or None,
    }
