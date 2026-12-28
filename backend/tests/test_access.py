import uuid

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select

from app.core.dependencies import (
    get_current_user,
    require_admin,
    require_customer,
    require_owner,
    require_roles,
    require_worker,
)
from app.core.security import create_access_token, hash_password
from app.models import User


def _make_user(db, role="customer", blocked=False, managed=False) -> User:
    user = User(
        name=f"Access {role}",
        phone=f"03{uuid.uuid4().int % 10**9:09d}",
        password_hash=hash_password("password-123"),
        role=role,
        blocked=blocked,
        managed_by_admin=managed,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _creds(token: str) -> HTTPAuthorizationCredentials:
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


def test_missing_or_invalid_token_is_401(db_session):
    with pytest.raises(HTTPException) as exc:
        get_current_user(None, db_session)
    assert exc.value.status_code == 401

    with pytest.raises(HTTPException) as exc:
        get_current_user(_creds("not-a-real-token"), db_session)
    assert exc.value.status_code == 401


def test_valid_access_token_returns_user(db_session):
    user = _make_user(db_session)
    token = create_access_token(user.id, user.role)

    current = get_current_user(_creds(token), db_session)

    assert current.id == user.id
    assert current.role == "customer"


def test_expired_token_is_rejected(db_session):
    user = _make_user(db_session)
    token = create_access_token(user.id, user.role, expires_minutes=-1)

    with pytest.raises(HTTPException) as exc:
        get_current_user(_creds(token), db_session)
    assert exc.value.status_code == 401


def test_token_for_unknown_user_is_rejected(db_session):
    token = create_access_token(uuid.uuid4(), "customer")

    with pytest.raises(HTTPException) as exc:
        get_current_user(_creds(token), db_session)
    assert exc.value.status_code == 401


def test_blocked_user_is_rejected(db_session):
    user = _make_user(db_session, blocked=True)
    token = create_access_token(user.id, user.role)

    with pytest.raises(HTTPException) as exc:
        get_current_user(_creds(token), db_session)
    assert exc.value.status_code == 403


def test_managed_worker_cannot_use_access_token(db_session):
    user = _make_user(db_session, role="worker", managed=True)
    token = create_access_token(user.id, user.role)

    with pytest.raises(HTTPException) as exc:
        get_current_user(_creds(token), db_session)
    assert exc.value.status_code == 403


def test_role_dependency_allows_only_listed_roles(db_session):
    admin = _make_user(db_session, role="admin")
    customer = _make_user(db_session, role="customer")
    worker = _make_user(db_session, role="worker")

    assert require_admin(user=admin).id == admin.id
    assert require_customer(user=customer).id == customer.id
    assert require_worker(user=worker).id == worker.id

    with pytest.raises(HTTPException) as exc:
        require_admin(user=customer)
    assert exc.value.status_code == 403

    with pytest.raises(HTTPException) as exc:
        require_roles("worker", "admin")(user=customer)
    assert exc.value.status_code == 403


def test_token_role_claim_cannot_escalate_database_role(db_session):
    customer = _make_user(db_session, role="customer")
    forged_role_token = create_access_token(customer.id, "admin")

    current = get_current_user(_creds(forged_role_token), db_session)

    assert current.role == "customer"
    with pytest.raises(HTTPException) as exc:
        require_admin(user=current)
    assert exc.value.status_code == 403


def test_require_owner_only_allows_owner(db_session):
    owner = _make_user(db_session)
    other = _make_user(db_session)

    require_owner(owner, owner.id, "job")

    with pytest.raises(HTTPException) as exc:
        require_owner(other, owner.id, "job")
    assert exc.value.status_code == 403


def test_admin_script_helper_creates_admin(db_session):
    from scripts.create_admin import create_admin

    phone = f"03{uuid.uuid4().int % 10**9:09d}"
    admin = create_admin(db_session, "Super Admin", phone, "strong-admin-pass-123")

    stored = db_session.scalar(select(User).where(User.id == admin.id))
    assert stored is not None
    assert stored.role == "admin"
    assert stored.managed_by_admin is False
