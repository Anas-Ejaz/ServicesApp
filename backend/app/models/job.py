import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    Index,
    Integer,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

JOB_STATUSES = (
    "requested",
    "accepted",
    "priced",
    "approved",
    "completed",
    "rejected",
    "cancelled",
    "expired",
    "under_review",
)
JOB_STATUSES_SQL = "(" + ",".join(f"'{s}'" for s in JOB_STATUSES) + ")"


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(f"status IN {JOB_STATUSES_SQL}", name="ck_jobs_status"),
        CheckConstraint("ends_at > starts_at", name="ck_jobs_ends_after_starts"),
        CheckConstraint(
            "discount >= 0 AND discount <= inspection_fee",
            name="ck_jobs_discount_within_fee",
        ),
        CheckConstraint(
            "commission IS NULL OR commission >= 0",
            name="ck_jobs_commission_non_negative",
        ),
        CheckConstraint(
            "reward_points_used >= 0",
            name="ck_jobs_reward_points_non_negative",
        ),
        Index("ix_jobs_customer_id", "customer_id"),
        Index("ix_jobs_worker_id", "worker_id"),
        Index("ix_jobs_worker_completed_at", "worker_id", "completed_at"),
        Index(
            "ix_jobs_worker_ends_at_active",
            "worker_id",
            "ends_at",
            postgresql_where=text("NOT worker_done"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    worker_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workers.user_id"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="requested", server_default=text("'requested'")
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    address: Mapped[str] = mapped_column(Text, nullable=False)
    lat: Mapped[float | None] = mapped_column(Double, nullable=True)
    lng: Mapped[float | None] = mapped_column(Double, nullable=True)
    inspection_fee: Mapped[int] = mapped_column(Integer, nullable=False)
    discount: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    reward_points_used: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    commission: Mapped[int | None] = mapped_column(Integer, nullable=True)
    labour_price: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    customer_done: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    worker_done: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    worker_done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    extension_clash: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
