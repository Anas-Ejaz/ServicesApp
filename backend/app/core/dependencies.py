import uuid

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import TokenError, decode_access_token
from app.models import User

bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized(detail: str = "Not authenticated") -> HTTPException:
    return HTTPException(
        status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"}
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()

    try:
        payload = decode_access_token(credentials.credentials)
    except TokenError as exc:
        raise _unauthorized("Invalid or expired token") from exc

    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except (KeyError, ValueError) as exc:
        raise _unauthorized("Invalid token") from exc

    user = db.get(User, user_id)
    if user is None:
        raise _unauthorized("Invalid token")
    if user.blocked:
        raise HTTPException(status_code=403, detail="Account is blocked")
    if user.managed_by_admin:
        raise HTTPException(
            status_code=403, detail="This account is managed by admin and cannot log in"
        )
    return user


def require_roles(*roles: str):
    """Dependency factory: allow only the given roles."""
    allowed = set(roles)

    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(
                status_code=403, detail="You do not have permission to do this"
            )
        return user

    return checker


require_admin = require_roles("admin")
require_customer = require_roles("customer")
require_worker = require_roles("worker")


def require_owner(user: User, owner_id: uuid.UUID, resource: str = "resource") -> None:
    """Reusable ownership check: raise 403 unless the resource belongs to the user."""
    if owner_id != user.id:
        raise HTTPException(
            status_code=403, detail=f"You do not have access to this {resource}"
        )
