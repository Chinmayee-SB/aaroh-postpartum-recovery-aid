"""App settings, loaded from `.env` with pydantic-settings.

Every API key is optional so the app starts without them (Phase 1 needs none).
Never log or print these values.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_ignore_empty=True,  # GEMINI_MODEL= (blank) keeps the default
    )

    # External services (all optional until the phase that needs them).
    # SecretStr keeps them out of reprs and logs.
    gemini_api_key: SecretStr | None = None

    # WhatsApp: Meta's WhatsApp Cloud API (app/channels/whatsapp.py). The free test
    # number on "API Setup" can message up to 5 verified numbers.
    meta_wa_token: SecretStr | None = None  # access token (temporary 24 h, or a system-user token)
    meta_wa_phone_number_id: str | None = None  # "Phone number ID" on API Setup, not the number
    meta_app_secret: SecretStr | None = None  # checks the X-Hub-Signature-256 on webhooks
    meta_wa_verify_token: SecretStr | None = None  # any word; typed again in Meta's webhook setup
    meta_graph_version: str = "v25.0"  # as shown on API Setup (Dec 2026)

    # Gemini model (override in .env with GEMINI_MODEL=...)
    gemini_model: str = "gemini-3.1-flash-lite"  # honours temperature 0; see app/llm.py
    # Discharge paper reading only: tried when the main model fails (e.g. 503 "high demand").
    # Also honours temperature 0. Free tier is ~20 requests/day, one per discharge.
    # Override with GEMINI_PAPERS_FALLBACK_MODEL; set it equal to GEMINI_MODEL to turn it off.
    gemini_papers_fallback_model: str | None = "gemini-3.5-flash"

    # Speech-to-text (app/pipelines/asr.py): Gemini audio.
    asr_max_seconds: int = 120  # longer voice notes are cut here

    # Local storage
    database_url: str = f"sqlite:///{BASE_DIR / 'aaroh.db'}"
    # LangGraph conversation memory: its own file, apart from the app DB
    memory_db_path: Path = BASE_DIR / "aaroh_memory.db"
    uploads_dir: Path = BASE_DIR / "data" / "uploads"
    reports_dir: Path = BASE_DIR / "data" / "reports"  # generated PDFs (never committed)

    # Channel for a mother who has never messaged ("simulator" | "whatsapp"). A mother's
    # own channel is set from where she last wrote from.
    default_channel: str = "simulator"

    # Scheduler (APScheduler 3.x, one process). Tests turn it off.
    scheduler_enabled: bool = True
    max_daily_messages: int = 3  # service-started messages per day; safety messages excluded

    # Mothers are in India; all schedule times are IST.
    timezone: str = "Asia/Kolkata"


@lru_cache
def get_settings() -> Settings:
    return Settings()
