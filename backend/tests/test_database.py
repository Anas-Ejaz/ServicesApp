import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import Text, inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.database import engine
from app.models import Base, Job, Service, User, Worker

EXPECTED_TABLES = {
    "users",
    "services",
    "workers",
    "jobs",
    "wallet_entries",
    "topup_requests",
    "point_entries",
    "reviews",
    "device_tokens",
    "worker_documents",
    "job_photos",
    "refresh_tokens",
    "admin_actions",
}

EXPECTED_SERVICES = {
    "electrician": "الیکٹریشن",
    "plumber": "پلمبر",
    "carpenter": "بڑھئی",
    "painter": "پینٹر",
}

PKT = timezone(timedelta(hours=5))


def _new_user(role: str) -> User:
    return User(
        id=uuid.uuid4(),
        name=f"Test {role}",
        phone=f"03{uuid.uuid4().int % 10**9:09d}",
        password_hash="not-a-real-hash",
        role=role,
    )


def test_metadata_contains_all_tables():
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_migration_creates_all_tables(migrated_database):
    tables = set(inspect(engine).get_table_names())
    assert EXPECTED_TABLES.issubset(tables)


def test_services_are_seeded(migrated_database):
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT name_en, name_ur, active FROM services")
        ).all()

    seeded = {name_en: name_ur for name_en, name_ur, _ in rows}
    assert seeded == EXPECTED_SERVICES
    assert all(active for _, _, active in rows)


def test_topup_requests_has_screenshot_path(migrated_database):
    columns = {column["name"]: column for column in inspect(engine).get_columns("topup_requests")}

    assert "screenshot_path" in columns
    assert isinstance(columns["screenshot_path"]["type"], Text)
    assert columns["screenshot_path"]["nullable"] is True


def test_users_has_managed_by_admin_flag(migrated_database):
    columns = {column["name"]: column for column in inspect(engine).get_columns("users")}

    assert "managed_by_admin" in columns
    assert columns["managed_by_admin"]["nullable"] is False
    assert columns["managed_by_admin"]["default"] is not None


def test_jobs_has_extension_clash_flag(migrated_database):
    columns = {column["name"]: column for column in inspect(engine).get_columns("jobs")}

    assert "extension_clash" in columns
    assert columns["extension_clash"]["nullable"] is False
    assert columns["extension_clash"]["default"] is not None


def test_busy_range_function_is_immutable(migrated_database):
    with engine.connect() as connection:
        volatility = connection.execute(
            text(
                """
                SELECT p.provolatile
                FROM pg_proc p
                JOIN pg_namespace n ON n.oid = p.pronamespace
                WHERE p.proname = 'busy_range'
                  AND n.nspname = 'public'
                """
            )
        ).scalar_one()

    assert volatility == "i"


def test_no_overlap_rejects_1115_and_allows_1130(migrated_database):
    from sqlalchemy.orm import Session

    day = datetime(2026, 12, 28, tzinfo=PKT)
    user_customer = _new_user("customer")
    user_worker = _new_user("worker")

    with Session(engine) as session:
        service_id = session.query(Service.id).order_by(Service.id).first()[0]
        worker = Worker(
            user_id=user_worker.id,
            service_id=service_id,
            area="Test area",
            lat=31.5204,
            lng=74.3587,
            inspection_fee=200,
        )
        session.add_all([user_customer, user_worker, worker])
        session.commit()

        first_job = Job(
            id=uuid.uuid4(),
            customer_id=user_customer.id,
            worker_id=user_worker.id,
            status="accepted",
            description="First job",
            address="Test address 1",
            inspection_fee=200,
            expires_at=day + timedelta(minutes=10),
            starts_at=day.replace(hour=10, minute=0),
            ends_at=day.replace(hour=11, minute=0),
        )
        session.add(first_job)
        session.commit()

        too_close = Job(
            id=uuid.uuid4(),
            customer_id=user_customer.id,
            worker_id=user_worker.id,
            status="accepted",
            description="Starts 15 minutes after first job ends",
            address="Test address 2",
            inspection_fee=200,
            expires_at=day + timedelta(minutes=10),
            starts_at=day.replace(hour=11, minute=15),
            ends_at=day.replace(hour=12, minute=15),
        )
        session.add(too_close)
        with pytest.raises(IntegrityError) as exc_info:
            session.commit()
        assert "no_overlap" in str(exc_info.value).lower()
        session.rollback()

        allowed = Job(
            id=uuid.uuid4(),
            customer_id=user_customer.id,
            worker_id=user_worker.id,
            status="accepted",
            description="Starts after the 30 minute travel gap",
            address="Test address 3",
            inspection_fee=200,
            expires_at=day + timedelta(minutes=10),
            starts_at=day.replace(hour=11, minute=30),
            ends_at=day.replace(hour=12, minute=30),
        )
        session.add(allowed)
        session.commit()

        assert session.get(Job, allowed.id) is not None


def test_no_overlap_ignores_requested_jobs(migrated_database):
    from sqlalchemy.orm import Session

    day = datetime(2026, 12, 29, tzinfo=PKT)
    user_customer = _new_user("customer")
    user_worker = _new_user("worker")

    with Session(engine) as session:
        service_id = session.query(Service.id).order_by(Service.id).first()[0]
        session.add_all(
            [
                user_customer,
                user_worker,
                Worker(
                    user_id=user_worker.id,
                    service_id=service_id,
                    area="Test area",
                    lat=31.5204,
                    lng=74.3587,
                    inspection_fee=200,
                ),
            ]
        )
        session.commit()

        accepted = Job(
            id=uuid.uuid4(),
            customer_id=user_customer.id,
            worker_id=user_worker.id,
            status="accepted",
            description="Accepted job",
            address="Test address",
            inspection_fee=200,
            expires_at=day + timedelta(minutes=10),
            starts_at=day.replace(hour=10, minute=0),
            ends_at=day.replace(hour=11, minute=0),
        )
        requested = Job(
            id=uuid.uuid4(),
            customer_id=user_customer.id,
            worker_id=user_worker.id,
            status="requested",
            description="Unanswered request at the same time",
            address="Test address",
            inspection_fee=200,
            expires_at=day + timedelta(minutes=10),
            starts_at=day.replace(hour=10, minute=0),
            ends_at=day.replace(hour=11, minute=0),
        )
        session.add_all([accepted, requested])
        session.commit()

        assert session.get(Job, requested.id) is not None


def test_extension_clash_flag_allows_flagged_overlap(migrated_database):
    from sqlalchemy.orm import Session

    day = datetime(2026, 12, 30, tzinfo=PKT)
    user_customer = _new_user("customer")
    user_worker = _new_user("worker")

    with Session(engine) as session:
        service_id = session.query(Service.id).order_by(Service.id).first()[0]
        session.add_all(
            [
                user_customer,
                user_worker,
                Worker(
                    user_id=user_worker.id,
                    service_id=service_id,
                    area="Test area",
                    lat=31.5204,
                    lng=74.3587,
                    inspection_fee=200,
                ),
            ]
        )
        session.commit()

        first_job = Job(
            id=uuid.uuid4(),
            customer_id=user_customer.id,
            worker_id=user_worker.id,
            status="accepted",
            description="Job being extended",
            address="Test address 1",
            inspection_fee=200,
            expires_at=day + timedelta(minutes=10),
            starts_at=day.replace(hour=10, minute=0),
            ends_at=day.replace(hour=11, minute=0),
        )
        next_job = Job(
            id=uuid.uuid4(),
            customer_id=user_customer.id,
            worker_id=user_worker.id,
            status="accepted",
            description="Next booked job",
            address="Test address 2",
            inspection_fee=200,
            expires_at=day + timedelta(minutes=10),
            starts_at=day.replace(hour=11, minute=30),
            ends_at=day.replace(hour=12, minute=30),
        )
        session.add_all([first_job, next_job])
        session.commit()

        # A normal extension into the next job is blocked by no_overlap.
        first_job.ends_at = day.replace(hour=12, minute=0)
        with pytest.raises(IntegrityError) as exc_info:
            session.commit()
        assert "no_overlap" in str(exc_info.value).lower()
        session.rollback()

        # A flagged extension clash is allowed for admin review.
        first_job = session.get(Job, first_job.id)
        assert first_job is not None
        first_job.ends_at = day.replace(hour=12, minute=0)
        first_job.extension_clash = True
        session.commit()

        stored = session.get(Job, first_job.id)
        assert stored is not None
        assert stored.extension_clash is True
        assert stored.ends_at == day.replace(hour=12, minute=0)
