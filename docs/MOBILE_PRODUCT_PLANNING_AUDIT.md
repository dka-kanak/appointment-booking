# Phase 1 — Mobile Product Planning Audit
## Appointment Booking Android Application (Flutter + Dart / Odoo 20 Backend)

> **Audit Mode:** Strictly read-only planning and documentation audit. No repository files, database state, packages, or backend code were modified.
> **Storage Location Note:** Per Section 16 ("Do not create the report directly in the repository… Prepare the report outside the repository"), this report is delivered as an artifact outside `/Users/kanak/workspace/appointment-booking`. Copy to `docs/MOBILE_PRODUCT_PLANNING_AUDIT.md` only after explicit Product Owner review and approval.
> **Date:** 2026-12-24
> **Repository:** `/Users/kanak/workspace/appointment-booking`
> **Branch / HEAD:** `main` @ `de2eba64229606f9d08669c092f6372ee7e2dbba` (`[IMP]updated all files commited`)

---

## 1. Executive Summary

| Dimension | Readiness Assessment | Evidence Summary |
|---|---|---|
| **Customer Android MVP readiness** | **CONDITIONALLY READY FOR PHASE 2 DESIGN; NOT READY FOR UNBLOCKED FLUTTER CODING** | Core REST APIs for OTP auth, catalog reads, availability, booking CRUD, cancel/reschedule, devices, and in-app notifications are implemented in `odoo/knk_appointment_booking/controllers/`. However: (a) **Gate A contract-remediation tests from commit `de2eba6` have NOT been executed against a DB** (`docs/m5_progress.md:128-130`); (b) **live OTP/SMS delivery is disabled** (fails closed `503 OTP_DELIVERY_UNAVAILABLE` outside isolated test DB mock); (c) **real FCM push transport is unimplemented** (only `mock_send_push()` exists with legacy hardcoded `provider='apns'`); (d) **no API exposes custom booking questions** (`appointment.question`); (e) **public `/web/image/...` access is unverified**; (f) **`POST /api/v1/auth/refresh` has a server-side TTL defect** (issues 30-day access tokens while advertising `1800`s); (g) **`GET /api/v1/services` requires `business_id`**, blocking cross-business Explore search; and (h) **Online Payment (Razorpay) is fail-closed** pending E7-B. |
| **Owner Android readiness** | **NOT READY — BLOCKED (NO APIS, NO MOBILE AUTH, UNAPPROVED PRD SCOPE)** | `docs/PRD.md:2607` classifies the Business Owner mobile app as **Version 2+ Future Enhancement**. Zero Owner REST APIs exist under `/api/v1/`. Mobile auth (`appointment.auth.session`) represents `res.partner` customers only and grants no Odoo internal user access (`docs/API_SPECIFICATION.md:221-223`). |
| **Manager Android readiness** | **NOT READY — BLOCKED (NO APIS, NO MOBILE AUTH, NO OWNER/MANAGER ROLE SEPARATION)** | Backend defines only two custom Odoo groups: `group_appointment_user` (read-only) and `group_appointment_manager` (CRU on assigned businesses) — **there is no separate Owner vs Manager group or permission model**. Zero Manager REST APIs exist under `/api/v1/`. |
| **Overall mobile planning readiness** | **PLANNING COMPLETE WITH OPEN PO DECISIONS** | Customer Android MVP scope can proceed to UI/UX planning and screen-level design review once the Product Owner resolves the listed open decisions (particularly first-release payment scope `D-T0-19-A`, Gate 4 status reconciliation `D-T0-20-C`, SMS/OTP provider, design tokens, and whether Owner/Manager mobile is deferred as PRD specifies). |

### Major Blockers

1. **Governance / release-scope contradiction:** `docs/T0_FIRST_RELEASE_DECISION_PACKAGE_DRAFT_R1.md` (Pay-at-Business-only first release `D-T0-19-A`, three-gate sequencing `D-T0-18-A`, fresh Gate 4 instrument `D-T0-20-C`) is **unsigned** (`§B.8` blank). Meanwhile `docs/PRD.md:2589` still requires both Online and Pay at Business for MVP.
2. **Unverified Gate A backend contract changes:** Commit `de2eba6` modified 17 core addon files (envelopes, error codes, PUT/PATCH profile, device rotation, DTOs) and explicitly records **"DB-backed Odoo tests NOT executed"** (`docs/m5_progress.md:129-130`).
3. **Production OTP & Push disabled:** No real SMS provider is selected (`503 OTP_DELIVERY_UNAVAILABLE` in production), and no real FCM transport exists (mock-only, with legacy `provider='apns'` hardcoded in delivery service).
4. **Refresh-issued access token TTL bug:** `appointment_session_service.py:224-226` issues refreshed access tokens with `SESSION_IDLE_TIMEOUT_SECONDS` (**30 days**) while `auth_controller.py:234` returns `access_expires_in_seconds: 1800` (**30 minutes**).
5. **Missing Customer API capabilities:** No endpoint to fetch custom `appointment.question` records; `GET /api/v1/services` mandates `business_id`; no `GET /api/v1/devices` or session-list endpoint; `business.category`, `opening_hours`, `closing_hours`, `staff.specialization`, `staff.experience_years`, and `booking.rescheduled_from_id` are hardcoded `None`; `booking_dto.payment_reference` and `reconciliation_required` are hardcoded `None`/`False`.
6. **Online Payment (Razorpay) fail-closed:** `knk_appointment_booking_payment/models/appointment_business.py:164-174` forces `_is_razorpay_test_mode_verified()` to return `False` until separately authorized **E7-B** test-mode verification completes.
7. **Zero Owner / Manager mobile backend:** No REST APIs, no internal-user mobile token architecture, and no Owner-vs-Manager RBAC distinction.

### Recommended Order of Development

1. **Close PO governance & contract sign-off:** Resolve `T0` package signature (`D-T0-18-A`, `D-T0-19-A`, `D-T0-20-C`), reconcile `PRD.md`/`API_SPECIFICATION.md`/`DEVELOPMENT_PLAN.md` Gate 4 wording, and decide whether Owner/Manager mobile modes stay deferred (per PRD §23) or get a separate Phase 2 backend/API spec.
2. **Verify & fix Customer backend baseline (isolated DB, separately approved):** Fix the refresh access-token TTL bug, run Gate A DB-backed HttpCase tests, verify public `/web/image/...` access, decide on `GET` custom booking questions endpoint and optional `business_id` on `/services`, and replace hardcoded `provider='apns'` with platform-aware FCM dispatch.
3. **Design approval (before Gemini UI generation / Flutter scaffolding):** Approve brand assets, final color palette, typography, accessibility baseline, and Customer-first screen inventory (`COM-xx` + `CUS-xx`).
4. **Customer Android MVP (Pay at Business first, if `D-T0-19-A` is signed):** Scaffold Flutter project targeting Android only (physical device over USB on M2/8 GB), integrate auth/catalog/availability/booking/cancel/reschedule/notifications/profile.
5. **External integrations (separately gated):** Approved SMS/OTP provider + real FCM credentials/end-to-end physical-device push testing.
6. **Online Payment (Razorpay) mobile checkout (post-E7-B):** Enable only after E7-B passes, `_is_razorpay_test_mode_verified()` reflects verified business state, and `booking_dto.payment_reference` / `reconciliation_required` resolve from durable intents.
7. **Separate backend + mobile architecture track for Owner/Manager:** Only after designing Owner/Manager RBAC separation, internal-user mobile auth, and dedicated `/api/v1/owner/...` / `/api/v1/manager/...` endpoints.

*(No fabricated percentage of completion is reported.)*

---

## 2. Repository Baseline and Git Status

- **Repository path:** `/Users/kanak/workspace/appointment-booking`
- **Initial branch:** `main...origin/main [ahead 21]`
- **Initial HEAD:** `de2eba64229606f9d08669c092f6372ee7e2dbba` (`[IMP]updated all files commited`)
- **Initial working tree status:** Clean (no modified or untracked files reported by `git status --short --branch`).
- **Recent relevant commits:**
  - `de2eba6` — `[IMP]updated all files commited` (includes `docs/T0_FIRST_RELEASE_DECISION_PACKAGE_DRAFT_R1.md`, `docs/m5_progress.md`, core API Gate A contract remediation across 17 files, and M5 reconciliation additions in `knk_appointment_booking_payment`)
  - `211c578` — `chore(tools): checkpoint local Odoo launcher and ignore local environment state`
  - `b1de41e` — `docs: checkpoint WP2-E-5 Gate 4 and M3 program records`
  - `8dc5352` — `feat(booking): verified online-payment truth transition and OTP test delivery fixture`
  - `9329f04` — `docs: align roadmap to Flutter Android-first and record Gate 4 approval`
- **Mobile directory state:** `./mobile/` contains only `.gitkeep` — **zero Flutter/Dart source code exists**.
- **Brand/image/font assets:** Zero `.png`, `.jpg`, `.svg`, `.webp`, `.ttf`, or `.otf` files exist outside `.venv-odoo20/` and `.git/`.
- **Deleted `docs.zip`:** Not assumed to exist and not referenced.

---

## 3. Authoritative Document Review & Contradictions

### 3.1 Documents Inspected

| Document | Role | Key Takeaways |
|---|---|---|
| `docs/PRD.md` (2,769 lines) | Authoritative product requirements | Android-first Flutter MVP, iOS deferred (§Roadmap, §21); Customer app (§5–6); Odoo backend for Owner/Manager/Staff (§4, §13); Final payment policy (§9); Owner mobile app explicitly **Version 2+ Future** (§23, line 2607). |
| `docs/API_SPECIFICATION.md` (953 lines) | v1 REST contract (`/api/v1/`) | Standard `{data, meta}` / `{error, meta}` envelopes (§1.4–1.5); OTP+token auth (§2–3); catalog/availability/booking (§4–5); devices/notifications (§6); frozen payment contract (§7, Gate 2 APPROVED); **no Owner/Manager endpoints**. |
| `docs/DEVELOPMENT_PLAN.md` (359 lines) | Delivery sequencing | Stages 1–11 mapping internal phases 1–7 and Android Rollout 1 (§1); Stage 6 split notifications vs §16 payment stages A–F; open decisions (§15). |
| `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md` (222 lines) | D1–D20 & gate register | D1–D20 APPROVED; Gate 1–3 APPROVED/PASS; Gate 4 marked **APPROVED WITH CONDITIONS**. |
| `WP2-E-5_GATE_4_IMPLEMENTATION_AUTHORIZATION_PACKAGE.md` (253 lines) | Gate 4 request package | Requests bounded M2–M5 local/mocked scope; framed as **NOT GRANTED** until signed. |
| `WP2-E-5_M3_CLOSURE_RECORD.md` (45 lines) | M3 closure | `CLOSED — WITH LIMITATIONS` (mock scope; Run14/18/19). |
| `WP2-E-5_M4_CLOSURE_RECORD.md` (36 lines) | M4 closure | `COMPLETE — PASS` (mock scope; Run25–27; closes both M3 limitations). |
| `docs/m5_progress.md` (133 lines) | M5 + Gate A progress | M5 Final PO Closure `COMPLETE WITH LIMITATIONS` (2026-12-23; Run30/31); Gate A contract remediation coded, **DB-backed tests NOT executed**. |
| `docs/T0_FIRST_RELEASE_DECISION_PACKAGE_DRAFT_R1.md` (157 lines) | Draft PO package (unsigned) | Records selections `D-T0-18-A`, `D-T0-19-A` (Pay-at-Business-only first release), `D-T0-20-C` (fresh Gate 4 instrument). **Status: PROPOSED — AWAITING PO SIGNATURE** (`§B.8` blank). |

### 3.2 Contradictions Between Documents and/or Source Code

| # | Contradiction | Document Claim | Actual Code / Competing Record | Impact |
|---|---|---|---|---|
| C1 | **Gate 4 authorization status** | `PRD.md:2010`, `API_SPECIFICATION.md:3,115,947`, `DEVELOPMENT_PLAN.md:274,280`, `WP2-E-5_GATE_4_IMPLEMENTATION_AUTHORIZATION_PACKAGE.md:13,22` state Gate 4 = **NOT GRANTED**. | `WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md:12,23` (from commit `9329f04`) states **APPROVED WITH CONDITIONS**. `T0_FIRST_RELEASE_DECISION_PACKAGE_DRAFT_R1.md:34-43` marks it **contested / NOT GRANTED for new work** until §B.8 is signed. M2–M5 code is already committed on `main`. | Governance ambiguity before any new payment/mobile work. |
| C2 | **First-release payment scope** | `PRD.md:2589` (§22 MVP criteria) requires **both** Online Payment (Razorpay) and Pay at Business end-to-end. | `T0_FIRST_RELEASE_DECISION_PACKAGE_DRAFT_R1.md:21` selects `D-T0-19-A` (**Pay-at-Business only**, unsigned), and `knk_appointment_booking_payment/models/appointment_business.py:164-174` hard-codes `_is_razorpay_test_mode_verified() -> False`. | Blocks locking MVP booking/payment screens until PO signs §B.8 / amends PRD §22. |
| C3 | **Owner/Manager mobile app scope** | Current prompt explores ONE Flutter app with Customer, Business Owner, and Manager roles. | `PRD.md:2607` (§23) lists "Business owner mobile application" as **Version 2+ Future**. `API_SPECIFICATION.md:221-223` explicitly prohibits issuing mobile tokens to Owner/Manager/Staff. | Major scope expansion if Owner/Manager mobile is pulled into Release 1; zero backend exists. |
| C4 | **iOS vs Android rollout wording** | `PRD.md` & `API_SPECIFICATION.md` state Android-first / iOS later. | `WP2-E-5_M3_CLOSURE_RECORD.md:37` still says "iOS Rollout 1 / Android Rollout 2 per PRD §21"; `appointment_notification_delivery_service.py:225,250,277,302,327` hardcodes `provider='apns'`. | Stale docs & wrong push transport provider string for Android. |
| C5 | **Refresh-issued access token TTL** | `API_SPECIFICATION.md:190` & `auth_controller.py:42,234` specify/report **30 minutes (1800s)**. | `appointment_session_service.py:224-226` calls `session._issue_access_token(SESSION_IDLE_TIMEOUT_SECONDS, ...)` — **30 days (2,592,000s)** server-side TTL on refresh! | **Security & contract defect:** refreshed access tokens stay valid 1,440× longer than advertised. |
| C6 | **Access-token `TOKEN_EXPIRED` error code** | `API_SPECIFICATION.md:72,101` lists `401 TOKEN_EXPIRED` for expired access tokens ("client must refresh once"). | `api_base.py:135-146` always returns `401 UNAUTHENTICATED` for missing/invalid/expired/revoked access tokens. Only `/auth/refresh` returns `TOKEN_EXPIRED`. | Mobile interceptor cannot distinguish expired access token from revoked/invalid token via `error.code`. |
| C7 | **`POST /api/v1/auth/request-otp` & availability envelopes** | `API_SPECIFICATION.md:261-263,418-420,450` show `{"success": true, "message": "...", "data": {...}}` in illustrative examples. | Actual `auth_controller.py:86-87` and `availability_controller.py:160-163,275-279` return clean standard `{"data": {...}, "meta": {"request_id": "..."}}`. | Doc examples contradict §1.4 and actual implementation. |
| C8 | **`answers` payload schema on booking create** | `API_SPECIFICATION.md:477-479` proposes typed fields (`text_value`, `selection_value`, `boolean_value`). | `booking_controller.py:359-381` requires canonical `[{"question_id": ..., "value": ...}]` and rejects other forms with `422`. | Client serialization mismatch if following API_SPEC example. |
| C9 | **`POST /api/v1/devices` platform & response** | `API_SPECIFICATION.md:579-580` proposes rejecting `ios` until iOS ships and returning `{device_id, platform}`. | `device_controller.py:37,125-128` accepts `{'android', 'ios'}` and returns `{'device_id', 'platform', 'registered'}`. | Minor contract mismatch. |
| C10 | **`GET /api/v1/services` `business_id` requirement** | `API_SPECIFICATION.md:394` says "`business_id` required unless valid `category` name filter present". | `service_controller.py` relaxed: `business_id` optional with `category` name; `category_id` still requires `business_id`; `category`+`category_id` → 422. | Cross-business service search enabled on Explore screen via category name filter. |
| C11 | **Undocumented implemented endpoints** | `API_SPECIFICATION.md` omits `GET /api/v1/staff`, `GET /api/v1/staff/{id}`, and `GET /api/v1/notifications/{id}`. | Implemented in `staff_controller.py:57,110` and `notification_controller.py:121`. | Spec drift; clients need authoritative contract status for these routes. |
| C12 | **Booking DTO `payment_reference` / `reconciliation_required` / `rescheduled_from_id`** | `API_SPECIFICATION.md:522-565` defines them as live server-derived fields. | `booking_controller.py:153-157,170,211-215,228` hardcodes `'payment_reference': None`, `'reconciliation_required': False`, `'rescheduled_from_id': None`. `appointment_booking.py:61` notes `rescheduled_from_id` is not stored. | Online payment recovery from booking detail cannot work until D-T0-11 intent resolver is implemented. |
| C13 | **Owner vs Manager roles** | Prompt & `PRD.md:13.2` say "Business Owner / Manager". | `security.xml` & `ir.access.csv` define only `group_appointment_user` (read) and `group_appointment_manager` (CRU on `manager_user_ids`), plus `base.group_system`. No `owner` group/field exists. | Owner and Manager are indistinguishable in backend RBAC. |
| C14 | **Payment module `manifest` & `Odoo` backend views** | `PRD.md:3.2` suggests `contacts, calendar, resource, mail, website, portal` + dashboard/KPIs/charts/calendar/reports. | `knk_appointment_booking/__manifest__.py:20-24` depends only on `base, resource, mail`. `views/` has **only `list,form`** views — no dashboard, KPIs, charts, calendar, pivot, graph, or `report/` directory. | Backend management UI from PRD §4.1, §4.8, §15 is not yet built. |
| C15 | **Internal exception mapping** | `API_SPECIFICATION.md:67-105` defines `VALIDATION_ERROR` (422), `FORBIDDEN` (403), etc. | `api_base.py:217-219` maps generic `AccessError`/`ValidationError` to `400 INVALID_REQUEST`. | Minor error-code inconsistency for unexpected model-level validation errors. |
| C16 | **Conditional password login routes** | `API_SPECIFICATION.md:214,321` states `/auth/login` and `/auth/forgot-password` return `404` when disabled. | Routes are omitted entirely from `auth_controller.py` (implicit Odoo 404 HTML/default rather than structured JSON `{error, meta}`). | Mobile client shouldn't rely on JSON error envelope for disabled password routes. |

---

## 4. Current Backend Capability Assessment

Status taxonomy: **IMPLEMENTED & TESTED** (evidence on isolated DB) · **IMPLEMENTED — TEST PENDING** (changed in `de2eba6`, Gate A DB tests not run) · **PARTIALLY IMPLEMENTED** · **PLANNED / CONTRACT ONLY** · **UNAVAILABLE**.

| Backend Domain | Module / File | Status | Notes / Verification Evidence |
|---|---|---|---|
| Business / Category / Service / Staff models & ACLs | `knk_appointment_booking/models/`, `security/` | **IMPLEMENTED & TESTED** | Core regression Run31: 795/795 methods passed (0 skips) prior to `de2eba6` Gate A edits. |
| Availability engine & atomic double-booking protection | `appointment_availability.py`, `appointment_booking.py`, `booking_service.py` | **IMPLEMENTED & TESTED** | `_reserve_atomic`, `_reschedule_atomic`, 24h `appointment.idempotency.request`. |
| OTP auth & versioned refresh-token keyring | `auth_controller.py`, `appointment_otp_service.py`, `appointment_session_service.py`, `auth_security.py` | **PARTIALLY IMPLEMENTED / TEST PENDING** | Logic complete; Gate A envelope/validation changes in `de2eba6` **not DB-tested**; live SMS delivery **disabled** (mock test-DB only); **refresh access-token TTL bug** (`appointment_session_service.py:225`). |
| Customer profile (`GET`/`PUT`/`PATCH /customers/me`) | `auth_controller.py:318-413` | **IMPLEMENTED — TEST PENDING** | PUT=full, PATCH=partial updated in `de2eba6`; DB HttpCase tests not yet executed. |
| Catalog public read APIs (`businesses`, `categories`, `services`, `staff`) | `business_controller.py`, `category_controller.py`, `service_controller.py`, `staff_controller.py`, `category_aggregate_controller.py` | **IMPLEMENTED / TESTED** | Aggregate `GET /api/v1/categories` added; `GET /services` category name filter added; `business_id` optional with category; `business_name` additive DTO field. Null-stubbed fields: `business.category`, `opening_hours`, `closing_hours`, `staff.specialization`, `staff.experience_years`. `GET /services` category_id still requires `business_id`. `/web/image/...` public reachability **unverified**. |
| Custom booking questions read API | `appointment_question.py` (model only) | **UNAVAILABLE** | Model + Odoo view exist; `POST /bookings` accepts `answers`, but **no read endpoint exists** to fetch questions for a service/business. |
| Availability APIs (`dates`, `slots`, `validate`) | `availability_controller.py` | **IMPLEMENTED & TESTED** | Public read-only; returns business timezone; `{data, meta}` envelope. |
| Booking lifecycle APIs (`POST/GET /bookings`, `detail`, `cancel`, `reschedule`) | `booking_controller.py` | **IMPLEMENTED — TEST PENDING** | Gate A edits in `de2eba6` not DB-tested; `booking_source='android'` server-derived; `payment_reference`/`reconciliation_required`/`rescheduled_from_id` hardcoded `None`/`False`. |
| Device token management (`POST`, `PUT`/`PATCH`, `DELETE /devices`) | `device_controller.py`, `appointment_device.py`, `appointment_device_service.py` | **IMPLEMENTED — TEST PENDING** | AES-GCM encrypted (`KNK_ABOOK_DEVICE_TOKEN_SECRET`). Rotation wired into `PUT`/`PATCH` in `de2eba6` (not DB-tested). **No `GET /devices` list endpoint.** |
| In-app notifications (`list`, `detail`, `read`, `read-all`) & reminder cron | `notification_controller.py`, `appointment_notification*.py`, `data/ir_cron.xml` | **IMPLEMENTED — TEST PENDING** | Gate A DTO changes not DB-tested. Reminder cron (15 min) & delivery cron (5 min) exist. |
| Push notification delivery (FCM) | `appointment_notification_delivery_service.py` | **UNAVAILABLE (MOCK ONLY)** | Only `mock_send_push()` exists (line 178); **hardcoded `provider='apns'`** (lines 225–327). No Firebase Admin / HTTP v1 FCM adapter. |
| Pay at Business + Mark as Paid (Odoo internal) | `appointment_booking.py:824-916`, `views/booking_views.xml:40-44` | **IMPLEMENTED & TESTED** | Confirm dialog `"Have you received the payment?"`, row lock, idempotent, audited (`paid_confirmed_by_id`/`at`), `group_appointment_manager` or `base.group_system` only. |
| Online Payment (Razorpay Option A, mock scope) | `knk_appointment_booking_payment/` | **PARTIALLY IMPLEMENTED (FAIL-CLOSED)** | No stock `payment_razorpay` dependency verified. Durable intents, webhook route/dedup/quarantine, M4 native guards, M5 6-disposition reconciliation audit verified with **mocks** (Run25–31; pure suite 181 OK). **E7-B NOT STARTED**; `_is_razorpay_test_mode_verified()` always returns `False`; no live/test-mode Razorpay calls. |
| Tax & discount calculation engine | `appointment_booking.py:217-221,327-328` | **UNAVAILABLE** | Fields exist (default `0.0`); help text explicitly says *"no discount/tax engine is implemented"*. |
| Odoo Dashboard, KPIs, Charts, Calendar, Reports, Reschedule Wizard | `knk_appointment_booking/views/` | **UNAVAILABLE** | Only `list,form` views exist; no `report/` or `wizard/` directory. |
| Owner / Manager / Staff REST APIs | None | **UNAVAILABLE** | Zero endpoints under `/api/v1/`. Only Odoo web backend views + `credential_submission.py` (`auth="user"`, `csrf=True`). |
| Saved Businesses / Ratings & Reviews / Offers & Banners | None | **UNAVAILABLE** | PRD §5.6 mentions promotional banner & rating; §5.15 mentions Saved Businesses; §23 puts ratings/favorites in V2+. Zero backend models/APIs. |

---

## 5. Customer Workflow Inventory

Each workflow verified against `docs/PRD.md`, `docs/API_SPECIFICATION.md`, and source code.

| # | Workflow | PRD Required? | API Endpoint(s) | Backend Exists? | Auth Required | Key Request / Response Data | Errors / Edge Cases | Backend Limitation |
|---|---|---|---|---|---|---|---|---|
| 1 | App launch & splash | Yes (PRD §5.3) | `GET /api/v1/customers/me` (session check) + local onboarding flag | Yes | Bearer token (if stored) | Resp: `{id, name, mobile_number, email}` | 401 → refresh or route to Login; offline/network retry | Cannot tell expired vs revoked access token via `error.code` (`UNAUTHENTICATED` only). |
| 2 | Onboarding | Yes (PRD §5.4) | None (client-only 4-screen intro) | N/A | Public | Local flag: `onboarding_completed` | Show only on first launch / Skip / Get Started | None. |
| 3 | Login (OTP) | Yes (PRD §5.5) | `POST /auth/request-otp`, `POST /auth/verify-otp` | Yes | Public | Req: `{mobile_number}` then `{mobile_number, otp, name?}`. Resp: tokens + `customer` | `401 OTP_INVALID/EXPIRED/ATTEMPTS_EXCEEDED`, `429 RATE_LIMITED` (30s cooldown, 5/10m mobile, 10/10m IP), `503 OTP_DELIVERY_UNAVAILABLE` | **Production SMS delivery disabled.** E.164 normalization required. No `password` login. |
| 4 | Registration | Yes (PRD §5.5 — folded into verify-otp) | `POST /auth/verify-otp` (with `name`) | Yes | Public | Req: `{mobile_number, otp, name}` | `422 VALIDATION_ERROR` if new customer omits `name` | No separate `/auth/register`; client must handle "new user needs name" UX (see gap G-D4). |
| 5 | Forgot / Reset Password | Conditional (PRD §5.5; deferred while OTP-only) | `/auth/login`, `/auth/forgot-password` (not implemented) | **No** | Public | N/A | Hidden/unreachable when OTP-only (`API_SPEC §2.1`) | No `/auth/reset-password` endpoint. |
| 6 | OTP Verification | Yes (PRD §5.5) | `POST /auth/verify-otp` | Yes | Public | 300s expiry, max 5 wrong attempts (locks on 5th) | `401 OTP_INVALID/EXPIRED/ATTEMPTS_EXCEEDED`, `429` | Mock delivery only in isolated test DB; real SMS provider undecided. |
| 7 | Customer profile (view/edit) | Yes (PRD §5.15) | `GET/PUT/PATCH /customers/me` | Yes | Bearer token | `PUT` requires both `name` & `email` (nullable); `PATCH` partial | `401`, `422 VALIDATION_ERROR` (cannot change `mobile_number`) | No profile photo field/upload; no account deletion endpoint; Gate A changes not DB-tested. |
| 8 | Business discovery / Home | Yes (PRD §5.6–5.7) | `GET /businesses`, `GET /categories` (aggregate), `GET /businesses/{id}/categories`, `GET /services`, `GET /bookings?status_group=upcoming` | IMPLEMENTED | Public (catalog) / Bearer (upcoming) | `search`, `category`, `limit`, `offset`, `sort`, `order` | `422` bad params; empty search | **Home horizontal category slider added; cross-business category discovery via `GET /categories`; `category` filter no longer no-op on `GET /businesses`; `GET /services` category name filter supported.** |
| 9 | Business details | Yes (PRD §5.7) | `GET /businesses/{id}`, `GET /businesses/{id}/categories`, `GET /businesses/{id}/services` | IMPLEMENTED | Public | Address, policies, `payment_options`, `timezone`, `currency`, contact, `google_maps_url` | `404 NOT_FOUND` if inactive/disabled | `category`, `opening_hours`, `closing_hours` always `null`. Public `/web/image/...` unverified. Per-business category chips unchanged. |
| 10 | Service listing & selection | Yes (PRD §5.7–5.8) | `GET /businesses/{id}/services`, `GET /services?business_id=...`, `GET /services/{id}` | Yes | Public | `duration_minutes`, `price` (decimal str), `currency`, buffers, `slot_interval_minutes`, `payment_options`, `location` | `404 NOT_FOUND`, `422` missing `business_id` | No multi-image gallery (single `image_url`); no price-range filter; no global service search. |
| 11 | Staff listing & selection | Yes (PRD §5.9) | `GET /services/{id}/staff`, `GET /staff`, `GET /staff/{id}` | Partial | Public | `id`, `name`, `profile_image_url`, `description`, `booking_enabled` | `404 NOT_FOUND`; omit `staff_id` = Any Available Staff | `specialization` & `experience_years` always `null`. No live availability badge inside staff list. |
| 12 | Availability & time-slot selection | Yes (PRD §5.10) | `GET /availability/dates`, `GET /availability/slots`, `POST /availability/validate` | Yes | Public | `business_id`, `service_id`, `staff_id?`, `date` (`YYYY-MM-DD`), `start_time` (`HH:MM`); resp includes `timezone` | Past/closed/leave → empty or `available: false, reason`; validate always `200` | Indicative only — never guaranteed until transactional booking create. |
| 13 | Custom booking questions | Yes (PRD §4.7, §5.11, §11.5) | **Missing read API**; write via `POST /bookings` `answers` | **Partial (write only)** | Bearer (on create) | Create accepts `answers: [{question_id, value}]` | Cannot render business-configured required questions before booking! | **BLOCKER if any business defines required `appointment.question` rows.** |
| 14 | Booking creation & summary | Yes (PRD §5.11, §6) | `POST /bookings` (+ `Idempotency-Key` header) | Yes | Bearer token | `business_id`, `service_id`, `staff_id?`, `appointment_date`, `start_time`, `payment_option?`, `customer_notes?`, `answers?` | `201` new / `200` replay; `409 SLOT_UNAVAILABLE/BOOKING_CONFLICT/IDEMPOTENCY_*`; `422 PAYMENT_REQUIRED/PAYMENT_OPTION_NOT_AVAILABLE/VALIDATION_ERROR` | No tax/discount engine; Booking DTO omits `service_price`/`discount`/`tax_amount` breakdown; `payment_option: "online"` currently unavailable. |
| 15 | Booking confirmation / success | Yes (PRD §5.12) | Response from `POST /bookings` (or `POST /payments/verify` for online) | Yes | Bearer token | Full Booking DTO (`booking_number`, `status`, `payment_status`, local times + `timezone`) | Only show success after server returns booking | "Add to Calendar" is client-side Android intent (no API needed). |
| 16 | Appointment list (My Bookings) | Yes (PRD §5.13) | `GET /bookings` (`status_group=upcoming\|past`, `status`, `limit`, `offset`) | Yes | Bearer token | Array of Booking DTOs + pagination `meta` | `401`, `422` invalid `status_group` | PRD §5.13 tabs are Upcoming/Completed/Cancelled; API supports `status_group=upcoming\|past` or single `status` (e.g., `completed`, `cancelled`). List DTO lacks `service_image_url` (contrary to `API_SPEC §5.5`). |
| 17 | Appointment details | Yes (PRD §5.14) | `GET /bookings/{id}` | Yes | Bearer token (own only) | Booking DTO + `answers` | `404 BOOKING_NOT_FOUND` (existence-hiding) | `payment_reference`, `reconciliation_required`, `rescheduled_from_id` hardcoded `null`/`false`; lacks business phone/address/maps URL directly in DTO (requires extra `GET /businesses/{id}`). |
| 18 | Cancellation | Yes (PRD §7.1) | `POST /bookings/{id}/cancel` | Yes | Bearer token (own only) | Req: `{reason}` (non-empty mandatory). Resp: updated Booking DTO | Allowed: `pending_payment` (active/expired), `pending_confirmation`, `confirmed`. Idempotent repeat. `422 CANCELLATION_DEADLINE_PASSED/VALIDATION_ERROR`, `404` | No automatic refunds. Policy check uses server rules. |
| 19 | Rescheduling | Yes (PRD §7.2) | `POST /bookings/{id}/reschedule` | Yes | Bearer token (own only) | Req: `{appointment_date, start_time, staff_id?}`. Resp: updated Booking DTO | Allowed: `confirmed`, `pending_confirmation`. Prohibited: `pending_payment`, `draft`, terminal states. `409 SLOT_UNAVAILABLE`, `422 RESCHEDULE_NOT_ALLOWED` | Same record updated atomically; `rescheduled_from_id` always `null`. |
| 20 | Online payment (Razorpay) | Yes in PRD §9 / Deferred in draft `D-T0-19-A` | `POST /payments/initiate`, `GET /payments/{ref}`, `POST /payments/verify` | **Fail-closed (mocked only)** | Bearer token (`Idempotency-Key` on initiate/verify) | `booking_id` / 4-field verify body → Payment DTO | `201`, `202` (`outcome_unknown`), `200`, `409 PAYMENT_IN_PROGRESS/BINDING_CONFLICT/HOLD_EXPIRED/RECONCILIATION_REQUIRED`, `422 PAYMENT_NOT_VERIFIABLE` | **`_is_razorpay_test_mode_verified()` always `False`; E7-B not started; `booking_dto.payment_reference` hardcoded `null`.** |
| 21 | Device / session management | Partial (push registration in API_SPEC §6.1–6.3; multi-device logout in §3.5) | `POST /devices`, `PUT/PATCH /devices/{id}`, `DELETE /devices/{id}`, `POST /auth/logout-all` | Partial | Bearer token | `platform`, `device_token`, `device_name`, `app_version` | `409 DEVICE_TOKEN_CONFLICT`, `404 DEVICE_NOT_FOUND`, `422`, `500` if `KNK_ABOOK_DEVICE_TOKEN_SECRET` missing | **No `GET /devices` or `GET /auth/sessions` endpoint** to show active devices/sessions list! |
| 22 | Notifications | Yes (PRD §8, §5.2, §5.15) | `GET /notifications`, `GET /notifications/{id}`, `POST /notifications/{id}/read`, `POST /notifications/read-all` | Partial (in-app Yes; push Mock) | Bearer token | `unread_only`, `limit`, `offset`; resp item: `id, type, title, body, is_read, scheduled_datetime, created_at, booking_id, booking_number` | `404 NOTIFICATION_NOT_FOUND` (own only) | **No live FCM push transport** (`mock_send_push`, hardcoded `provider='apns'`). No customer notification preference API (`PRD §8.4`). |
| 23 | Settings | Implied (PRD §5.15: notifications, help, privacy, terms, logout) | Policies via `GET /businesses/{id}` | Partial | Public / Bearer | Business `terms_and_conditions`, `privacy_policy` | No platform-wide Terms/Privacy/Support endpoint | No notification-preferences API, no language-setting API, no help/support ticket API. |
| 24 | Logout / Logout all | Yes (PRD §5.15, API_SPEC §3.4–3.5) | `DELETE /devices/{id}` + `POST /auth/logout` or `POST /auth/logout-all` | Yes | Bearer token | Body: `{}` → `data: {}` | Revokes session/all sessions server-side | Client should deregister device before revoking token on single-device logout. |

---

## 6. Owner Workflow Inventory

> **Scope Warning:** `docs/PRD.md:2607` (§23) explicitly categorizes **Business Owner mobile application** as **Version 2+ Future Enhancement**. The table below evaluates backend readiness strictly as an investigation — **none of these are authorized mobile Release 1 features**.

| Potential Owner Area | Documented Requirements | Existing Odoo Backend? | Mobile REST API? | Authorization Model | Readiness / Status |
|---|---|---|---|---|---|
| Owner dashboard (KPIs, charts, today's list) | PRD §4.1 (Odoo web) | **No** (no dashboard/graph/pivot views exist in `knk_appointment_booking/views/`) | **None** | `group_appointment_manager` + `manager_user_ids` (no Owner group) | **UNAVAILABLE / FUTURE** |
| Appointment management (confirm, reject, check-in, start, complete, no-show, cancel, reschedule) | PRD §4.7 (Odoo web) | Partial (model + `list,form` + `Mark as Paid`; no full action-button workflow verified on views, no calendar, no reschedule wizard) | **None** | `group_appointment_manager` + `manager_user_ids` | **UNAVAILABLE / FUTURE** |
| Business profile & settings (hours, policies, payment toggles) | PRD §4.2, §9.5 (Odoo web) | Yes (Odoo `business_views.xml`, `appointment_settings_views.xml`) | **None** | `group_appointment_manager` + `manager_user_ids` | **UNAVAILABLE / FUTURE** |
| Services & categories management | PRD §4.3–4.4 (Odoo web) | Yes (Odoo `service_views.xml`) | **None** | `group_appointment_manager` + `manager_user_ids` | **UNAVAILABLE / FUTURE** |
| Staff management | PRD §4.5 (Odoo web) | Yes (Odoo `staff_views.xml`) | **None** | `group_appointment_manager` + `manager_user_ids` | **UNAVAILABLE / FUTURE** |
| Availability & schedule management | PRD §4.6 (Odoo web) | Yes via `resource.calendar` link | **None** | `group_appointment_manager` + `manager_user_ids` | **UNAVAILABLE / FUTURE** |
| Payment info, Mark as Paid, Razorpay credentials & reconciliation | PRD §9.3, §9.6–9.7 (Odoo-internal only!) | Yes (Odoo button `action_mark_as_paid`; `credential_submission.py` web form; `payment_intent_views.xml` reconciliation wizard) | **Explicitly forbidden** in `API_SPEC §7.7–7.8` (no mobile endpoint!) | `group_appointment_manager` (own business) or `base.group_system` | **PROHIBITED BY FROZEN POLICY** unless PRD/API_SPEC amended |
| Reports & analytics | PRD §15 (Odoo web) | **No** (no `report/` dir, no graph/pivot views) | **None** | `group_appointment_manager` + `manager_user_ids` | **UNAVAILABLE / FUTURE** |

---

## 7. Manager Workflow Inventory

> **Critical RBAC Finding:** The backend has **no separate `Owner` vs `Manager` role**. `security/security.xml` defines only `group_appointment_user` (read-only) and `group_appointment_manager` (CRU on businesses listed in `manager_user_ids`). Both Owner and Manager map to `group_appointment_manager` today.

| Potential Manager Area | PRD Required (Mobile)? | API Spec Defined? | Backend Implemented? | Distinct Manager RBAC? | Product Decisions Needed |
|---|---|---|---|---|---|
| Manager dashboard | No (Odoo web §4.1) | No | No | No (same as Owner) | Define Owner vs Manager permissions & whether mobile is Release 2+. |
| Assigned appointments list/detail | No (Odoo web §4.7) | No | Odoo web only (`list,form`) | No (business-scoped, not branch/team-scoped) | Define assignment scope (whole business vs subset). |
| Appointment operations (confirm/reject/check-in/start/complete/no-show/cancel/reschedule) | No (Odoo web §4.7) | No | Partial Odoo backend | No | Decide which transitions Manager vs Owner vs Staff can invoke on mobile. |
| Schedule viewing / management | No (Odoo web §4.6) | No | `resource.calendar` (Odoo web) | No | Read-only vs edit permission on mobile. |
| Staff-related operations | No (Odoo web §4.5) | No | Odoo web only | No | Can Manager create/edit/deactivate staff, or only Owner? |
| Authorized business operations (Mark as Paid, own-business reconciliation) | No (Odoo-internal only, PRD §9.3/§9.6) | Explicitly **no mobile endpoint** (`API_SPEC §7.7–7.8`) | Odoo web only | Same `group_appointment_manager` | Would require formal amendment to frozen D6/§9.3/§7.7–7.8 policy. |

---

## 8. Authentication and Security Assessment

### 8.1 Current Architecture (Verified in Source)

- **Customer identity:** Mapped exclusively to `res.partner` (`appointment.auth.session.customer_id`); **no `res.users` account created for customers** (`appointment_auth_session.py:5-8,73-77`).
- **Authentication mechanism:** Mobile OTP (`POST /auth/request-otp` → `POST /auth/verify-otp`) issuing:
  - Opaque random access token (stored SHA-256 hashed in `appointment.auth.session.access_token_hash`).
  - Versioned/legacy HMAC-signed generation refresh token (`v1.{session_key}.{gen}.{sig}` or `v2.{kid}.{session_key}.{gen}.{sig}`, stored hashed in `appointment.refresh.token`).
- **Approved policy parameters verified in code:**
  - OTP validity: **300s** (`appointment_otp_challenge.py:45`)
  - OTP resend cooldown: **30s** (`appointment_otp_challenge.py:46`)
  - OTP max wrong attempts: **5** (locks on 5th; `appointment_otp_challenge.py:47`)
  - OTP rate limits: **5 / 10 min per mobile**, **10 / 10 min per IP** (`appointment_otp_service.py:53-55`)
  - Max concurrent active sessions: **6 per customer (LRU eviction)** (`appointment_auth_session.py:45`)
  - Activity write throttle: **300s (5 min)** (`appointment_auth_session.py:49`)
  - Session idle timeout: **30 days (2,592,000s)** (`appointment_session_service.py:42`)
  - Session absolute timeout: **90 days (7,776,000s)** (`appointment_session_service.py:43`)
  - Refresh grace window: **60s**; old generation replay outside grace revokes session lineage (`reuse`).
  - Versioned signing keys via env vars (`KNK_ABOOK_AUTH_SECRET_KEYS`, `ACTIVE_KID`, `LEGACY_V1_KID`, `DISABLED_KIDS`, `V2_ISSUANCE_ENABLED=false` default).
  - Device token encryption via separate env var `KNK_ABOOK_DEVICE_TOKEN_SECRET` (AES-GCM; fail-closed HTTP `500` if missing).
- **Logout / revocation:** `POST /auth/logout` revokes current session; `POST /auth/logout-all` revokes all sessions for customer.
- **OTP production safety:** `appointment_otp_service.py:114-128` fails closed (`503 OTP_DELIVERY_UNAVAILABLE`) outside isolated test DB with explicit mock flag.
- **Staff/Owner/Manager auth:** Strictly Odoo web sessions; **no mobile token issuance and no multi-role claim exists**.

### 8.2 Verified Auth/Security Defect (Must Fix Before Production)

- **DEFECT-AUTH-01 (High):** On `POST /api/v1/auth/verify-otp` (`auth_controller.py:162-164`), access token TTL is correctly set to `ACCESS_TOKEN_TTL_SECONDS = 1800` (30 min). On `POST /api/v1/auth/refresh` (`appointment_session_service.py:224-226`), `refresh_access_token()` passes **`SESSION_IDLE_TIMEOUT_SECONDS` (30 days)** to `session._issue_access_token(...)`, while `auth_controller.py:234` returns `access_expires_in_seconds: 1800` to the client.
- **DEFECT-AUTH-02 (Medium):** `api_base.py:135-146` returns `401 UNAUTHENTICATED` for expired access tokens instead of `401 TOKEN_EXPIRED` (documented in `docs/m5_progress.md:131` as deferred).

### 8.3 Multi-Role Security Assessment

- Today, a user **cannot** hold `Customer + Business Owner` or `Customer + Manager` inside `/api/v1/` because:
  1. `appointment.auth.session` links only to `res.partner`, never `res.users`.
  2. No endpoint returns authorized roles or assigned `business_id`s.
  3. No Owner/Manager API endpoint exists to authorize against.
- **Requirement for future multi-role Flutter app:** Never infer role from mobile number, email match, or cached client flag. Any future Owner/Manager mobile mode requires explicit backend identity linking, server-issued role/scope authorization, separate revocation rules, and per-endpoint server-side checks.

### 8.4 Mobile Security Requirements for Flutter Implementation

1. Store `access_token` and `refresh_token` exclusively in Android hardware-backed secure storage (`Keystore` via Flutter secure storage plugin — not `SharedPreferences` or plain files).
2. Enforce HTTPS/TLS for all non-local traffic; prohibit cleartext HTTP in release builds (debug/LAN exception restricted to dev flavor only).
3. Never embed secrets, API keys, signing secrets, or Razorpay key secrets in Dart source or APK assets.
4. Never log tokens, OTPs, device push tokens, PII, or full payment payloads in console/crash logs.
5. Refresh access token with a **single-flight mutex** (avoid concurrent refresh calls racing past the 60s grace window and accidentally triggering `reuse` family revocation!).
6. On `403` from `/auth/refresh` (revoked/reused) or `401 TOKEN_EXPIRED` from `/auth/refresh`, immediately wipe local secure storage and force re-login.
7. Send `Idempotency-Key` UUID per user-initiated `POST /bookings`, `POST /payments/initiate`, and `POST /payments/verify` attempt; reuse on retry of the same attempt.
8. Deregister device (`DELETE /devices/{id}`) prior to `POST /auth/logout` so logged-out phones stop receiving push alerts.
9. Never trust client clock for `hold_expires_at`, availability, pricing, or payment status.
10. Protect against screenshots/background-preview leakage only if required by Product Owner decision (not currently specified in PRD).

---

## 9. Payment Workflow & Restrictions

### 9.1 Frozen Policy & Gate Status

- **Exactly two positive-payable options:** `online` (100% full amount via Razorpay) and `pay_at_business` (default enabled; no `payment.transaction`; no method/collection ledger). Zero-payable bookings send omitted/`null` `payment_option`.
- **Booking status & payment status are independent:** `completed + unpaid` is valid for Pay at Business.
- **Active MVP payment statuses:** `unpaid`, `pending`, `paid`, `failed`. (Legacy `partially_paid`/`refunded` kept for historical compatibility only; never produced by new flows.)
- **Mark as Paid:** Odoo-internal button only (`action_mark_as_paid`), eligible only for `completed + pay_at_business + unpaid`, assigned `group_appointment_manager` or `base.group_system` (never Staff, never mobile API).
- **Online Payment (Razorpay) hold policy:** Default **10 minutes** (configurable in Odoo Settings), booking status stays `pending_payment` after expiry, API derives `hold_active`/`hold_expires_at`. Late verified success (or success on cancelled booking) → `payment_status: "paid"` + `reconciliation_required: true`, booking stays `pending_payment`/`cancelled`, manual reconciliation only.
- **Gate status summary:** Gate 1 (D1–D20): **APPROVED** · Gate 2 (API contract §7): **APPROVED** · Gate 3 (M0+E5 evidence): **PASS** · **Gate 4: CONTESTED across docs** (see C1; unsigned `T0` package treats it as NOT GRANTED for new work) · **E7-B (Razorpay test-mode verification): NOT STARTED**.
- **Runtime state in code:** `knk_appointment_booking_payment/models/appointment_business.py:164-174` forces `_is_razorpay_test_mode_verified()` → `False`. Therefore `payment_options` always reports `{"code": "online", "available": false}` today.
- **Forbidden / explicitly excluded from Android Release 1:**
  - Partial payment, 20% or percentage advance, fixed advance, remaining balance
  - Separate "Pay Later" option
  - Cash/UPI/card collection logging or ledger in app
  - Automatic refunds or refund requests/endpoints
  - Rescheduling `pending_payment` bookings
  - Treating Razorpay SDK callback/sheet close as proof of payment
  - Any mobile Mark as Paid or manual reconciliation action

### 9.2 What Android Release 1 May and May Not Expose

- **May expose (Pay at Business):** `payment_options` availability display (showing Pay at Business when `available: true`), booking creation with `pay_at_business` (or null for zero-payable), distinct `Paid` (green) vs `Unpaid` (warning) badges.
- **Must NOT expose until E7-B passes & `D-T0-19-A` is lifted:** Active Razorpay checkout button/SDK flow, fake/mock online checkout UI, or any hidden online payment test path in production builds.

---

## 10. Complete Screen Inventory

Readiness classification: **REQUIRED** (approved scope + backend ready or minor pending test) · **CONDITIONAL** (depends on documented condition / separate PO approval) · **FUTURE** (not in approved Release 1) · **BLOCKED** (required but missing backend/API or PO decision).

### 10.1 Common Screens (`COM-xx`)

| ID | Screen Name | Role | Purpose | Entry Point | Main UI Elements | User Actions | Required Data | API Dependencies | Loading / Empty / Error States | Auth Req | PRD Ref | Readiness |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `COM-01` | Splash Screen | Common | Brand launch & auto session check | App launch | Logo, app name, loader | None (auto-route) | Stored token, onboarding flag | `GET /customers/me` (if token exists) | Spinner / N/A / Retry or fallback to Login | Public | §5.3 | **REQUIRED** |
| `COM-02` | Onboarding | Common | 4-slide value intro (first launch only) | From `COM-01` | 4 slides, dots, Skip/Next/Get Started | Skip, Next, Get Started | Local flag only | None | Static / N/A / N/A | Public | §5.4 | **REQUIRED** |
| `COM-03` | Login / Mobile Entry | Common | Enter E.164 mobile number to request OTP | From `COM-01`/`COM-02` or logout | Mobile input, country prefix (`+91`), CTA, privacy/terms link | Request OTP, browse as guest (if approved) | Mobile number | `POST /auth/request-otp` | Button spinner / N/A / `422` validation, `429` cooldown timer, `503 OTP_DELIVERY_UNAVAILABLE` | Public | §5.5 | **BLOCKED** (live SMS provider undecided; mock-only in dev) |
| `COM-04` | OTP Verification (& First-Time Registration) | Common | Verify 6-digit OTP; collect `name` if new customer | From `COM-03` | OTP boxes, countdown timer, resend CTA, conditional Name field | Verify OTP, Resend OTP, Edit number | Mobile, OTP, optional `name` | `POST /auth/verify-otp`, `POST /auth/request-otp` | Spinner / N/A / `401 OTP_INVALID/EXPIRED/ATTEMPTS_EXCEEDED`, `422 name required`, `429` | Public | §5.5 | **BLOCKED** (same SMS blocker + UX gap G-D4 for detecting new user) |
| `COM-05` | Forgot / Reset Password | Common | Password recovery (if password login enabled) | From `COM-03` | Email field / reset form | Submit | Email | `/auth/forgot-password` (not implemented) | — | Public | §5.5, API §2.1 | **FUTURE / CONDITIONAL** (hidden & deferred while OTP-only) |
| `COM-06` | Role / Mode Switcher | Multi-role | Switch between Customer / Owner / Manager modes | Profile / app bar | Authorized role cards, active indicator | Select mode | Backend-issued role list | **None exist** | — | Multi-role token (missing) | Not in PRD | **BLOCKED** (no multi-role backend/API; PRD §23 Future) |
| `COM-07` | Legal / Policy Viewer | Common | Display Terms & Conditions / Privacy Policy | Auth, Business Detail, Profile | Rich text / webview viewer | Scroll, back | Policy text/URL | `GET /businesses/{id}` (per-business only) | Spinner / "Not provided" / Retry | Public | §5.15, §4.2 | **CONDITIONAL** (per-business exists; platform-wide policy source missing) |
| `COM-08` | Unauthorized / Session Expired | Common | Handle revoked/expired session or denied access | Global interceptor / protected route | Message, icon, Sign In / Back CTA | Re-login, go Home | Error reason | None | Static / N/A / Error explanation | Public | API §1.6, §3.3 | **REQUIRED** |

### 10.2 Customer Screens (`CUS-xx`)

| ID | Screen Name | Role | Purpose | Entry Point | Main UI Elements | User Actions | Required Data | API Dependencies | Loading / Empty / Error States | Auth Req | PRD Ref | Readiness |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `CUS-01` | Home | Customer | Hub: greeting, search, categories, upcoming booking | Bottom nav tab 1 | Greeting header, notification bell, search bar, category strip, upcoming booking card, featured businesses/services | Search, tap bell, tap category/business/service/upcoming booking | Profile (if logged in), businesses, categories, services, upcoming booking | `GET /businesses`, `GET /categories`, `GET /businesses/{id}/categories`, `GET /businesses/{id}/services`, `GET /bookings?status_group=upcoming` | Shimmer / "No businesses available" / Retry banner / "No categories available" | Public browse (booking card requires Bearer) | §5.6 | **IMPLEMENTED** (category slider added; cross-biz category discovery via aggregate API) |
| `CUS-02` | Explore (Businesses & Services) | Customer | Search, filter, browse businesses & services | Bottom nav tab 2 / Home search | Search input, category chips, All reset, service cards | Search, filter, sort, paginate, open detail | Paginated list | `GET /categories`, `GET /services?category=...`, `GET /businesses?category=...`, `GET /businesses/{id}/categories` | Skeleton / "No services in this category" / Retry | Public | §5.7 | **IMPLEMENTED** (category filter chips added; service cards show business_name; `category` filter no longer no-op) |
| `CUS-03` | Business Detail | Customer | View business info, policies, categories, services, staff | From `CUS-01` / `CUS-02` | Cover/logo, address, hours*, phone/WhatsApp/Maps, policies, payment options badges, tabs (Services / Staff / About) | Call, Maps, WhatsApp, pick service, view staff | Business detail, categories, services, staff | `GET /businesses/{id}`, `GET /businesses/{id}/categories`, `GET /businesses/{id}/services`, `GET /staff?business_id={id}` | Skeleton / "No services" / `404` or retry | Public | §5.7, §4.2 | **REQUIRED** (hours & category null; `/web/image/...` unverified) |
| `CUS-04` | Service Detail | Customer | Inspect service price, duration, buffers, policies, eligible staff | From `CUS-01`/`CUS-02`/`CUS-03` | Image, name, business, price, duration, buffers, description, instructions, cancellation policy, staff preview, Book CTA | Book Appointment, tap staff | Service detail, eligible staff | `GET /services/{id}`, `GET /services/{id}/staff` | Skeleton / "No eligible staff" / `404` or retry | Public | §5.8 | **REQUIRED** (single image only, not gallery) |
| `CUS-05` | Staff Selection | Customer | Choose "Any Available Staff" or specific staff | From `CUS-04` | "Any Available" card, eligible staff cards (photo, name, description) | Select option & Continue | Eligible staff list | `GET /services/{id}/staff` | Skeleton / "No staff available" / Retry | Public | §5.9 | **REQUIRED** (`specialization`/`experience_years` null; no per-staff live badge) |
| `CUS-06` | Date & Time Slot Selection | Customer | Pick date & slot in business timezone (also reused for Reschedule) | From `CUS-05` or `CUS-11` Reschedule | Calendar/date strip, timezone label, Morning/Afternoon/Evening slot chips, Continue CTA | Select date, select slot, Continue (revalidates) | Available dates & slots | `GET /availability/dates`, `GET /availability/slots`, `POST /availability/validate` | Slot shimmer / "No slots on this date" / Retry | Public (Reschedule requires Bearer) | §5.10, §7.2 | **REQUIRED** |
| `CUS-07` | Booking Summary & Checkout | Customer | Review summary, notes, custom questions*, payment option, confirm | From `CUS-06` | Summary card, business TZ time, price/total, customer details, notes input, custom questions*, payment option radio (`pay_at_business`; `online` hidden/disabled while unavailable), Confirm CTA | Edit notes/answers, pick payment option, Confirm Appointment | Service, business `payment_options`, customer profile, **questions*** | `GET /customers/me`, `GET /services/{id}`, `POST /bookings` (`Idempotency-Key`) | Submit spinner / N/A / `409 SLOT_UNAVAILABLE`→return to `CUS-06`, `422 PAYMENT_REQUIRED / OPTION_NOT_AVAILABLE / VALIDATION_ERROR` | Bearer token | §5.11 | **BLOCKED** for businesses with required `appointment.question` (no read API); **REQUIRED** otherwise (Pay at Business only) |
| `CUS-08` | Online Payment Checkout & Verification | Customer | Launch Razorpay SDK, handle return, verify, poll `outcome_unknown` | From `CUS-07` when `payment_option=online` | Hold countdown (`hold_expires_at`), amount, Razorpay sheet, pending/verifying/`outcome_unknown`/manual-review states | Pay now, Cancel booking (`pending_payment`), Refresh status | Payment DTO | `POST /payments/initiate`, `POST /payments/verify`, `GET /payments/{ref}`, `POST /bookings/{id}/cancel` | Verifying spinner / N/A / `202 outcome_unknown`, `409` conflicts, `422 PAYMENT_NOT_VERIFIABLE` | Bearer token | §6, §9.1, §9.6, API §7 | **CONDITIONAL / DEFERRED** (fail-closed until E7-B passes & `D-T0-19-A` lifted) |
| `CUS-09` | Booking Success | Customer | Confirm created appointment | From `CUS-07` / `CUS-08` | Success animation, booking number, summary, status + payment badge (`Paid` green / `Unpaid` warning), CTAs | View Appointment, Add to Calendar (Android intent), Back to Home | Created Booking DTO | None (uses response DTO) | Static / N/A / N/A | Bearer token | §5.12 | **REQUIRED** |
| `CUS-10` | My Bookings | Customer | View upcoming / completed / cancelled appointments | Bottom nav tab 3 | Segmented tabs (Upcoming / Completed / Cancelled), booking cards with status & payment badges, quick Cancel/Reschedule actions | Switch tab, pull-to-refresh, paginate, open detail | Booking list | `GET /bookings?status_group=upcoming` & `?status=completed` / `?status=cancelled` | Skeleton / "No bookings yet" / Retry | Bearer token | §5.13 | **REQUIRED** (list DTO lacks `service_image_url`) |
| `CUS-11` | Appointment Details | Customer | Full booking view + Cancel / Reschedule / Contact / Directions / Calendar | From `CUS-01`/`CUS-09`/`CUS-10` | Ref no., status, payment badge (`Paid` green / `Unpaid` warning), hold countdown (`pending_payment`), service/staff/business, answers, policy, action buttons | Cancel (dialog w/ mandatory reason), Reschedule (`CUS-06`), Retry/Check Payment (`CUS-08`), Call, Maps, Add to Calendar | Booking DTO + answers + business contact | `GET /bookings/{id}`, `GET /businesses/{id}`, `POST /bookings/{id}/cancel`, `POST /bookings/{id}/reschedule`, `GET /payments/{ref}` (when online) | Skeleton / N/A / `404`, `422 CANCELLATION_DEADLINE_PASSED / RESCHEDULE_NOT_ALLOWED`, `409 SLOT_UNAVAILABLE` | Bearer token | §5.14, §7.1–7.2 | **REQUIRED** (`reconciliation_required`/`payment_reference` hardcoded until D-T0-11) |
| `CUS-12` | Notifications Inbox | Customer | List & read appointment/payment notifications | Top-bar bell / Profile | List items (icon, type, title, body, timestamp, unread dot), unread filter, Mark all read | Open notification (deep link to `CUS-11`), mark read, mark all read | Notification list | `GET /notifications`, `GET /notifications/{id}`, `POST /notifications/{id}/read`, `POST /notifications/read-all` | Skeleton / "All caught up" / Retry | Bearer token | §5.2, §5.15, §8 | **REQUIRED** (in-app ready; live FCM push unavailable) |
| `CUS-13` | Profile | Customer | View account & access settings/actions | Bottom nav tab 4 | Avatar initials, name, phone, email, menu rows (Edit Profile, My Bookings, Notifications, Help & Support, Privacy, Terms, Logout, Logout All Devices) | Navigate, Logout, Logout All | Customer profile | `GET /customers/me`, `DELETE /devices/{id}`, `POST /auth/logout`, `POST /auth/logout-all` | Skeleton / N/A / `401`, retry | Bearer token | §5.15 | **REQUIRED** (Saved Businesses deferred; no avatar upload) |
| `CUS-14` | Edit Profile | Customer | Update customer name & email | From `CUS-13` | Name input, Email input, read-only mobile number, Save CTA | Save | Current profile | `PATCH /customers/me` (or `PUT`) | Saving spinner / N/A / `422 VALIDATION_ERROR` | Bearer token | §5.15, API §3.7 | **REQUIRED** |
| `CUS-15` | Saved Businesses | Customer | View bookmarked businesses | From `CUS-13` | Business cards | Open, unsave | N/A | **None** | — | Bearer token | §5.15, §23 | **FUTURE** (V2+ in PRD §23; no API) |
| `CUS-16` | Help & Support | Customer | Contact / FAQ / support info | From `CUS-13` | Static FAQ / support contact | Call / email intent | Config/TBD | **None** | — | Public | §5.15 | **CONDITIONAL** (needs PO-approved support email/phone/FAQ content) |
| `CUS-17` | Devices / Active Sessions | Customer | View & revoke logged-in devices | From `CUS-13` | Active device list, Revoke CTA | Revoke device | Session/device list | **Missing `GET /devices` & `GET /auth/sessions`** (only `POST/PUT/DELETE /devices` + `logout-all`) | — | Bearer token | API §2.1, §6.1–6.3 | **BLOCKED** (missing list/revoke-by-session APIs; `logout-all` works from `CUS-13`) |

### 10.3 Owner Screens (`OWN-xx`) — ALL FUTURE / BLOCKED

| ID | Screen Name | Role | Purpose | Entry Point | API Dependencies | Auth Req | PRD Ref | Readiness |
|---|---|---|---|---|---|---|---|---|
| `OWN-01` | Owner Dashboard | Owner | Today's KPIs, charts, quick actions | Owner bottom nav / `COM-06` | **None** | Missing internal-user mobile auth + Owner RBAC | §4.1 (Odoo web), §23 (mobile future) | **FUTURE / BLOCKED** |
| `OWN-02` | Owner Appointments Management | Owner | List/filter/calendar/manage business bookings | Owner nav | **None** | Same | §4.7–4.8 (Odoo web) | **FUTURE / BLOCKED** |
| `OWN-03` | Owner Appointment Detail & Actions | Owner | Confirm/reject/check-in/start/complete/no-show/cancel/reschedule (+ Mark as Paid?*) | From `OWN-02` | **None** (*Mark as Paid prohibited on mobile per §9.3/§7.7) | Same | §4.7, §9.3 | **FUTURE / BLOCKED** |
| `OWN-04` | Owner Business Profile & Settings | Owner | Edit business details, policies, payment toggles | Owner nav | **None** | Same | §4.2, §9.5 | **FUTURE / BLOCKED** |
| `OWN-05` | Owner Services & Categories | Owner | CRUD services & categories | Owner nav | **None** | Same | §4.3–4.4 | **FUTURE / BLOCKED** |
| `OWN-06` | Owner Staff Management | Owner | CRUD staff, service assignment, leave/status | Owner nav | **None** | Same | §4.5 | **FUTURE / BLOCKED** |
| `OWN-07` | Owner Schedules & Availability | Owner | Manage working hours, breaks, holidays | Owner nav | **None** | Same | §4.6 | **FUTURE / BLOCKED** |
| `OWN-08` | Owner Payments & Reconciliation | Owner | View online transactions, reconcile exceptions | Owner nav | **None** (prohibited on mobile per §7.8) | Same | §9.6–9.7 | **FUTURE / BLOCKED** |
| `OWN-09` | Owner Reports & Analytics | Owner | Appointment, staff, service, revenue reports | Owner nav | **None** | Same | §15 (Odoo web) | **FUTURE / BLOCKED** |

### 10.4 Manager Screens (`MGR-xx`) — ALL FUTURE / BLOCKED

| ID | Screen Name | Role | Purpose | Entry Point | API Dependencies | Auth Req | PRD Ref | Readiness |
|---|---|---|---|---|---|---|---|---|
| `MGR-01` | Manager Dashboard | Manager | Operational summary for assigned business | Manager nav / `COM-06` | **None** | Missing Manager-specific RBAC & mobile auth | §4.1, §13.2 (Odoo web) | **FUTURE / BLOCKED** |
| `MGR-02` | Manager Appointments Queue | Manager | View/filter assigned business appointments | Manager nav | **None** | Same | §4.7, §13.2 | **FUTURE / BLOCKED** |
| `MGR-03` | Manager Appointment Operations | Manager | Permitted status actions, cancel/reschedule | From `MGR-02` | **None** | Same | §4.7, §13.2 | **FUTURE / BLOCKED** |
| `MGR-04` | Manager Schedule View | Manager | View/coordinate staff schedules | Manager nav | **None** | Same | §4.6 | **FUTURE / BLOCKED** |
| `MGR-05` | Manager Staff Overview | Manager | View/assign staff (scope TBD vs Owner) | Manager nav | **None** | Same | §4.5 | **FUTURE / BLOCKED** |
| `MGR-06` | Manager Business Operations | Manager | Permitted business ops (scope TBD) | Manager nav | **None** | Same | §13.2 | **FUTURE / BLOCKED** |

*Screen Inventory Summary:* **8 Common (`COM`)**, **17 Customer (`CUS`)**, **9 Owner (`OWN`)**, **6 Manager (`MGR`)** = **40 screens cataloged** (dialogs like Cancel Reason, Mark Read confirmation, and Add to Calendar intents are intentionally NOT inflated into separate screens).

---

## 11. Screen-to-API Mapping (Verified Against Source Code)

| Method | Endpoint | Purpose | Auth | Key Request Fields / Params | Key Response Fields (`data`) | Error Codes (Verified) | Implementation Status | Screens |
|---|---|---|---|---|---|---|---|---|
| `POST` | `/api/v1/auth/request-otp` | Request OTP | Public | `{mobile_number}` | `{expires_in_seconds: 300}` | `400`, `422`, `429`, `503 OTP_DELIVERY_UNAVAILABLE` | Impl. (mock-only; DB tests pending) | `COM-03`, `COM-04` |
| `POST` | `/api/v1/auth/verify-otp` | Verify OTP & login/register | Public | `{mobile_number, otp, name?}` | `{access_token, refresh_token, token_type, access_expires_in_seconds, refresh_expires_in_seconds, customer}` | `400`, `401 OTP_INVALID/EXPIRED/ATTEMPTS_EXCEEDED`, `422`, `429`, `503` | Impl. (DB tests pending) | `COM-04` |
| `POST` | `/api/v1/auth/refresh` | Rotate refresh token | `Bearer <refresh>` | `{}` (empty) | `{access_token, refresh_token, token_type, access_expires_in_seconds, refresh_expires_in_seconds}` | `401 UNAUTHENTICATED/TOKEN_EXPIRED`, `403 FORBIDDEN`, `422` | Impl. (**TTL bug**: 30d server-side!) | Global interceptor |
| `POST` | `/api/v1/auth/logout` | Logout current session | `Bearer <access>` | `{}` | `{}` | `401 UNAUTHENTICATED` | Impl. (DB tests pending) | `CUS-13` |
| `POST` | `/api/v1/auth/logout-all` | Logout all sessions | `Bearer <access>` | `{}` | `{}` | `401 UNAUTHENTICATED` | Impl. (DB tests pending) | `CUS-13`, `CUS-17` |
| `GET` | `/api/v1/customers/me` | Get customer profile | `Bearer <access>` | — | `{id, name, mobile_number, email}` | `401 UNAUTHENTICATED` | Impl. (DB tests pending) | `COM-01`, `CUS-01`, `CUS-07`, `CUS-13`, `CUS-14` |
| `PUT`/`PATCH` | `/api/v1/customers/me` | Update profile (PUT=full, PATCH=partial) | `Bearer <access>` | `{name, email}` (both req for PUT) | `{id, name, mobile_number, email}` | `401`, `422 VALIDATION_ERROR` | Impl. (DB tests pending) | `CUS-14` |
| `GET` | `/api/v1/businesses` | List active businesses | Public | `search, category*, limit, offset, sort, order` | `[{id, name, logo_url, cover_image_url, category*, city, timezone, currency}]` + `meta` | `422` | Impl. (category = exact normalized name match; returns businesses with eligible services in category; DB tests passed) | `CUS-01`, `CUS-02` |
| `GET` | `/api/v1/businesses/{id}` | Business detail | Public | — | List fields + `description, phone, whatsapp_number, email, address, state, country, google_maps_url, opening_hours*, closing_hours*, booking_enabled, advance_booking_limit, minimum_booking_notice_minutes, default_buffer_minutes, confirmation_mode, booking_instructions, cancellation_policy, rescheduling_policy, terms_and_conditions, privacy_policy, payment_options` | `404 NOT_FOUND`, `422` | Impl. (hours null; DB tests pending) | `COM-07`, `CUS-03`, `CUS-11` |
| `GET` | `/api/v1/businesses/{id}/categories` | Service categories | Public | — | `[{id, name, display_sequence, image_url}]` + `meta` | `404 NOT_FOUND`, `422` | Impl. (DB tests pending) | `CUS-01`, `CUS-02`, `CUS-03` |
| `GET` | `/api/v1/services` | List services | Public | `business_id` (optional with `category`), `category_id`, `category`, `search, staff_id, limit, offset, sort, order` | `[{id, business_id, business_name*, name, code, category_id, description, image_url, duration_minutes, price, currency, online_booking_enabled}]` + `meta` | `422` | Impl. (category name filter + optional business_id; business_name additive; DB tests passed) | `CUS-01`, `CUS-02` |
| `GET` | `/api/v1/categories` | Aggregate categories | Public | `limit, offset, sort, order` | `[{key, name, business_count, image_url: null}]` + `meta` | `422` | Impl. (normalized dedup, deterministic display name, eligibility + ownership; DB tests passed) | `CUS-01`, `CUS-02` |
| `GET` | `/api/v1/businesses/{id}/services` | Business services | Public | Same as `/services` (no req param) | Same as `/services` | `422` | Impl. (DB tests pending) | `CUS-01`, `CUS-03` |
| `GET` | `/api/v1/services/{id}` | Service detail | Public | — | List fields + `buffer_before_minutes, buffer_after_minutes, slot_interval_minutes, booking_instructions, cancellation_policy, location, payment_options` | `404 NOT_FOUND`, `422` | Impl. (DB tests pending) | `CUS-04`, `CUS-07` |
| `GET` | `/api/v1/services/{id}/staff` | Eligible staff for service | Public | — | `[{id, name, profile_image_url, description, specialization*, experience_years*, booking_enabled}]` + `meta` | `404 NOT_FOUND`, `422` | Impl. (`specialization`/`experience_years` null) | `CUS-04`, `CUS-05` |
| `GET` | `/api/v1/staff` | List staff (*undocumented in API_SPEC*) | Public | `business_id, search, limit, offset, sort, order` | Same staff DTO + `meta` | `422` | Impl. (undocumented in spec) | `CUS-03` |
| `GET` | `/api/v1/staff/{id}` | Staff detail (*undocumented in API_SPEC*) | Public | — | Same staff DTO | `404 NOT_FOUND` | Impl. (undocumented in spec) | `CUS-03`, `CUS-05` |
| `GET` | `/api/v1/availability/dates` | Available dates | Public | `business_id, service_id, staff_id?, from?, to?` | `{timezone, dates}` | `404`, `422` | Impl. & tested | `CUS-06` |
| `GET` | `/api/v1/availability/slots` | Available slots | Public | `business_id, service_id, staff_id?, date` | `{timezone, date, slots: [{start, end, available}]}` | `404`, `422` | Impl. & tested | `CUS-06` |
| `POST` | `/api/v1/availability/validate` | Validate slot | Public | `{business_id, service_id, staff_id?, date, start_time}` | `{available, reason, timezone}` | `404`, `422` (always `200` for slot taken) | Impl. & tested | `CUS-06` |
| `POST` | `/api/v1/bookings` | Create booking | `Bearer <access>` + `Idempotency-Key` | `{business_id, service_id, staff_id?, appointment_date, start_time, payment_option?, customer_notes?, answers?: [{question_id, value}]}` | Booking DTO (`201` / `200` replay) | `401`, `403`, `404`, `409 SLOT_UNAVAILABLE / BOOKING_CONFLICT / IDEMPOTENCY_*`, `422` | Impl. (DB tests pending; `payment_reference`/`reconciliation_required`/`rescheduled_from_id` hardcoded) | `CUS-07` |
| `GET` | `/api/v1/bookings` | List my bookings | `Bearer <access>` | `status_group?, status?, limit, offset` | `[Booking DTO]` + `meta` | `401`, `422` | Impl. (DB tests pending; no `service_image_url`) | `CUS-01`, `CUS-10` |
| `GET` | `/api/v1/bookings/{id}` | Booking detail | `Bearer <access>` | — | Booking DTO + `answers` | `401`, `403`, `404 BOOKING_NOT_FOUND` | Impl. (DB tests pending) | `CUS-11` |
| `POST` | `/api/v1/bookings/{id}/cancel` | Cancel booking | `Bearer <access>` | `{reason}` | Booking DTO | `401`, `403`, `404`, `422` | Impl. (DB tests pending) | `CUS-11` |
| `POST` | `/api/v1/bookings/{id}/reschedule` | Reschedule booking | `Bearer <access>` | `{appointment_date, start_time, staff_id?}` | Booking DTO | `401`, `403`, `404`, `409`, `422` | Impl. (DB tests pending) | `CUS-06`, `CUS-11` |
| `POST` | `/api/v1/devices` | Register FCM device | `Bearer <access>` | `{platform, device_token, device_name?, app_version?}` | `{device_id, platform, registered}` (`201`/`200`) | `401`, `409 DEVICE_TOKEN_CONFLICT`, `422`, `500` | Impl. (DB tests pending; no FCM sender) | Post-login hook |
| `PUT`/`PATCH` | `/api/v1/devices/{id}` | Rotate token / update metadata | `Bearer <access>` | `{device_token?, device_name?, app_version?, platform?}` | `{id, platform, device_name, app_version, active, registered_at, last_used_at}` | `401`, `404 DEVICE_NOT_FOUND`, `409`, `422`, `500` | Impl. (rotation added in `de2eba6`; DB tests pending) | Token refresh hook |
| `DELETE` | `/api/v1/devices/{id}` | Deregister device | `Bearer <access>` | — | `{}` | `401`, `404 DEVICE_NOT_FOUND`, `500` | Impl. (DB tests pending) | `CUS-13` (logout) |
| `GET` | `/api/v1/notifications` | List notifications | `Bearer <access>` | `unread_only?, limit, offset` | `[{id, type, title, body, is_read, scheduled_datetime, created_at, booking_id, booking_number}]` + `meta` | `401`, `422` | Impl. (DB tests pending) | `CUS-12` |
| `GET` | `/api/v1/notifications/{id}` | Notification detail (*undocumented in API_SPEC*) | `Bearer <access>` | — | Notification DTO | `401`, `404 NOTIFICATION_NOT_FOUND` | Impl. (undocumented in spec) | `CUS-12` |
| `POST` | `/api/v1/notifications/{id}/read` | Mark one read | `Bearer <access>` | — | Notification DTO | `401`, `404 NOTIFICATION_NOT_FOUND` | Impl. (DB tests pending) | `CUS-12` |
| `POST` | `/api/v1/notifications/read-all` | Mark all read | `Bearer <access>` | — | `{updated_count}` | `401` | Impl. (DB tests pending) | `CUS-12` |
| `POST` | `/api/v1/payments/initiate` | Initiate Razorpay order | `Bearer <access>` + `Idempotency-Key` | `{booking_id}` | Payment DTO (`201`/`202`/`200`) | `401`, `404`, `409`, `422` | Impl. (mocked; **fail-closed until E7-B**) | `CUS-08` |
| `GET` | `/api/v1/payments/{payment_reference}` | Payment status read | `Bearer <access>` | — | Payment DTO (`200`) | `401`, `404` | Impl. (mocked; fail-closed until E7-B) | `CUS-08`, `CUS-11` |
| `POST` | `/api/v1/payments/verify` | Verify checkout signature | `Bearer <access>` + `Idempotency-Key` | `{payment_reference, provider_order_id, provider_payment_id, signature}` | Payment DTO (`200`/`202`) | `401`, `404`, `409`, `422` | Impl. (mocked; fail-closed until E7-B) | `CUS-08` |
| `POST` | `/payments/webhook/appointment_razorpay/{route_token}` | Provider webhook (server-to-server) | `X-Razorpay-Signature` HMAC | Raw JSON body (≤ 64 KiB) | `{"status": 200\|400\|503}` | `400`, `503` | Impl. (mocked; E7-B unverified) | None (backend only) |

---

## 12. Proposed Navigation Structure (Not Frozen)

```text
App Entry (COM-01 Splash)
├── First Launch? ──► COM-02 Onboarding ──► COM-03 Login (OTP) ──► COM-04 OTP Verify
├── Public / Guest Browse (if approved) OR Authenticated Customer Shell (Bottom Nav):
│     ├── Tab 1: CUS-01 Home ──► CUS-03 Business Detail / CUS-04 Service Detail
│     ├── Tab 2: CUS-02 Explore ──► CUS-03 / CUS-04
│     ├── Tab 3: CUS-10 My Bookings [AUTH] ──► CUS-11 Appointment Details ──► CUS-06 Reschedule
│     └── Tab 4: CUS-13 Profile [AUTH] ──► CUS-14 Edit Profile / CUS-12 Notifications / COM-07 Legal / COM-06 Role Switcher*
├── Booking Stack (from CUS-04):
│     CUS-04 Service Detail ──► CUS-05 Staff ──► CUS-06 Date/Slot ──► CUS-07 Checkout [AUTH]
│           ──► (CUS-08 Online Payment — FUTURE/CONDITIONAL) ──► CUS-09 Booking Success
├── Global Top-Bar Action: CUS-12 Notifications [AUTH]
├── Future Owner Shell (Bottom Nav — BLOCKED/FUTURE, hidden in Release 1):
│     OWN-01 Dashboard | OWN-02 Appointments | OWN-05 Services / OWN-06 Staff | OWN-04 Settings / OWN-09 Reports
└── Future Manager Shell (Bottom Nav — BLOCKED/FUTURE, hidden in Release 1):
      MGR-01 Dashboard | MGR-02 Appointments | MGR-04 Schedule | MGR-05 Staff
```

- **Auth-required routes:** `CUS-07`, `CUS-08`, `CUS-09`, `CUS-10`, `CUS-11`, `CUS-12`, `CUS-13`, `CUS-14`, `CUS-17`. Unauthenticated access redirects to `COM-03` with intended destination preserved.
- **Role/mode switching (`COM-06`):** Shown *only* when backend returns ≥ 2 authorized roles (not possible today). UI route hiding is strictly a UX affordance — **never authorization**.
- **Session expiry & logout:** Global HTTP interceptor catches `401`, executes single-flight `POST /auth/refresh`, retries once, or clears secure storage and resets stack to `COM-08` → `COM-03`. On user logout: call `DELETE /devices/{id}` (best-effort), then `POST /auth/logout`, wipe secure storage & non-public caches, reset stack to `COM-03`.
- **Android back behavior:** Follow system back stack; prompt confirmation when leaving `CUS-07` mid-checkout or `CUS-08` while payment verification is active (`outcome_unknown`).

---

## 13. Design Requirement Discovery

### 13.1 Explicitly Documented in `docs/PRD.md` (§5.1, §16.3)

- **Style:** Modern, minimal, clean, rounded cards (16–20 px radius), rounded buttons (12–16 px radius), Material 3 custom theme, Android-native interactions/pickers/back handling/safe areas.
- **Documented draft palette (PRD §5.1 table):** Primary `#D633A6` (Pink/Magenta), Secondary `#FCE7F3` (Light Pink), Background `#FFFFFF`, Surface `#F8F8FA`, Main Text `#202124`, Secondary Text `#777777`, Success Green, Warning Orange, Error Red. Note: PRD also says *"eventually configurable by the business"*.
- **Accessibility:** PRD §16.3 requires *"accessible text sizes"*, clear loading/empty/error states, responsive layouts.
- **Localization:** English initially, Hindi future-ready, INR / configurable currency, IANA business timezone display (§19).

### 13.2 Missing / Unapproved Before Gemini UI Generation

- **Brand identity:** No official product/app name beyond generic "Appointment & Booking Management System" — no logo, app icon, splash graphic, or wordmark exists in the repo.
- **Color palette confirmation:** PRD §5.1 colors derive from an earlier reference screenshot that **is not present in the repository**. Product Owner must confirm whether `#D633A6` magenta is final or approve a revised palette.
- **Typography:** No font family, type scale, or weight specification documented (no `.ttf`/`.otf` in repo).
- **Exact semantic hex codes:** Green/Orange/Red exact hex values (and Paid green vs Unpaid warning contrast ratios for WCAG AA) are unspecified.
- **Dark mode:** Undecided (PRD specifies light/white background only).
- **Screen-size targets:** Minimum Android API level, minimum viewport width (e.g., 360 dp), tablet/foldable support undecided.
- **Illustration / empty-state imagery & icon pack:** Undecided.
- **App copy / tone & Help/Support contact details:** Undecided.

---

## 14. Preliminary Flutter Technical Plan (Recommendations Only — Nothing Frozen or Installed)

Tailored to **Apple Silicon MacBook Air M2 · 8 GB RAM · Physical Android phone via USB · No Android Studio / no emulator**:

- **Architecture:** Feature-first clean layering (`core/`, `features/<feature>/{presentation,application,data}`, `shared/`) matching PRD §16.2, ready for future role modules (`owner/`, `manager/`) without coupling.
- **State management:** Open PO decision (Riverpod vs Bloc per PRD §16.2 / `DEVELOPMENT_PLAN §15`). *Recommendation:* lightweight DI + async state management with minimal boilerplate and low code-gen memory overhead on 8 GB RAM.
- **Routing:** Declarative router supporting deep links (notification → `CUS-11`), auth redirects, and separate role shells later.
- **Networking & API client:** Single HTTP client with interceptors for `Authorization: Bearer`, `X-Request-ID` logging (sanitized), `Idempotency-Key` generation, single-flight refresh mutex, `Retry-After` backoff on `429`, and typed `{data, meta}` / `{error, meta}` decoding.
- **Secure storage:** Android Keystore-backed encrypted key-value storage for `access_token`, `refresh_token`, and `device_id`. Plain local storage only for non-sensitive flags (e.g., `onboarding_completed`).
- **Environment config:** `--dart-define` / flavor configs (`dev`, `stage`, `prod`) — zero hardcoded URLs or secrets.
- **Logging:** Structured debug-only logger with strict redaction of tokens, OTPs, phone numbers, and headers.
- **Testing strategy:** Fast host-side `flutter test` (unit + widget + mocked repository tests) to minimize RAM; integration smoke tests run directly on the **physical Android USB device** via `flutter run` / `adb`.
- **Android build strategy for M2 / 8 GB RAM:**
  - Install Flutter SDK + lightweight Android Command-Line Tools (`cmdline-tools`, `platform-tools`, `build-tools`, target `platforms`) — **skip Android Studio & emulator**.
  - Tune Gradle JVM memory conservatively (e.g., `org.gradle.jvmargs=-Xmx2g` max, disable unnecessary parallel daemons, build single ABI `arm64-v8a` during dev debug installs via USB).
  - Run Odoo backend in a separate low-memory local process or remote staging host during physical-phone testing (`adb reverse tcp:8091 tcp:8091` or LAN IP in dev flavor).
  - Reserve release AAB/APK builds with `--split-per-abi` or CI runner to avoid 8 GB RAM swap pressure.

---

## 15. Gaps, Risks & Blockers (Categorized)

### A. Confirmed Requirements
- Android-first Flutter MVP; iOS deferred (PRD §Roadmap, §21).
- Customer OTP-first auth, browse, availability, booking, cancel, reschedule, notifications, profile (PRD §5–8).
- Exactly two payment options (`online` 100%, `pay_at_business`), independent booking/payment status, Mark as Paid internal-only, 10-min configurable hold, no auto-refunds, no `payment_razorpay` (PRD §9).
- Multi-business isolation and server-authoritative truth (PRD §2.3, §12, §17).

### B. Implemented Backend Capabilities
- Core models, availability engine, atomic booking/reschedule/cancel, 24h idempotency.
- `/api/v1/` controllers for auth/profile, businesses/categories/services/staff, availability, bookings, devices (incl. rotation), notifications, and mocked payment endpoints.
- Mark as Paid Odoo action, webhook durability/quarantine/workers, M4 native guards, M5 reconciliation audit.

### C. Missing Backend Capabilities
| Gap | Impact | Evidence | Prerequisite |
|---|---|---|---|
| **C-1:** Custom booking questions read API | Cannot render required `appointment.question` fields on `CUS-07` | `booking_controller.py:359` accepts answers; zero question GET route | Add `GET /services/{id}/questions` (or embed in service detail) |
| **C-2:** Real SMS/OTP delivery provider | Production login/registration returns `503 OTP_DELIVERY_UNAVAILABLE` | `appointment_otp_service.py:114-128` | Select SMS provider + build adapter |
| **C-3:** Real FCM push transport + fix `provider='apns'` | Push notifications never reach Android devices | `appointment_notification_delivery_service.py:178,225-327` | Firebase project + FCM HTTP v1 adapter + platform-aware provider |
| **C-4:** `GET /services` requires `business_id` | Cannot search services globally on Home/Explore | `service_controller.py:123-126` | Relax or add global discovery contract |
| **C-5:** Stubbed null DTO fields (`category`, `opening_hours`, `closing_hours`, `specialization`, `experience_years`, `rescheduled_from_id`, `service_image_url` in booking list) | Incomplete UI cards/filters | `business_controller.py:42,72-73`; `service_controller.py:98-99`; `booking_controller.py:170` | Decide fields to implement vs descope |
| **C-6:** `GET /devices` / `GET /auth/sessions` | Cannot list/revoke individual devices in `CUS-17` | `device_controller.py` (no GET) | Add endpoint or keep `logout-all` only |
| **C-7:** Refresh access-token TTL bug + `TOKEN_EXPIRED` gap | Refreshed tokens live 30d server-side; client can't distinguish expired access token | `appointment_session_service.py:225`; `api_base.py:135-146` | Fix TTL to `1800`s + decide on `TOKEN_EXPIRED` |
| **C-8:** Public `/web/image/...` reachability unverified | Images in mobile DTOs may 403/redirect without public route | `business_controller.py:40`; `ir.access.csv` | Verify via HttpCase or add public media controller |
| **C-9:** `booking_dto.payment_reference` & `reconciliation_required` hardcoded | Online payment recovery broken from Booking Detail | `booking_controller.py:153-157,211-215` | Implement D-T0-11 intent resolver before online payment |
| **C-10:** Tax/discount engine & DTO price breakdown | Checkout cannot show separate tax/discount lines | `appointment_booking.py:217-221` | Descope for MVP or specify calculation rules |
| **C-11:** Owner/Manager REST APIs, multi-role auth, Owner vs Manager RBAC | Cannot build `OWN-xx` or `MGR-xx` modes | `security.xml`, `ir.access.csv`, route list | Separate backend phase & architecture spec |
| **C-12:** Odoo dashboard/calendar/reports | Owner/Manager web management incomplete vs PRD §4.1, §4.8, §15 | `views/*.xml` (only `list,form`) | Complete before Stage 10 / Gate C |

### D. Missing Product Decisions
- **D-1:** Sign/reject `T0_FIRST_RELEASE_DECISION_PACKAGE_DRAFT_R1.md` (`D-T0-18-A`, `D-T0-19-A`, `D-T0-20-C`).
- **D-2:** Confirm whether Owner/Manager mobile modes stay deferred (PRD §23) or get separately scoped into a new phase.
- **D-3:** SMS/OTP provider & sender identity.
- **D-4:** Guest browsing allowed before login? And new-user registration UX (how does client know whether `verify-otp` needs `name` without failing once with `422`?).
- **D-5:** Riverpod vs Bloc state management.
- **D-6:** Brand name, logo, final palette, typography, dark mode, minimum Android version, Help/Support details, platform-wide Privacy/Terms URLs.
- **D-7:** Whether `GET /services` stays business-scoped (business-first UX) or supports cross-business search.
- **D-8:** Public UUIDs vs integer IDs; custom-question answer typing ratification (`[{question_id, value}]` vs typed fields).

### E. Mobile-Specific Security Requirements
- Keystore-backed token storage, TLS-only release builds, single-flight refresh mutex, no embedded secrets, redacted logging, `Idempotency-Key` lifecycle, device deregistration on logout, server-authoritative hold/price/status, no unverified client-side Razorpay success handling.

### F. Future-Release Features
- iOS Flutter app + APNs (Stage 11)
- Saved Businesses (`CUS-15`), ratings/reviews, promotional banners, loyalty/coupons, waitlist, walk-ins, recurring/group bookings (PRD §23)
- Password login / Forgot / Reset Password (`COM-05`)
- Owner/Manager mobile apps (`OWN-01..09`, `MGR-01..06`) — pending PO decision on timing

### G. Blockers for First Customer Android Release
1. Unexecuted Gate A DB-backed backend tests (`de2eba6`).
2. `DEFECT-AUTH-01` (refresh access-token TTL = 30 days instead of 30 minutes).
3. Unsigned `T0` package / contradiction between `PRD §22` (both payment options) and `D-T0-19-A` (Pay at Business only).
4. Live SMS/OTP provider missing (`503 OTP_DELIVERY_UNAVAILABLE` in production).
5. Real FCM push adapter missing (plus legacy `provider='apns'`).
6. No custom booking-questions read API (blocks any business using required questions).
7. Public `/web/image/...` reachability unverified.
8. Missing approved brand/design system decisions prior to UI generation.

### H. Owner / Manager Scope Requiring Separate Planning
- Separate backend RBAC (`Owner` vs `Manager` vs `Staff`), mobile internal-user auth (distinct from `res.partner` customer tokens), multi-role switching contract (`COM-06`), dedicated REST API specifications, policy decision on Mark as Paid & manual reconciliation on mobile (currently **explicitly forbidden** by PRD §9.3 / API_SPEC §7.7–7.8).

---

## 16. Product Owner Decisions Required

1. **First-release scope & Gate 4 (`T0` package §B.8):** Sign or revise `D-T0-18-A` (three-gate sequencing), `D-T0-19-A` (Pay-at-Business-only first release), and `D-T0-20-C` (Gate 4 authorization status reconciliation).
2. **Owner & Manager mobile timing:** Confirm PRD §23 deferral (Customer-only Android Release 1) **or** commission a separate backend/RBAC/API planning phase before Owner/Manager screens enter scope.
3. **SMS / OTP provider:** Select provider & approve integration (without this, Customer login cannot run in production).
4. **Firebase / FCM setup:** Confirm Firebase project ownership & Android package name for real push notifications.
5. **Catalog UX & missing APIs:** Confirm (a) guest browse vs login-first, (b) business-first vs cross-business service search (`GET /services`), (c) add `GET` booking-questions endpoint vs defer questions, (d) new-customer `name` UX in OTP flow, (e) keep `[{question_id, value}]` canonical answers format.
6. **Flutter architecture choice:** Riverpod vs Bloc.
7. **Design identity & tokens:** Approve app name, logo/icon, primary/secondary/semantic hex palette (confirm or replace `#D633A6`), font family, dark-mode stance, minimum Android API, and support/legal URLs.
8. **Online Payment (Razorpay) authorization:** Confirm E7-B remains deferred until separately authorized, or schedule E7-B before Release 1.

---

## 17. Recommended Next Steps

1. **Product Owner review** of this audit and the decisions in §16 (especially `T0` package signature and Customer-only Release 1 confirmation).
2. **Copy approved audit** into `docs/MOBILE_PRODUCT_PLANNING_AUDIT.md` (with PO-approved revisions).
3. **Backend remediation pass (separately authorized):** Fix `DEFECT-AUTH-01` (refresh access-token TTL), run Gate A DB-backed HttpCase tests, verify `/web/image/...` public delivery, fix `provider='apns'` placeholder, add booking-questions read API if needed, and reconcile stale `API_SPECIFICATION.md` examples (`C7–C11`, `C16`).
4. **Design system freeze** (brand, colors, typography, legal/support copy) → then begin Phase 2 UI/UX wireframes / Gemini UI generation for approved Customer Release 1 screens only.
5. **Stop here — do NOT start Flutter scaffolding, package installation, or Phase 2 automatically.**

---

## 18. Key Source File & Line References

| Area | File & Lines |
|---|---|
| Core manifest | [\_\_manifest\_\_.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/__manifest__.py#L1-L42) |
| Payment manifest (no `payment_razorpay`) | [\_\_manifest\_\_.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking_payment/__manifest__.py#L1-L24) |
| Security groups & ACLs | [security.xml](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/security/security.xml#L1-L24), [ir.access.csv](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/security/ir.access.csv#L1-L27), [payment ir.access.csv](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking_payment/security/ir.access.csv#L1-L16) |
| API base envelopes & token check | [api_base.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/controllers/api_base.py#L67-L232) |
| Auth & profile controller | [auth_controller.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/controllers/auth_controller.py#L42-L413) |
| Session TTL defect on refresh | [appointment_session_service.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/services/appointment_session_service.py#L42-L43), [L220-L233](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/services/appointment_session_service.py#L220-L233) |
| OTP thresholds & fail-closed delivery | [appointment_otp_challenge.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/models/appointment_otp_challenge.py#L45-L52), [appointment_otp_service.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/services/appointment_otp_service.py#L53-L128) |
| Session model & 6-session LRU | [appointment_auth_session.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/models/appointment_auth_session.py#L45-L49) |
| Business controller & model | [business_controller.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/controllers/business_controller.py#L36-L86), [appointment_business.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/models/appointment_business.py#L55-L220) |
| Category & service controllers | [category_controller.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/controllers/category_controller.py#L34-L81), [category_aggregate_controller.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/controllers/category_aggregate_controller.py), [service_controller.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/controllers/service_controller.py#L46-L245) |
| Staff controller (undocumented routes) | [staff_controller.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/controllers/staff_controller.py#L33-L133) |
| Availability controller | [availability_controller.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/controllers/availability_controller.py#L126-L291) |
| Booking controller & DTO hardcoding | [booking_controller.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/controllers/booking_controller.py#L124-L234), [L359-L381](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/controllers/booking_controller.py#L359-L381) |
| Booking model, tax/discount, Mark as Paid | [appointment_booking.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/models/appointment_booking.py#L61-L260), [L824-L916](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/models/appointment_booking.py#L824-L916) |
| Legacy advance fields on service | [appointment_service.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/models/appointment_service.py#L67-L86) |
| Device controller & secret | [device_controller.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/controllers/device_controller.py#L37-L286), [appointment_device.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/models/appointment_device.py#L37-L175) |
| Notification controller & mock push/`apns` | [notification_controller.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/controllers/notification_controller.py#L85-L212), [appointment_notification_delivery_service.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/services/appointment_notification_delivery_service.py#L178-L423) |
| Payment controllers & fail-closed E7-B gate | [payment_controller.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking_payment/controllers/payment_controller.py#L48-L113), [webhook_controller.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking_payment/controllers/webhook_controller.py#L32-L82), [payment appointment_business.py](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking_payment/models/appointment_business.py#L164-L174) |
| Odoo backend views & crons | [booking_views.xml](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/views/booking_views.xml#L40-L65), [menu_views.xml](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/views/menu_views.xml#L1-L55), [ir_cron.xml](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking/data/ir_cron.xml#L1-L47), [payment_intent_views.xml](file:///Users/kanak/workspace/appointment-booking/odoo/knk_appointment_booking_payment/views/payment_intent_views.xml#L1-L100) |
| Governance & progress docs | [PRD.md](file:///Users/kanak/workspace/appointment-booking/docs/PRD.md), [API_SPECIFICATION.md](file:///Users/kanak/workspace/appointment-booking/docs/API_SPECIFICATION.md), [DEVELOPMENT_PLAN.md](file:///Users/kanak/workspace/appointment-booking/docs/DEVELOPMENT_PLAN.md), [T0 Draft R1](file:///Users/kanak/workspace/appointment-booking/docs/T0_FIRST_RELEASE_DECISION_PACKAGE_DRAFT_R1.md), [m5_progress.md](file:///Users/kanak/workspace/appointment-booking/docs/m5_progress.md), [PO Decision Doc](file:///Users/kanak/workspace/appointment-booking/docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md) |
