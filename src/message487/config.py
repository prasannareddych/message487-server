"""
config.py — Application configuration loaded from environment variables.
"""

from __future__ import annotations

from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Auth ──────────────────────────────────────────────────────────────────
    api_key: str

    # ── Database ──────────────────────────────────────────────────────────────
    database_url: str

    # ── Server ────────────────────────────────────────────────────────────────
    env: str = "production"
    host: str = "127.0.0.1"
    port: int = 8487
    timezone: str = "UTC"

    # ── OTP ───────────────────────────────────────────────────────────────────
    otp_max_age_minutes: int = 10
    otp_auto_delete_minutes: int = 0

    # ── Retention ─────────────────────────────────────────────────────────────
    events_retention_days: int = 365

    # ── Request limits ────────────────────────────────────────────────────────
    max_body_size: int = 65_536  # 64 KB

    # ── Downstream Relay ──────────────────────────────────────────────────────
    relay_url: str = ""
    relay_timeout: float = 3.0
    relay_api_key: str = ""
    relay_headers: dict[str, str] = Field(default_factory=dict)

    @field_validator("api_key")
    @classmethod
    def api_key_must_not_be_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("API_KEY must not be empty")
        return v

    @field_validator("otp_max_age_minutes", "otp_auto_delete_minutes", "events_retention_days")
    @classmethod
    def non_negative_int(cls, v: int, info) -> int:
        if v < 0:
            raise ValueError(f"{info.field_name.upper()} must be >= 0")
        return v

    @field_validator("timezone")
    @classmethod
    def timezone_must_be_valid(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Invalid TIMEZONE {v!r}") from exc
        return v

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def is_dev(self) -> bool:
        return self.env.strip().lower() in {"dev", "development"}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached singleton Settings instance."""
    return Settings()
