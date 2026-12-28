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


class TopupRequest(Base):
    __tablename__ = "topup_requests"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_topup_requests_amount_positive"),
        CheckConstraint(
            "char_length(btrim(transaction_ref)) > 0",
            name="ck_topup_requests_transaction_ref_nonempty",
        ),
        CheckConstraint(
            "status IN ('pending','approved','rejected')", name="ck_topup_requests_status"
        ),
        UniqueConstraint("transaction_ref", name="uq_topup_requests_transaction_ref"),
        Index("ix_topup_requests_worker_id", "worker_id"),
        Index("ix_topup_requests_status", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    worker_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workers.user_id"), nullable=False
    )
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    transaction_ref: Mapped[str] = mapped_column(Text, nullable=False)
    screenshot_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pending", server_default=text("'pending'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_topup_requests_reviewed_by"),
        nullable=True,
    )
