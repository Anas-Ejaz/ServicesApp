"""Worker wallet ledger, top-up requests and admin credits."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import AdminAction, TopupRequest, User, WalletEntry, Worker
from app.schemas.wallet import TopupCreate
from app.services import billing


class WalletError(Exception):
    def __init__(self, detail: str, status_code: int = 400) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def _require_admin(actor) -> None:
    if actor is None or getattr(actor, "role", None) != "admin":
        raise WalletError("Admin access required", status_code=403)


def get_wallet_balance(db: Session, worker_id: UUID) -> int:
    balance = db.scalar(
        select(func.coalesce(func.sum(WalletEntry.amount), 0)).where(
            WalletEntry.worker_id == worker_id
        )
    )
    return int(balance or 0)


def list_wallet_entries(db: Session, worker_id: UUID) -> list[WalletEntry]:
    return list(
        db.scalars(
            select(WalletEntry)
            .where(WalletEntry.worker_id == worker_id)
            .order_by(WalletEntry.created_at.desc(), WalletEntry.id.desc())
        ).all()
    )


def create_topup_request(
    db: Session, worker: User, data: TopupCreate
) -> TopupRequest:
    if db.get(Worker, worker.id) is None:
        raise WalletError(
            "Create a worker profile before requesting a top-up", status_code=409
        )
    reference = data.transaction_ref.strip()
    if not reference:
        raise WalletError("transaction_ref is required", status_code=422)
    if isinstance(data.amount, bool) or not isinstance(data.amount, int) or data.amount <= 0:
        raise WalletError("amount must be a positive whole number", status_code=422)

    existing = db.scalar(
        select(TopupRequest.id).where(TopupRequest.transaction_ref == reference)
    )
    if existing is not None:
        raise WalletError("transaction_ref has already been used", status_code=409)

    request = TopupRequest(
        worker_id=worker.id,
        amount=data.amount,
        transaction_ref=reference,
        status="pending",
    )
    db.add(request)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint in (
            "uq_topup_requests_transaction_ref",
            "ck_topup_requests_transaction_ref_nonempty",
        ):
            raise WalletError(
                "transaction_ref has already been used", status_code=409
            ) from exc
        raise
    db.refresh(request)
    return request


def list_worker_topups(db: Session, worker_id: UUID) -> list[TopupRequest]:
    return list(
        db.scalars(
            select(TopupRequest)
            .where(TopupRequest.worker_id == worker_id)
            .order_by(TopupRequest.created_at.desc(), TopupRequest.id.desc())
        ).all()
    )


def list_topups(
    db: Session, actor, status: str | None = None
) -> list[TopupRequest]:
    _require_admin(actor)
    stmt = select(TopupRequest)
    if status is not None:
        if status not in ("pending", "approved", "rejected"):
            raise WalletError("Unknown top-up status", status_code=422)
        stmt = stmt.where(TopupRequest.status == status)
    return list(
        db.scalars(
            stmt.order_by(TopupRequest.created_at.desc(), TopupRequest.id.desc())
        ).all()
    )


def _lock_topup(db: Session, topup_id: int) -> TopupRequest:
    row = db.scalar(
        select(TopupRequest)
        .where(TopupRequest.id == topup_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise WalletError("Top-up request not found", status_code=404)
    if row.status != "pending":
        raise WalletError(
            "Top-up request has already been reviewed", status_code=409
        )
    return row


def approve_topup(db: Session, actor, topup_id: int) -> TopupRequest:
    _require_admin(actor)
    request = _lock_topup(db, topup_id)
    now = datetime.now(timezone.utc)
    request.status = "approved"
    request.reviewed_at = now
    request.reviewed_by = actor.id
    db.add(
        WalletEntry(
            worker_id=request.worker_id,
            kind="topup",
            amount=request.amount,
            topup_request_id=request.id,
        )
    )
    db.add(
        AdminAction(
            admin_id=actor.id,
            action="approve_topup",
            target=f"topup_request:{request.id}",
        )
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise WalletError(
            "Top-up request has already been reviewed", status_code=409
        ) from exc
    db.refresh(request)
    return request


def reject_topup(db: Session, actor, topup_id: int) -> TopupRequest:
    _require_admin(actor)
    request = _lock_topup(db, topup_id)
    now = datetime.now(timezone.utc)
    request.status = "rejected"
    request.reviewed_at = now
    request.reviewed_by = actor.id
    db.add(
        AdminAction(
            admin_id=actor.id,
            action="reject_topup",
            target=f"topup_request:{request.id}",
        )
    )
    db.commit()
    db.refresh(request)
    return request


def grant_free_credit(
    db: Session, actor, worker_id: UUID, amount: int | None = None
) -> WalletEntry:
    _require_admin(actor)
    worker = db.scalar(
        select(Worker)
        .where(Worker.user_id == worker_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if worker is None:
        raise WalletError("Worker not found", status_code=404)
    if amount is None:
        credit_amount = int(billing.get_platform_settings(db).free_credit_rupees)
    else:
        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            raise WalletError(
                "Free credit amount must be a positive whole number",
                status_code=422,
            )
        credit_amount = amount
    existing = db.scalar(
        select(WalletEntry.id).where(
            WalletEntry.worker_id == worker_id,
            WalletEntry.kind == "free_credit",
        )
    )
    if existing is not None:
        raise WalletError(
            "Free credit has already been granted to this worker", status_code=409
        )
    entry = WalletEntry(
        worker_id=worker_id, kind="free_credit", amount=credit_amount
    )
    db.add(entry)
    db.add(
        AdminAction(
            admin_id=actor.id,
            action="grant_free_credit",
            target=f"worker:{worker_id}",
        )
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise WalletError(
            "Free credit has already been granted to this worker", status_code=409
        ) from exc
    db.refresh(entry)
    return entry
