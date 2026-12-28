import uuid
from datetime import datetime, timedelta, timezone
from uuid import UUID

from app.models import Job
from tests.test_jobs import (
    PKT,
    add_job,
    auth_header,
    create_job_via_api,
    future_time,
    make_service,
    make_user,
    make_worker,
    parse_dt,
)


def test_step6_full_price_approve_complete_flow_and_actors(client, db_session):
    service = make_service(db_session)
    customer = make_user(db_session, name="Customer One")
    stranger_customer = make_user(db_session, name="Customer Two")
    worker_user, _ = make_worker(db_session, service, name="Worker One", wallet=500)
    stranger_worker, _ = make_worker(db_session, service, name="Worker Two", wallet=500)
    admin = make_user(db_session, role="admin")
    starts_at = future_time(days=2, hour=5)
    address = "House 12, Secret Street One"

    created = create_job_via_api(
        client, customer, worker_user, starts_at=starts_at, address=address
    )
    assert created.status_code == 201
    job_id = created.json()["id"]

    # Every Step 6 endpoint rejects unauthenticated, admin and non-participant callers.
    action_requests = [
        ("price", customer, {"labour_price": 300}),
        ("price", stranger_worker, {"labour_price": 300}),
        ("approve", worker_user, None),
        ("approve", stranger_customer, None),
        ("reject", worker_user, None),
        ("reject", stranger_customer, None),
        ("complete", stranger_customer, None),
        ("complete", stranger_worker, None),
        ("extend", customer, {"ends_at": (starts_at + timedelta(hours=3)).isoformat()}),
        ("extend", stranger_worker, {"ends_at": (starts_at + timedelta(hours=3)).isoformat()}),
        ("cancel", stranger_customer, {"reason": "Not mine"}),
        ("cancel", stranger_worker, {"reason": "Not mine"}),
    ]
    for action, user, body in action_requests:
        kwargs = {"json": body} if body is not None else {}
        response = client.post(
            f"/jobs/{job_id}/{action}", headers=auth_header(user), **kwargs
        )
        assert response.status_code == 403, (action, user.role, response.text)
        assert address not in response.text
    for action in ("price", "approve", "reject", "complete", "extend", "cancel"):
        kwargs = {"json": {"labour_price": 300}} if action == "price" else {}
        if action == "extend":
            kwargs = {"json": {"ends_at": (starts_at + timedelta(hours=3)).isoformat()}}
        assert client.post(f"/jobs/{job_id}/{action}", **kwargs).status_code == 401
        assert (
            client.post(
                f"/jobs/{job_id}/{action}", headers=auth_header(admin), **kwargs
            ).status_code
            == 403
        )
    # Unknown ids return 404 for valid participants on every action.
    missing_id = uuid.uuid4()
    for action, user, body in (
        ("price", worker_user, {"labour_price": 300}),
        ("approve", customer, None),
        ("reject", customer, None),
        ("complete", customer, None),
        ("complete", worker_user, None),
        ("extend", worker_user, {"ends_at": (starts_at + timedelta(hours=3)).isoformat()}),
        ("cancel", customer, {"reason": "Missing"}),
        ("cancel", worker_user, {"reason": "Missing"}),
    ):
        kwargs = {"json": body} if body is not None else {}
        response = client.post(
            f"/jobs/{missing_id}/{action}", headers=auth_header(user), **kwargs
        )
        assert response.status_code == 404, (action, response.text)

    # Customer cancellation from requested is allowed (tested below), so only
    # the transitions forbidden from requested are checked here.
    for action, user, body in (
        ("price", worker_user, {"labour_price": 300}),
        ("approve", customer, None),
        ("reject", customer, None),
        ("complete", customer, None),
        ("complete", worker_user, None),
        ("extend", worker_user, {"ends_at": (starts_at + timedelta(hours=3)).isoformat()}),
        ("cancel", worker_user, {"reason": "Changed"}),
    ):
        kwargs = {"json": body} if body is not None else {}
        response = client.post(
            f"/jobs/{job_id}/{action}", headers=auth_header(user), **kwargs
        )
        assert response.status_code == 409, (action, response.text)

    db_session.expire_all()
    stored = db_session.get(Job, UUID(job_id))
    assert stored.status == "requested"
    assert stored.labour_price is None

    accepted = client.post(f"/jobs/{job_id}/accept", headers=auth_header(worker_user))
    assert accepted.status_code == 200

    # Price validation.
    invalid_price_bodies = [
        {},
        {"labour_price": -1},
        {"labour_price": True},
        {"labour_price": "300"},
        {"labour_price": 300.5},
        {"labour_price": 1_000_001},
        {"labour_price": 300, "inspection_fee": 1},
    ]
    for body in invalid_price_bodies:
        response = client.post(
            f"/jobs/{job_id}/price", headers=auth_header(worker_user), json=body
        )
        assert response.status_code == 422, (body, response.text)
    no_body_price = client.post(
        f"/jobs/{job_id}/price", headers=auth_header(worker_user)
    )
    assert no_body_price.status_code == 422

    priced = client.post(
        f"/jobs/{job_id}/price",
        headers=auth_header(worker_user),
        json={"labour_price": 350},
    )
    assert priced.status_code == 200
    data = priced.json()
    assert data["status"] == "priced"
    assert data["labour_price"] == 350
    assert data["address"] == address
    assert data["customer_phone"] == customer.phone
    assert data["worker_phone"] == worker_user.phone
    assert data["extension_clash"] is False
    db_session.expire_all()
    stored = db_session.get(Job, UUID(job_id))
    assert stored.status == "priced"
    assert stored.labour_price == 350

    second_price = client.post(
        f"/jobs/{job_id}/price",
        headers=auth_header(worker_user),
        json={"labour_price": 400},
    )
    assert second_price.status_code == 409
    db_session.expire_all()
    assert db_session.get(Job, UUID(job_id)).labour_price == 350

    approve_by_worker = client.post(
        f"/jobs/{job_id}/approve", headers=auth_header(worker_user)
    )
    assert approve_by_worker.status_code == 403
    approve_by_stranger = client.post(
        f"/jobs/{job_id}/approve", headers=auth_header(stranger_customer)
    )
    assert approve_by_stranger.status_code == 403

    approved = client.post(f"/jobs/{job_id}/approve", headers=auth_header(customer))
    assert approved.status_code == 200
    data = approved.json()
    assert data["status"] == "approved"
    assert data["labour_price"] == 350
    assert data["customer_done"] is False
    assert data["worker_done"] is False
    assert "worker_done_at" not in data
    db_session.expire_all()
    assert db_session.get(Job, UUID(job_id)).status == "approved"

    for action, user, body in (
        ("approve", customer, None),
        ("reject", customer, None),
        ("price", worker_user, {"labour_price": 350}),
    ):
        kwargs = {"json": body} if body is not None else {}
        response = client.post(
            f"/jobs/{job_id}/{action}", headers=auth_header(user), **kwargs
        )
        assert response.status_code == 409

    original_ends_at = parse_dt(data["ends_at"])
    customer_done = client.post(
        f"/jobs/{job_id}/complete", headers=auth_header(customer)
    )
    assert customer_done.status_code == 200
    data = customer_done.json()
    assert data["status"] == "approved"
    assert data["customer_done"] is True
    assert data["worker_done"] is False
    assert "worker_done_at" not in data
    assert parse_dt(data["ends_at"]) == original_ends_at
    db_session.expire_all()
    stored = db_session.get(Job, UUID(job_id))
    assert stored.status == "approved"
    assert stored.customer_done is True
    assert stored.worker_done is False
    assert stored.ends_at == original_ends_at

    assert (
        client.post(
            f"/jobs/{job_id}/complete", headers=auth_header(customer)
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/jobs/{job_id}/extend",
            headers=auth_header(worker_user),
            json={"ends_at": (starts_at + timedelta(hours=4)).isoformat()},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/jobs/{job_id}/cancel",
            headers=auth_header(customer),
            json={"reason": "Too late"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/jobs/{job_id}/cancel",
            headers=auth_header(worker_user),
            json={"reason": "Too late"},
        ).status_code
        == 409
    )

    now_before = datetime.now(timezone.utc)
    worker_done = client.post(
        f"/jobs/{job_id}/complete", headers=auth_header(worker_user)
    )
    assert worker_done.status_code == 200
    data = worker_done.json()
    assert data["status"] == "completed"
    assert data["customer_done"] is True
    assert data["worker_done"] is True
    assert parse_dt(data["ends_at"]) == starts_at + timedelta(minutes=1)
    worker_done_at = parse_dt(data["worker_done_at"])
    assert worker_done_at.tzinfo is not None
    assert abs((worker_done_at - now_before).total_seconds()) < 10
    db_session.expire_all()
    stored = db_session.get(Job, UUID(job_id))
    assert stored.status == "completed"
    assert stored.customer_done is True
    assert stored.worker_done is True
    assert stored.worker_done_at is not None
    assert stored.ends_at == starts_at + timedelta(minutes=1)

    for action, user, body in (
        ("price", worker_user, {"labour_price": 1}),
        ("approve", customer, None),
        ("reject", customer, None),
        ("complete", customer, None),
        ("complete", worker_user, None),
        ("extend", worker_user, {"ends_at": (starts_at + timedelta(hours=5)).isoformat()}),
        ("cancel", customer, {"reason": "Too late"}),
        ("cancel", worker_user, {"reason": "Too late"}),
    ):
        kwargs = {"json": body} if body is not None else {}
        response = client.post(
            f"/jobs/{job_id}/{action}", headers=auth_header(user), **kwargs
        )
        assert response.status_code == 409, (action, response.text)
    db_session.expire_all()
    assert db_session.get(Job, UUID(job_id)).status == "completed"

    for user in (customer, worker_user):
        detail = client.get(f"/jobs/{job_id}", headers=auth_header(user))
        assert detail.status_code == 200
        assert detail.json()["status"] == "completed"
        assert detail.json()["address"] == address
        assert detail.json()["customer_phone"] == customer.phone
        assert detail.json()["worker_phone"] == worker_user.phone
    stranger_detail = client.get(
        f"/jobs/{job_id}", headers=auth_header(stranger_customer)
    )
    assert stranger_detail.status_code == 403
    assert address not in stranger_detail.text


def test_worker_done_sets_ends_at_now_clamped_to_minimum(client, db_session):
    service = make_service(db_session)
    customer = make_user(db_session)
    now = datetime.now(timezone.utc)

    # Ends after now: worker marks done early, ends_at becomes now.
    worker_one, _ = make_worker(db_session, service)
    early_start = now - timedelta(hours=1)
    early_original_end = now + timedelta(hours=2)
    early_job = add_job(
        db_session,
        customer,
        worker_one,
        status="approved",
        starts_at=early_start,
        ends_at=early_original_end,
    )
    before = datetime.now(timezone.utc)
    response = client.post(
        f"/jobs/{early_job.id}/complete", headers=auth_header(worker_one)
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "approved"
    assert data["worker_done"] is True
    assert data["customer_done"] is False
    new_end = parse_dt(data["ends_at"])
    assert abs((new_end - before).total_seconds()) < 10
    assert new_end < early_original_end
    assert new_end >= early_start + timedelta(minutes=1)
    worker_done_at = parse_dt(data["worker_done_at"])
    assert worker_done_at >= early_start
    worker_done_again = client.post(
        f"/jobs/{early_job.id}/complete", headers=auth_header(worker_one)
    )
    assert worker_done_again.status_code == 409
    # Customer completing after the worker finishes the job without changing
    # the worker's adjusted ends_at.
    customer_finish = client.post(
        f"/jobs/{early_job.id}/complete", headers=auth_header(customer)
    )
    assert customer_finish.status_code == 200
    data = customer_finish.json()
    assert data["status"] == "completed"
    assert data["customer_done"] is True
    assert data["worker_done"] is True
    assert parse_dt(data["ends_at"]) == new_end
    assert parse_dt(data["worker_done_at"]) == worker_done_at

    # Never before starts_at plus one minute.
    worker_two, _ = make_worker(db_session, service)
    future_start = now + timedelta(hours=1)
    future_end = now + timedelta(hours=3)
    future_job = add_job(
        db_session,
        customer,
        worker_two,
        status="approved",
        starts_at=future_start,
        ends_at=future_end,
    )
    response = client.post(
        f"/jobs/{future_job.id}/complete", headers=auth_header(worker_two)
    )
    assert response.status_code == 200
    assert parse_dt(response.json()["ends_at"]) == future_start + timedelta(minutes=1)

    # Already ended: ends_at is left unchanged.
    worker_three, _ = make_worker(db_session, service)
    past_start = now - timedelta(hours=4)
    past_end = now - timedelta(hours=1)
    past_job = add_job(
        db_session,
        customer,
        worker_three,
        status="approved",
        starts_at=past_start,
        ends_at=past_end,
    )
    response = client.post(
        f"/jobs/{past_job.id}/complete", headers=auth_header(worker_three)
    )
    assert response.status_code == 200
    assert parse_dt(response.json()["ends_at"]) == past_end
    assert parse_dt(response.json()["worker_done_at"]) is not None

    # Customer alone does not change ends_at or status; both sides complete it.
    worker_four, _ = make_worker(db_session, service)
    both_start = now + timedelta(hours=2)
    both_end = now + timedelta(hours=4)
    both_job = add_job(
        db_session,
        customer,
        worker_four,
        status="approved",
        starts_at=both_start,
        ends_at=both_end,
    )
    customer_response = client.post(
        f"/jobs/{both_job.id}/complete", headers=auth_header(customer)
    )
    assert customer_response.status_code == 200
    assert customer_response.json()["status"] == "approved"
    assert customer_response.json()["customer_done"] is True
    assert parse_dt(customer_response.json()["ends_at"]) == both_end
    worker_response = client.post(
        f"/jobs/{both_job.id}/complete", headers=auth_header(worker_four)
    )
    assert worker_response.status_code == 200
    assert worker_response.json()["status"] == "completed"
    assert parse_dt(worker_response.json()["ends_at"]) == both_start + timedelta(minutes=1)

    # Complete is not allowed before approval.
    for index, status in enumerate(("requested", "accepted", "priced")):
        worker_extra, _ = make_worker(db_session, service)
        job = add_job(
            db_session,
            customer,
            worker_extra,
            status=status,
            starts_at=now + timedelta(days=30 + index),
            ends_at=now + timedelta(days=30 + index, hours=2),
        )
        assert (
            client.post(f"/jobs/{job.id}/complete", headers=auth_header(customer))
            .status_code
            == 409
        )
        assert (
            client.post(f"/jobs/{job.id}/complete", headers=auth_header(worker_extra))
            .status_code
            == 409
        )


def test_extend_lengthens_and_flags_clash_for_admin(client, db_session):
    service = make_service(db_session)
    customer = make_user(db_session)
    worker_user, _ = make_worker(db_session, service, wallet=500)
    other_worker, _ = make_worker(db_session, service, wallet=500)
    admin = make_user(db_session, role="admin")
    day = future_time(days=4, hour=5)  # 10:00 Pakistan time
    now = datetime.now(timezone.utc)

    job_a = add_job(
        db_session,
        customer,
        worker_user,
        status="approved",
        labour_price=300,
        starts_at=day,
        ends_at=day + timedelta(hours=1),
    )
    job_b = add_job(
        db_session,
        customer,
        worker_user,
        status="accepted",
        starts_at=day + timedelta(hours=1, minutes=30),
        ends_at=day + timedelta(hours=2, minutes=30),
    )
    job_c = add_job(
        db_session,
        customer,
        worker_user,
        status="priced",
        labour_price=300,
        starts_at=day + timedelta(hours=5),
        ends_at=day + timedelta(hours=6),
    )
    job_d = add_job(
        db_session,
        customer,
        worker_user,
        status="accepted",
        starts_at=day + timedelta(hours=10),
        ends_at=day + timedelta(hours=11),
    )
    job_requested = add_job(
        db_session,
        customer,
        worker_user,
        status="requested",
        starts_at=day + timedelta(hours=14),
        ends_at=day + timedelta(hours=15),
    )
    job_worker_done = add_job(
        db_session,
        customer,
        worker_user,
        status="approved",
        labour_price=300,
        worker_done=True,
        starts_at=day + timedelta(hours=18),
        ends_at=day + timedelta(hours=19),
    )
    job_customer_done = add_job(
        db_session,
        customer,
        worker_user,
        status="approved",
        labour_price=300,
        customer_done=True,
        starts_at=day + timedelta(hours=20),
        ends_at=day + timedelta(hours=21),
    )
    job_past = add_job(
        db_session,
        customer,
        worker_user,
        status="accepted",
        starts_at=now - timedelta(hours=3),
        ends_at=now - timedelta(hours=2),
    )

    extend_c = day + timedelta(hours=7)
    for user, expected in (
        (customer, 403),
        (other_worker, 403),
        (admin, 403),
    ):
        response = client.post(
            f"/jobs/{job_c.id}/extend",
            headers=auth_header(user),
            json={"ends_at": extend_c.isoformat()},
        )
        assert response.status_code == expected
    assert (
        client.post(
            f"/jobs/{job_c.id}/extend",
            json={"ends_at": extend_c.isoformat()},
        ).status_code
        == 401
    )
    assert (
        client.post(
            f"/jobs/{uuid.uuid4()}/extend",
            headers=auth_header(worker_user),
            json={"ends_at": extend_c.isoformat()},
        ).status_code
        == 404
    )

    bad_bodies = [
        {},
        {"ends_at": extend_c.isoformat(), "extra": 1},
        {"ends_at": "not-a-date"},
        {"ends_at": job_c.ends_at.isoformat()},
        {"ends_at": (job_c.ends_at - timedelta(minutes=1)).isoformat()},
    ]
    for body in bad_bodies:
        response = client.post(
            f"/jobs/{job_c.id}/extend",
            headers=auth_header(worker_user),
            json=body,
        )
        assert response.status_code == 422, (body, response.text)
    no_body_extend = client.post(
        f"/jobs/{job_c.id}/extend", headers=auth_header(worker_user)
    )
    assert no_body_extend.status_code == 422

    # Later than current ends_at, but still in the past.
    past_response = client.post(
        f"/jobs/{job_past.id}/extend",
        headers=auth_header(worker_user),
        json={"ends_at": (now - timedelta(minutes=90)).isoformat()},
    )
    assert past_response.status_code == 422

    # Non-clashing extension keeps status and does not flag a clash.
    response = client.post(
        f"/jobs/{job_c.id}/extend",
        headers=auth_header(worker_user),
        json={"ends_at": extend_c.isoformat()},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "priced"
    assert parse_dt(data["ends_at"]) == extend_c
    assert data["extension_clash"] is False
    db_session.expire_all()
    stored = db_session.get(Job, job_c.id)
    assert stored.status == "priced"
    assert stored.ends_at == extend_c
    assert stored.extension_clash is False

    # A naive timestamp is treated as Pakistan time.
    naive_target = day + timedelta(hours=8)
    naive_text = naive_target.astimezone(PKT).replace(tzinfo=None).isoformat()
    response = client.post(
        f"/jobs/{job_c.id}/extend",
        headers=auth_header(worker_user),
        json={"ends_at": naive_text},
    )
    assert response.status_code == 200
    assert parse_dt(response.json()["ends_at"]) == naive_target

    # Accepted jobs can be extended too.
    extend_d = day + timedelta(hours=12)
    response = client.post(
        f"/jobs/{job_d.id}/extend",
        headers=auth_header(worker_user),
        json={"ends_at": extend_d.isoformat()},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
    assert parse_dt(response.json()["ends_at"]) == extend_d
    assert response.json()["extension_clash"] is False

    # Extending into the next job (even only through the 30-minute travel gap)
    # succeeds and flags the clash for the admin.
    clash_end = day + timedelta(hours=1, minutes=10)
    response = client.post(
        f"/jobs/{job_a.id}/extend",
        headers=auth_header(worker_user),
        json={"ends_at": clash_end.isoformat()},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "approved"
    assert parse_dt(data["ends_at"]) == clash_end
    assert data["extension_clash"] is True
    db_session.expire_all()
    stored_a = db_session.get(Job, job_a.id)
    stored_b = db_session.get(Job, job_b.id)
    assert stored_a.ends_at == clash_end
    assert stored_a.extension_clash is True
    assert stored_b.extension_clash is False
    assert stored_b.ends_at == day + timedelta(hours=2, minutes=30)

    # Resolve the other job; the flagged job still counts as busy in app checks.
    cancelled_b = client.post(
        f"/jobs/{job_b.id}/cancel",
        headers=auth_header(customer),
        json={"reason": "Admin rescheduled"},
    )
    assert cancelled_b.status_code == 200
    assert cancelled_b.json()["status"] == "cancelled"
    busy_create = create_job_via_api(
        client,
        customer,
        worker_user,
        starts_at=day + timedelta(hours=1, minutes=20),
        ends_at=day + timedelta(hours=2, minutes=20),
    )
    assert busy_create.status_code == 409

    # Extending again without a clash clears the flag.
    clear_end = day + timedelta(hours=2)
    response = client.post(
        f"/jobs/{job_a.id}/extend",
        headers=auth_header(worker_user),
        json={"ends_at": clear_end.isoformat()},
    )
    assert response.status_code == 200, response.text
    assert parse_dt(response.json()["ends_at"]) == clear_end
    assert response.json()["extension_clash"] is False
    db_session.expire_all()
    stored_a = db_session.get(Job, job_a.id)
    assert stored_a.extension_clash is False
    assert stored_a.ends_at == clear_end

    # Requested requests and jobs already marked done cannot be extended.
    for job in (job_requested, job_worker_done, job_customer_done):
        response = client.post(
            f"/jobs/{job.id}/extend",
            headers=auth_header(worker_user),
            json={"ends_at": (day + timedelta(hours=25)).isoformat()},
        )
        assert response.status_code == 409, (job.status, response.text)


def test_customer_cancel_final_and_worker_cancel_under_review(client, db_session):
    service = make_service(db_session)
    customer = make_user(db_session)
    stranger_customer = make_user(db_session)
    worker_user, _ = make_worker(db_session, service, wallet=500)
    stranger_worker, _ = make_worker(db_session, service, wallet=500)
    admin = make_user(db_session, role="admin")
    starts_at = future_time(days=5, hour=5)
    address = "House 77, Secret Cancel Street"

    def body_or_none(body):
        return {"json": body} if body is not None else {}

    # Cancelling a fresh request with a reason.
    created = create_job_via_api(
        client, customer, worker_user, starts_at=starts_at, address=address
    )
    assert created.status_code == 201
    request_id = created.json()["id"]

    for user, body, expected in (
        (stranger_customer, {"reason": "Not mine"}, 403),
        (stranger_worker, {"reason": "Not mine"}, 403),
        (admin, {"reason": "Not mine"}, 403),
    ):
        response = client.post(
            f"/jobs/{request_id}/cancel", headers=auth_header(user), **body_or_none(body)
        )
        assert response.status_code == expected
    assert (
        client.post(
            f"/jobs/{request_id}/cancel", json={"reason": "Not mine"}
        ).status_code
        == 401
    )

    # A worker cannot use /cancel on a pending request; /decline is for that.
    worker_pending = client.post(
        f"/jobs/{request_id}/cancel",
        headers=auth_header(worker_user),
        json={"reason": "Cannot make it"},
    )
    assert worker_pending.status_code == 409
    assert "decline" in worker_pending.json()["detail"].lower()

    for body in (
        {"reason": "   "},
        {"reason": "x" * 501},
        {"reason": "Changed", "extra": 1},
        {"reason": 123},
    ):
        response = client.post(
            f"/jobs/{request_id}/cancel", headers=auth_header(customer), json=body
        )
        assert response.status_code == 422, (body, response.text)

    cancelled = client.post(
        f"/jobs/{request_id}/cancel",
        headers=auth_header(customer),
        json={"reason": "  Changed plans  "},
    )
    assert cancelled.status_code == 200, cancelled.text
    data = cancelled.json()
    assert data["status"] == "cancelled"
    assert data["cancel_reason"] == "Changed plans"
    for hidden in ("address", "lat", "lng", "customer_phone", "worker_phone"):
        assert hidden not in data
    assert address not in cancelled.text
    assert customer.phone not in cancelled.text
    assert worker_user.phone not in cancelled.text
    db_session.expire_all()
    stored = db_session.get(Job, UUID(request_id))
    assert stored.status == "cancelled"
    assert stored.cancel_reason == "Changed plans"

    for action, user, body in (
        ("accept", worker_user, None),
        ("decline", worker_user, None),
        ("price", worker_user, {"labour_price": 300}),
        ("approve", customer, None),
        ("reject", customer, None),
        ("complete", customer, None),
        ("complete", worker_user, None),
        ("extend", worker_user, {"ends_at": (starts_at + timedelta(hours=4)).isoformat()}),
        ("cancel", customer, {"reason": "Again"}),
        ("cancel", worker_user, {"reason": "Again"}),
    ):
        response = client.post(
            f"/jobs/{request_id}/{action}",
            headers=auth_header(user),
            **body_or_none(body),
        )
        assert response.status_code == 409, (action, response.text)
    db_session.expire_all()
    assert db_session.get(Job, UUID(request_id)).status == "cancelled"

    detail = client.get(f"/jobs/{request_id}", headers=auth_header(worker_user))
    assert detail.status_code == 200
    assert detail.json()["status"] == "cancelled"
    assert "address" not in detail.json()

    # Customer cancel without a body or with an empty object is allowed.
    for extra_kwargs in ({}, {"json": {}}):
        job_response = create_job_via_api(
            client,
            customer,
            worker_user,
            starts_at=starts_at + timedelta(days=1),
            address=address,
        )
        assert job_response.status_code == 201
        job_id = job_response.json()["id"]
        response = client.post(
            f"/jobs/{job_id}/cancel", headers=auth_header(customer), **extra_kwargs
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "cancelled"
        assert "cancel_reason" not in response.json()
        db_session.expire_all()
        assert db_session.get(Job, UUID(job_id)).cancel_reason is None

    # A stale pending request is marked expired instead of cancelled.
    expired_response = create_job_via_api(
        client,
        customer,
        worker_user,
        starts_at=starts_at + timedelta(days=2),
        address=address,
    )
    assert expired_response.status_code == 201
    expired_id = expired_response.json()["id"]
    db_session.expire_all()
    stored = db_session.get(Job, UUID(expired_id))
    stored.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()
    expired_cancel = client.post(
        f"/jobs/{expired_id}/cancel", headers=auth_header(customer)
    )
    assert expired_cancel.status_code == 409
    assert "expired" in expired_cancel.json()["detail"].lower()
    db_session.expire_all()
    assert db_session.get(Job, UUID(expired_id)).status == "expired"

    # Customer can cancel accepted, priced and approved jobs (no done flags).
    for index, status in enumerate(("accepted", "priced", "approved")):
        job = add_job(
            db_session,
            customer,
            worker_user,
            status=status,
            labour_price=300 if status in ("priced", "approved") else None,
            starts_at=future_time(days=20 + index, hour=5),
            ends_at=future_time(days=20 + index, hour=7),
            address=address,
        )
        response = client.post(
            f"/jobs/{job.id}/cancel",
            headers=auth_header(customer),
            json={"reason": f"Cancel {status}"},
        )
        assert response.status_code == 200, (status, response.text)
        data = response.json()
        assert data["status"] == "cancelled"
        assert data["cancel_reason"] == f"Cancel {status}"
        for hidden in ("address", "lat", "lng", "customer_phone", "worker_phone"):
            assert hidden not in data
        db_session.expire_all()
        stored = db_session.get(Job, job.id)
        assert stored.status == "cancelled"
        assert stored.cancel_reason == f"Cancel {status}"

    # Nobody can cancel once either side has marked completion.
    for index, flags in enumerate(
        (
            {"customer_done": True},
            {"worker_done": True},
        )
    ):
        job = add_job(
            db_session,
            customer,
            worker_user,
            status="approved",
            labour_price=300,
            starts_at=future_time(days=25 + index, hour=5),
            ends_at=future_time(days=25 + index, hour=7),
            **flags,
        )
        assert (
            client.post(
                f"/jobs/{job.id}/cancel",
                headers=auth_header(customer),
                json={"reason": "Too late"},
            ).status_code
            == 409
        )
        assert (
            client.post(
                f"/jobs/{job.id}/cancel",
                headers=auth_header(worker_user),
                json={"reason": "Too late"},
            ).status_code
            == 409
        )
        db_session.expire_all()
        assert db_session.get(Job, job.id).status == "approved"

    # Worker cancel requires a reason and goes to under_review.
    worker_job = add_job(
        db_session,
        customer,
        worker_user,
        status="accepted",
        starts_at=future_time(days=30, hour=5),
        ends_at=future_time(days=30, hour=7),
        address=address,
    )
    for body in (
        None,
        {},
        {"reason": None},
        {"reason": "   "},
        {"reason": "x" * 501},
        {"reason": "Emergency", "extra": 1},
    ):
        kwargs = body_or_none(body) if body is not None else {}
        response = client.post(
            f"/jobs/{worker_job.id}/cancel",
            headers=auth_header(worker_user),
            **kwargs,
        )
        assert response.status_code == 422, (body, response.text)
    db_session.expire_all()
    assert db_session.get(Job, worker_job.id).status == "accepted"

    under_review = client.post(
        f"/jobs/{worker_job.id}/cancel",
        headers=auth_header(worker_user),
        json={"reason": "  Family emergency  "},
    )
    assert under_review.status_code == 200, under_review.text
    data = under_review.json()
    assert data["status"] == "under_review"
    assert data["cancel_reason"] == "Family emergency"
    assert data["address"] == address
    assert data["customer_phone"] == customer.phone
    assert data["worker_phone"] == worker_user.phone
    db_session.expire_all()
    stored = db_session.get(Job, worker_job.id)
    assert stored.status == "under_review"
    assert stored.cancel_reason == "Family emergency"

    for action, user, body in (
        ("price", worker_user, {"labour_price": 300}),
        ("approve", customer, None),
        ("reject", customer, None),
        ("complete", customer, None),
        ("complete", worker_user, None),
        (
            "extend",
            worker_user,
            {"ends_at": (stored.starts_at + timedelta(hours=4)).isoformat()},
        ),
        ("cancel", customer, {"reason": "Again"}),
        ("cancel", worker_user, {"reason": "Again"}),
    ):
        response = client.post(
            f"/jobs/{worker_job.id}/{action}",
            headers=auth_header(user),
            **body_or_none(body),
        )
        assert response.status_code == 409, (action, response.text)
    db_session.expire_all()
    assert db_session.get(Job, worker_job.id).status == "under_review"

    customer_view = client.get(
        f"/jobs/{worker_job.id}", headers=auth_header(customer)
    )
    assert customer_view.status_code == 200
    assert customer_view.json()["status"] == "under_review"
    assert customer_view.json()["address"] == address

    # Worker cancel from requested for a fresh request stays 409.
    fresh_request = create_job_via_api(
        client,
        customer,
        worker_user,
        starts_at=starts_at + timedelta(days=3),
        address=address,
    )
    assert fresh_request.status_code == 201
    fresh_id = fresh_request.json()["id"]
    response = client.post(
        f"/jobs/{fresh_id}/cancel",
        headers=auth_header(worker_user),
        json={"reason": "Cannot make it"},
    )
    assert response.status_code == 409
    db_session.expire_all()
    assert db_session.get(Job, UUID(fresh_id)).status == "requested"


def test_step6_strict_transition_table(client, db_session):
    service = make_service(db_session)
    customer = make_user(db_session)
    worker_user, _ = make_worker(db_session, service, wallet=500)

    statuses = (
        "requested",
        "accepted",
        "priced",
        "approved",
        "completed",
        "rejected",
        "cancelled",
        "expired",
        "under_review",
    )
    variants = [
        (
            "price",
            "worker",
            {"accepted"},
            "priced",
            lambda start: {"labour_price": 300},
        ),
        (
            "approve",
            "customer",
            {"priced"},
            "approved",
            lambda start: None,
        ),
        (
            "reject",
            "customer",
            {"priced"},
            "rejected",
            lambda start: None,
        ),
        (
            "complete",
            "customer",
            {"approved"},
            "approved",
            lambda start: None,
        ),
        (
            "complete",
            "worker",
            {"approved"},
            "approved",
            lambda start: None,
        ),
        (
            "extend",
            "worker",
            {"accepted", "priced", "approved"},
            "same",
            lambda start: {"ends_at": (start + timedelta(hours=4)).isoformat()},
        ),
        (
            "cancel",
            "customer",
            {"requested", "accepted", "priced", "approved"},
            "cancelled",
            lambda start: {"reason": "Changed plans"},
        ),
        (
            "cancel",
            "worker",
            {"accepted", "priced", "approved"},
            "under_review",
            lambda start: {"reason": "Cannot make it"},
        ),
    ]

    counter = 0
    for action, actor, allowed_statuses, expected_status, body_builder in variants:
        actor_user = worker_user if actor == "worker" else customer
        for status in statuses:
            counter += 1
            start = future_time(days=40 + counter, hour=5)
            end = start + timedelta(hours=2)
            job = add_job(
                db_session,
                customer,
                worker_user,
                status=status,
                labour_price=300
                if status in ("priced", "approved", "completed")
                else None,
                starts_at=start,
                ends_at=end,
            )
            body = body_builder(start)
            kwargs = {"json": body} if body is not None else {}
            response = client.post(
                f"/jobs/{job.id}/{action}",
                headers=auth_header(actor_user),
                **kwargs,
            )
            db_session.expire_all()
            stored = db_session.get(Job, job.id)
            label = (action, actor, status, response.text)
            if status in allowed_statuses:
                assert response.status_code == 200, label
                if expected_status != "same":
                    assert stored.status == expected_status, label
                elif action == "extend":
                    assert stored.status == status, label
                    assert stored.ends_at == start + timedelta(hours=4), label
                if action == "complete":
                    if actor == "customer":
                        assert stored.customer_done is True, label
                        assert stored.worker_done is False, label
                    else:
                        assert stored.worker_done is True, label
                        assert stored.customer_done is False, label
                    assert stored.status == "approved", label
            else:
                assert response.status_code == 409, label
                assert stored.status == status, label
                if status == "approved":
                    assert stored.customer_done is False, label
                    assert stored.worker_done is False, label
