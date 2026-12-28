import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_JWT_SECRET = "pytest-only-jwt-secret-0123456789abcdef0123456789"

_local_postgres = None


def _choose_test_database() -> str:
    global _local_postgres

    # Only an explicit shell variable can point tests at another database.
    # backend/.env is never used for tests, so tests cannot touch the Neon live DB.
    explicit = os.environ.get("TEST_DATABASE_URL", "").strip()
    shell_live = os.environ.get("DATABASE_URL", "").strip()
    if explicit:
        if shell_live and explicit == shell_live:
            raise RuntimeError(
                "TEST_DATABASE_URL must not be the same as DATABASE_URL (live database)."
            )
        return explicit

    from tests.local_postgres import LocalPostgres

    _local_postgres = LocalPostgres()
    return _local_postgres.start()


_test_database_url = _choose_test_database()
os.environ["DATABASE_URL"] = _test_database_url
os.environ["TEST_DATABASE_URL"] = _test_database_url
os.environ["ENVIRONMENT"] = "test"
os.environ["JWT_SECRET"] = TEST_JWT_SECRET


def pytest_sessionfinish(session, exitstatus) -> None:
    global _local_postgres
    if _local_postgres is not None:
        _local_postgres.stop()
        _local_postgres = None


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    """Recreate the schema in the test database using Alembic before tests run."""
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError

    from app.core.database import engine

    try:
        with engine.connect() as connection:
            has_version_table = connection.execute(
                text("SELECT to_regclass('public.alembic_version')")
            ).scalar()
    except OperationalError as exc:
        pytest.fail(
            "Tests need a PostgreSQL test database (temporary local cluster or "
            f"TEST_DATABASE_URL); connection failed: {exc.__class__.__name__}"
        )

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    if has_version_table:
        command.downgrade(config, "base")
    command.upgrade(config, "head")
    yield


@pytest.fixture()
def client() -> TestClient:
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def db_session():
    from app.core.database import SessionLocal

    with SessionLocal() as session:
        yield session
