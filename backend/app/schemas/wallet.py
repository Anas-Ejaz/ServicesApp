from datetime import datetime
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
)


class WalletEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    amount: int
    job_id: UUID | None = None
    topup_request_id: int | None = None
    created_at: datetime


class WalletOut(BaseModel):
    balance: int
    entries: list[WalletEntryOut]


class TopupCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: StrictInt = Field(ge=1, le=1_000_000)
    transaction_ref: str = Field(min_length=1, max_length=100)

    @field_validator("transaction_ref")
    @classmethod
    def clean_transaction_ref(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("transaction_ref is required")
        if len(cleaned) > 100:
            raise ValueError("transaction_ref must be at most 100 characters")
        return cleaned


class TopupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    worker_id: UUID
    amount: int
    transaction_ref: str
    status: str
    screenshot_path: str | None = None
    created_at: datetime
    reviewed_at: datetime | None = None
