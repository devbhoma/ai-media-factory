"""The text jobs a channel can send to the cloud or to the model on this Mac."""

CLOUD_ONLY, CLOUD_FIRST, LOCAL_FIRST, LOCAL_ONLY = "cloud_only", "cloud_first", "local_first", "local_only"
MODES = {
    CLOUD_ONLY: "Cloud only",
    CLOUD_FIRST: "Cloud, this Mac as backup",
    LOCAL_FIRST: "This Mac, cloud as backup",
    LOCAL_ONLY: "This Mac only",
}
TASKS = {
    "story": "Stories",
    "series": "Series ideas and episode topics",
    "script.write": "Script lines",
    "script.scenes": "Scene data for scripts",
    "story.review": "Story review",
    "fact_check": "Fact check",
    "topic.suggest": "Topic ideas",
    "category": "Category ideas",
    "trend.angles": "Trend angles",
    "localize": "Title and description translation",
    "translate": "Hindi narration translation",
    "shot.moments": "Shot descriptions for the illustrator",
    "picture.check": "Checking finished pictures",
}
# Creative writing: uses the stronger cloud model.
STORY_TASKS = {"story", "series", "script.write"}


def clean_routes(value: dict | None) -> dict:
    """Only known tasks and modes; "cloud only" is the default and is not stored."""
    unknown = [key for key in (value or {}) if key not in TASKS]
    wrong = [mode for mode in (value or {}).values() if mode not in MODES]
    if unknown or wrong:
        raise ValueError(f"Unknown AI task or mode: {', '.join(map(str, unknown + wrong))}")
    return {task: mode for task, mode in (value or {}).items() if mode != CLOUD_ONLY}
