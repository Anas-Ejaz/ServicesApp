import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


def normalize_phone(value: str) -> str:
    """Normalize Pakistani numbers to 03XXXXXXXXX; accept +92/92 forms too."""
    if not isinstance(value, str):
        raise ValueError("Phone number must be text")
    cleaned = re.sub(r"[\s\-()]", "", value.strip())
    if cleaned.startswith("+92"):
        cleaned = "0" + cleaned[3:]
    elif cleaned.startswith("92") and len(cleaned) == 12:
        cleaned = "0" + cleaned[2:]
    if not re.fullmatch(r"03\d{9}", cleaned):
        raise ValueError(
            "Enter a valid Pakistani phone number like 03XXXXXXXXX or +923XXXXXXXXX"
        )
    return cleaned


class RegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    phone: str
    password: str = Field(min_length=8, max_length=128)
    role: Literal["customer", "worker"]

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Name is required")
        if len(cleaned) > 100:
            raise ValueError("Name is too long")
        return cleaned

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, value: str) -> str:
        return normalize_phone(value)


class LoginRequest(BaseModel):
    phone: str
    password: str = Field(min_length=1, max_length=128)

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, value: str) -> str:
        return normalize_phone(value)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=512)


class LogoutRequest(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=512)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    role: str
    user_id: UUID
    name: str
    phone: str
