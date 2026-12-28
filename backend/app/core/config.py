from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
SSL_MODES = {"require", "verify-ca", "verify-full"}


def normalize_postgres_url(value: str) -> str:
    """Return a SQLAlchemy psycopg URL and enforce SSL for remote hosts."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("DATABASE_URL is required")

    value = value.strip()
    if value.startswith("postgres://"):
        value = "postgresql+psycopg://" + value[len("postgres://") :]
    elif value.startswith("postgresql://"):
        value = "postgresql+psycopg://" + value[len("postgresql://") :]

    parts = urlsplit(value)
    if parts.scheme != "postgresql+psycopg":
        raise ValueError("DATABASE_URL must be a PostgreSQL URL")
    if not parts.hostname:
        raise ValueError("DATABASE_URL must include a host")

    sslmode = (parse_qs(parts.query).get("sslmode") or [""])[0].lower()
    if parts.hostname.lower() not in LOCAL_HOSTS and sslmode not in SSL_MODES:
        raise ValueError("Remote DATABASE_URL must include sslmode=require (or verify-ca/verify-full)")

    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "ServicesApp"
    environment: str = "development"
    database_url: str
    test_database_url: str | None = None

    jwt_secret: str = Field(min_length=32, max_length=256)
    access_token_expire_minutes: int = Field(default=15, ge=1, le=1440)
    refresh_token_expire_days: int = Field(default=30, ge=1, le=365)
    login_max_attempts: int = Field(default=5, ge=1, le=100)
    login_window_seconds: int = Field(default=900, ge=1, le=86400)

    @field_validator("database_url", mode="before")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        return normalize_postgres_url(value)

    @field_validator("test_database_url", mode="before")
    @classmethod
    def validate_test_database_url(cls, value: str | None) -> str | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return normalize_postgres_url(value)

    @field_validator("jwt_secret", mode="before")
    @classmethod
    def strip_jwt_secret(cls, value: str) -> str:
        if isinstance(value, str):
            return value.strip()
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
