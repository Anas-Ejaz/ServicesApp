import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core.rate_limit import SlidingWindowRateLimiter, login_limiter
from app.core.security import (
    decode_access_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.models import RefreshToken, User

PASSWORD = "correct-horse-9"


@pytest.fixture(autouse=True)
def _clear_login_limiter():
    login_limiter.clear()
    yield
    login_limiter.clear()


def unique_phone() -> str:
    return f"03{uuid.uuid4().int % 10**9:09d}"


def register(client, phone=None, role="customer", password=PASSWORD, name="Test User"):
    phone = phone or unique_phone()
    response = client.post(
        "/auth/register",
        json={"name": name, "phone": phone, "password": password, "role": role},
    )
    return response, phone


def test_register_customer_returns_tokens_and_hashes_password(client, db_session):
    response, phone = register(client)

    assert response.status_code == 201
    body = response.json()
    assert body["role"] == "customer"
    assert body["token_type"] == "bearer"
    assert body["expires_in"] > 0
    assert body["phone"] == phone
    assert body["name"] == "Test User"
    assert body["refresh_token"]
    payload = decode_access_token(body["access_token"])
    assert payload["sub"] == body["user_id"]
    assert payload["role"] == "customer"

    user = db_session.scalar(select(User).where(User.phone == phone))
    assert user is not None
    assert user.password_hash != PASSWORD
    assert user.password_hash.startswith("$argon2")
    assert verify_password(user.password_hash, PASSWORD)


def test_register_worker_role(client):
    response, _ = register(client, role="worker")

    assert response.status_code == 201
    assert response.json()["role"] == "worker"


def test_public_registration_cannot_create_admin(client, db_session):
    phone = unique_phone()
    response, _ = register(client, phone=phone, role="admin")

    assert response.status_code == 422
    assert db_session.scalar(select(User).where(User.phone == phone)) is None


def test_register_duplicate_phone_returns_409(client):
    first, phone = register(client)
    assert first.status_code == 201

    second, _ = register(client, phone=phone)
    assert second.status_code == 409

    # Same number written as +92... is normalized and still a duplicate.
    third, _ = register(client, phone="+92" + phone[1:])
    assert third.status_code == 409


def test_phone_is_normalized_for_register_and_login(client):
    response, _ = register(client, phone="+923001239876")

    assert response.status_code == 201
    assert response.json()["phone"] == "03001239876"

    login = client.post(
        "/auth/login", json={"phone": "0300 123 9876", "password": PASSWORD}
    )
    assert login.status_code == 200
    assert login.json()["role"] == "customer"


def test_register_validates_input(client):
    bad_role, _ = register(client, role="owner")
    assert bad_role.status_code == 422

    short_password, _ = register(client, password="short")
    assert short_password.status_code == 422

    bad_phone = client.post(
        "/auth/register",
        json={
            "name": "Bad Phone",
            "phone": "12345",
            "password": PASSWORD,
            "role": "customer",
        },
    )
    assert bad_phone.status_code == 422

    blank_name = client.post(
        "/auth/register",
        json={
            "name": "   ",
            "phone": unique_phone(),
            "password": PASSWORD,
            "role": "customer",
        },
    )
    assert blank_name.status_code == 422


def test_login_success_and_failures(client):
    register_response, phone = register(client)
    user_id = register_response.json()["user_id"]

    login = client.post("/auth/login", json={"phone": phone, "password": PASSWORD})
    assert login.status_code == 200
    body = login.json()
    assert body["user_id"] == user_id
    assert body["role"] == "customer"
    assert body["access_token"]
    assert body["refresh_token"]

    wrong = client.post("/auth/login", json={"phone": phone, "password": "wrong-pass"})
    assert wrong.status_code == 401

    unknown = client.post(
        "/auth/login", json={"phone": unique_phone(), "password": PASSWORD}
    )
    assert unknown.status_code == 401


def test_blocked_user_cannot_login_or_refresh(client, db_session):
    response, phone = register(client)
    user = db_session.scalar(select(User).where(User.phone == phone))
    refresh_token = response.json()["refresh_token"]

    user.blocked = True
    db_session.commit()

    login = client.post("/auth/login", json={"phone": phone, "password": PASSWORD})
    assert login.status_code == 403

    refresh = client.post("/auth/refresh", json={"refresh_token": refresh_token})
    assert refresh.status_code == 403


def test_managed_worker_cannot_login_or_refresh(client, db_session):
    phone = unique_phone()
    user = User(
        name="Keypad Worker",
        phone=phone,
        password_hash=hash_password(PASSWORD),
        role="worker",
        managed_by_admin=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    raw_refresh = "managed-worker-refresh-token"
    db_session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_refresh_token(raw_refresh),
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
    )
    db_session.commit()

    login = client.post("/auth/login", json={"phone": phone, "password": PASSWORD})
    assert login.status_code == 403
    assert "managed" in login.json()["detail"].lower()

    refresh = client.post("/auth/refresh", json={"refresh_token": raw_refresh})
    assert refresh.status_code == 403


def test_refresh_rotates_tokens_and_old_token_is_rejected(client):
    _, phone = register(client)
    login = client.post("/auth/login", json={"phone": phone, "password": PASSWORD})
    old_refresh = login.json()["refresh_token"]

    refreshed = client.post("/auth/refresh", json={"refresh_token": old_refresh})
    assert refreshed.status_code == 200
    body = refreshed.json()
    assert body["refresh_token"] != old_refresh
    assert body["access_token"]
    assert body["role"] == "customer"

    reused = client.post("/auth/refresh", json={"refresh_token": old_refresh})
    assert reused.status_code == 401

    second = client.post("/auth/refresh", json={"refresh_token": body["refresh_token"]})
    assert second.status_code == 200


def test_expired_refresh_token_is_rejected(client, db_session):
    response, phone = register(client)
    user = db_session.scalar(select(User).where(User.phone == phone))
    raw = "expired-refresh-token"
    db_session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_refresh_token(raw),
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
    )
    db_session.commit()

    refreshed = client.post("/auth/refresh", json={"refresh_token": raw})
    assert refreshed.status_code == 401

    unknown = client.post("/auth/refresh", json={"refresh_token": "never-issued"})
    assert unknown.status_code == 401


def test_logout_revokes_refresh_token_idempotently(client):
    _, phone = register(client)
    login = client.post("/auth/login", json={"phone": phone, "password": PASSWORD})
    refresh_token = login.json()["refresh_token"]

    logout = client.post("/auth/logout", json={"refresh_token": refresh_token})
    assert logout.status_code == 200
    assert logout.json() == {"detail": "Logged out"}

    refresh = client.post("/auth/refresh", json={"refresh_token": refresh_token})
    assert refresh.status_code == 401

    logout_again = client.post("/auth/logout", json={"refresh_token": refresh_token})
    assert logout_again.status_code == 200

    logout_unknown = client.post("/auth/logout", json={"refresh_token": "unknown-token"})
    assert logout_unknown.status_code == 200


def test_login_rate_limit_blocks_after_failures(client):
    _, phone = register(client)
    for _ in range(login_limiter.max_attempts):
        attempt = client.post(
            "/auth/login", json={"phone": phone, "password": "wrong-password"}
        )
        assert attempt.status_code == 401

    blocked = client.post("/auth/login", json={"phone": phone, "password": PASSWORD})
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0
    assert "too many" in blocked.json()["detail"].lower()


def test_successful_login_clears_rate_limit_counter(client):
    _, phone = register(client)
    for _ in range(2):
        assert (
            client.post("/auth/login", json={"phone": phone, "password": "wrong"}).status_code
            == 401
        )
    assert (
        client.post("/auth/login", json={"phone": phone, "password": PASSWORD}).status_code
        == 200
    )
    for _ in range(login_limiter.max_attempts - 1):
        assert (
            client.post("/auth/login", json={"phone": phone, "password": "wrong"}).status_code
            == 401
        )


def test_sliding_window_limiter_uses_clock_and_expires_entries():
    now = [0.0]
    limiter = SlidingWindowRateLimiter(2, 10, clock=lambda: now[0])

    assert limiter.retry_after("k") == 0
    limiter.record_failure("k")
    assert limiter.retry_after("k") == 0
    limiter.record_failure("k")
    assert limiter.retry_after("k") == 10

    now[0] = 5.0
    assert limiter.retry_after("k") == 5

    now[0] = 10.0
    assert limiter.retry_after("k") == 0
    limiter.record_failure("k")
    assert limiter.retry_after("k") == 0


def test_create_admin_script_function_and_cli(client, db_session, monkeypatch, capsys):
    from scripts.create_admin import create_admin, main

    phone = unique_phone()
    admin = create_admin(db_session, "Admin Person", phone, "strong-admin-password-1")
    assert admin.role == "admin"
    assert verify_password(admin.password_hash, "strong-admin-password-1")

    with pytest.raises(ValueError):
        create_admin(db_session, "Dup", phone, "strong-admin-password-1")
    with pytest.raises(ValueError):
        create_admin(db_session, "Short", unique_phone(), "short")
    with pytest.raises(ValueError):
        create_admin(db_session, "Bad Phone", "123", "strong-admin-password-1")

    login = client.post(
        "/auth/login", json={"phone": phone, "password": "strong-admin-password-1"}
    )
    assert login.status_code == 200
    assert login.json()["role"] == "admin"

    cli_phone = unique_phone()
    monkeypatch.setenv("ADMIN_PASSWORD", "another-strong-admin-pass")
    exit_code = main(["--name", "CLI Admin", "--phone", cli_phone])
    assert exit_code == 0
    output = capsys.readouterr()
    assert "another-strong-admin-pass" not in output.out
    assert cli_phone in output.out

    created = db_session.scalar(select(User).where(User.phone == cli_phone))
    assert created is not None
    assert created.role == "admin"
