import math
from datetime import datetime, timedelta, timezone

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.models import Job, Review, Service, User, WalletEntry, Worker
from app.schemas.worker import NearbyWorkerOut, WorkerProfileUpdate
from app.services.commission import calculate_commission

PKT = timezone(timedelta(hours=5))
EARTH_RADIUS_KM = 6371.0088
ACTIVE_JOB_STATUSES = ("accepted", "priced", "approved")
REQUIRED_PROFILE_FIELDS = ("service_id", "area", "lat", "lng", "inspection_fee")


class WorkerError(Exception):
    def __init__(self, detail: str, status_code: int = 400) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def normalize_starts_at(value: datetime) -> datetime:
    """Treat a timezone-naive starts_at as Pakistan time."""
    if value.tzinfo is None:
        return value.replace(tzinfo=PKT)
    return value


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)
    a = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    )
    a = min(1.0, max(0.0, a))
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def approximate_location(lat: float, lng: float) -> tuple[float, float]:
    """Return a coarse (~1 km grid) location, never exact coordinates."""
    approx_lat = round(float(lat), 2)
    approx_lng = round(float(lng), 2)
    return (0.0 if approx_lat == 0 else approx_lat, 0.0 if approx_lng == 0 else approx_lng)


def _get_active_service(db: Session, service_id: int) -> Service:
    service = db.get(Service, service_id)
    if service is None or not service.active:
        raise WorkerError("Service not found or inactive", status_code=404)
    return service


def update_worker_profile(
    db: Session, user: User, data: WorkerProfileUpdate
) -> Worker:
    changes = data.model_dump(exclude_unset=True)
    worker = db.get(Worker, user.id)

    if worker is None:
        missing = [field for field in REQUIRED_PROFILE_FIELDS if field not in changes]
        if missing:
            raise WorkerError(
                "Worker profile is incomplete; required fields: " + ", ".join(missing),
                status_code=422,
            )
        _get_active_service(db, changes["service_id"])
        available = changes.pop("available", False)
        worker = Worker(
            user_id=user.id,
            verified=False,
            available=bool(available),
            **changes,
        )
        db.add(worker)
    else:
        if "service_id" in changes:
            _get_active_service(db, changes["service_id"])
        for field, value in changes.items():
            setattr(worker, field, value)

    db.commit()
    db.refresh(worker)
    return worker


def find_nearby_workers(
    db: Session,
    *,
    service_id: int,
    starts_at: datetime,
    lat: float,
    lng: float,
) -> list[NearbyWorkerOut]:
    service = db.get(Service, service_id)
    if service is None or not service.active:
        raise WorkerError("Service not found or inactive", status_code=404)

    starts_at = normalize_starts_at(starts_at)
    busy = exists().where(
        Job.worker_id == Worker.user_id,
        Job.status.in_(ACTIVE_JOB_STATUSES),
        Job.worker_done.is_(False),
        Job.starts_at <= starts_at,
        Job.ends_at > starts_at - timedelta(minutes=30),
    )

    balance_subquery = (
        select(
            WalletEntry.worker_id.label("worker_id"),
            func.sum(WalletEntry.amount).label("balance"),
        )
        .group_by(WalletEntry.worker_id)
        .subquery()
    )
    review_subquery = (
        select(
            Job.worker_id.label("worker_id"),
            func.avg(Review.rating).label("rating"),
            func.count(Review.job_id).label("review_count"),
        )
        .join(Review, Review.job_id == Job.id)
        .where(Job.status == "completed", Review.hidden.is_(False))
        .group_by(Job.worker_id)
        .subquery()
    )

    stmt = (
        select(
            Worker.user_id,
            User.name,
            Worker.service_id,
            Worker.area,
            Worker.work_offered,
            Worker.inspection_fee,
            Worker.lat,
            Worker.lng,
            func.coalesce(balance_subquery.c.balance, 0).label("balance"),
            review_subquery.c.rating.label("rating"),
            review_subquery.c.review_count.label("review_count"),
        )
        .join(User, User.id == Worker.user_id)
        .join(Service, Service.id == Worker.service_id)
        .outerjoin(balance_subquery, balance_subquery.c.worker_id == Worker.user_id)
        .outerjoin(review_subquery, review_subquery.c.worker_id == Worker.user_id)
        .where(
            Worker.service_id == service_id,
            Service.active.is_(True),
            Worker.verified.is_(True),
            Worker.available.is_(True),
            User.role == "worker",
            User.blocked.is_(False),
            ~busy,
        )
    )

    results: list[NearbyWorkerOut] = []
    for row in db.execute(stmt).all():
        balance = int(row.balance or 0)
        commission = calculate_commission(int(row.inspection_fee))
        if balance <= 0 or balance < commission:
            continue

        distance_km = round(
            haversine_km(lat, lng, float(row.lat), float(row.lng)), 2
        )
        approx_lat, approx_lng = approximate_location(row.lat, row.lng)
        rating = round(float(row.rating), 2) if row.rating is not None else 0.0
        results.append(
            NearbyWorkerOut(
                worker_id=row.user_id,
                name=row.name,
                service_id=row.service_id,
                area=row.area,
                work_offered=row.work_offered,
                inspection_fee=row.inspection_fee,
                rating=rating,
                review_count=int(row.review_count or 0),
                distance_km=distance_km,
                approx_lat=approx_lat,
                approx_lng=approx_lng,
            )
        )

    results.sort(key=lambda worker: (worker.distance_km, str(worker.worker_id)))
    return results
