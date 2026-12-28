import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class WorkerDocument(Base):
    __tablename__ = "worker_documents"

    worker_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workers.user_id"), primary_key=True
    )
    cnic_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    cnic_front_path: Mapped[str] = mapped_column(Text, nullable=False)
    cnic_back_path: Mapped[str] = mapped_column(Text, nullable=False)
    consented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
