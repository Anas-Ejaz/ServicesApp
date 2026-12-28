from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.models import RefreshToken, User
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse


class AuthError(Exception):
    def __init__(self, detail: str, status_code: int = 401) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def _token_response(user: User, refresh_token: str) -> TokenResponse:
    settings = get_settings()
    return TokenResponse(
        access_token=create_access_token(user.id, user.role),
        refresh_token=refresh_token,
        expires_in=settings.access_token_expire_minutes * 60,
        role=user.role,
        user_id=user.id,
        name=user.name,
        phone=user.phone,
    )


def _add_refresh_token(db: Session, user_id, now: datetime) -> str:
    settings = get_settings()
    raw = generate_refresh_token()
    db.add(
        RefreshToken(
            user_id=user_id,
            token_hash=hash_refresh_token(raw),
            expires_at=now + timedelta(days=settings.refresh_token_expire_days),
        )
    )
    return raw


def register_user(db: Session, data: RegisterRequest) -> tuple[User, TokenResponse]:
    existing = db.scalar(select(User).where(User.phone == data.phone))
    if existing is not None:
        raise AuthError("Phone number is already registered", status_code=409)

    user = User(
        name=data.name,
        phone=data.phone,
        password_hash=hash_password(data.password),
        role=data.role,
        managed_by_admin=False,
    )
    db.add(user)
    try:
        db.flush()
        now = datetime.now(timezone.utc)
        refresh_raw = _add_refresh_token(db, user.id, now)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AuthError("Phone number is already registered", status_code=409) from exc

    return user, _token_response(user, refresh_raw)


def login_user(db: Session, data: LoginRequest) -> tuple[User, TokenResponse]:
    user = db.scalar(select(User).where(User.phone == data.phone))
    if user is None or not verify_password(user.password_hash, data.password):
        raise AuthError("Invalid phone number or password", status_code=401)
    if user.blocked:
        raise AuthError("Account is blocked", status_code=403)
    if user.managed_by_admin:
        raise AuthError(
            "This account is managed by admin and cannot log in", status_code=403
        )

    now = datetime.now(timezone.utc)
    refresh_raw = _add_refresh_token(db, user.id, now)
    db.commit()
    return user, _token_response(user, refresh_raw)


def refresh_session(db: Session, raw_refresh_token: str) -> tuple[User, TokenResponse]:
    now = datetime.now(timezone.utc)
    token_hash = hash_refresh_token(raw_refresh_token)
    row = db.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == token_hash)
        .with_for_update()
    )
    if row is None or row.revoked_at is not None or row.expires_at <= now:
        raise AuthError("Invalid or expired refresh token", status_code=401)

    user = db.get(User, row.user_id)
    if user is None:
        raise AuthError("Invalid or expired refresh token", status_code=401)
    if user.blocked:
        raise AuthError("Account is blocked", status_code=403)
    if user.managed_by_admin:
        raise AuthError(
            "This account is managed by admin and cannot log in", status_code=403
        )

    row.revoked_at = now
    new_refresh_raw = _add_refresh_token(db, user.id, now)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AuthError("Could not renew session", status_code=401) from exc

    return user, _token_response(user, new_refresh_raw)


def logout_user(db: Session, raw_refresh_token: str) -> None:
    token_hash = hash_refresh_token(raw_refresh_token)
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    if row is not None and row.revoked_at is None:
        row.revoked_at = datetime.now(timezone.utc)
        db.commit()
