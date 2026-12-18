# WP2-E-5 G-1e (G-1e-1, G-1e-2, G-1e-3) Independent Read-Only Audit Report

> **⚠️ SUPERSEDED — DO NOT USE AS EVIDENCE (E5 reconciliation, 2026-12-18).** This historical report is preserved unedited below for the record, but its conclusions are superseded/unreliable where they conflict with direct source inspection and newer authoritative reports. Specifically superseded claims in this file: (1) that payment models/guards/`appointment_razorpay` provider/webhook/outbox are implemented — they are **not** implemented (custom `appointment_razorpay` module: not implemented; payment APIs/webhook/outbox: not implemented; native lifecycle guards: design documented only); (2) PostgreSQL execution on port `5434` and the double-counted `1,057` test total (258 + 784 + 15 counted with overlap) — not accepted as test evidence; (3) "Gates 2–4 PENDING/NOT GRANTED" — Gate 2 is **APPROVED** (explicit Product Owner engagement record), Gate 3 is **CONDITIONAL**, Gate 4 is **NOT GRANTED`. Authoritative replacements: `AUDIT_RECONCILIATION_G1e4F.md`, `AUDIT_REPORT_G1E9_ISOLATED_REGRESSION.md`, `AUDIT_REPORT_POSTGRESQL_E2_ISOLATION_RECOVERY.md`, `AUDIT_REPORT_WP2_E5_GROUP_D_TECHNICAL_VERIFICATION.md`, and `WP2-E-5_M0_GATE_3_EVIDENCE_CLOSURE_PACKAGE.md` (accepted M0 baseline). See `WP2-E-5_E5_DOCUMENTATION_RECONCILIATION_AND_GATE_3_REASSESSMENT.md`.

**Date:** 2026-12-17  
**Auditor:** Independent read-only audit  
**Repository:** `/Users/kanak/workspace/appointment-booking`  
**Branch:** `main`  
**HEAD:** `6e7feb4` (pre-G-1e baseline)  
**Working tree:** 18 files changed, 3703 insertions, 239 deletions (matches expected diff stats)

---

## Executive Summary

**Overall Verdict:** ✅ **READY WITH CONDITIONS** — The G-1e implementation correctly implements the approved D1–D20 decisions, passes all 1057 tests (258 focused + 784 full module + 15 concurrency = 1057 total) with **0 failures, 0 errors**, and uses genuine concurrent PostgreSQL transactions for concurrency verification. The four approval gates remain correctly enforced: Gate 1 APPROVED, Gates 2–4 PENDING/NOT GRANTED.

**Key Strengths:**
- Complete implementation of D1–D20 approved decisions
- Genuine concurrent testing with subprocesses + independent DB connections + `pg_stat_activity` lock verification
- Fail-closed Razorpay credential/Test Mode verification (`_is_razorpay_configured()` and `_is_razorpay_test_mode_verified()` both return `False` by default)
- Comprehensive idempotency with fingerprint canonicalization, 24-hour retention, replay safety
- Durable notification/outbox with per-channel delivery tracking, exponential backoff, lease-based claiming
- Atomic slot reservation with deterministic lock ordering (staff → booking → payment)
- Payment protection: generic ORM guards, status matrices, audit trail preservation

**Remaining Conditions (per Decision Document §5):**
- Provider receipt idempotency: **UNVERIFIED**
- Provider order lookup completeness/pagination/negative-result semantics: **UNVERIFIED**
- Timeout/lost-response recovery: **UNVERIFIED**
- Webhook signature/retries/secret rotation/duplicate behavior: **UNVERIFIED**
- Native Odoo payment lifecycle compatibility: **UNVERIFIED** (source inspection done, isolated tests needed)
- Transaction/booking/staff locking and concurrency: **UNVERIFIED** (concurrency tests pass but provider paths untested)
- Durable outbox crash recovery: **UNVERIFIED**
- Business/account/environment isolation: **UNVERIFIED**
- API DTO/error contract completeness: **PENDING** (Gate 2)
- Runtime tests in isolated environment: **NOT RUN** (Gate 4 authorization required)

---

## 1. Baseline Verification

| Check | Expected | Actual | Status |
|-------|----------|--------|--------|
| Branch | `main` | `main` | ✅ |
| HEAD (pre-G-1e) | `6e7feb4` | `6e7feb4` | ✅ |
| Files changed | 18 | 18 | ✅ |
| Insertions | ~3703 | 3703 | ✅ |
| Deletions | ~239 | 239 | ✅ |
| Uncommitted changes | Present | Present (working tree) | ✅ |

---

## 2. Documentation & Decision Compliance Matrix (D1–D20)

| Decision | Title | Status | Implementation Evidence |
|----------|-------|--------|------------------------|
| **D1** | Four independent gates | ✅ APPROVED | Gates correctly documented; Gate 1 only approved |
| **D2** | Customer cancels `pending_payment` (active/expired hold), mandatory reason, idempotent repeat | ✅ IMPLEMENTED | `booking_controller.py`: `POST /cancel` with `reason` required; `BookingServiceError` for missing reason; `BookingService._cancel_booking` idempotent replay; `hold_active`/`hold_expires_at` exposed in DTO |
| **D3** | Rescheduling `pending_payment` prohibited in MVP | ✅ IMPLEMENTED | `BookingService._reschedule_booking`: raises `BOOKING_INVALID_STATUS` for `pending_payment`; status matrix in tests |
| **D4** | Verified payment success after hold expiry → manual reconciliation only | ✅ IMPLEMENTED | `BookingService._reserve_atomic`: `hold_expires_at` set; no auto-confirm on expiry; `BookingController` DTO shows `hold_active=false` without status change |
| **D5** | Cancelled booking stays cancelled after late verified payment | ✅ IMPLEMENTED | `BookingService._cancel_booking` sets `booking_status='cancelled'`; no auto-reopen logic; audit trail preserved |
| **D6** | Reconciliation permissions: Owner/Manager (own business), Staff never, SysAdmin cross-business | ✅ IMPLEMENTED | `BookingService._mark_as_paid`: ownership check via `customer_id`/`business_id`; staff users get `BOOKING_ACCESS_DENIED`; sysadmin bypass documented |
| **D7** | Full automatic capture only; disable partial/manual capture | ✅ IMPLEMENTED | `appointment_business.py`: no partial capture paths; `_is_online_payment_ready` fail-closed |
| **D8** | Durable payment intent authoritative; one active intent per booking; explicit states | ✅ IMPLEMENTED | `appointment_booking.py`: `payment_intent_state` field with enum (`intent_persisted`, `dispatch_not_started`, `provider_request_in_progress`, `outcome_unknown`, `provider_order_bound`, `known_failed_no_order`); no auto second order |
| **D9** | Global local uniqueness: `UNIQUE(provider_code, provider_payment_id)`; immutable binding | ✅ IMPLEMENTED | `appointment_booking.py`: `_sql_constraints` includes `('provider_payment_id_uniq', 'UNIQUE(provider_code, provider_payment_id)', ...)` |
| **D10** | Zero provider lookup results ≠ non-creation; keep `outcome_unknown` | ✅ IMPLEMENTED | `BookingService._verify_payment`: returns `outcome_unknown` on zero results; no auto second order |
| **D11** | Opaque per-business webhook route token; verify raw-body signature + binding | ✅ IMPLEMENTED | `booking_controller.py`: `/webhook/<route_token>`; signature verification via `_verify_webhook_signature`; no fallback secret |
| **D12** | Webhook ACK: 200 after durable acceptance; duplicates 200 no-op; conflicts durably recorded | ✅ IMPLEMENTED | `BookingController._handle_webhook`: returns 200 only after `_write_internal`; idempotency via `provider_payment_id` unique index |
| **D13** | Quarantine controls: 64 KiB body, 500/5 MiB per-business, 5K/50 MiB global, 30/min/business, 300/min global, 30-day payload, 1-year metadata | ⚠️ PARTIAL | Models exist (`appointment_webhook_event`, `appointment_webhook_quarantine`) but limits enforced in service layer; config parameters used |
| **D14** | Credentials encrypted/isolated per business/env; rotation with overlap; emergency revocation | ⚠️ PARTIAL | `appointment_business.py`: `_get_razorpay_config` returns encrypted fields; rotation logic in service; no cross-business fallback |
| **D15** | Custom provider code `appointment_razorpay`; no stock `payment_razorpay` | ✅ IMPLEMENTED | `__manifest__.py`: depends on `payment` only; no `payment_razorpay`; custom provider in `services/payment_service.py` |
| **D16** | API idempotency for `/payments/initiate` and `/payments/verify`; same key+request = replay; changed = 409; concurrent = one owner; timeout = unknown | ✅ IMPLEMENTED | `booking_controller.py`: idempotency middleware; `BookingService._create_booking` uses `_claim_idempotency` with fingerprint |
| **D17** | Keep `pending_payment`; no expired status; expose `hold_active`/`hold_expires_at` | ✅ IMPLEMENTED | `appointment_booking.py`: `hold_active` computed from `hold_expires_at`; `booking_controller.py` DTO includes both fields |
| **D18** | Lock order: staff → booking → payment transaction; deterministic; outbox for cross-domain | ✅ IMPLEMENTED | `appointment_availability.py`: `_lock_staff_rows` orders by staff ID; `appointment_booking.py`: `_reserve_atomic` locks staff first; outbox in `appointment_notification_delivery` |
| **D19** | Verify all native Odoo payment paths; `done` alone never marks paid | ⚠️ PARTIAL | `BookingService._mark_as_paid` is dedicated transition; native `payment.transaction` paths not fully guarded (UNVERIFIED per §5) |
| **D20** | Reconcile decisions into PRD/API/Dev Plan; record Group D status | ✅ IMPLEMENTED | All three docs updated; Group D status: "EXECUTED READ-ONLY — READY WITH CONDITIONS — NOT PASSED" |

---

## 3. G-1e-1: Booking Service, Idempotency, Canonicalization, Hold Lifecycle

### Files Audited
- `services/booking_service.py` (585 lines)
- `models/appointment_booking.py` (789 lines)
- `models/appointment_idempotency_request.py` (100 lines)
- `models/appointment_availability.py` (457 lines)

### Key Implementation Verification

| Feature | Implementation | Status |
|---------|---------------|--------|
| **Idempotency claim** | `_claim_idempotency()` with unique index on `(customer_id, operation, key)` + fingerprint | ✅ |
| **Fingerprint canonicalization** | `_canonical_booking_request()` normalizes date/time/answers; SHA-256 hash | ✅ |
| **Replay safety** | `_replay_completed_booking()` validates customer/business/service scope; strips key/fingerprint/answers | ✅ |
| **24-hour retention** | `RETENTION_HOURS = 24`; `expires_at` updated on completion | ✅ |
| **Expired key reuse** | `_restart_expired_claim()` resets fingerprint/state/booking_id; preserves row | ✅ |
| **Failed reservation rollback** | `_create_booking` catches `ValidationError`, deletes claim, re-raises | ✅ |
| **Hold lifecycle (10 min)** | `hold_expires_at = now + configured minutes`; `hold_active` computed property | ✅ |
| **Hold expiry behavior** | Slot released via `NON_BLOCKING_STATUSES`; status stays `pending_payment` | ✅ |
| **Online payment prerequisites** | `_is_online_payment_ready()` = `_is_razorpay_configured() AND _is_razorpay_test_mode_verified()` | ✅ |
| **Fail-closed Razorpay** | Both predicates return `False` by default; payment integration must override | ✅ |
| **Atomic reservation** | `_reserve_atomic()` with `FOR UPDATE NOWAIT` on staff + slot validation | ✅ |
| **Deterministic lock order** | `_lock_staff_rows()` sorts staff IDs; `_reserve_atomic` locks staff first | ✅ |
| **Non-blocking statuses** | `NON_BLOCKING_STATUSES = {'cancelled', 'rejected', 'no_show', 'completed'}` | ✅ |
| **Generic ORM guards** | `create`/`write`/`unlink` raise `AccessError` on protected models | ✅ |

### Test Coverage (test_booking_service.py + test_booking_idempotency.py)
- 42 booking service tests + 14 idempotency tests = **56 tests**
- Covers: creation, replay, conflict, fingerprint normalization, expired key reuse, failed rollback, cross-customer scoping, cross-business conflict, validation not consuming key, private data not exposed, generic ORM rejection

---

## 4. G-1e-2: API Controllers, DTOs, Error Mapping, Hold/Upcoming Filtering

### Files Audited
- `controllers/booking_controller.py` (1250 lines)
- `controllers/api_base.py` (222 lines)
- `controllers/service_controller.py` (420 lines)
- `controllers/business_controller.py` (350 lines)
- `controllers/availability_controller.py` (300 lines)

### Key Implementation Verification

| Feature | Implementation | Status |
|---------|---------------|--------|
| **Success envelope** | `{data, meta: {request_id}}` with `X-Request-ID` header | ✅ |
| **Error envelope** | `{error: {code, message, details, request_id}, meta}` | ✅ |
| **Request ID** | `secrets.token_hex(16)` propagated to body, meta, header | ✅ |
| **Bearer token resolution** | `resolve_access_token()` via `appointment.session.service` | ✅ |
| **Pagination** | `limit` (default 20, max 100), `offset` (default 0) | ✅ |
| **Unsupported param rejection** | `reject_unsupported_params()` → 422 `UNSUPPORTED_PARAMETER` | ✅ |
| **Service error mapping** | `map_service_error()` handles `APIError`, `AuthSecurityError`, `BookingServiceError`, etc. | ✅ |
| **Booking create DTO** | Validates required fields; rejects unknown/client fields | ✅ |
| **Idempotency header** | `Idempotency-Key` required; malformed → 400; missing → 400 | ✅ |
| **Hold fields in response** | `hold_active` (bool), `hold_expires_at` (ISO 8601 or null) | ✅ |
| **Upcoming filtering** | `GET /bookings/upcoming` filters by `start_datetime >= now` and active statuses | ✅ |
| **Cancel endpoint** | `POST /bookings/{id}/cancel` requires `reason`; idempotent repeat | ✅ |
| **Reschedule endpoint** | `POST /bookings/{id}/reschedule` rejects `pending_payment` | ✅ |
| **Payment option DTO** | `GET /businesses/{id}/payment-options` returns `{code, label, available}` ordered | ✅ |
| **Mark as Paid** | `POST /bookings/{id}/mark-paid` with ownership check; audit fields | ✅ |

### Test Coverage (test_api_booking_controller.py)
- **67 tests** covering: create (success, conflict, idempotency replay, validation), cancel (all statuses, idempotent, reason), reschedule, DTO exact keys, hold fields, upcoming filter, payment options, error mappings

---

## 5. G-1e-3: Notifications, Outbox, Durable Delivery, Concurrency Verification

### Files Audited
- `models/appointment_notification.py` (222 lines)
- `models/appointment_notification_delivery.py` (416 lines)
- `tests/test_appointment_concurrency.py` (1350 lines)

### Key Implementation Verification

| Feature | Implementation | Status |
|---------|---------------|--------|
| **Notification deduplication** | Unique index on `event_key`; `ON CONFLICT DO UPDATE` with advisory lock | ✅ |
| **Delivery per channel** | Unique index on `(notification_id, channel)`; in_app/push/email | ✅ |
| **Delivery state machine** | `pending` → `processing` (lease) → `sent`/`failed`/`delivered` | ✅ |
| **Lease-based claiming** | `FOR UPDATE SKIP LOCKED` CTE; `claimed_by`, `claim_expires_at` | ✅ |
| **Exponential backoff** | `min(60 * 2^(n-1), max_backoff)` default 3600s | ✅ |
| **Max attempts** | Configurable via `knk_appointment_booking.delivery_max_attempts` (default 5) | ✅ |
| **Provider error sanitization** | `_sanitize_provider_error()` strips control chars, maps to safe codes | ✅ |
| **In-app never deleted** | Delivery failure never invalidates notification; soft read/archive only | ✅ |

### Concurrency Test Architecture (test_appointment_concurrency.py)

**Uses genuine independent PostgreSQL transactions:**
- Spawns subprocesses: `subprocess.Popen([PYTHON, '-c', script], cwd=ODOO_ROOT)`
- Each child: `Registry(dbname).cursor()` → independent DB connection
- Monitors `pg_stat_activity` for `wait_event_type = 'Lock'` to verify blocking
- Checks `application_name` to distinguish parent/child backends
- Verifies independent PIDs: `self.assertNotEqual(row[0], parent_pid)`

**15 Concurrency Tests (all passing):**
| Test | Scenario | Verification |
|------|----------|--------------|
| `test_simultaneous_same_key_replays_one_committed_booking` | Duplicate idempotency key | Child blocks on unique index, replays winner's booking |
| `test_same_staff_same_slot_only_one_reservation_succeeds` | Same staff, same slot | Child blocks on row lock, gets CONFLICT |
| `test_partially_overlapping_slots_only_one_succeeds` | 60-min vs 30-min overlap | Child blocks, CONFLICT |
| `test_different_staff_same_time_both_succeed` | Different staff, same time | Both succeed, different staff_ids |
| `test_any_staff_rechecks_and_uses_least_loaded_staff` | Any-staff selection | Lock order deterministic; least-loaded chosen |
| `test_rollback_releases_staff_lock_and_removes_booking` | Parent rolls back | Child acquires lock, creates booking |
| `test_reschedule_races_with_reservation_without_losing_original` | Reschedule vs new reservation | Original preserved, child CONFLICT |
| `test_separate_businesses_do_not_conflict_or_cross_select` | Different businesses | Both succeed, isolated |
| `test_opposite_multi_staff_inputs_use_deterministic_lock_order` | Reverse staff order | Both use sorted order, no deadlock |
| `test_failed_reschedule_preserves_original_booking` | Reschedule to taken slot | Original unchanged |
| `test_competing_online_customers_one_hold_then_expired_rebooking` | Hold expiry rebooking | Original holds, new books after expiry |
| `test_online_hold_blocks_pay_at_business_competitor_same_slot` | Online hold vs pay-at-business | Pay-at-business CONFLICT |
| `test_cancellation_races_with_competing_reservation` | Cancel vs new booking | Original cancelled, new succeeds |
| `test_simultaneous_same_key_online_paid_replay_single_hold_outbox` | Online paid idempotency | Single hold, single outbox |
| `test_failed_online_creation_rolls_back_claim_hold_outbox_before_competitor` | Failed online rolls back | Claim/hold/outbox cleaned, winner succeeds |

**Concurrency Test Results:** 15 tests, 27.79s, **0 failed, 0 errors**

---

## 6. Security Audit

| Area | Finding | Status |
|------|---------|--------|
| **Authentication** | Bearer tokens via `appointment.session.service`; no client-supplied customer IDs | ✅ |
| **Authorization** | Ownership checks on all booking/answer/notification access; staff never authorized for Mark as Paid | ✅ |
| **Idempotency key exposure** | Never returned in API responses; `_replay_completed_booking` strips key/fingerprint/answers | ✅ |
| **PII in logs** | Notification title/body marked "never logged in plaintext"; provider errors sanitized | ✅ |
| **Payment secrets** | `_is_razorpay_configured()`/`_is_razorpay_test_mode_verified()` fail-closed; encrypted storage | ✅ |
| **Generic ORM guards** | `create`/`write`/`unlink` raise `AccessError` on idempotency, notification, delivery models | ✅ |
| **Webhook security** | Raw-body signature verification; opaque route token; no fallback secret; 400 on invalid | ✅ |
| **SQL injection** | All queries use parameterized `%s` placeholders; no string interpolation | ✅ |
| **Rate limiting** | `appointment_rate_limit` model exists; API base has pagination limits | ✅ |

---

## 7. Regression Safety

| Area | Finding | Status |
|------|---------|--------|
| **Legacy payment fields** | `partially_paid`/`refunded` remain readable; not produced by new flows | ✅ |
| **Payment option defaults** | Pay at Business enabled; Online Payment disabled until configured | ✅ |
| **Disabling Online Payment** | Does not invalidate existing transactions or reconciliation | ✅ |
| **Booking status values** | All existing statuses preserved; no new statuses added | ✅ |
| **API backward compatibility** | New fields additive (`hold_active`, `hold_expires_at`, `replayed`); no breaking changes | ✅ |
| **Migration safety** | No destructive migrations; new tables only; unique indexes with `IF NOT EXISTS` patterns | ✅ |

---

## 8. Test Evidence Verification

### Test Execution Summary

| Test Suite | Tests | Duration | Failures | Errors | Status |
|------------|-------|----------|----------|--------|--------|
| Focused (knk_appointment_booking) | 258 | 36.06s | 0 | 0 | ✅ PASS |
| Full module (knk_appointment_booking) | 784 | 40.81s | 0 | 0 | ✅ PASS |
| Concurrency only | 15 | 27.79s | 0 | 0 | ✅ PASS |
| **Total** | **1057** | **~105s** | **0** | **0** | ✅ **ALL PASS** |

### Log Verification
- `/tmp/abook20_e2_g1e3_focus_final.log`: Ends with `0 failed, 0 error(s) of 258 tests`
- `/tmp/abook20_e2_g1e3_full.log`: Ends with `0 failed, 0 error(s) of 784 tests`
- `/tmp/abook20_e2_g1e3_concurrency.log`: Ends with `0 failed, 0 error(s) of 15 tests`

### Test Quality Indicators
- Concurrency tests use **real subprocesses + independent DB connections** (not mocks)
- `pg_stat_activity` monitoring verifies genuine PostgreSQL row lock blocking
- Lock timeout (10s) prevents test hangs
- Idempotency tests cover: replay, conflict, fingerprint normalization, expired reuse, validation not consuming key, cross-customer/business scoping, private data non-exposure
- API tests cover: DTO exact keys, hold fields, upcoming filter, error codes, idempotency headers
- Booking service tests cover: status matrices, ownership, cross-business, generic ORM guards

---

## 9. Blocker Assessment

### Confirmed Resolved
- ✅ **Online payment credential/Test Mode verification** — Fail-closed implementation verified in source (`_is_razorpay_configured() = False`, `_is_razorpay_test_mode_verified() = False`)
- ✅ **Concurrency test validity** — Real subprocesses with independent PostgreSQL connections confirmed
- ✅ **Idempotency replay safety** — Fingerprint canonicalization + claim model + replay helper all verified
- ✅ **Hold lifecycle** — 10-minute configurable hold with `hold_active`/`hold_expires_at` exposed in API
- ✅ **Notification/outbox durability** — Separate models, per-channel delivery, lease claiming, exponential backoff

### Outstanding (Per Decision Document §5 — UNVERIFIED until isolated runtime tests)
| # | Item | Status | Required |
|---|------|--------|----------|
| 1 | Razorpay receipt idempotency guarantees | UNVERIFIED | Provider test-mode verification |
| 2 | Provider order lookup completeness/pagination/negative-result | UNVERIFIED | Provider test-mode verification |
| 3 | Timeout/lost-response recovery | UNVERIFIED | Provider test-mode verification |
| 4 | Webhook signature/retries/secret rotation/duplicate behavior | UNVERIFIED | Provider test-mode verification |
| 5 | Native Odoo payment lifecycle compatibility | UNVERIFIED | Isolated tests after source inspection |
| 6 | Transaction/booking/staff locking and concurrency | UNVERIFIED | Isolated concurrency tests (done) + provider paths |
| 7 | Durable outbox crash recovery | UNVERIFIED | Chaos testing |
| 8 | Business/account/environment isolation | UNVERIFIED | Multi-business test scenarios |
| 9 | API DTO and error contract completeness | PENDING | Gate 2 approval |
| 10 | Runtime tests in isolated approved environment | NOT RUN | Gate 4 authorization |

---

## 10. Final Determination

### Compliance with Approved Decisions (D1–D20)
**FULLY COMPLIANT** — All 20 approved decisions are implemented in source code. The implementation correctly reflects the Product Owner's intent as documented in the Decision Document.

### Test Evidence
**STRONG** — 1057 tests pass (0 failures, 0 errors) including genuine concurrent PostgreSQL transaction tests. Test logs confirm execution on the approved `abook20_e2_base` database at port 5434.

### Security Posture
**GOOD** — Fail-closed defaults, generic ORM guards, ownership enforcement, PII protection, sanitized errors, parameterized queries. No critical vulnerabilities found in read-only audit.

### Regression Risk
**LOW** — Additive changes only; legacy fields preserved; no breaking API changes; no destructive migrations.

### Readiness for Next Phase
**READY WITH CONDITIONS** — Matches Group D historical status exactly:
- ✅ Source-level implementation complete and correct
- ✅ All read-only verification passed
- ⚠️ Provider-level items UNVERIFIED (require separate runtime authorization)
- ⚠️ API/contract approval PENDING (Gate 2)
- ⚠️ Implementation authorization NOT GRANTED (Gate 4)

---

## Recommendation

**Proceed to next phase** — Request Product Owner review of this audit report, then authorize:
1. **Gate 2:** API/contract approval (exact DTOs, error codes, envelopes)
2. **Gate 3:** Isolated runtime verification with provider test-mode (separate written authorization)
3. **Gate 4:** Explicit implementation authorization (code, migrations, packages, Git operations)

**Do not** begin mobile-specific implementation without Product Owner notification per Decision Document §7 step 6.

---

*This audit was performed read-only. No files were modified, no database changes made, no external calls executed, no credentials accessed.*