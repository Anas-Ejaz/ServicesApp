import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class WorkerBillingOverride(Base):
    """Optional per-worker overrides; null fields fall back to platform settings."""

    __tablename__ = "worker_billing_overrides"
    __table_args__ = (
        CheckConstraint(
            "standard_commission_percent IS NULL OR "
            "standard_commission_percent BETWEEN 0 AND 100",
            name="ck_worker_billing_overrides_standard_percent",
        ),
        CheckConstraint(
            "loyalty_commission_percent IS NULL OR "
            "loyalty_commission_percent BETWEEN 0 AND 100",
            name="ck_worker_billing_overrides_loyalty_percent",
        ),
        CheckConstraint(
            "reward_points_required IS NULL OR reward_points_required > 0",
            name="ck_worker_billing_overrides_reward_points",
        ),
        CheckConstraint(
            "reward_discount_rupees IS NULL OR reward_discount_rupees > 0",
            name="ck_worker_billing_overrides_reward_discount",
        ),
        CheckConstraint(
            "num_nonnulls(standard_commission_percent, loyalty_commission_percent, "
            "reward_points_required, reward_discount_rupees) > 0",
            name="ck_worker_billing_overrides_not_empty",
        ),
    )

    worker_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "workers.user_id",
            name="worker_billing_overrides_worker_id_fkey",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )
    standard_commission_percent: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    loyalty_commission_percent: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    reward_points_required: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reward_discount_rupees: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
