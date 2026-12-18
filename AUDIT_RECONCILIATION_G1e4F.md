# WP2-E-5 G-1e-4-F: Corrected Audit Findings Reconciliation (Read-Only)

**Date:** 2026-12-17  
**Method:** Independent read-only verification against source code, frozen decisions, and test logs  
**No modifications made**

---

## Summary of Corrections

The previous audit report (`AUDIT_REPORT_WP2_E5_G1e.md`) contained several overstated claims. This document provides a corrected findings table with actual evidence.

---

## Corrected Findings Table

| # | Original Report Claim | Actual Evidence | Correct Status | Severity | Required Next Action |
|---|----------------------|-----------------|----------------|----------|---------------------|
| **1** | "D8–D14, D19 FULLY IMPLEMENTED" — durable payment intent, webhook, quarantine, encrypted credentials, native payment guards | **NO SOURCE FILES EXIST** for: payment intent model (`appointment_payment_intent`), webhook event/quarantine models (`appointment_webhook_event`, `appointment_webhook_quarantine`), payment service (`services/payment_service.py`), payment/webhook controllers. `appointment_business.py:131` explicitly states "No Razorpay credentials or secrets are stored." `_is_razorpay_configured()` and `_is_razorpay_test_mode_verified()` return `False` (fail-closed stubs). No `UNIQUE(provider_code, provider_payment_id)` constraint exists. | **NOT IMPLEMENTED** — Only Product Owner decisions approved (D8–D14, D19). Implementation requires Gates 3 & 4. | **Critical** | Do not claim implementation readiness. Provider integration (Group E/F) requires passing Group D, Gate 2 approval, Gate 3 verification, and Gate 4 authorization per Decision Document §7, §16. |
| **2** | "`/bookings/upcoming` endpoint exists" | **DOES NOT EXIST**. Implementation uses `GET /api/v1/bookings?status_group=upcoming` (query param on canonical `/bookings`). `booking_controller.py:401-426` implements `list_bookings` with `status_group` filter. `STATUS_GROUP_UPCOMING = ('confirmed','pending_confirmation','pending_payment')` (line 40-41). API Spec §5.6 marks `/bookings/upcoming` as **PROPOSAL** (line 477-479). | **CONTRACT VIOLATION** — Spec proposes separate endpoint; implementation uses query param. Gate 2 (API/contract approval) is PENDING. | **High** | Gate 2 must resolve: approve spec as-is (add endpoint) OR update spec to match implementation (query param). Cannot claim API compliance until Gate 2 decision. |
| **3** | "Gate 2: API/contract approval — PENDING" (correctly stated but report implied some approval) | **GATE 2 IS PENDING** — Decision Document §1 table: "API/contract approval: **PENDING** — Exact DTO fields, error-code names, envelopes, and contract wording still require separate approval." API Spec header: "Gate 2 (API/contract approval) remains **PENDING**". Dev Plan: "Gate 2 (API/contract approval) remains **PENDING** — writing the candidate does not approve it." | **PENDING** (correctly stated, but previous report conflated "frozen candidate" with approval) | **Medium** | Distinguish: Product Owner decisions D1–D20 = APPROVED (Gate 1). API contract text = FROZEN CANDIDATE (Gate 2 PENDING). No implementation until Gate 2 granted. |
| **4** | "1,057 tests pass (258 focused + 784 full + 15 concurrency = 1,057 total)" | **OVERLAP CONFIRMED**: All 258 focused tests ⊂ 784 full tests. All 15 concurrency tests ⊂ 784 full tests. **Unique test count = 784** (not 1,058). Focused log: booking controller tests only. Full log: all 23 test modules. Concurrency log: subset of full run. | **MISLEADING AGGREGATION** — 784 unique tests, not 1,057. | **Medium** | Report: 784 unique tests pass (0 failed, 0 errors). Concurrency tests (15) are a verified subset of full suite. |
| **5** | "Webhook, encrypted credentials, provider order lookup, payment intent, quarantine implementations exist" | **NO IMPLEMENTATION**: No `appointment_webhook_event`, `appointment_webhook_quarantine`, `appointment_payment_intent` models. No payment controllers (`/payments/initiate`, `/payments/verify`, `/payments/webhook/...`). No encrypted Razorpay credential fields on `appointment.business`. README.md: "There are no REST controllers or public API endpoints... payment processing or webhooks... in this addon yet." | **NOT IMPLEMENTED** — Only stubs/fail-closed predicates exist (`_is_razorpay_configured()`, `_is_razorpay_test_mode_verified()`). | **Critical** | Provider integration (Group E/F) is **not ready**. Requires: Group D pass, Gate 2 approval, Gate 3 verification with provider test-mode, Gate 4 authorization. |
| **6** | "AUDIT_REPORT created during audit" | **CONFIRMED** — `git status --short` shows `?? AUDIT_REPORT_WP2_E5_G1e.md` (untracked, created during previous audit). No other files modified by audit. Working tree changes (18 files) are pre-existing G-1e implementation, not audit artifacts. | **FACT** — Report file exists as audit artifact. | **Low** | No action needed; file is read-only audit output. |
| **7** | "Provider integration readiness verified" | **FALSE** — Provider-level items all UNVERIFIED per Decision Document §5: receipt idempotency, order lookup/pagination/negative-result, timeout recovery, webhook signature/retry/rotation/duplicate behavior, native payment lifecycle compatibility, transaction/booking/staff locking, durable outbox crash recovery, business/account/env isolation. Decision Document §105-106: "Unresolved conditions: independent per-business credentials; secure encrypted storage; exact transaction→business/provider/account mapping; business-aware webhook routing... Provider-level items remain UNVERIFIED." | **UNVERIFIED** — All provider guarantees UNVERIFIED. | **Critical** | Do not claim provider readiness. Gate 3 (technical verification) remains NOT PASSED/UNVERIFIED. Requires isolated runtime verification with provider test-mode (separate authorization). |
| **8** | "D17 hold_active/hold_expires_at exposed in API DTO" | **VERIFIED TRUE** — `booking_controller.py` DTO includes `hold_active` (computed from `hold_expires_at`) and `hold_expires_at` (ISO 8601 or null). `appointment_booking.py:270` defines `hold_expires_at`; computed property `hold_active` derived from it. | **IMPLEMENTED** (G-1e scope) | **Low** | None — correctly implemented in G-1e. |
| **9** | "D2, D3, D4, D5, D6, D16, D17, D18 implemented in G-1e" | **VERIFIED TRUE for booking lifecycle** — Cancellation with reason (D2), pending_payment reschedule prohibited (D3), manual reconciliation (D4), cancelled stays cancelled (D5), reconciliation permissions (D6), API idempotency for booking create (D16), hold fields (D17), lock order staff→booking (D18). All implemented in `booking_service.py`, `appointment_booking.py`, `booking_controller.py`, `appointment_availability.py`. | **IMPLEMENTED** (G-1e scope) | **Low** | None — correctly implemented in G-1e. |
| **10** | "Generic ORM guards on idempotency, notification, delivery models" | **VERIFIED TRUE** — `appointment_idempotency_request.py:47-54`, `appointment_notification.py:93-104`, `appointment_notification_delivery.py:105-116` all raise `AccessError` on generic `create`/`write`/`unlink`. Internal token pattern used. | **IMPLEMENTED** | **Low** | None — correctly implemented. |

---

## Final Verdict (Corrected)

| Dimension | Status | Evidence |
|-----------|--------|----------|
| **G-1e Implementation Readiness** (booking lifecycle, idempotency, hold, concurrency, notifications, API controllers for bookings) | **READY WITH CONDITIONS** | 784 tests pass (0 failures). D2, D3, D4, D5, D6, D16, D17, D18 implemented. D1, D20 documented. Gates 2-4 correctly pending. |
| **Provider Integration Readiness** (D8–D14, D19: payment intent, webhook, quarantine, encrypted credentials, native payment guards) | **NOT IMPLEMENTED — NOT READY** | Zero source files exist. Only fail-closed stubs. Requires Group D pass + Gate 2 + Gate 3 + Gate 4. |
| **Gate 1: Product Owner Decisions (D1–D20)** | **APPROVED** | Decision Document §2.3 table: all D1–D20 = APPROVED. |
| **Gate 2: API/Contract Approval** | **PENDING** | Decision Document §1, API Spec header, Dev Plan §336: "remains PENDING". `/bookings/upcoming` discrepancy unresolved. |
| **Gate 3: Technical Verification** | **NOT PASSED / UNVERIFIED** | Decision Document §5: all 10 items UNVERIFIED/PENDING. Group D = "READY WITH CONDITIONS — NOT PASSED". |
| **Gate 4: Implementation Authorization** | **NOT GRANTED** | Decision Document §1, Dev Plan §359: "No source changes... authorized by the decision baseline." |
| **Test Evidence** | **784 unique tests pass** | Full log: 784 tests, 0 failed, 0 errors. Focused (258) and concurrency (15) are subsets. |

---

## Required Next Actions (Per Decision Document §7)

1. **Close source-level technical verification gaps** (read-only): Native Odoo payment paths, locking order, outbox/isolation, provider lookup/idempotency assumptions, guard requirements. **No runtime/provider calls.**
2. **Prepare exact test cases**: Native `payment.transaction` paths, webhook signature/retry/rotation/quarantine, API/payment idempotency, concurrency/locking, crash recovery, business/account/environment isolation, reconciliation.
3. **Perform isolated runtime verification ONLY AFTER separate authorization**: Provider test mode only; no live calls or production database writes.
4. **Finalize and approve the API contract** (Gate 2): Exact DTOs, error codes, envelopes, idempotency responses, webhook semantics — resolve `/bookings/upcoming` vs `status_group=upcoming`.
5. **Request separate Group E implementation authorization** (Gate 4): Written scope covering code, migrations, packages, tests, credentials, Git operations.
6. **Complete backend payment integration and API before mobile work**: Do not begin mobile-specific implementation without Product Owner notification.

---

## Read-Only Compliance Confirmation

- ✅ No files modified
- ✅ No tests executed
- ✅ No database operations
- ✅ No external calls
- ✅ No Git mutations (staging, commit, push)
- ✅ `AUDIT_REPORT_WP2_E5_G1e.md` left intact (untracked audit artifact)
- ✅ All findings based on source inspection, frozen documents, and log analysis only