# Progress

Update this file after each finished part of a step, not only at the end. Never put passwords or keys here.
Read `AGENTS.md`, `docs/design.md` and this file before any work, and check the code matches what is written here.

Status values: `not started`, `in progress`, `done` (only when its tests pass).

## Step 0 — Project rules

- **Status:** done
- **What was built:** `AGENTS.md` with stack, business rules, job statuses, security rules, API agreement, folder layout and working rules; this progress file with Steps 0 to 12. Read both PDFs in the repo for full details.
- **Main files:** `AGENTS.md`, `docs/PROGRESS.md`
- **Test command and result:** none (documentation only, no code yet)
- **Decisions made:**
  - Commission always on full inspection fee even with a discount; money in whole rupees, round half up; months in Asia/Karachi.
  - Reward credit added to worker wallet on completion; both customer and worker must mark complete before job is completed and point/reward is given.
  - On cancelling a reward-discounted job, the 20 points return to the customer and the Rs 100 worker credit is reversed.
  - Free credit is Rs 500, assigned by admin to a registered worker/shop through admin portal.
  - Top-up: worker sends money screenshot to admin, admin manually credits wallet; pending until approved; unique `transaction_ref`.
  - Admin can change commission % rates and reward discount values via admin portal, for all workers or specific workers (defaults 10% / 7%, 20 points = Rs 100).
  - Worker needs balance > 0; 0 or negative means recharge first.
  - Photo/CNIC/device-token paths to be defined in `docs/api-examples.md` at Step 4.
- **What is left:** details still unclear (see chat): whether points return/reward reversal also applies on rejection/expiry; free credit one-time or repeatable; top-up screenshot storage/schema; how admin-configurable rates interact with the 7% rule; whether balance must also be >= commission; plus endpoint/status details listed in chat.
- **Exact next action:** wait for user to ask for Step 1 (Setup and health check).

## Step 1 — Setup and health check

- **Status:** done
- **What was built:** FastAPI app skeleton, env-based settings with SSL check, SQLAlchemy engine/session setup, Alembic env reading `DATABASE_URL`, GET/HEAD `/health` returning `{"status":"ok"}` with no DB query and no login, tests, README with local/GitHub steps.
- **Main files:** `backend/requirements.txt`, `backend/app/main.py`, `backend/app/core/config.py`, `backend/app/core/database.py`, `backend/app/models/base.py`, `backend/app/models/__init__.py`, `backend/app/routers/health.py`, `backend/alembic.ini`, `backend/alembic/env.py`, `backend/alembic/script.py.mako`, `backend/.env.example`, `backend/.gitignore`, `backend/tests/conftest.py`, `backend/tests/test_health.py`, `backend/tests/test_config.py`, `backend/README.md`
- **Test command and result:** `backend/.venv/Scripts/python.exe -m pytest -q` from `backend` → 9 passed. Alembic offline check `alembic upgrade head --sql` (dummy local env URL) → OK. Uvicorn smoke test on port 8765 → GET 200 `{"status":"ok"}`, HEAD 200.
- **Decisions made:** psycopg 3 (binary); normalized `postgres://` and `postgresql://` to `postgresql+psycopg://`; remote DB URLs must include sslmode=require (or verify-ca/verify-full), otherwise Settings rejects them; localhost allowed for local tests; tests load `backend/.env` if present, force `DATABASE_URL=TEST_DATABASE_URL`, and refuse when they are equal; default harmless localhost test URL when `TEST_DATABASE_URL` is unset (steps before DB tests never connect); health route touches no DB and needs no auth; pinned dependency versions; `Base` created for Alembic metadata; TestClient uses `httpx2` (Starlette 1.11 requirement).
- **What is left:** user runs locally with a real Neon `.env` and pushes to private GitHub; Step 2 models/migrations not started.
- **Exact next action:** wait for the user to ask for Step 2 (Database).

## Step 2 — Database

- **Status:** done
- **What was built:** SQLAlchemy models for all 13 tables: `users`, `services`, `workers`, `jobs`, `wallet_entries`, `topup_requests` (with nullable `screenshot_path`), `point_entries`, `reviews`, `device_tokens`, `worker_documents`, `job_photos`, `refresh_tokens`, `admin_actions`. Initial Alembic migration creates `btree_gist`, all tables, `busy_range` IMMUTABLE SQL function, `no_overlap` exclusion constraint, indexes, and seeds services: electrician/الیکٹریشن, plumber/پلمبر, carpenter/بڑھئی, painter/پینٹر. Database and migration tests added.
- **Main files:** `backend/app/models/base.py`, `backend/app/models/__init__.py`, `backend/app/models/{user,service,worker,job,wallet,topup,point,review,device_token,worker_document,job_photo,refresh_token,admin_action}.py`, `backend/alembic/versions/0001_initial_schema.py`, `backend/alembic/env.py` (UTF-8 offline output), `backend/tests/test_database.py`, `backend/README.md`, `docs/design.md` (schema updated with `topup_requests.screenshot_path`)
- **Test command and result:** from `backend` with `TEST_DATABASE_URL` pointing to a temporary local PostgreSQL 18 test database (separate from any live DB): `backend/.venv/Scripts/python.exe -m pytest -q` → **16 passed** (run twice, second run exercised downgrade base then upgrade head). `alembic upgrade head --sql` → 205 lines, includes SERIAL/BIGSERIAL, function, constraint, and seed inserts. `alembic check` against migrated test DB → "No new upgrade operations detected".
- **Decisions made:** `topup_requests.screenshot_path` is nullable `TEXT` (admin can also record manual top-ups without screenshot; screenshot stored as private storage path later). `busy_range` and exclusion constraint use raw SQL in migration; SQLAlchemy models carry matching columns, checks, unique constraints, and indexes. Migration downgrade removes constraint, function, tables in dependency order, and extension. Urdu seeds chosen as above; admin can rename later. Tests refuse to use live DB via conftest and recreate only `TEST_DATABASE_URL`; DB tests fail with a clear message if the test DB is unreachable.
- **What is left:** user still needs to apply migrations to the live Neon database with `alembic upgrade head` (current head includes migrations `0002_managed_worker` and `0003_job_extension_clash`). Tests use a free temporary local PostgreSQL cluster instead of a Neon test DB.
- **Exact next action:** wait for the user to ask for Step 3 (Login and access). (Completed in Step 3.)

## Step 3 — Login and access

- **Status:** done
- **What was built:** `POST /auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`; Argon2 password hashing; short-lived HS256 access tokens; opaque random refresh tokens stored as SHA-256 hashes with 30-day expiry, rotation on refresh and revocation on logout; in-memory sliding-window login rate limit (5 failures per 15 minutes per IP+phone → 429 with `Retry-After`); public registration only `customer` or `worker`, never admin; blocked users rejected at login, refresh and token use; managed keypad-phone workers blocked from app login/refresh/token use; reusable `get_current_user`, `require_roles`, `require_admin`, `require_customer`, `require_worker`, `require_owner` checks; admin creation script; migration `0002_managed_worker` adds `users.managed_by_admin`; tests auto-start a temporary local PostgreSQL cluster (free, no Neon test DB needed).
- **Main files:** `backend/app/core/{config,security,rate_limit,dependencies}.py`, `backend/app/schemas/auth.py`, `backend/app/services/auth.py`, `backend/app/routers/auth.py`, `backend/app/main.py`, `backend/app/models/user.py`, `backend/alembic/versions/0002_managed_worker.py`, `backend/scripts/create_admin.py`, `backend/tests/{conftest,local_postgres,test_auth,test_access,test_config,test_database}.py`, `backend/.env.example`, `backend/requirements.txt`, `backend/README.md`
- **Test command and result:** from `backend`, `backend/.venv/Scripts/python.exe -m pytest -q` → **45 passed** in 13.88s using temporary local PostgreSQL 18 (no Neon usage). Alembic `upgrade head` on temp DB → 0; `alembic check` → "No new upgrade operations detected."
- **Decisions made:** Registration takes name, phone, password, role (`customer` or `worker` only); phone normalized to Pakistani `03XXXXXXXXX` (accepts `+92`/`92`/spaces/dashes forms); passwords 8–128 chars for users; access tokens expire in 15 min, refresh tokens in 30 days; tokens are only accepted for active non-blocked users and role is read from the database (a forged role claim cannot escalate access); login rate limiter is in-memory because Redis is not used; admin created via `scripts/create_admin.py` with a minimum 12-character password (no public admin registration); `managed_by_admin` added by migration 0002 so migration 0001 stays unchanged for already-applied databases; tests ignore `.env` database URLs and auto-use a temporary local cluster, with a shell `TEST_DATABASE_URL` only as explicit optional override; `JWT_SECRET` is required (32+ chars) and generated locally in `backend/.env` (ignored by git, value not recorded here).
- **What is left:** nothing in Step 3. User should run `alembic upgrade head` on their Neon live database to apply migration 0002 and can create the admin account with `scripts/create_admin.py`. Tests require PostgreSQL tools on the PC (already installed locally); override `PG_BIN` if auto-detection fails.
- **Extra developer tooling (Docker, added after Step 3):** optional Docker local setup so all teammates use Python 3.14 without installing Python/PostgreSQL: `backend/Dockerfile` (`python:3.14-slim`), `backend/docker-compose.yml` (`postgres:18-alpine` local DB on 127.0.0.1:5433 + `api` on 8000, auto `alembic upgrade head`, local DB by default with optional `DOCKER_DATABASE_URL` for Neon), `backend/docker/postgres-init.sql` (creates `servicesapp_test` for tests), `backend/.dockerignore` (excludes `.env`). Docker Compose reads only `JWT_SECRET`/auth settings from `backend/.env`; `DATABASE_URL` in `.env` is not used unless `DOCKER_DATABASE_URL` is set. Tests in Docker run with `docker compose run --rm api pytest -q` and use local `servicesapp_test`, never Neon. Compose syntax validated with `docker compose config --quiet` (exit 0). Full `docker compose up --build` / container pytest were NOT run locally because Docker Desktop daemon failed to start on this PC (low free RAM); user should start Docker Desktop and run those commands to verify. Free tools only (Docker Desktop free for personal use).
- **Exact next action:** user verifies Docker commands after starting Docker Desktop; then wait for the user to ask for Step 4 (Services, workers and nearby search).

## Step 4 — Services, workers and nearby search

- **Status:** done
- **What was built:** `GET /services` (public, active services in id order with `name_en`/`name_ur`), `PATCH /workers/me` (worker-only profile upsert/update: `service_id`, `area`, `lat`, `lng`, `inspection_fee`, `work_offered`, `available`; `verified` is admin-only and unknown fields rejected), `GET /workers/nearby` (login required; query `service_id`, `starts_at`, `lat`, `lng`; verified + available + unblocked + active service + active worker role + free at `starts_at` by busy range `[job.starts_at, job.ends_at + 30 min)` for `accepted`/`priced`/`approved` jobs with `worker_done=false`; balance > 0 and >= commission (10% rounded half up for now); nearest-first; rating/review count excluding hidden reviews and non-completed jobs; distance km; approximate coordinates rounded to 2 decimals; no phone/exact address/exact coordinates); full `docs/api-examples.md` for Person 2; 13 new tests.
- **Main files:** `backend/app/routers/{services,workers}.py`, `backend/app/schemas/{service,worker}.py`, `backend/app/services/workers.py`, `backend/app/services/commission.py` (shared `calculate_commission` for Step 7), `backend/app/main.py`, `backend/tests/test_services_workers.py`, `docs/api-examples.md`, `backend/README.md`
- **Test command and result:** from `backend`, `backend/.venv/Scripts/python.exe -m pytest -q` → **58 passed** in 21.13s using temporary local PostgreSQL 18 (no Neon usage). No schema migration needed in this step.
- **Decisions made:** `PATCH /workers/me` creates the profile on first call (requires `service_id`, `area`, `lat`, `lng`, `inspection_fee`) and updates only sent fields later; explicit null for non-nullable fields, empty patch, unknown fields, invalid coords/fee/area all return `422`; unknown/inactive service returns `404`. Nearby requires any active non-blocked logged-in user; managed keypad workers remain visible in nearby (they must appear on the map). Busy test is instant containment in busy range with 30-minute travel gap; `requested`, `completed`, `cancelled`, `rejected`, `expired`, `under_review` and `worker_done=true` do not hide. Balance = sum of `wallet_entries.amount`; commission filter uses `calculate_commission` default 10% half up (Step 7 will add 7% tier/admin rates). Naive `starts_at` treated as PKT (+05:00). `rating` rounded 2 decimals, `0.0` when no visible reviews; `distance_km` Haversine (R=6371.0088) rounded 2 decimals; approximate location rounds lat/lng to 2 decimals (~1 km grid). No `verified`/`blocked`/`photo_path` writable by worker; no phone/exact coords in nearby output.
- **What is left:** nothing in Step 4. Later steps still need: commission 7% tier and admin-configurable rates (Step 7), photo URL in nearby (Step 8), admin verification/managed-worker profiles (Step 9).
- **Exact next action:** wait for the user to ask for Step 5 (Request and accept).

## Step 5 — Request and accept

- **Status:** done
- **What was built:** `POST /jobs` (customer only; copies worker's current inspection fee, discount 0; requires verified, available, unblocked worker on an active service with balance > 0 and >= commission, free for the period with 30-minute travel gap; `starts_at` future; `ends_at` defaults to +2 hours; request expires 10 minutes after creation; response hides contact/location); `GET /jobs` (customer/worker only, own jobs only, newest first, expires stale requests before listing); `GET /jobs/{id}` (only job customer/worker; expires stale request; 403 for strangers, 404 unknown); `POST /jobs/{id}/accept` (assigned worker only; one transaction locks job row then worker row; rechecks expiry/status/worker verified+available+unblocked+active service/wallet balance >0 and >= commission/schedule overlap with 30-minute gap; `no_overlap` constraint mapped to 409 as backstop; reveals address, lat/lng, both phone numbers); `POST /jobs/{id}/decline` (assigned worker only; requested -> cancelled with `cancel_reason = "Declined by worker"`; contact stays hidden; expired -> 409); full docs for Person 2; 12 new tests including double accept, overlap/30-minute gap boundaries, expiry on reads/accept/decline, stranger access, balance/availability recheck, DB constraint fallback and concurrent accepts.
- **Main files:** `backend/app/schemas/job.py`, `backend/app/services/jobs.py`, `backend/app/services/scheduling.py`, `backend/app/routers/jobs.py`, `backend/app/main.py`, `backend/tests/test_jobs.py`, `docs/api-examples.md`, `backend/README.md`
- **Test command and result:** from `backend`, `backend/.venv/Scripts/python.exe -m pytest -q` → **70 passed** in 19.03s using temporary local PostgreSQL 18 (no Neon usage). No schema migration needed in this step.
- **Decisions made:** `/decline` maps `requested` to `cancelled` with `cancel_reason = "Declined by worker"` because there is no separate declined status in the agreed status list; it does not require a reason and never reveals contact. Contact/location fields (`address`, `lat`, `lng`, `customer_phone`, `worker_phone`) are hidden for `requested`, `expired` and `cancelled`, and shown only to the job's customer and worker for post-acceptance statuses (`accepted`, `priced`, `approved`, `completed`, `rejected`, `under_review`); null fields are omitted from JSON via `response_model_exclude_none`. `customer_name`/`worker_name` are always included. `inspection_fee` is snapshotted from worker profile at request creation and used for later balance checks. Naive `starts_at`/`ends_at` are treated as Pakistan time (`+05:00`). Create also rejects a worker already busy for the period using active statuses `accepted`/`priced`/`approved` with `worker_done = false` and the 30-minute travel gap; overlapping pending requests are allowed. Accept does not deduct commission or set `job.commission` yet — Step 7 adds the wallet commission deduction, 7% monthly tier and admin-configurable rates. Admin API tokens get 403 on `/jobs` routes (admin pages come in Step 9). No schema/model changes.
- **What is left:** nothing in Step 5. Later steps still need: price/approve/reject/complete/extend/cancel (`under_review` for worker cancel) in Step 6; commission deduction/tier/admin rates and wallet/points in Step 7; admin accept/decline for managed keypad workers in Step 9; notifications in Step 10.
- **Exact next action:** wait for the user to ask for Step 6 (Price, finish and cancel).

## Step 6 — Price, finish and cancel

- **Status:** done
- **What was built:** strict transition endpoints: `POST /jobs/{id}/price` (assigned worker, `accepted -> priced`, whole-rupee `labour_price` set once), `/approve` and `/reject` (job customer, `priced -> approved`/`rejected`), `/complete` (customer or assigned worker, `approved` only, stores `customer_done` and `worker_done` separately, sets `worker_done_at` when the worker marks done, pulls `ends_at` to now only if now is earlier but never before `starts_at + 1 minute`, and becomes `completed` only when both flags are true), `/extend` (assigned worker, lengthens `ends_at` on `accepted`/`priced`/`approved` jobs with neither done flag, sets `extension_clash = true` when the new range plus the 30-minute travel gap overlaps another active job; still returns 200 and leaves the clash for the admin), and `/cancel` (customer cancel from `requested`/`accepted`/`priced`/`approved` with neither done flag is final `cancelled` with optional reason and hides contact; worker cancel from `accepted`/`priced`/`approved` with neither done flag requires a non-empty reason and becomes `under_review`; worker cancel on `requested` asks for `/decline`). Expired requested jobs are marked `expired` before action (`409`). Every wrong role/owner gets `403`, unknown job `404`, unauthenticated `401`, forbidden status change `409`, invalid body `422`. Migration `0003_job_extension_clash` adds `jobs.extension_clash` and updates the `no_overlap` exclusion constraint to ignore only clash-flagged rows; application busy checks still treat flagged jobs as busy and a later non-clashing extend clears the flag. Full tests cover every action × status combination, wrong actors, validation, early-finish clamping, worker-first and customer-first completion, clash flag/clearing, and cancellation rules.
- **Main files:** `backend/app/models/job.py`, `backend/alembic/versions/0003_job_extension_clash.py`, `backend/app/services/scheduling.py`, `backend/app/schemas/job.py`, `backend/app/services/jobs.py`, `backend/app/routers/jobs.py`, `backend/tests/test_job_lifecycle.py`, `backend/tests/test_database.py`, `backend/tests/test_jobs.py`, `docs/design.md`, `docs/api-examples.md`, `backend/README.md`
- **Test command and result:** from `backend`, `backend/.venv/Scripts/python.exe -m pytest -q` → **77 passed** in 25.21s using temporary local PostgreSQL 18 (no Neon usage). Tests run migrations including `0003` downgrade/upgrade; `test_database` verifies the new column and that a flagged overlap is allowed while a normal overlap is still blocked.
- **Decisions made:** strict table is `price: accepted -> priced (worker)`, `approve: priced -> approved (customer)`, `reject: priced -> rejected (customer)`, `complete: approved -> set own flag (customer/worker; completed only when both true)`, `extend: accepted/priced/approved -> same status (worker, larger future ends_at, no done flags)`, `cancel: requested/accepted/priced/approved -> cancelled (customer, final)`, `cancel: accepted/priced/approved -> under_review (worker, reason required)`; `/decline` remains the worker answer for `requested`. `labour_price` is `StrictInt` 0..1,000,000; `cancel.reason` is optional for customer, trimmed, max 500, and required non-empty for worker. `extend` locks the job row then the worker row in the same order as accept; `ends_at` must be later than both the current `ends_at` and now; naive timestamps are treated as Pakistan time. A clash-flagged job remains in all application busy checks and `extension_clash` is returned in the job object; the admin dashboard/alert list will use it in Steps 9–10 (no notification system yet). `cancelled` responses hide address/location/phones; `under_review` keeps them. No wallet commission deduction/refund, 7% tier, reward/point changes or settlement logic was added in this step (Step 7). User must run `alembic upgrade head` on Neon to apply `0003`.
- **What is left:** nothing in Step 6. Later steps still need: wallet/commission/refunds/points/rewards and top-ups (Step 7); admin pages showing extension clashes and settling `under_review` jobs (Step 9); FCM notifications (Step 10).
- **Exact next action:** user applies migration `0003_job_extension_clash` to Neon (or lets Docker/local startup run `alembic upgrade head`), then ask for Step 7 (Money and points).

## Step 7 — Money and points

- **Status:** in progress
- **What was built:** planning complete and schema/implementation in progress.
- **Main files:** to update as parts finish.
- **Test command and result:** not run yet for Step 7.
- **Decisions made:**
  - Reward is opt-in on `POST /jobs` with `use_reward` (default false). Using a reward reserves the configured points immediately (`point_entries.kind = "redeemed"`), sets `discount = min(reward_amount, inspection_fee)` and records `reward_points_used`; one reward per job; zero-fee jobs cannot use a reward.
  - Worker `reward_credit = discount` is added on accept in the same transaction as commission, so rejected jobs still compensate the worker for the discount. It is reversed with a `reward_reversal` wallet entry and the reserved points are returned when the customer cancels or the worker cancels (`under_review`). Points also return on decline/expiry/requested-cancel. Rejected jobs keep the reward credit and spent points because the inspection happened. Completion gives +1 point to the customer only once both sides mark complete.
  - Commission is charged at accept on the full inspection fee (never reduced by a reward discount) and stored in `jobs.commission`. Standard rate default 10%; loyalty default 7% applies when the worker has at least 30 completed jobs in the current Asia/Karachi month and the average of visible reviews on those monthly completed jobs is >= 4.0. Rate is decided at accept; `jobs.completed_at` records completion time.
  - Admin-configurable billing: one `platform_settings` row (defaults 10%, 7%, 30 jobs, 4.00 rating, 20 points, Rs 100, Rs 500 free credit) and optional `worker_billing_overrides` for commission percentages and reward points/discount. Loyalty thresholds stay global. Backend service functions + `admin_actions` logging are added now; admin pages come in Step 9.
  - Free credit: Rs 500 (configured), one-time per worker, enforced by a partial unique index; granted only by admin service function.
  - Top-up request: worker only, required globally unique `transaction_ref`, pending does not change balance. Admin approve/reject service functions lock the request row; approval adds one `topup` wallet entry linked by `topup_request_id` with a unique constraint so double-credit is impossible. Screenshot upload remains null until Step 8 storage.
  - Added wallet kind `reward_reversal`; point ledger kinds `earned`/`redeemed`/`refunded` with unique `(job_id, kind)`; jobs `completed_at` and `reward_points_used`; topup `created_at`/`reviewed_at`/`reviewed_by`.
- **What is left:** models/migration, services, routes, tests, docs, test run.
- **Exact next action:** finish models/migration/service/routes/tests and update docs.

## Step 8 — Photos, CNIC and reviews

- **Status:** not started
- **What was built:** nothing yet
- **Main files:** —
- **Test command and result:** —
- **Decisions made:** —
- **What is left:** uploads to private Supabase Storage, short-lived links, job photo cleanup, CNIC encryption/consent, reviews, `/tasks/cleanup`; define upload paths in `docs/api-examples.md` first
- **Exact next action:** wait for the user to ask for Step 8.

## Step 9 — Admin pages

- **Status:** not started
- **What was built:** nothing yet
- **Main files:** —
- **Test command and result:** —
- **Decisions made:** —
- **What is left:** admin login with CSRF and action log; add/rename/deactivate services; verify/block workers; create/edit managed workers (keypad-phone workers, `managed_by_admin`); approve/reject top-ups (manual credit per screenshot); assign Rs 500 free credit; edit commission % rates and reward discounts for all or specific workers; accept/decline for managed workers; resolve incoming-request alerts on dashboard; record their availability and completion; settle worker cancellations; hide abusive reviews; view job and wallet history
- **Exact next action:** wait for the user to ask for Step 9.

## Step 10 — Notifications

- **Status:** not started
- **What was built:** nothing yet
- **Main files:** —
- **Test command and result:** —
- **Decisions made:** —
- **What is left:** FCM push and device token registration (path to be fixed in `docs/api-examples.md`); notify admin (dashboard alert/sound in Step 9 + FCM push to admin mobile via the app) for new requests to managed workers, plus existing event list; agree with Person 2 how admin signs in on the app and registers a device token (Flutter app currently has customer and worker roles only)
- **Exact next action:** wait for the user to ask for Step 10.

## Step 11 — Security check

- **Status:** not started
- **What was built:** nothing yet
- **Main files:** —
- **Test command and result:** —
- **Decisions made:** —
- **What is left:** two-customer/two-worker cross-access test suite and full security review
- **Exact next action:** wait for the user to ask for Step 11.

## Step 12 — Deploy and keep-alive

- **Status:** not started
- **What was built:** nothing yet
- **Main files:** —
- **Test command and result:** —
- **Decisions made:** —
- **What is left:** Render deploy, environment variables, HTTPS, encrypted DB connection, tested backups, keep-alive on `/health`
- **Exact next action:** wait for the user to ask for Step 12.
