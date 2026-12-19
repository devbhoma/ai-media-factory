import re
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
    """Per-topic overrides. Accepted topics join the autopilot unless switched off here."""

    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    stories_per_run: int = Field(default=2, ge=1, le=10)
    max_stories_per_day: int = Field(default=3, ge=1, le=20)
    frequency_days: int = Field(default=1, ge=1, le=30)
    # Stories pass automatically when they clear the quality flags and the channel's minimum score.
    require_approval: bool = False
    auto_script: bool = True
    # "+ New video": after the story ideas, wait for the owner ("me") or write the best one ("best");
    # after the script, wait for review ("review") or approve and render it when it has no problems ("render").
    pick_story: Literal["me", "best"] = "me"
    after_script: Literal["review", "render"] = "review"


PUBLISH_SLOT = r"^([01]\d|2[0-3]):[0-5]\d$"


class ChannelAutomation(BaseModel):
    """Autopilot settings. `enabled` is the master switch; nothing runs on its own while it is off."""

    model_config = ConfigDict(extra="ignore")

    enabled: bool = False
    run_hour_ist: int = Field(default=7, ge=0, le=23)
    # Run trend research inside the autopilot run when today's research has not happened yet.
    research_first: bool = True
    # Where new topics come from. "auto": the channel's active series when it has any, else trend research.
    topic_source: Literal["auto", "series", "research"] = "auto"
    # New series topics generated per run when the series backlog is empty (spread across active series).
    series_topics_per_run: int = Field(default=4, ge=1, le=12)
    daily_story_cap: int = Field(default=30, ge=0, le=200)
    max_topics_per_run: int = Field(default=5, ge=1, le=30)
    max_pending_stories: int = Field(default=40, ge=1, le=500)
    explore_ratio: float = Field(default=0.25, ge=0.0, le=1.0)
    auto_accept_topics: bool = True
    auto_accept_min_score: float = Field(default=75, ge=0, le=100)
    # When research finds too few strong topics, top up from the evergreen catalog backlog.
    catalog_fallback: bool = True
    auto_approve_min_score: float = Field(default=60, ge=0, le=100)
    auto_script: bool = True
    max_scripts_per_run: int = Field(default=4, ge=0, le=50)
    # Approve drafted scripts and render them. Videos still stop for review unless auto_publish is on.
    auto_produce: bool = True
    max_renders_per_run: int = Field(default=2, ge=0, le=20)
    # Publishing: off = every video waits in the Inbox for "Approve & schedule".
    auto_publish: bool = False
    publish_privacy: Literal["scheduled", "public", "unlisted", "private"] = "scheduled"
    publish_slots_ist: list[str] = Field(default_factory=lambda: ["18:30"], max_length=12)
    # Fact claims: "llm" = a second model pass verifies them and only doubtful ones need you;
    # "review" = every video with fact claims waits for you; "off" = trust the script.
    fact_check: Literal["llm", "review", "off"] = "llm"
    monthly_budget_usd: float = Field(default=0, ge=0, le=100000)
    # Growth plan the weekly report measures against (all optional).
    plan_start: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    plan_series_id: str | None = None
    plan_episode_target: int = Field(default=30, ge=1, le=1000)
    plan_subscriber_target: int = Field(default=300, ge=1, le=10_000_000)
    plan_hit_views: int = Field(default=10_000, ge=1, le=1_000_000_000)

    @field_validator("publish_slots_ist")
    @classmethod
    def _slots(cls, value: list[str]) -> list[str]:
        cleaned = sorted({item.strip() for item in value if item and item.strip()})
        for item in cleaned:
            if not re.match(PUBLISH_SLOT, item):
                raise ValueError(f"Publish slot {item!r} must look like 18:30")
        return cleaned or ["18:30"]
