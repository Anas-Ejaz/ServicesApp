# AGENTS.md

Rules for everyone (human or AI) working in this repository. Read `docs/design.md` and `docs/PROGRESS.md` too before any work.

## Stack

- **This repository part:** backend only — FastAPI, SQLAlchemy, Alembic, Neon PostgreSQL, Render free tier, server-rendered admin pages.
- **Other services:** private Supabase Storage (files go through the backend), Firebase Cloud Messaging (push), flutter_map with OpenStreetMap (in the Flutter app only).
- **Flutter app:** one Android app with customer and worker roles, built by Person 2. Both people follow the API agreement below.
- **Not used:** Redis, Google Maps, SMS, payment gateway.
- **Every tool must be free.** Warn the user before anything costs money.
- Domain: a subdomain of `techbeeez.com`.

## Working rules

- **Do only the step the user asks for.** Do not jump ahead or build later steps early.
- Give **complete files with paths**, write tests, run them, and tell the user how to check by hand.
- **Never commit secrets** (keys, passwords, connection strings, tokens). Use `.env` locally and Render settings in production.
- **Never delete or weaken a test to make it pass.** Fix the code or ask.
- Ask before building any part that depends on an **open question** in `docs/design.md` or the unclear list.
- Do not write application code until the user asks for that step.

## Progress file

Keep `docs/PROGRESS.md` so work can resume in a new chat without losing context.

- Before any work, read `AGENTS.md`, `docs/design.md` and `docs/PROGRESS.md`, then check that the code matches what the progress file says.
- Detailed step-by-step build instructions are in `docs/Backend build steps and OpenCode prompts.pdf`; the original rules PDF is `Service app how it works and build prompts.pdf`.
- Create `docs/PROGRESS.md` if it is missing, listing Steps 0 to 12 as `not started`, `in progress` or `done`.
- Update it after each finished part of a step, not only at the end, so an interrupted session can continue.
- For each step record: what was built, main files, test command and result, decisions made, what is left, and the exact next action.
- Mark a step `done` only when its tests pass. Never put passwords or keys in this file.

Steps: 0 Project rules, 1 Setup and health check, 2 Database, 3 Login and access, 4 Services, workers and nearby search, 5 Request and accept, 6 Price, finish and cancel, 7 Money and points, 8 Photos, CNIC and reviews, 9 Admin pages, 10 Notifications, 11 Security check, 12 Deploy and keep-alive.

## Business rules

### Money

- Money is **whole rupees**. Only the backend calculates fees and balances.
- **Round half up** to whole rupees.
- **Months follow Asia/Karachi time.**
- Balance is the sum of the worker's wallet entries. All money changes run in one database transaction.
- Commission is **10% of the inspection fee** (Rs 20 on Rs 200) on accept.
- Commission is **7%** for the rest of the month after **30 completed jobs** that month, only with an **average rating of 4.0 or higher**.
- **Commission is charged on the full inspection fee, even when the customer has a discount.**
- **Admin-configurable rates:** the admin can change commission % rates and reward discount values through the admin portal, for all workers or for specific workers. Defaults stay 10% / 7% and 20 points = Rs 100 off until the admin changes them.
- Top-up: the worker sends cash, Easypaisa or JazzCash and sends a money screenshot to the admin; the admin manually credits the wallet according to the screenshot. Top-up requests stay pending until the admin approves them (unique `transaction_ref`).
- **Free credit:** Rs 500, assigned by the admin through the admin portal to the registered worker/shop (`free_credit` wallet entry).

### Points and reward

- 1 point per completed job. A job is `completed` only after **both** the customer and the worker mark it complete; the point and reward are given on completion.
- 20 points give Rs 100 off the next inspection fee (never more than the fee), unless the admin changes the discount settings.
- On completion, the app adds the same amount (Rs 100 by default) to that worker's wallet (`reward_credit`), so the worker loses nothing.
- If a job with a reward discount is **cancelled**, the 20 points return to the customer and the Rs 100 worker credit is reversed.

### Low balance

A worker needs a balance **greater than 0**. If his balance is 0 or negative he must recharge first: he is hidden from the map and cannot get or accept requests. He can still log in and top up, and reappears when the top-up is approved. Enforce this in nearby search, create job and accept.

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

"No smartphone" means a basic keypad phone: the worker has a callable phone number but cannot use the Android app.

- The admin creates the worker account in the admin portal (name, phone, service, area/map pin, inspection fee, work offered, photo, verified, available). It is a managed worker account (`users.managed_by_admin = true`); app login is blocked for it.
- The worker appears on the map when verified, available and balance > 0. Their map pin is their shop or home area, not a live location.
- When a customer requests a managed worker, the admin is notified: dashboard alert/list with auto-refresh and sound, plus FCM push to the admin's mobile (via the app; agree admin sign-in/device-token flow with Person 2).
- The admin calls the worker, gives the job details (exact customer address and phone stay hidden until acceptance), and accepts or declines on the worker's behalf. Accept uses the same transaction rules (lock worker row, expiry, 30-minute gap, balance, commission deducted from the worker's wallet) and acceptance is what reveals address and phone to both sides. Every admin action is logged in `admin_actions`.
- The admin records the worker's availability and job completion by phone.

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

## Security rules

- Check on every request that the job, wallet or profile belongs to the logged-in user.
- Never send phone or exact address before acceptance. The map shows an approximate location.
- Hash passwords with Argon2 or bcrypt. Use short-lived tokens with refresh. Rate limit login.
- Admin: separate strong password, login limit, CSRF protection, a log of actions.
- Validate all input, use SQLAlchemy queries, limit upload type and size, keep files private.
- CNIC is never sent to the app.
- HTTPS only, encrypted database connection, tested backups.
- Keys live in Render settings, never in the app or Git. Private repository and two-step login on all accounts.
- Security test: with two customers and two workers, every attempt to open, change or cancel each other's jobs by ID must fail.

## API agreement

Agree any change together (Person 1 and Person 2) and update these tables in `docs/design.md`.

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

Photo upload, CNIC upload and device token registration paths are not fixed yet; define them in `docs/api-examples.md` before implementing them.

## Folder layout

```
ServicesApp/
├── AGENTS.md                 # these rules
├── docs/
│   ├── design.md             # source of truth for rules, schema and API
│   ├── PROGRESS.md           # step-by-step progress, updated every part
│   └── api-examples.md       # to be created: fixed paths and payload examples
└── backend/                  # Person 1: backend + admin
    ├── alembic.ini
    ├── alembic/              # env.py, script.py.mako, versions/
    ├── requirements.txt
    ├── .env.example          # names only, no real secrets
    ├── README.md
    ├── app/
    │   ├── main.py           # FastAPI app entry
    │   ├── core/             # config, database, dependencies, security, rate_limit
    │   ├── models/           # SQLAlchemy models (one file per table/group)
    │   ├── schemas/          # Pydantic request/response schemas
    │   ├── routers/          # API routes: auth, services, workers, jobs, wallet, points, tasks, health
    │   ├── services/         # business logic: auth, jobs, commission, rewards, scheduling, reviews, storage, notifications, cleanup
    │   └── admin/            # server-rendered admin: auth, routes, templates/, static/
    └── tests/                # pytest suite (access, auth, commission, jobs, rewards, scheduling, ...)
```

The Flutter app is built separately by Person 2 and is not in this folder yet.
