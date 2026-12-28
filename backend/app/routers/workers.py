import math
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_user, require_worker
from app.models import User
from app.schemas.worker import NearbyWorkerOut, WorkerProfileOut, WorkerProfileUpdate
from app.services import workers as worker_service
from app.services.workers import WorkerError

router = APIRouter(prefix="/workers", tags=["workers"])


def _raise_worker_error(exc: WorkerError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.patch("/me", response_model=WorkerProfileOut)
def update_my_profile(
    payload: WorkerProfileUpdate,
    user: User = Depends(require_worker),
    db: Session = Depends(get_db),
) -> WorkerProfileOut:
    try:
        return worker_service.update_worker_profile(db, user, payload)
    except WorkerError as exc:
        _raise_worker_error(exc)


@router.get("/nearby", response_model=list[NearbyWorkerOut])
def nearby_workers(
    service_id: int = Query(..., gt=0),
    starts_at: datetime = Query(...),
    lat: float = Query(..., ge=-90, le=90),
    lng: float = Query(..., ge=-180, le=180),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[NearbyWorkerOut]:
    if not (math.isfinite(lat) and math.isfinite(lng)):
        raise HTTPException(
            status_code=422, detail="lat and lng must be finite numbers"
        )
    try:
        return worker_service.find_nearby_workers(
            db,
            service_id=service_id,
            starts_at=starts_at,
            lat=lat,
            lng=lng,
        )
    except WorkerError as exc:
        _raise_worker_error(exc)
