"""Billing settings, commission rates and admin-configurable overrides."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.models import (
    AdminAction,
    Job,
    PlatformSettings,
    Review,
    Worker,
    WorkerBillingOverride,
)
from app.services.commission import calculate_commission

PKT = timezone(timedelta(hours=5))
_UNSET = object()


class BillingError(Exception):
    def __init__(self, detail: str, status_code: int = 400) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def _require_admin(actor) -> None:
    if actor is None or getattr(actor, "role", None) != "admin":
        raise BillingError("Admin access required", status_code=403)


def get_platform_settings(db: Session) -> PlatformSettings:
    settings = db.get(PlatformSettings, 1)
    if settings is None:
        settings = PlatformSettings(id=1)
        db.add(settings)
        db.flush()
    return settings


def month_bounds_pakistan(now: datetime) -> tuple[datetime, datetime]:
    """Return [start, next_start) of the current Asia/Karachi month in UTC."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=PKT)
    local = now.astimezone(PKT)
    start_local = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start_local.month == 12:
        next_local = start_local.replace(year=start_local.year + 1, month=1)
    else:
        next_local = start_local.replace(month=start_local.month + 1)
    return start_local.astimezone(timezone.utc), next_local.astimezone(timezone.utc)


def monthly_completed_stats(
    db: Session, worker_id: UUID, now: datetime | None = None
) -> tuple[int, Decimal | None]:
    """Completed jobs this Pakistan month and average visible rating on them."""
    moment = now or datetime.now(timezone.utc)
    start, end = month_bounds_pakistan(moment)
    row = db.execute(
        select(func.count(Job.id), func.avg(Review.rating))
        .outerjoin(
            Review, and_(Review.job_id == Job.id, Review.hidden.is_(False))
        )
        .where(
            Job.worker_id == worker_id,
            Job.status == "completed",
            Job.completed_at.is_not(None),
            Job.completed_at >= start,
            Job.completed_at < end,
        )
    ).one()
    count = int(row[0] or 0)
    average = row[1]
    if average is None:
        return count, None
    return count, Decimal(str(average))


def is_loyalty_eligible(
    db: Session, worker_id: UUID, now: datetime | None = None
) -> bool:
    settings = get_platform_settings(db)
    count, average = monthly_completed_stats(db, worker_id, now)
    if count < settings.loyalty_min_jobs or average is None:
        return False
    return average >= Decimal(str(settings.loyalty_min_rating))


def resolve_commission_percent(
    db: Session, worker_id: UUID, now: datetime | None = None
) -> int:
    settings = get_platform_settings(db)
    override = db.get(WorkerBillingOverride, worker_id)
    standard = (
        override.standard_commission_percent
        if override is not None
        and override.standard_commission_percent is not None
        else settings.standard_commission_percent
    )
    loyalty = (
        override.loyalty_commission_percent
        if override is not None
        and override.loyalty_commission_percent is not None
        else settings.loyalty_commission_percent
    )
    # A loyalty rate can never be higher than the worker's standard rate.
    if loyalty > standard:
        loyalty = standard
    if is_loyalty_eligible(db, worker_id, now):
        return int(loyalty)
    return int(standard)


def calculate_worker_commission(
    db: Session,
    worker_id: UUID,
    inspection_fee: int,
    now: datetime | None = None,
) -> int:
    percent = resolve_commission_percent(db, worker_id, now)
    return calculate_commission(inspection_fee, percent)


def get_reward_terms(db: Session, worker_id: UUID) -> tuple[int, int]:
    """Return (points required, discount rupees) for a job with this worker."""
    settings = get_platform_settings(db)
    override = db.get(WorkerBillingOverride, worker_id)
    points = (
        override.reward_points_required
        if override is not None and override.reward_points_required is not None
        else settings.reward_points_required
    )
    discount = (
        override.reward_discount_rupees
        if override is not None and override.reward_discount_rupees is not None
        else settings.reward_discount_rupees
    )
    return int(points), int(discount)


def _validate_int(
    name: str, value, minimum: int, maximum: int | None = None
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise BillingError(f"{name} must be a whole number", status_code=422)
    if value < minimum or (maximum is not None and value > maximum):
        if maximum is None:
            message = f"{name} must be at least {minimum}"
        else:
            message = f"{name} must be between {minimum} and {maximum}"
        raise BillingError(message, status_code=422)
    return value


def _validate_rating(value) -> Decimal:
    try:
        rating = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise BillingError("loyalty_min_rating must be a number", 422) from exc
    if not rating.is_finite() or rating < 0 or rating > 5:
        raise BillingError("loyalty_min_rating must be between 0 and 5", 422)
    return rating.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def update_platform_settings(
    db: Session,
    actor,
    *,
    standard_commission_percent: int | None = None,
    loyalty_commission_percent: int | None = None,
    loyalty_min_jobs: int | None = None,
    loyalty_min_rating: Decimal | float | str | None = None,
    reward_points_required: int | None = None,
    reward_discount_rupees: int | None = None,
    free_credit_rupees: int | None = None,
) -> PlatformSettings:
    _require_admin(actor)
    updates: dict[str, object] = {}
    if standard_commission_percent is not None:
        updates["standard_commission_percent"] = _validate_int(
            "standard_commission_percent", standard_commission_percent, 0, 100
        )
    if loyalty_commission_percent is not None:
        updates["loyalty_commission_percent"] = _validate_int(
            "loyalty_commission_percent", loyalty_commission_percent, 0, 100
        )
    if loyalty_min_jobs is not None:
        updates["loyalty_min_jobs"] = _validate_int(
            "loyalty_min_jobs", loyalty_min_jobs, 0
        )
    if loyalty_min_rating is not None:
        updates["loyalty_min_rating"] = _validate_rating(loyalty_min_rating)
    if reward_points_required is not None:
        updates["reward_points_required"] = _validate_int(
            "reward_points_required", reward_points_required, 1
        )
    if reward_discount_rupees is not None:
        updates["reward_discount_rupees"] = _validate_int(
            "reward_discount_rupees", reward_discount_rupees, 1
        )
    if free_credit_rupees is not None:
        updates["free_credit_rupees"] = _validate_int(
            "free_credit_rupees", free_credit_rupees, 1
        )
    if not updates:
        raise BillingError("Provide at least one setting to update", status_code=422)

    settings = get_platform_settings(db)
    standard = updates.get(
        "standard_commission_percent", settings.standard_commission_percent
    )
    loyalty = updates.get(
        "loyalty_commission_percent", settings.loyalty_commission_percent
    )
    if loyalty > standard:
        raise BillingError(
            "loyalty_commission_percent cannot be higher than "
            "standard_commission_percent",
            status_code=422,
        )
    for field, value in updates.items():
        setattr(settings, field, value)
    db.add(
        AdminAction(
            admin_id=actor.id,
            action="update_platform_settings",
            target="platform_settings:1",
        )
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(settings)
    return settings


def _coerce_worker_id(worker_id) -> UUID:
    try:
        return worker_id if isinstance(worker_id, UUID) else UUID(str(worker_id))
    except (ValueError, TypeError) as exc:
        raise BillingError("Worker not found", status_code=404) from exc


def set_worker_billing_override(
    db: Session,
    actor,
    worker_id,
    *,
    standard_commission_percent=_UNSET,
    loyalty_commission_percent=_UNSET,
    reward_points_required=_UNSET,
    reward_discount_rupees=_UNSET,
) -> WorkerBillingOverride | None:
    """Create/update per-worker billing overrides. Pass None to clear a field."""
    _require_admin(actor)
    worker_uuid = _coerce_worker_id(worker_id)
    worker = db.get(Worker, worker_uuid)
    if worker is None:
        raise BillingError("Worker not found", status_code=404)

    supplied = {
        "standard_commission_percent": standard_commission_percent,
        "loyalty_commission_percent": loyalty_commission_percent,
        "reward_points_required": reward_points_required,
        "reward_discount_rupees": reward_discount_rupees,
    }
    if all(value is _UNSET for value in supplied.values()):
        raise BillingError("Provide at least one override value", status_code=422)

    validators = {
        "standard_commission_percent": lambda v: _validate_int(
            "standard_commission_percent", v, 0, 100
        ),
        "loyalty_commission_percent": lambda v: _validate_int(
            "loyalty_commission_percent", v, 0, 100
        ),
        "reward_points_required": lambda v: _validate_int(
            "reward_points_required", v, 1
        ),
        "reward_discount_rupees": lambda v: _validate_int(
            "reward_discount_rupees", v, 1
        ),
    }

    override = db.get(WorkerBillingOverride, worker_uuid)
    current = {
        field: (getattr(override, field) if override is not None else None)
        for field in supplied
    }
    for field, value in supplied.items():
        if value is _UNSET:
            continue
        current[field] = None if value is None else validators[field](value)

    settings = get_platform_settings(db)
    effective_standard = (
        current["standard_commission_percent"]
        if current["standard_commission_percent"] is not None
        else settings.standard_commission_percent
    )
    effective_loyalty = (
        current["loyalty_commission_percent"]
        if current["loyalty_commission_percent"] is not None
        else settings.loyalty_commission_percent
    )
    if effective_loyalty > effective_standard:
        raise BillingError(
            "Effective loyalty commission percent cannot be higher than "
            "effective standard commission percent",
            status_code=422,
        )

    if all(value is None for value in current.values()):
        if override is not None:
            db.delete(override)
        db.add(
            AdminAction(
                admin_id=actor.id,
                action="clear_worker_billing_override",
                target=f"worker:{worker_uuid}",
            )
        )
        db.commit()
        return None

    if override is None:
        override = WorkerBillingOverride(worker_id=worker_uuid, **current)
        db.add(override)
    else:
        for field, value in current.items():
            setattr(override, field, value)
    db.add(
        AdminAction(
            admin_id=actor.id,
            action="update_worker_billing_override",
            target=f"worker:{worker_uuid}",
        )
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(override)
    return override


def clear_worker_billing_override(db: Session, actor, worker_id) -> None:
    _require_admin(actor)
    worker_uuid = _coerce_worker_id(worker_id)
    override = db.get(WorkerBillingOverride, worker_uuid)
    if override is not None:
        db.delete(override)
        db.add(
            AdminAction(
                admin_id=actor.id,
                action="clear_worker_billing_override",
                target=f"worker:{worker_uuid}",
            )
        )
        db.commit()
