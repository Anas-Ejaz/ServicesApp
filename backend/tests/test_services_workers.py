import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core.security import create_access_token
from app.models import Job, Review, Service, User, WalletEntry, Worker
from app.services.commission import calculate_commission
from app.services.workers import haversine_km

PKT = timezone(timedelta(hours=5))
LAHORE_LAT = 31.5204
LAHORE_LNG = 74.3587


def unique_phone() -> str:
    return f"03{uuid.uuid4().int % 10**9:09d}"


def make_service(db, *, active=True, prefix="test-service") -> Service:
    service = Service(
        name_en=f"{prefix}-{uuid.uuid4().hex[:8]}",
        name_ur="ٹیسٹ سروس",
        active=active,
    )
    db.add(service)
    db.commit()
    db.refresh(service)
    return service


def make_user(
    db,
    *,
    role="worker",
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


def add_wallet(db, worker_id, amount: int, kind: str = "topup", job_id=None) -> WalletEntry:
    entry = WalletEntry(worker_id=worker_id, job_id=job_id, kind=kind, amount=amount)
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
    lat=LAHORE_LAT,
    lng=LAHORE_LNG,
    area="Gulberg, Lahore",
    work_offered="House wiring",
    name=None,
    blocked=False,
    managed=False,
    user=None,
):
    user = user or make_user(
        db, role="worker", name=name, blocked=blocked, managed=managed
    )
    worker = Worker(
        user_id=user.id,
        service_id=service.id,
        area=area,
        lat=lat,
        lng=lng,
        inspection_fee=fee,
        work_offered=work_offered,
        verified=verified,
        available=available,
    )
    db.add(worker)
    db.commit()
    db.refresh(worker)
    return user, worker


def auth_header(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role)}"}


def make_job(
    db,
    customer: User,
    worker: User,
    *,
    status="accepted",
    starts_at: datetime,
    ends_at: datetime,
    worker_done=False,
    inspection_fee=200,
) -> Job:
    job = Job(
        customer_id=customer.id,
        worker_id=worker.id,
        status=status,
        description="Test job",
        address="House 1, Test Street",
        inspection_fee=inspection_fee,
        expires_at=starts_at - timedelta(minutes=10),
        starts_at=starts_at,
        ends_at=ends_at,
        worker_done=worker_done,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def nearby_params(service_id: int, starts_at: datetime | str, lat=LAHORE_LAT, lng=LAHORE_LNG):
    return {
        "service_id": service_id,
        "starts_at": starts_at.isoformat() if isinstance(starts_at, datetime) else starts_at,
        "lat": lat,
        "lng": lng,
    }


def test_get_services_returns_only_active_sorted_and_public(client, db_session):
    inactive = make_service(db_session, active=False, prefix="inactive-service")
    active = make_service(db_session, active=True, prefix="active-service")

    response = client.get("/services")

    assert response.status_code == 200
    data = response.json()
    ids = [item["id"] for item in data]
    assert ids == sorted(ids)
    names = {item["name_en"]: item for item in data}
    assert {"electrician", "plumber", "carpenter", "painter"} <= set(names)
    assert inactive.name_en not in names
    assert active.name_en in names
    assert set(names[active.name_en]) == {"id", "name_en", "name_ur"}


def test_patch_workers_me_requires_worker_account(client, db_session):
    service = make_service(db_session)
    payload = {
        "service_id": service.id,
        "area": "Gulberg, Lahore",
        "lat": LAHORE_LAT,
        "lng": LAHORE_LNG,
        "inspection_fee": 200,
    }

    assert client.patch("/workers/me", json=payload).status_code == 401

    customer = make_user(db_session, role="customer")
    response = client.patch("/workers/me", json=payload, headers=auth_header(customer))
    assert response.status_code == 403

    admin = make_user(db_session, role="admin")
    response = client.patch("/workers/me", json=payload, headers=auth_header(admin))
    assert response.status_code == 403

    managed = make_user(db_session, role="worker", managed=True)
    response = client.patch("/workers/me", json=payload, headers=auth_header(managed))
    assert response.status_code == 403

    worker = make_user(db_session, role="worker")
    response = client.patch("/workers/me", json=payload, headers=auth_header(worker))
    assert response.status_code == 200


def test_worker_can_create_and_update_own_profile(client, db_session):
    service = make_service(db_session)
    worker = make_user(db_session, role="worker")
    headers = auth_header(worker)

    create = client.patch(
        "/workers/me",
        headers=headers,
        json={
            "service_id": service.id,
            "area": "  Gulberg, Lahore  ",
            "lat": LAHORE_LAT,
            "lng": LAHORE_LNG,
            "inspection_fee": 200,
            "work_offered": "House wiring, fan and switch repair",
            "available": True,
        },
    )
    assert create.status_code == 200
    body = create.json()
    assert body == {
        "user_id": str(worker.id),
        "service_id": service.id,
        "area": "Gulberg, Lahore",
        "lat": LAHORE_LAT,
        "lng": LAHORE_LNG,
        "inspection_fee": 200,
        "work_offered": "House wiring, fan and switch repair",
        "verified": False,
        "available": True,
    }

    stored = db_session.get(Worker, worker.id)
    assert stored is not None
    assert stored.verified is False
    assert stored.available is True

    update = client.patch(
        "/workers/me",
        headers=headers,
        json={
            "available": False,
            "inspection_fee": 350,
            "area": "Model Town, Lahore",
            "work_offered": None,
        },
    )
    assert update.status_code == 200
    updated = update.json()
    assert updated["available"] is False
    assert updated["inspection_fee"] == 350
    assert updated["area"] == "Model Town, Lahore"
    assert updated["work_offered"] is None
    assert updated["service_id"] == service.id
    assert updated["lat"] == LAHORE_LAT
    assert updated["verified"] is False

    db_session.expire_all()
    stored = db_session.get(Worker, worker.id)
    assert stored.inspection_fee == 350
    assert stored.available is False
    assert stored.work_offered is None


def test_worker_patch_only_updates_own_profile(client, db_session):
    service = make_service(db_session)
    worker_one = make_user(db_session, role="worker")
    worker_two, profile_two = make_worker(db_session, service, fee=200)

    response = client.patch(
        "/workers/me",
        headers=auth_header(worker_one),
        json={
            "service_id": service.id,
            "area": "Johar Town, Lahore",
            "lat": LAHORE_LAT,
            "lng": LAHORE_LNG,
            "inspection_fee": 150,
            "available": True,
        },
    )
    assert response.status_code == 200

    db_session.expire_all()
    profile_one = db_session.get(Worker, worker_one.id)
    profile_two_after = db_session.get(Worker, profile_two.user_id)
    assert profile_one.inspection_fee == 150
    assert profile_one.area == "Johar Town, Lahore"
    assert profile_two_after.inspection_fee == 200
    assert profile_two_after.area == profile_two.area


def test_worker_patch_validation_and_missing_profile_fields(client, db_session):
    service = make_service(db_session)
    inactive = make_service(db_session, active=False)
    worker = make_user(db_session, role="worker")
    headers = auth_header(worker)

    assert client.patch("/workers/me", headers=headers, json={}).status_code == 422
    assert (
        client.patch("/workers/me", headers=headers, json={"available": True}).status_code
        == 422
    )
    assert (
        client.patch(
            "/workers/me",
            headers=headers,
            json={"service_id": service.id, "verified": True},
        ).status_code
        == 422
    )

    full = {
        "service_id": service.id,
        "area": "Gulberg, Lahore",
        "lat": LAHORE_LAT,
        "lng": LAHORE_LNG,
        "inspection_fee": 200,
    }
    invalid_payloads = [
        {**full, "inspection_fee": -1},
        {**full, "inspection_fee": 1_000_001},
        {**full, "lat": 91},
        {**full, "lng": -181},
        {**full, "area": "   "},
        {**full, "work_offered": "x" * 1001},
        {**full, "available": None},
        {**full, "area": None},
        {**full, "service_id": 0},
    ]
    for payload in invalid_payloads:
        response = client.patch("/workers/me", headers=headers, json=payload)
        assert response.status_code == 422, payload

    unknown_service = client.patch(
        "/workers/me", headers=headers, json={**full, "service_id": 9_999_999}
    )
    assert unknown_service.status_code == 404

    inactive_service = client.patch(
        "/workers/me", headers=headers, json={**full, "service_id": inactive.id}
    )
    assert inactive_service.status_code == 404

    assert db_session.get(Worker, worker.id) is None


def test_nearby_requires_login_and_valid_parameters(client, db_session):
    service = make_service(db_session)
    customer = make_user(db_session, role="customer")
    worker = make_user(db_session, role="worker")
    day = datetime(2026, 12, 28, 10, 0, tzinfo=PKT)

    params = nearby_params(service.id, day)
    assert client.get("/workers/nearby", params=params).status_code == 401

    headers = auth_header(worker)
    assert client.get("/workers/nearby", params=params, headers=headers).status_code == 200

    customer_headers = auth_header(customer)
    assert (
        client.get("/workers/nearby", params=params, headers=customer_headers).status_code
        == 200
    )

    unknown_service = client.get(
        "/workers/nearby",
        params=nearby_params(9_999_999, day),
        headers=headers,
    )
    assert unknown_service.status_code == 404

    inactive = make_service(db_session, active=False)
    assert (
        client.get(
            "/workers/nearby",
            params=nearby_params(inactive.id, day),
            headers=headers,
        ).status_code
        == 404
    )

    bad_queries = [
        nearby_params(service.id, day, lat=91),
        nearby_params(service.id, day, lat=-91),
        nearby_params(service.id, day, lng=181),
        nearby_params(service.id, day, lng=-181),
        nearby_params(service.id, "not-a-date"),
        {"starts_at": day.isoformat(), "lat": LAHORE_LAT, "lng": LAHORE_LNG},
        {"service_id": service.id, "lat": LAHORE_LAT, "lng": LAHORE_LNG},
        nearby_params(0, day),
    ]
    for query in bad_queries:
        response = client.get("/workers/nearby", params=query, headers=headers)
        assert response.status_code == 422, query


def test_nearby_filters_and_keeps_managed_workers_visible(client, db_session):
    service_a = make_service(db_session)
    service_b = make_service(db_session)
    service_inactive = make_service(db_session, active=False)
    day = datetime(2026, 12, 28, 10, 0, tzinfo=PKT)
    customer = make_user(db_session, role="customer")

    good_user, _ = make_worker(
        db_session, service_a, name="Good Worker", fee=200
    )
    add_wallet(db_session, good_user.id, 500)

    managed_user, _ = make_worker(
        db_session, service_a, name="Managed Worker", fee=200, managed=True
    )
    add_wallet(db_session, managed_user.id, 500)

    unverified_user, _ = make_worker(
        db_session, service_a, name="Unverified Worker", verified=False
    )
    add_wallet(db_session, unverified_user.id, 500)

    unavailable_user, _ = make_worker(
        db_session, service_a, name="Unavailable Worker", available=False
    )
    add_wallet(db_session, unavailable_user.id, 500)

    blocked_user, _ = make_worker(
        db_session, service_a, name="Blocked Worker", blocked=True
    )
    add_wallet(db_session, blocked_user.id, 500)

    other_service_user, _ = make_worker(
        db_session, service_b, name="Other Service Worker"
    )
    add_wallet(db_session, other_service_user.id, 500)

    inactive_service_user, _ = make_worker(
        db_session, service_inactive, name="Inactive Service Worker"
    )
    add_wallet(db_session, inactive_service_user.id, 500)

    response = client.get(
        "/workers/nearby",
        params=nearby_params(service_a.id, day),
        headers=auth_header(customer),
    )
    assert response.status_code == 200
    data = response.json()
    returned_ids = {item["worker_id"] for item in data}
    assert returned_ids == {str(good_user.id), str(managed_user.id)}

    for item in data:
        assert set(item) == {
            "worker_id",
            "name",
            "service_id",
            "area",
            "work_offered",
            "inspection_fee",
            "rating",
            "review_count",
            "distance_km",
            "approx_lat",
            "approx_lng",
        }
        assert "phone" not in item
        assert "address" not in item
        assert "lat" not in item
        assert "lng" not in item

    other_response = client.get(
        "/workers/nearby",
        params=nearby_params(service_b.id, day),
        headers=auth_header(customer),
    )
    assert other_response.status_code == 200
    assert {item["worker_id"] for item in other_response.json()} == {
        str(other_service_user.id)
    }


def test_commission_rounds_half_up():
    assert calculate_commission(200) == 20
    assert calculate_commission(205) == 21
    assert calculate_commission(204) == 20
    assert calculate_commission(5) == 1
    assert calculate_commission(4) == 0
    assert calculate_commission(0) == 0
    assert calculate_commission(200, 7) == 14
    assert calculate_commission(205, 7) == 14
    with pytest.raises(ValueError):
        calculate_commission(-1)


def test_nearby_requires_positive_balance_at_least_commission(client, db_session):
    service = make_service(db_session)
    day = datetime(2026, 12, 28, 10, 0, tzinfo=PKT)
    customer = make_user(db_session, role="customer")

    def add_worker(name, fee, entries):
        user, _ = make_worker(db_session, service, name=name, fee=fee)
        for amount, kind in entries:
            add_wallet(db_session, user.id, amount, kind=kind)
        return user

    no_wallet = add_worker("No Wallet", 200, [])
    zero = add_worker("Zero Balance", 200, [(0, "topup")])
    negative = add_worker("Negative Balance", 200, [(-5, "commission")])
    below_commission = add_worker("Below Commission", 200, [(19, "topup")])
    exactly_commission = add_worker("Exactly Commission", 200, [(20, "topup")])
    fee_205_below = add_worker("Fee 205 Below", 205, [(20, "topup")])
    fee_205_exact = add_worker("Fee 205 Exact", 205, [(21, "topup")])
    fee_100_exact = add_worker("Fee 100 Exact", 100, [(10, "topup")])
    fee_100_below = add_worker("Fee 100 Below", 100, [(9, "topup")])
    summed_below = add_worker(
        "Summed Below", 200, [(50, "topup"), (-35, "commission")]
    )
    summed_exact = add_worker(
        "Summed Exact", 200, [(50, "topup"), (-30, "commission")]
    )

    response = client.get(
        "/workers/nearby",
        params=nearby_params(service.id, day),
        headers=auth_header(customer),
    )
    assert response.status_code == 200
    returned_ids = {item["worker_id"] for item in response.json()}
    assert returned_ids == {
        str(exactly_commission.id),
        str(fee_205_exact.id),
        str(fee_100_exact.id),
        str(summed_exact.id),
    }
    for hidden in (no_wallet, zero, negative, below_commission, fee_205_below, fee_100_below, summed_below):
        assert str(hidden.id) not in returned_ids


def test_nearby_hides_busy_workers_with_30_minute_travel_gap(client, db_session):
    service = make_service(db_session)
    customer = make_user(db_session, role="customer")
    day = datetime(2026, 12, 28, 10, 0, tzinfo=PKT)
    headers = auth_header(customer)

    busy_user, _ = make_worker(db_session, service, name="Busy Worker")
    add_wallet(db_session, busy_user.id, 500)
    make_job(
        db_session,
        customer,
        busy_user,
        status="accepted",
        starts_at=day,
        ends_at=day + timedelta(hours=1),
    )

    def visible_at(starts_at: datetime | str) -> set[str]:
        response = client.get(
            "/workers/nearby",
            params=nearby_params(service.id, starts_at),
            headers=headers,
        )
        assert response.status_code == 200
        return {item["worker_id"] for item in response.json()}

    busy_id = str(busy_user.id)
    assert busy_id not in visible_at(day)
    assert busy_id not in visible_at(day + timedelta(minutes=30))
    assert busy_id not in visible_at(day + timedelta(hours=1))
    assert busy_id not in visible_at(day + timedelta(hours=1, minutes=29))
    assert busy_id in visible_at(day + timedelta(hours=1, minutes=30))
    assert busy_id in visible_at(day - timedelta(minutes=1))
    # Naive starts_at is treated as Pakistan time, so 10:00 still hides him.
    assert busy_id not in visible_at("2026-12-28T10:00:00")


def test_nearby_busy_only_for_accepted_priced_approved_and_not_done(client, db_session):
    service = make_service(db_session)
    customer = make_user(db_session, role="customer")
    day = datetime(2026, 12, 29, 10, 0, tzinfo=PKT)
    end = day + timedelta(hours=1)

    statuses = [
        "requested",
        "accepted",
        "priced",
        "approved",
        "completed",
        "cancelled",
        "rejected",
        "expired",
        "under_review",
    ]
    users_by_status = {}
    for status in statuses:
        user, _ = make_worker(db_session, service, name=f"Worker {status}")
        add_wallet(db_session, user.id, 500)
        make_job(
            db_session,
            customer,
            user,
            status=status,
            starts_at=day,
            ends_at=end,
        )
        users_by_status[status] = user

    done_user, _ = make_worker(db_session, service, name="Worker done")
    add_wallet(db_session, done_user.id, 500)
    make_job(
        db_session,
        customer,
        done_user,
        status="accepted",
        starts_at=day,
        ends_at=end,
        worker_done=True,
    )

    response = client.get(
        "/workers/nearby",
        params=nearby_params(service.id, day),
        headers=auth_header(customer),
    )
    assert response.status_code == 200
    returned_ids = {item["worker_id"] for item in response.json()}

    assert str(users_by_status["accepted"].id) not in returned_ids
    assert str(users_by_status["priced"].id) not in returned_ids
    assert str(users_by_status["approved"].id) not in returned_ids
    assert str(done_user.id) in returned_ids
    for status in ("requested", "completed", "cancelled", "rejected", "expired", "under_review"):
        assert str(users_by_status[status].id) in returned_ids


def test_nearby_distance_sorting_and_private_approximate_location(client, db_session):
    service = make_service(db_session)
    customer = make_user(db_session, role="customer")
    day = datetime(2026, 12, 28, 10, 0, tzinfo=PKT)

    same = make_user(db_session, role="worker", name="Same Point Worker", phone="03001112223")
    make_worker(
        db_session,
        service,
        user=same,
        lat=LAHORE_LAT,
        lng=LAHORE_LNG,
    )
    add_wallet(db_session, same.id, 500)

    near = make_user(db_session, role="worker", name="Near Worker", phone="03001112224")
    make_worker(
        db_session,
        service,
        user=near,
        lat=31.5214,
        lng=74.3594,
    )
    add_wallet(db_session, near.id, 500)

    far = make_user(db_session, role="worker", name="Far Worker", phone="03001112225")
    make_worker(
        db_session,
        service,
        user=far,
        lat=31.6204,
        lng=74.4587,
    )
    add_wallet(db_session, far.id, 500)

    response = client.get(
        "/workers/nearby",
        params=nearby_params(service.id, day),
        headers=auth_header(customer),
    )
    assert response.status_code == 200
    data = response.json()
    assert [item["worker_id"] for item in data] == [
        str(same.id),
        str(near.id),
        str(far.id),
    ]

    assert data[0]["distance_km"] == 0.0
    assert data[1]["distance_km"] == round(
        haversine_km(LAHORE_LAT, LAHORE_LNG, 31.5214, 74.3594), 2
    )
    assert data[2]["distance_km"] == round(
        haversine_km(LAHORE_LAT, LAHORE_LNG, 31.6204, 74.4587), 2
    )
    assert data[0]["distance_km"] < data[1]["distance_km"] < data[2]["distance_km"]

    near_result = data[1]
    assert near_result["approx_lat"] == 31.52
    assert near_result["approx_lng"] == 74.36
    assert near_result["approx_lat"] != 31.5214
    assert near_result["approx_lng"] != 74.3594

    body_text = response.text
    for phone in ("03001112223", "03001112224", "03001112225"):
        assert phone not in body_text
    assert "74.3594" not in body_text
    assert "31.5214" not in body_text
    assert "House 1" not in body_text


def test_nearby_rating_and_review_count_exclude_hidden_and_uncompleted(client, db_session):
    service = make_service(db_session)
    customer = make_user(db_session, role="customer")
    day = datetime(2026, 12, 28, 10, 0, tzinfo=PKT)

    rated_user, _ = make_worker(db_session, service, name="Rated Worker")
    add_wallet(db_session, rated_user.id, 500)
    for index, (rating, hidden, status) in enumerate(
        [(5, False, "completed"), (4, False, "completed"), (1, True, "completed"), (2, False, "cancelled")]
    ):
        starts = day + timedelta(days=index)
        job = make_job(
            db_session,
            customer,
            rated_user,
            status=status,
            starts_at=starts,
            ends_at=starts + timedelta(hours=1),
        )
        db_session.add(Review(job_id=job.id, rating=rating, comment="Test review", hidden=hidden))
        db_session.commit()

    unrated_user, _ = make_worker(db_session, service, name="Unrated Worker")
    add_wallet(db_session, unrated_user.id, 500)

    response = client.get(
        "/workers/nearby",
        params=nearby_params(service.id, day),
        headers=auth_header(customer),
    )
    assert response.status_code == 200
    by_id = {item["worker_id"]: item for item in response.json()}
    assert by_id[str(rated_user.id)]["rating"] == 4.5
    assert by_id[str(rated_user.id)]["review_count"] == 2
    assert by_id[str(unrated_user.id)]["rating"] == 0.0
    assert by_id[str(unrated_user.id)]["review_count"] == 0
