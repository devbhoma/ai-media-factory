from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.content_config.options import (
    CHARACTER_TYPES,
    MUSIC_MOODS,
    PRODUCTION_STYLES,
    STORYTELLING_STYLES,
    VISUAL_STYLES,
    ids,
)


def _check_one(value, allowed: set[str], name: str):
    if value is not None and value not in allowed:
        raise ValueError(f"Unknown {name}: {value}")
    return value


def _check_many(values, allowed: set[str], name: str):
    if values is None:
        return None
    cleaned = []
    for value in values:
        if value not in allowed:
            raise ValueError(f"Unknown {name}: {value}")
        if value not in cleaned:
            cleaned.append(value)
    return cleaned


class ContentConfig(BaseModel):
    """Production preferences. Every field is optional so configs can be layered."""

    model_config = ConfigDict(extra="ignore")

    production_style: str | None = None
    character_types: list[str] | None = None
    custom_characters: str | None = Field(default=None, max_length=600)
    visual_style: str | None = None
    storytelling_styles: list[str] | None = None
    format: Literal["short", "long"] | None = None
    duration_min_s: int | None = Field(default=None, ge=5, le=1800)
    duration_max_s: int | None = Field(default=None, ge=10, le=3600)
    aspect_ratio: Literal["9:16", "16:9", "1:1"] | None = None
    narration: bool | None = None
    narration_style: str | None = Field(default=None, max_length=200)
    voice_style: str | None = Field(default=None, max_length=200)
    music: str | None = None
    sound_effects: bool | None = None
    subtitles: bool | None = None
    language: Literal["en", "hi"] | None = None
    target_audience: str | None = Field(default=None, max_length=200)
    objectives: str | None = Field(default=None, max_length=600)

    @field_validator("production_style")
    @classmethod
    def _style(cls, value):
        return _check_one(value, ids(PRODUCTION_STYLES), "production style")

    @field_validator("visual_style")
    @classmethod
    def _visual(cls, value):
        return _check_one(value, ids(VISUAL_STYLES), "visual style")

    @field_validator("music")
    @classmethod
    def _music(cls, value):
        return _check_one(value, ids(MUSIC_MOODS), "music preference")

    @field_validator("character_types")
    @classmethod
    def _characters(cls, values):
        return _check_many(values, ids(CHARACTER_TYPES), "character type")

    @field_validator("storytelling_styles")
    @classmethod
    def _storytelling(cls, values):
        return _check_many(values, ids(STORYTELLING_STYLES), "storytelling style")

    @model_validator(mode="after")
    def _durations(self):
        if self.duration_min_s and self.duration_max_s and self.duration_max_s < self.duration_min_s:
            raise ValueError("Maximum duration must be at least the minimum duration")
        return self

    def layer(self) -> dict:
        return self.model_dump(exclude_none=True)


class TopicAutomation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool = False
    stories_per_run: int = Field(default=2, ge=1, le=10)
    max_stories_per_day: int = Field(default=3, ge=1, le=20)
    frequency_days: int = Field(default=1, ge=1, le=30)
    require_approval: bool = True
    auto_script: bool = False


class ChannelAutomation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool = False
    run_hour_ist: int = Field(default=7, ge=0, le=23)
    daily_story_cap: int = Field(default=30, ge=0, le=200)
    max_topics_per_run: int = Field(default=5, ge=1, le=30)
    max_pending_stories: int = Field(default=40, ge=1, le=500)
    explore_ratio: float = Field(default=0.25, ge=0.0, le=1.0)
    auto_accept_topics: bool = False
    auto_accept_min_score: float = Field(default=75, ge=0, le=100)
    auto_approve_min_score: float = Field(default=70, ge=0, le=100)
    auto_script: bool = False
    auto_produce: bool = False
    monthly_budget_usd: float = Field(default=0, ge=0, le=100000)
