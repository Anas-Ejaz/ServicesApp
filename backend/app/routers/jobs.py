from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import require_customer, require_roles, require_worker
from app.models import User
from app.schemas.job import JobCancel, JobCreate, JobExtend, JobOut, JobPrice
from app.services import jobs as jobs_service
from app.services.jobs import JobError

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _raise_job_error(exc: JobError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.post("", response_model=JobOut, status_code=201, response_model_exclude_none=True)
def create_job(
    payload: JobCreate,
    user: User = Depends(require_customer),
    db: Session = Depends(get_db),
) -> JobOut:
    try:
        return jobs_service.create_job(db, user, payload)
    except JobError as exc:
        _raise_job_error(exc)


@router.get("", response_model=list[JobOut], response_model_exclude_none=True)
def list_jobs(
    user: User = Depends(require_roles("customer", "worker")),
    db: Session = Depends(get_db),
) -> list[JobOut]:
    try:
        return jobs_service.list_jobs(db, user)
    except JobError as exc:
        _raise_job_error(exc)


@router.get("/{job_id}", response_model=JobOut, response_model_exclude_none=True)
def get_job(
    job_id: UUID,
    user: User = Depends(require_roles("customer", "worker")),
    db: Session = Depends(get_db),
) -> JobOut:
    try:
        return jobs_service.get_job(db, user, job_id)
    except JobError as exc:
        _raise_job_error(exc)


@router.post(
    "/{job_id}/accept", response_model=JobOut, response_model_exclude_none=True
)
def accept_job(
    job_id: UUID,
    user: User = Depends(require_worker),
    db: Session = Depends(get_db),
) -> JobOut:
    try:
        return jobs_service.accept_job(db, user, job_id)
    except JobError as exc:
        _raise_job_error(exc)


@router.post(
    "/{job_id}/decline", response_model=JobOut, response_model_exclude_none=True
)
def decline_job(
    job_id: UUID,
    user: User = Depends(require_worker),
    db: Session = Depends(get_db),
) -> JobOut:
    try:
        return jobs_service.decline_job(db, user, job_id)
    except JobError as exc:
        _raise_job_error(exc)


@router.post(
    "/{job_id}/price", response_model=JobOut, response_model_exclude_none=True
)
def price_job(
    job_id: UUID,
    payload: JobPrice,
    user: User = Depends(require_worker),
    db: Session = Depends(get_db),
) -> JobOut:
    try:
        return jobs_service.price_job(db, user, job_id, payload)
    except JobError as exc:
        _raise_job_error(exc)


@router.post(
    "/{job_id}/approve", response_model=JobOut, response_model_exclude_none=True
)
def approve_job(
    job_id: UUID,
    user: User = Depends(require_customer),
    db: Session = Depends(get_db),
) -> JobOut:
    try:
        return jobs_service.approve_job(db, user, job_id)
    except JobError as exc:
        _raise_job_error(exc)


@router.post(
    "/{job_id}/reject", response_model=JobOut, response_model_exclude_none=True
)
def reject_job(
    job_id: UUID,
    user: User = Depends(require_customer),
    db: Session = Depends(get_db),
) -> JobOut:
    try:
        return jobs_service.reject_job(db, user, job_id)
    except JobError as exc:
        _raise_job_error(exc)


@router.post(
    "/{job_id}/complete", response_model=JobOut, response_model_exclude_none=True
)
def complete_job(
    job_id: UUID,
    user: User = Depends(require_roles("customer", "worker")),
    db: Session = Depends(get_db),
) -> JobOut:
    try:
        return jobs_service.complete_job(db, user, job_id)
    except JobError as exc:
        _raise_job_error(exc)


@router.post(
    "/{job_id}/extend", response_model=JobOut, response_model_exclude_none=True
)
def extend_job(
    job_id: UUID,
    payload: JobExtend,
    user: User = Depends(require_worker),
    db: Session = Depends(get_db),
) -> JobOut:
    try:
        return jobs_service.extend_job(db, user, job_id, payload)
    except JobError as exc:
        _raise_job_error(exc)


@router.post(
    "/{job_id}/cancel", response_model=JobOut, response_model_exclude_none=True
)
def cancel_job(
    job_id: UUID,
    payload: JobCancel | None = None,
    user: User = Depends(require_roles("customer", "worker")),
    db: Session = Depends(get_db),
) -> JobOut:
    try:
        return jobs_service.cancel_job(db, user, job_id, payload)
    except JobError as exc:
        _raise_job_error(exc)
