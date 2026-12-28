# ServicesApp backend

FastAPI + SQLAlchemy + Alembic + Neon PostgreSQL (Render free tier). All tools are free.

## 1. Local setup

Requires Python 3.12+ (tested on 3.14) and a free Neon account. With Docker (section 2)
you do not need Python or PostgreSQL installed on your PC.

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Fill `backend/.env` (never commit it):

- `DATABASE_URL`: your Neon PostgreSQL connection string with `sslmode=require`. You can paste the
  Neon string as-is (`postgresql://...`); the app normalizes it for psycopg.
- `JWT_SECRET`: a long random string (at least 32 characters). Generate one with:
  `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
- `TEST_DATABASE_URL` is optional and **not needed** for normal tests. Tests start a temporary
  local PostgreSQL cluster automatically (free, using your installed PostgreSQL) and delete it
  when done, so they never touch Neon. Do not create a paid test database. Only a
  `TEST_DATABASE_URL` set in your shell overrides this (values in `.env` are ignored by pytest).

## 2. Run with Docker (same Python 3.14 for everyone)

Docker Desktop is free for personal use, and the official `python:3.14-slim` and
`postgres:18-alpine` images are free. This runs the backend on Python 3.14 with its own local
PostgreSQL 18 database, so every teammate gets the same environment no matter which Python is
installed on their PC. Docker local development and tests do **not** use Neon (no Neon compute
or test database needed).

1. Install and start Docker Desktop once.
2. In `backend`, create `.env` from `.env.example` if you do not have one, and set a real
   `JWT_SECRET` (`python -c "import secrets; print(secrets.token_urlsafe(48))"`). For Docker, the
   Neon `DATABASE_URL` in `.env` is not used — Compose uses its own local database.
3. Start the app:

```powershell
cd backend
Copy-Item .env.example .env   # only if backend/.env does not exist yet
docker compose up --build
```

Compose starts PostgreSQL 18 (`db`), waits until it is ready, runs `alembic upgrade head` on the
local database, and starts the API on Python 3.14 at http://127.0.0.1:8000 (docs at
http://127.0.0.1:8000/docs). The local database is also reachable from the PC at
`127.0.0.1:5433` (user `postgres`, password `postgres`, local development only). `.env` is never
copied into the image (`.dockerignore` excludes it).

While the app is running, create the admin inside the container:

```powershell
docker compose exec api python scripts/create_admin.py
```

Run the tests inside the same Python 3.14 container (starts `db` if needed; tests use only the
separate `servicesapp_test` database):

```powershell
docker compose run --rm api pytest -q
```

Optional: to make the Docker app use your Neon live database instead of the local database, set
`DOCKER_DATABASE_URL` in `backend/.env` to your Neon URL. Tests still always use the local
`servicesapp_test` database. Stop containers with `docker compose down` (keeps local DB data) or
`docker compose down -v` (also deletes local DB data).

Your friend only needs Docker Desktop: clone the repo, `cd backend`, copy `.env.example` to
`.env`, set `JWT_SECRET`, and run `docker compose up --build`. Their Python 3.12 is not used.

## 3. Run locally without Docker

```powershell
.\.venv\Scripts\Activate.ps1
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

Check by hand:

- Open http://127.0.0.1:8000/health → `{"status":"ok"}`
- Open http://127.0.0.1:8000/docs to see the API docs, including `/auth/register`,
  `/auth/login`, `/auth/refresh`, `/auth/logout`, `/services`, `/workers/me`,
  `/workers/nearby`, `/jobs` and the job action routes. Click **Authorize** and paste an
  `access_token` to call protected routes.
  Full request/response samples for Person 2 are in `docs/api-examples.md`.
- Or in another terminal: `curl.exe -i http://127.0.0.1:8000/health` and
  `curl.exe -I http://127.0.0.1:8000/health` (HEAD). Both return `200`, no login, no database query.

Register example (customer or worker only; admin cannot be registered publicly):

```powershell
$body = @{
  name = "Test User"
  phone = "03001234567"
  password = "password-123"
  role = "customer"
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/auth/register `
  -ContentType "application/json" -Body $body
```

The response includes `access_token`, `refresh_token`, `role`, `user_id`, `name` and `phone`.
Access tokens last 15 minutes. Send `Authorization: Bearer <access_token>` on protected routes.
Use `POST /auth/refresh` with `{"refresh_token": "..."}` to get a new pair (the old refresh token
stops working). Use `POST /auth/logout` with the refresh token to revoke it. After 5 failed logins
for the same IP and phone within 15 minutes, `/auth/login` returns `429` with `Retry-After`.

Services and nearby search check by hand:

- `GET /services` needs no login and returns only active services with English and Urdu names.
- A logged-in worker calls `PATCH /workers/me` to create/update service, area, `lat`, `lng`,
  `inspection_fee`, `work_offered` and `available`. New workers start with `verified: false`;
  verification is done by the admin later.
- `GET /workers/nearby?service_id=1&starts_at=2026-12-28T10:00:00%2B05:00&lat=31.5204&lng=74.3587`
  needs a bearer token. It returns only verified, available, unblocked, free workers of that active
  service whose balance is positive and at least their commission, sorted nearest first, with
  approximate coordinates only (no phone/exact address).
- See `docs/api-examples.md` for exact bodies and errors.

Jobs check by hand:

- A logged-in customer sends `POST /jobs` with `worker_id`, `description`, `address`,
  `starts_at` (UTC or `+05:00`; must be in the future) and optionally `ends_at` (default 2 hours),
  `lat`, `lng`. The job starts as `requested` and expires 10 minutes after creation.
- `GET /jobs` returns only your own jobs (customer's requests or worker's assigned jobs);
  `GET /jobs/{id}` returns one job only to its customer or worker. Before acceptance, responses
  never include `address`, `lat`, `lng`, `customer_phone` or `worker_phone`.
- The assigned worker calls `POST /jobs/{id}/accept` or `POST /jobs/{id}/decline`. Accept checks
  expiry, worker availability/verification, wallet balance (balance > 0 and at least commission)
  and schedule overlap with a 30-minute travel gap, then reveals address and phone numbers to the
  two parties. Decline sets status `cancelled` with `cancel_reason: "Declined by worker"` and
  keeps contact hidden.
- To try this by hand before admin pages/wallet pages exist, the worker needs to be verified and
  have a wallet balance in the database (use a local or test database, not the live one). For
  example in `psql`: `UPDATE workers SET verified = true WHERE user_id = '<worker-uuid>';` and
  `INSERT INTO wallet_entries (worker_id, kind, amount) VALUES ('<worker-uuid>', 'topup', 500);`.
- Price, finish and cancel flow (Step 6): after acceptance, the assigned worker calls
  `POST /jobs/{id}/price` with `{"labour_price": 350}` (`accepted -> priced`). The customer calls
  `POST /jobs/{id}/approve` or `/reject` on a `priced` job. Both the customer and the worker must
  call `POST /jobs/{id}/complete` on an `approved` job; the job becomes `completed` only after
  both flags are true. When the worker marks done early, `ends_at` becomes `now` but never earlier
  than `starts_at + 1 minute`; a job that already ended keeps its `ends_at`. The worker can call
  `POST /jobs/{id}/extend` with `{"ends_at": "..."}` while the job is active and nobody has marked
  done; a clash with another booked job still extends the job but sets `extension_clash: true`
  (check `SELECT id, worker_id, ends_at, extension_clash FROM jobs WHERE extension_clash = true;`
  in `psql`) for the admin to resolve. Customer `/cancel` is final and hides contact details;
  worker `/cancel` requires `{"reason": "..."}` and changes the job to `under_review`. Any other
  role or status returns `403`/`409` as described in `docs/api-examples.md`.
- See `docs/api-examples.md` for all new request/response examples and the full transition table.

## 4. Create the admin account

Admin accounts cannot be created through `/auth/register`. Create one with the script (it asks for
name, phone and a hidden password of at least 12 characters):

```powershell
.\.venv\Scripts\python.exe scripts\create_admin.py
```

With Docker, use `docker compose exec api python scripts/create_admin.py` while the app is
running instead.

The admin signs in on the API with the same `/auth/login` endpoint and gets `role: "admin"`.
Admin pages in Step 9 will add their own CSRF-protected login.

## 5. Run tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

All tests use a temporary local PostgreSQL 18 database started automatically on a random free
port and removed after the run, so they use no Neon compute or storage. `DATABASE_URL` from `.env`
is never used by pytest. The fixture runs Alembic on the temporary database (downgrade to base,
then upgrade to head) before the tests. If PostgreSQL tools are not found automatically, set
`$env:PG_BIN = "C:\Program Files\PostgreSQL\18\bin"` in your shell.

Optional: to use your own separate test database instead, set `$env:TEST_DATABASE_URL` in the
shell for that pytest run. It refuses to run if it equals `$env:DATABASE_URL`. The fixture wipes
that test schema.

## 6. Alembic

`alembic/env.py` reads `DATABASE_URL` from the environment/`.env`; remote URLs must use SSL
(`sslmode=require`). Apply the schema to your database:

```powershell
alembic upgrade head
alembic current
```

`alembic current` should show `0003_job_extension_clash (head)`.

Migration `0001_initial_schema` creates all 13 tables (including `refresh_tokens` and
`admin_actions`), enables `btree_gist`, creates the `busy_range` function and the `no_overlap`
exclusion constraint, adds indexes, and seeds electrician, plumber, carpenter and painter with
English and Urdu names. `topup_requests` has the `screenshot_path` column. Migration
`0002_managed_worker` adds `users.managed_by_admin` (false by default), used to block app login
for keypad-phone workers managed by the admin. Migration `0003_job_extension_clash` adds
`jobs.extension_clash` (false by default) and updates the `no_overlap` exclusion constraint so the
one clash-flagged row can overlap another booked job until the admin resolves it; application
busy checks still treat flagged jobs as busy. Run `alembic upgrade head` on your Neon database to
apply it.

Offline SQL check (no connection):

```powershell
$env:DATABASE_URL = "postgresql+psycopg://user:pass@localhost:5432/services_test?sslmode=require"
alembic upgrade head --sql
```

## 7. Push to a private GitHub repository

1. On GitHub create a **private** repository (for example `ServicesApp`), enable two-step login.
   If the repository already exists, make it private in Settings → General → Danger Zone.
2. Check that `.env` is ignored before committing (`git status` must not list it):

   ```powershell
   git status
   git add .
   git commit -m "Step 3: login and access"
   git remote add origin https://github.com/<your-username>/ServicesApp.git
   git push -u origin main
   ```

If `origin` already exists, skip `git remote add` and just push. Never commit `.env` or real keys.
