"""Machine-specific paths from .env (never printed or committed)."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from .config import PROJECT_ROOT


class EnvSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    chrome_profile_dir: Path = Field(
        default=PROJECT_ROOT / "chrome-profile", alias="SAPO_CHROME_PROFILE_DIR"
    )
    google_service_account_file: Path | None = Field(
        default=None, alias="GOOGLE_SERVICE_ACCOUNT_FILE"
    )
    db_path: Path = Field(default=PROJECT_ROOT / "data" / "app.db", alias="SAPO_DB_PATH")


def load_env() -> EnvSettings:
    return EnvSettings()
