"""User-facing production options and how they map onto the renderer's video types."""

PRODUCTION_STYLES: list[dict] = [
    {"id": "image_story", "label": "Image-based storytelling", "video_type": "image_based"},
    {"id": "animation_2d", "label": "2D animation", "video_type": "2d_animated"},
    {"id": "animation_3d", "label": "3D animation", "video_type": "3d_animated"},
    {"id": "cartoon", "label": "Cartoon animation", "video_type": "cartoon"},
    {"id": "motion_graphics", "label": "Motion graphics", "video_type": "motion_graphics"},
    {"id": "cinematic", "label": "Cinematic storytelling", "video_type": "image_to_video"},
    {
        "id": "realistic_ai_video",
        "label": "Realistic AI-generated video",
        "video_type": "image_to_video",
        "hint": "Photoreal keyframes animated with image-to-video. Uses the configured image-to-video provider.",
    },
    {
        "id": "gameplay",
        "label": "Gameplay-style animation",
        "video_type": "3d_animated",
        "hint": "Original game-like 3D worlds and HUD-free camera moves. Never real game assets.",
    },
    {"id": "block_world", "label": "Block world 3D", "video_type": "block_world",
     "hint": "Our own world of blocks, drawn on this Mac."},
    {"id": "mixed_media", "label": "Mixed-media video", "video_type": "hybrid"},
    {"id": "auto", "label": "Automatic", "video_type": "auto"},
]

CHARACTER_TYPES: list[dict] = [
    {"id": "human", "label": "Human characters"},
    {"id": "cartoon", "label": "Cartoon characters"},
    {"id": "animal", "label": "Animals"},
    {"id": "robot", "label": "Robots"},
    {"id": "fantasy", "label": "Fantasy characters"},
    {"id": "talking_object", "label": "Talking objects"},
    {"id": "custom", "label": "Custom characters"},
    {"id": "none", "label": "No characters"},
    {"id": "auto", "label": "Automatically selected"},
]

VISUAL_STYLES: list[dict] = [
    {"id": "cartoon", "label": "Cartoon"},
    {"id": "anime_inspired", "label": "Anime-inspired"},
    {"id": "comic_book", "label": "Comic book"},
    {"id": "realistic", "label": "Realistic"},
    {"id": "cinematic", "label": "Cinematic"},
    {"id": "low_poly_3d", "label": "Low-poly 3D"},
    {"id": "pixel_art", "label": "Pixel art"},
    {"id": "clay", "label": "Clay animation"},
    {"id": "minimalist", "label": "Minimalist"},
    {"id": "futuristic", "label": "Futuristic"},
    {"id": "fantasy", "label": "Fantasy"},
]

STORYTELLING_STYLES: list[dict] = [
    {"id": "comedy", "label": "Comedy"},
    {"id": "adventure", "label": "Adventure"},
    {"id": "educational", "label": "Educational"},
    {"id": "mystery", "label": "Mystery"},
    {"id": "emotional", "label": "Emotional"},
    {"id": "suspense", "label": "Suspense"},
    {"id": "inspirational", "label": "Inspirational"},
    {"id": "informative", "label": "Informative"},
    {"id": "twist", "label": "Unexpected twist"},
    {"id": "interactive", "label": "Interactive storytelling"},
]

MUSIC_MOODS: list[dict] = [
    {"id": "auto", "label": "Match the story"},
    {"id": "upbeat", "label": "Upbeat"},
    {"id": "calm", "label": "Calm"},
    {"id": "epic", "label": "Epic"},
    {"id": "mysterious", "label": "Mysterious"},
    {"id": "playful", "label": "Playful"},
    {"id": "none", "label": "No music"},
]

FORMATS: list[dict] = [
    {"id": "short", "label": "YouTube Shorts (20–60s)"},
    {"id": "long", "label": "Long-form video", "hint": "Stored as a preference. The current renderer produces Shorts only."},
]

ASPECT_RATIOS: list[dict] = [
    {"id": "9:16", "label": "9:16 vertical"},
    {"id": "16:9", "label": "16:9 landscape"},
    {"id": "1:1", "label": "1:1 square"},
]

STYLE_TO_VIDEO_TYPE = {item["id"]: item["video_type"] for item in PRODUCTION_STYLES}
VIDEO_TYPE_TO_STYLE = {
    "image_based": "image_story",
    "2d_animated": "animation_2d",
    "3d_animated": "animation_3d",
    "cartoon": "cartoon",
    "motion_graphics": "motion_graphics",
    "image_to_video": "cinematic",
    "hybrid": "mixed_media",
    "block_world": "block_world",
    "auto": "auto",
}


def ids(options: list[dict]) -> set[str]:
    return {item["id"] for item in options}


def label(options: list[dict], value: str | None) -> str:
    for item in options:
        if item["id"] == value:
            return item["label"]
    return (value or "").replace("_", " ")


def all_options() -> dict:
    return {
        "production_styles": PRODUCTION_STYLES,
        "character_types": CHARACTER_TYPES,
        "visual_styles": VISUAL_STYLES,
        "storytelling_styles": STORYTELLING_STYLES,
        "music_moods": MUSIC_MOODS,
        "formats": FORMATS,
        "aspect_ratios": ASPECT_RATIOS,
        "languages": [{"id": "en", "label": "English"}, {"id": "hi", "label": "Hindi"}],
    }
