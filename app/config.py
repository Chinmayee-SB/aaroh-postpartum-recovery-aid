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
    bhashini_user_id: SecretStr | None = None
    bhashini_api_key: SecretStr | None = None
    twilio_account_sid: SecretStr | None = None
    twilio_auth_token: SecretStr | None = None
    twilio_whatsapp_from: str | None = None

    # Gemini model (override in .env with GEMINI_MODEL=...)
    gemini_model: str = "gemini-3.1-flash-lite"  # honours temperature 0; see app/llm.py

    # Speech-to-text (app/pipelines/asr.py). Bhashini first when its keys are set,
    # Gemini audio as backup. The pipeline ID is MeitY's public ASR/NMT/TTS
    # pipeline; override with BHASHINI_PIPELINE_ID if ULCA shows a different one.
    bhashini_config_url: str = (
        "https://meity-auth.ulcacontrib.org/ulca/apis/v0/model/getModelsPipeline"
    )
    bhashini_pipeline_id: str = "64392f96daac500b55c543cd"
    asr_max_seconds: int = 120  # longer voice notes are cut here

    # Local storage
    database_url: str = f"sqlite:///{BASE_DIR / 'aaroh.db'}"
    # LangGraph conversation memory: its own file, apart from the app DB
    memory_db_path: Path = BASE_DIR / "aaroh_memory.db"
    uploads_dir: Path = BASE_DIR / "data" / "uploads"

    # Mothers are in India; all schedule times are IST.
    timezone: str = "Asia/Kolkata"


@lru_cache
def get_settings() -> Settings:
    return Settings()
