# ServicesApp API examples

For Person 2 (Flutter app). This file is updated after each backend step; it currently covers
Steps 1–5.

- Local base URL: `http://127.0.0.1:8000`
- Send JSON with `Content-Type: application/json`.
- Protected routes need `Authorization: Bearer <access_token>`.
- Timestamps are ISO 8601. If no timezone is sent, the backend treats the time as Pakistan time
  (`+05:00`), so sending `2026-12-28T10:00:00+05:00` or UTC `Z` is clearest.
- Error bodies are `{"detail": "message"}`. Validation errors (`422`) use FastAPI's list format:
  `{"detail": [{"loc": ["body", "phone"], "msg": "...", "type": "..."}]}`.
- Never send a phone number or exact address to customers before a worker accepts a job. Nearby
  search returns only an approximate location.

## GET /health and HEAD /health

No login, no database query.

Response `200`:

```json
{"status": "ok"}
```

`HEAD /health` returns `200` with an empty body.

## POST /auth/register

Creates a `customer` or `worker`. It can never create an `admin`. Phone numbers are normalized to
`03XXXXXXXXX`; `+92`, `92`, spaces and dashes are accepted. Password must be 8–128 characters.

Request:

```json
{
  "name": "Ali Khan",
  "phone": "03001234567",
  "password": "password-123",
  "role": "worker"
}
```

Response `201`:

```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "refresh_token": "opaque-random-string",
  "token_type": "bearer",
  "expires_in": 900,
  "role": "worker",
  "user_id": "3f1c2a9e-6d0b-4d0d-9a57-0a1c5f2f9b11",
  "name": "Ali Khan",
  "phone": "03001234567"
}
```

Errors: duplicate phone `409`; invalid input or `"role": "admin"` `422`.

## POST /auth/login

Request:

```json
{
  "phone": "03001234567",
  "password": "password-123"
}
```

Response `200`: same body as register, with new `access_token` and `refresh_token`.

Errors: wrong phone/password `401`; blocked or admin-managed account `403`; after 5 failed
attempts for the same IP and phone within 15 minutes, `429` with a `Retry-After` header.

## POST /auth/refresh

Request:

```json
{
  "refresh_token": "opaque-random-string"
}
```

Response `200`: same body as register. The refresh token is rotated: the old refresh token stops
working immediately and the response contains a new `refresh_token` and `access_token`.

Errors: unknown, expired or already-used refresh token `401`; blocked or admin-managed account
`403`.

## POST /auth/logout

Request:

```json
{
  "refresh_token": "opaque-random-string"
}
```

Response `200`:

```json
{"detail": "Logged out"}
```

The refresh token is revoked. Logging out again, or with an unknown token, still returns `200`.
Access tokens are short-lived (15 minutes) and are not stored server-side.

## GET /services

No login. Returns only active services, ordered by `id`. New active services added by the admin
appear automatically, so the app needs no update.

Response `200`:

```json
[
  {"id": 1, "name_en": "electrician", "name_ur": "الیکٹریشن"},
  {"id": 2, "name_en": "plumber", "name_ur": "پلمبر"},
  {"id": 3, "name_en": "carpenter", "name_ur": "بڑھئی"},
  {"id": 4, "name_en": "painter", "name_ur": "پینٹر"}
]
```

Deactivated services are not returned.

## PATCH /workers/me

Requires a logged-in, active `worker` account (not blocked, not admin-managed).

If the worker has no profile yet, the first call creates it and must include `service_id`, `area`,
`lat`, `lng` and `inspection_fee`. Later calls update only the fields sent.

Create request:

```json
{
  "service_id": 1,
  "area": "Gulberg, Lahore",
  "lat": 31.5204,
  "lng": 74.3587,
  "inspection_fee": 200,
  "work_offered": "House wiring, fan and switch repair",
  "available": true
}
```

Update request (only `available` and fee change):

```json
{
  "available": true,
  "inspection_fee": 250
}
```

Response `200`:

```json
{
  "user_id": "3f1c2a9e-6d0b-4d0d-9a57-0a1c5f2f9b11",
  "service_id": 1,
  "area": "Gulberg, Lahore",
  "lat": 31.5204,
  "lng": 74.3587,
  "inspection_fee": 250,
  "work_offered": "House wiring, fan and switch repair",
  "verified": false,
  "available": true
}
```

Field rules:

- `service_id`: active service id.
- `area`: 1–200 characters.
- `lat`: -90 to 90; `lng`: -180 to 180.
- `inspection_fee`: whole rupees, 0 to 1,000,000.
- `work_offered`: up to 1000 characters, or `null` to clear.
- `available`: boolean.
- `verified` is read-only; only the admin can verify a worker. Sending `verified` or any other
  unknown field returns `422`.
- Sending an empty object `{}` returns `422`.

Errors: no/invalid token `401`; customer/admin/blocked/managed account `403`; incomplete first
profile, invalid field or empty patch `422`; unknown or inactive service `404`.

## GET /workers/nearby

Requires a logged-in active account (`Authorization: Bearer <access_token>`).

Query parameters (all required):

- `service_id`: active service id
- `starts_at`: when the customer wants the worker to start
- `lat`, `lng`: customer's current location

Example:

```http
GET /workers/nearby?service_id=1&starts_at=2026-12-28T10:00:00%2B05:00&lat=31.5204&lng=74.3587
Authorization: Bearer <access_token>
```

Response `200` (nearest first):

```json
[
  {
    "worker_id": "3f1c2a9e-6d0b-4d0d-9a57-0a1c5f2f9b11",
    "name": "Ali Khan",
    "service_id": 1,
    "area": "Gulberg, Lahore",
    "work_offered": "House wiring, fan and switch repair",
    "inspection_fee": 200,
    "rating": 4.5,
    "review_count": 12,
    "distance_km": 1.23,
    "approx_lat": 31.52,
    "approx_lng": 74.36
  }
]
```

What the response means and what is hidden:

- Only workers who are verified, available, not blocked, belong to the requested active service,
  and are free at `starts_at` are returned.
- A worker is busy at `starts_at` when an `accepted`, `priced` or `approved` job with
  `worker_done = false` covers that moment plus the 30-minute travel gap:
  `job.starts_at <= starts_at < job.ends_at + 30 minutes`. Requested, completed, cancelled,
  rejected, expired and under-review jobs do not hide the worker; `worker_done = true` frees him.
- Worker balance is the sum of `wallet_entries.amount`. It must be **greater than 0** and **at
  least the commission** on the inspection fee. At this step commission is 10% of the inspection
  fee, rounded half up to whole rupees; the 7% monthly rate and admin-configurable rates are added
  in Step 7.
- Workers without smartphones (created by admin) appear here when the same rules pass. Their pin
  is their shop/home area, not a live phone location.
- `distance_km` is the server-calculated Haversine distance from the customer's `lat`/`lng`,
  rounded to 2 decimals.
- `approx_lat` and `approx_lng` are the worker's coordinates rounded to 2 decimals (roughly 1 km
  grid), never the exact coordinates. `area` is the worker's text area, not a customer address.
  The response never includes worker phone, exact address, or exact coordinates.
- `rating` is the average of visible (not hidden) reviews on completed jobs, rounded to 2 decimals;
  `0.0` when `review_count` is `0`.
- `worker_id` is used as the worker id when creating a job in Step 5.
- `name` is the worker's display name. Photos will be added later in Step 8.

Errors: missing/invalid token `401`; blocked/managed account `403`; unknown or inactive service
`404`; missing/invalid query parameter `422` (for example `lat=91` or a bad `starts_at`).

## Jobs (Steps 5 and 6)

All job routes need `Authorization: Bearer <access_token>`. A job's customer is the logged-in
customer who created it; its worker is the `worker_id` chosen in `POST /jobs`.

Sensitive fields are hidden until acceptance:

- Before acceptance (status `requested` or `expired`), responses never contain `address`, `lat`,
  `lng`, `customer_phone` or `worker_phone`.
- A declined request has status `cancelled` with `cancel_reason: "Declined by worker"`; because it
  was never accepted it also stays hidden.
- Once a worker accepts, both the customer and that worker see `address`, `lat`/`lng` (if the
  customer sent them), `customer_phone` and `worker_phone`. Other users always get `403` for the
  job. The same contact fields are shown for later post-acceptance statuses (`priced`, `approved`,
  `completed`, `rejected`, `under_review`).
- Null fields are omitted from JSON responses.

A requested job expires 10 minutes after it is created. Expiry is checked whenever jobs are read
and whenever the worker accepts or declines; an expired job becomes `expired`. Nothing is charged
for an expired request.

### POST /jobs

Customer only. Creates a request for one worker.

Request:

```json
{
  "worker_id": "3f1c2a9e-6d0b-4d0d-9a57-0a1c5f2f9b11",
  "description": "Kitchen fan stopped working and a switch is loose",
  "address": "House 12, Street 4, Gulberg, Lahore",
  "lat": 31.5204,
  "lng": 74.3587,
  "starts_at": "2026-12-28T10:00:00+05:00"
}
```

- `worker_id`: UUID returned as `worker_id` by `GET /workers/nearby`.
- `description`: 1–2000 characters; `address`: 1–500 characters.
- `starts_at`: required, must be in the future. A timestamp without timezone is treated as
  Pakistan time (`+05:00`).
- `ends_at`: optional; defaults to `starts_at` plus 2 hours; must be after `starts_at`.
- `lat`, `lng`: optional customer coordinates; send both or neither.
- Unknown fields (for example `inspection_fee` or `discount`) return `422`.
- The backend copies `inspection_fee` from the worker's profile and sets `discount` to `0`.

The worker must exist, be a verified and available worker for an active service, not be blocked,
have wallet balance greater than `0` and at least the commission on the inspection fee, and have
no accepted/priced/approved job overlapping this period plus the 30-minute travel gap. Several
customers may have pending `requested` jobs for the same worker at the same time; the first one
accepted wins.

Response `201` (contact/location hidden until acceptance):

```json
{
  "id": "8d6a0a54-6d5c-4a3e-9c57-2f1a7c7e9d10",
  "status": "requested",
  "customer_id": "0f0e7df0-1a2b-4c3d-8e9f-1234567890ab",
  "worker_id": "3f1c2a9e-6d0b-4d0d-9a57-0a1c5f2f9b11",
  "customer_name": "Sara Ahmed",
  "worker_name": "Ali Khan",
  "description": "Kitchen fan stopped working and a switch is loose",
  "inspection_fee": 200,
  "discount": 0,
  "expires_at": "2026-12-27T15:10:00Z",
  "starts_at": "2026-12-28T05:00:00Z",
  "ends_at": "2026-12-28T07:00:00Z",
  "customer_done": false,
  "worker_done": false,
  "extension_clash": false,
  "created_at": "2026-12-27T15:00:00Z"
}
```

Timestamps in the response are timezone-aware ISO 8601 (UTC or an offset representing the same
instant). Optional fields such as `commission`, `labour_price`, `cancel_reason` and
`worker_done_at` are omitted until they have a value. `extension_clash` is always present (false
unless an `/extend` created a schedule clash for the admin).

Errors: no/invalid token `401`; worker/admin/blocked/managed account `403`; invalid field, past
`starts_at` or `ends_at <= starts_at` `422`; unknown worker `404`; worker unverified, unavailable,
blocked, on an inactive service, low balance or busy at that time `409`.

### GET /jobs

Customer or worker. Returns only the logged-in user's jobs: a customer sees jobs they requested, a
worker sees jobs assigned to them. Newest first. Expired unanswered requests are marked `expired`
before the list is returned.

Response `200`: array of job objects in the same shape as `POST /jobs` (with contact fields added
only where allowed as described above).

### GET /jobs/{id}

Customer or worker, only if they are that job's customer or worker. Returns one job object.
Strangers get `403`; an unknown id gets `404`.

Example after acceptance:

```json
{
  "id": "8d6a0a54-6d5c-4a3e-9c57-2f1a7c7e9d10",
  "status": "accepted",
  "customer_id": "0f0e7df0-1a2b-4c3d-8e9f-1234567890ab",
  "worker_id": "3f1c2a9e-6d0b-4d0d-9a57-0a1c5f2f9b11",
  "customer_name": "Sara Ahmed",
  "worker_name": "Ali Khan",
  "description": "Kitchen fan stopped working and a switch is loose",
  "inspection_fee": 200,
  "discount": 0,
  "expires_at": "2026-12-27T15:10:00Z",
  "starts_at": "2026-12-28T05:00:00Z",
  "ends_at": "2026-12-28T07:00:00Z",
  "customer_done": false,
  "worker_done": false,
  "extension_clash": false,
  "created_at": "2026-12-27T15:00:00Z",
  "address": "House 12, Street 4, Gulberg, Lahore",
  "lat": 31.5204,
  "lng": 74.3587,
  "customer_phone": "03001234567",
  "worker_phone": "03007654321"
}
```

### POST /jobs/{id}/accept

Worker only, and only the worker assigned to the job. No request body. Accepts a `requested` job
inside one transaction that locks the job and worker rows and rechecks:

- the request has not expired (`409` if expired, after marking it `expired`);
- the job is still `requested` (`409` on double accept or after decline/cancel/expiry);
- the worker is still verified, available, unblocked and on an active service;
- wallet balance is greater than `0` and at least the commission on the job's inspection fee;
- no other `accepted`, `priced` or `approved` job with `worker_done = false` overlaps this job's
  time range plus the 30-minute travel gap. The database `no_overlap` constraint is the final
  backstop. For example, after a 10:00–11:00 job, 11:15 is rejected and 11:30 is accepted.

Response `200`: the job with status `accepted` and contact/location fields now visible to both
sides.

Errors: no/invalid token `401`; customer/admin account or another worker `403`; unknown job `404`;
already accepted, expired, low balance, worker unavailable or schedule clash `409`.

### POST /jobs/{id}/decline

Worker only, and only the worker assigned to the job. No request body. A `requested` job becomes
`cancelled` with `cancel_reason: "Declined by worker"`; contact/location stays hidden. There is no
separate `declined` status in the job status list.

Response `200`: the job with `status: "cancelled"` and `cancel_reason`.

Errors: no/invalid token `401`; customer/admin account or another worker `403`; unknown job `404`;
expired or already answered job `409` (an expired request is marked `expired` first).

## Job price, finish and cancel (Step 6)

All six routes below need a bearer token. They are only for the named participant: unauthenticated
requests get `401`; the wrong role, an admin, or any other customer/worker gets `403`; an unknown
job id gets `404`. Any action not allowed by the table below returns `409`. Invalid request bodies
return `422`. Successful responses are `200` with the full job object (same shape as
`GET /jobs/{id}`). Contact/location fields stay visible after acceptance, but a job cancelled
before completion hides them again.

| Endpoint | Who | Allowed from | Result |
| --- | --- | --- | --- |
| `POST /jobs/{id}/price` | assigned worker | `accepted` | `priced` with `labour_price` |
| `POST /jobs/{id}/approve` | job customer | `priced` | `approved` |
| `POST /jobs/{id}/reject` | job customer | `priced` | `rejected` |
| `POST /jobs/{id}/complete` | job customer | `approved` (`customer_done = false`) | sets `customer_done`; `completed` only if `worker_done` is also true |
| `POST /jobs/{id}/complete` | assigned worker | `approved` (`worker_done = false`) | sets `worker_done` and `worker_done_at`; may shorten `ends_at`; `completed` only if `customer_done` is also true |
| `POST /jobs/{id}/extend` | assigned worker | `accepted`, `priced`, `approved` (neither side done) | lengthens `ends_at`; sets `extension_clash` if it clashes |
| `POST /jobs/{id}/cancel` | job customer | `requested`, `accepted`, `priced`, `approved` (neither side done) | `cancelled` (final) |
| `POST /jobs/{id}/cancel` | assigned worker | `accepted`, `priced`, `approved` (neither side done) | `under_review` (reason required) |

`complete` stores `customer_done` and `worker_done` separately. When the worker marks the job done,
`worker_done_at` is set to now. If now is earlier than `ends_at`, `ends_at` is set to
`max(now, starts_at + 1 minute)`, so it is pulled forward to now but never earlier than one minute
after `starts_at`; if `ends_at` has already passed it is left unchanged. The status stays
`approved` until both flags are true. Completing twice for the same side returns `409`. A job that
is already `completed` or in any other status cannot be completed (`409`).

### POST /jobs/{id}/price

Assigned worker only. Only an `accepted` job can be priced, and only once.

Request:

```json
{
  "labour_price": 350
}
```

`labour_price` is a strict whole number of rupees from `0` to `1,000,000` (strings, booleans,
decimals, negatives and extra fields return `422`).

Response `200`: job with `status: "priced"` and `labour_price: 350`. A second price call or a price
call in any other status returns `409` without changing the job.

### POST /jobs/{id}/approve

Job's customer only. No request body. Only a `priced` job can be approved; it becomes `approved`.
Approving before a price exists (`accepted`) or in any other status returns `409`. Labour price and
wallet settlement are handled in Step 7.

### POST /jobs/{id}/reject

Job's customer only. No request body. Only a `priced` job can be rejected; it becomes `rejected`.
Any other status returns `409`. Inspection-fee-only settlement is handled in Step 7.

### POST /jobs/{id}/complete

Either the job's customer or its assigned worker. No request body. Allowed only while the job is
`approved` and that side has not already marked it done.

Response while only the customer has marked done (status stays `approved`):

```json
{
  "id": "8d6a0a54-6d5c-4a3e-9c57-2f1a7c7e9d10",
  "status": "approved",
  "customer_done": true,
  "worker_done": false,
  "starts_at": "2026-12-28T05:00:00Z",
  "ends_at": "2026-12-28T07:00:00Z",
  "extension_clash": false
}
```

(Only changed/selected fields shown.) After the worker also marks done, the job becomes
`completed`, includes `worker_done_at`, and its `ends_at` follows the rule above. If the worker
marks done first, the customer's later call completes the job without changing `ends_at` again.

### POST /jobs/{id}/extend

Assigned worker only. Allowed only while the job is `accepted`, `priced` or `approved` and neither
`customer_done` nor `worker_done` is true (`409` otherwise, including `requested`).

Request:

```json
{
  "ends_at": "2026-12-28T12:30:00+05:00"
}
```

`ends_at` must be strictly later than the current `ends_at` and in the future (`422` otherwise). A
timestamp without timezone is treated as Pakistan time (`+05:00`). Unknown fields return `422`.

The status does not change. The backend checks the worker's other active jobs (`accepted`,
`priced`, `approved` with `worker_done = false`) using the 30-minute travel gap:

- No clash: `200` with the new `ends_at` and `extension_clash: false` (a previous clash flag is
  cleared).
- Clash: still `200` with the new `ends_at` and `extension_clash: true`. The overlap is saved so
  the admin can see and resolve the clash in the admin pages (Steps 9–10). Application busy checks
  still treat the flagged job as busy for new requests/accepts and nearby search. A later
  non-clashing extension clears the flag.

### POST /jobs/{id}/cancel

The job's customer or assigned worker. Optional request body:

```json
{
  "reason": "Changed plans"
}
```

`reason` is trimmed; if provided it must be 1–500 characters (blank or too long returns `422`).
Unknown fields return `422`.

- **Customer:** allowed from `requested`, `accepted`, `priced` or `approved` when neither side has
  marked completion. No body, `{}` or an optional reason are accepted. The job becomes `cancelled`
  and that is final; every later action returns `409`. A cancelled response hides `address`,
  `lat`/`lng` and phone numbers.
- **Worker:** not allowed from `requested` (`409`; use `/decline`). From `accepted`, `priced` or
  `approved` with neither side done, a non-empty `reason` is required; the job becomes
  `under_review` with `cancel_reason` set, and contact/location stays visible. Missing, blank or
  invalid reason returns `422`. Calling cancel again, or on any terminal status, returns `409`.

If a `requested` job has already passed `expires_at`, it is marked `expired` and cancel returns
`409`.

## Not built yet

The wallet, points, reviews, photos, admin and notification endpoints will be documented here in
their steps before/with implementation.
