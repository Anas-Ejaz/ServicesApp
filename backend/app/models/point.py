import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

POINT_KINDS = ("earned", "redeemed", "refunded")
POINT_KINDS_SQL = "(" + ",".join(f"'{k}'" for k in POINT_KINDS) + ")"


class PointEntry(Base):
    __tablename__ = "point_entries"
    __table_args__ = (
        CheckConstraint(f"kind IN {POINT_KINDS_SQL}", name="ck_point_entries_kind"),
        CheckConstraint("points <> 0", name="ck_point_entries_points_non_zero"),
        UniqueConstraint("job_id", "kind", name="uq_point_entries_job_kind"),
        Index("ix_point_entries_customer_id", "customer_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("jobs.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(
        Text, nullable=False, default="earned", server_default=text("'earned'")
    )
    points: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
