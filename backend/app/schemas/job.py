import math
from datetime import datetime
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)

from app.services.scheduling import normalize_pakistan_time


class JobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worker_id: UUID
    description: str = Field(min_length=1, max_length=2000)
    address: str = Field(min_length=1, max_length=500)
    starts_at: datetime
    ends_at: datetime | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    use_reward: StrictBool = False

    @field_validator("description", "address")
    @classmethod
    def clean_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("This field is required")
        return cleaned

    @field_validator("starts_at", "ends_at")
    @classmethod
    def clean_time(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return normalize_pakistan_time(value)

    @field_validator("lat", "lng")
    @classmethod
    def clean_coordinate(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("Coordinates must be finite numbers")
        return value

    @model_validator(mode="after")
    def validate_job(self) -> "JobCreate":
        if self.ends_at is not None and self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Send both lat and lng or neither")
        return self


class JobPrice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    labour_price: StrictInt = Field(ge=0, le=1_000_000)


class JobExtend(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ends_at: datetime

    @field_validator("ends_at")
    @classmethod
    def clean_ends_at(cls, value: datetime) -> datetime:
        return normalize_pakistan_time(value)


class JobCancel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Reason must not be empty")
        return cleaned


class JobOut(BaseModel):
    id: UUID
    status: str
    customer_id: UUID
    worker_id: UUID
    customer_name: str
    worker_name: str
    description: str
    inspection_fee: int
    discount: int
    reward_points_used: int = 0
    commission: int | None = None
    labour_price: int | None = None
    cancel_reason: str | None = None
    expires_at: datetime
    starts_at: datetime
    ends_at: datetime
    customer_done: bool
    worker_done: bool
    worker_done_at: datetime | None = None
    completed_at: datetime | None = None
    extension_clash: bool = False
    created_at: datetime
    # Contact and exact location are only filled after acceptance.
    address: str | None = None
    lat: float | None = None
    lng: float | None = None
    customer_phone: str | None = None
    worker_phone: str | None = None
