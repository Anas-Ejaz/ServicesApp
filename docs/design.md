# Service app: design

Source: "Service app: how it works and build prompts" (26 Dec 2026, Anas), with backend fixes added.

## Shared context

We are two beginners in Pakistan building a service app for home and construction services. The admin manages the service list (start: electrician, plumber, carpenter, painter). Every tool must be free; warn us before anything costs money.

- Stack: one Flutter Android app with customer and worker roles, FastAPI, server-rendered admin pages, Neon PostgreSQL, Render free tier, flutter_map with OpenStreetMap, Firebase Cloud Messaging, private Supabase Storage.
- Not used: Redis, Google Maps, SMS, payment gateway.
- Domain: a subdomain of techbeeez.com.
- Person 1 builds the backend and admin. Person 2 builds the Flutter app. Both follow the API agreement.
- Give complete files with paths, explain how to test, and do one step at a time.

## Progress file

Keep `docs/PROGRESS.md` so work can resume in a new chat without losing context. Copy this rule into `AGENTS.md`.

- Before any work, read `AGENTS.md`, this file and `docs/PROGRESS.md`, then check that the code matches what the progress file says.
- Create `docs/PROGRESS.md` if it is missing, listing Steps 0 to 12 as `not started`, `in progress` or `done`.
- Update it after each finished part of a step, not only at the end, so an interrupted session can continue.
- For each step record: what was built, main files, test command and result, decisions made, what is left, and the exact next action.
- Mark a step `done` only when its tests pass. Never put passwords or keys in this file.

Steps: 0 Project rules, 1 Setup and health check, 2 Database, 3 Login and access, 4 Services, workers and nearby search, 5 Request and accept, 6 Price, finish and cancel, 7 Money and points, 8 Photos, CNIC and reviews, 9 Admin pages, 10 Notifications, 11 Security check, 12 Deploy and keep-alive.

## How the app works

1. The customer chooses a service and writes what is needed.
2. A map shows nearby available workers with inspection fee, work offered, rating and distance.
3. The customer picks one and sends the request.
4. The worker accepts if available. Commission is taken from his wallet, and both sides see the address and phone number.
5. The worker inspects and gives the labour price. The customer approves or rejects it. If rejected, only the inspection fee is paid.
6. The customer pays the worker directly. Materials are separate.
7. Both mark the job complete, and the customer rates the worker.

## Business rules

### Money

- Money is whole rupees. Only the backend calculates fees and balances.
- Balance is the sum of the worker's wallet entries. All money changes run in one database transaction.
- Commission is 10% of the inspection fee (Rs 20 on Rs 200).
- Commission is 7% for the rest of the month after 30 completed jobs that month, only with an average rating of 4.0 or higher.
- Commission is charged on the full inspection fee, even when the customer has a discount.
- Round half up to whole rupees. A month follows Asia/Karachi time.
- Top-up: the worker sends cash, Easypaisa or JazzCash; the admin approves it.

### Points and reward

- 1 point per completed job.
- 20 points give Rs 100 off the next inspection fee (never more than the fee).
- The app adds the same amount to that worker's wallet, so the worker loses nothing.

### Low balance

A worker is hidden from the map and cannot get or accept requests if his balance is 0, negative, or less than his commission. He can still log in and top up, and reappears when the top-up is approved. Enforce this in nearby search, create job and accept.

### Requests and cancellation

- An unanswered request expires after 10 minutes; nothing is deducted. Check this when jobs are read or accepted.
- Customer cancels: commission returns to the worker's wallet.
- Worker cancels: he gives a reason, the job goes to `under_review`, and the admin checks with both sides, then returns or keeps the commission.

### Schedule

- Each job has `starts_at` and `ends_at` (default 2 hours).
- No limit on jobs per day. Accepted jobs must not overlap and need a 30 minute travel gap: after 10:00 to 11:00, the next can start at 11:30.
- Accept locks the worker row inside a transaction; the database exclusion constraint backs it up.
- At `ends_at` the worker is asked "Job completed?". Yes: mark `worker_done` and free him. Not yet: ask for a new end time.
- He can mark done early. `ends_at` then becomes now, but never earlier than `starts_at` plus one minute.
- `POST /jobs/{id}/extend` lengthens a job and alerts the admin on a clash.
- `GET /workers/nearby` takes `starts_at` and hides workers who are busy then.

### Workers without smartphones

"Without smartphone" means a basic keypad phone: the worker has a callable phone number but cannot use the Android app.

- The admin creates the worker account in the admin portal (name, phone, service, area/map pin, inspection fee, work offered, photo, verified, available). It is marked `managed_by_admin`; app login is blocked for it.
- The worker appears on the map when verified, available and balance > 0. Their map pin is their shop or home area, not a live location.
- When a customer requests a managed worker, the admin is notified: a dashboard alert/list with auto-refresh and sound, plus FCM push to the admin's mobile (via the app; agree admin sign-in and device-token flow with Person 2).
- The admin calls the worker, tells him the job details (exact customer address and phone stay hidden until acceptance), and accepts or declines for him. Accept runs the same transaction rules (lock worker row, expiry, 30-minute gap, balance, commission from the worker's wallet) and reveals address and phone to both sides. Every admin action is logged in `admin_actions`.
- The admin records his availability and job completion by phone.

### Ratings

After a completed job, only that customer can give 1 to 5 stars and a comment, once. The worker profile shows average rating, number of reviews, comments and completed jobs, without customer phone or address. The admin can hide abusive comments.

### Services

The admin adds, renames (English and Urdu) or deactivates services. Never delete a used one. The app loads them from `GET /services`, so a new service needs no app update.

### Photos and CNIC

| File | Who can see it | Kept for |
| --- | --- | --- |
| Worker profile photo | Customers and admin | While the account is active |
| CNIC number (encrypted) and images | Admin only | While registered; delete when no longer needed |
| Job photos (max 3, about 300 KB each) | That customer, the chosen worker, admin | Until completed, rejected, cancelled or expired |

- Store files in private Supabase Storage through the backend. The service key stays on the server. Give short-lived links after permission checks.
- Delete job photos from storage and database when the job closes. A job under review keeps them.
- An hourly `POST /tasks/cleanup`, protected by a secret, removes any that were missed.
- Ask the worker's consent before storing his CNIC.

## Job statuses

`requested`, `accepted`, `priced`, `approved`, `completed`, `rejected`, `cancelled`, `expired`, `under_review`

### Strict transition table (Step 6)

| Action | Who | Allowed from | Result |
| --- | --- | --- | --- |
| `POST /jobs/{id}/decline` | assigned worker | `requested` | `cancelled` with `cancel_reason = "Declined by worker"` |
| `POST /jobs/{id}/price` | assigned worker | `accepted` | `priced`; `labour_price` set once |
| `POST /jobs/{id}/approve` | job customer | `priced` | `approved` |
| `POST /jobs/{id}/reject` | job customer | `priced` | `rejected` |
| `POST /jobs/{id}/complete` | job customer | `approved`, `customer_done = false` | sets `customer_done`; status becomes `completed` only when both flags are true |
| `POST /jobs/{id}/complete` | assigned worker | `approved`, `worker_done = false` | sets `worker_done` and `worker_done_at`; if `now < ends_at`, sets `ends_at = max(now, starts_at + 1 minute)`; status becomes `completed` only when both flags are true |
| `POST /jobs/{id}/extend` | assigned worker | `accepted`, `priced`, `approved`, neither done flag | lengthens `ends_at` (must be later than current `ends_at` and in the future); sets `extension_clash = true` if the new range plus the 30-minute travel gap overlaps another active job |
| `POST /jobs/{id}/cancel` | job customer | `requested`, `accepted`, `priced`, `approved`, neither done flag | `cancelled` (final; optional reason) |
| `POST /jobs/{id}/cancel` | assigned worker | `accepted`, `priced`, `approved`, neither done flag | `under_review`; a non-empty reason is required |
| lazy expiry | system | `requested` past `expires_at` | `expired` |

Anything not listed is rejected with `409`. A flagged `extension_clash` job stays busy in
application checks and is left for the admin to resolve. `under_review` jobs are settled by the
admin in a later step.

## Security

- Check on every request that the job, wallet or profile belongs to the logged-in user.
- Never send phone or exact address before acceptance. The map shows an approximate location.
- Hash passwords with Argon2 or bcrypt. Use short-lived tokens with refresh. Rate limit login.
- Admin: separate strong password, login limit, CSRF protection, a log of actions.
- Validate all input, use SQLAlchemy queries, limit upload type and size, keep files private.
- CNIC is never sent to the app.
- HTTPS only, encrypted database connection, tested backups.
- Keys live in Render settings, never in the app or Git. Private repository and two-step login on all accounts.
- Security test: with two customers and two workers, every attempt to open, change or cancel each other's jobs by ID must fail.

## Database schema

```sql
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE users (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name TEXT NOT NULL,
  phone TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('customer','worker','admin')),
  blocked BOOLEAN NOT NULL DEFAULT false,
  managed_by_admin BOOLEAN NOT NULL DEFAULT false,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE services (
  id SERIAL PRIMARY KEY,
  name_en TEXT NOT NULL UNIQUE,
  name_ur TEXT NOT NULL,
  active BOOLEAN NOT NULL DEFAULT true
);

CREATE TABLE workers (
  user_id UUID PRIMARY KEY REFERENCES users(id),
  service_id INT NOT NULL REFERENCES services(id),
  area TEXT NOT NULL,
  lat DOUBLE PRECISION NOT NULL,
  lng DOUBLE PRECISION NOT NULL,
  inspection_fee INT NOT NULL CHECK (inspection_fee >= 0),
  work_offered TEXT,
  photo_path TEXT,
  verified BOOLEAN NOT NULL DEFAULT false,
  available BOOLEAN NOT NULL DEFAULT false
);

CREATE TABLE jobs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  customer_id UUID NOT NULL REFERENCES users(id),
  worker_id UUID NOT NULL REFERENCES workers(user_id),
  status TEXT NOT NULL DEFAULT 'requested' CHECK (status IN
    ('requested','accepted','priced','approved','completed',
     'rejected','cancelled','expired','under_review')),
  description TEXT NOT NULL,
  address TEXT NOT NULL,
  lat DOUBLE PRECISION,
  lng DOUBLE PRECISION,
  inspection_fee INT NOT NULL,
  discount INT NOT NULL DEFAULT 0,
  commission INT,
  labour_price INT,
  cancel_reason TEXT,
  expires_at TIMESTAMPTZ NOT NULL,
  starts_at TIMESTAMPTZ NOT NULL,
  ends_at TIMESTAMPTZ NOT NULL CHECK (ends_at > starts_at),
  customer_done BOOLEAN NOT NULL DEFAULT false,
  worker_done BOOLEAN NOT NULL DEFAULT false,
  worker_done_at TIMESTAMPTZ,
  extension_clash BOOLEAN NOT NULL DEFAULT false,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE wallet_entries (
  id BIGSERIAL PRIMARY KEY,
  worker_id UUID NOT NULL REFERENCES workers(user_id),
  job_id UUID REFERENCES jobs(id),
  kind TEXT NOT NULL CHECK (kind IN
    ('free_credit','topup','commission','refund','reward_credit')),
  amount INT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (job_id, kind)
);

CREATE TABLE topup_requests (
  id BIGSERIAL PRIMARY KEY,
  worker_id UUID NOT NULL REFERENCES workers(user_id),
  amount INT NOT NULL CHECK (amount > 0),
  transaction_ref TEXT UNIQUE,
  screenshot_path TEXT,
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','approved','rejected'))
);

CREATE TABLE point_entries (
  id BIGSERIAL PRIMARY KEY,
  customer_id UUID NOT NULL REFERENCES users(id),
  job_id UUID NOT NULL REFERENCES jobs(id),
  points INT NOT NULL,
  UNIQUE (job_id, points)
);

CREATE TABLE reviews (
  job_id UUID PRIMARY KEY REFERENCES jobs(id),
  rating INT NOT NULL CHECK (rating BETWEEN 1 AND 5),
  comment TEXT,
  hidden BOOLEAN NOT NULL DEFAULT false,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE device_tokens (
  token TEXT PRIMARY KEY,
  user_id UUID NOT NULL REFERENCES users(id)
);

CREATE TABLE worker_documents (
  worker_id UUID PRIMARY KEY REFERENCES workers(user_id),
  cnic_encrypted TEXT NOT NULL,
  cnic_front_path TEXT NOT NULL,
  cnic_back_path TEXT NOT NULL,
  consented_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE job_photos (
  id BIGSERIAL PRIMARY KEY,
  job_id UUID NOT NULL REFERENCES jobs(id),
  file_path TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE refresh_tokens (
  id BIGSERIAL PRIMARY KEY,
  user_id UUID NOT NULL REFERENCES users(id),
  token_hash TEXT NOT NULL UNIQUE,
  expires_at TIMESTAMPTZ NOT NULL,
  revoked_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE admin_actions (
  id BIGSERIAL PRIMARY KEY,
  admin_id UUID NOT NULL REFERENCES users(id),
  action TEXT NOT NULL,
  target TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Must be a function: the inline expression fails as not IMMUTABLE.
CREATE FUNCTION busy_range(s TIMESTAMPTZ, e TIMESTAMPTZ) RETURNS tstzrange
  LANGUAGE sql IMMUTABLE
  AS $$ SELECT tstzrange(s, e + INTERVAL '30 minutes') $$;

-- extension_clash is set by POST /jobs/{id}/extend when the longer job
-- collides with another booked job; admin is alerted and resolves the clash.
ALTER TABLE jobs ADD CONSTRAINT no_overlap EXCLUDE USING gist (
  worker_id WITH =,
  busy_range(starts_at, ends_at) WITH &&
) WHERE (status IN ('accepted','priced','approved') AND NOT worker_done
         AND NOT extension_clash);

CREATE INDEX ON jobs (worker_id, ends_at) WHERE NOT worker_done;
CREATE INDEX ON jobs (customer_id);
CREATE INDEX ON jobs (worker_id);
CREATE INDEX ON workers (service_id, available, verified);
```

## API agreement

Agree any change together and update these tables.

| Endpoint | Does |
| --- | --- |
| POST /auth/register, /auth/login | Phone and password, returns token and role |
| GET /services | Active services |
| GET /workers/nearby?service_id&starts_at&lat&lng | Available workers for the map |
| PATCH /workers/me | Availability, fee, area, work offered |
| POST /jobs, GET /jobs, GET /jobs/{id} | Request a worker, follow jobs |
| POST /jobs/{id}/accept, /decline | Worker answers |
| POST /jobs/{id}/price, /approve, /reject | Labour price and decision |
| POST /jobs/{id}/complete, /extend, /cancel, /review | Finish, cancel, rate |
| GET /wallet, GET /points | Balance, history, points |

Added for the backend (tell Person 2):

| Endpoint | Does |
| --- | --- |
| GET, HEAD /health | Keep-alive check, no database query |
| POST /auth/refresh, /auth/logout | Renew or end a session |
| GET /workers/{id}/reviews | Public reviews of a worker |
| POST /wallet/topups | Worker asks for a top-up |
| POST /tasks/cleanup | Hourly cleanup, protected by a secret |

Paths for photo uploads, CNIC upload and device token registration are not fixed yet. Define them in `docs/api-examples.md`.

## Open questions

Ask before building the part that depends on one.

1. If a job with a reward discount is cancelled, rejected or expires, do the 20 points return and is the Rs 100 worker credit reversed?
2. When is the reward credit added to the wallet: on accept or on completion?
3. `free_credit` is a wallet entry kind, but no rule says who gets it or how much.
4. Do both sides have to mark complete before the point is given?