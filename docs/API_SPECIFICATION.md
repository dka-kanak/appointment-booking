# API Specification — Appointment & Booking Management System

> **Status:** v1 contract derived from `docs/PRD.md` (authoritative; PRD §10, §8, §9, §11–13, §17–19).
> Values marked **“PROPOSAL — approval required”** are technical defaults *not* stated in the PRD and must be approved before implementation. Everything else traces to the PRD section noted.
> Owner: Odoo 20 custom module `knk_appointment_booking`. Mobile client: Flutter (iOS first release; Android future rollout). Odoo is the single source of truth.

---

## 1. Conventions

### 1.1 Base URL and versioning

```text
https://<odoo-domain>/api/v1/
```

- All mobile endpoints live under `/api/v1/`.
- Versioning: URL prefix (`/api/v1/`). Breaking changes ship as `/api/v2/`; additive fields never break v1 clients (PRD §10.1 “versioned routes”).
- Provider webhooks (payments) are **not** under the customer versioned contract; see §7.5.

### 1.2 HTTP methods

| Method | Use |
|---|---|
| `GET` | Reads. Must be side-effect free and safe to retry. |
| `POST` | Creates, actions (cancel, reschedule, verify, refresh, read). |
| `PUT` | Full replacement of a client-owned resource (profile, device token). |
| `PATCH` | Partial update (allowed as an alternative to `PUT` for profile). |
| `DELETE` | Removal (device token). |

Odoo internal controllers may use other verbs; the mobile contract above is the only v1 surface (PRD §10.1).

### 1.3 Request format

- `Content-Type: application/json`; body is a single JSON object (never arrays at top level).
- Unknown/extra fields are rejected with `422 VALIDATION_ERROR` (strict input validation, PRD §17.9). **PROPOSAL — approval required.**
- All `POST`/`PUT`/`PATCH` bodies must include only the documented fields.

### 1.4 Success response format (PRD §10.8)

```json
{
  "success": true,
  "message": "Appointment created successfully",
  "data": { "booking_id": 25, "booking_number": "APT00025", "status": "confirmed" }
}
```

- `message` is a human-readable English string (PRD example); clients must key logic off `success`/`data`/`error.code`, never off `message`.
- List responses add `meta` (see §1.6).

### 1.5 Error response format (PRD §10.8)

```json
{
  "success": false,
  "error": { "code": "SLOT_UNAVAILABLE", "message": "This time slot is no longer available." }
}
```

### 1.6 HTTP status codes and stable error codes

| HTTP | `error.code` | Meaning |
|---|---|---|
| 400 | `BAD_REQUEST` | Malformed JSON / unparseable request |
| 401 | `UNAUTHENTICATED` | Missing/invalid credentials where required |
| 401 | `TOKEN_EXPIRED` | Access token expired; client must refresh once, then re-login |
| 401 | `OTP_INVALID` / `OTP_EXPIRED` / `OTP_ATTEMPTS_EXCEEDED` | OTP failures (§3) |
| 403 | `FORBIDDEN` | Authenticated caller may not perform this action **and revealing the resource's existence is acceptable** (e.g. caller's own resource in a state that forbids the action, revoked/reused refresh token presented by its holder). Never used for another customer's/business's resource |
| 404 | `NOT_FOUND` | Resource does not exist, **or belongs to another customer/business and its existence must not be revealed** (no existence leak, §8) |
| 404 | `BOOKING_NOT_FOUND` | Booking id/number not found for this customer |
| 409 | `SLOT_UNAVAILABLE` | Slot taken/invalid at re-validation (PRD §10.8 example) |
| 409 | `BOOKING_CONFLICT` | Double-booking prevented server-side (PRD §18) |
| 409 | `IDEMPOTENCY_CONFLICT` | Same `Idempotency-Key` reused with a different payload |
| 422 | `VALIDATION_ERROR` | Field validation failed; `error.details` lists fields |
| 422 | `CANCELLATION_DEADLINE_PASSED` | Cancellation blocked by policy (PRD §7.1) |
| 422 | `RESCHEDULE_NOT_ALLOWED` | Reschedule blocked by policy/status (PRD §7.2) |
| 422 | `PAYMENT_REQUIRED` | Booking needs payment before confirmation (PRD §6) |
| 422 | `PAYMENT_NOT_VERIFIABLE` | Server-side provider verification failed (§7) |
| 429 | `RATE_LIMITED` | Rate limit exceeded; `Retry-After` header set |
| 500 | `INTERNAL_ERROR` | Unexpected server error; never expose stack traces/SQL |

`error.details` (optional): `{ "fields": { "<field>": "<reason>" } }`.

**Existence-hiding rule (applies everywhere, incl. §§5, 8):** if the caller is authenticated but the target belongs to another customer or another business, return `404` (`NOT_FOUND`/`BOOKING_NOT_FOUND`) — indistinguishable from missing. Return `403` only when the resource is the caller's own (or public) and the *action* is not permitted. Policy blocks on the caller's own booking (cancellation deadline, reschedule rules) use their specific `422` codes (§§5.8–5.9), not `403`. `409 SLOT_UNAVAILABLE` is reserved for booking-create/reschedule races (§§5.4, 5.9); availability *queries* never return `409` (§5.3).

### 1.7 Pagination (list endpoints)

- Query: `?page=1&page_size=20`. **PROPOSAL — approval required:** default `page_size=20`, maximum `100`; out-of-range values → `422`.
- Response:

```json
{
  "success": true,
  "message": "OK",
  "data": [ ],
  "meta": { "page": 1, "page_size": 20, "total_items": 57, "total_pages": 3 }
}
```

### 1.8 Filtering and sorting

- Filters are query parameters named after fields (e.g. `business_id`, `category_id`, `status`, `search` substring match).
- Sorting: `?sort=<field>&order=asc|desc`; default sort is documented per endpoint. Unknown sort fields → `422`.
- Filters combine with AND. Pagination applies after filtering/sorting.

### 1.9 Date, time, and timezone conventions

- Dates: `YYYY-MM-DD`. Times in slots: `HH:MM` (24-hour) **in the business timezone** (PRD §10.5 example).
- Every availability/booking response includes `"timezone"` (IANA name, e.g. `Asia/Kolkata`) — the business timezone from Odoo, never the phone's (PRD §18 “Business timezone differs from phone”).
- Timestamps returned outside slot contexts: ISO 8601 UTC with `Z` suffix. **PROPOSAL — approval required.**
- Client sends only `date` + `start_time` (+ ids); the server converts to UTC datetimes internally. Clients must never send computed UTC instants for booking.

### 1.10 Idempotency

- Header `Idempotency-Key: <client-generated unique string>` is **required** on `POST /bookings` and `POST /payments/initiate`, optional elsewhere (booking-create retention: 24 hours, scoped per customer).
- Replay with same key + same payload → original response, no duplicate record (PRD §18 double-tap case). Same key + different payload → `409 IDEMPOTENCY_CONFLICT`.

**Implementation boundary:** the private booking service requires a
server-resolved customer partner and a booking-create idempotency key. It
persists a dedicated `appointment.idempotency.request` claim scoped to
`(customer, operation, key)`, fingerprints validated request fields, and
reconstructs a customer-safe result from the stored booking reference. The
same key with a changed request maps to `IDEMPOTENCY_CONFLICT`. Booking,
answers, claim, and completion share the caller transaction; Odoo's request
retry boundary repeats the complete operation after serialization failure.
The initial retention is 24 hours; after expiry the key can be reused by
restarting its claim. The legacy booking-level key field/index remain for
compatibility and are not authoritative. Payment idempotency is independent
and is not implemented here. The service continues to delegate slot selection
and concurrency control to `_reserve_atomic()` and `_reschedule_atomic()`.
Controllers must resolve the authenticated principal and return only
customer-safe service data.

### 1.11 Identifiers (PRD §10.5/§10.6 examples use integers)

- Businesses, services, staff, notifications are addressed by their Odoo integer `id` in v1, always access-checked server-side (an id is **not** a credential). Bookings are additionally addressed by public `booking_number` (`APT…`); payments by `payment_reference`. **PROPOSAL — approval required:** consider opaque public UUIDs before public launch; do not expose internal sequence/record-rule internals beyond these ids.

---

## 2. Authentication model

### 2.1 Customer authentication (mobile) — OTP + custom tokens

**Proposed Authentication Architecture — Approval Required** (PRD §5.5, §10.2, §17). The Community-compatible core architecture is approved; the authentication *parameters* below (token lifetimes, OTP limits, session limits, rotation/reuse policies in the §2.1 table) are **proposals requiring approval** and are marked as such wherever they appear:

1. Customer requests an OTP for a mobile number → server validates, applies rate limits, sends OTP via configured SMS provider (provider itself is an integration decision; core module must not require it to install, PRD §8.2 pattern).
2. Customer submits OTP → server verifies **server-side** (expiry + attempt limits §8.3). On success the server finds/creates the customer mapped to an Odoo `res.partner` + a secured, non-internal-user auth identity (PRD §5.5: *“Do not create unrestricted internal Odoo users for every customer”*).
3. Server issues an **access token** (short-lived) + **refresh token** (long-lived, rotating). Tokens are stored **hashed** server-side (only hashes persisted; plaintext exists only at issuance) and in the mobile keychain/keystore on device (iOS Keychain in Phase 1, PRD §16.1).
4. Every authenticated call sends `Authorization: Bearer <access_token>`. The server derives the customer from the token's server-side session record. **Customer ids in request bodies/paths sent by the client are ignored/rejected** (PRD §10.6: *“Do not trust a customer ID sent by the application”*).

**Proposed lifetimes — PROPOSAL — approval required:**

| Parameter | Proposed default | Notes |
|---|---|---|
| OTP validity | 5 minutes | Single-use; invalidated after successful verify |
| OTP attempts per issued OTP | 5 | 6th attempt → `OTP_ATTEMPTS_EXCEEDED`, OTP burned, new OTP required |
| OTP resend cooldown | 30 seconds per mobile number | Earlier → `429 RATE_LIMITED` |
| OTP requests per mobile / per IP | 5 per 10 minutes each | **PROPOSAL**; tune with provider cost limits |
| Access token expiry | 30 minutes | Stateless-looking to client; validated against server session/record |
| Refresh token expiry | 30 days (sliding on each rotation) | Each refresh rotates: old refresh token revoked immediately (reuse → revoke token family, `401`) |
| Session/device limit | **PROPOSAL:** max 5 active sessions per customer; oldest revoked beyond limit | Listed via device registration (§6) |

Token rotation on refresh and revocation on logout are mandatory (PRD §10.2 `/auth/refresh`, `/auth/logout`; §17.3 token expiration/revocation).

**PRD §10.2 endpoint mapping (no PRD endpoint silently removed or renamed — mapping is explicit):**

| PRD §10.2 endpoint | Chosen v1 contract | Rationale |
|---|---|---|
| `POST /auth/register` | **No separate endpoint.** Registration is folded into `POST /auth/verify-otp` (§3.2): first successful OTP verification for a new mobile creates the customer (with `name`) and logs them in. | One verified-identity step creates the account (PRD §5.5 register screen maps to this flow); a separate register call would create unverified pending accounts. PRD functionality preserved, endpoint merged — documented here, not dropped. |
| `POST /auth/login` | `POST /auth/login` **only if password login is enabled** (§3.8); primary login is OTP (`/auth/verify-otp`). Disabled → `404`. | PRD §5.5 prioritises mobile OTP for India launch; email+password is the secondary method. |
| `POST /auth/send-otp` | **`POST /auth/request-otp`** (§3.1) | Same operation (“request” = send from the client's perspective); name chosen to avoid implying the server-side send is client-triggered beyond the request. Mapping documented here. |
| `POST /auth/verify-otp` | `POST /auth/verify-otp` (§3.2) — unchanged path | Also performs first-time registration per row above. |
| `POST /auth/logout` | `POST /auth/logout` (§3.4) — unchanged; plus `POST /auth/logout-all` (§3.5) | Logout-all added for multi-device session management (§2.1). |
| `POST /auth/refresh` | `POST /auth/refresh` (§3.3) — unchanged path, header transport (§3.3) | Rotation per §3.3. |
| `POST /auth/forgot-password` | Conditional/deferred — see reset-password note below and §3.8 | Only meaningful with password login. |

**Reset Password (PRD §5.5 screen) — behaviour when password login is disabled:** OTP-only customers have **no password credential to reset** — identity is the OTP-verified mobile number itself, so “forgot password” recovery is simply requesting a fresh OTP (§3.1–§3.2). When password login is disabled (v1 default, §2.2): `/auth/forgot-password` returns `404`, the Reset Password/Forgot Password screens are **hidden and not reachable in the app**, and there is no `/auth/reset-password` endpoint in v1. Reset-password is therefore **deferred, not deleted**: if password login is ever enabled (§12 decision), `/auth/forgot-password` (generic `200`, §3.8) plus a deferred `POST /auth/reset-password` (single-use, expiring token link — **PROPOSAL**, contract to be specified at that time) must be implemented *before* those screens are exposed.

### 2.2 Staff/administrator authentication — separate

- Odoo backend users (owner, manager, staff) authenticate **only** through Odoo's own login/session mechanisms in the Odoo web backend (PRD §13 roles). They are **not** issued mobile customer tokens, and mobile tokens grant **no** Odoo backend access.
- No administrator credential, shared API key, or generic RPC credential is ever embedded in the mobile app (PRD §10.2, §17.13). The generic Odoo ORM/RPC endpoints (`/json/1/…`, XML-RPC/JSON-RPC object calls) are **not** part of this API and must not be relied on by mobile clients.
- Password login (`POST /auth/login`, `/auth/forgot-password` in PRD §10.2) is retained in the contract **only if** password login is enabled for a deployment (PRD §5.5 makes OTP the priority for India launch); when disabled these endpoints return `404`. **Decision: see Development Plan §12.**

### 2.3 Endpoint authentication matrix (summary; per-endpoint detail in §3–§7)

| Group | Auth required |
|---|---|
| Request/verify OTP, refresh | Public (no access token); refresh requires valid refresh token |
| Login/forgot-password (if enabled) | Public |
| Business/service/staff listing & detail | Public (active, bookable data only) — **PROPOSAL:** keep public to match PRD browse-first UX (§5.6–5.9); approval required |
| Availability lookup/validate | Public for browsing; validation result is indicative only |
| Booking create/list/detail/cancel/reschedule, profile | Customer access token |
| Devices, notifications | Customer access token |
| Payments initiate/status/history/verify | Customer access token (own bookings only) |
| Payment webhook | Provider signature (§7.5); no customer token |

---

## 3. Authentication endpoints

### 3.1 `POST /auth/request-otp` — Request OTP

- **Auth:** Public. **Authorization:** none. **Rate limits:** §2.1 OTP limits apply.
- **Body:** `{ "mobile_number": "+91XXXXXXXXXX" }` (E.164; country handling per business/deployment config — **PROPOSAL**).
- **Example request:**

```json
{ "mobile_number": "+919876543210" }
```

- **Example response (201/200):**

```json
{ "success": true, "message": "OTP sent", "data": { "expires_in_seconds": 300 } }
```

- **Validation:** valid E.164 mobile; business/deployment must have OTP delivery configured → otherwise `422 VALIDATION_ERROR`.
- **Errors:** `400 BAD_REQUEST`, `422 VALIDATION_ERROR`, `429 RATE_LIMITED`.
- **Business rules:** Issuing a new OTP invalidates previous unconsumed OTPs for that number (**PROPOSAL**). No account is created at this step.

### 3.2 `POST /auth/verify-otp` — Verify OTP & login/register

- **Auth:** Public + valid OTP. **Authorization:** creates session for the verified mobile's customer.
- **Body:** `{ "mobile_number": "+919876543210", "otp": "123456", "name": "Rahul Sharma" }` — `name` required only when the customer does not yet exist (registration, PRD §5.5); ignored otherwise.
- **Example response (200):**

```json
{
  "success": true,
  "message": "Login successful",
  "data": {
    "access_token": "<access-token>",
    "refresh_token": "<refresh-token>",
    "token_type": "Bearer",
    "access_expires_in_seconds": 1800,
    "refresh_expires_in_seconds": 2592000,
    "customer": { "id": 42, "name": "Rahul Sharma", "mobile_number": "+919876543210", "email": null }
  }
}
```

- **Validation:** OTP format/expiry/attempts (§2.1); name required for new customers.
- **Errors:** `401 OTP_INVALID`, `401 OTP_EXPIRED`, `401 OTP_ATTEMPTS_EXCEEDED`, `422 VALIDATION_ERROR`, `429 RATE_LIMITED`.
- **Business rules:** Server-side verification only (PRD §5.5); OTP is single-use; tokens stored hashed (§2.1); identity mapped to `res.partner` + secured auth identity, never an unrestricted internal user.

### 3.3 `POST /auth/refresh` — Refresh access token (rotation)

- **Auth:** Refresh token sent **only** as `Authorization: Bearer <refresh_token>` (**chosen transport — supersedes the earlier either/or proposal**). Access token may be expired. A `refresh_token` field in the body is an unknown field → `422 VALIDATION_ERROR` (§1.3), so clients must not send it.
- **Body:** `{}`
- **Example response:** same token block as §3.2; the presented refresh token is revoked and replaced (rotation).
- **Errors:** `401 UNAUTHENTICATED`, `401 TOKEN_EXPIRED` (refresh expired → full re-login via OTP), `403 FORBIDDEN` (revoked/reused token family).
- **Business rules:** Reuse of an already-rotated refresh token revokes the whole session family (**PROPOSAL — approval required**, standard token-theft defence).

### 3.4 `POST /auth/logout` — Logout current session

- **Auth:** Access token. **Body:** `{}`
- **Response:** `{ "success": true, "message": "Logged out", "data": {} }`
- **Business rules:** Revokes the current session's access + refresh tokens server-side (PRD §17.3). Subsequent calls with either token → `401`.

### 3.5 `POST /auth/logout-all` — Logout all sessions/devices

- **Auth:** Access token. **Body:** `{}`
- **Response:** as §3.4.
- **Business rules:** Revokes **all** sessions for this customer on all devices (per-device sessions §2.1).

### 3.6 `GET /customers/me` — Current customer profile

- **Auth:** Access token. **Authorization:** own profile only (derived from token).
- **Example response:**

```json
{
  "success": true,
  "message": "OK",
  "data": { "id": 42, "name": "Rahul Sharma", "mobile_number": "+919876543210", "email": "rahul@example.com" }
}
```

- **Errors:** `401`, `404 NOT_FOUND` (session points to deleted customer — treated as logged out).

### 3.7 `PUT`/`PATCH /customers/me` — Update profile (PRD §10.7)

Chosen semantics (resolves the earlier “PUT accepted identically” ambiguity; consistent with §1.2):

- **`PUT /customers/me` = full replacement** of the updatable profile fields. Body must contain **both** fields every time: `{ "name": "Rahul S.", "email": "rahul@example.com" }`. Omitting `name` → `422`; `email: null` explicitly clears the email. Omitted-field-means-unchanged does **not** apply to `PUT`.
- **`PATCH /customers/me` = partial update.** Body contains only the fields to change: `{ "email": "rahul@example.com" }`; omitted fields are unchanged.
- **Auth:** Access token (both). **Validation:** email format if present/non-null; `mobile_number` is **not** updatable via either verb (identity key; change requires OTP flow — **PROPOSAL**).
- **Errors:** `401`, `422 VALIDATION_ERROR`.
- **Business rules:** Updates the linked `res.partner` only (PRD §11); never creates Odoo internal users. Response: updated profile (§3.6 shape).

### 3.8 Conditional password endpoints (only if password login enabled, §2.2)

- `POST /auth/login` `{ "email", "password" }` → same token block as §3.2. `POST /auth/forgot-password` `{ "email" }` → always `200` generic message (no account enumeration, §8).
- If password login is disabled (default for OTP launch): both return `404 NOT_FOUND`, and there is **no** `/auth/reset-password` endpoint in v1 — the PRD §5.5 Reset Password screen is hidden/deferred (see mapping in §2.1). Enabling password login later requires specifying and implementing forgot→reset (single-use expiring token, **PROPOSAL**) *before* exposing those screens.

---

## 4. Business, service, and staff endpoints

All list endpoints follow §1.7 pagination and §1.8 filtering. Only `active` + booking-enabled records are returned. **Business isolation (PRD §12):** a business's data is only ever returned under that business; no cross-business leakage, and record rules are enforced server-side (hiding a menu is not security, PRD §12).

### 4.1 `GET /businesses` — Business listing

- **Auth:** Public. **Filters:** `search`, `category`. **Sort:** `name` (default), `id`.
- **Response data item:** `{ "id", "name", "logo_url", "cover_image_url", "category", "city", "timezone", "currency" }`.
- **Errors:** `422 VALIDATION_ERROR` (bad filter/sort/page).

### 4.2 `GET /businesses/{business_id}` — Business detail

- **Auth:** Public. **Response:** §4.1 fields plus the customer-facing PRD §4.2 field set: `description`, `phone`, `whatsapp_number`, `email`, `address`, `city`, `state`, `country`, `google_maps_url`, `timezone`, `currency`, `opening_hours`, `closing_hours`, `booking_enabled`, `advance_booking_limit`, `minimum_booking_notice_minutes`, `default_buffer_minutes`, `confirmation_mode`, `booking_instructions`, `cancellation_policy`, `rescheduling_policy`, `terms_and_conditions`, `privacy_policy`.
  - Field notes: `advance_booking_limit` / `minimum_booking_notice_minutes` / `default_buffer_minutes` exposed exactly as configured in Odoo (units per PRD §4.2 config; **PROPOSAL:** minutes for notice/buffer, days for advance limit — confirm at implementation). `confirmation_mode` is the business's appointment-confirmation setting (values as configured in Odoo, e.g. auto/manual — server-defined enum, clients treat unknown values as manual). `terms_and_conditions` / `privacy_policy` are displayable text or URLs as configured by the business. `opening_hours`/`closing_hours` are server-formatted display values.
  - **Not exposed:** internal/sensitive Odoo fields — no internal notes, no record-rule/company internals, no other customers' data, no credentials/tokens (PRD §§4.2, 12, 17).
- **Errors:** `404 NOT_FOUND` (missing/inactive).

### 4.3 `GET /businesses/{business_id}/categories` — Service categories

- **Auth:** Public. **Response data:** `[ { "id", "name", "display_sequence" } ]` ordered by `display_sequence` (PRD §4.4). Images (`image_url`) included when configured.

### 4.4 `GET /businesses/{business_id}/services` and `GET /services`

- **Auth:** Public. **Filters:** `category_id`, `search`, `staff_id` (services assignable to a staff member); `GET /services` additionally requires/allows `business_id` filter.
- **Response data item (PRD §4.3):** `{ "id", "business_id", "name", "code", "category_id", "description", "image_url", "duration_minutes", "price", "currency", "online_booking_enabled" }`.
- **Business rules:** `price`/`duration` always from Odoo (PRD §5.8); temporarily disabled services excluded. **PROPOSAL:** monetary values as decimal strings to avoid float rounding — approval required (PRD examples use plain numbers; pick one before implementation).

### 4.5 `GET /services/{service_id}` — Service detail

- **Auth:** Public. **Response:** §4.4 item plus `buffer_before_minutes`, `buffer_after_minutes`, `slot_interval_minutes`, `advance_payment_type`, `booking_instructions`, `cancellation_policy` (business policy), `location`.
- **Errors:** `404 NOT_FOUND`.

### 4.6 `GET /services/{service_id}/staff` — Eligible staff for a service

- **Auth:** Public. **Response data item (PRD §5.9):** `{ "id", "name", "profile_image_url", "specialization", "experience_years", "booking_enabled" }` — only staff assigned to the service **and** with online booking enabled (PRD §4.5).
- **Business rules:** Availability status is **not** embedded here (it is date-dependent); use §5 endpoints. “Any Available Staff” is represented by omitting `staff_id` in availability/booking calls (PRD §5.9).

---

## 5. Availability and booking endpoints

**Server-truth rule (PRD §4.9, §6, §16.3):** availability returned here is indicative only. Booking creation re-validates on the server in a single transaction; client-calculated availability/duration/price is never trusted.

### 5.1 `GET /availability/dates` — Available dates in range

- **Auth:** Public. **Query:** `business_id` (req), `service_id` (req), `staff_id` (opt), `from`, `to` dates (opt; default window **PROPOSAL:** today → today + booking horizon).
- **Example response:**

```json
{
  "success": true, "message": "OK",
  "data": { "timezone": "Asia/Kolkata", "dates": [ { "date": "2026-12-15", "available": true } ] },
  "meta": {}
}
```

- **Business rules:** Respects business booking horizon, minimum notice, weekly offs, holidays (PRD §4.9). Dates outside horizon are not returned as available.

### 5.2 `GET /availability/slots` — Available slots for a date (PRD §10.5)

- **Auth:** Public. **Query:** `business_id`, `service_id`, `staff_id` (opt), `date` (all required except staff).
- **Example request:** `GET /api/v1/availability/slots?business_id=1&service_id=10&staff_id=5&date=2026-12-15`
- **Envelope mapping (PRD §10.5 → this contract):** the PRD §10.5 example nests a second `"success": true` inside `data`. That inner field is redundant illustration, **not** adopted: the single standard envelope (§1.4) applies to every endpoint including this one, and `data` carries only `timezone`, `date`, `slots`. Clients key off the outer `success` only.
- **Example response (envelope per §1.4):**

```json
{
  "success": true,
  "message": "OK",
  "data": {
    "timezone": "Asia/Kolkata",
    "date": "2026-12-15",
    "slots": [ { "start": "09:00", "end": "09:30", "available": true }, { "start": "09:30", "end": "10:00", "available": true } ]
  }
}
```

- **Business rules:** Slots generated from staff working schedule − breaks − approved leave − existing appointments, honouring service duration, buffer before/after, slot interval, min notice, horizon (PRD §4.9 rules 1–12). Past slots never returned. Slots are **not** held by this call.

### 5.3 `POST /availability/validate` — Validate a selected slot

- **Auth:** Public (result still indicative; final check is at booking). **Body:** `{ "business_id": 1, "service_id": 10, "staff_id": 5, "date": "2026-12-15", "start_time": "09:00" }` (`staff_id` nullable = any available).
- **Example response:** `{ "success": true, "message": "Slot available", "data": { "available": true, "timezone": "Asia/Kolkata" } }`.
- **Chosen semantics (resolves 200-vs-409 ambiguity):** validation is a *query*, so the result is always `200` with the standard envelope — taken/invalid slots return `{ "success": true, "data": { "available": false, "reason": "SLOT_UNAVAILABLE", "timezone": "Asia/Kolkata" } }`, **not** HTTP 409. `reason` uses §1.6 codes for machine handling. HTTP `409 SLOT_UNAVAILABLE` remains reserved for `POST /bookings` (§5.4) and reschedule (§5.9) races.
- **Errors:** `422 VALIDATION_ERROR` only for malformed/invalid input (bad types, unknown fields); eligibility outcomes (past date, outside horizon, unassigned staff, taken slot) are reported as `available:false` + `reason`, not as HTTP errors.

### 5.4 `POST /bookings` — Create booking

- **Auth:** Customer access token. **Idempotency-Key:** required (§1.10).
- **Body (PRD §10.6):**

```json
{
  "business_id": 1,
  "service_id": 10,
  "staff_id": 5,
  "appointment_date": "2026-12-15",
  "start_time": "09:00",
  "customer_notes": "Please confirm before arrival",
  "answers": [ { "question_id": 3, "text_value": "Sensitive skin" } ]
}
```

`staff_id` may be `null` (Any Available Staff — server assigns per PRD §5.9). `answers` carries custom-question responses (PRD §4.7/§11.5–11.6) using typed value fields per question type (**PROPOSAL:** field per type — `text_value`, `selection_value`, `boolean_value` — approval required). **No customer id, price, or duration fields are accepted.**
- **Example response (201):** §1.4 shape with `{ "booking_id", "booking_number", "status", "payment_status", "service_name", "staff_name", "date", "start_time", "end_time", "timezone", "total_amount", "currency" }`. Status is `confirmed` or `pending_confirmation` per business confirmation mode (PRD §4.2), or a pending-payment state when advance payment is required (PRD §6).
- **Validation:** service active + online-booking enabled; staff assigned to service (or any-available assignment exists); date/time not past, within horizon, ≥ minimum notice.
- **Errors:** `401`, `409 SLOT_UNAVAILABLE`/`BOOKING_CONFLICT` (slot taken at re-validation — client must return to slot selection, PRD §6), `422 VALIDATION_ERROR`, `422 PAYMENT_REQUIRED` (only when server requires payment first — see §7 flow note).
- **Backend boundary:** the controller derives the customer from the authenticated principal and delegates to the booking service, which claims/replays the dedicated idempotency request and calls the private atomic reservation method inside the request transaction. Do not trust a client-supplied customer ID. Odoo's HTTP retry boundary must cover the complete operation after serialization failures.
- **Business rules (all mandatory):** single server transaction (PRD §4.9): recalculate availability → lock/check interval → create only if still free → price/duration snapshot from Odoo; cancelled slots released, pending bookings block per configured hold policy with expiry (PRD §4.9 rule 12, §6).

### 5.5 `GET /bookings` — My booking history

- **Auth:** Customer. **Filters:** `status`, `status_group=upcoming|past`, pagination (§1.7). **Sort:** `start_datetime` desc default (**PROPOSAL**).
- **PRD mapping:** PRD §10.7's `GET /customers/me/bookings` maps **to this endpoint** (`GET /bookings`, authenticated as the caller — the server derives the customer from the token, §2.1). `/customers/me/bookings` is **not** implemented as a separate route (it would duplicate this contract); clients must use `GET /bookings`. Documented mapping, not a silent omission.
- **Response data item:** §5.4 response fields plus `business_name`, `service_image_url`, `payment_status`.

### 5.6 `GET /bookings/upcoming` — Upcoming bookings (shortcut)

- **Auth:** Customer. Returns §5.5 items with future start + non-terminal status, nearest first, no pagination (**PROPOSAL:** max 10). Route must be matched before `/bookings/{id}`.

### 5.7 `GET /bookings/{booking_id}` — Booking detail

- **Auth:** Customer (own bookings only — PRD §13.4). **Response:** full booking incl. `cancellation_reason` (if any), `rescheduled_from` reference, custom answers, payment summary — internal notes/history follow PRD §5.14 visibility rules (customer-safe fields only).
- **Errors:** `404 BOOKING_NOT_FOUND` for other customers' bookings (no existence leak).

### 5.8 `POST /bookings/{id}/cancel` — Cancel booking (PRD §7.1)

- **Auth:** Customer (own). **Body:** `{ "reason": "Schedule conflict" }` (reason from PRD §7.1 list or free text).
- **Example response:** booking with `status: "cancelled"`, slot released, and — if a paid advance exists and the cancellation policy allows a refund — `refund_status: "pending"` (refund lifecycle §7.6; completion is asynchronous and visible via payment history §7.3). No refund fields are present when nothing was paid.
- **Errors:** `404 BOOKING_NOT_FOUND`, `422 CANCELLATION_DEADLINE_PASSED`, `422 VALIDATION_ERROR` (already terminal/completed).
- **Business rules:** Server validates cancellation deadline/policy (PRD §7.1 steps 8–12); sends cancellation notification; idempotent-safe (cancelling an already-cancelled own booking returns current state, **PROPOSAL**).
- **STEP 9D-B lifecycle boundary:** customer cancellation is allowed for `pending_confirmation` and `confirmed`; `draft` is internal/admin-only; `checked_in`, `in_progress`, `completed`, `rejected`, `no_show`, and unknown statuses are rejected. A non-empty reason is required. The service updates status/reason, clears a pending hold expiry where present, and records a chatter note in one transaction. Payment status is not changed, and no refund/provider call is performed.

### 5.9 `POST /bookings/{id}/reschedule` — Reschedule booking (PRD §7.2)

- **Auth:** Customer (own). **Body:** `{ "appointment_date": "2026-12-16", "start_time": "10:00", "staff_id": 5 }` (`staff_id` optional; omitted = keep current staff if available else any-available rules).
- **Example response:** updated booking (same record, `rescheduled_from` lineage kept — PRD §11.4), old slot released + new slot reserved atomically.
- **Errors:** `404 BOOKING_NOT_FOUND`, `409 SLOT_UNAVAILABLE`, `422 RESCHEDULE_NOT_ALLOWED`, `422 VALIDATION_ERROR`.
- **Business rules:** Server re-validates new slot incl. staff assignment; never creates a duplicate booking (PRD §7.2). Customers may reschedule only `confirmed` or `pending_confirmation` bookings. `draft` is internal/admin-only; `checked_in`, `in_progress`, `completed`, `cancelled`, `rejected`, `no_show`, and unknown statuses are rejected. The booking service must verify that the booking belongs to the authenticated customer before calling the private atomic reschedule method. Cross-customer access returns `404` under §1.6.
- **Backend boundary:** generic ORM create/write operations cannot create or move blocking bookings or change pending hold expiry. The controller/service uses the atomic reservation or reschedule method within one Odoo transaction; HTTP retry handling must cover the full operation. Future payment/hold lifecycle writes must also use a validated transactional service.

---

## 6. Notifications and device registration

Notification **business logic is platform-independent** (PRD §8.2, clarified Step 2 review): types, templates/content, scheduling/reminders, delivery-status tracking and retries live above the delivery layer. Delivery transports: **APNs (iOS, Mobile Rollout Phase 1)** and **FCM (Android, Mobile Rollout Phase 2, future)**. APNs/FCM payload formats are transport details and must not leak into booking/notification rules. Email + in-app notifications exist independently of push (PRD §8.2).

### 6.1 `POST /devices` — Register device token

- **Auth:** Customer. **Body:**

```json
{ "platform": "ios", "device_token": "<apns-token>", "device_name": "iPhone 15", "app_version": "1.0.0" }
```

`platform` ∈ `ios` (Phase 1) — `android` accepted only when Mobile Rollout Phase 2 ships (**PROPOSAL:** reject unknown platforms with `422` until then).
- **Response (201):** `{ "device_id": 7, "platform": "ios" }`.
- **Business rules:** One token per device record; re-registering the same token for the same customer updates the record (no duplicates). Token stored server-side only for delivery; never logged in plaintext (§8).

### 6.2 `PUT /devices/{device_id}` — Update device token / metadata

- **Auth:** Customer (own device). **Body:** any of `{ "device_token", "device_name", "app_version", "platform" }`.
- **Use when:** APNs token rotates. Response: updated device record. **Errors:** `404 NOT_FOUND` (not own device).

### 6.3 `DELETE /devices/{device_id}` — Remove device token

- **Auth:** Customer (own device). **Response:** `200` with empty `data`. Called on logout (§3.4) and app uninstall paths where possible.
- **Business rules:** Removed tokens receive no further push; in-app/email channels unaffected.

### 6.4 `GET /notifications` — Notification list

- **Auth:** Customer. **Filters:** `unread_only=true|false`, pagination §1.7. **Sort:** newest first.
- **Response data item:** `{ "id", "type", "title", "body", "booking_id", "booking_number", "is_read", "created_at" }` — `type` from PRD §8.1 (booking_created, booking_confirmed, booking_rejected, reminder, rescheduled, cancelled, payment_successful, payment_failed, completed).

### 6.5 `POST /notifications/{id}/read` and `POST /notifications/read-all`

- **Auth:** Customer (own notifications). **Body:** `{}`.
- **Response:** updated item(s) with `is_read: true`. `read-all` returns `{ "updated_count": <n> }`. Idempotent (already-read → success).

---

## 7. Payment endpoints

Rules (PRD §9): payments optional/configurable per service (pay-at-business / full advance / partial advance); amounts/tax/status computed server-side from Odoo; **server-side verification only — a client “success” callback is never trusted**; card data never stored in custom models (never stored at all by this module — provider-hosted handling only, PRD §§9, 17.15); webhooks signature-verified and idempotent under duplicates/delayed/out-of-order delivery. Provider integration is modular: core module defines the payment state machine; the actual provider (Razorpay via optional `knk_appointment_booking_payment` integration module) is a separate add-on (PRD §3.2 pattern). This contract is provider-neutral: field names below use generic `provider`, `provider_payment_id`, `signature` concepts.

### 7.1 `POST /payments/initiate` — Initiate payment for a booking

- **Auth:** Customer (own booking). **Idempotency-Key:** required (§1.10).
- **Body:** `{ "booking_id": 25 }`
- **Example response (201):**

```json
{
  "success": true, "message": "Payment initiated",
  "data": {
    "payment_reference": "PAY00025",
    "provider": "razorpay",
    "amount": "499.00",
    "currency": "INR",
    "provider_order_id": "<provider-order-id>",
    "status": "pending"
  }
}
```

- **Errors:** `404 BOOKING_NOT_FOUND`, `422 VALIDATION_ERROR` (booking not payable / already paid / advance not required), `409 IDEMPOTENCY_CONFLICT`.
- **Business rules:** Amount = server-computed advance (PRD §9); a booking in pending-payment state carries the PRD §6 hold/expiry policy; failed/abandoned payment never marks the booking confirmed.

### 7.2 `GET /payments/{payment_reference}` — Payment status

- **Auth:** Customer (own booking's payment). **Response data:** `{ "payment_reference", "booking_id", "booking_number", "provider", "amount", "currency", "status", "created_at", "updated_at" }`, `status` ∈ PRD §9 set (`unpaid, pending, paid, failed, partially_paid, refunded` mapped server-side).
- **Errors:** `404 NOT_FOUND`. Polling is safe; authoritative transitions arrive via §7.4/§7.5.

### 7.3 `GET /bookings/{booking_id}/payments` — Payment history for a booking

- **Auth:** Customer (own booking). **Response:** paginated §7.2 items, plus refund records (§7.6) with their own `refund_status` (`pending`/`successful`/`failed`) so the customer can see refund progress in payment history. **PROPOSAL — approval required:** whether a refund appears as its own history item linked to the payment, or as a status transition on the payment item; the chosen representation must not change the payment's own `status` history.

### 7.4 `POST /payments/verify` — Submit provider result for server verification

- **Auth:** Customer (own payment). **Body:** `{ "payment_reference": "PAY00025", "provider_payment_id": "<id>", "signature": "<provider-signature>" }`
- **Flow:** Server verifies signature **and** re-queries/confirms with the provider server-side; only then transitions payment (and, if applicable, booking → confirmed). Client-supplied “paid” flags are ignored.
- **Example response:** §7.2 item with final `status`.
- **Errors:** `422 PAYMENT_NOT_VERIFIABLE` (bad signature/provider mismatch — payment stays `pending`/`failed`), `404 NOT_FOUND`.

### 7.5 `POST /payments/webhook/{provider}` — Provider webhook/callback (e.g. `/payments/webhook/razorpay`)

- **Auth:** Provider signature (HMAC, provider scheme) — **no customer token** (§8.5). **Body:** provider payload (passed through to the integration module; not part of the stable customer contract).
- **Response:** `200` on acceptance (even for duplicates); `400` on bad signature (with alert logging, no state change).
- **Business rules:** Verify signature before any processing; deduplicate by provider event/payment id (idempotent under duplicate, delayed, out-of-order delivery — PRD §9/§19); update payment + booking state server-side; emit customer notification (§6 types `payment_successful`/`payment_failed`) through the platform-independent notification layer. Webhook processing must be safe to replay indefinitely.

> **Booking/payment sequencing note (PRD §6):** if advance payment is required, the booking is created in a defined pending-payment state with an expiry/hold policy, payment is initiated (§7.1), and confirmation happens only after §7.4/§7.5 verification. The exact hold duration is **PROPOSAL — approval required** (see Development Plan §12).

### 7.6 Refund lifecycle (server-side; no new public endpoint)

Refunds are initiated **server-side only** — there is intentionally **no** customer `POST /payments/{id}/refund` endpoint (a client-triggered refund call would let any caller request money movement; eligibility is a server policy decision). This is the justified omission: all refund triggers already exist as server events (cancellation §5.8, business-side cancellation in Odoo).

- **Initiation:** when a booking with a successfully paid advance is cancelled (§5.8) and the cancellation policy/business rules make the amount (full/partial per PRD §7.1 step 11, “initiate refund if applicable”) refundable, the server creates a refund record against the original payment and calls the provider's refund API via the integration module. The cancel response exposes `refund_status: "pending"` (§5.8). Amount is always server-computed from the paid transaction — never client-supplied.
- **States:** `pending` (created, submitted to provider) → `successful` (provider confirmed) or `failed` (provider rejected/errored; may be retried server-side per provider rules). The payment's customer-visible `status` (§7.2) becomes `refunded` only on `successful` (partial refunds: **PROPOSAL** — represent as refund record amounts against a still-`paid` payment until fully refunded; approval required).
- **Duplicate prevention:** exactly one active refund per (payment, cancellation) — enforced by a uniqueness constraint/idempotency key derived server-side from `payment_reference + booking_id`; repeated cancel calls, cron retries, and duplicate callbacks can never create a second provider refund.
- **Provider callback handling:** refund webhooks arrive on the existing signed webhook (§7.5), are signature-verified and deduplicated by provider refund/event id, and transition only `pending → successful|failed` (terminal `successful` is never downgraded by a late/out-of-order event). Polling/reconciliation against the provider is a server background task, not a client duty.
- **Customer visibility:** refund state is visible in payment history (§7.3) and booking detail (§5.7 payment summary); a `payment_failed`/refund-specific notification is emitted through the platform-independent notification layer (§6) on terminal failure (**PROPOSAL:** notification type `refund_failed` — approval required; success notification optional).
- **Modularity:** refund logic lives in the core payment state machine (states/dedup/visibility); provider refund API calls live only in the optional integration module (§7 intro), keeping the contract provider-neutral.

---

## 8. Security requirements (implementable checklist)

### 8.1 Authentication & authorization per endpoint

- Every endpoint lists its auth in its section above; implementation must enforce exactly that matrix (default-deny: unlisted = access token required, or `404`).
- Authorization: customers act only on their own bookings/payments/devices/notifications (PRD §13.4); staff/admin auth is Odoo-internal only and never via this API (§2.2).
- Business isolation: business-scoped data is filtered by the record's business; cross-business access returns `404` (PRD §12). Record rules + controller checks both apply — defence in depth.
- **403 vs 404 (consistency rule, §1.6):** another customer's/business's resource → `404` (existence never revealed, incl. all of §5 booking/device/notification/payment endpoints); the caller's **own** resource with a forbidden *action* → `403` where existence is already known to the caller (e.g. reused refresh token §3.3). Own-booking policy denials use their specific `422` codes (§§5.8–5.9), not `403`.

### 8.2 Token handling

- Access/refresh tokens: opaque, random, ≥128-bit entropy (**PROPOSAL**), stored **hashed** server-side, transmitted only over TLS, kept in iOS Keychain on device; never in logs, URLs, or analytics (PRD §17.16). Rotation + reuse-revocation (§3.3); logout revokes (§3.4).
- No tokens/keys embedded in the Flutter app (PRD §17.13); provider secrets server-side only.

### 8.3 OTP brute-force prevention & rate limiting

- OTP: 5-minute expiry, 5 attempts, single-use, resend cooldown, per-mobile and per-IP request caps (§2.1 **PROPOSALS**).
- General API rate limiting (PRD §10.1, §17.5): per-IP and per-customer limits on auth endpoints (strict), booking creation, and payment initiation; `429` + `Retry-After`. Exact thresholds are **PROPOSAL — approval required** (numbers in §2.1 for OTP; business endpoints to be tuned during load testing, Development Plan Stage 7).
- Repeated auth failures trigger exponential backoff/alerting (**PROPOSAL**).

### 8.4 Input validation & sensitive data

- Strict allow-list validation of every field (types, ranges, enums, string lengths); reject unknown fields (§1.3). Money as decimal strings (§4.4 proposal). Image uploads — if added later — validated by type/size (PRD §17.11); no upload endpoints in v1.
- Responses contain only documented fields: no internal notes, no other customers' data, no Odoo internal fields (`__last_update`, access tokens, etc.).
- Audit log important booking/payment operations (PRD §17.12); never log OTPs, tokens, device tokens, or payment credentials (PRD §17.16).

### 8.5 CSRF & webhook security

- The customer API is bearer-token based (no ambient cookie auth for API calls), so classic CSRF does not apply to `/api/v1/` calls; any cookie-session web pages (Odoo backend/portal) keep Odoo's stock CSRF behaviour unchanged. **Do not** add cookie-authenticated mutating API routes.
- Webhooks: signature verification before processing, replay/idempotency (§7.5), constant-time signature compare (**PROPOSAL — best practice**). Providers' callback URLs are server-to-server only.

### 8.6 Transport & platform

- HTTPS mandatory in production (PRD §17.1); `proxy_mode`/TLS termination is a deployment concern (Development Plan Stage 10), not an API change.
- iOS Phase 1 / Android future is a client transport concern only: APNs vs FCM device tokens (§6) — API business logic stays platform-independent (PRD §8.2/§21).

---

## 9. Open items in this specification

All **PROPOSAL — approval required** items are collected for decision in `DEVELOPMENT_PLAN.md` §15 (token lifetimes, OTP limits, pagination defaults, money representation, payment hold duration, password-login enablement, public listing auth, identifier opacity). The 24-hour booking idempotency retention was approved in STEP 9D-C. No proposal here overrides the PRD; where the PRD is silent, the proposal is labelled rather than presented as a requirement.
