from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Job, Service, User, WalletEntry, Worker
from app.schemas.job import JobCancel, JobCreate, JobExtend, JobOut, JobPrice
from app.services import billing, rewards, settlement
from app.services.scheduling import (
    ACTIVE_JOB_STATUSES,
    DEFAULT_JOB_DURATION,
    TRAVEL_GAP,
    ends_at_when_worker_done,
)

REQUEST_TTL = timedelta(minutes=10)
DECLINE_REASON = "Declined by worker"
# These statuses can only happen after a worker accepted the job.
CONTACT_VISIBLE_STATUSES = frozenset(
    {"accepted", "priced", "approved", "completed", "rejected", "under_review"}
)


class JobError(Exception):
    def __init__(self, detail: str, status_code: int = 400) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _fail(db: Session, detail: str, status_code: int = 409) -> None:
    db.rollback()
    raise JobError(detail, status_code)


def _wallet_balance(db: Session, worker_id: UUID) -> int:
    balance = db.scalar(
        select(func.coalesce(func.sum(WalletEntry.amount), 0)).where(
            WalletEntry.worker_id == worker_id
        )
    )
    return int(balance or 0)


def _has_schedule_conflict(
    db: Session,
    worker_id: UUID,
    starts_at: datetime,
    ends_at: datetime,
    *,
    exclude_job_id: UUID | None = None,
) -> bool:
    """Overlap check matching busy_range = [starts_at, ends_at + 30 minutes)."""
    conditions = [
        Job.worker_id == worker_id,
        Job.status.in_(ACTIVE_JOB_STATUSES),
        Job.worker_done.is_(False),
        Job.starts_at < ends_at + TRAVEL_GAP,
        Job.ends_at > starts_at - TRAVEL_GAP,
    ]
    if exclude_job_id is not None:
        conditions.append(Job.id != exclude_job_id)
    return db.scalar(select(Job.id).where(*conditions).limit(1)) is not None


def _users_for_jobs(db: Session, jobs: list[Job]) -> dict[UUID, User]:
    if not jobs:
        return {}
    user_ids = {job.customer_id for job in jobs} | {job.worker_id for job in jobs}
    users = db.scalars(select(User).where(User.id.in_(user_ids))).all()
    return {user.id: user for user in users}


def _serialize_job(job: Job, users: dict[UUID, User]) -> JobOut:
    customer = users[job.customer_id]
    worker_user = users[job.worker_id]
    reveal_contact = job.status in CONTACT_VISIBLE_STATUSES
    return JobOut(
        id=job.id,
        status=job.status,
        customer_id=job.customer_id,
        worker_id=job.worker_id,
        customer_name=customer.name,
        worker_name=worker_user.name,
        description=job.description,
        inspection_fee=job.inspection_fee,
        discount=job.discount,
        reward_points_used=job.reward_points_used,
        commission=job.commission,
        labour_price=job.labour_price,
        cancel_reason=job.cancel_reason,
        expires_at=job.expires_at,
        starts_at=job.starts_at,
        ends_at=job.ends_at,
        customer_done=job.customer_done,
        worker_done=job.worker_done,
        worker_done_at=job.worker_done_at,
        completed_at=job.completed_at,
        extension_clash=bool(job.extension_clash),
        created_at=job.created_at,
        address=job.address if reveal_contact else None,
        lat=job.lat if reveal_contact else None,
        lng=job.lng if reveal_contact else None,
        customer_phone=customer.phone if reveal_contact else None,
        worker_phone=worker_user.phone if reveal_contact else None,
    )


def _serialize_one(db: Session, job: Job) -> JobOut:
    return _serialize_job(job, _users_for_jobs(db, [job]))


def _expire_job(db: Session, job: Job) -> None:
    job.status = "expired"
    settlement.settle_unanswered_request(db, job)


def expire_unanswered_requests(db: Session, now: datetime | None = None) -> int:
    moment = now or _utcnow()
    stale_jobs = list(
        db.scalars(
            select(Job)
            .where(Job.status == "requested", Job.expires_at <= moment)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )
    expired = 0
    for job in stale_jobs:
        if job.status == "requested" and job.expires_at <= moment:
            _expire_job(db, job)
            expired += 1
    if expired:
        db.commit()
    return expired


def create_job(db: Session, customer: User, data: JobCreate) -> JobOut:
    now = _utcnow()
    starts_at = data.starts_at
    ends_at = data.ends_at if data.ends_at is not None else starts_at + DEFAULT_JOB_DURATION

    if starts_at <= now:
        _fail(db, "starts_at must be in the future", 422)
    if ends_at <= starts_at:
        _fail(db, "ends_at must be after starts_at", 422)

    worker = db.get(Worker, data.worker_id)
    if worker is None:
        _fail(db, "Worker not found", 404)
    worker_user = db.get(User, worker.user_id)
    if worker_user is None or worker_user.role != "worker":
        _fail(db, "Worker not found", 404)

    if worker_user.blocked:
        _fail(db, "Worker is not available for requests", 409)
    if not worker.verified or not worker.available:
        _fail(db, "Worker is not available for requests", 409)
    service = db.get(Service, worker.service_id)
    if service is None or not service.active:
        _fail(db, "Worker is not available for requests", 409)

    commission = billing.calculate_worker_commission(
        db, worker.user_id, worker.inspection_fee, now
    )
    balance = _wallet_balance(db, worker.user_id)
    if balance <= 0 or balance < commission:
        _fail(db, "Worker does not have enough wallet balance to accept requests", 409)

    if _has_schedule_conflict(db, worker.user_id, starts_at, ends_at):
        _fail(db, "Worker is already busy at this time (30-minute gap required)", 409)

    discount = 0
    reward_points_used = 0
    if data.use_reward:
        if worker.inspection_fee <= 0:
            _fail(db, "Reward cannot be used on a free inspection", 409)
        points_required, discount = rewards.get_reward_offer(
            db, worker.user_id, worker.inspection_fee
        )
        reward_points_used = points_required

    job = Job(
        customer_id=customer.id,
        worker_id=worker.user_id,
        status="requested",
        description=data.description,
        address=data.address,
        lat=data.lat,
        lng=data.lng,
        inspection_fee=worker.inspection_fee,
        discount=discount,
        reward_points_used=reward_points_used,
        expires_at=now + REQUEST_TTL,
        starts_at=starts_at,
        ends_at=ends_at,
        customer_done=False,
        worker_done=False,
    )
    db.add(job)
    db.flush()
    if data.use_reward:
        try:
            rewards.reserve_points_for_reward(
                db, customer.id, job.id, reward_points_used
            )
        except rewards.RewardError as exc:
            _fail(db, exc.detail, exc.status_code)
    db.commit()
    db.refresh(job)
    return _serialize_one(db, job)


def list_jobs(db: Session, user: User) -> list[JobOut]:
    expire_unanswered_requests(db)
    stmt = select(Job)
    if user.role == "customer":
        stmt = stmt.where(Job.customer_id == user.id)
    elif user.role == "worker":
        stmt = stmt.where(Job.worker_id == user.id)
    else:
        _fail(db, "You do not have permission to do this", 403)

    jobs = list(
        db.scalars(stmt.order_by(Job.created_at.desc(), Job.id.desc())).all()
    )
    users = _users_for_jobs(db, jobs)
    return [_serialize_job(job, users) for job in jobs]


def get_job(db: Session, user: User, job_id: UUID) -> JobOut:
    job = db.get(Job, job_id)
    if job is None:
        raise JobError("Job not found", 404)
    if job.customer_id != user.id and job.worker_id != user.id:
        raise JobError("You do not have access to this job", 403)

    if job.status == "requested" and job.expires_at <= _utcnow():
        locked = _lock_job(db, job.id)
        if (
            locked is not None
            and locked.status == "requested"
            and locked.expires_at <= _utcnow()
        ):
            _expire_job(db, locked)
            db.commit()
            db.refresh(locked)
        job = locked or job
    return _serialize_one(db, job)


def accept_job(db: Session, user: User, job_id: UUID) -> JobOut:
    now = _utcnow()

    job = db.get(Job, job_id)
    if job is None:
        raise JobError("Job not found", 404)
    if job.worker_id != user.id:
        raise JobError("You do not have access to this job", 403)

    # Lock the job row first, then the worker row. All accepts for one worker
    # are serialized here; the no_overlap exclusion constraint is the backstop.
    job = db.scalar(
        select(Job)
        .where(Job.id == job_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if job is None:
        _fail(db, "Job not found", 404)
    if job.worker_id != user.id:
        _fail(db, "You do not have access to this job", 403)

    worker = db.scalar(
        select(Worker)
        .where(Worker.user_id == job.worker_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if worker is None:
        _fail(db, "Worker profile not found", 409)

    if job.status == "requested" and job.expires_at <= now:
        _expire_job(db, job)
        db.commit()
        raise JobError("Request has expired", 409)
    if job.status != "requested":
        if job.status == "expired":
            detail = "Request has expired"
        elif job.status == "accepted":
            detail = "Job has already been accepted"
        else:
            detail = "Job can no longer be accepted"
        _fail(db, detail, 409)

    worker_user = db.get(User, job.worker_id)
    if worker_user is None or worker_user.role != "worker" or worker_user.blocked:
        _fail(db, "Worker is not available for requests", 409)
    service = db.get(Service, worker.service_id)
    if not worker.verified or not worker.available or service is None or not service.active:
        _fail(db, "Worker is not available for requests", 409)

    commission = billing.calculate_worker_commission(
        db, job.worker_id, job.inspection_fee, now
    )
    balance = _wallet_balance(db, job.worker_id)
    if balance <= 0 or balance < commission:
        _fail(db, "Wallet balance is too low to accept this request", 409)

    if _has_schedule_conflict(
        db, job.worker_id, job.starts_at, job.ends_at, exclude_job_id=job.id
    ):
        _fail(db, "Worker is already busy at this time (30-minute gap required)", 409)

    job.status = "accepted"
    settlement.charge_job_on_accept(db, job, commission)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint == "no_overlap":
            raise JobError(
                "Worker is already busy at this time (30-minute gap required)", 409
            ) from exc
        if constraint == "uq_wallet_entries_job_kind":
            raise JobError("Job has already been accepted", 409) from exc
        raise

    db.refresh(job)
    return _serialize_one(db, job)


def decline_job(db: Session, user: User, job_id: UUID) -> JobOut:
    now = _utcnow()
    job = db.scalar(
        select(Job)
        .where(Job.id == job_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if job is None:
        _fail(db, "Job not found", 404)
    if job.worker_id != user.id:
        _fail(db, "You do not have access to this job", 403)

    if job.status == "requested" and job.expires_at <= now:
        _expire_job(db, job)
        db.commit()
        raise JobError("Request has expired", 409)
    if job.status != "requested":
        detail = "Request has expired" if job.status == "expired" else "Job can no longer be declined"
        _fail(db, detail, 409)

    job.status = "cancelled"
    job.cancel_reason = DECLINE_REASON
    settlement.settle_unanswered_request(db, job)
    db.commit()
    db.refresh(job)
    return _serialize_one(db, job)


def _lock_job(db: Session, job_id: UUID) -> Job | None:
    return db.scalar(
        select(Job)
        .where(Job.id == job_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _lock_job_for_worker(db: Session, user: User, job_id: UUID) -> Job:
    job = _lock_job(db, job_id)
    if job is None:
        _fail(db, "Job not found", 404)
    if job.worker_id != user.id:
        _fail(db, "You do not have access to this job", 403)
    return job


def _lock_job_for_customer(db: Session, user: User, job_id: UUID) -> Job:
    job = _lock_job(db, job_id)
    if job is None:
        _fail(db, "Job not found", 404)
    if job.customer_id != user.id:
        _fail(db, "You do not have access to this job", 403)
    return job


def _lock_job_for_participant(db: Session, user: User, job_id: UUID) -> tuple[Job, str]:
    job = _lock_job(db, job_id)
    if job is None:
        _fail(db, "Job not found", 404)
    if user.id == job.customer_id:
        return job, "customer"
    if user.id == job.worker_id:
        return job, "worker"
    _fail(db, "You do not have access to this job", 403)


def _expire_stale_request(db: Session, job: Job, now: datetime) -> None:
    if job.status == "requested" and job.expires_at <= now:
        _expire_job(db, job)
        db.commit()
        raise JobError("Request has expired", 409)


def price_job(db: Session, user: User, job_id: UUID, data: JobPrice) -> JobOut:
    now = _utcnow()
    job = _lock_job_for_worker(db, user, job_id)
    _expire_stale_request(db, job, now)
    if job.status == "priced":
        _fail(db, "Labour price has already been set", 409)
    if job.status != "accepted":
        _fail(db, "Job cannot be priced in its current status", 409)

    job.labour_price = data.labour_price
    job.status = "priced"
    db.commit()
    db.refresh(job)
    return _serialize_one(db, job)


def approve_job(db: Session, user: User, job_id: UUID) -> JobOut:
    now = _utcnow()
    job = _lock_job_for_customer(db, user, job_id)
    _expire_stale_request(db, job, now)
    if job.status != "priced":
        detail = (
            "Job must have a labour price before it can be approved"
            if job.status == "accepted"
            else "Job cannot be approved in its current status"
        )
        _fail(db, detail, 409)

    job.status = "approved"
    db.commit()
    db.refresh(job)
    return _serialize_one(db, job)


def reject_job(db: Session, user: User, job_id: UUID) -> JobOut:
    now = _utcnow()
    job = _lock_job_for_customer(db, user, job_id)
    _expire_stale_request(db, job, now)
    if job.status != "priced":
        detail = (
            "Job must have a labour price before it can be rejected"
            if job.status == "accepted"
            else "Job cannot be rejected in its current status"
        )
        _fail(db, detail, 409)

    job.status = "rejected"
    db.commit()
    db.refresh(job)
    return _serialize_one(db, job)


def complete_job(db: Session, user: User, job_id: UUID) -> JobOut:
    now = _utcnow()
    job, side = _lock_job_for_participant(db, user, job_id)
    _expire_stale_request(db, job, now)
    if job.status == "completed":
        _fail(db, "Job is already completed", 409)
    if job.status != "approved":
        _fail(db, "Job cannot be completed in its current status", 409)

    if side == "customer":
        if job.customer_done:
            _fail(db, "You have already marked this job complete", 409)
        job.customer_done = True
    else:
        if job.worker_done:
            _fail(db, "You have already marked this job complete", 409)
        job.worker_done = True
        job.worker_done_at = now
        job.ends_at = ends_at_when_worker_done(now, job.starts_at, job.ends_at)

    if job.customer_done and job.worker_done:
        job.status = "completed"
        settlement.settle_completed_job(db, job, now)

    db.commit()
    db.refresh(job)
    return _serialize_one(db, job)


def extend_job(db: Session, user: User, job_id: UUID, data: JobExtend) -> JobOut:
    now = _utcnow()
    job = _lock_job_for_worker(db, user, job_id)
    # Lock the worker row in the same order as accept so schedule changes do
    # not race with another acceptance for the same worker.
    worker = db.scalar(
        select(Worker)
        .where(Worker.user_id == job.worker_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if worker is None:
        _fail(db, "Worker profile not found", 409)
    _expire_stale_request(db, job, now)

    if job.status not in ACTIVE_JOB_STATUSES:
        detail = (
            "Request must be accepted before it can be extended"
            if job.status == "requested"
            else "Job cannot be extended in its current status"
        )
        _fail(db, detail, 409)
    if job.customer_done or job.worker_done:
        _fail(db, "Job cannot be extended after completion has been marked", 409)

    new_ends_at = data.ends_at
    if new_ends_at <= job.ends_at:
        _fail(db, "New ends_at must be later than the current ends_at", 422)
    if new_ends_at <= now:
        _fail(db, "New ends_at must be in the future", 422)

    clash = _has_schedule_conflict(
        db,
        job.worker_id,
        job.starts_at,
        new_ends_at,
        exclude_job_id=job.id,
    )
    job.ends_at = new_ends_at
    job.extension_clash = clash
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint == "no_overlap":
            raise JobError(
                "Worker is already busy at this time (30-minute gap required)", 409
            ) from exc
        raise

    db.refresh(job)
    return _serialize_one(db, job)


def cancel_job(
    db: Session, user: User, job_id: UUID, data: JobCancel | None = None
) -> JobOut:
    now = _utcnow()
    job, side = _lock_job_for_participant(db, user, job_id)
    _expire_stale_request(db, job, now)
    reason = data.reason if data is not None else None

    if side == "customer":
        if job.status not in ("requested", "accepted", "priced", "approved"):
            _fail(db, "Job can no longer be cancelled", 409)
        if job.customer_done or job.worker_done:
            _fail(db, "Job cannot be cancelled after completion has been marked", 409)
        job.status = "cancelled"
        if reason is not None:
            job.cancel_reason = reason
        db.commit()
        db.refresh(job)
        return _serialize_one(db, job)

    if job.status == "requested":
        _fail(db, "Use decline to answer a pending request", 409)
    if job.status not in ACTIVE_JOB_STATUSES:
        detail = (
            "Job is already under review"
            if job.status == "under_review"
            else "Job can no longer be cancelled"
        )
        _fail(db, detail, 409)
    if job.customer_done or job.worker_done:
        _fail(db, "Job cannot be cancelled after completion has been marked", 409)
    if not reason:
        _fail(db, "A cancellation reason is required", 422)

    job.status = "under_review"
    job.cancel_reason = reason
    db.commit()
    db.refresh(job)
    return _serialize_one(db, job)
