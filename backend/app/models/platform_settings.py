from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Integer,
    Numeric,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class PlatformSettings(Base):
    """Single-row global billing/reward settings (id is always 1)."""

    __tablename__ = "platform_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_platform_settings_single_row"),
        CheckConstraint(
            "standard_commission_percent BETWEEN 0 AND 100",
            name="ck_platform_settings_standard_percent",
        ),
        CheckConstraint(
            "loyalty_commission_percent BETWEEN 0 AND 100",
            name="ck_platform_settings_loyalty_percent",
        ),
        CheckConstraint(
            "loyalty_commission_percent <= standard_commission_percent",
            name="ck_platform_settings_loyalty_not_above_standard",
        ),
        CheckConstraint(
            "loyalty_min_jobs >= 0", name="ck_platform_settings_loyalty_min_jobs"
        ),
        CheckConstraint(
            "loyalty_min_rating >= 0 AND loyalty_min_rating <= 5",
            name="ck_platform_settings_loyalty_min_rating",
        ),
        CheckConstraint(
            "reward_points_required > 0",
            name="ck_platform_settings_reward_points_positive",
        ),
        CheckConstraint(
            "reward_discount_rupees > 0",
            name="ck_platform_settings_reward_discount_positive",
        ),
        CheckConstraint(
            "free_credit_rupees > 0",
            name="ck_platform_settings_free_credit_positive",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, default=1, server_default=text("1")
    )
    standard_commission_percent: Mapped[int] = mapped_column(
        Integer, nullable=False, default=10, server_default=text("10")
    )
    loyalty_commission_percent: Mapped[int] = mapped_column(
        Integer, nullable=False, default=7, server_default=text("7")
    )
    loyalty_min_jobs: Mapped[int] = mapped_column(
        Integer, nullable=False, default=30, server_default=text("30")
    )
    loyalty_min_rating: Mapped[Decimal] = mapped_column(
        Numeric(3, 2),
        nullable=False,
        default=Decimal("4.00"),
        server_default=text("4.00"),
    )
    reward_points_required: Mapped[int] = mapped_column(
        Integer, nullable=False, default=20, server_default=text("20")
    )
    reward_discount_rupees: Mapped[int] = mapped_column(
        Integer, nullable=False, default=100, server_default=text("100")
    )
    free_credit_rupees: Mapped[int] = mapped_column(
        Integer, nullable=False, default=500, server_default=text("500")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
