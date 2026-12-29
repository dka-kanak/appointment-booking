# API Specification — Appointment & Booking Management System

> **Status:** v1 contract derived from `docs/PRD.md` (authoritative; PRD §10, §8, §9, §11–13, §17–19). Core payment policy (§§4–5) was frozen in WP2-E-5-E3 under PRD §9. Group E product/security decisions D1–D20 are approved in `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md` and reconciled here. **WP2-E-5 Step 2 payment API contract text is frozen in §7 (with booking DTOs in §5.10 and error matrix in §1.6): exact routes, request/response DTOs, stable error-code names, idempotency, failure/ambiguous outcomes and webhook behavior are specified.** Gate 2 (API/contract approval): **APPROVED** per explicit Product Owner engagement record; the frozen contract text is approved. Gate 3 (technical verification with evidence): **PASS** (Product Owner governance acceptance 2026-12-18 of combined M0 + E5 evidence baseline; E5 reconciliation executed 2026-12-18). Gate 4 (implementation authorization): **NOT GRANTED**. Group D historical status remains **EXECUTED READ-ONLY — READY WITH CONDITIONS — NOT PASSED**; provider runtime guarantees remain subject to E7-B authorized test-mode verification (E7-A official-documentation review complete 2026-12-18; E7-B not started).
> Values marked **“PROPOSAL — approval required”** are technical defaults *not* stated in the PRD and must be approved before implementation. Everything else traces to the PRD section noted. Payment contract items explicitly frozen in §7 are no longer proposals; Gate 2 (API/contract approval) for that frozen text is **APPROVED**, while Gate 4 implementation authorization remains **NOT GRANTED**.
> Owner: Odoo 20 custom module `knk_appointment_booking`. Mobile client: Flutter (Android first release; iOS later rollout). Odoo is the single source of truth.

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
  "data": { "booking_id": 25, "booking_number": "APT00025", "status": "confirmed" },
  "meta": { "request_id": "<opaque-request-id>" }
}
```

- `data` carries the endpoint-specific payload (never `success: true`, never a `message` wrapper).
- `meta` always contains `request_id`; list responses additionally include `limit`, `offset`, `total`.
- `request_id` is also echoed in the `X-Request-ID` HTTP response header.
- List responses add `meta.limit`, `meta.offset`, `meta.total` (see §1.7).

### 1.5 Error response format (PRD §10.8)

```json
{
  "error": { "code": "SLOT_UNAVAILABLE", "message": "This time slot is no longer available.", "details": {}, "request_id": "<opaque-request-id>" },
  "meta": { "request_id": "<opaque-request-id>" }
}
```

- `error.code` is a stable machine-readable string; clients key logic off it, never off `error.message`.
- `error.details` (optional): `{ "fields": { "<field>": "<reason>" } }`.
- `error.request_id`, `meta.request_id`, and the `X-Request-ID` HTTP header all carry the same opaque request ID.
- No `success: false` wrapper; no stack traces, SQL, or internal exception details.

### 1.6 HTTP status codes and stable error codes

| HTTP | `error.code` | Meaning |
|---|---|---|
| 400 | `BAD_REQUEST` | Malformed JSON / unparseable request |
| 401 | `UNAUTHENTICATED` | Missing/invalid credentials where required |
| 401 | `TOKEN_EXPIRED` | Access token expired; client must refresh once, then re-login |
| 401 | `OTP_INVALID` / `OTP_EXPIRED` / `OTP_ATTEMPTS_EXCEEDED` | OTP failures (§3) |
| 403 | `FORBIDDEN` | Authenticated caller may not perform this action **and revealing the resource's existence is acceptable** (e.g. caller's own resource in a state that forbids the action, revoked/reused refresh token presented by its holder). Never used for another customer's/business's resource |
| 404 | `NOT_FOUND` | Resource does not exist, **or belongs to another customer/business and its existence must not be revealed** (no existence leak, §8). Used for an unknown or non-owned `payment_reference` in payment endpoints |
| 404 | `BOOKING_NOT_FOUND` | Booking id/number not found for this customer |
| 409 | `SLOT_UNAVAILABLE` | Slot taken/invalid at re-validation (PRD §10.8 example) |
| 409 | `BOOKING_CONFLICT` | Double-booking prevented server-side (PRD §18) |
| 409 | `IDEMPOTENCY_CONFLICT` | Same `Idempotency-Key` reused with a different canonical request payload (§1.10) |
| 409 | `IDEMPOTENCY_IN_PROGRESS` | Same `Idempotency-Key` and same canonical payload while the first request still owns the in-flight operation **and the existing durable operation state cannot safely be returned**; when the durable state can be returned safely, use `200`/`202` per §7.1/§7.4 instead. Client retries with the same key/body after `Retry-After` |
| 409 | `PAYMENT_IN_PROGRESS` | The booking already has an active durable payment intent (including a bound provider order) and the request uses a different idempotency key/attempt; no second provider order is created |
| 409 | `PAYMENT_BINDING_CONFLICT` | Immutable payment binding conflict: provider payment ID is already bound elsewhere, or verified provider data mismatches the bound order/payment, business, account, environment, amount or currency; never rebind or mark paid |
| 409 | `PAYMENT_HOLD_EXPIRED` | Payment initiation attempted for a `pending_payment` booking whose hold has expired; it cannot auto-confirm. Existing verified late outcomes remain accepted for manual reconciliation (§7.4, §7.8) |
| 409 | `RECONCILIATION_REQUIRED` | Requested action is blocked because the payment outcome is `outcome_unknown` or a verified late/cancelled-booking outcome requires manual reconciliation; no automatic new provider order/confirmation |
| 422 | `VALIDATION_ERROR` | Field validation failed or the booking/request is not eligible (for example online payment requested for a non-eligible booking); `error.details` lists fields/reason |
| 422 | `CANCELLATION_DEADLINE_PASSED` | Cancellation blocked by policy (PRD §7.1) |
| 422 | `RESCHEDULE_NOT_ALLOWED` | Reschedule blocked by policy/status (PRD §7.2) |
| 422 | `PAYMENT_REQUIRED` | Paid service has no enabled payment option, or the booking needs payment before confirmation (PRD §9.5) |
| 422 | `PAYMENT_NOT_VERIFIABLE` | Server-side provider verification failed: invalid, inconsistent, incomplete, or unverifiable provider evidence (including missing/tampered signature, internally contradictory or incomplete provider data, or no authoritative verifiable provider outcome); booking/payment is not marked paid or failed on unverifiable evidence. An authoritative provider-confirmed failure is a normal `200` Payment DTO with `payment_status: "failed"` (§7.4) |
| 422 | `PAYMENT_OPTION_NOT_AVAILABLE` | Requested supported payment option is unavailable for the booking or new payment initiation (PRD §9.5, §7.1) |
| 429 | `RATE_LIMITED` | Rate limit exceeded; `Retry-After` header set |
| 503 | `AUTH_NOT_CONFIGURED` | Authentication secret/keyring not configured on the deployment (fail closed; no secret material exposed) |
| 503 | `WEBHOOK_STORAGE_UNAVAILABLE` | Provider-facing webhook only: durable acceptance (receipt/quarantine/conflict storage) or quarantine capacity is unavailable; provider must retry; no partial receipt/state is committed (§7.5) |
| 500 | `INTERNAL_ERROR` | Unexpected server error; never expose stack traces/SQL |

**Payment contract HTTP/status additions (frozen text, API/contract approval pending):**

- HTTP `201 Created` is used by `POST /payments/initiate` only when a durable payment intent is created **and** the provider order is successfully bound (Payment DTO). It is not used for replay.
- HTTP `202 Accepted` is used by payment initiate/verify when the operation returns a durable non-terminal state in the normal `{data, meta}` success envelope, including `intent_persisted`, `dispatch_not_started`, `provider_request_in_progress` and `outcome_unknown`. It is not an error and must not be treated by the client as success or failure.
- HTTP `200 OK` is used for safe idempotent replay/current terminal state for that operation (for example an already-bound provider order or `known_failed_no_order` on initiate replay), safe reads, and verified explicit payment outcomes (including authoritative provider-confirmed failure or late success recorded for reconciliation), with the Payment DTO in `data`.
- `WEBHOOK_STORAGE_UNAVAILABLE` is provider-facing only; it is not part of the customer error envelope contract. All customer errors use §1.5.
- `409` is used for concurrent/idempotency and immutable payment-binding conflicts; `422` remains the stable code class for field/eligibility/verification failures. `409 PAYMENT_BINDING_CONFLICT` covers provider payment-ID collisions and amount/currency/business/account/environment/order mismatch; `409 RECONCILIATION_REQUIRED` covers blocked actions on unresolved/late outcomes; `409 PAYMENT_HOLD_EXPIRED` covers expired-hold initiation.

**Consolidated payment/booking error mapping (frozen approved text — Gate 2 APPROVED):**

| Situation | HTTP / `error.code` or normal response |
|---|---|
| Missing/invalid/expired customer access token | `401 UNAUTHENTICATED` / `TOKEN_EXPIRED` |
| Unknown or another customer's/business's booking or payment | `404 BOOKING_NOT_FOUND` / `NOT_FOUND` (no existence leak) |
| Requested supported option unavailable (including Online Payment disabled/not in Test Mode) | `422 PAYMENT_OPTION_NOT_AVAILABLE` |
| Positive payable booking has no available option | `422 PAYMENT_REQUIRED` |
| Malformed/missing option for a payable booking, or ineligible booking for the action | `422 VALIDATION_ERROR` (`error.details.fields`) |
| Active intent exists with a different idempotency key/attempt (or competing verification in flight) | `409 PAYMENT_IN_PROGRESS` |
| Same key reused with changed canonical body | `409 IDEMPOTENCY_CONFLICT` |
| Same key/same body while first operation is in flight and durable state cannot safely be returned | `409 IDEMPOTENCY_IN_PROGRESS` + `Retry-After`; if existing durable state can be safely returned, normal `200`/`202` Payment DTO per §7.1/§7.4 |
| Client supplies amount/currency/provider/status/account/environment or unknown field | `422 VALIDATION_ERROR`; field rejected, never trusted |
| Verified provider amount/currency/order/business/account/environment mismatch | `409 PAYMENT_BINDING_CONFLICT`; never mark paid/rebind |
| Provider payment ID already bound elsewhere, or second distinct payment ID on a paid/bound intent | `409 PAYMENT_BINDING_CONFLICT`; existing binding immutable |
| Ambiguous provider timeout/lost response/zero lookup/unknown outcome | Normal `202` with Payment DTO `payment_status: "pending"`, `intent_state: "outcome_unknown"`; not an error, not success/failure |
| Action blocked because outcome is unknown or late/cancelled success requires manual reconciliation | `409 RECONCILIATION_REQUIRED`; no new order/auto-confirm/auto-refund |
| Invalid, inconsistent, incomplete or unverifiable provider evidence (missing/tampered signature, contradictory/incomplete provider response, no authoritative verifiable outcome) | `422 PAYMENT_NOT_VERIFIABLE`; never mark paid or failed on unverifiable evidence |
| Provider authoritatively confirms failed payment (valid signature, authoritative provider failure matching immutable binding) | Normal `200` Payment DTO with `payment_status: "failed"`; evidence recorded; booking not confirmed; no auto-refund |
| Online initiation after hold expiry | `409 PAYMENT_HOLD_EXPIRED`; no new order/auto-confirm |
| Verified success after hold expiry or on cancelled booking | Normal `200` Payment DTO `payment_status: "paid"`, `reconciliation_required: true`; booking stays `pending_payment`/`cancelled`; manual reconciliation |
| Cancel own `pending_payment` (active or expired hold) | Allowed (`200` Booking DTO with `status: "cancelled"`); mandatory reason; idempotent repeat returns current state; payment status unchanged/no refund |
| Cancel/reschedule restrictions: reschedule `pending_payment`; cancel non-cancellable status; missing cancellation reason | `422 RESCHEDULE_NOT_ALLOWED`; `422 VALIDATION_ERROR` (or `CANCELLATION_DEADLINE_PASSED` where policy applies); missing reason `422 VALIDATION_ERROR` |
| Webhook valid signature + malformed/unmatched event or unknown transaction | Provider HTTP `200` only after a durable signed quarantine/conflict record is committed; no payment/booking mutation/rebind; if durable storage unavailable/capacity exhausted → provider HTTP `503` |
| Webhook storage/database failure or quarantine capacity exhausted before durable acceptance | Provider HTTP `503` (`WEBHOOK_STORAGE_UNAVAILABLE`) with no customer envelope and no partial state; provider retry behavior UNVERIFIED |
| Webhook invalid signature/unknown or inactive route/account/environment/oversize body | Provider HTTP `400`; bounded telemetry only; no raw-body persistence; no mutation |
| Rate limit exceeded | `429 RATE_LIMITED` + `Retry-After` |
| Auth keyring/deployment secret not configured | `503 AUTH_NOT_CONFIGURED` (fail closed, no secret material) |
| Unexpected server error | `500 INTERNAL_ERROR` (no stack traces/SQL/secrets) |

`MARK_AS_PAID_NOT_ALLOWED` is a frozen internal Odoo action error, not a public HTTP error (§7.7).

**Group E API/contract approval gate:** the DTO fields, envelopes and stable error-code names in §7 are frozen approved contract text — Gate 2 is **APPROVED** per the explicit Product Owner engagement record. This does not by itself satisfy Gate 3 technical verification (Gate 3 **PASS** rests on the 2026-12-18 combined M0 + E5 governance acceptance) and does not authorize Gate 4 implementation (**NOT GRANTED**) (§9).

**Existence-hiding rule (applies everywhere, incl. §§5, 8):** if the caller is authenticated but the target belongs to another customer or another business, return `404` (`NOT_FOUND`/`BOOKING_NOT_FOUND`) — indistinguishable from missing. Return `403` only when the resource is the caller's own (or public) and the *action* is not permitted. Policy blocks on the caller's own booking (cancellation deadline, reschedule rules) use their specific `422` codes (§§5.8–5.9), not `403`. `409 SLOT_UNAVAILABLE` is reserved for booking-create/reschedule races (§§5.4, 5.9); availability *queries* never return `409` (§5.3).

### 1.7 Pagination (list endpoints)

- Query: `?limit=20&offset=0`. Default `limit=20`, maximum `100`; out-of-range values → `422`. **Reject** `page` and `page_size` with `422 VALIDATION_ERROR`.
- Response:

```json
{
  "data": [ ],
  "meta": { "request_id": "<opaque-request-id>", "limit": 20, "offset": 0, "total": 57 }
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

- Header `Idempotency-Key: <client-generated unique string>` is **required** on `POST /bookings`, `POST /payments/initiate` and `POST /payments/verify`, optional elsewhere (booking-create retention: 24 hours, scoped per customer).
- Same key + same canonical request → safe replay or non-mutating in-progress response; no duplicate record or second provider operation. Same key + changed canonical request → `409 IDEMPOTENCY_CONFLICT`. Concurrent identical requests have one operation owner; other callers never start a second operation. For `POST /payments/initiate`: `201` only when a durable intent is created and the provider order is successfully bound; `202` for a durable non-terminal state (including `provider_request_in_progress` and `outcome_unknown`); `200` for replay/current terminal state; `409 IDEMPOTENCY_IN_PROGRESS` only when a competing request cannot safely return the existing operation state.
- An ambiguous provider timeout remains an unknown outcome (`outcome_unknown` under the durable payment intent) and must never trigger an automatic second provider order. API request idempotency, provider-event deduplication and durable payment-operation idempotency are separate layers.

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
(API request layer, provider-event deduplication and durable payment-operation
idempotency) and is not implemented here. The service continues to delegate slot selection
and concurrency control to `_reserve_atomic()` and `_reschedule_atomic()`.
Controllers must resolve the authenticated principal and return only
customer-safe service data.

### 1.11 Identifiers (PRD §10.5/§10.6 examples use integers)

- Businesses, services, staff, notifications are addressed by their Odoo integer `id` in v1, always access-checked server-side (an id is **not** a credential). Bookings are additionally addressed by public `booking_number` (`APT…`); payments by `payment_reference`. **PROPOSAL — approval required:** consider opaque public UUIDs before public launch; do not expose internal sequence/record-rule internals beyond these ids.

---

## 2. Authentication model

### 2.1 Customer authentication (mobile) — OTP + custom tokens

**Authentication architecture — approved.** The Community-compatible core architecture is approved (PRD §5.5, §10.2, §17). The authentication parameters in the table below were proposals and are now **approved product-owner decisions** (product owner §7), except the items still marked **PROPOSAL — approval required**. The signed-generation refresh-token design, the 60-second grace period, and the six-session LRU limit are previously approved and unchanged.

| Parameter | Approved value | Notes |
|---|---|---|
| OTP validity | 300 seconds (5 minutes) | Single-use; invalidated after successful verify |
| OTP wrong attempts | 5; lock on the fifth wrong attempt | Fifth wrong submission locks the challenge; no sixth attempt |
| OTP resend cooldown | 30 seconds per mobile number | Earlier → `429 RATE_LIMITED` |
| OTP requests per mobile | 5 per 10 minutes | Per normalized mobile number |
| OTP requests per IP | 10 per 10 minutes | Per IP address |
| Access token expiry | 30 minutes | Stateless-looking to client; validated against server session/record |
| Refresh token expiry | 30 days, sliding on each rotation | Each refresh rotates; old refresh token revoked immediately (reuse → revoke token family, `401`) |
| Session idle expiry | 30 days | Sliding idle window enforced consistently |
| Session absolute expiry | 90 days | Absolute session lifetime enforced consistently |
| Session/device limit | 6 active sessions per customer | Least recently used revoked beyond limit (previously approved, unchanged) |
| Activity timestamp write throttle | Maximum once per 5 minutes | Idle sliding writes throttled |
| Refresh grace period | 60 seconds | Previously approved, unchanged; grace replay never extends idle or absolute expiry |
| Refresh signing keys | Versioned signing keys | Controlled retirement of old keys; preserves a verification path for previously issued tokens |
| SMS / OTP provider | **PROPOSAL — approval required** | No real provider, credentials, or external calls until separately approved |
| Password login endpoints | Disabled at OTP launch | `/auth/login` and `/auth/forgot-password` return `404` when disabled |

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
| Payments initiate/status/verify | Customer access token (own bookings only) |
| Payment webhook | Provider signature (§7.5); no customer token. Business-aware routing — see §7.5 |
| Mark as Paid (not an API endpoint) | Odoo UI and server transition only; assigned Business Owner/Manager or System Administrator; never Staff or customer-token callers (§7.7) |

---

## 3. Authentication endpoints

### 3.1 `POST /auth/request-otp` — Request OTP

- **Auth:** Public. **Authorization:** none. **Rate limits:** §2.1 OTP limits apply (per-mobile 5/10 min, per-IP 10/10 min).
- **Body:** `{ "mobile_number": "+91XXXXXXXXXX" }` (E.164; country handling per business/deployment config — **PROPOSAL**).
- **Example request:**

```json
{ "mobile_number": "+919876543210" }
```

- **Example response (201/200):**

```json
{ "success": true, "message": "OTP sent", "data": { "expires_in_seconds": 300 } }
```

- **Validation:** valid E.164 mobile; business/deployment must have OTP delivery configured → otherwise `422 VALIDATION_ERROR`. In production OTP delivery is disabled until an SMS provider is separately approved → `503 OTP_DELIVERY_UNAVAILABLE`.
- **Errors:** `400 BAD_REQUEST`, `422 VALIDATION_ERROR`, `429 RATE_LIMITED`, `503 OTP_DELIVERY_UNAVAILABLE`.
- **Business rules:** One pending OTP per normalized mobile + purpose. Issuing a new OTP invalidates previous unused OTPs for the same normalized mobile and purpose (**supersede**). Issuance is serialized at the database level (no unsafe check-then-insert). A resend respects the 30-second cooldown and the mobile/IP thresholds. No account is created at this step. The OTP is never returned in the API response and never written to production logs. A failed SMS delivery must not leave a usable OTP that the customer could use.

### 3.2 `POST /auth/verify-otp` — Verify OTP & login/register

- **Auth:** Public + valid OTP. **Authorization:** creates session for the verified mobile's customer.
- **Body:** `{ "mobile_number": "+919876543210", "otp": "123456", "name": "Rahul Sharma" }` — `name` required only when the customer does not yet exist (registration, PRD §5.5); ignored otherwise.
- **Example response (200):**

```json
{
  "data": {
    "access_token": "<access-token>",
    "refresh_token": "<refresh-token>",
    "token_type": "Bearer",
    "access_expires_in_seconds": 1800,
    "refresh_expires_in_seconds": 2592000,
    "customer": { "id": 42, "name": "Rahul Sharma", "mobile_number": "+919876543210", "email": null }
  },
  "meta": { "request_id": "<opaque-request-id>" }
}
```

- **Validation:** OTP format/expiry/attempts (§2.1); name required for new customers.
- **Errors:** `401 OTP_INVALID`, `401 OTP_EXPIRED`, `401 OTP_ATTEMPTS_EXCEEDED`, `422 VALIDATION_ERROR`, `429 RATE_LIMITED`.
- **Business rules:** Server-side verification only (PRD §5.5); the fifth wrong attempt locks the challenge (no sixth attempt); OTP is single-use; tokens stored hashed (§2.1); identity mapped to `res.partner` + secured auth identity, never an unrestricted internal user.

### 3.3 `POST /auth/refresh` — Refresh access token (rotation)

- **Auth:** Refresh token sent **only** as `Authorization: Bearer <refresh_token>` (**chosen transport — supersedes the earlier either/or proposal**). Access token may be expired. A `refresh_token` field in the body is an unknown field → `422 VALIDATION_ERROR` (§1.3), so clients must not send it.
- **Body:** `{}`
- **Example response:** same token block as §3.2; the presented refresh token is revoked and replaced (rotation).
- **Errors:** `401 UNAUTHENTICATED`, `401 TOKEN_EXPIRED` (refresh expired → full re-login via OTP), `403 FORBIDDEN` (revoked/reused token family).
- **Business rules:** Refresh tokens are opaque signed generation tokens (not random opaque tokens). Only the current generation rotates; the immediately previous generation is replayable for **60 seconds** after it was superseded, and repeated replay returns the same successor token. Grace replay never rotates, never issues a different token, and never extends the session idle or absolute expiry. Reusing `current - 2` or older, or the previous generation after its grace window, revokes the whole session lineage. Signing keys are versioned with controlled retirement of old keys, preserving a verification path for previously issued tokens without weakening revocation.

### 3.4 `POST /auth/logout` — Logout current session

- **Auth:** Access token. **Body:** `{}`
- **Response:** `{ "data": {}, "meta": { "request_id": "<opaque-request-id>" } }`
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
  "data": { "id": 42, "name": "Rahul Sharma", "mobile_number": "+919876543210", "email": "rahul@example.com" },
  "meta": { "request_id": "<opaque-request-id>" }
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

- **Auth:** Public. **Filters:** `search`, `category`, `city`, `latitude` + `longitude` (+ optional `radius_km`). **Sort:** `name` (default), `id`, `distance` (GPS queries only). **All supplied filters combine with AND (shown in §4.1.1).**
- **Response data item:** `{ "id", "name", "logo_url", "cover_image_url", "category", "city", "timezone", "currency" }`. On a GPS nearby query the item additionally contains `distance_km` (number, rounded to 2 decimals, great-circle km from the supplied point). The field is omitted on non-GPS queries.
- **Category filter (`category`):** exact normalized category-name match (`strip().lower()`). Returns businesses having at least one eligible service (active + booking-enabled) in the requested category, where `service.business_id == category.business_id`. Whitespace-only or missing `category` is treated as absent filter. No substring/ilike matching.
- **City filter (`city`):** exact case-insensitive match against the eligible business `city` field (`=ilike` with no wildcard characters). Whitespace-only/missing is treated as absent. Used for manual location selection; it is not a coordinate search.
- **Errors:** `422 VALIDATION_ERROR` (bad filter/sort/page).

#### 4.1.1 Nearby (GPS) query and location semantics (Stage Category-UI-B)

- **Parameters:** `latitude` (-90..90) and `longitude` (-180..180) **must be supplied together**; one without the other → `422`. Both must be finite numbers. `radius_km` is optional with `latitude`/`longitude` (default **25 km**; allowed range **0.1–500 km**). Supplying `radius_km` without coordinates → `422`. Invalid values → `422`.
- **Eligibility:** the base eligibility rules still apply (business `active=true` and `booking_enabled=true`; plus `search`/`category`/`city` when present). In addition, a business is a GPS candidate **only when it has verified coordinates**: `coordinates_verified=true` and a valid `latitude`/`longitude`. Businesses without verified coordinates **never** appear in GPS results. Inactive or non-bookable businesses never appear.
- **Distance:** great-circle distance (haversine, mean Earth radius 6371.0088 km) computed server-side from the supplied point to each candidate's verified coordinates. Results are limited to `distance <= radius_km` (inclusive).
- **Ordering:** when `latitude`+`longitude` are supplied, the default sort is `distance` ascending (nearest first; ties broken by smallest business `id`). `sort=name`/`sort=id` are also allowed. `sort=distance` is rejected (`422`) without coordinates.
- **Pagination:** offset/limit apply **after** filtering and distance ranking; `meta.total` is the count of eligible businesses inside the radius (before the page slice).
- **Coordinate source / maintenance:** coordinates are entered by an authorized business administrator on the `appointment.business` record (`latitude`, `longitude`, `coordinates_verified`). They are **never** inferred from the city name or parsed from `google_maps_url`. A business with `coordinates_verified=false` is excluded from GPS results until an administrator confirms the point.
- **Distance calculation decision:** computed in Python (`services/appointment_geo.py`) over the eligible, verified-coordinate businesses rather than a PostgreSQL/PostGIS query, to avoid an extension dependency in the existing architecture. Eligibility, radius filtering, sorting and pagination remain server-side.
- **Empty state:** when no eligible verified business is inside the radius, HTTP 200 with `data: []`, `meta.total: 0`.

#### 4.1.2 Combined filters (all AND)

`GET /businesses?search=&category=&city=&latitude=&longitude=&radius_km=` applies every supplied filter together: a business must match `search` (name ilike), `category` (eligible service in the normalized category), `city` (exact city), and — when coordinates are given — have verified coordinates within `radius_km`. Example: `search=bridal&category=makeup&latitude=18.52&longitude=73.86&radius_km=25` returns businesses named like "bridal" that have an eligible Makeup service and are within 25 km of (18.52, 73.86).

#### 4.1.3 `GET /locations` — Supported manual locations

- **Auth:** Public. **Filters:** `search` (case-insensitive substring on the normalized city), `limit`, `offset` (§1.7).
- **Response data item:** `{ "key", "name", "business_count" }` — distinct cities derived from eligible businesses (`active=true`, `booking_enabled=true`, non-blank `city`), deduplicated by `trim().lower()`. `name` is the lexicographically smallest original city spelling; `business_count` is the number of eligible businesses in that city. Sorted by `key` ascending. Paginated (`meta.total` = distinct cities).
- **No fabricated locations:** only cities present on eligible business records are returned; there is no hardcoded city list. A city with zero eligible businesses does not exist in the response.
- **Errors:** `422 VALIDATION_ERROR` (bad page/search). Empty → HTTP 200 `[]`.

### 4.2 `GET /businesses/{business_id}` — Business detail

- **Auth:** Public. **Response:** §4.1 fields plus the customer-facing PRD §4.2 field set: `description`, `phone`, `whatsapp_number`, `email`, `address`, `city`, `state`, `country`, `google_maps_url`, `timezone`, `currency`, `opening_hours`, `closing_hours`, `booking_enabled`, `advance_booking_limit`, `minimum_booking_notice_minutes`, `default_buffer_minutes`, `confirmation_mode`, `booking_instructions`, `cancellation_policy`, `rescheduling_policy`, `terms_and_conditions`, `privacy_policy`.
  - Field notes: `advance_booking_limit` / `minimum_booking_notice_minutes` / `default_buffer_minutes` exposed exactly as configured in Odoo (units per PRD §4.2 config; **PROPOSAL:** minutes for notice/buffer, days for advance limit — confirm at implementation). `confirmation_mode` is the business's appointment-confirmation setting (values as configured in Odoo, e.g. auto/manual — server-defined enum, clients treat unknown values as manual). `terms_and_conditions` / `privacy_policy` are displayable text or URLs as configured by the business. `opening_hours`/`closing_hours` are server-formatted display values.
  - **Not exposed:** internal/sensitive Odoo fields — no internal notes, no record-rule/company internals, no other customers' data, no credentials/tokens (PRD §§4.2, 12, 17).
  - **Payment options (PRD §9.5):** the business detail must expose which customer-facing payment options are enabled — `payment_options` (see §4.2.1). Order: Online Payment, Pay at Business.
- **Errors:** `404 NOT_FOUND` (missing/inactive).

#### 4.2.1 Payment option exposure (PRD §9.5)

- The customer-facing payment options for a business/service are exactly two: **Online Payment (Razorpay)** (`online`) and **Pay at Business** (`pay_at_business`). No third option is ever returned.
- Embed `payment_options` in existing business and service **detail** DTOs (§§4.2, 4.5); no separate endpoint. The ordered array contains `{ "code": "online", "label": "Pay online", "available": false }` then `{ "code": "pay_at_business", "label": "Pay at business", "available": true }` (example defaults).
- `available` reflects effective configuration for that business/service, including the Online Payment Test Mode gate. It is informational, not a determination of the final payable amount. Booking creation rechecks authoritatively. No provider credentials, merchant identifiers or secrets are exposed.

**R1 customer-facing scope (PRD §9.11):** R1 exposes **Pay at Business only** to customers (`available: true`). The `online` option remains in the DTO architecture (`code: "online"`) but is `available: false` for R1 customers; no live Razorpay provider calls are made in R1. Live Razorpay/FCM/SMS provider E2E testing is deferred to R2 and requires separate PO authorization.

### 4.3 `GET /businesses/{business_id}/categories` — Service categories

- **Auth:** Public. **Response data:** `[ { "id", "name", "display_sequence" } ]` ordered by `display_sequence` (PRD §4.4). Images (`image_url`) included when configured.

#### 4.3.1 `GET /categories` — Aggregate service categories

- **Auth:** Public. **Filters:** `limit`, `offset`, `sort` (`key`, `name`, `business_count`), `order` (`asc`, `desc`).
- **Response data:** `{ "key", "name", "business_count", "image_url": null }` — distinct active categories across eligible businesses, deduplicated by normalized name (`strip().lower()`). `key` is the normalized name; `name` is the lexicographically smallest original display name (ties broken by smallest category ID); `business_count` is the number of distinct eligible businesses offering the category.
- **Eligibility:** category `active=true`; business `active=true` and `booking_enabled=true`; at least one service with `active=true`, `booking_enabled=true`, `category_id` = this category, and `service.business_id == category.business_id`. Categories with no eligible service are excluded.
- **Pagination:** applied after aggregation/deduplication. `total` counts distinct normalized category keys.
- **Errors:** `422 VALIDATION_ERROR` (bad filter/sort/page). Empty results return HTTP 200 with `[]`.

### 4.4 `GET /businesses/{business_id}/services` and `GET /services`

- **Auth:** Public. **Filters:** `category_id`, `category`, `search`, `staff_id` (services assignable to a staff member); `GET /services` additionally requires/allows `business_id` filter.
- **`business_id` rules:** Required unless a valid non-empty `category` name filter is provided. When `category` is present without `business_id`, returns services across all eligible businesses (active + booking-enabled) in that category.
- **`category` filter:** exact normalized category-name match (`strip().lower()`). Enforces `service.business_id == category.business_id`. Whitespace-only `category` is treated as absent (no category filter).
- **`category_id` filter:** exact ID match; requires `business_id` (business-scoped context). `category_id` without `business_id` → `422 VALIDATION_ERROR`.
- **Conflicting filters:** `category` + `category_id` together → `422 VALIDATION_ERROR`.
- **`category` + `search`:** both filters apply using AND.
- **Response data item (PRD §4.3):** `{ "id", "business_id", "name", "code", "category_id", "description", "image_url", "duration_minutes", "price", "currency", "online_booking_enabled" }`. When `business_id` is absent (cross-business discovery), `business_name` is also included.
- **Business rules:** `price`/`duration` always from Odoo (PRD §5.8); temporarily disabled services excluded. Monetary values are decimal strings with two fraction digits; currency is uppercase ISO 4217 (frozen approved contract text — Gate 2 APPROVED; §7.0).

### 4.5 `GET /services/{service_id}` — Service detail

- **Auth:** Public. **Response:** §4.4 item plus `buffer_before_minutes`, `buffer_after_minutes`, `slot_interval_minutes`, `payment_options` (§4.2.1; no service-level payment requirement flag), `booking_instructions`, `cancellation_policy` (business policy), `location`. The legacy `advance_payment_type` field is removed from the active contract; existing responses that still return it are legacy compatibility only (with the migration plan — PRD §9.9).
- **Errors:** `404 NOT_FOUND`.

### 4.6 `GET /services/{service_id}/staff` — Eligible staff for a service

- **Auth:** Public. **Response data item (PRD §5.9):** `{ "id", "name", "profile_image_url", "specialization", "experience_years", "booking_enabled" }` — only staff assigned to the service **and** with online booking enabled (PRD §4.5).
- **Business rules:** Availability status is **not** embedded here (it is date-dependent); use §5 endpoints. “Any Available Staff” is represented by omitting `staff_id` in availability/booking calls (PRD §5.9).

### 4.7 `GET /services/{service_id}/questions` — Custom booking questions for a service

- **Auth:** Public (read-only; no public ORM ACLs granted).
- **Response data item (PRD §5.11, §11.5):** `{ "id", "name", "question_type", "is_required", "selection_options", "sequence" }` wrapped in the standard `{ "data": [...], "meta": { "request_id", "limit", "offset", "total" } }` envelope.
  - `question_type`: `text`, `multiline_text`, `dropdown`, or `yesno`.
  - `selection_options`: array of trimmed non-empty strings for `dropdown` questions; `[]` for all other question types.
- **Ordering:** `sequence` ascending, then `name`, then `id`.
- **Filtering & isolation:** Only active questions belonging to the service's own business and company are returned; inactive questions are excluded.
- **Errors:** `404 NOT_FOUND` for invalid, missing, inactive, or non-bookable services, and for services whose business is inactive or booking-disabled (no private business/service details exposed); `422 VALIDATION_ERROR` for unsupported query parameters.
- **Booking integration:** Submit customer answers via `POST /api/v1/bookings` (§5.4) using the canonical typed list form, one entry per answered question:

```json
{
  "answers": [
    { "question_id": 12, "value": "My answer" },
    { "question_id": 13, "value": true },
    { "question_id": 14, "value": "Option A" }
  ]
}
```

The `value` type is determined by the question's `question_type`; there are no per-type field names (no `text_value`, `selection_value`, or `boolean_value`):

| `question_type` | Required `value` |
|---|---|
| `text` | JSON string |
| `multiline_text` | JSON string (newlines allowed) |
| `dropdown` | JSON string equal to one of the question's `selection_options` (exact, trimmed option match) |
| `yesno` | JSON boolean (`true` or `false`) |

- **Validation rules:** Values are never silently coerced — a string is not accepted for a `yesno` question and a boolean is not accepted for a text/dropdown question; a dropdown value that is not one of the question's `selection_options` is rejected. Every question with `is_required: true` must be answered. Each question may be answered at most once: if the submitted `answers` array contains the same `question_id` more than once, the entire request is rejected with `422 VALIDATION_ERROR` (standard §1.5 error envelope) and no booking or answer is persisted — a duplicate is never silently accepted, collapsed, or resolved by taking the first or last value. The same `422 VALIDATION_ERROR` is returned when any answer value fails the type/option rules or a required answer is missing; in every case no booking is created.
- **Question deactivated after fetch:** If the customer fetched active questions from this endpoint and a question is deactivated before the booking is submitted, the stale question is no longer part of the service's current active question set, so `POST /bookings` rejects the stale answer with `422 VALIDATION_ERROR` (standard §1.5 error envelope) and no booking is created; a stale answer is never silently accepted. Clients must refetch this endpoint to obtain the current active question list and let the customer resubmit updated answers.

---

### 4.8 `GET /api/v1/images/{kind}/{record_id}` — Customer-authenticated image delivery

- **Auth:** Customer Bearer token (Authorization header). Session is validated on every request via `require_access_token` (§1.6). Missing, invalid, expired or revoked tokens return `401 UNAUTHENTICATED`. No token is ever placed in the URL or query parameters.
- **Path parameters:** `kind` is a fixed server-side allowlist — never a client-supplied model or field name. `record_id` is an integer record identifier.
- **Supported kinds:**

  | Kind | Model / field | Max width |
  |---|---|---|
  | `business-logo` | `appointment.business` / `logo` | 256px |
  | `business-cover` | `appointment.business` / `cover_image` | 1024px |
  | `service` | `appointment.service` / `image` | 800px |
  | `category` | `appointment.service.category` / `image` | 256px |
  | `staff` | `appointment.staff` / `profile_image` | 256px |

- **Authorization / visibility rules:**
  - `business-logo` / `business-cover`: business must be `active` and `booking_enabled`.
  - `service`: service must be `active` and `booking_enabled`, under a visible business.
  - `category`: category must be `active`, under a visible business.
  - `staff`: staff must be `active` and `booking_enabled`, under a visible business (active + booking-enabled).
  - Only active, enabled and customer-visible staff may have profile images served. Inactive, hidden or unassigned staff records return `404 NOT_FOUND`.
  - No public Odoo ACLs or record rules are widened. `sudo()` is used only after customer authentication and authorization.
  - No arbitrary model or field access: unknown kinds return `404 NOT_FOUND` before authentication.

- **Responses:**
  - `200`: Image bytes with the correct MIME type (via Odoo `ir.binary` image stream). Bounded resize variant applied per kind. `Cache-Control: private, max-age=300` — never public or immutable.
  - `401 UNAUTHENTICATED`: Missing, invalid, expired or revoked Bearer token.
  - `404 NOT_FOUND`: Unknown kind, missing/invisible record, or empty/missing image field. Controlled JSON error — never Odoo's generic `/web/image` placeholder.
  - `500 INTERNAL_ERROR`: Unexpected server error (no internals leaked).

- **Caching:** Responses carry `Cache-Control: private, max-age=300`. Bytes are never shared-cacheable. Revocation takes effect on the next request. Already-cached bytes in the Flutter client cannot be remotely revoked immediately; the client clears its image cache on logout and definitive session invalidation.

- **Security restrictions:** No tokens in URLs. No public ACL or record-rule changes. No exposure of arbitrary or private staff records. Staff image access follows the same customer-visible visibility rules as the public staff read endpoints (§4.6).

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
- **Envelope mapping (PRD §10.5 → this contract):** the PRD §10.5 example nests a second `"success": true` inside `data`. That inner field is redundant illustration, **not** adopted: the single standard envelope (§1.4) applies to every endpoint including this one, and `data` carries only `timezone`, `date`, `slots`. Clients key off the outer `data` presence only.
- **Example response:**

```json
{
  "data": {
    "timezone": "Asia/Kolkata",
    "date": "2026-12-15",
    "slots": [ { "start": "09:00", "end": "09:30", "available": true }, { "start": "09:30", "end": "10:00", "available": true } ]
  },
  "meta": { "request_id": "<opaque-request-id>" }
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
  "payment_option": "online",
  "customer_notes": "Please confirm before arrival",
  "answers": [
    { "question_id": 12, "value": "Sensitive skin" },
    { "question_id": 13, "value": true },
    { "question_id": 14, "value": "Option A" }
  ]
}
```

`payment_option` is **required** when the server-calculated final payable amount is positive; the exact enum is `online` (Razorpay, 100% of the payable amount) or `pay_at_business`. For zero payable, omit the field or send `null`; the server stores `NULL` and returns `null`, keeps `payment_status: "unpaid"`, and creates no transaction or payment hold. Zero payable is not a third option (PRD §9.5). `staff_id` may be `null` (Any Available Staff — server assigns per PRD §5.9). `answers` carries custom-question responses (PRD §4.7/§11.5–11.6) using the canonical `{ "question_id", "value" }` list form defined in §4.7 — the `value` type is determined by the question type (`string` for text/multiline_text/dropdown, boolean for yesno), and there are no per-type field names. `answers` is optional: omitting the field is equivalent to sending an empty array (`"answers": []`). Explicit `null`, the object/dictionary form, or any other non-array value is invalid and returns `422 VALIDATION_ERROR`. Services with no questions, or with only optional questions, may be booked without answers; missing answers for any required active question return `422 VALIDATION_ERROR` with no booking created. **No customer ID, price, payable amount, payment requirement, duration or payment-status fields are accepted.**
- **Example response (201; idempotent replay 200):** §1.4 shape with the Booking DTO (§5.10). For `pay_at_business` and zero-payable bookings, `status` is `confirmed` or `pending_confirmation` per business confirmation mode, with `payment_status: "unpaid"`, `hold_active: false`, `hold_expires_at: null`, `payment_reference: null`, and no transaction. For `online` (Group E), `status` is `pending_payment` with a hold expiry (default 10 minutes, configurable in Odoo Settings); `hold_active` is true only while `hold_expires_at` is in the future, and the status remains `pending_payment` after expiry. Booking `status` and `payment_status` are distinct; verified payment truth passes through the dedicated business-aware transition (§7).
- **Validation:** service active + online-booking enabled; staff assigned to service (or any-available assignment exists); date/time not past, within horizon, ≥ minimum notice; `payment_option` allowed for this business/service; `answers` follow the per-type value rules, required-question, duplicate-answer, and inactive-after-fetch rejection in §4.7 (all `422 VALIDATION_ERROR`).
- **Errors:** `401`, `409 SLOT_UNAVAILABLE`/`BOOKING_CONFLICT` (slot taken at re-validation — client must return to slot selection, PRD §6), `422 VALIDATION_ERROR` (e.g. missing option on a payable booking with an available option, or malformed/unknown option), `422 PAYMENT_REQUIRED` (positive payable amount but no available option), `422 PAYMENT_OPTION_NOT_AVAILABLE` (requested supported option unavailable but another is available).
- **Backend boundary:** the controller derives the customer from the authenticated principal and delegates to the booking service, which claims/replays the dedicated idempotency request and calls the private atomic reservation method inside the request transaction. Do not trust a client-supplied customer ID. Odoo's HTTP retry boundary must cover the complete operation after serialization failures.
- **Business rules (all mandatory):** single server transaction (PRD §4.9): recalculate availability → lock/check interval → create only if still free → price/duration snapshot from Odoo; cancelled slots are released; `pending_payment` holds stop blocking at expiry without changing status (PRD §9.6).

### 5.5 `GET /bookings` — My booking history

- **Auth:** Customer. **Filters:** `status`, `status_group=upcoming|past`, pagination (§1.7). **Sort:** `start_datetime` desc default (**PROPOSAL**).
- **PRD mapping:** PRD §10.7's `GET /customers/me/bookings` maps **to this endpoint** (`GET /bookings`, authenticated as the caller — the server derives the customer from the token, §2.1). `/customers/me/bookings` is **not** implemented as a separate route (it would duplicate this contract); clients must use `GET /bookings`. Documented mapping, not a silent omission.
- **Response data item:** Booking DTO (§5.10) plus list-only `service_image_url`. History/detail may return `status: "pending_payment"` after expiry; status alone does not prove the hold is active. Clients must use `hold_active` and `hold_expires_at`; `hold_active` is derived from the expiry time, not from status. Historical `payment_option: null` can also mean unknown (PRD §9.9).

### 5.6 Upcoming bookings — no separate shortcut route (canonical: `GET /bookings?status_group=upcoming`)

- **REJECTED/SUPERSEDED PROPOSAL:** an earlier draft proposed a separate `GET /bookings/upcoming` shortcut (nearest first, no pagination, max 10). That shortcut is **not** part of the approved contract, is **not implemented**, and must not be called; no redirect was introduced. The canonical approved route is **`GET /api/v1/bookings?status_group=upcoming`** (§5.5 filter `status_group=upcoming|past`, with the §1.7 pagination/sort rules). Clients obtain upcoming bookings only through that query-parameter route.

### 5.7 `GET /bookings/{booking_id}` — Booking detail

- **Auth:** Customer (own bookings only — PRD §13.4). **Response:** Booking DTO (§5.10) plus detail-only customer-safe fields: `cancellation_reason` (if any), `rescheduled_from_id` reference, custom answers, and the payment summary fields (`payment_option`, `payment_status`, `payment_reference`, `reconciliation_required`). `payment_reference` is the stable reference to the applicable payment intent and is never silently overwritten or rebound after cancellation, late payment or reconciliation; historical intent/payment bindings remain preserved server-side (no payment-history endpoint is introduced). Internal notes/history follow PRD §5.14 visibility rules; never expose internal transaction IDs, provider secrets or reconciliation evidence.
- **Errors:** `404 BOOKING_NOT_FOUND` for other customers' bookings (no existence leak).

### 5.8 `POST /bookings/{id}/cancel` — Cancel booking (PRD §7.1)

- **Auth:** Customer (own). **Body:** `{ "reason": "Schedule conflict" }` (reason from PRD §7.1 list or free text).
- **Example response:** booking with `status: "cancelled"`, slot released. No refund fields are present: the MVP has no automatic refunds (PRD §9.9). A recorded `payment_status` remains unchanged by cancellation.
- **Errors:** `404 BOOKING_NOT_FOUND`, `422 CANCELLATION_DEADLINE_PASSED`, `422 VALIDATION_ERROR` (already terminal/completed).
- **Business rules:** Server validates cancellation deadline/policy (PRD §7.1 steps 8–12); sends cancellation notification; repeated cancellation is idempotent (cancelling an already-cancelled own booking returns current state without another write).
- **Approved lifecycle boundary:** customer cancellation is allowed for `pending_payment` (whether the hold is active or expired), `pending_confirmation` and `confirmed`; `draft` is internal/admin-only; `checked_in`, `in_progress`, `completed`, `rejected`, `no_show`, and unknown statuses are rejected. A non-empty reason is mandatory. The service updates status/reason, clears the pending hold expiry where present, and records a chatter note in one transaction. Payment status is not automatically changed; no refund/provider call is performed. A later verified payment on a cancelled booking leaves it cancelled, preserves payment truth/evidence against the original booking, and routes to manual reconciliation (§7.5, §7.8, PRD §9.6).

### 5.9 `POST /bookings/{id}/reschedule` — Reschedule booking (PRD §7.2)

- **Auth:** Customer (own). **Body:** `{ "appointment_date": "2026-12-16", "start_time": "10:00", "staff_id": 5 }` (`staff_id` optional; omitted = keep current staff if available else any-available rules).
- **Example response:** updated booking (same record, `rescheduled_from` lineage kept — PRD §11.4), old slot released + new slot reserved atomically.
- **Errors:** `404 BOOKING_NOT_FOUND`, `409 SLOT_UNAVAILABLE`, `422 RESCHEDULE_NOT_ALLOWED`, `422 VALIDATION_ERROR`.
- **Business rules:** Server re-validates new slot incl. staff assignment; never creates a duplicate booking (PRD §7.2). Customers may reschedule only `confirmed` or `pending_confirmation` bookings. `draft` is internal/admin-only; `pending_payment` rescheduling is prohibited in the MVP; `checked_in`, `in_progress`, `completed`, `cancelled`, `rejected`, `no_show`, and unknown statuses are rejected. The booking service must verify that the booking belongs to the authenticated customer before calling the private atomic reschedule method. Cross-customer access returns `404` under §1.6. Pending-payment customers may cancel and rebook under §5.8; no hold or transaction-binding reschedule path exists.
- **Backend boundary:** generic ORM create/write operations cannot create or move blocking bookings or change pending hold expiry. The controller/service uses the atomic reservation or reschedule method within one Odoo transaction; HTTP retry handling must cover the full operation. Future payment/hold lifecycle writes must also use a validated transactional service.

### 5.10 Booking DTO (frozen approved contract text — Gate 2 APPROVED)

The booking create response, `GET /bookings` items, `GET /bookings/{booking_id}` detail, and cancel/reschedule responses use this booking DTO under the standard `{data, meta}` envelope (§1.4). The mobile client reads server state only.

```json
{
  "booking_id": 25,
  "booking_number": "APT00025",
  "business_id": 1,
  "business_name": "Glow Salon",
  "service_id": 10,
  "service_name": "Haircut",
  "staff_id": 5,
  "staff_name": "Riya",
  "status": "pending_payment",
  "payment_option": "online",
  "payment_status": "unpaid",
  "payment_reference": null,
  "reconciliation_required": false,
  "total_amount": "499.00",
  "currency": "INR",
  "date": "2026-12-15",
  "start_time": "09:00",
  "end_time": "09:30",
  "timezone": "Asia/Kolkata",
  "start_datetime_utc": "2026-12-15T03:30:00Z",
  "end_datetime_utc": "2026-12-15T04:00:00Z",
  "hold_active": true,
  "hold_expires_at": "2026-12-15T03:40:00Z",
  "cancellation_eligible": true,
  "reschedule_eligible": false,
  "cancellation_reason": null,
  "rescheduled_from_id": null,
  "created_at": "2026-12-15T03:29:50Z",
  "updated_at": "2026-12-15T03:29:50Z"
}
```

| Field | Contract |
|---|---|
| `booking_id`, `booking_number` | Public booking identifiers owned by the authenticated customer. |
| `status` | Booking lifecycle status, including `pending_payment`; remains `pending_payment` after hold expiry. Unknown/new server statuses must be treated by clients as non-actionable until refreshed; historical data follows PRD §9.9. |
| `payment_option` | `online`, `pay_at_business`, or `null` (zero payable or unknown historical record). Never a third option. Immutable snapshot after creation. |
| `payment_status` | Active MVP values `unpaid`, `pending`, `paid`, `failed`; legacy `partially_paid`/`refunded` may appear on historical records only and are never produced by new flows. Independent of `status`. |
| `payment_reference` | Stable customer-facing reference to the applicable online payment intent, or `null` when no online intent exists (Pay at Business, zero payable, or before initiation). Assigned once per intent at durable persistence and used with `GET /payments/{payment_reference}` (§7.2) and `POST /payments/verify` (§7.4). Never silently overwritten or rebound after cancellation, late payment, or reconciliation; existing intent/payment bindings are preserved server-side. Only a legitimately new intent created after an authoritative terminal `known_failed_no_order` with no active intent may become the applicable reference (an explicit new intent, not an overwrite/rebind of the prior binding). No payment-history endpoint or extra customer workflow is introduced. Not an internal transaction ID. |
| `reconciliation_required` | Boolean only: `true` when the applicable payment intent's current outcome requires manual reconciliation (for example late success after hold expiry, late success on a cancelled booking, a binding conflict, or an unresolved exception). Same field name and meaning as the Payment DTO (§7.3). No evidence, reason internals or provider payloads are exposed. |
| `total_amount`, `currency` | Server-computed payable amount as a decimal string with two fraction digits (for example `"499.00"`), and ISO 4217 currency code (for example `"INR"`). Client never computes or overrides these. |
| `date`, `start_time`, `end_time`, `timezone` | Local booking date (`YYYY-MM-DD`) and times (`HH:MM`, 24-hour) in the business IANA timezone. |
| `start_datetime_utc`, `end_datetime_utc` | Same booking interval as ISO 8601 UTC timestamps with `Z` suffix. |
| `hold_active`, `hold_expires_at` | Server-derived hold state. `hold_active` is `true` only when `status == "pending_payment"` and `hold_expires_at` is in the future according to server time; otherwise `false`. `hold_expires_at` is a UTC timestamp or `null` when no hold exists (Pay at Business, zero payable, or after cancellation clears it). |
| `cancellation_eligible`, `reschedule_eligible` | Server-computed booleans for the authenticated customer under current status/policy. UI gates only; the server revalidates cancel/reschedule. `reschedule_eligible` is always `false` for `pending_payment`. |
| `cancellation_reason`, `rescheduled_from_id` | Existing customer-safe booking fields; `null` when not applicable. |
| `created_at`, `updated_at` | ISO 8601 UTC timestamps with `Z` suffix. |

- List items use the same DTO (plus existing list-only `business_name`/`service_image_url` where applicable); detail additionally carries custom answers and other customer-safe detail fields already defined in §§5.5–5.7.
- **Never exposed in any booking DTO:** provider key secret or any merchant credential, webhook route token, internal reconciliation evidence/notes, raw provider payloads, internal `payment.transaction`/intent primary keys, internal Odoo fields, or another customer's data.
- **Payment reference lifecycle:** each payment intent has one stable `payment_reference` for its lifetime; it is never reused for another intent or provider binding. Cancellation, late payment success, binding conflict, or reconciliation never overwrites/rebinds the existing intent reference or provider binding; historical intent/payment bindings remain preserved in backend records. No customer payment-history endpoint or additional workflow is defined.
- **Derived fields are not authority for mutation:** clients use `cancellation_eligible`/`reschedule_eligible`/`hold_active` to render UI only; every action re-checks authorization, status, policy and hold expiry server-side.

---

## 6. Notifications and device registration

Notification **business logic is platform-independent** (PRD §8.2, clarified Step 2 review): types, templates/content, scheduling/reminders, delivery-status tracking and retries live above the delivery layer. Delivery transports: **FCM (Android, Mobile Rollout Phase 1)** and **APNs (iOS, later rollout, future)**. APNs/FCM payload formats are transport details and must not leak into booking/notification rules. Email + in-app notifications exist independently of push (PRD §8.2).

### 6.1 `POST /devices` — Register device token

- **Auth:** Customer. **Body:**

```json
{ "platform": "android", "device_token": "<fcm-token>", "device_name": "Android Phone", "app_version": "1.0.0" }
```

`platform` ∈ `android` (Mobile Rollout Phase 1) — `ios` accepted only when the later iOS rollout ships (**PROPOSAL:** reject unknown platforms with `422` until then).
- **Response (201):** `{ "data": { "device_id": 7, "platform": "android" }, "meta": { "request_id": "<opaque-request-id>" } }`.
- **Errors:** `401 INVALID_ACCESS_TOKEN`, `409 DEVICE_TOKEN_CONFLICT` (token already registered to another customer; ownership is never transferred), `422 VALIDATION_ERROR`, `500 INTERNAL_ERROR` (encryption not configured — fail closed, §6.6).
- **Business rules:** One token per device record; re-registering the same token for the same customer updates the record (no duplicates). Token stored server-side only for delivery; never logged in plaintext (§8).

### 6.2 `PUT /devices/{device_id}` — Update device token / metadata

- **Auth:** Customer (own device). **Body:** any of `{ "device_token", "device_name", "app_version", "platform" }`.
- **Use when:** push token rotates. Response: updated device record. **Errors:** `404 NOT_FOUND` (not own device).

### 6.3 `DELETE /devices/{device_id}` — Remove device token

- **Auth:** Customer (own device). **Response:** `200` with empty `data`. Called on logout (§3.4) and app uninstall paths where possible.
- **Business rules:** Removed tokens receive no further push; in-app/email channels unaffected.

### 6.4 `GET /notifications` — Notification list

- **Auth:** Customer. **Filters:** `unread_only=true|false`, pagination §1.7. **Sort:** newest first.
- **Response data item:** `{ "id", "type", "title", "body", "booking_id", "booking_number", "is_read", "created_at" }` — `type` from PRD §8.1 (booking_created, booking_confirmed, booking_rejected, reminder, rescheduled, cancelled, payment_successful, payment_failed, completed).

### 6.5 `POST /notifications/{id}/read` and `POST /notifications/read-all`

- **Auth:** Customer (own notifications). **Body:** `{}`.
- **Response:** updated item(s) with `is_read: true` inside `{ "data": {...}, "meta": { "request_id": ... } }`. `read-all` returns `{ "data": { "updated_count": <n> }, "meta": { "request_id": "<opaque-request-id>" } }`. Idempotent (already-read → success).

### 6.6 Device token security architecture

**Device token storage — never plaintext.** A device push token is never stored in plaintext. Two forms are persisted:

1. **`device_token_hash`** — SHA-256 digest of the normalized raw token, indexed for lookup and uniqueness. One hash is globally unique: one physical device cannot be registered by two customers.
2. **`encrypted_device_token`** — AES-GCM encrypted raw token for future APNs/FCM delivery. The encryption key comes exclusively from the environment variable `KNK_ABOOK_DEVICE_TOKEN_SECRET` (never `ir.config_parameter`, never hardcoded, never the OTP/refresh signing secret). Storage format: `key_version:nonce_b64:ciphertext_tag_b64`.

**API exposure.** API responses never return the raw token, token hash, ciphertext, nonce, or key-version metadata. Device DTOs expose only `id`, `platform`, `device_name`, `app_version`, `active`, `registered_at`, `last_used_at`.

**Key version.** Each encrypted record stores its encryption key version. Unsupported versions fail closed; future key rotation introduces a new version without making existing records undecryptable.

**Fail closed.** If `KNK_ABOOK_DEVICE_TOKEN_SECRET` is missing or invalid, device registration fails closed with `500 INTERNAL_ERROR`.

**Key separation.** The device-token encryption key is distinct from the signing-key secret (`KNK_ABOOK_AUTH_SECRET`) used for refresh tokens and OTP.

### 6.7 Notification architecture

**Three models, three concerns.**

1. **`appointment.notification`** — durable, customer-visible in-app record. Fields: customer, optional booking, optional business, notification type, title, body, read/unread state, scheduled datetime, event key (deduplication), created at. Never stores provider credentials or raw push tokens.
2. **`appointment.notification.delivery`** — per-channel delivery attempt record. Tracks channel (in-app/push/email), provider, delivery state (pending/sent/failed/delivered), attempt count, retry timing, sanitized provider error. A notification may have multiple delivery records.
3. **`appointment.device`** — registered customer device with encrypted push token (see §6.6).

**Transactional outbox.** Notification and pending delivery records are created within the same Odoo transaction as the triggering booking event (create/cancel/reschedule). If the booking transaction rolls back, notifications also roll back. External delivery processing happens after commit through bounded cron workers; push failure never rolls back a successful booking and never deletes or invalidates the in-app notification.

**Deduplication.** Notifications are deduplicated by `event_key` (stable per logical business event, e.g. `booking_created|<booking_id>`). Duplicate processing is idempotent — one in-app row per event key. Database-level uniqueness prevents races.

**Delivery state machine.** `pending → sent|failed|delivered`. Terminal states never downgrade. Attempt count increments once per attempt; maximum attempts enforced. Transient failures retry with bounded exponential backoff; permanent failures are temporary. Concurrent workers claim deliveries via `FOR UPDATE NOWAIT` row locks — no duplicate concurrent sends.

**Reminder cron.** Runs on a bounded interval; creates reminder notifications (24h/2h/30min before appointment) for confirmed/pending bookings only. Cancelled, rejected, no-show, and other terminal bookings are excluded. Deduplicated by event key. Never modifies booking lifecycle state.

**FCM / APNs boundary.** Phase 1 = Android (FCM). iOS/APNs = later rollout (future, when the iOS phase is approved). The notification business logic is platform-independent; FCM/APNs are transport details handled by a thin adapter layer behind the delivery service. No live provider calls in this stage; push credentials come from environment configuration only when a future approved integration stage begins.

---

## 7. Payment endpoints

> **Status: CONTRACT TEXT FROZEN AND APPROVED — GATE 2 (API/CONTRACT APPROVAL) APPROVED per explicit Product Owner engagement record.** PRD §9 governs. Product/security decisions D1–D20 are recorded in `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md`. This section specifies exact routes, request/response DTOs, stable error codes, idempotency, failure/ambiguous outcomes, webhook acknowledgement and mobile-client behavior. This approval does **not** grant Gate 4 implementation authorization (**NOT GRANTED**); Gate 3 is **PASS** following 2026-12-18 combined M0 + E5 governance acceptance (E5 reconciliation executed 2026-12-18). Existing API envelope, ownership and error conventions apply. Provider runtime behavior not established by independent runtime evidence remains **UNVERIFIED** and is E7-B (post-Gate-4 test-mode verification, not started) (§9, PRD §9.7).

### 7.0 Endpoint inventory (frozen)

All customer payment endpoints are under `/api/v1/` and use the normal `{data, meta}` success envelope (§1.4) and `{error, meta}` error envelope (§1.5). The webhook route is provider-facing, outside `/api/v1/`, and never accepts customer authentication.

| Method | Route | Auth | Ownership / resolution | Purpose |
|---|---|---|---|---|
| `POST` | `/api/v1/bookings` | Customer access token | Server resolves customer from token; booking creation records `payment_option` | Create booking with `online`, `pay_at_business`, or null option for zero payable (§5.4). Existing route; contract updated. |
| `POST` | `/api/v1/payments/initiate` | Customer access token | Own booking only (`booking_id`); server resolves all payment context | Persist/continue the single active durable payment intent and obtain a provider order for a `pending_payment` online booking (§7.1). |
| `GET` | `/api/v1/payments/{payment_reference}` | Customer access token | Own booking's payment only | Authoritative read of one payment intent's current state for recovery/polling after timeout, app closure or return from checkout (§7.2). |
| `POST` | `/api/v1/payments/verify` | Customer access token | Own payment only (`payment_reference`) | Submit provider checkout identifiers/signature for server verification; never trusts client success (§7.4). |
| `POST` | `/api/v1/bookings/{id}/cancel` | Customer access token | Own booking only | Cancel booking, including `pending_payment` with active or expired hold; mandatory reason; idempotent; no payment mutation/refund (§5.8). Existing route; contract clarified. |
| `POST` | `/payments/webhook/appointment_razorpay/{route_token}` | Provider raw-body signature; no customer token | Opaque route token resolves exactly one business/account/environment server-side | Provider-facing webhook with durable acknowledgement/quarantine (§7.5). Not under `/api/v1/`. |

**Endpoint decisions (avoid redundancy):**

- The separate `GET /api/v1/bookings/{booking_id}/payments` transaction-history/list endpoint is **removed from the MVP contract**. There is at most one active online payment intent per booking, no payment-method/collection ledger, no refund records and no customer payment history requirement; booking detail carries `payment_reference` and payment summary fields, and `GET /payments/{payment_reference}` is the single payment-state read model. This avoids two overlapping read endpoints and prevents exposure of native transaction identifiers/history.
- **Payment reference lifecycle (stable):** `payment_reference` is the stable customer-facing reference of one payment intent, assigned once at durable persistence and used for all status reads, verification and retries for that intent. It is never silently overwritten or rebound to a new provider order/intent after cancellation, late payment success, binding conflict or reconciliation; existing intent/payment bindings and historical references are preserved server-side. Only after an authoritative terminal `known_failed_no_order` with no active intent may a legitimate new initiation create a new intent with its own new reference — an explicit new intent, not an overwrite/rebind of the prior binding. No payment-history endpoint or additional customer workflow is added.
- A single payment status endpoint **is retained** because it is required to recover state after a lost initiate response, app termination, network timeout or provider-app return without creating a second booking/order; booking detail alone cannot safely carry provider checkout handles or `outcome_unknown`/reconciliation state.
- No customer or mobile endpoint exists for Mark as Paid (§7.7), manual reconciliation (§7.8), refunds (§7.6), Pay at Business collection, or arbitrary `payment.transaction` access. Manual reconciliation remains Odoo-internal only.

Rules (PRD §9):

- The MVP exposes **exactly two customer-facing payment options**: **Online Payment (Razorpay)** and **Pay at Business**. No partial payment, percentage advance, fixed advance, remaining-balance, Pay Later or collection workflow exists.
- **Online Payment (Razorpay):** customer pays **100% of the payable amount** during booking. Underpayment is never treated as successful. Amount, currency, transaction status and signature are verified **server-side**. Only a verified successful online transaction can mark the booking payment as paid. Native Odoo `payment.transaction` is used for the online transaction lifecycle and tracking.
- **Pay at Business:** customer books without online payment; booking is created with payment status `unpaid`; the customer pays the business directly after the service (cash, UPI, card or another method, outside the system). The system does **not** record the payment method and does **not** maintain a collection ledger. **No `payment.transaction` is created for Pay at Business.**

**R1 customer-facing scope (PRD §9.11):** R1 customer-facing payment option is **Pay at Business only**. The `online` option remains part of the deferred architecture contract (DTOs still represent `online` and `pay_at_business`; `payment_option` accepts `online`, `pay_at_business`, or `null`), but online payment is disabled/unexposed for R1 customers — `payment_online_enabled` defaults to `False` and `_is_online_payment_ready()` returns `False`. No live Razorpay provider calls, no real third-party credentials, no fake payment-success records in R1. Internal unit, mock, stub and provider-independent tests are permitted in R1. Live Razorpay/FCM/SMS provider E2E testing is deferred to R2 and requires separate PO authorization.
- Amounts/tax/status are computed server-side from Odoo; **a client "success" callback is never trusted**; card data is never stored in custom models (provider-hosted handling only, PRD §17.15); webhooks are signature-verified and idempotent under duplicates/delayed/out-of-order delivery.
- **Money representation:** payment and booking DTO amounts are JSON decimal strings with two fraction digits (e.g. `"499.00"`); currency is an uppercase ISO 4217 code (e.g. `"INR"`). This freezes the previously proposed representation for the payment contract (frozen approved contract text — Gate 2 APPROVED).
- **Architecture (Option A, PRD §9.7):** the MVP does **not** install, depend on or reuse Odoo's standard `payment_razorpay` addon. The custom module uses provider code **`appointment_razorpay`**, reuses Odoo's native `payment.transaction` model and payment framework with verified business-aware isolation, and implements its own Razorpay integration (official SDK/API, secure webhook controller, business-specific provider/account/environment routing, server-side raw-body signature verification, event deduplication). Each appointment business uses its own Razorpay merchant credentials/account; all businesses must never be routed through the platform's single Razorpay merchant account. The stock Odoo Razorpay webhook/portal flow is not reused. Group D was executed read-only with verdict **READY WITH CONDITIONS — NOT PASSED**; it must pass with evidence before Group E implementation.
- **Capture and native-path truth:** full automatic capture only; partial and manual capture paths are disabled in the MVP. A native `payment.transaction` state of `done` alone never marks an appointment booking paid; payment truth passes through the dedicated business-aware transition. Relevant native confirmation, capture, partial capture, validation, cron, portal/checkout exposure and state-transition paths must be guarded (PRD §9.1, §9.7).
- **Durable intent, binding and locking:** one active durable payment intent per booking; explicit states `intent_persisted`, `dispatch_not_started`, `provider_request_in_progress`, `outcome_unknown`, `provider_order_bound`, `known_failed_no_order`. Ambiguous timeout/crash becomes `outcome_unknown`; never create another provider order until reconciliation establishes a safe outcome. Zero lookup results do not prove non-creation. Enforce global local `UNIQUE(provider_code, provider_payment_id)` with immutable no-rebinding binding. Booking-side lock order is staff → booking → payment transaction; native transaction-first paths must not acquire booking/staff locks while holding transaction locks; cross-domain transitions use durable outbox processing. No global serialization guarantee is claimed until every mutation path is verified. Provider receipt idempotency, order lookup/negative-result semantics, timeout recovery and payment-ID uniqueness scope remain **UNVERIFIED** (PRD §9.7).
- **Booking status and payment status are independent** (PRD §9.3): a booking may be `completed + unpaid`. Active MVP payment status values: `unpaid`, `pending`, `paid`, `failed`. Legacy values (`partially_paid`, `refunded`) are not part of the active flow and are handled by the migration/compatibility strategy (PRD §9.9).
- **Payment hold (PRD §9.6):** default **10 minutes**, configurable in Odoo Settings. `pending_payment` remains the status after expiry; `hold_active` and `hold_expires_at` are exposed in booking DTOs. `pending_payment` blocks only while the hold is valid and stops blocking at expiry. Expiry never confirms a booking. Any verified payment success after hold expiry—including when the slot appears available—goes to manual reconciliation, never auto-confirmation. A cancelled booking remains cancelled after late verified payment success, preserving payment truth/evidence against the original booking. Customers may cancel their own `pending_payment` booking whether the hold is active or expired (mandatory reason, idempotent repeat); rescheduling `pending_payment` is prohibited in the MVP. **No automatic refunds in the MVP.**
- There is **no** Pay at Business collection endpoint and **no** public refund endpoint in this contract. Provider secrets and merchant identifiers are never exposed; client-supplied payment status is never trusted.

### 7.1 `POST /payments/initiate` — Initiate a full-amount Razorpay payment for a booking

- **Auth:** Customer access token; must own the booking. **Idempotency-Key:** required (§1.10), scoped to the authenticated customer and the `payment_initiate` operation.
- **Request body (strict allow-list):**

```json
{ "booking_id": 25 }
```

  Only `booking_id` is accepted. Unknown/extra fields → `422 VALIDATION_ERROR`.

- **Never trusted from the client:** `customer_id`/customer identity or mobile, `business_id`, `service_id`, `staff_id`, `payment_option`, payable `amount`, `currency`, tax/discount, provider code, merchant/Razorpay account or key id/secret, environment/test-vs-live mode, webhook/route token, internal transaction/intent IDs, `provider_order_id`, `payment_reference`, `payment_status`, `intent_state`, `hold_active`, `hold_expires_at`, return/callback URL, or any success indicator. Any such field is rejected as an unknown field (`422 VALIDATION_ERROR`); none can influence amount, account, environment or status.
- **Server-side resolution:** the server resolves the authenticated customer → owned booking (including company/business/service/staff/currency) → `payment_option`, server-computed payable amount/currency, current hold/expiry, business Online Payment enablement and Test Mode/environment, per-business Razorpay account and provider `appointment_razorpay`. Client IDs are never accepted as authority for any of these.
- **Eligibility and errors:** unknown/non-owned booking → `404 BOOKING_NOT_FOUND`. Booking not online/zero payable/not `pending_payment`/already paid/previously cancelled with no unresolved payment → `422 VALIDATION_ERROR`. Online Payment disabled/ineligible for a **new** intent → `422 PAYMENT_OPTION_NOT_AVAILABLE`. Hold expired → `409 PAYMENT_HOLD_EXPIRED` (no new provider order; never auto-confirm). With a **different** key/attempt, an existing unresolved/reconciliation intent → `409 RECONCILIATION_REQUIRED` when `intent_state = outcome_unknown` or manual reconciliation is required; an existing active non-unknown intent → `409 PAYMENT_IN_PROGRESS`. (Same-key safe replay follows the status rules below.) Disabling Online Payment after an intent is already created does not invalidate that intent or its reconciliation; same-key replay/current-state read still returns it.
- **Idempotency and concurrency:**
  - Same `Idempotency-Key` + same canonical request → no second intent/provider order. If the existing durable state can be safely returned, return the Payment DTO (§7.3): `202` for a durable non-terminal state (including `intent_persisted`, `dispatch_not_started`, `provider_request_in_progress`, `outcome_unknown`); `200` for replay/current terminal state for that operation (for example an already-bound provider order or `known_failed_no_order`). Return `409 IDEMPOTENCY_IN_PROGRESS` with `Retry-After` **only** when a competing request cannot safely return the existing operation state (for example the operation owner is still in flight before any durable replayable state exists).
  - Same `Idempotency-Key` + changed canonical request → `409 IDEMPOTENCY_CONFLICT`; never mutate or dispatch.
  - Different key while an active intent exists → `409 PAYMENT_IN_PROGRESS` (or `409 RECONCILIATION_REQUIRED` if unresolved/reconciliation-blocked); never create a second provider order. After an authoritative terminal `known_failed_no_order` with no active intent, a new initiation with a new key may be accepted only if the booking remains eligible and the hold is active; it creates a new intent with its own stable `payment_reference` without overwriting or rebinding the prior intent/payment binding.
  - Concurrent requests are serialized by durable intent/idempotency constraints/leases; exactly one operation owner may dispatch to the provider. API idempotency, durable payment-operation idempotency and provider-event deduplication remain separate layers.
- **Response DTO and status semantics:** Payment DTO (§7.3). **HTTP `201 Created`** only when this request newly creates the durable intent and successfully binds the provider order; **`202 Accepted`** for a durable non-terminal state, including `provider_request_in_progress` and `outcome_unknown` (also any durable `intent_persisted`/`dispatch_not_started` non-terminal result), in the normal `{data, meta}` envelope; **`200 OK`** for safe replay/current terminal state (for example an already-bound provider order or `known_failed_no_order`). `202` is neither success nor failure. `409 IDEMPOTENCY_IN_PROGRESS` applies only when the existing operation state cannot safely be returned.
- **Provider order reference exposure:** `provider_order_id` is an opaque provider checkout reference returned only to the owning customer for the checkout SDK; it is never proof of payment, never a bearer credential, and never accepted as authority to bind or mark paid. `provider_key_id` is the provider's **public** key identifier required by the SDK; the key secret and all merchant credentials are never returned. Provider order IDs are nullable until bound and are not internal transaction IDs.
- **Amount/currency, hold and states:** `amount`/`currency` are the server-computed 100% payable decimal string/ISO code bound to the booking/business/account/environment. `hold_active`/`hold_expires_at` reflect the booking hold. The server persists and commits a durable payment intent **before** calling Razorpay, with one active intent per booking and explicit states `intent_persisted`, `dispatch_not_started`, `provider_request_in_progress`, `outcome_unknown`, `provider_order_bound`, `known_failed_no_order`. Each intent is assigned its own stable `payment_reference` at durable persistence; it is not reused or rebound for another intent/provider order (§7.0). An ambiguous timeout/crash/lost response becomes `outcome_unknown` (HTTP `202`, `payment_status: "pending"`, no provider order handle asserted, never auto-confirmed); no automatic second order. Zero provider lookup results remain `outcome_unknown` until authoritative negative-result semantics are independently verified. Razorpay receipt idempotency remains UNVERIFIED. Full automatic capture only; a failed/abandoned payment never confirms the booking. No partial or advance payment is accepted.

### 7.2 `GET /payments/{payment_reference}` — Payment status retrieval

- **Auth:** Customer access token; must own the booking/payment. Unknown or non-owned `payment_reference` → `404 NOT_FOUND` (no existence leak).
- **Semantics:** safe, side-effect-free read of the intent identified by its stable `payment_reference`; no provider call is required to satisfy a read. Always returns `200 OK` with the Payment DTO (§7.3), including when `intent_state` is `outcome_unknown` or a reconciliation flag is set. Polling/refresh is safe; it never changes payment or booking state and never creates an order. Authoritative transitions occur through §7.4/§7.5 processing.
- **Purpose:** recovery after app termination, lost initiate/verify response, network timeout, or return from provider checkout; single payment-state read endpoint (no transaction-history endpoint in the MVP).
- **Errors:** `401`, `404 NOT_FOUND`.

### 7.3 Payment DTO (initiate/verify/status read model)

All payment endpoints return this DTO as `data` under the standard envelope:

```json
{
  "payment_reference": "PAY00025",
  "booking_id": 25,
  "booking_number": "APT00025",
  "provider": "appointment_razorpay",
  "amount": "499.00",
  "currency": "INR",
  "payment_status": "pending",
  "intent_state": "provider_order_bound",
  "provider_order_id": "<provider-order-id>",
  "provider_key_id": "<public-key-id>",
  "hold_active": true,
  "hold_expires_at": "2026-12-15T03:40:00Z",
  "reconciliation_required": false,
  "created_at": "2026-12-15T03:30:05Z",
  "updated_at": "2026-12-15T03:30:06Z"
}
```

| Field | Contract |
|---|---|
| `payment_reference` | Stable, unique, customer-facing reference for this payment intent, assigned once at durable persistence and used in all payment routes/verification for that intent. Never reassigned to another intent, never rebound, and preserved across cancellation, late payment and reconciliation; not an internal transaction/intent primary key. |
| `booking_id`, `booking_number` | The owning booking. |
| `provider` | Fixed provider code `appointment_razorpay` for new intents; never a merchant/account identifier. |
| `amount`, `currency` | Exact bound payable amount (decimal string with two fraction digits) and ISO 4217 currency. Never client-supplied and never partial. |
| `payment_status` | Active MVP payment truth: `unpaid`, `pending`, `paid`, `failed`. `outcome_unknown` is **not** a payment status; an ambiguous outcome remains `pending` until verified/reconciled. `paid` means verified payment truth, including late success flagged for reconciliation; it does not by itself change `booking.status`. |
| `intent_state` | Durable intent state from the approved set: `intent_persisted`, `dispatch_not_started`, `provider_request_in_progress`, `outcome_unknown`, `provider_order_bound`, `known_failed_no_order`. `outcome_unknown` explicitly signals an ambiguous provider outcome. |
| `provider_order_id` | Opaque provider order reference or `null`; exposed only to the owner for checkout/recovery. Not proof of payment or authorization. |
| `provider_key_id` | Provider public key identifier required by the checkout SDK, or `null`; never the key secret or any merchant credential. |
| `hold_active`, `hold_expires_at` | Same server-derived hold semantics as the booking DTO (§5.10). |
| `reconciliation_required` | Boolean flag for manual reconciliation (late success after hold expiry, late success on cancelled booking, binding conflict, unresolved exception). Same field name and meaning as the booking DTO (§5.10). No internal evidence or provider payload is exposed. |
| `created_at`, `updated_at` | ISO 8601 UTC timestamps with `Z` suffix. |

**Never exposed in the Payment DTO:** provider key secret/webhook secret/any merchant credential, webhook route token, merchant account identifier, internal reconciliation evidence/audit records, raw provider payloads, internal `payment.transaction`/intent IDs, or another customer's/business's data.

### 7.4 `POST /payments/verify` — Submit provider result for server verification

- **Auth:** Customer access token; must own the payment/booking. Unknown or non-owned `payment_reference` → `404 NOT_FOUND`. **Idempotency-Key:** required (§1.10), scoped to the authenticated customer and the `payment_verify` operation.
- **Request body (strict allow-list):**

```json
{
  "payment_reference": "PAY00025",
  "provider_order_id": "<provider-order-id>",
  "provider_payment_id": "<provider-payment-id>",
  "signature": "<provider-checkout-signature>"
}
```

  Only these four fields are accepted. Unknown/extra fields — including any client-supplied `status`, `payment_status`, `amount`, `currency`, `paid`, booking/business/customer ID, provider/account/environment, or success flag — are rejected with `422 VALIDATION_ERROR` and never trusted.
- **Identity and ownership validation:** resolve the authenticated customer from the token; resolve the local payment intent by `payment_reference` scoped to that customer's own booking (company/business/service/staff/booking consistency checked server-side). A non-owned or unknown reference is indistinguishable from missing (`404 NOT_FOUND`). Client-supplied `provider_order_id`/`provider_payment_id` are untrusted lookup/verification inputs only.
- **Provider/order/payment validation and signature requirement:** the server must (1) verify the provider checkout signature server-side using the resolved business/account/environment secret (constant-time; no cross-business/account/environment fallback; exact signature algorithm/field canonicalization confirmed against the provider integration); (2) re-query the provider using the resolved business-specific credentials; (3) compare exact provider order ID to the immutable bound order, provider payment ID, local intent/transaction, business/company, Razorpay account, environment/test-vs-live, amount and currency; (4) require an authoritative provider outcome: confirmed success or confirmed failure. A native `payment.transaction` state of `done` alone is insufficient. Only after all checks may payment truth pass through the dedicated business-aware transition. Underpayment/mismatch never marks paid.
- **Amount/currency verification:** `amount` and `currency` are read from the immutable local intent and compared with the verified provider payment/order data; any difference is `409 PAYMENT_BINDING_CONFLICT`. The client never supplies amount/currency.
- **Binding and conflicts:** `UNIQUE(provider_code, provider_payment_id)` is enforced globally in the local database; binding is immutable. A provider payment ID already bound to another local intent/transaction, or any mismatch in business, account, environment, order, amount or currency, is `409 PAYMENT_BINDING_CONFLICT`; never silently rebind, overwrite or mark paid. A second distinct provider payment ID presented for an already paid/bound intent is also `409 PAYMENT_BINDING_CONFLICT` (manual reconciliation path, not rebinding).
- **Idempotency:**
  - Same `Idempotency-Key` + same canonical request → no second verification mutation/evidence. Return the stored/current result when safely returnable: `200` with Payment DTO for a persisted terminal outcome (including authoritative failure) or `202` with `intent_state: "outcome_unknown"` while the provider outcome remains ambiguous. Return `409 IDEMPOTENCY_IN_PROGRESS` with `Retry-After` only when the competing request cannot safely return the existing operation state.
  - Same key + changed canonical request → `409 IDEMPOTENCY_CONFLICT`.
  - Different key against an already verified paid or failed payment with the exact same immutable binding → `200` with the current Payment DTO (idempotent already-verified behavior, no second transition/audit evidence). A different provider payment ID/order → `409 PAYMENT_BINDING_CONFLICT`.
  - Different key while a verification operation is actively in flight on the same intent → `409 PAYMENT_IN_PROGRESS`; no competing verification mutation.
- **Verified outcomes and responses:**
  - Verified success while the hold is active and booking is `pending_payment` → booking payment status `paid` through the dedicated transition; `200` with Payment DTO; booking confirmation follows the approved business-aware transition and is never inferred from native `done`.
  - **Authoritative provider-confirmed failure:** valid signature + provider query authoritatively confirms failure for the exact bound order/payment/amount/currency/business/account/environment → record `payment_status: "failed"` with evidence; return `200` with Payment DTO; booking is not confirmed and no auto-refund occurs. Repeat verification with the same immutable binding is a safe `200` replay without duplicate evidence.
  - **Invalid/inconsistent/incomplete/unverifiable provider evidence:** missing, malformed or tampered signature; provider response internally contradictory or incomplete; missing required provider fields; or evidence that cannot establish an authoritative success or failure (and is not a timeout/lost-response ambiguity, which returns `202 outcome_unknown` below) → `422 PAYMENT_NOT_VERIFIABLE`. Never mark paid and do not record `failed` from unverifiable evidence; payment truth remains its current state (`pending` unless already paid/failed by a prior authoritative result). A native transaction `done` alone never changes booking/payment truth.
  - Provider timeout/lost response/ambiguous result → `202` with Payment DTO `intent_state: "outcome_unknown"`, `payment_status: "pending"`; no second provider order and no auto-confirm. Client may safely retry verification with the same key/body or poll §7.2.
  - **Late success after hold expiry:** verification is still accepted to record verified payment truth/evidence; `200` with Payment DTO `payment_status: "paid"`, `reconciliation_required: true`; booking remains `pending_payment` (never auto-confirmed, even if slot appears available) and is routed to manual reconciliation. No auto-refund.
  - **Success against a cancelled booking:** verification is still accepted to preserve payment truth/evidence against the original booking; `200` with Payment DTO `payment_status: "paid"`, `reconciliation_required: true`; booking remains `cancelled` (never reopened/reclaimed/rebound); routed to manual reconciliation. No auto-refund.
- **Verification checklist — explicit contract test expectations:**
  - Valid signature + authoritative provider success + exact immutable binding + active hold + booking `pending_payment` → `200` Payment DTO `payment_status: "paid"`; payment truth transitions through the dedicated business-aware path; booking confirmation/status follows that transition (native `done` alone is never enough).
  - Valid signature + authoritative provider-confirmed failure matching the immutable binding → `200` Payment DTO `payment_status: "failed"`; failure evidence recorded; booking not confirmed; no auto-refund.
  - Missing, malformed or tampered signature; internally inconsistent, incomplete or unverifiable provider evidence; provider evidence not establishing an authoritative success or failure → `422 PAYMENT_NOT_VERIFIABLE`; not marked paid; not recorded `failed` from unverifiable evidence; current state preserved.
  - Verified provider evidence mismatching immutable order/payment/business/account/environment/amount/currency, or a provider payment ID already bound elsewhere, or a second distinct provider payment ID on a paid/bound intent → `409 PAYMENT_BINDING_CONFLICT`; existing binding and stable `payment_reference` preserved; never rebind or mark paid.
  - Provider timeout/lost response/ambiguous result → `202` Payment DTO `payment_status: "pending"`, `intent_state: "outcome_unknown"`; no second provider order; no auto-confirm; same key/body retry and §7.2 polling are safe.
  - Verified late success after hold expiry → `200` Payment DTO `payment_status: "paid"`, `reconciliation_required: true`; booking remains `pending_payment` (never auto-confirmed) and routes to manual reconciliation. Verified success on a cancelled booking → `200` Payment DTO `payment_status: "paid"`, `reconciliation_required: true`; booking remains `cancelled`; original `payment_reference`, intent/payment binding and evidence preserved; never reopen/reclaim/rebind/auto-refund.
  - Same key + same canonical body replay returns the current result without duplicate mutation/evidence; changed canonical body → `409 IDEMPOTENCY_CONFLICT`; `409 IDEMPOTENCY_IN_PROGRESS` only when the existing operation state cannot safely be returned; different key while verification is in flight → `409 PAYMENT_IN_PROGRESS`.
  - Client-supplied status/amount/currency/provider/account/environment or unknown fields → `422 VALIDATION_ERROR`; never trusted; amount/currency are always read from the immutable server-side intent.
  - Repeating verification against an already verified paid/failed payment with the same immutable binding is a `200` replay with no second transition/evidence.
- **Errors:** `401`, `404 NOT_FOUND`, `409 IDEMPOTENCY_CONFLICT`, `409 IDEMPOTENCY_IN_PROGRESS`, `409 PAYMENT_IN_PROGRESS`, `409 PAYMENT_BINDING_CONFLICT`, `409 RECONCILIATION_REQUIRED` (only when the intent is already locked in a reconciliation conflict that blocks further automatic processing), `422 VALIDATION_ERROR`, `422 PAYMENT_NOT_VERIFIABLE`, `429`, `503` (deployment/keying unavailable, fail closed).

### 7.5 `POST /payments/webhook/appointment_razorpay/{route_token}` — Secure, business-aware provider webhook

- **Exact route:** `POST /payments/webhook/appointment_razorpay/{route_token}`. Provider segment is fixed to `appointment_razorpay`; no stock `payment_razorpay` route and no alternate provider fallback. Not under `/api/v1/`; not a customer/mobile API.
- **Auth:** provider raw-body signature verification — **no customer token, no cookie session, no CSRF token, no API key from client** (§8.5). **Body:** provider payload passed to the integration module; not part of the stable customer contract. Maximum body size 64 KiB; oversize requests are rejected `400` without raw-body retention.
- **Required headers / provider verification boundary:** the request must carry the provider's signature header(s) covering the exact raw request bytes. **The exact provider header name(s), signature algorithm/encoding, signed content/canonicalization and event-ID field names are NOT invented here:** they are provider-specific details that must be confirmed against Razorpay's contract and isolated runtime tests (UNVERIFIED — see §9 and PRD §9.7). Until verified, the implementation must preserve the raw request body byte-for-byte (no JSON re-serialization, no proxy buffering that changes bytes) and fail closed if the provider signature cannot be verified. Do not accept a signature from a query parameter, URL path or unverified body field as a fallback.
- **Business-aware routing (PRD §9.7):** the URL carries an opaque, unguessable per-business `route_token`, mapped server-side to exactly one business, Razorpay account, environment (test/live) and active/accepted secret configuration. The route token is only a routing hint, not proof of authenticity. Resolve this mapping before trusting or processing payload state. Never rely on provider-code-only transaction lookup, and never fall back to another business's, account's or environment's secret. Unknown/disabled route/account/environment or invalid signature: `400`, bounded security telemetry only, no raw-body storage and no payment/booking mutation.
- **Verification order:** resolve route token → business/account/environment metadata; read exact raw request bytes; verify signature with the resolved account's active/accepted secret(s) in constant time; only after successful verification may a durable signed event/operation/quarantine/conflict record be committed. Then validate exact business, account, environment, order ID, local transaction/intent, provider payment ID, amount and currency binding; a cross-business mismatch or payment-ID conflict never mutates/rebinds and is durably recorded as a terminal conflict/manual-review case. A validly signed but malformed/unmatched event is never treated as an invalid-signature `400`; it follows the durable malformed-event rule and acknowledgement table below.
- **Event deduplication:** keys must include the resolved account/environment plus the provider event identity (event ID / unique delivery identity) where available, and must preserve distinct provider events for the same payment (for example authorization vs capture vs failure) rather than collapsing solely on payment ID. Exact duplicate deliveries of the same event map to the same durable receipt and 200 no-op. Provider event-ID uniqueness, scope, ordering and retention are **UNVERIFIED**; where the provider does not supply a reliable identity, exact verified raw-body hash under the resolved account/environment is the conservative duplicate-delivery key, and processing-level operation idempotency (intent/binding/evidence state machine) prevents double mutation. Do not assume provider ordering, exactly-once delivery or dedup guarantees.
- **Durable acknowledgement policy (HTTP 200 = durable receipt accepted, not successful processing):**

| Case | Required durable action before response | Response |
|---|---|---|
| Already-processed duplicate event | Confirm existing completed event/dedup identity; no new operation/evidence | `200` no-op |
| Event currently processing | Confirm existing durable event and active lease; no second operation | `200` no-op |
| Valid signed event, unknown transaction | Commit bounded, deduplicated signed-unbound quarantine record; never create a transaction or mutate booking/payment | `200` only after durable commit; if durable acceptance fails → `503` |
| Valid signed payment-ID conflict or cross-business/account/environment mismatch | Commit durable terminal conflict/manual-review record; preserve original immutable binding and stable `payment_reference` | `200` only after durable commit; if durable acceptance fails → `503` |
| Valid signature + malformed/unmatched event content that cannot be bound | Commit bounded, deduplicated signed quarantine/conflict record; never mutate/rebind/mark paid | `200` only after durable commit; if durable storage unavailable/capacity exhausted → `503 WEBHOOK_STORAGE_UNAVAILABLE` with no partial record |
| Storage/database failure before durable acceptance, or quarantine limit/capacity exhausted | Roll back; no partial receipt/state | `503 WEBHOOK_STORAGE_UNAVAILABLE` (provider-facing; provider must retry under its retry semantics, which remain UNVERIFIED) |
| Worker crash after durable acknowledgement | Event/operation already committed before `200`; recovery worker reclaims after lease expiry and processes idempotently | `200` already returned |
| Invalid signature / unknown or inactive route/account/environment / unsigned malformed framing / oversize body | No durable raw-body persistence; bounded security telemetry only | `400`; no payment/booking mutation |

- **Malformed-event distinction (frozen):** Invalid signature or unknown/inactive route → `400` with bounded telemetry only and **no raw-body persistence**. A valid signature + malformed/unmatched event → durable quarantine/conflict record first, then `200`. If durable storage is unavailable or capacity is exhausted → `503`, with no partial receipt/state and no `200`. **Never acknowledge an event as accepted (`200`) unless durable acceptance succeeded.** Validly signed malformed events are never returned as invalid-signature `400`; invalid-signature requests never create durable raw-body records.
- **Webhook contract test expectations:** valid signed malformed/unmatched event with storage available → durable quarantine/conflict record committed before response and HTTP `200`; same event with storage unavailable/capacity exhausted → HTTP `503` and no partial record; invalid signature/unknown route → HTTP `400` with no raw-body persistence and no mutation; valid signed unknown transaction → durable signed quarantine + `200`; duplicate valid signed event → same durable record/dedup identity + `200` no-op; storage failure before durable acceptance → rollback + `503`.
- **Secret rotation:** verification uses the resolved account's configured active secret and accepted overlap/previous secret versions only (each explicitly scoped to that business/account/environment; constant-time comparison; no arbitrary or cross-scope fallback). The verified event records which non-secret key version matched. Rotation follows new credential → verify → activate → overlap → retire; default webhook-secret overlap 30 days, extended if verified provider retry behavior requires it; emergency revocation supported. Provider retry/rotation overlap behavior remains UNVERIFIED.
- **Quarantine controls (initial configurable MVP defaults, not provider guarantees):** maximum body 64 KiB; per-business 500 records or 5 MiB; global 5,000 records or 50 MiB; signed quarantine admission 30/minute/business with burst 60; global signed admission 300/minute; raw verified quarantine payload 30 days; audit/evidence metadata 1 year; invalid-signature telemetry 7 days with no raw body. When a limit is reached, never silently discard or falsely acknowledge; return `503` if durable acceptance is impossible.
- **Durable processing and lock order:** after `200`, a bounded worker/outbox claims the durable event with a lease/owner check and processes idempotently with crash recovery after lease expiry. Processing must respect the approved lock order (`staff → booking → payment transaction`) and durable outbox boundary; native transaction-locked hooks must not acquire booking/staff locks. `done` alone never marks the booking paid; payment truth passes through the dedicated business-aware transition only after exact amount/currency/status/business/account/environment binding checks. Full automatic capture only; no partial/manual capture; no auto-refund.
- **Business rules:** enforce business isolation; emit customer notification (§6 types `payment_successful`/`payment_failed`/`refund_failed` placeholder only where approved) through the platform-independent notification layer. Webhook processing never creates a `payment.transaction` or collection record for Pay at Business. Raw provider payloads and secrets are never exposed to customers or logged in plaintext.
- **Late success / cancelled bookings:** any verified success after hold expiry—including when the slot appears available—never auto-confirms and is routed to manual reconciliation (PRD §9.6). A cancelled booking remains cancelled after late verified success, preserving payment truth/evidence against the original booking; never automatically reopen/reclaim the slot/rebind the payment ID; no automatic refund.

**Provider behavior — E7-A official public documentation reviewed 2026-12-18 (M0 package §4); runtime account/test-mode behavior remains UNVERIFIED and REQUIRES TEST-MODE VERIFICATION (E7-B, not started):** Razorpay's account-specific webhook header handling, signature canonicalization in operation, event-ID schema/uniqueness, retry cadence/horizon, ordering/duplicate behavior, 503 retry handling, secret rotation overlap and delivery guarantees are not proven by documentation review. The contract above states required fail-closed backend behavior; documented facts do not assert account-specific provider guarantees, and E7-B is post-Gate-4 acceptance work, not complete. Gate 3 **PASS** rests on governance acceptance of the combined M0 + E5 baseline, not on E7-A alone; E7-A alone does not prove runtime behavior.

> **Booking/payment sequencing note (PRD §6, §9.6):** for **Online Payment**, the booking is created by `POST /bookings` with `payment_option: "online"` in `pending_payment` with a hold expiry (configurable, default **10 minutes**), payment is initiated (§7.1), and confirmation happens only after §7.4/§7.5 server verification. For **Pay at Business**, the booking is created with `payment_status: "unpaid"`, no payment initiation and no `payment.transaction`; the business later uses the internal Mark as Paid transition (§7.7). If a paid service has no enabled payment option, booking creation is rejected (§5.4). Zero-payable bookings proceed without payment.

### 7.6 Refunds — NOT in the MVP

Automatic refunds and refund workflows are **removed from the active MVP** (PRD §9.9). There is no refund endpoint, no refund lifecycle, no `refund_status`, and no automatic provider refund call in this contract. Cancellation (§5.8) does not initiate a refund. Any future refund capability requires a separate approved policy and API contract; legacy `refunded` payment values are preserved per PRD §9.9 and are not an active flow.

### 7.7 Mark as Paid — internal controlled action (no mobile endpoint)

> **Auth:** Odoo backend session of an assigned **Business Owner/Manager** for the booking's business or a **System Administrator** using the same audited transition and eligibility checks. Staff must never be authorized.

- **Nature:** Odoo button and dedicated server-side transition only. No separate route, public API or mobile/customer-token endpoint.
- **Confirmation:** the action must ask **"Have you received the payment?"** before transition.
- **Eligibility:** booking status `completed`, option `pay_at_business`, payment status `unpaid`, and authorization as above. Lock the row and recheck authorization and eligibility; only an authorized repeat of a recorded confirmation returns paid without another write or audit event.
- **Transition:** a dedicated controlled transition sets payment status to `paid`; **booking status remains `completed`**; records audit fields `paid_confirmed_by_id` and `paid_confirmed_at`. Row locking/concurrency safety and idempotent behavior are mandatory (repeat → returns current paid state, no second write).
- **Forbidden data:** no payment method, collection amount, collector, collection timestamp or payment ledger fields are recorded.
- **Failure:** `MARK_AS_PAID_NOT_ALLOWED` is the internal action error for an authorized but ineligible booking; unauthorized calls are denied. No HTTP status is assigned to this internal action.
- **ORM boundary:** `write()`, `_write_internal()`, `_write_atomic()`, `_write_lifecycle()` and generic create paths cannot bypass payment-status protection, even for administrators. Only this transition marks Pay at Business as paid. Online payment truth is controlled by the dedicated business-aware transition after verification of the native transaction; a native `payment.transaction` state of `done` alone never marks the appointment booking paid.
- **Response/DTO:** booking detail shows `payment_status: "paid"`; the UI shows **Paid in green** and **Unpaid with a warning indicator**. No customer-facing payment method is added.

### 7.8 Manual reconciliation — internal controlled exception handling (no customer endpoint)

- **Authority:** Business Owner/Manager may reconcile own-business cases only; Staff has no reconciliation authority; System Administrator handles cross-business and exceptional reconciliation. These are Odoo-internal transitions, not public API routes.
- **Covered cases:** `outcome_unknown` intents, zero-result lookups, signed-unbound quarantined events, payment-ID/cross-business conflicts, late verified success after hold expiry, and later verified payment on a cancelled booking.
- **Immutable binding and reference:** no role may rebind an immutable provider payment ID or transaction binding, overwrite/reassign an original stable `payment_reference`, fabricate evidence, overwrite original evidence, or create a second provider order while outcome is unresolved. Historical intent/payment bindings remain preserved.
- **Evidence:** every action requires append-only audit evidence including resolver identity/role, timestamp, disposition, rationale, verified provider event/order/payment identifiers, exact amount/currency, business/account/environment and evidence reference/hash; never store secrets or raw credentials.
- **Outcomes:** late/cancelled-booking verified payments preserve payment truth against the original booking; booking remains cancelled/not auto-confirmed. No automatic refund, reopening, slot reclamation or rebinding. Dispositions and exact UI/permission implementation remain subject to technical verification and implementation authorization.

### 7.9 Mobile client behavior contract (Android-first; contract only — no app design/implementation)

The server is authoritative for booking status, payment status, amount, currency, hold expiry, eligibility and reconciliation. The client must never compute authoritative amounts/status or treat a provider SDK return/callback as proof of payment.

- **Showing payment options:** render `payment_options` from business/service detail (§4.2.1) in order: **Online Payment** then **Pay at Business**. Show/allow **Online Payment** only when its `available` is `true`; when disabled/unconfigured/not in Test Mode it must be hidden or disabled with no initiation call. Show **Pay at Business** only when available. Availability is informational; `POST /bookings` and `POST /payments/initiate` recheck authoritatively. If a positive-payable booking has no available option, do not submit; show the `PAYMENT_REQUIRED`/`PAYMENT_OPTION_NOT_AVAILABLE` server message and refresh options. For zero-payable bookings the server returns `payment_option: null`; show no payment step.
- **Booking creation outcome:** Pay at Business returns no payment screen, no hold and `unpaid`; show booking status and "Pay at business". Online returns `pending_payment` with `hold_expires_at`; show hold countdown from server fields (handle local clock skew by refreshing from server). When `hold_active` becomes `false`, keep showing server status `pending_payment`; do not invent an "expired" booking status. Do not offer reschedule for `pending_payment` (`reschedule_eligible` false); allow cancel when server reports `cancellation_eligible`.
- **Initiating payment:** generate one opaque `Idempotency-Key` per user-initiated payment attempt and reuse the same key + identical body for retries of that attempt. Call `POST /payments/initiate`; use returned `provider_order_id`, `provider_key_id`, `amount`, `currency` for the provider checkout SDK only. Never modify amount/currency or pass account/environment/status fields. On `201`/`200`, open checkout only if `provider_order_id` is present and server state requires payment. On `202` (any durable non-terminal state, including `provider_request_in_progress` and `outcome_unknown`), show the pending/confirming state, do not open a new order or call initiate with a new key automatically. On `409 PAYMENT_IN_PROGRESS` / `RECONCILIATION_REQUIRED` / `PAYMENT_HOLD_EXPIRED` / `422 PAYMENT_OPTION_NOT_AVAILABLE`, display the server message/refresh state; never auto-create a second order.
- **Return from Razorpay / payment app or browser:** returning to the app, closing the provider sheet, or any client-side result screen is **never** proof of success or failure. Do not update local `paid`/confirmed/cancelled state from it. If the provider returns the checkout result fields, immediately call `POST /payments/verify` with a stable `Idempotency-Key` and the strict four-field body; if the user simply backs out without a result, do not call verify with fabricated fields — refresh booking/payment status instead. A client-side "payment failed/cancelled" view must not change server booking/payment status.
- **Network timeout / lost response after verify or initiate:** retry the **same** idempotency key + identical canonical body; if the reference is known, refresh `GET /payments/{payment_reference}` with bounded exponential backoff and pull-to-refresh. Do not create a new booking, new payment intent or new provider order automatically. Respect `429 Retry-After`. If the result remains unresolved, show the pending/`outcome_unknown` state.
- **Displaying `outcome_unknown`:** treat it as a neutral "payment status is being confirmed" state — never display paid/success and never display failed/cancelled-booking from a timeout. Do not show/enable "Pay now" or create another order; show the booking as `pending_payment` and reflect `hold_active`; allow cancellation only if server `cancellation_eligible` is true. Continue bounded status refresh; when the server resolves to paid/failed/reconciliation, update the UI from the refreshed DTO. If `reconciliation_required` becomes true, show the under-review/manual-reconciliation message without promising a refund.
- **Verification outcomes:** `200` with `payment_status: "paid"` → show paid and refresh booking (booking confirmation/status remains server-authoritative, never inferred from native payment state); `200` with `payment_status: "failed"` → show authoritative provider-confirmed payment failure and refresh; `202` → neutral pending/`outcome_unknown`; `422 PAYMENT_NOT_VERIFIABLE` → show verification failed/unconfirmed (do not display as provider-confirmed failure or paid), refresh; `409 PAYMENT_BINDING_CONFLICT`/`RECONCILIATION_REQUIRED` → show under review/manual reconciliation, never rebind or retry with another payment ID.
- **Recovery after app closure/termination:** on launch and foreground refresh, fetch booking detail (`GET /bookings/{booking_id}`) and, when `payment_reference` is present, `GET /payments/{payment_reference}`. Render server fields. If `pending_payment` has no payment reference and the hold is active, the client may offer initiation; if the hold is expired, show expired-hold messaging and do not create an order (server returns `PAYMENT_HOLD_EXPIRED`). Never duplicate booking creation on re-open; reuse the original booking id/creation key behavior.
- **Refresh discipline:** refresh booking/payment status on app foreground, after provider return/verify, on push notification receipt and via manual pull-to-refresh; do not rely on push alone. Display booking date/time using the business-local fields and timezone, with UTC fields available for device localization; never recompute service price, tax, amount or payment eligibility locally.
- **Cancelled booking with late payment:** if server shows booking `status: "cancelled"` and payment `payment_status: "paid"` with `reconciliation_required: true`, display cancelled status as authoritative and a neutral "payment received after cancellation — under review; no automatic refund" message. The original `payment_reference` and binding are preserved. Do not reopen/reconfirm the booking, rebook automatically, promise a refund or retry a new payment; refresh both booking and payment status. If server later resolves the reconciliation, follow the refreshed DTO only.

---


## 8. Security requirements (implementable checklist)

### 8.1 Authentication & authorization per endpoint

- Every endpoint lists its auth in its section above; implementation must enforce exactly that matrix (default-deny: unlisted = access token required, or `404`).
- Authorization: customers act only on their own bookings/payments/devices/notifications (PRD §13.4); staff/admin auth is Odoo-internal only and never via this API (§2.2).
- Business isolation: business-scoped data is filtered by the record's business; cross-business access returns `404` (PRD §12). Record rules + controller checks both apply — defence in depth.
- **403 vs 404 (consistency rule, §1.6):** another customer's/business's resource → `404` (existence never revealed, incl. all of §5 booking/device/notification/payment endpoints); the caller's **own** resource with a forbidden *action* → `403` where existence is already known to the caller (e.g. reused refresh token §3.3). Own-booking policy denials use their specific `422` codes (§§5.8–5.9), not `403`.

### 8.2 Token handling

- Access tokens: opaque, random, ≥128-bit entropy, stored **hashed** server-side, transmitted only over TLS, kept in Android secure storage on device (iOS Keychain in the later iOS rollout); never in logs, URLs, or analytics (PRD §17.16). Refresh tokens: opaque signed generation tokens tied to a `(session_key, generation)` pair; only the hash is stored server-side. Rotation + reuse-revocation (§3.3); logout revokes (§3.4).
- No tokens/keys embedded in the Flutter app (PRD §17.13); provider secrets server-side only.

### 8.3 OTP brute-force prevention & rate limiting

- OTP: 300-second expiry, 5 wrong attempts (lock on 5th), single-use, 30-second resend cooldown, per-mobile 5/10 min and per-IP 10/10 min request caps (§2.1 — approved).
- General API rate limiting (PRD §10.1, §17.5): per-IP and per-customer limits on auth endpoints (strict), booking creation, and payment initiation; `429` + `Retry-After`. Exact thresholds are **PROPOSAL — approval required** (numbers in §2.1 for OTP; business endpoints to be tuned during load testing, Development Plan Stage 7).
- Repeated auth failures trigger exponential backoff/alerting (**PROPOSAL**).

### 8.4 Input validation & sensitive data

- Strict allow-list validation of every field (types, ranges, enums, string lengths); reject unknown fields (§1.3). Monetary values are decimal strings with two fraction digits; currency is uppercase ISO 4217 (§7.0). Image uploads — if added later — validated by type/size (PRD §17.11); no upload endpoints in v1.
- Responses contain only documented fields: no internal notes, no other customers' data, no Odoo internal fields (`__last_update`, access tokens, etc.).
- Audit log important booking/payment operations (PRD §17.12); never log OTPs, tokens, device tokens, or payment credentials (PRD §17.16).

### 8.5 CSRF & webhook security

- The customer API is bearer-token based (no ambient cookie auth for API calls), so classic CSRF does not apply to `/api/v1/` calls; any cookie-session web pages (Odoo backend/portal) keep Odoo's stock CSRF behaviour unchanged. **Do not** add cookie-authenticated mutating API routes.
- Webhooks: opaque per-business route token is only a routing hint; resolve server-side to business, account, environment and active/accepted secret before trusting payload. Verify exact raw-body signature with that account's secret in constant time; no fallback across business/account/environment. Replay/idempotency, durable-acceptance acknowledgement, signed-unbound quarantine limits/retention and worker lease recovery follow §7.5. Invalid signature/unknown route/account returns `400`, stores no raw body and emits bounded telemetry only; a validly signed malformed/unmatched event is durably quarantined/recorded before `200` (or `503` if durable acceptance fails), never acknowledged without durable acceptance. Providers' callback URLs are server-to-server only; never use provider-code-only lookup (PRD §9.7).
- Payment secrets (Razorpay key secret, webhook secret) are per-business and per-environment, encrypted/isolated and never plaintext `ir.config_parameter`, returned by any endpoint, or logged. Rotation: new credential → verify → activate → overlap → retire; default webhook-secret overlap 30 days (extended if verified provider retry requirements demand it); emergency revocation supported. Provider retry/rotation behavior remains UNVERIFIED until independently tested.

### 8.6 Transport & platform

- HTTPS mandatory in production (PRD §17.1); `proxy_mode`/TLS termination is a deployment concern (Development Plan Stage 10), not an API change.
- Android first release / iOS later rollout is a client transport concern only: FCM vs APNs device tokens (§6) — API business logic stays platform-independent (PRD §8.2/§21).

### 8.7 Refresh-token signing keys (WP2-D-B)

Refresh tokens are HMAC-signed, opaque, deterministic for a `(session_key, generation)` pair. Two formats:

- **Legacy v1**: `v1.{session_key}.{generation}.{signature}` where `signature = base64url(HMAC-SHA256(legacy_key, "v1.{session_key}.{generation}"))`, unpadded.
- **Versioned v2**: `v2.{kid}.{session_key}.{generation}.{signature}` where `signature = HMAC-SHA256(key_for_kid, "v2.{kid}.{session_key}.{generation}")`. The signing-key identifier (`kid`) is cryptographically bound to the token payload.

**Keyring configuration (environment variables only — never `ir.config_parameter`):**
- `KNK_ABOOK_AUTH_SECRET_KEYS`: comma-separated `kid:base64secret` entries. Each key material decodes to at least 32 bytes (256 bit); `kid` matches `[A-Za-z0-9_-]{3,64}` and is stable and non-secret.
- `KNK_ABOOK_AUTH_ACTIVE_KID`: the `kid` used for new v2 issuance (only when issuance is enabled).
- `KNK_ABOOK_AUTH_LEGACY_V1_KID`: the `kid` used **exclusively** to verify legacy v1 tokens.
- `KNK_ABOOK_AUTH_DISABLED_KIDS`: comma-separated disabled kids (fail closed).
- `KNK_ABOOK_AUTH_V2_ISSUANCE_ENABLED`: `1`/`true` enables v2 issuance; defaults to `false` and must not be enabled in E2 or production.

**Key semantics:**
- **Active key**: signs new v2 tokens only when issuance is explicitly enabled.
- **Previous key**: verifies tokens issued before rotation; never issues new tokens.
- **Disabled key**: cannot verify or issue; fails closed.
- **Retired key**: no longer accepted for verification; sessions using it require reauthentication.
- **Emergency disable**: explicit configuration change; no automatic or hidden behavior; no arbitrary fallback.
- Verification accepts only explicitly configured active/previous keys — never tries all keys, never falls back to an arbitrary secret.
- **Invalid signature, unknown kid, disabled kid, or malformed token never triggers session or refresh-lineage revocation.** Only a cryptographically verified old-generation token meeting the approved replay policy revokes the lineage.

**Safe deployment sequence:**
1. Deploy dual v1/v2 verification with v2 issuance disabled; verify compatibility and monitoring.
2. Configure the keyring and active key.
3. Obtain explicit operational approval before enabling v2 issuance.
4. Keep previous keys available during the compatibility window; retire legacy v1 only after the agreed migration window.

**Rollback:** older code cannot parse v2 tokens, so rollback is not safe after v2 tokens have been issued. Already-issued v2 tokens require the new code (or reauthentication). Do not propose destructive database resets or silent token deletion.

**No production signing keys are generated or activated in this stage; v2 issuance remains disabled by default.**

---

## 9. Open items in this specification

Token lifetimes (access 30 min, refresh 30 days sliding), session lifetimes (idle 30 days, absolute 90 days), the six-session LRU limit, the 60-second refresh grace, signed-generation refresh tokens, OTP validity/attempts/cooldown/thresholds, versioned signing-key rotation, production OTP-disabled behavior, failed-delivery invalidation, the dedicated READ COMMITTED rate-limit cursor, and retry-safe rate-limit consumption are now **approved product-owner decisions** (product owner §7) and are reflected in §2.1, §3, §8 and `DEVELOPMENT_PLAN.md` §15.

The following items remain genuinely unapproved and require separate product-owner sign-off before the stage that depends on them:

- SMS / OTP provider selection and sender identity (no real credentials or provider calls)
- Password-login enablement (`/auth/login`, `/auth/forgot-password`, reset-password)
- Public (unauthenticated) business/service browsing auth (Stage 5)
- Opaque public UUIDs vs integer ids in v1 (pre-launch)
- Multi-business deployment: shared DB + record rules vs separate DBs (assumed shared DB)
- Flutter state management: Riverpod vs Bloc (Stage 8)
- Environment naming/ports (staging DB name, test port, production DB)
- Demo/seed data in module (flagged demo data only, never production)
- **Group E API/contract approval (Gate 2 — APPROVED):** the exact payment endpoints, request/response DTOs, stable error codes, idempotency, failure/ambiguous outcomes, verification test expectations, webhook acknowledgement/malformed-event handling and mobile-client behavior are specified as frozen approved contract text (including the Step 2A correction pass) in §1.6, §5.10 and §7.0–§7.9, approved by the explicit Product Owner engagement record. The contract is frozen/approved, not a candidate, and Gate 2 must not be re-requested. Gate 3 is **PASS** following 2026-12-18 governance acceptance of the combined M0 + E5 baseline (E5 reconciliation executed 2026-12-18). Implementation authorization (Gate 4) is separate and **NOT GRANTED**. E7-A (official public documentation review, 2026-12-18) is complete as desk evidence; account-specific provider runtime behavior (webhook headers/signature canonicalization/event-ID schema, retry/rotation guarantees) remains **UNVERIFIED** until E7-B authorized Test-mode verification and is not invented in this contract.
- **Technical verification (Gate 3 PASS):** M0 pre-implementation architecture/policy/E7-A evidence package (`WP2-E-5_M0_GATE_3_EVIDENCE_CLOSURE_PACKAGE.md`) together with the E5 reconciliation report were accepted by the Product Owner on 2026-12-18 as the formal Gate 3 evidence baseline (evidence acceptance only; see `WP2-E-5_M0_E5_COMBINED_GOVERNANCE_ACCEPTANCE_AND_GATE_3_FINAL_VERDICT.md`). Implementation and isolated runtime tests have not been run; E7-B test-mode runtime verification is not started. Provider runtime guarantees remain **UNVERIFIED** until E7-B evidence exists. Tracked items: Razorpay receipt idempotency; provider lookup completeness/pagination/consistency/negative-result semantics; timeout/lost-response recovery; webhook header/signature/event-schema/retry/rotation/duplicate/503 handling; native Odoo payment lifecycle compatibility; locking/concurrency; durable outbox crash recovery; business/account/environment isolation; API DTO/error implementation completeness; isolated runtime tests.
- **Legacy payment migration mapping:** how existing `advance_payment_type` (`percentage`/`fixed`) values and historical `partially_paid` records map forward (PRD §9.9) — requires technical review; no mapping is invented here.

The 24-hour booking idempotency retention was approved in STEP 9D-C. The payment policy, two payment options, booking/payment status independence, Mark as Paid transition rules, Razorpay Option A architecture, 10-minute configurable hold default and SaaS/no-commission isolation are **approved final decisions** (PRD §9, WP2-E-5-E3). Group E product decisions D1–D20 are approved in the Product Owner decision document and reconciled here; API/contract approval, technical verification and implementation authorization remain separate gates. No item here overrides the PRD; where the PRD is silent, the item is labelled rather than presented as a requirement.
