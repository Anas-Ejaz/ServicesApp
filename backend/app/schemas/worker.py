import math
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

NON_NULLABLE_PATCH_FIELDS = (
    "service_id",
    "area",
    "lat",
    "lng",
    "inspection_fee",
    "available",
)


class WorkerProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service_id: int | None = Field(default=None, ge=1)
    area: str | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    inspection_fee: int | None = Field(default=None, ge=0, le=1_000_000)
    work_offered: str | None = None
    available: bool | None = None

    @field_validator("area")
    @classmethod
    def clean_area(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Area is required")
        if len(cleaned) > 200:
            raise ValueError("Area must be at most 200 characters")
        return cleaned

    @field_validator("work_offered")
    @classmethod
    def clean_work_offered(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > 1000:
            raise ValueError("Work offered must be at most 1000 characters")
        return cleaned

    @field_validator("lat", "lng")
    @classmethod
    def clean_coordinate(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("Coordinates must be finite numbers")
        return value

    @model_validator(mode="after")
    def validate_patch(self) -> "WorkerProfileUpdate":
        if not self.model_fields_set:
            raise ValueError("Provide at least one field to update")
        for field in NON_NULLABLE_PATCH_FIELDS:
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class WorkerProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    service_id: int
    area: str
    lat: float
    lng: float
    inspection_fee: int
    work_offered: str | None
    verified: bool
    available: bool


class NearbyWorkerOut(BaseModel):
    worker_id: UUID
    name: str
    service_id: int
    area: str
    work_offered: str | None
    inspection_fee: int
    rating: float
    review_count: int
    distance_km: float
    approx_lat: float
    approx_lng: float
