import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.core.security import create_access_token
from app.models import Job, Service, User, WalletEntry, Worker
from app.services import jobs as jobs_service
from app.services.jobs import JobError

PKT = timezone(timedelta(hours=5))
LAHORE_LAT = 31.5204
LAHORE_LNG = 74.3587


def unique_phone() -> str:
    return f"03{uuid.uuid4().int % 10**9:09d}"


def make_user(
    db,
    *,
    role="customer",
    name=None,
    phone=None,
    blocked=False,
    managed=False,
) -> User:
    user = User(
        name=name or f"Test {role}",
        phone=phone or unique_phone(),
        password_hash="not-a-real-hash",
        role=role,
        blocked=blocked,
        managed_by_admin=managed,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def make_service(db, *, active=True, prefix="job-service") -> Service:
    service = Service(
        name_en=f"{prefix}-{uuid.uuid4().hex[:8]}",
        name_ur="ٹیسٹ سروس",
        active=active,
    )
    db.add(service)
    db.commit()
    db.refresh(service)
    return service


def add_wallet(db, worker_id, amount: int, kind: str = "topup") -> WalletEntry:
    entry = WalletEntry(worker_id=worker_id, job_id=None, kind=kind, amount=amount)
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def make_worker(
    db,
    service: Service,
    *,
    verified=True,
    available=True,
    fee=200,
    name=None,
    blocked=False,
    managed=False,
    wallet: int | None = None,
):
    user = make_user(
        db,
        role="worker",
        name=name,
        blocked=blocked,
        managed=managed,
    )
    worker = Worker(
        user_id=user.id,
        service_id=service.id,
        area="Gulberg, Lahore",
        lat=LAHORE_LAT,
        lng=LAHORE_LNG,
        inspection_fee=fee,
        work_offered="House wiring, fan and switch repair",
        verified=verified,
        available=available,
    )
    db.add(worker)
    db.commit()
    db.refresh(worker)
    if wallet is not None:
        add_wallet(db, user.id, wallet)
    return user, worker


def auth_header(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role)}"}


def future_time(days=3, hour=5, minute=0) -> datetime:
    base = (datetime.now(timezone.utc) + timedelta(days=days)).replace(
        hour=hour, minute=minute, second=0, microsecond=0
    )
    return base


def parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def job_payload(
    worker_user: User,
    *,
    starts_at: datetime,
    ends_at: datetime | None = None,
    description="Kitchen fan stopped working and a switch is loose",
    address="House 12, Street 4, Gulberg, Lahore",
    lat=LAHORE_LAT,
    lng=LAHORE_LNG,
) -> dict:
    payload = {
        "worker_id": str(worker_user.id),
        "description": description,
        "address": address,
        "starts_at": starts_at.isoformat(),
    }
    if ends_at is not None:
        payload["ends_at"] = ends_at.isoformat()
    if lat is not None:
        payload["lat"] = lat
    if lng is not None:
        payload["lng"] = lng
    return payload


def create_job_via_api(client, customer: User, worker_user: User, **kwargs):
    return client.post(
        "/jobs",
        headers=auth_header(customer),
        json=job_payload(worker_user, **kwargs),
    )


def add_job(
    db,
    customer: User,
    worker_user: User,
    *,
    status="requested",
    starts_at: datetime,
    ends_at: datetime,
    worker_done=False,
    customer_done=False,
    labour_price=None,
    cancel_reason=None,
    expires_at=None,
    inspection_fee=200,
    description="Existing job",
    address="House 99, Existing Street",
) -> Job:
    job = Job(
        customer_id=customer.id,
        worker_id=worker_user.id,
        status=status,
        description=description,
        address=address,
        inspection_fee=inspection_fee,
        discount=0,
        labour_price=labour_price,
        cancel_reason=cancel_reason,
        expires_at=expires_at or (datetime.now(timezone.utc) + timedelta(minutes=10)),
        starts_at=starts_at,
        ends_at=ends_at,
        customer_done=customer_done,
        worker_done=worker_done,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def wallet_balance(db, worker_id) -> int:
    balance = db.scalar(
        select(func.coalesce(func.sum(WalletEntry.amount), 0)).where(
            WalletEntry.worker_id == worker_id
        )
    )
    return int(balance or 0)


def test_create_job_happy_path_defaults_expiry_timezone_and_snapshot(client, db_session):
    service = make_service(db_session)
    customer = make_user(db_session, name="Sara Customer")
    worker_user, _ = make_worker(
        db_session,
        service,
        name="Ali Worker",
        fee=250,
        wallet=500,
    )
    address = "House 12, Street 4, Gulberg, Lahore"
    starts_at = future_time(days=2, hour=5, minute=0)

    response = create_job_via_api(
        client,
        customer,
        worker_user,
        starts_at=starts_at,
        address=address,
    )
    assert response.status_code == 201
    data = response.json()

    assert data["status"] == "requested"
    assert data["customer_id"] == str(customer.id)
    assert data["worker_id"] == str(worker_user.id)
    assert data["customer_name"] == "Sara Customer"
    assert data["worker_name"] == "Ali Worker"
    assert data["description"] == "Kitchen fan stopped working and a switch is loose"
    assert data["inspection_fee"] == 250
    assert data["discount"] == 0
    assert data["customer_done"] is False
    assert data["worker_done"] is False
    for absent in (
        "address",
        "lat",
        "lng",
        "customer_phone",
        "worker_phone",
        "commission",
        "labour_price",
        "cancel_reason",
        "worker_done_at",
    ):
        assert absent not in data

    assert address not in response.text
    assert customer.phone not in response.text
    assert worker_user.phone not in response.text

    parsed_starts = parse_dt(data["starts_at"])
    parsed_ends = parse_dt(data["ends_at"])
    parsed_expires = parse_dt(data["expires_at"])
    parsed_created = parse_dt(data["created_at"])
    assert parsed_starts == starts_at
    assert parsed_ends == starts_at + timedelta(hours=2)
    assert parsed_created.tzinfo is not None
    assert abs((parsed_expires - parsed_created).total_seconds() - 600) < 2

    stored = db_session.get(Job, UUID(data["id"]))
    assert stored is not None
    assert stored.status == "requested"
    assert stored.inspection_fee == 250
    assert stored.discount == 0
    assert stored.address == address
    assert stored.lat == LAHORE_LAT
    assert stored.lng == LAHORE_LNG
    assert stored.commission is None

    # The fee is snapshotted from the worker profile when the request is created.
    worker = db_session.get(Worker, worker_user.id)
    worker.inspection_fee = 999
    db_session.commit()
    db_session.expire_all()
    assert db_session.get(Job, UUID(data["id"])).inspection_fee == 250

    # A naive timestamp is treated as Pakistan time.
    naive_start = future_time(days=3, hour=6, minute=0).replace(tzinfo=None)
    naive_response = client.post(
        "/jobs",
        headers=auth_header(customer),
        json={
            "worker_id": str(worker_user.id),
            "description": "Fan repair",
            "address": "House 5, Model Town",
            "starts_at": naive_start.isoformat(),
        },
    )
    assert naive_response.status_code == 201
    assert parse_dt(naive_response.json()["starts_at"]) == naive_start.replace(
        tzinfo=PKT
    )

    # Explicit ends_at is stored as sent.
    explicit_end = starts_at + timedelta(hours=3)
    explicit_response = client.post(
        "/jobs",
        headers=auth_header(customer),
        json={
            "worker_id": str(worker_user.id),
            "description": "Fan repair",
            "address": "House 5, Model Town",
            "starts_at": (starts_at + timedelta(days=1)).isoformat(),
            "ends_at": (explicit_end + timedelta(days=1)).isoformat(),
        },
    )
    assert explicit_response.status_code == 201
    assert parse_dt(explicit_response.json()["ends_at"]) == (
        explicit_end + timedelta(days=1)
    )


def test_create_job_auth_validation_and_unknown_worker(client, db_session):
    service = make_service(db_session)
    customer = make_user(db_session)
    worker_user, _ = make_worker(db_session, service, wallet=500)
    admin = make_user(db_session, role="admin")
    starts_at = future_time(days=2, hour=5)

    valid = job_payload(worker_user, starts_at=starts_at)
    assert client.post("/jobs", json=valid).status_code == 401
    assert (
        client.post("/jobs", json=valid, headers=auth_header(worker_user)).status_code
        == 403
    )
    assert (
        client.post("/jobs", json=valid, headers=auth_header(admin)).status_code == 403
    )

    bad_payloads = [
        {k: v for k, v in valid.items() if k != "worker_id"},
        {**valid, "description": "   "},
        {**valid, "address": "   "},
        {**valid, "inspection_fee": 1},
        {**valid, "discount": 100},
        {**valid, "lat": 91},
        {**valid, "lng": -181},
        {**valid, "lat": LAHORE_LAT, "lng": None},
        {k: v for k, v in valid.items() if k != "lng"},
        {**valid, "ends_at": starts_at.isoformat()},
        {**valid, "ends_at": (starts_at - timedelta(minutes=1)).isoformat()},
        {
            **valid,
            "starts_at": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
        },
    ]
    for payload in bad_payloads:
        response = client.post("/jobs", headers=auth_header(customer), json=payload)
        assert response.status_code == 422, payload

    unknown = client.post(
        "/jobs",
        headers=auth_header(customer),
        json={**valid, "worker_id": str(uuid.uuid4())},
    )
    assert unknown.status_code == 404

    not_a_worker = client.post(
        "/jobs",
        headers=auth_header(customer),
        json={**valid, "worker_id": str(customer.id)},
    )
    assert not_a_worker.status_code == 404


def test_create_job_enforces_status_balance_and_schedule(client, db_session):
    service = make_service(db_session)
    inactive_service = make_service(db_session, active=False)
    customer = make_user(db_session)
    starts_at = future_time(days=3, hour=5)

    def attempt(worker_user):
        return create_job_via_api(client, customer, worker_user, starts_at=starts_at)

    unverified_user, _ = make_worker(
        db_session, service, verified=False, wallet=500
    )
    assert attempt(unverified_user).status_code == 409

    unavailable_user, _ = make_worker(
        db_session, service, available=False, wallet=500
    )
    assert attempt(unavailable_user).status_code == 409

    blocked_user, _ = make_worker(
        db_session, service, blocked=True, wallet=500
    )
    assert attempt(blocked_user).status_code == 409

    inactive_service_user, _ = make_worker(
        db_session, inactive_service, wallet=500
    )
    assert attempt(inactive_service_user).status_code == 409

    no_wallet_user, _ = make_worker(db_session, service, wallet=None)
    assert attempt(no_wallet_user).status_code == 409

    zero_user, _ = make_worker(db_session, service, wallet=0)
    assert attempt(zero_user).status_code == 409

    negative_user, _ = make_worker(db_session, service, wallet=-5)
    assert attempt(negative_user).status_code == 409

    below_commission_user, _ = make_worker(db_session, service, wallet=19)
    assert attempt(below_commission_user).status_code == 409

    exact_commission_user, _ = make_worker(db_session, service, wallet=20)
    assert attempt(exact_commission_user).status_code == 201

    fee_205_below_user, _ = make_worker(db_session, service, fee=205, wallet=20)
    assert attempt(fee_205_below_user).status_code == 409

    fee_205_exact_user, _ = make_worker(db_session, service, fee=205, wallet=21)
    assert attempt(fee_205_exact_user).status_code == 201

    # A worker already committed at that time cannot receive requests.
    busy_user, _ = make_worker(db_session, service, wallet=500)
    add_job(
        db_session,
        customer,
        busy_user,
        status="accepted",
        starts_at=starts_at,
        ends_at=starts_at + timedelta(hours=1),
    )
    assert attempt(busy_user).status_code == 409
    assert (
        create_job_via_api(
            client,
            customer,
            busy_user,
            starts_at=starts_at + timedelta(hours=1, minutes=15),
        ).status_code
        == 409
    )
    assert (
        create_job_via_api(
            client,
            customer,
            busy_user,
            starts_at=starts_at + timedelta(hours=1, minutes=29),
        ).status_code
        == 409
    )
    assert (
        create_job_via_api(
            client,
            customer,
            busy_user,
            starts_at=starts_at + timedelta(hours=1, minutes=30),
        ).status_code
        == 201
    )

    # Pending requests do not block other pending requests for the same time.
    pending_user, _ = make_worker(db_session, service, wallet=500)
    assert attempt(pending_user).status_code == 201
    assert attempt(pending_user).status_code == 201


def test_jobs_list_and_detail_are_private_and_hide_contact_before_accept(
    client, db_session
):
    service = make_service(db_session)
    customer_one = make_user(db_session, name="Customer One")
    customer_two = make_user(db_session, name="Customer Two")
    worker_one, _ = make_worker(
        db_session, service, name="Worker One", wallet=500
    )
    worker_two, _ = make_worker(
        db_session, service, name="Worker Two", wallet=500
    )
    admin = make_user(db_session, role="admin")
    starts_at = future_time(days=4, hour=5)

    create_one = create_job_via_api(
        client,
        customer_one,
        worker_one,
        starts_at=starts_at,
        address="House 12, Secret Street One",
    )
    create_two = create_job_via_api(
        client,
        customer_two,
        worker_two,
        starts_at=starts_at,
        description="Bathroom tap is leaking",
        address="House 44, Secret Street Two",
    )
    assert create_one.status_code == 201
    assert create_two.status_code == 201
    job_one_id = create_one.json()["id"]
    job_two_id = create_two.json()["id"]

    assert client.get("/jobs").status_code == 401
    assert client.get(f"/jobs/{job_one_id}").status_code == 401
    assert client.get("/jobs", headers=auth_header(admin)).status_code == 403
    assert (
        client.get(f"/jobs/{job_one_id}", headers=auth_header(admin)).status_code
        == 403
    )

    expected_visibility = [
        (customer_one, {job_one_id}),
        (customer_two, {job_two_id}),
        (worker_one, {job_one_id}),
        (worker_two, {job_two_id}),
    ]
    for user, expected_ids in expected_visibility:
        response = client.get("/jobs", headers=auth_header(user))
        assert response.status_code == 200
        items = response.json()
        assert {item["id"] for item in items} == expected_ids
        for item in items:
            for hidden in (
                "address",
                "lat",
                "lng",
                "customer_phone",
                "worker_phone",
            ):
                assert hidden not in item
        assert "Secret Street" not in response.text
        assert customer_one.phone not in response.text
        assert worker_one.phone not in response.text
        assert customer_two.phone not in response.text
        assert worker_two.phone not in response.text

    detail_responses = [
        client.get(f"/jobs/{job_one_id}", headers=auth_header(customer_one)),
        client.get(f"/jobs/{job_one_id}", headers=auth_header(worker_one)),
    ]
    for response in detail_responses:
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "requested"
        for hidden in ("address", "lat", "lng", "customer_phone", "worker_phone"):
            assert hidden not in data
        assert "Secret Street One" not in response.text
        assert customer_one.phone not in response.text
        assert worker_one.phone not in response.text

    forbidden_details = [
        (customer_one, job_two_id),
        (worker_one, job_two_id),
        (customer_two, job_one_id),
        (worker_two, job_one_id),
    ]
    for user, job_id in forbidden_details:
        response = client.get(f"/jobs/{job_id}", headers=auth_header(user))
        assert response.status_code == 403
        assert "Secret Street" not in response.text
        assert customer_one.phone not in response.text
        assert worker_one.phone not in response.text

    assert (
        client.get(
            f"/jobs/{uuid.uuid4()}", headers=auth_header(customer_one)
        ).status_code
        == 404
    )
    assert (
        client.get("/jobs/not-a-uuid", headers=auth_header(customer_one)).status_code
        == 422
    )

    # Nobody except the assigned worker can answer the request.
    for method, path in (
        ("post", f"/jobs/{job_one_id}/accept"),
        ("post", f"/jobs/{job_one_id}/decline"),
    ):
        assert getattr(client, method)(path).status_code == 401
        assert (
            getattr(client, method)(path, headers=auth_header(customer_one)).status_code
            == 403
        )
        assert (
            getattr(client, method)(path, headers=auth_header(admin)).status_code == 403
        )
        assert (
            getattr(client, method)(path, headers=auth_header(worker_two)).status_code
            == 403
        )

    db_session.expire_all()
    assert db_session.get(Job, UUID(job_one_id)).status == "requested"


def test_accept_reveals_contact_only_to_job_parties_and_double_accept_fails(
    client, db_session
):
    service = make_service(db_session)
    customer = make_user(db_session, name="Sara Customer")
    stranger_customer = make_user(db_session, name="Stranger Customer")
    worker_user, _ = make_worker(
        db_session, service, name="Ali Worker", wallet=500
    )
    stranger_worker, _ = make_worker(
        db_session, service, name="Stranger Worker", wallet=500
    )
    starts_at = future_time(days=5, hour=5)
    address = "House 12, Street 4, Gulberg, Lahore"

    created = create_job_via_api(
        client, customer, worker_user, starts_at=starts_at, address=address
    )
    assert created.status_code == 201
    job_id = created.json()["id"]

    accepted = client.post(
        f"/jobs/{job_id}/accept", headers=auth_header(worker_user)
    )
    assert accepted.status_code == 200
    data = accepted.json()
    assert data["status"] == "accepted"
    assert data["address"] == address
    assert data["lat"] == LAHORE_LAT
    assert data["lng"] == LAHORE_LNG
    assert data["customer_phone"] == customer.phone
    assert data["worker_phone"] == worker_user.phone

    db_session.expire_all()
    assert db_session.get(Job, UUID(job_id)).status == "accepted"

    for user in (customer, worker_user):
        detail = client.get(f"/jobs/{job_id}", headers=auth_header(user))
        assert detail.status_code == 200
        body = detail.json()
        assert body["status"] == "accepted"
        assert body["address"] == address
        assert body["customer_phone"] == customer.phone
        assert body["worker_phone"] == worker_user.phone

    for stranger in (stranger_customer, stranger_worker):
        detail = client.get(f"/jobs/{job_id}", headers=auth_header(stranger))
        assert detail.status_code == 403
        assert address not in detail.text
        assert customer.phone not in detail.text
        assert worker_user.phone not in detail.text

    second_accept = client.post(
        f"/jobs/{job_id}/accept", headers=auth_header(worker_user)
    )
    assert second_accept.status_code == 409
    assert "already" in second_accept.json()["detail"].lower()

    decline_after_accept = client.post(
        f"/jobs/{job_id}/decline", headers=auth_header(worker_user)
    )
    assert decline_after_accept.status_code == 409

    db_session.expire_all()
    assert db_session.get(Job, UUID(job_id)).status == "accepted"


def test_decline_flow_and_cancelled_hides_contact(client, db_session):
    service = make_service(db_session)
    customer = make_user(db_session)
    other_worker, _ = make_worker(db_session, service, wallet=500)
    worker_user, _ = make_worker(db_session, service, wallet=500)
    starts_at = future_time(days=5, hour=6)
    address = "House 7, Decline Street"

    created = create_job_via_api(
        client, customer, worker_user, starts_at=starts_at, address=address
    )
    assert created.status_code == 201
    job_id = created.json()["id"]

    assert (
        client.post(
            f"/jobs/{job_id}/decline", headers=auth_header(other_worker)
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/jobs/{job_id}/decline", headers=auth_header(customer)
        ).status_code
        == 403
    )

    declined = client.post(
        f"/jobs/{job_id}/decline", headers=auth_header(worker_user)
    )
    assert declined.status_code == 200
    data = declined.json()
    assert data["status"] == "cancelled"
    assert data["cancel_reason"] == "Declined by worker"
    for hidden in ("address", "lat", "lng", "customer_phone", "worker_phone"):
        assert hidden not in data
    assert address not in declined.text
    assert customer.phone not in declined.text
    assert worker_user.phone not in declined.text

    customer_detail = client.get(f"/jobs/{job_id}", headers=auth_header(customer))
    assert customer_detail.status_code == 200
    assert customer_detail.json()["status"] == "cancelled"
    assert "address" not in customer_detail.json()

    assert (
        client.post(
            f"/jobs/{job_id}/decline", headers=auth_header(worker_user)
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/jobs/{job_id}/accept", headers=auth_header(worker_user)
        ).status_code
        == 409
    )

    db_session.expire_all()
    stored = db_session.get(Job, UUID(job_id))
    assert stored.status == "cancelled"
    assert stored.cancel_reason == "Declined by worker"


def test_expiry_is_checked_on_reads_accept_and_decline(client, db_session):
    service = make_service(db_session)
    customer = make_user(db_session)
    worker_user, _ = make_worker(db_session, service, wallet=500)
    starts_at = future_time(days=6, hour=5)

    def create_and_expire(offset_hours=0):
        response = create_job_via_api(
            client,
            customer,
            worker_user,
            starts_at=starts_at + timedelta(hours=offset_hours),
        )
        assert response.status_code == 201
        job_id = response.json()["id"]
        stored = db_session.get(Job, UUID(job_id))
        stored.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db_session.commit()
        return job_id

    # GET /jobs/{id} marks it expired and still hides contact.
    detail_job_id = create_and_expire(0)
    detail = client.get(f"/jobs/{detail_job_id}", headers=auth_header(customer))
    assert detail.status_code == 200
    assert detail.json()["status"] == "expired"
    for hidden in ("address", "lat", "lng", "customer_phone", "worker_phone"):
        assert hidden not in detail.json()
    db_session.expire_all()
    assert db_session.get(Job, UUID(detail_job_id)).status == "expired"

    # Accept marks it expired and returns 409.
    accept_job_id = create_and_expire(2)
    accept = client.post(
        f"/jobs/{accept_job_id}/accept", headers=auth_header(worker_user)
    )
    assert accept.status_code == 409
    assert "expired" in accept.json()["detail"].lower()
    db_session.expire_all()
    assert db_session.get(Job, UUID(accept_job_id)).status == "expired"

    # Decline marks it expired and returns 409.
    decline_job_id = create_and_expire(4)
    decline = client.post(
        f"/jobs/{decline_job_id}/decline", headers=auth_header(worker_user)
    )
    assert decline.status_code == 409
    assert "expired" in decline.json()["detail"].lower()
    db_session.expire_all()
    assert db_session.get(Job, UUID(decline_job_id)).status == "expired"

    # GET /jobs expires all stale unanswered requests before listing.
    list_job_one = create_and_expire(6)
    list_job_two = create_and_expire(8)
    fresh = create_job_via_api(
        client,
        customer,
        worker_user,
        starts_at=starts_at + timedelta(hours=10),
    )
    assert fresh.status_code == 201
    fresh_job_id = fresh.json()["id"]
    listing = client.get("/jobs", headers=auth_header(customer))
    assert listing.status_code == 200
    by_id = {item["id"]: item for item in listing.json()}
    assert by_id[list_job_one]["status"] == "expired"
    assert by_id[list_job_two]["status"] == "expired"
    assert by_id[fresh_job_id]["status"] == "requested"
    for job_id in (list_job_one, list_job_two):
        db_session.expire_all()
        assert db_session.get(Job, UUID(job_id)).status == "expired"

    # Nothing was deducted for expired requests.
    db_session.expire_all()
    assert wallet_balance(db_session, worker_user.id) == 500


def test_accept_rechecks_balance_and_worker_availability(client, db_session):
    service = make_service(db_session)
    customer = make_user(db_session)
    worker_user, _ = make_worker(db_session, service, fee=200, wallet=20)
    first_start = future_time(days=6, hour=5)
    second_start = future_time(days=7, hour=5)

    first = create_job_via_api(
        client, customer, worker_user, starts_at=first_start
    )
    assert first.status_code == 201
    first_id = first.json()["id"]

    add_wallet(db_session, worker_user.id, -1)
    low_balance = client.post(
        f"/jobs/{first_id}/accept", headers=auth_header(worker_user)
    )
    assert low_balance.status_code == 409
    db_session.expire_all()
    assert db_session.get(Job, UUID(first_id)).status == "requested"

    add_wallet(db_session, worker_user.id, 2)
    accepted = client.post(
        f"/jobs/{first_id}/accept", headers=auth_header(worker_user)
    )
    assert accepted.status_code == 200

    second = create_job_via_api(
        client, customer, worker_user, starts_at=second_start
    )
    assert second.status_code == 201
    second_id = second.json()["id"]

    worker = db_session.get(Worker, worker_user.id)
    worker.available = False
    db_session.commit()
    assert (
        client.post(
            f"/jobs/{second_id}/accept", headers=auth_header(worker_user)
        ).status_code
        == 409
    )

    db_session.expire_all()
    worker = db_session.get(Worker, worker_user.id)
    worker.available = True
    worker.verified = False
    db_session.commit()
    assert (
        client.post(
            f"/jobs/{second_id}/accept", headers=auth_header(worker_user)
        ).status_code
        == 409
    )

    db_session.expire_all()
    worker = db_session.get(Worker, worker_user.id)
    worker.verified = True
    db_session.commit()
    service_row = db_session.get(Service, service.id)
    service_row.active = False
    db_session.commit()
    assert (
        client.post(
            f"/jobs/{second_id}/accept", headers=auth_header(worker_user)
        ).status_code
        == 409
    )

    db_session.expire_all()
    service_row = db_session.get(Service, service.id)
    service_row.active = True
    db_session.commit()
    add_wallet(db_session, worker_user.id, -21)
    assert wallet_balance(db_session, worker_user.id) == 0
    assert (
        client.post(
            f"/jobs/{second_id}/accept", headers=auth_header(worker_user)
        ).status_code
        == 409
    )

    add_wallet(db_session, worker_user.id, 20)
    assert (
        client.post(
            f"/jobs/{second_id}/accept", headers=auth_header(worker_user)
        ).status_code
        == 200
    )
    db_session.expire_all()
    assert db_session.get(Job, UUID(second_id)).status == "accepted"


def test_accept_overlap_and_30_minute_travel_gap(client, db_session):
    service = make_service(db_session)
    customer = make_user(db_session)
    worker_user, _ = make_worker(db_session, service, wallet=500)
    day = future_time(days=8, hour=5, minute=0)  # 10:00 Pakistan time

    def create_at(start: datetime, length=timedelta(hours=1)):
        response = create_job_via_api(
            client,
            customer,
            worker_user,
            starts_at=start,
            ends_at=start + length,
        )
        assert response.status_code == 201, response.text
        return response.json()["id"]

    main_id = create_at(day)  # 10:00-11:00; busy until 11:30
    overlap_id = create_at(day + timedelta(hours=1, minutes=15))  # 11:15
    gap_exact_id = create_at(day + timedelta(hours=1, minutes=30))  # 11:30
    before_conflict_id = create_at(
        day - timedelta(hours=1, minutes=29),
    )  # 08:31-09:31; busy until 10:01
    before_ok_id = create_at(
        day - timedelta(hours=1, minutes=30),
    )  # 08:30-09:30; busy until 10:00

    assert (
        client.post(f"/jobs/{main_id}/accept", headers=auth_header(worker_user))
        .status_code
        == 200
    )

    overlap = client.post(
        f"/jobs/{overlap_id}/accept", headers=auth_header(worker_user)
    )
    assert overlap.status_code == 409
    assert "busy" in overlap.json()["detail"].lower()
    db_session.expire_all()
    assert db_session.get(Job, UUID(overlap_id)).status == "requested"

    assert (
        client.post(
            f"/jobs/{before_conflict_id}/accept", headers=auth_header(worker_user)
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/jobs/{gap_exact_id}/accept", headers=auth_header(worker_user)
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/jobs/{before_ok_id}/accept", headers=auth_header(worker_user)
        ).status_code
        == 200
    )

    # New requests are also rejected at creation when they clash with an accepted job.
    conflict_create = create_job_via_api(
        client,
        customer,
        worker_user,
        starts_at=day + timedelta(hours=1, minutes=15),
        ends_at=day + timedelta(hours=2, minutes=15),
    )
    assert conflict_create.status_code == 409


def test_accept_respects_active_statuses_and_worker_done(client, db_session):
    service = make_service(db_session)
    customer = make_user(db_session)
    worker_one, _ = make_worker(db_session, service, wallet=500)
    worker_two, _ = make_worker(db_session, service, wallet=500)
    day = future_time(days=9, hour=5)

    # A priced job blocks an overlapping accept created before it was priced.
    requested = create_job_via_api(
        client,
        customer,
        worker_one,
        starts_at=day,
        ends_at=day + timedelta(hours=1),
    )
    assert requested.status_code == 201
    requested_id = requested.json()["id"]
    priced_job = add_job(
        db_session,
        customer,
        worker_one,
        status="priced",
        starts_at=day,
        ends_at=day + timedelta(hours=1),
    )
    assert (
        client.post(
            f"/jobs/{requested_id}/accept", headers=auth_header(worker_one)
        ).status_code
        == 409
    )

    # Once that job is cancelled it no longer blocks.
    db_session.expire_all()
    stored_priced = db_session.get(Job, priced_job.id)
    stored_priced.status = "cancelled"
    db_session.commit()
    assert (
        client.post(
            f"/jobs/{requested_id}/accept", headers=auth_header(worker_one)
        ).status_code
        == 200
    )

    # A finished job (worker_done = true) frees the worker's schedule.
    done_job = add_job(
        db_session,
        customer,
        worker_two,
        status="accepted",
        starts_at=day,
        ends_at=day + timedelta(hours=1),
        worker_done=True,
    )
    assert done_job.worker_done is True
    requested_two = create_job_via_api(
        client,
        customer,
        worker_two,
        starts_at=day,
        ends_at=day + timedelta(hours=1),
    )
    assert requested_two.status_code == 201
    assert (
        client.post(
            f"/jobs/{requested_two.json()['id']}/accept",
            headers=auth_header(worker_two),
        ).status_code
        == 200
    )


def test_accept_maps_database_overlap_constraint_to_409(db_session, monkeypatch):
    service = make_service(db_session)
    customer = make_user(db_session)
    worker_user, _ = make_worker(db_session, service, wallet=500)
    day = future_time(days=11, hour=5)

    add_job(
        db_session,
        customer,
        worker_user,
        status="accepted",
        starts_at=day,
        ends_at=day + timedelta(hours=1),
    )
    requested = add_job(
        db_session,
        customer,
        worker_user,
        status="requested",
        starts_at=day + timedelta(minutes=30),
        ends_at=day + timedelta(hours=1, minutes=30),
    )

    # Bypass the application check so the database no_overlap constraint fires.
    monkeypatch.setattr(jobs_service, "_has_schedule_conflict", lambda *a, **k: False)

    with pytest.raises(JobError) as exc:
        jobs_service.accept_job(
            db_session,
            SimpleNamespace(id=worker_user.id, role="worker"),
            requested.id,
        )
    assert exc.value.status_code == 409
    assert "busy" in exc.value.detail.lower()
    db_session.expire_all()
    assert db_session.get(Job, requested.id).status == "requested"


def test_concurrent_accepts_for_same_worker_are_serialized(db_session):
    service = make_service(db_session)
    customer = make_user(db_session)
    worker_user, _ = make_worker(db_session, service, wallet=500)
    day = future_time(days=10, hour=5)
    first = add_job(
        db_session,
        customer,
        worker_user,
        status="requested",
        starts_at=day,
        ends_at=day + timedelta(hours=1),
    )
    second = add_job(
        db_session,
        customer,
        worker_user,
        status="requested",
        starts_at=day + timedelta(minutes=30),
        ends_at=day + timedelta(hours=1, minutes=30),
    )
    job_ids = [first.id, second.id]
    barrier = threading.Barrier(2)

    def accept(job_id):
        with SessionLocal() as session:
            barrier.wait(timeout=10)
            try:
                result = jobs_service.accept_job(
                    session,
                    SimpleNamespace(id=worker_user.id, role="worker"),
                    job_id,
                )
                return ("accepted", str(result.id))
            except JobError as exc:
                return ("error", exc.status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(accept, job_ids))

    accepted = [outcome for outcome in outcomes if outcome[0] == "accepted"]
    errors = [outcome for outcome in outcomes if outcome[0] == "error"]
    assert len(accepted) == 1, outcomes
    assert errors == [("error", 409)], outcomes

    db_session.expire_all()
    statuses = sorted(
        db_session.get(Job, job_id).status for job_id in job_ids
    )
    assert statuses == ["accepted", "requested"]
