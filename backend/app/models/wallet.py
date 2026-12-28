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

WALLET_KINDS = (
    "free_credit",
    "topup",
    "commission",
    "refund",
    "reward_credit",
    "reward_reversal",
)
WALLET_KINDS_SQL = "(" + ",".join(f"'{k}'" for k in WALLET_KINDS) + ")"


class WalletEntry(Base):
    __tablename__ = "wallet_entries"
    __table_args__ = (
        CheckConstraint(f"kind IN {WALLET_KINDS_SQL}", name="ck_wallet_entries_kind"),
        CheckConstraint(
            "topup_request_id IS NULL OR kind = 'topup'",
            name="ck_wallet_entries_topup_kind",
        ),
        UniqueConstraint("job_id", "kind", name="uq_wallet_entries_job_kind"),
        UniqueConstraint(
            "topup_request_id", name="uq_wallet_entries_topup_request"
        ),
        Index("ix_wallet_entries_worker_id", "worker_id"),
        Index(
            "uq_wallet_entries_free_credit_worker",
            "worker_id",
            unique=True,
            postgresql_where=text("kind = 'free_credit'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    worker_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workers.user_id"), nullable=False
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("jobs.id"), nullable=True
    )
    topup_request_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("topup_requests.id", name="fk_wallet_entries_topup_request"),
        nullable=True,
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
