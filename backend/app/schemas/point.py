from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class PointEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: UUID
    kind: str
    points: int
    created_at: datetime


class PointsOut(BaseModel):
    points: int
    reward_points_required: int
    reward_discount_rupees: int
    entries: list[PointEntryOut]
