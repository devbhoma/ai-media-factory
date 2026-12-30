from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]
VENDORED_FFMPEG = ROOT / "tools" / "vendor" / "ffmpeg" / "ffmpeg"
VENDORED_FFPROBE = ROOT / "tools" / "vendor" / "ffmpeg" / "ffprobe"
VENDORED_ESPEAK = ROOT / "tools" / "vendor" / "espeak" / "usr" / "bin" / "espeak-ng"
VENDORED_ESPEAK_DATA = (
    ROOT / "tools" / "vendor" / "espeak" / "usr" / "lib" / "x86_64-linux-gnu" / "espeak-ng-data"
)
VENDORED_ESPEAK_LIB = ROOT / "tools" / "vendor" / "espeak" / "usr" / "lib" / "x86_64-linux-gnu"


def _first_existing(configured: str, vendored: Path, fallback: str) -> str:
    if configured:
        return configured
    if vendored.exists():
        return str(vendored)
    return fallback


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(ROOT / ".env"), str(ROOT / "backend" / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    database_url: str = "postgresql+psycopg://media:media@localhost:5432/media_factory"
    redis_url: str = "redis://localhost:6379/0"
    auth_secret: str = "dev-only-change-me"
    # Encrypts stored OAuth tokens and API keys. Falls back to AUTH_SECRET; changing it disconnects accounts.
    encryption_key: str = ""
    invitation_ttl_hours: int = 72
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    storage_root: str = ""
    # Mount point of an external drive that holds storage (e.g. /Volumes/MediaSSD). When set,
    # renders refuse to start unless it is mounted, so files never land on the internal disk.
    storage_volume: str = ""
    min_free_storage_gb: float = 5.0
    render_cache_enabled: bool = True
    cache_max_age_days: int = 21
    # The local text AI (Ollama) leaves its prompt cache behind, more than 10 GB on a busy day. Older files are deleted.
    ollama_cache_max_age_hours: int = 6
    work_dir_max_age_hours: int = 24
    # Local AI models (Kokoro voice, Whisper alignment). Defaults to <storage>/models.
    models_dir: str = ""
    kokoro_model: str = ""
    kokoro_voices: str = ""
    # Word timings: auto (Whisper when installed, else estimate), estimate, mlx, faster_whisper
    alignment_engine: str = "auto"
    whisper_model: str = "small"
    # Enhanced pipeline narration pace multiplier (1.0 = provider default)
    narration_pace: float = 1.06
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    openai_image_model: str = "gpt-image-1"
    gemini_api_key: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    gemini_model: str = "gemini-3.5-flash-lite"
    # Creative writing (story briefs, series, topic ideas, the script's spoken lines) uses a stronger model;
    # structured JSON (scene data, reviews, repairs) keeps the fast one. Empty = same as the model above.
    gemini_story_model: str = "gemini-3.5-flash"
    openai_story_model: str = ""
    # Scripts in two steps: the story model writes the words, the default model turns them into scene data.
    script_two_step: bool = True
    gemini_image_model: str = "gemini-2.5-flash-image"
    hindi_voice: str = "hi-IN-SwaraNeural"
    caption_font: str = ""  # font file for burned-in word captions; empty = first installed Devanagari font
    azure_speech_key: str = ""
    azure_speech_region: str = ""
    azure_speech_en_voice: str = "en-IN-NeerjaNeural"
    azure_speech_hi_voice: str = "hi-IN-SwaraNeural"
    azure_speech_cost_per_million_chars: float = 0
    youtube_api_key: str = ""
    youtube_client_id: str = ""
    youtube_client_secret: str = ""
    youtube_redirect_uri: str = "http://localhost:8000/api/youtube/oauth/callback"
    # Facebook and Instagram: one Meta app for both (docs/facebook-instagram.md).
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_config_id: str = ""  # only for "Facebook Login for Business"
    meta_redirect_uri: str = "http://localhost:8000/api/meta/oauth/callback"
    meta_api_version: str = "v27.0"
    frontend_origin: str = "http://localhost:3000"
    run_jobs_inline: bool = True
    # With RUN_JOBS_INLINE the API also runs the daily schedule (analytics, research, autopilot, cleanup)
    # unless Celery beat is used. Set false to run no periodic jobs at all.
    inline_scheduler: bool = True
    # Who does the background work with RUN_JOBS_INLINE: "auto" = the separate worker (`make worker`) when it is
    # running, else this web server; "off" = the old way, straight after each request and invisible to the Control room.
    work_queue: str = "auto"
    # Small lock files that show which worker is alive. Default: .run in the project folder.
    run_dir: str = ""
    # Google ends the YouTube sign-in of an app in "Testing" after this many days; 0 = it does not end.
    youtube_signin_days: int = 7
    research_fixtures: bool = False
    # Language for a newly created channel (Hindi first; English and others can be chosen per channel or per idea).
    default_channel_language: str = "hi"
    # Minimum published videos before a pattern (topic, category, format) is trusted for decisions.
    pattern_min_videos: int = 4
    # YouTube Data API quota per Google Cloud project per day (shared units, and a separate daily upload count).
    youtube_daily_quota: int = 10000
    youtube_daily_uploads: int = 100
    # After a video is published, drop its intermediate audio and scene images after this many days.
    published_asset_retention_days: int = 14
    # Days a public video stays on disk after its Drive backup is confirmed.
    local_video_keep_days: int = 1
    # Days the video of a rejected episode stays on disk before it is deleted (no backup).
    rejected_video_keep_days: int = 7
    # Hard ceilings for Celery tasks (seconds); the sweeper recovers anything that dies silently.
    render_task_time_limit_s: int = 5400  # about 30 local pictures can take 20-60 minutes
    llm_task_time_limit_s: int = 1200
    llm_input_cost_per_million: float = 0.15
    llm_output_cost_per_million: float = 0.60
    # Gemini rates (USD per million tokens). Empty = the price table in app/integrations/prices.py.
    # Set both to 0 while you stay on the free tier.
    gemini_input_cost_per_million: float | None = None
    # Rates for the story model when it differs from the default model (empty = as above).
    gemini_story_input_cost_per_million: float | None = None
    gemini_story_output_cost_per_million: float | None = None
    gemini_output_cost_per_million: float | None = None
    # Per picture, for image models missing from the price table (OpenAI).
    image_cost_usd: float = 0.02
    # Local pictures (FLUX.2 Klein 4B via mflux; `make local-images`). Used by image_provider "local", and as the
    # free fallback of "illustrated" before the online service.
    local_images_enabled: bool = True
    local_image_python: str = ""  # default: tools/vendor/mflux-venv/bin/python
    local_image_model: str = "flux2-klein-4b"
    local_image_quantize: int = 4  # 4-bit: same look in tests, about half the memory of 8-bit
    local_image_model_path: str = ""  # default: tools/vendor/models/<model>-q<bits> when saved (make local-images)
    local_image_long_side: int = 1024  # drawn at 576x1024 for Shorts and upscaled; 1344 swaps on a 16 GB Mac
    local_image_steps: int = 4
    local_image_timeout_s: int = 300
    local_image_load_timeout_s: int = 900
    # Local text model through Ollama (`make ollama`). Which tasks use it is set per channel (AI models in Settings).
    local_llm_enabled: bool = True
    local_llm_url: str = "http://127.0.0.1:11434"
    local_llm_model: str = "gemma4:12b"
    local_llm_context: int = 16384
    local_llm_timeout_s: int = 900
    # "Local first": below this much available memory the picture goes to Gemini instead of making the Mac swap.
    local_image_min_free_gb: float = 6.0
    # One large local model at a time across all processes: unload after this idle time; how long others wait.
    local_model_idle_s: int = 90
    gpu_wait_s: int = 900
    gpu_lock_path: str = ""  # default: a file in the system temp folder
    ffmpeg_bin: str = ""
    ffprobe_bin: str = ""
    # H.264 encoder: auto = h264_videotoolbox on a Mac when FFmpeg has it, otherwise libx264.
    video_encoder: str = "auto"
    # Nightly database backup into <storage>/backups.
    backup_keep: int = 14
    backup_docker_container: str = ""
    pg_dump_bin: str = ""
    # Picture check: a vision model looks at one frame per scene (needs GEMINI_API_KEY).
    vision_qc_enabled: bool = True
    vision_qc_model: str = ""  # empty = GEMINI_MODEL
    vision_qc_min_score: int = 60
    vision_qc_max_repaints: int = 1
    cinematic_max_redraws: int = 6  # per video: shots redrawn after failing their picture check
    # Meaning-based duplicate detection (needs GEMINI_API_KEY; falls back to word similarity).
    embedding_model: str = "gemini-embedding-001"
    # Cast sprite sets: image cost estimate per variant is IMAGE_COST_USD.
    sprite_background_key: bool = True
    # Hero shots: up to N early scenes get real motion from Gemini Omni image-to-video (0 = off). Paid per second;
    # check the current rate on the Gemini pricing page and set HERO_SHOT_COST_PER_SECOND to it.
    hero_shots: int = 0
    hero_shot_model: str = "gemini-omni-1.2-flash"
    hero_shot_resolution: str = "720p"
    hero_shot_cost_per_second: float = 0.07
    hero_shot_budget_usd: float = 1.50
    hero_shot_timeout_s: int = 300
    # Send the title and description in the other language (Hindi <-> English) with each upload.
    publish_localizations: bool = True
    espeak_bin: str = ""
    espeak_data_path: str = ""
    piper_bin: str = "piper"
    piper_model: str = ""
    music_bed_path: str = ""
    # A new generated track per episode (key, tempo and chords from the episode); off = the shared mood library.
    music_per_episode: bool = True
    # Cinematic format: a new picture every ~2.5 s, a per-video look and per-video character designs.
    cinematic_shots: bool = True
    # Rotate the narrator per video through the tested native voices (Edge + Kokoro), avoiding the last two.
    narrator_rotation: bool = True
    font_path: str = ""
    ws_ticket_ttl_seconds: int = 60
    ws_heartbeat_timeout_seconds: int = 65
    ws_max_connections_per_user: int = 10
    ws_stream_maxlen: int = 200
    ws_stream_ttl_seconds: int = 900
    ws_max_inbound_bytes: int = 4096

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def storage_path(self) -> Path:
        if self.storage_root:
            return Path(self.storage_root)
        return ROOT / "storage"

    @property
    def run_path(self) -> Path:
        path = Path(self.run_dir) if self.run_dir else ROOT / ".run"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def models_path(self) -> Path:
        if self.models_dir:
            return Path(self.models_dir)
        return self.storage_path / "models"

    @property
    def resolved_ffmpeg(self) -> str:
        return _first_existing(self.ffmpeg_bin, VENDORED_FFMPEG, "ffmpeg")

    @property
    def resolved_ffprobe(self) -> str:
        return _first_existing(self.ffprobe_bin, VENDORED_FFPROBE, "ffprobe")

    @property
    def resolved_espeak(self) -> str:
        return _first_existing(self.espeak_bin, VENDORED_ESPEAK, "espeak-ng")

    @property
    def resolved_espeak_data(self) -> str:
        if self.espeak_data_path:
            return self.espeak_data_path
        if VENDORED_ESPEAK_DATA.exists():
            return str(VENDORED_ESPEAK_DATA)
        return ""

    @property
    def resolved_espeak_lib(self) -> str:
        if VENDORED_ESPEAK_LIB.exists():
            return str(VENDORED_ESPEAK_LIB)
        return ""


@lru_cache
def get_settings() -> Settings:
    return Settings()


def ensure_storage(root: Path | None = None) -> Path:
    path = root or get_settings().storage_path
    for name in ("scripts", "images", "audio", "rendered", "thumbnails", "music", "work"):
        (path / name).mkdir(parents=True, exist_ok=True)
    return path
