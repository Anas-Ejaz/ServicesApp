import pytest
from pydantic import ValidationError

from app.core.config import Settings, normalize_postgres_url

TEST_SECRET = "a" * 40


def _settings(**overrides) -> Settings:
    values = {
        "_env_file": None,
        "database_url": "postgresql+psycopg://user:pass@localhost:5432/services_test",
        "jwt_secret": TEST_SECRET,
    }
    values.update(overrides)
    return Settings(**values)


def test_remote_database_url_requires_ssl():
    with pytest.raises(ValidationError):
        _settings(
            database_url="postgresql+psycopg://user:pass@ep-example.neon.tech/neondb"
        )


def test_remote_database_url_with_ssl_is_accepted_and_normalized():
    settings = _settings(
        database_url="postgresql://user:pass@ep-example.neon.tech/neondb?sslmode=require"
    )

    assert settings.database_url == (
        "postgresql+psycopg://user:pass@ep-example.neon.tech/neondb?sslmode=require"
    )


def test_postgres_scheme_is_normalized():
    assert normalize_postgres_url(
        "postgres://user:pass@localhost:5432/services_test"
    ) == "postgresql+psycopg://user:pass@localhost:5432/services_test"


def test_non_postgres_url_is_rejected():
    with pytest.raises(ValueError):
        normalize_postgres_url("sqlite:///test.db")


def test_empty_database_url_is_rejected():
    with pytest.raises(ValueError):
        normalize_postgres_url("   ")


def test_jwt_secret_is_required_and_long_enough():
    with pytest.raises(ValidationError):
        _settings(jwt_secret="too-short")
    with pytest.raises(ValidationError):
        _settings(jwt_secret=None)


def test_auth_defaults():
    settings = _settings()

    assert settings.access_token_expire_minutes == 15
    assert settings.refresh_token_expire_days == 30
    assert settings.login_max_attempts == 5
    assert settings.login_window_seconds == 900
