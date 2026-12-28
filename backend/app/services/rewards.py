"""Customer points ledger and reward redemption helpers."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import PointEntry, User
from app.services import billing

POINTS_PER_COMPLETED_JOB = 1


class RewardError(Exception):
    def __init__(self, detail: str, status_code: int = 400) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def get_points_balance(db: Session, customer_id: UUID) -> int:
    balance = db.scalar(
        select(func.coalesce(func.sum(PointEntry.points), 0)).where(
            PointEntry.customer_id == customer_id
        )
    )
    return int(balance or 0)


def list_point_entries(db: Session, customer_id: UUID) -> list[PointEntry]:
    return list(
        db.scalars(
            select(PointEntry)
            .where(PointEntry.customer_id == customer_id)
            .order_by(PointEntry.created_at.desc(), PointEntry.id.desc())
        ).all()
    )


def get_point_entry(
    db: Session, job_id: UUID, kind: str
) -> PointEntry | None:
    return db.scalar(
        select(PointEntry).where(
            PointEntry.job_id == job_id, PointEntry.kind == kind
        )
    )


def get_reward_offer(
    db: Session, worker_id: UUID, inspection_fee: int
) -> tuple[int, int]:
    """Return (points required, discount rupees capped at inspection fee)."""
    points_required, discount_rupees = billing.get_reward_terms(db, worker_id)
    discount = min(int(discount_rupees), int(inspection_fee))
    return int(points_required), discount


def reserve_points_for_reward(
    db: Session, customer_id: UUID, job_id: UUID, points_required: int
) -> PointEntry:
    """Lock the customer row and redeem points for a new job atomically."""
    customer = db.scalar(
        select(User)
        .where(User.id == customer_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if customer is None:
        raise RewardError("Customer not found", status_code=404)
    balance = get_points_balance(db, customer_id)
    if balance < points_required:
        raise RewardError(
            "Not enough points to use this reward", status_code=409
        )
    existing = get_point_entry(db, job_id, "redeemed")
    if existing is not None:
        raise RewardError("Reward has already been used on this job", status_code=409)
    entry = PointEntry(
        customer_id=customer_id,
        job_id=job_id,
        kind="redeemed",
        points=-points_required,
    )
    db.add(entry)
    return entry


def release_redeemed_points(db: Session, job_id: UUID) -> int:
    """Return reserved points once. Returns the number of points returned."""
    db.flush()
    redeemed = get_point_entry(db, job_id, "redeemed")
    if redeemed is None:
        return 0
    if get_point_entry(db, job_id, "refunded") is not None:
        return 0
    returned = abs(int(redeemed.points))
    if returned <= 0:
        return 0
    db.add(
        PointEntry(
            customer_id=redeemed.customer_id,
            job_id=job_id,
            kind="refunded",
            points=returned,
        )
    )
    return returned


def award_completion_point(
    db: Session, job_id: UUID, customer_id: UUID
) -> int:
    """Give 1 point when a job is completed (both sides marked done)."""
    if get_point_entry(db, job_id, "earned") is not None:
        return 0
    db.add(
        PointEntry(
            customer_id=customer_id,
            job_id=job_id,
            kind="earned",
            points=POINTS_PER_COMPLETED_JOB,
        )
    )
    return POINTS_PER_COMPLETED_JOB
