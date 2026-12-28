"""Job money settlement: commission, refunds, reward credit and points."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AdminAction, Job, WalletEntry
from app.services import rewards


class SettlementError(Exception):
    def __init__(self, detail: str, status_code: int = 400) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def _wallet_entry(
    db: Session, job_id: UUID, kind: str
) -> WalletEntry | None:
    return db.scalar(
        select(WalletEntry).where(
            WalletEntry.job_id == job_id, WalletEntry.kind == kind
        )
    )


def charge_job_on_accept(
    db: Session, job: Job, commission: int
) -> int:
    """Store commission and wallet entries when a job is accepted.

    The job row and worker row must already be locked by the caller. The caller
    commits the transaction (or rolls it back when the schedule constraint fails).
    """
    job.commission = commission
    if commission > 0 and _wallet_entry(db, job.id, "commission") is None:
        db.add(
            WalletEntry(
                worker_id=job.worker_id,
                job_id=job.id,
                kind="commission",
                amount=-commission,
            )
        )
    if (
        job.discount > 0
        and job.reward_points_used > 0
        and _wallet_entry(db, job.id, "reward_credit") is None
    ):
        db.add(
            WalletEntry(
                worker_id=job.worker_id,
                job_id=job.id,
                kind="reward_credit",
                amount=job.discount,
            )
        )
    return commission


def refund_commission_on_cancel(db: Session, job: Job) -> int:
    """Return the full commission once if it was charged for this job."""
    commission_entry = _wallet_entry(db, job.id, "commission")
    if commission_entry is None:
        return 0
    if _wallet_entry(db, job.id, "refund") is not None:
        return 0
    amount = abs(int(commission_entry.amount))
    if amount <= 0:
        return 0
    db.add(
        WalletEntry(
            worker_id=job.worker_id,
            job_id=job.id,
            kind="refund",
            amount=amount,
        )
    )
    return amount


def release_reward_on_job(db: Session, job: Job) -> tuple[int, int]:
    """Return redeemed points and reverse worker reward credit (once each)."""
    points_returned = rewards.release_redeemed_points(db, job.id)
    credit_reversed = 0
    credit_entry = _wallet_entry(db, job.id, "reward_credit")
    if credit_entry is not None and _wallet_entry(db, job.id, "reward_reversal") is None:
        amount = abs(int(credit_entry.amount))
        if amount > 0:
            db.add(
                WalletEntry(
                    worker_id=job.worker_id,
                    job_id=job.id,
                    kind="reward_reversal",
                    amount=-amount,
                )
            )
            credit_reversed = amount
    if job.discount or job.reward_points_used:
        job.discount = 0
        job.reward_points_used = 0
    return points_returned, credit_reversed


def settle_customer_cancel(db: Session, job: Job) -> tuple[int, int, int]:
    """Customer cancel: refund commission and reward, return points."""
    commission_refunded = refund_commission_on_cancel(db, job)
    points_returned, credit_reversed = release_reward_on_job(db, job)
    return commission_refunded, points_returned, credit_reversed


def settle_worker_cancel(db: Session, job: Job) -> tuple[int, int]:
    """Worker cancel (under_review): reverse reward/points; commission is held."""
    return release_reward_on_job(db, job)


def settle_unanswered_request(db: Session, job: Job) -> tuple[int, int]:
    """Declined or expired request: return any reserved reward points."""
    return release_reward_on_job(db, job)


def settle_completed_job(db: Session, job: Job, now: datetime) -> int:
    """Mark completion time and give the customer 1 point once."""
    if job.completed_at is None:
        job.completed_at = now
    return rewards.award_completion_point(db, job.id, job.customer_id)


def resolve_under_review_job(
    db: Session, actor, job_id, *, refund_commission: bool
) -> Job:
    """Admin decision for a worker-cancelled job: refund or keep commission."""
    if actor is None or getattr(actor, "role", None) != "admin":
        raise SettlementError("Admin access required", status_code=403)
    try:
        job_uuid = job_id if isinstance(job_id, UUID) else UUID(str(job_id))
    except (ValueError, TypeError) as exc:
        raise SettlementError("Job not found", status_code=404) from exc

    job = db.scalar(
        select(Job)
        .where(Job.id == job_uuid)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if job is None:
        raise SettlementError("Job not found", status_code=404)
    if job.status != "under_review":
        raise SettlementError("Job is not under review", status_code=409)

    # Idempotent safety: reward/points were normally released on worker cancel.
    release_reward_on_job(db, job)
    if refund_commission:
        refund_commission_on_cancel(db, job)
    job.status = "cancelled"
    db.add(
        AdminAction(
            admin_id=actor.id,
            action=(
                "resolve_under_review_refund"
                if refund_commission
                else "resolve_under_review_keep"
            ),
            target=f"job:{job.id}",
        )
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(job)
    return job
