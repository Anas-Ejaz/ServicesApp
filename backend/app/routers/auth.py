from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rate_limit import login_limiter
from app.schemas.auth import (
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
)
from app.services import auth as auth_service
from app.services.auth import AuthError

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    return request.client.host if request.client and request.client.host else "unknown"


def _raise_auth_error(exc: AuthError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.post("/register", response_model=TokenResponse, status_code=201)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> TokenResponse:
    try:
        _, tokens = auth_service.register_user(db, payload)
    except AuthError as exc:
        _raise_auth_error(exc)
    return tokens


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest, request: Request, db: Session = Depends(get_db)
) -> TokenResponse:
    key = f"{_client_ip(request)}:{payload.phone}"
    retry_after = login_limiter.retry_after(key)
    if retry_after > 0:
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    try:
        _, tokens = auth_service.login_user(db, payload)
    except AuthError as exc:
        if exc.status_code in (401, 403):
            login_limiter.record_failure(key)
        _raise_auth_error(exc)

    login_limiter.reset(key)
    return tokens


@router.post("/refresh", response_model=TokenResponse)
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)) -> TokenResponse:
    try:
        _, tokens = auth_service.refresh_session(db, payload.refresh_token)
    except AuthError as exc:
        _raise_auth_error(exc)
    return tokens


@router.post("/logout")
def logout(payload: LogoutRequest, db: Session = Depends(get_db)) -> dict[str, str]:
    auth_service.logout_user(db, payload.refresh_token)
    return {"detail": "Logged out"}
