"""Create the admin account. Usage: python scripts/create_admin.py"""

import argparse
import getpass
import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.models import User  # noqa: E402
from app.schemas.auth import normalize_phone  # noqa: E402

MIN_ADMIN_PASSWORD_LENGTH = 12


def create_admin(db: Session, name: str, phone: str, password: str) -> User:
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Name is required")
    normalized_phone = normalize_phone(phone)
    if len(password) < MIN_ADMIN_PASSWORD_LENGTH:
        raise ValueError(
            f"Admin password must be at least {MIN_ADMIN_PASSWORD_LENGTH} characters"
        )
    if len(password) > 128:
        raise ValueError("Admin password is too long")

    existing = db.scalar(select(User).where(User.phone == normalized_phone))
    if existing is not None:
        raise ValueError(f"An account with phone {normalized_phone} already exists")

    user = User(
        name=clean_name,
        phone=normalized_phone,
        password_hash=hash_password(password),
        role="admin",
        managed_by_admin=False,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _prompt_password() -> str:
    password = getpass.getpass("Admin password (hidden): ")
    confirm = getpass.getpass("Confirm password (hidden): ")
    if password != confirm:
        raise ValueError("Passwords do not match")
    return password


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create the ServicesApp admin account.")
    parser.add_argument("--name", default=os.environ.get("ADMIN_NAME", ""))
    parser.add_argument("--phone", default=os.environ.get("ADMIN_PHONE", ""))
    args = parser.parse_args(argv)

    name = args.name.strip() or input("Admin name: ").strip()
    phone = args.phone.strip() or input("Admin phone (03XXXXXXXXX): ").strip()
    password = os.environ.get("ADMIN_PASSWORD") or _prompt_password()

    with SessionLocal() as db:
        try:
            user = create_admin(db, name, phone, password)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    print(f"Admin created: {user.name} ({user.phone})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
