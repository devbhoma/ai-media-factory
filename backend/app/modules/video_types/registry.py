"""Single source of truth for video formats.

Each format says which render engine draws each kind of scene, which series it suits by default, and
what it needs (an image provider, local CPU time). Adding a format means adding one entry here plus its
engine; the script planner, scene director, renderer and the "auto" chooser all read this table.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class FormatSpec:
    video_type: str
    label: str
    # Engine for each visual role ("image", "graphic", "punch_in", …); "default" covers the rest.
    engines: dict[str, str]
    # Series this format suits when nothing else decides (first match wins, in REGISTRY order).
    suits_series: frozenset[str] = field(default_factory=frozenset)
    # Title words that hint at this format (last-resort heuristic when there is no database context).
    title_hints: tuple[str, ...] = ()
    needs_image_provider: bool = False
    # Rough local render cost on a Mac mini M4, minutes per 45-second Short.
    render_minutes: float = 3.0

    def engine_for(self, visual_role: str = "image") -> str:
        return self.engines.get(visual_role, self.engines["default"])


REGISTRY: dict[str, FormatSpec] = {
    spec.video_type: spec
    for spec in (
        FormatSpec(
            "cartoon", "Cartoon animation",
            {"default": "cartoon_2d", "graphic": "motion_graphic"},
            suits_series=frozenset({"ai_comedy", "funny_situations"}),
            title_hints=("monkey", "cat", "dog", "funny", "comedy", "prank"),
            render_minutes=6,
        ),
        FormatSpec(
            "3d_animated", "3D animation",
            {"default": "3d_scene"},
            suits_series=frozenset({"future", "gaming"}),
            title_hints=("robot", "space", "3d", "planet", "cyber", "vr", "galaxy"),
            render_minutes=8,
        ),
        FormatSpec(
            "motion_graphics", "Motion graphics",
            {"default": "motion_graphic"},
            suits_series=frozenset({"puzzles"}),
            title_hints=("puzzle", "spot", "odd one", "emoji", "pattern", "challenge"),
            render_minutes=1.5,
        ),
        FormatSpec(
            "image_to_video", "Cinematic image-to-video",
            {"default": "image_to_video"},
            suits_series=frozenset({"mystery"}),
            title_hints=("mystery", "secret", "village", "disappear", "haunted"),
            needs_image_provider=True,
            render_minutes=3,
        ),
        FormatSpec(
            "hybrid", "Mixed media",
            {"default": "2d_puppet", "graphic": "motion_graphic", "punch_in": "image_to_video"},
            suits_series=frozenset({"science_facts", "strange_facts"}),
            needs_image_provider=True,
            render_minutes=5,
        ),
        FormatSpec(
            "image_based", "Illustrated stills (Ken Burns)",
            {"default": "image_ken_burns"},
            needs_image_provider=True,
            render_minutes=1.5,
        ),
        FormatSpec(
            "storybook", "Storybook (your cast on painted backgrounds)",
            {"default": "storybook", "graphic": "motion_graphic"},
            needs_image_provider=True,
            render_minutes=6,
        ),
        FormatSpec(
            "block_world", "Block world (our own 3D blocks)",
            {"default": "block_world"},
            render_minutes=1.5,
        ),
        FormatSpec(
            "2d_animated", "2D character animation",
            {"default": "2d_puppet", "graphic": "motion_graphic"},
            render_minutes=6,
        ),
    )
}

FALLBACK_TYPE = "2d_animated"


def spec_for(video_type: str | None) -> FormatSpec:
    return REGISTRY.get(video_type or "", REGISTRY[FALLBACK_TYPE])


def suited_type(series: str = "", title: str = "") -> str:
    """Series first, then title hints, then the fallback. Deterministic."""

    s = (series or "").lower()
    t = (title or "").lower()
    for spec in REGISTRY.values():
        if s in spec.suits_series or any(word in t for word in spec.title_hints):
            return spec.video_type
    return FALLBACK_TYPE


def registry_out() -> list[dict]:
    return [
        {
            "video_type": spec.video_type,
            "label": spec.label,
            "engines": dict(spec.engines),
            "suits_series": sorted(spec.suits_series),
            "needs_image_provider": spec.needs_image_provider,
            "render_minutes": spec.render_minutes,
        }
        for spec in REGISTRY.values()
    ]
