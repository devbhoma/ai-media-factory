"""Video type presets, dedicated generation pipelines, and independent overlay/render configuration."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

VideoType = Literal[
    "auto",
    "image_based",
    "image_to_video",
    "2d_animated",
    "3d_animated",
    "cartoon",
    "motion_graphics",
    "hybrid",
    "storybook",
    "block_world",
]

RenderableVideoType = Literal[
    "image_based",
    "image_to_video",
    "2d_animated",
    "3d_animated",
    "cartoon",
    "motion_graphics",
    "hybrid",
    "storybook",
    "block_world",
]

SceneEngine = Literal[
    "auto",
    "image_ken_burns",
    "image_to_video",
    "2d_puppet",
    "cartoon_2d",
    "motion_graphic",
    "3d_scene",
    "ai_video",
    "storybook",
    "block_world",
]

AspectRatio = Literal["9:16", "16:9", "1:1"]
QualityPreset = Literal["draft", "standard", "high"]
AudioMode = Literal["narration_and_sfx", "narration_only", "sfx_and_music"]
CaptionStyle = Literal["none", "bottom_pill", "top_hook_plus_kinetic"]
SubtitleFont = Literal["sans", "serif", "rounded", "devanagari"]
OverlayPosition = Literal["top", "middle", "bottom"]
TitleAnimation = Literal["none", "fade", "slide", "pop"]

ALL_VIDEO_TYPES: tuple[str, ...] = (
    "auto",
    "image_based",
    "image_to_video",
    "2d_animated",
    "3d_animated",
    "cartoon",
    "motion_graphics",
    "hybrid",
    "storybook",
    "block_world",
)

RENDERABLE_VIDEO_TYPES: tuple[str, ...] = (
    "image_based",
    "image_to_video",
    "2d_animated",
    "3d_animated",
    "cartoon",
    "motion_graphics",
    "hybrid",
    "storybook",
    "block_world",
)

ASPECT_DIMENSIONS: dict[str, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
}

QUALITY_CRF: dict[str, tuple[str, str]] = {
    "draft": ("ultrafast", "26"),
    "standard": ("veryfast", "20"),
    "high": ("medium", "17"),
}


class SubtitleStyle(BaseModel):
    model_config = ConfigDict(extra="ignore")

    font: SubtitleFont = "sans"
    size: int = Field(default=44, ge=20, le=80)
    color: str = Field(default="#FFFFFF", max_length=20)
    outline_color: str = Field(default="#111318", max_length=20)
    bg_opacity: float = Field(default=0.72, ge=0.0, le=1.0)
    position: OverlayPosition = "bottom"


class TitleStyle(BaseModel):
    model_config = ConfigDict(extra="ignore")

    position: OverlayPosition = "top"
    animation: TitleAnimation = "fade"
    duration_s: float = Field(default=3.0, ge=0.5, le=15.0)
    color: str = Field(default="#FFFFFF", max_length=20)


PIPELINE_SPECS: dict[str, dict] = {
    "block_world": {
        "video_type": "block_world",
        "script_mode": "character_story_choreography",
        "character_engine": "locked_cast_block_models",
        "environment_engine": "own_3d_block_places",
        "animation_engine": "block_world",
        "motion_technique": "3d_block_characters_effects_and_cuts",
        "audio_sync_mode": "lip_sync_and_beat_timing",
        "render_engine": "three_js_in_local_chrome",
        "qc_profile": "character_consistency_and_animation",
        "cost_tier": "free",
    },
    "storybook": {
        "video_type": "storybook",
        "script_mode": "character_story",
        "character_engine": "locked_cast_2d_rig",
        "environment_engine": "ai_painted_background_plate",
        "animation_engine": "storybook",
        "motion_technique": "articulated_characters_on_painted_places_multi_shot",
        "audio_sync_mode": "lip_sync_and_beat_timing",
        "render_engine": "pil_ffmpeg_storybook",
        "qc_profile": "character_consistency",
        "cost_tier": "free_to_low",
    },
    "image_based": {
        "video_type": "image_based",
        "script_mode": "visual_narration",
        "character_engine": "consistent_prompt_sheet",
        "environment_engine": "ai_illustrated_scene",
        "animation_engine": "image_ken_burns",
        "motion_technique": "smooth_zoom_pan_cuts",
        "audio_sync_mode": "beat_timing",
        "render_engine": "ffmpeg_ken_burns",
        "qc_profile": "visual_continuity",
        "cost_tier": "low",
    },
    "image_to_video": {
        "video_type": "image_to_video",
        "script_mode": "cinematic_story_motion",
        "character_engine": "keyframe_identity_sheet",
        "environment_engine": "multi_plane_depth_backdrop",
        "animation_engine": "image_to_video",
        "motion_technique": "2_5d_parallax_particles_or_cloud_i2v",
        "audio_sync_mode": "beat_and_sfx_sync",
        "render_engine": "local_i2v_or_cloud_i2v",
        "qc_profile": "motion_fluidity",
        "cost_tier": "low_to_medium",
    },
    "2d_animated": {
        "video_type": "2d_animated",
        "script_mode": "character_story_choreography",
        "character_engine": "articulated_2d_rig_generator",
        "environment_engine": "living_layered_2d_environment",
        "animation_engine": "2d_puppet",
        "motion_technique": "jointed_ik_walk_run_sit_gestures_env_animation",
        "audio_sync_mode": "rms_viseme_lip_sync",
        "render_engine": "local_2d_articulated_renderer",
        "qc_profile": "character_consistency_and_animation",
        "cost_tier": "free",
    },
    "cartoon": {
        "video_type": "cartoon",
        "script_mode": "expressive_cartoon_comedy_story",
        "character_engine": "exaggerated_cartoon_2d_rig",
        "environment_engine": "living_cartoon_backdrop",
        "animation_engine": "cartoon_2d",
        "motion_technique": "squash_stretch_comic_fx_dynamic_camera",
        "audio_sync_mode": "rms_viseme_lip_sync",
        "render_engine": "local_cartoon_2d_renderer",
        "qc_profile": "character_consistency_and_animation",
        "cost_tier": "free",
    },
    "3d_animated": {
        "video_type": "3d_animated",
        "script_mode": "3d_cinematic_story_blocking",
        "character_engine": "volumetric_3d_rig_generator",
        "environment_engine": "3d_lit_perspective_world",
        "animation_engine": "3d_scene",
        "motion_technique": "3d_camera_orbit_dolly_lit_skeletal_motion",
        "audio_sync_mode": "rms_viseme_lip_sync",
        "render_engine": "local_3d_renderer_or_blender",
        "qc_profile": "3d_depth_and_character_consistency",
        "cost_tier": "free",
    },
    "motion_graphics": {
        "video_type": "motion_graphics",
        "script_mode": "structured_explainer_beats",
        "character_engine": "icon_and_data_primitives",
        "environment_engine": "animated_geometric_canvas",
        "animation_engine": "motion_graphic",
        "motion_technique": "kinetic_shapes_diagrams_transitions",
        "audio_sync_mode": "beat_timing",
        "render_engine": "local_motion_graphics_renderer",
        "qc_profile": "graphic_clarity",
        "cost_tier": "free",
    },
    "hybrid": {
        "video_type": "hybrid",
        "script_mode": "multi_engine_story_director",
        "character_engine": "articulated_2d_plus_illustrated_hero",
        "environment_engine": "mixed_living_and_illustrated",
        "animation_engine": "hybrid",
        "motion_technique": "per_scene_2d_3d_i2v_motion_graphics",
        "audio_sync_mode": "rms_viseme_lip_sync",
        "render_engine": "multi_engine_compositor",
        "qc_profile": "character_consistency_and_animation",
        "cost_tier": "low",
    },
}


VIDEO_TYPE_CATALOG: list[dict] = [
    {
        "id": "auto",
        "label": "Auto (AI selects best format)",
        "engine": "dynamic",
        "cost_tier": "low",
        "description": "Automatically selects the best dedicated pipeline (2D, 3D, Cartoon, I2V, Motion Graphics, or Hybrid) for the topic.",
        "pipeline": PIPELINE_SPECS["2d_animated"],
    },
    {
        "id": "2d_animated",
        "label": "Full 2D Animated",
        "engine": "2d_puppet",
        "cost_tier": "free",
        "description": "Original articulated 2D characters walking, sitting, gesturing & lip-syncing inside living animated environments.",
        "pipeline": PIPELINE_SPECS["2d_animated"],
    },
    {
        "id": "3d_animated",
        "label": "Full 3D Animated",
        "engine": "3d_scene",
        "cost_tier": "free",
        "description": "3D perspective worlds with directional lighting, volumetric animated characters, lip sync, and orbiting 3D cameras.",
        "pipeline": PIPELINE_SPECS["3d_animated"],
    },
    {
        "id": "cartoon",
        "label": "Cartoon-Style Animated",
        "engine": "cartoon_2d",
        "cost_tier": "free",
        "description": "Exaggerated squash-and-stretch cartoon animation, expressive faces, comic impact FX, and snappy character interactions.",
        "pipeline": PIPELINE_SPECS["cartoon"],
    },
    {
        "id": "image_to_video",
        "label": "Image-to-Video Animation",
        "engine": "image_to_video",
        "cost_tier": "low_to_medium",
        "description": "Original story keyframes brought to life with 2.5D depth parallax, animated weather/particles, or cloud I2V models.",
        "pipeline": PIPELINE_SPECS["image_to_video"],
    },
    {
        "id": "motion_graphics",
        "label": "Motion Graphics",
        "engine": "motion_graphic",
        "cost_tier": "free",
        "description": "Animated visual diagrams, progress meters, clean geometric scenes, and dynamic beat transitions.",
        "pipeline": PIPELINE_SPECS["motion_graphics"],
    },
    {
        "id": "image_based",
        "label": "Basic Image-Based",
        "engine": "image_ken_burns",
        "cost_tier": "low",
        "description": "Original AI-illustrated scenes with smooth Ken Burns camera motion and clean transitions.",
        "pipeline": PIPELINE_SPECS["image_based"],
    },
    {
        "id": "storybook",
        "label": "Storybook",
        "engine": "storybook",
        "cost_tier": "free_to_low",
        "description": "Your fixed cast, animated on painted backgrounds: hand-painted look, characters identical in every video.",
        "pipeline": PIPELINE_SPECS["storybook"],
    },
    {
        "id": "block_world",
        "label": "Block World 3D",
        "engine": "block_world",
        "cost_tier": "free",
        "description": "Our own 3D world of blocks: eight places, block characters, magic effects and quick cuts. No pictures needed.",
        "pipeline": PIPELINE_SPECS["block_world"],
    },
    {
        "id": "hybrid",
        "label": "Hybrid (Multi-Engine)",
        "engine": "hybrid",
        "cost_tier": "low",
        "description": "Combines articulated 2D/3D character beats, image-to-video hero shots, and motion graphics in one story.",
        "pipeline": PIPELINE_SPECS["hybrid"],
    },
]


class RenderConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    video_type: VideoType = "2d_animated"
    aspect_ratio: AspectRatio = "9:16"
    width: int = Field(default=1080, ge=360, le=3840)
    height: int = Field(default=1920, ge=360, le=3840)
    fps: int = Field(default=30, ge=15, le=60)
    quality_preset: QualityPreset = "standard"
    audio_mode: AudioMode = "narration_and_sfx"

    # Independent text/overlay controls — OFF by default so frames stay clean unless explicitly enabled
    show_subtitles: bool = False
    show_title: bool = False
    show_on_screen_text: bool = False
    subtitle_style: SubtitleStyle = Field(default_factory=SubtitleStyle)
    title_style: TitleStyle = Field(default_factory=TitleStyle)

    # Legacy field retained for backward compatibility; defaults to "none"
    caption_style: CaptionStyle = "none"

    duration_min_s: int = Field(default=20, ge=5, le=300)
    duration_max_s: int = Field(default=60, ge=10, le=600)
    max_budget_usd: float = Field(default=0.25, ge=0.0, le=20.0)
    i2v_provider: Literal["local_25d", "replicate", "fal"] = "local_25d"
    # Cut each scene into shots of about shot_seconds (wide, medium, close-up, reaction); "single" keeps one move per scene.
    shot_pacing: Literal["dynamic", "single"] = "dynamic"
    shot_seconds: float = Field(default=2.6, ge=1.5, le=6.0)
    # Where word captions sit: shots keep faces out from under them. Set from the template, not by users.
    caption_band: Literal["top", "middle", "bottom"] = "bottom"

    @model_validator(mode="after")
    def sync_dimensions_and_overlays(self):
        expected = ASPECT_DIMENSIONS.get(self.aspect_ratio)
        if expected and (self.width, self.height) in set(ASPECT_DIMENSIONS.values()) and (self.width, self.height) != expected:
            self.width, self.height = expected
        if self.duration_max_s < self.duration_min_s:
            self.duration_max_s = self.duration_min_s + 10
        return self

    @property
    def ffmpeg_preset(self) -> str:
        return QUALITY_CRF[self.quality_preset][0]

    @property
    def ffmpeg_crf(self) -> str:
        return QUALITY_CRF[self.quality_preset][1]


def get_pipeline_spec(video_type: str) -> dict:
    resolved = resolve_video_type(video_type)
    return dict(PIPELINE_SPECS.get(resolved, PIPELINE_SPECS["2d_animated"]))


def default_render_config(raw: dict | None = None, *, video_type: str | None = None) -> RenderConfig:
    data = dict(raw or {})
    if video_type and video_type in ALL_VIDEO_TYPES:
        data["video_type"] = video_type
    return RenderConfig.model_validate(data)


def resolve_video_type(requested: str | None, *, series: str = "", title: str = "") -> RenderableVideoType:
    """A concrete requested type wins; otherwise the registry's series/title fit (see chooser.py for the
    performance-aware choice used when a database is available)."""

    if requested and requested in RENDERABLE_VIDEO_TYPES:
        return requested  # type: ignore[return-value]
    from app.modules.video_types.registry import suited_type

    return suited_type(series, title)  # type: ignore[return-value]


def resolve_scene_engine(video_type: RenderableVideoType, scene_engine: str | None, visual_role: str = "image") -> str:
    if scene_engine and scene_engine != "auto":
        return scene_engine
    from app.modules.video_types.registry import spec_for

    return spec_for(video_type).engine_for(visual_role)
