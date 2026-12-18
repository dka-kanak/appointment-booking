# AUDIT_REPORT_WP2_E5_GATE_3_EVIDENCE_CLOSURE.md

**Task:** WP2-E-5 Gate 3 — Group D Technical Evidence-Closure Audit (read-only)  
**Audit date:** 2026-12-18  
**Repository:** `/Users/kanak/workspace/appointment-booking`  
**Git baseline:** branch `main`, HEAD `6e7feb475d6a08d267d929f54250584adb0158ad`  
**Odoo source inspected read-only:** `/Users/kanak/workspace/odoo/community/20.0` (Community 20.0), specifically `addons/payment` and `addons/payment_razorpay`.

> **FINAL VERDICT: `GATE 3 CONDITIONAL — SPECIFIC EVIDENCE STILL REQUIRED.`**
>
> The architectural/feasibility questions that prevented closure are now substantially resolved from Odoo 20 source: the native payment engine does expose every required interception surface, the bypass routes are enumerated, and the approved D1–D20 controls can be implemented in a separate custom module without changing Odoo source. No Odoo-source-level technical impossibility was found. However, Gate 3 still cannot be marked fully passed because specific required evidence is not yet recorded in the repository: (1) an approved, written guard/outbox/lock/design evidence package with named interception points and enforcement tests for every native bypass; (2) the R-D1 governance/evidence prerequisites (provider sandbox/secret policy, Gate 3 evidence acceptance criteria, isolated-environment runbook, and authorized reconciliation of stale gate/contract text); and (3) provider-contract confirmation evidence for the exact Razorpay webhook/signature/order semantics that are currently inferred from Odoo's stock implementation rather than confirmed against Razorpay's contract. None of these requires live production credentials or production calls; provider sandbox execution and implementation tests are post-Gate-4 verification items and are explicitly not required for this architecture/feasibility decision.
>
> Gate 3 PASS is therefore not yet supported by the present evidence record; Gate 3 FAIL is not supported either, because no unresolvable technical blocker has been demonstrated. Gate 4 remains **NOT GRANTED** unless separately authorized.

**Scope and safety statement:** This was a read-only audit. No source, existing documentation, test, manifest, ACL, cron, Odoo source file, dependency, database row, or Git history was modified. No database connection, migration, module upgrade, provider API call, credential use, or test execution was performed. No staging, committing, pushing, stashing, resetting, cleaning, rebasing, or branch switching was performed. Exactly one new file was created for this task: this report. All pre-existing modified and untracked files were preserved.

---

## 1. Repository Baseline and Git State

| Item | Evidence recorded by this audit |
|---|---|
| Repository root | `/Users/kanak/workspace/appointment-booking` |
| Branch | `main` |
| HEAD commit | `6e7feb475d6a08d267d929f54250584adb0158ad` (`6e7feb4`) |
| Pre-existing working-tree state | 18 modified tracked files + 7 untracked files = 25 porcelain status lines |
| Files added by this audit | Exactly one: `AUDIT_REPORT_WP2_E5_GATE_3_EVIDENCE_CLOSURE.md` (untracked) |
| Post-audit expected state | Same 18 modified tracked files + 8 untracked files (the 7 prior untracked files plus this report); no tracked file changed |
| Prior evidence treated as settled unless contradicted | G-1e verdict `COMPLETE WITH KNOWN LIMITATIONS`; targeted 123/123; full 795/795; concurrency 16/16; isolated PostgreSQL database `abook20_e2_base` on port 5434; custom Razorpay integration not implemented |

The 18 pre-existing modified tracked files are documentation, appointment booking/API source, and booking tests from the G-1e workstream. The 7 pre-existing untracked files are prior audit/reconciliation reports, the Group D roadmap, and the Group E Product Owner decision document. This audit did not alter or clean any of them.

**Authoritative inputs read:**

1. `WP2-E-5_G1E_COMPLETION_AND_GROUP_D_IMPLEMENTATION_ROADMAP.md` — authoritative G-1e completion verdict, Group D status, R-D1–R-D6 roadmap, provider test boundaries, and gate table.
2. `AUDIT_REPORT_WP2_E5_GROUP_D_TECHNICAL_VERIFICATION.md` — prior independent Group D technical verification; source findings were re-checked rather than accepted blindly.
3. `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md` — approved D1–D20 decisions, gate definitions, and product/payment policy boundaries.
4. `docs/API_SPECIFICATION.md` §1.6, §5.10, §7.0–§7.9, plus status lines — frozen payment API contract candidate, error matrix, webhook/API security requirements, and stale Gate 2 status text.
5. `docs/PRD.md` §9 and status lines — payment policy, online-payment prerequisites, capture rules, manual reconciliation, and stale Gate 2 status text.
6. `docs/DEVELOPMENT_PLAN.md` Stage E/F/gate lines — stage tracking and stale Gate 2 status text.

**Caution on prior evidence:** `AUDIT_REPORT_WP2_E5_G1e.md` contains unsupported claims about implemented payment functionality, port 5434 use, and test counts, and is contradicted by direct source inspection and by the authoritative G-1e-9/G-1e-6 reports. It was **not** used as evidence for any finding in this report. The pre-existing untracked reports were preserved but not treated as authoritative where they conflict with the roadmap or Product Owner decision document.

---

## 2. Sources Inspected, Method, and Evidence Standard

### 2.1 Method

This audit performed static source inspection only:

- Read the custom appointment module's manifest, models, controllers, services, security ACL file, cron data, migrations, and tests.
- Read Odoo 20 Community payment framework source (`addons/payment`) and stock Razorpay provider source (`addons/payment_razorpay`) to verify actual lifecycle methods, routes, access controls, locking, and provider behavior—not documentation claims.
- Inspected Odoo HTTP request/retry/transaction code only to verify concurrency/retry semantics relevant to lock ordering and webhook durability.
- Cross-checked D1–D20 decisions against actual source and recorded evidence state.

No runtime behavior, database state, or external Razorpay API was tested. Static source evidence establishes what the code is capable of and where controls must be added; it does not prove implemented runtime behavior for code that does not exist yet.

### 2.2 Status vocabulary for D1–D20

Exactly the requested five labels are used:

| Status | Meaning in this report |
|---|---|
| `VERIFIED` | Matching source and/or authoritative evidence exists, was directly inspected, and no material gap was found for the decision's current scope. Documentation alone does not earn this label. |
| `PARTIALLY VERIFIED` | Some matching source/evidence exists and was inspected, but named portions remain unverified, stale, or incomplete. |
| `NOT VERIFIED` | A claim exists but was not demonstrated by inspected source/evidence, or evidence is insufficient/contradicted. |
| `IMPLEMENTATION REQUIRED` | The approved decision is a design/implementation requirement whose required payment source does not exist yet (Gate 4 work), not a demonstrated defect in existing code. |
| `BLOCKED` | A dependency or external guarantee prevents verification or implementation at present, or a guard/prerequisite blocks the path pending another decision. |

`IMPLEMENTATION REQUIRED` is not a pass and is not silently counted as verified. In a pre-implementation Gate 3, it marks post-Gate-4 delivery obligations that must not be misrepresented as complete.

### 2.3 Existing custom-module facts independently re-verified

| Inspection point | Verified observation |
|---|---|
| `odoo/knk_appointment_booking/__manifest__.py` | Depends only on `base`, `resource`, `mail`. No `payment` or `payment_razorpay` dependency. |
| Payment implementation inventory | No payment model, controller, service, ACL rule, cron, route, provider code, or payment test file exists in the custom module. `find` for `*payment*` found no custom payment module/implementation. Stock payment code only exists in the separate Odoo source tree. |
| `models/appointment_business.py:147-170` | `_is_razorpay_configured()` and `_is_razorpay_test_mode_verified()` are fail-closed and return `False`. `_is_online_payment_ready()` requires both. |
| `models/appointment_business.py:143-146,182-232` | Approved payment option order is `online`, then `pay_at_business`; effective options are business/service-filtered and online availability is fail-closed. |
| `models/appointment_booking.py:242,319-337,815-...` | Booking stores `payment_option` snapshot; creation validates allowed options; Mark as Paid is a controlled transition restricted to eligible `pay_at_business` bookings with authorization/audit fields. |
| `models/appointment_availability.py:244-...` | `_lock_staff_rows()` serializes staff contention using ascending staff IDs, parameterized `SELECT ... FOR UPDATE`, and a `write_date` semantic no-op to force PostgreSQL row versions under REPEATABLE READ so Odoo's request retry layer sees serialization failures. |
| `controllers/booking_controller.py:147-150,196-199` | Booking DTOs currently hardcode `payment_reference: None` and `reconciliation_required: False`; no payment endpoint exists. |
| `security/ir.access.csv` | Appointment model ACLs are business/manager-scoped for existing models; no payment-model ACLs exist yet. |
| `data/ir_cron.xml` | Only existing auth/notification crons; no payment outbox/webhook/reconciliation crons. |
| `migrations/20.0.1.0.2/pre-migrate.py` | Exists for notification delivery index migration only; no payment migration/backfill exists. |
| `mobile/` | Contains only `.gitkeep`; no mobile implementation. |
| Existing tests | 27 test files with 793 `def test_` methods in the custom module baseline context; prior targeted 123/123, full 795/795, concurrency 16/16 results are accepted as settled for the existing booking/auth/notification foundation. No payment tests exist. |

---

## 3. D1–D20 Evidence-Closure Matrix

Each row records the approved decision's closure state after direct source inspection. "Required closure evidence" identifies what is still missing before Gate 3 can move to PASS; it does not change the approved decision text or payment policy.

| ID | Status | Inspected evidence | Required closure evidence / boundary |
|---|---|---|---|
| **D1** | `PARTIALLY VERIFIED` | Gate model is documented in `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md`; engagement record confirms Gate 1 APPROVED and Gate 2 APPROVED by explicit earlier Product Owner approval. Gate 3 not passed; Gate 4 not granted. However, repository status lines still say Gate 2 `PENDING`: `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md:19`, `docs/API_SPECIFICATION.md` (multiple status lines), `docs/PRD.md:1796`, `docs/DEVELOPMENT_PLAN.md` gate/stage lines. | Authorized documentation reconciliation removing stale Gate 2 `PENDING` text and one consistent gate-status record. Do not re-request Gate 2 approval. Technical/source evidence does not fix governance text by itself. |
| **D2** | `VERIFIED` | `services/booking_service.py` implements customer cancellation of `pending_payment` with mandatory reason/idempotent repeat; cancellation clears hold metadata only and does not change `payment_status` or invoke a refund. Existing tests cover booking cancellation and concurrency; no payment provider/refund integration exists. | Preserve behavior when payment module is added; add cross-domain regression ensuring late/verified payment is not silently refunded or mutated. |
| **D3** | `VERIFIED` | Reschedule policy excludes `pending_payment` (`services/booking_service.py` policy; `models/appointment_booking.py` reschedulable statuses). Existing service/API tests cover rejection. | Preserve behavior under payment integration; add regression if new payment statuses/fields are introduced. |
| **D4** | `PARTIALLY VERIFIED` | Booking-side hold-expiry foundation exists: expired `pending_payment` releases availability without auto-confirming or changing status; `hold_active`/`hold_expires_at` are exposed in DTOs (`models/appointment_availability.py`; `controllers/booking_controller.py:128-184`). No late verified-payment path, manual reconciliation model/action, verified-provider-evidence record, or audit exists. | Implement late-payment/reconciliation state, manual reconciliation with verified evidence, and audit; prove truthful booking truth and no auto-confirm. |
| **D5** | `PARTIALLY VERIFIED` | Cancellation preserves `cancelled` booking state and no reopen/reclaim path exists (`services/booking_service.py`). No immutable payment/provider binding, late-success handler, or preserved verified-payment truth against the original cancelled booking exists. | Implement late-success handling, immutable provider binding, and preservation/reconciliation of verified payment evidence without reopening/reclaiming inventory. |
| **D6** | `IMPLEMENTATION REQUIRED` | Approved permission, immutable-binding, and append-only-audit rules exist in decision/PRD/API docs only. No reconciliation model/service/controller/ACL or append-only audit table exists; `security/ir.access.csv` contains no payment/reconciliation controls; no permissions tests exist. | Implement business/manager-scoped reconciliation permissions, immutable binding, append-only audit/evidence, and tests for unauthorized/immutable/audit behavior. |
| **D7** | `IMPLEMENTATION REQUIRED` | Native source allows manual capture and partial capture: `payment.provider.support_manual_capture` (`full_only`/`partial`) and `capture_manually`; `payment.transaction.action_capture`/`_capture`; `payment.capture.wizard` permits partial capture/void remainder (`wizards/payment_capture_wizard.py`). Appointment module has no payment dependency or capture guard. Business Razorpay account capture configuration is UNVERIFIED. | Implement fail-closed full-automatic-capture enforcement and native capture guards; prove manual/partial paths blocked for appointment transactions. Validate actual test-mode Razorpay account capture configuration in authorized sandbox phase. |
| **D8** | `IMPLEMENTATION REQUIRED` | Approved durable payment-intent state model (including `intent_persisted`, `dispatch_not_started`, `provider_request_in_progress`, `outcome_unknown`, `provider_order_bound`, `known_failed_no_order`) is documented only. No intent model, fields, transition service, dispatch marker, or unknown-outcome handling source exists. | Implement durable intent state machine, persistence before dispatch, transition/conflict rules, and tests for timeout/lost-response and ambiguous outcomes. |
| **D9** | `IMPLEMENTATION REQUIRED` | `UNIQUE(provider_code, provider_payment_id)` immutable binding is documented only. Native `payment.transaction` has `unique(reference)` (`addons/payment/models/payment_transaction.py:175`) but `provider_reference` is not unique and no appointment binding constraint exists. | Implement immutable binding model/constraint, duplicate/conflict handling, and tests. Provider-side global uniqueness remains a post-implementation sandbox/provider-contract verification item (currently NOT VERIFIED). |
| **D10** | `IMPLEMENTATION REQUIRED` | Fail-closed zero/negative provider-lookup and pagination/reconciliation policy is documented only. No provider lookup/reconciliation implementation exists. Provider negative-result and order-lookup semantics are UNVERIFIED. | Implement fail-closed lookup/reconciliation logic and fixtures/mocks; confirm Razorpay order-lookup/negative-result semantics against provider contract/sandbox before final acceptance. |
| **D11** | `IMPLEMENTATION REQUIRED` | No appointment webhook endpoint exists. Stock Razorpay exposes only fixed global route `/payment/razorpay/webhook` (`addons/payment_razorpay/controllers/main.py:17,58-84`) with payload logged via `pprint`; no opaque per-business route token, business/account/environment mapping, no-fallback-secret, or appointment raw-body verifier exists. | Implement exact contract route `/payments/webhook/appointment_razorpay/{route_token}`, raw-byte signature verification, per-business route resolution, size/security limits, and tests; do not expose stock route as fallback. |
| **D12** | `IMPLEMENTATION REQUIRED` | No durable webhook receipt, dedup, conflict, quarantine, lease, retry, or worker model/controller exists. Notification delivery outbox has lease/`SKIP LOCKED`-style mechanics (`models/appointment_notification_delivery.py`, `services/appointment_notification_delivery_service.py`) but is notification-specific and is not a payment webhook receiver or payment outbox. | Implement durable webhook admission/receipt/outbox with commit-before-ack or equivalent crash recovery, dedup, conflicts, leases, retry/backoff, and crash/concurrency tests. |
| **D13** | `IMPLEMENTATION REQUIRED` | No quarantine model/table, size/count limits, admission rate limits, retention/redaction, or cleanup job exists. `data/ir_cron.xml` contains only existing auth/notification crons. | Implement quarantine/admission limits, retention/cleanup cron, and tests for oversize/rate/retention/quarantine isolation. |
| **D14** | `IMPLEMENTATION REQUIRED` | Business model intentionally stores no Razorpay credentials; probes fail closed (`models/appointment_business.py:127-170`). No encrypted per-business/environment credential storage, key handling, rotation/overlap, revocation, or configuration service exists. Stock `payment_razorpay` stores `razorpay_key_id`, `razorpay_key_secret`, and `razorpay_webhook_secret` as plain `Char` fields (`addons/payment_razorpay/models/payment_provider.py:34`) and is not business-scoped. | Implement approved per-business/environment encrypted credential mechanism with access control, rotation/revocation, no plaintext/API exposure, and tests. Do not rely on stock plaintext provider fields. |
| **D15** | `PARTIALLY VERIFIED` | Negative constraint is verified: custom manifest depends only `base`, `resource`, `mail`; no `payment`/`payment_razorpay` dependency; no stock Razorpay provider installed in the custom codebase; custom code absent. Positive integration side (`appointment_razorpay` provider code/custom framework reuse/business-aware adapter) is absent. | Complete separate custom payment integration module without installing/depending on stock `payment_razorpay`; ensure only approved custom provider surface and guards are used. |
| **D16** | `IMPLEMENTATION REQUIRED` | Payment endpoints `/api/v1/payments/initiate`, `/api/v1/payments/{payment_reference}`, `/api/v1/payments/verify` do not exist. Existing booking-create idempotency model/service is booking-specific and not payment idempotency. No payment API conflict/owner/unknown-outcome behavior exists. | Implement contract payment endpoints, auth/ownership/idempotency/conflict/unknown-outcome/rate-limit behavior, envelope/error mapping, and tests without changing customer payment options. |
| **D17** | `VERIFIED` | `pending_payment` remains a status; no expired status exists (`models/appointment_booking.py` status definitions). Hold expiry releases availability without changing status (`models/appointment_availability.py`), and hold DTO fields are exposed (`controllers/booking_controller.py:128-184`). Existing tests cover hold expiry/DTO behavior. | Preserve status truth when payment module is introduced; add cross-domain tests for payment completion/expiry interaction. |
| **D18** | `PARTIALLY VERIFIED` | Existing booking lock protocol is verified: `Availability._lock_staff_rows()` sorts staff IDs, executes parameterized `SELECT ... FOR UPDATE`, and updates `write_date` to force row versions under PostgreSQL REPEATABLE READ; booking reservation locks staff before booking insert/update; reschedule/cancel follow staff-then-booking; Mark as Paid locks booking. No payment transaction lock path, payment outbox lock protocol, or guard against native transaction-first lock inversion exists. | Provide approved lock-order/transaction-boundary design covering native `payment.data`/transaction locks and appointment booking/staff locks; implement outbox/serialization guards and cross-domain concurrency/crash tests. |
| **D19** | `IMPLEMENTATION REQUIRED` | No native payment hooks/guards exist. Odoo 20 native lifecycle is fully open: `action_confirm` → `_set_done` + `_try_post_process`; `action_capture`/`_capture`; partial `payment.capture.wizard`; `capture_manually`; `action_refund`/`_refund`; `action_void`/`_void`; `_record` + `payment.data._cron_process`; post-processing cron; public/portal routes; generic `_post_process`; all operate on company-scoped native provider/transaction records with no appointment-business check. | Implement and prove guards at every native mutation/state/processing/creation/route entry point, including system/cron paths, and prevent appointment data from entering stock Razorpay/provider flows. |
| **D20** | `PARTIALLY VERIFIED` | D1–D20 decisions are recorded in `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md` and referenced in PRD/API/Development Plan/roadmap. However, stale Gate 2 `PENDING` text remains in repository docs, and prior untracked reports contain unsupported implementation/port claims. Read-only audit preserved all existing files. | Authorized reconciliation of stale gate/contract status lines and correction/supersession of misleading untracked reports through proper process; maintain traceability that this report does not overwrite prior reports. |

**Matrix conclusion:** D2, D3, and D17 are verified existing booking/API foundations. D1, D4, D5, D15, D18, and D20 are partial. D6–D14, D16, and D19 are implementation-required payment/control decisions; none may be reported as implemented or verified before Gate 4 implementation and acceptance testing. No approved decision is changed by this audit.

---

## 4. Native Odoo 20 Payment Lifecycle and Bypass Surface

### 4.1 Verified native lifecycle (read-only source inspection)

Source root: `/Users/kanak/workspace/odoo/community/20.0/addons/payment` and `addons/payment_razorpay`.

| Native capability | Verified source behavior | Gate 3 implication |
|---|---|---|
| Provider selection | `payment.provider._get_provider_domain()` returns only `[("code", "=", provider_code)]`; `_find_available_providers()` filters module state/company/published/country/currency/payment methods/amount but has **no appointment-business filter**. Provider has `company_id` (`res.company`), `code`, `is_live`, `is_published`, `capture_manually`, `support_manual_capture`. | A native/company-level provider cannot by itself enforce per-business isolation or online prerequisites. Custom guards/business-aware routing are required. |
| Transaction creation | `payment.transaction.reference` has `unique(reference)` constraint (`payment_transaction.py:175`); `provider_reference` has no uniqueness constraint. `write()` is blocked unless `payment_safe_write=True` in context. `action_confirm` uses `payment_safe_write=True` and calls `_set_done()` then `_try_post_process()`. | Manual confirmation can set a native transaction to done and trigger post-processing without provider verification. Reference uniqueness is not enough to bind an immutable provider payment ID; custom constraint is required. |
| Capture | `action_capture` opens `payment.capture.wizard` when capture is manual/partial; wizard `action_capture` invokes `source_tx.sudo()._capture(amount_to_capture=...)` for authorized transactions and can void remaining amount. `_capture()` is callable directly. Provider/model config supports `capture_manually` and `support_manual_capture` values including `partial`. | Full automatic capture is not a native default invariant. Manual/partial capture must be disabled/guarded for appointment flows and also verified in the actual business provider account. |
| Refund / void | `action_refund`/`_refund` and `action_void`/`_void` mutate native transactions and can be called by users/system with native rights. | Refund/void must not bypass appointment business/evidence/state rules or mutate booking truth automatically. Guards are required even when UI is hidden. |
| Payment data recording and processing | `_record(payment_data)` creates `payment.data` and triggers `payment.processing_cron`. `_run_processing` locks that cron and triggers `method_direct_trigger()` sudoed. `payment.data._cron_process()` processes pending payloads as superuser with `payment_safe_write=True`, using `try_lock_for_update()` on transaction and payment-data rows. `_process()` updates transaction state then validates amount as needed. | Native webhook/processing durability is not webhook receipt durability. `_record` commits only as part of the caller's transaction; a failed transaction can lose accepted provider data, and processing is asynchronous. Appointment webhook must persist receipt/outbox before acknowledgement and must not rely solely on native post-processing. |
| Post-processing and crons | `payment.transaction._cron_post_process()` scans unprocessed transactions (up to 24 hours) and `_post_process_with_lock()` locks transactions via `try_lock_for_update()`. Generic `_post_process()` only sets `is_post_processed=True`; provider/appointment hooks would run inside these locks. `payment.processing_cron` runs `payment.data._cron_process()` as `base.user_root`; `payment.post_processing_cron` runs post-processing and is initially inactive/toggled/triggered. | Appointment post-processing hooks would execute inside native transaction-first locks and as superuser, risking lock inversion with booking/staff locks and bypassing user ACLs if not explicitly scoped/fail-closed. |
| Access control | `payment/security/ir.access.csv` grants system-only ACLs for providers/methods/transactions/data plus company-scoped record rules; `payment.capture.wizard` is available to internal users with creator rule. | Internal/admin/system users or crons with payment access can invoke native actions unless appointment guards deny them. Company-scoped access is not business-scoped access. |
| Public routes | `payment/controllers/portal.py`: `GET /payment/pay`, `POST/JSON-RPC /payment/transaction`, `GET /payment/confirmation`, `GET /my/payment_method`, `POST /payment/archive_token`; `payment/controllers/payment_status.py`: `/payment/status`, `/payment/process` (`_run_processing`). `_create_transaction` validates provider active/published, payment method/token ownership, creates sudoed transaction, and monitors transaction—but has no appointment-business scoping. | These native routes can create/process/display transactions outside the approved appointment payment API. They must be guarded/disabled for appointment provider/flow or overridden fail-closed; merely not linking them in mobile is insufficient. |
| Stock Razorpay addon | Provider code `razorpay`; credential fields `razorpay_key_id`, `razorpay_key_secret`, `razorpay_webhook_secret` are plain `Char` fields restricted by group but not per-business encrypted. Fixed routes `/payment/razorpay/webhook` and `/payment/razorpay/return`; webhook logs full payload via `pprint.pformat`; signature computed by `_razorpay_calculate_signature` with webhook secret and verified via `payment_utils.verify_signature` (`consteq`); webhook locates transactions by provider code plus reference/description. No route token, quarantine, dedup, body limit, or business/account/environment binding. | D11–D15 explicitly require a separate `appointment_razorpay` integration and prohibit stock route/fallback. Stock Razorpay is unsuitable as the appointment surface and must not be installed/depended on by the custom module. |

### 4.2 Mandatory native bypass inventory (must be guarded by D19)

The custom integration must account for **all** of these paths, not only the UI or new appointment endpoints:

1. `payment.transaction.action_confirm()` and `_set_done()` (manual/ORM confirmation).
2. `payment.transaction.action_capture()`, `_capture()`, and `payment.capture.wizard.action_capture` (including partial capture and void remainder).
3. `payment.provider.capture_manually` / `support_manual_capture` configuration paths.
4. `payment.transaction.action_refund()` / `_refund()` and `action_void()` / `_void()`.
5. `payment.transaction._record()` → `payment.data.create()` → `payment.processing_cron` → `_run_processing()` → `payment.data._cron_process()` → `_process()`.
6. `payment.post_processing_cron` → `_cron_post_process()` → `_post_process_with_lock()` → `_post_process()`.
7. Public/portal routes: `/payment/pay`, `/payment/transaction`, `/payment/confirmation`, `/payment/status`, `/payment/process`, `/my/payment_method`, `/payment/archive_token`.
8. Generic ORM creation/writes/unlinks/state changes and direct RPC calls by internal users or administrators with payment rights, plus cron/system paths running as superuser.
9. Stock Razorpay routes `/payment/razorpay/webhook` and `/payment/razorpay/return` (must never act as a fallback for appointment payments).

**Feasibility finding:** Odoo 20 methods and controllers are model/controller inheritance points; a separate module can override/guard these paths, restrict provider creation/usage, lock the provider surface, and fail closed for appointment transactions/providers without editing Odoo source. That establishes implementation feasibility, not implementation evidence. The guard design and tests do not exist yet.

### 4.3 Critical blocker analysis — native lifecycle

**Closure status: architecture feasible; implementation evidence required.**

- No native provider/transaction fields bind a record to an appointment business, booking, provider account, or environment. Any solution relying on stock provider records alone would fail business/merchant isolation.
- Native `_record()`/processing and `_post_process_with_lock()` create transaction-first lock paths and run as system; appointment code must not acquire staff/booking locks inside these hooks without a defined lock protocol. The safer architecture is a durable custom webhook/outbox that commits provider receipt first, then processes appointment effects under an explicit, deadlock-free order with idempotency and conflict detection.
- Native acknowledgement/durability must not be conflated with appointment webhook acknowledgement. The appointment webhook contract must not return success merely because a volatile transaction or native processing request was scheduled.
- All native bypass paths must fail closed for appointment provider/transactions and be covered by negative tests; hiding menus/routes is not a guard.

---

## 5. Critical Analysis — Business and Merchant Isolation

### 5.1 Verified findings

- **Native provider model is company-scoped, not appointment-business-scoped.** `payment.provider` links to `res.company` via `company_id`, and `_find_available_providers()` filters by company among other provider attributes; it never reads `appointment.business`. `_get_provider_domain()` searches by provider `code` only. The provider code `appointment_razorpay` does not exist.
- **Native public transaction creation is not business-aware.** `payment/controllers/portal.py::_create_transaction` validates an active/published provider, payment method/token ownership, and creates a sudoed `payment.transaction`, but has no appointment business, route-token, or booking ownership check.
- **Native access is company-scoped/system-scoped.** Payment models use system-only ACLs plus company record rules; purchase/internal/system users with payment rights can traverse native provider/transaction flows without a business boundary. Company-level record rules do not separate two appointment businesses under the same company.
- **Stock Razorpay credentials are not suitable for per-business accounts/environments.** `addons/payment_razorpay/models/payment_provider.py` defines `razorpay_key_id`, `razorpay_key_secret`, and `razorpay_webhook_secret` as plain `Char` fields and stock setup creates one global/company webhook secret/account context. There is no per-business account, environment, route token, encryption, rotation, or revocation mechanism.
- **Custom module is fail-closed but not integrated.** `appointment.business` intentionally stores no credentials (`models/appointment_business.py:127-132`); `_is_razorpay_configured()` and `_is_razorpay_test_mode_verified()` return `False` (`:147-170`). This properly prevents accidental online-payment exposure but provides no implementation to verify.

### 5.2 Feasibility assessment

Business isolation is **technically achievable without modifying Odoo source** by:

1. Using an opaque, unguessable per-business route token to resolve the business, provider account, and environment server-side for webhooks; never trusting business IDs, action IDs, booking IDs, or payment IDs supplied by the client/provider amount fields.
2. Storing per-business/per-environment encrypted credentials and route/server secrets in a dedicated model with restricted private helper access (or an approved secret backend), not in stock `payment.provider` plaintext fields or business-readable fields.
3. Creating a separate custom provider surface (`appointment_razorpay`) with fail-closed overrides that deny appointment transactions/providers on native routes and actions, and with business-aware request/payment resolution.
4. Enforcing database constraints and ownership checks for business, service, booking, provider account, and environment on every payment intent/binding, provider call, webhook, and reconciliation action.
5. Making all optional/unknown configuration fail closed: unconfigured business, non-verified test mode, ambiguous route token, wrong environment/account, or unverified mapping must not create/confirm/rebind/refund.

Merchant/account isolation requires that each business's provider payment be created and verified only against that business's configured account/environment. A shared Razorpay account across businesses would violate the approved model unless separately approved; this audit does not approve or introduce any such sharing. Online availability remains gated by the existing predicates and approved policy; no new customer payment option is introduced.

### 5.3 Evidence still required

- Written data-model/access-control design naming the encrypted credential storage, route-token lifecycle, business/account/environment resolution, and native deny rules.
- Implemented models/constraints/services/guards and tests proving cross-business/cross-environment/cross-company denial, no fallback credentials/routes, and no enumeration through errors/rates.
- In the authorized post-implementation phase, test-mode Razorpay evidence for per-business account/webhook configuration and capture mode. This needs provider test-mode access only at that phase; **no live credentials or production calls are required for this architecture Gate 3 decision**.

---

## 6. Critical Analysis — Payment Intent and Binding Integrity

### 6.1 Verified findings

- The approved durable intent state model (including pre-dispatch persistence, in-progress, unknown outcome, bound, and known-failed-no-order states) is documented only. No custom intent model, field, service, transition, or dispatch marker exists.
- No immutable provider-payment binding exists. Native `payment.transaction` provides `unique(reference)` (`payment_transaction.py:175`) and a non-unique `provider_reference`; it has no appointment business, booking, provider account, environment, or immutable provider-payment-ID binding.
- `booking_controller.py:147-150,196-199` currently hardcodes `payment_reference: None` and `reconciliation_required: False`; no online payment reference can be created.
- Existing booking-create idempotency (`appointment.idempotency.request` and `booking_service.py`) is booking-specific and does not provide payment API idempotency, payment intent persistence, or provider-order lookup semantics.
- Provider-side global uniqueness of payment/order IDs and negative-result/order-lookup semantics are external Razorpay contract properties; they are **NOT VERIFIED** from the inspected Odoo source alone. Odoo source only proves how stock Razorpay constructs/verifies its own integration; it is not a formal Razorpay contract test.

### 6.2 Feasibility assessment

A durable custom intent/binding model is feasible and required. At minimum, design evidence must demonstrate:

1. Intent persisted with server-generated reference/idempotency identity **before** provider dispatch; transaction commit/rollback behavior leaves no false "known failure" after an uncertain dispatch.
2. Stored intent includes trusted business, customer ownership, booking, amount/currency/options snapshot, provider environment/account, and state/version; client-supplied amounts/business/ownership are never trusted.
3. Provider order/payment binding is immutable after confirmation; unique constraint(s) for provider identity and conflict detection prevent rebinding to another booking/business/customer.
4. Repeated verify/initiate calls and concurrent duplicates resolve to one intent/binding, return deterministic contract outcomes, and never create/confirm a second payment.
5. Unknown outcomes are explicit, fail closed from auto-confirm/refund/rebind, and are routed to reconciliation rather than guessed as failure/success.
6. Late/duplicate provider events cannot alter a terminal binding, cross business/environment boundaries, or silently confirm a cancelled/expired booking; they are preserved as evidence and quarantined/reconciled per approved policy.
7. Implementation tests use mocks/fixtures for timeout, lost response, duplicate callbacks, conflicting payment IDs, and zero/negative lookup results. Provider contract confirmation (including exact lookup/negative semantics and global uniqueness) remains required before final acceptance of provider-dependent items.

### 6.3 Evidence still required

- Written intent/binding/idempotency design with state transition table, failure injection points, unique constraints, and conflict resolution.
- Implemented models/services/constraints/API behavior and tests proving pre-dispatch persistence, immutability, cross-ownership/business denial, duplicate/unknown-outcome handling, and no auto-confirm/refund/rebind.
- Provider-contract evidence for Razorpay order/payment lookup and uniqueness semantics (test-mode sandbox phase after authorization; not a requirement for live production calls or this architecture gate).

---

## 7. Critical Analysis — Locking, Concurrency, and Transaction Boundaries

### 7.1 Verified existing booking lock protocol

- `Availability._lock_staff_rows()` (`models/appointment_availability.py:244-...`) sorts unique staff IDs, reads/locks them in ascending order with parameterized `SELECT ... FOR UPDATE`, and performs a semantic no-op `write_date` update on each acquired row. The documented reason is PostgreSQL REPEATABLE READ snapshot semantics: a waiter with a stale snapshot must receive a serialization failure so Odoo's HTTP retry layer re-executes with a fresh snapshot.
- Reservation flows lock staff before inserting/updating the booking; reschedule/cancel lock staff (including current/new staff ordering) before mutating booking rows. Mark as Paid locks the booking row only. Existing concurrency tests (16/16 settled) cover existing booking/auth/notification concurrency, not payment cross-domain concurrency.
- `odoo/http/retrying.py` confirms Odoo's HTTP request layer retries serialization failures (up to `MAX_TRIES_ON_CONCURRENCY_FAILURE = 5`), rolling back and retrying the request function, and commits on success. `odoo/sql_db.py` confirms cursor commit/rollback/savepoint semantics. Retry executes the whole request again, so non-idempotent side effects inside a request are unsafe.

### 7.2 Verified native payment lock paths and hazard

- `payment.data._cron_process()` (`addons/payment/models/payment_data.py:40-75`) locks pending transactions (`txs_to_lock.try_lock_for_update()`) and then `payment.data` via `try_lock_for_update()`; if all locks are not acquired it rolls back rather than proceeding. It writes with `payment_safe_write=True` as superuser.
- `payment.transaction._post_process_with_lock()` (`payment_transaction.py:1350-...`) locks transactions via `try_lock_for_update()`; `_post_process()` runs after that lock; post-processing cron runs as `base.user_root`.
- `payment.transaction._run_processing()` locks the processing cron and directly triggers it sudoed; `_record()` triggers it after creating `payment.data`.
- **Lock-order inversion risk:** Existing booking code uses staff/booking locks (and booking creation idempotency before staff). Native payment processing uses transaction-first (and payment-data) locks. If an appointment hook invoked inside native transaction/post-processing locks tries to acquire staff or booking locks, concurrent booking flow could hold staff/booking and wait on transaction while native processing holds transaction and waits on booking/staff → deadlock/serialization loop. Conversely, writing appointment state under native superuser transaction locks without explicit design can violate access boundaries and fail after retry.
- **Transaction boundary risk:** Webhook receipt/acknowledgement must be tied to committed durable state. Native `_record()` only creates a `payment.data` row and triggers a cron in the caller's transaction; it is not by itself an independent durable inbox/quarantine. A crash/rollback can lose receipt, while retries can duplicate effects unless admission is idempotent and committed before acknowledgement.

### 7.3 Required closure design evidence

Before Gate 3 PASS, the evidence package must include a written, approved transaction/lock protocol that:

1. States the canonical lock order and forbids acquiring staff/booking locks inside native `payment.data`/transaction post-processing locks; uses a durable webhook receipt/outbox as the transaction boundary and processes appointment effects in a separate, controlled worker or after receipt commit.
2. Defines idempotency/dedup keys and unique constraints at webhook receipt, processing, binding, and booking-confirmation layers so retries are safe.
3. Handles native cron/concurrency locks explicitly (skip/rollback/defer, never blocking HTTP acknowledgement on heavy booking locks).
4. Defines retry/backoff and conflict/quarantine behavior for serialization failures, duplicate events, and simultaneous booking/payment transitions.
5. Provides cross-domain concurrency/crash-recovery tests on the approved isolated database (not the protected default cluster): parallel webhook/confirm/cancel/expire/refund attempts, duplicate deliveries, worker crash after receipt commit/before effect, and lock-order tests.

No payment lock protocol or concurrency test exists yet; existing 16/16 booking concurrency evidence cannot be reused as payment concurrency proof.

---

## 8. Critical Analysis — Webhook Durability, Quarantine, and Reconciliation

### 8.1 Verified gaps in native and custom implementation

- **Stock Razorpay is not a secure/durable appointment webhook receiver.** `addons/payment_razorpay/controllers/main.py` exposes only the fixed route `/payment/razorpay/webhook` (plus `/payment/razorpay/return`), logs the full payload with `pprint.pformat`, computes a signature using `_razorpay_calculate_signature`, verifies with `payment_utils.verify_signature` (constant-time comparison), then records/processes payment data through native transaction logic. It has no opaque per-business route token, business/account/environment-specific secret lookup, no-fallback-secret rule, body-size limit, durable receipt/inbox decoupled from transaction processing, dedup/conflict quarantine, admission rate limit, retention/redaction, or lease-based retry worker.
- **The custom module has no payment webhook endpoint at all.** Its controller inventory contains no `/payments/webhook/...`; `data/ir_cron.xml` contains only auth/notification crons; no receipt/quarantine/reconciliation model exists.
- **Notification delivery outbox is not reusable as-is for payments.** The existing `appointment.notification.delivery` model and service demonstrate a reusable local pattern for private durable rows, lease/`SKIP LOCKED`-style claim, retry and delivery state, but they are notification-specific and contain no provider verification, route-token resolution, payment identity uniqueness, conflict quarantine, payment-state reconciliation, or financial audit semantics. It is evidence of feasibility, not a payment outbox.
- **Reconciliation controls are absent.** No manual reconciliation action/model, verified-evidence recording, business/manager permission check, append-only audit/evidence, immutable provider binding, or late/cancelled-payment preservation exists. Mark as Paid is the approved Pay-at-Business controlled transition only and does not provide online-payment reconciliation.

### 8.2 Feasibility assessment and mandatory evidence

The approved controls are implementable in a separate custom module without editing Odoo source, provided the design proves:

1. **Durable admission before acknowledgement.** The webhook handler resolves a valid route token/business/account/environment and verifies raw-body signature with the matching per-business secret; it commits a durable receipt (and immutable dedup/conflict state) before returning the provider-accept acknowledgement. It never returns success merely because a native cron was triggered or a native `payment.transaction` row changed. Provider retry after lost response must hit idempotent receipt semantics.
2. **Exact raw-byte contract.** Preserve raw request bytes in memory for signature verification only (never JSON re-serialization). Reject oversize requests (contract maximum 64 KiB) with `400` **without** retaining raw body; retain only approved metadata/redacted error evidence. Provider header names/signature algorithm/encoding, event-ID fields, retry/rotation behavior, and payload schema must be confirmed against Razorpay's contract—these are currently **UNVERIFIED** despite stock Odoo showing one implementation pattern.
3. **No fallback route/secret.** Only `/payments/webhook/appointment_razorpay/{route_token}` may be used for appointment payments. Missing/invalid route token, unknown business, disabled configuration, mismatched environment/account, missing secret, or bad signature must fail closed. There must be no fallback to `/payment/razorpay/webhook`, another business's secret, a global secret, or a previous unexpired/revoked secret unless explicitly approved rotation policy permits overlap.
4. **Durability, leases, and crash recovery.** Receipt rows are committed independently of downstream processing; a worker claims work with leases/`SKIP LOCKED`, retries transient failures with backoff, releases expired leases, and safely resumes after crash before/after booking effect. No double-confirm/double-refund/double-notify effects under redelivery or concurrent workers.
5. **Dedup, conflict, and quarantine.** Repeated identical events dedup idempotently. Same provider identity with conflicting business/account/environment/amount/booking/intent or malformed/unsupported/oversize/admission-limited payloads are quarantined with bounded, redacted evidence; quarantine isolation prevents poison events blocking valid events. Admission rate limits and retention/cleanup/redaction jobs are required. No unbounded raw-body or secret retention.
6. **Truthful late/cancelled handling.** Valid late payments for expired/cancelled bookings are preserved as verified payment truth/evidence (not discarded or reinterpreted as booking confirmation) and routed to manual reconciliation if needed; no auto-reopen/reclaim/auto-refund/auto-rebind. Cancelled/expired bookings are never auto-confirmed by webhook. Reconciliation permissions, verified evidence, append-only audit, and immutable provider binding must be implemented per D4–D6.
7. **Observability and privacy.** Do not log full webhook payloads or secrets; stock Razorpay's full-payload logging must not be reproduced. Error responses/logs must not leak credentials or allow business enumeration.

### 8.3 Provider-guarantee boundary

Razorpay's real webhook signature/header details, event schema/event-ID uniqueness, retry schedule, secret rotation semantics, receipt idempotency/order lookup/global uniqueness, and capture configuration remain **NOT VERIFIED** until authorized test-mode sandbox verification. This is a post-implementation provider-guarantee acceptance item; it does not block this architecture/feasibility Gate 3 decision and must **not** be satisfied by live production credentials or production calls. It does mean Gate 3 cannot be marked PASS on the claim that provider guarantees are already proven.

---

## 9. Critical Analysis — Payment API, Security, and Mobile Boundary

### 9.1 Verified current state

- No `/api/v1/payments/*` endpoint, payment controller/service, payment DTO implementation, payment ACL, or payment rate-limit bucket exists. `booking_controller.py` hardcodes `payment_reference: None` and `reconciliation_required: False` in booking DTOs (`:147-150,196-199`).
- `docs/API_SPECIFICATION.md` §7.0–§7.9 defines the frozen review-candidate contract: `POST /api/v1/payments/initiate`, `GET /api/v1/payments/{payment_reference}`, `POST /api/v1/payments/verify`, and provider-facing `POST /payments/webhook/appointment_razorpay/{route_token}`. The webhook is outside `/api/v1/`, is not a customer/mobile API, and takes no customer token/cookie/CSRF/API key; it uses raw-body provider signature verification. Oversize bodies (64 KiB per contract) are rejected `400` without raw-body retention. Error/status mapping, ownership, and idempotency requirements are specified in §1.6/§7.
- The existing booking API already uses `{data, meta}` / `{error, meta}` envelopes, request IDs, bearer access-token resolution of the authenticated customer, and no client-supplied customer identity. Those conventions are reusable for the payment API; existing booking API tests do not verify payment API behavior.
- The existing appointment module has no `/payments/initiate` or `/payments/verify`; online payment remains fail-closed and unavailable.
- `mobile/` contains only `.gitkeep`. The contract specifies mobile-client behavior, but no mobile code or real-device/payment test exists. Mark as Paid and manual reconciliation have no customer/mobile endpoint and must remain that way.
- Approved customer options remain `online` and `pay_at_business`; online remains gated by per-business configuration and Test Mode verification. This audit does not add options or alter payment policy.

### 9.2 Security findings and feasibility

- **Native public routes are an alternate ingress.** `/payment/pay`, `/payment/transaction`, `/payment/confirmation`, `/payment/status`, `/payment/process`, `/my/payment_method`, and `/payment/archive_token` can create/process/display native transactions and are not appointment-business-aware. Appointment security requires explicit deny/redirect/override guards for appointment provider/transactions and routes that fail closed—not merely absent mobile links.
- **Native ORM/UI/admin/cron paths are alternate mutation surfaces.** `action_confirm`, capture/refund/void, generic write with `payment_safe_write`, and processing/post-processing crons can change financial state without appointment authorization. D19 guards must cover these paths too.
- **Credential and log exposure risks are concrete.** Stock Razorpay stores credentials in plain `Char` provider fields and logs full webhook payloads via `pprint`; the custom integration must not depend on/install stock Razorpay for appointment flows and must implement encrypted per-business/environment credentials, redaction, access-controlled secret helpers, rotation/revocation, and no secret exposure in APIs/logs/errors.
- **API contract is sufficient as design input.** The existing contract text defines auth, ownership resolution, direct client-forbidden fields, provider verification boundary, status/error mapping, idempotency and mobile behavior. It is a contract candidate; Gate 2 is treated as approved per the engagement record despite stale `PENDING` repository lines. Implementation must conform to that contract without silently adding endpoints, changing statuses, or exposing internal financial actions to mobile.

### 9.3 Specific closure evidence still required

- Written payment API/security permission matrix and abuse-control design (payment-specific rate limits/buckets, ownership checks, conflict/idempotency behavior, webhook vs customer route separation, internal-only Mark as Paid/reconciliation boundary).
- Implemented controllers/services/ACLs/crons/routes and security/negative tests: missing/expired token, wrong customer/business, client-supplied ownership/amount/business fields ignored, duplicate/concurrent initiate/verify, rate limits, oversize/malformed webhook, invalid/missing signature/route token, native route/native action denial, no credential/payload leakage in logs/responses, and no automatic refund/rebind.
- Mobile implementation and real-device evidence are out of scope for Gate 3 technical backend feasibility and remain future work; no mobile/payment credentials or provider calls are authorized by this report.

---

## 10. Gate 3 Exit Checklist

The checklist separates **pre-implementation architecture/evidence closure** (needed to decide Gate 3 and proceed to Gate 4 consideration; no live credentials/provider calls) from **post-implementation verification** (must wait for separate Gate 4 authorization and must not be reported as already complete). This distinction prevents both false passes based on design documents alone and false failures caused by demanding code/tests before implementation authorization.

### 10.1 Pre-implementation architecture and evidence closure

| # | Exit item | Status | Evidence / remaining action |
|---|---|---|---|
| E1 | Existing G-1e booking/auth/notification baseline preserved and not overstated | **Met** | G-1e `COMPLETE WITH KNOWN LIMITATIONS`; targeted 123/123, full 795/795, concurrency 16/16, isolated DB `abook20_e2_base`/5434 treated as settled prior evidence; no tests rerun. |
| E2 | Native Odoo 20 payment lifecycle and every bypass surface inventoried from source | **Met by this report** | Sections 4 and 7 list provider/transaction/data/cron/portal/stock-Razorpay paths with source behavior. |
| E3 | Odoo-source feasibility of intercepting/guarding required surfaces without modifying Odoo source | **Met by this report** | Model/controller inheritance and fail-closed overrides are available; no hard Odoo impossibility found. Implementation/proof tests remain post-Gate-4. |
| E4 | Business/merchant isolation, intent/binding, locking, webhook durability/quarantine, API security gap analysis and feasible target architecture | **Partially met** | Source-level feasibility and constraints are established (Sections 5–9), but an approved written guard/outbox/lock/credential/API design package is not yet recorded; required by R-D1/R-D4–R-D6. |
| E5 | Gate/evidence governance record reconciled | **Not met** | Repository docs still show stale Gate 2 `PENDING` lines (D1/D20) and misleading prior untracked report claims; authorized doc reconciliation has not occurred. Gate 2 remains APPROVED per engagement record. |
| E6 | R-D1 required artifacts recorded: sandbox/credential policy, Gate 3 evidence acceptance criteria, isolated-environment runbook | **Not met** | Roadmap R-D1 acceptance requires these written artifacts. They need no live credentials. |
| E7 | Provider contract evidence for exact Razorpay webhook header/signature/canonicalization, event schema/ID, retry/rotation, capture config, order lookup/negative-result/global uniqueness semantics | **Not met** | Stock Odoo source is implementation evidence for one integration, not confirmation of the provider contract. Confirm from official provider contract/documentation/approved test-mode procedure; no live production calls required. Test-mode runtime proof remains post-Gate-4. |
| E8 | Approved decision traceability preserved (D1–D20) and no new payment option/policy introduced | **Met** | Matrix in Section 3 preserves all approved decisions; current source has only `online` and `pay_at_business`; no policy changes made. |

**Pre-implementation checklist result:** E1, E2, E3, and E8 are met; E4 is partially met; E5, E6, and E7 remain open. This is why the verdict is **CONDITIONAL** rather than PASS or FAIL.

### 10.2 Post-implementation and provider test-mode verification (not complete; requires separate Gate 4 authorization)

| # | Exit item | Status | Required evidence |
|---|---|---|---|
| P1 | Separate custom payment integration module with `appointment_razorpay` provider surface and no stock `payment_razorpay` dependency | **Not started** | Authorized implementation, manifest/dependency review, static/security checks. |
| P2 | Per-business encrypted credentials/environment/route-token isolation and rotation/revocation | **Not started** | Model/service/ACL/encryption design implementation and cross-business/environment tests; no secret exposure. |
| P3 | Durable intent/binding/idempotency/conflict/lookup state machine | **Not started** | Models/constraints/API behavior and mocked timeout/lost-response/duplicate/ambiguity tests. |
| P4 | Payment API endpoints per frozen contract and existing auth/envelope/rate-limit conventions | **Not started** | Controllers/DTO/error mapping/ownership/idempotency/abuse-control tests. |
| P5 | Secure appointment webhook receipt/outbox/quarantine/worker and raw-body verification | **Not started** | Controller/route-token/signature/size/rate-limit/retention/lease/crash-recovery/concurrency tests. |
| P6 | Native guards on every bypass path (manual confirm, full/partial capture, refund, void, `_record`/processing, post-processing cron, portal/status routes, system/admin/ORM paths, stock Razorpay routes) | **Not started** | Guard implementations and comprehensive negative tests showing fail-closed behavior for appointment provider/transactions and no stock fallback. |
| P7 | Lock-order/outbox protocol proven under cross-domain concurrency and crash recovery | **Not started** | Design approval plus concurrency/deadlock/retry/worker-crash tests on approved isolated DB; existing 16/16 is only baseline. |
| P8 | Late/expired/cancelled payment handling and manual reconciliation with immutable binding/verified evidence/append-only audit/permission limits | **Not started** | Implementation and permission/immutability/late-success tests; no auto-confirm/refund/rebind. |
| P9 | Notifications preserved via existing outbox semantics without double-send under retries | **Not started for payment** | Payment notification integration and idempotency tests. |
| P10 | Local isolated test suite, security checklist, migrations/legacy/regression, full module + web JS suite | **Not started for payment** | Test evidence on verified 5434 isolated environment; no protected DB use; preserve 123/795/16 baseline evidence. |
| P11 | Authorized Razorpay **test-mode** sandbox verification | **Not started / BLOCKED pending authorization** | Confirm test-mode account/capture configuration, webhook real headers/signature/event/retry/rotation/duplicate behavior, order lookup/negative/global uniqueness, end-to-end flows; no live/production calls. |
| P12 | Post-implementation Gate re-review and final acceptance evidence package | **Not started** | Consolidated evidence package; any Gate re-evaluation/approval is a separate governance act. |

**Checklist conclusion:** post-implementation items P1–P12 are implementation/acceptance work, not evidence that can be fabricated by this read-only audit and not grounds to demand code before Gate 4. Conversely, the open pre-implementation items E4–E7 are specific evidence gaps that keep Gate 3 from a full PASS today.

---

## 11. Implementation Milestones (Preserving Approved D1–D20 and Payment Policy)

No implementation is authorized by this report. Milestones below are planning only; each requires separate Gate 4 authorization and all existing payment policy/approved decisions remain unchanged. No milestone adds customer payment options, mobile endpoints for Mark as Paid/manual reconciliation, or alternate provider routes.

| Milestone | Scope | Decisions covered | Dependencies / exit evidence |
|---|---|---|---|
| **M0 — Gate 3 evidence closure (pre-Gate-4)** | Complete E4–E7: written guard/outbox/lock/credential/API design with exact native interception points; R-D1 sandbox/credential policy, Gate 3 evidence acceptance criteria, isolated-environment runbook; authorized reconciliation of stale Gate 2/contract text and misleading report status; provider contract confirmation from approved sources (no live creds). | D1, D20; design basis for D4–D19 | Read-only/documentation work only after proper authorization; no source implementation, DB operations, provider calls, or Gate 4 grant. Gate 3 re-reviewed when artifacts exist. |
| **M1 — Gate 4 implementation authorization package** | Present M0 artifacts, bounded implementation plan, test catalog, security/migration plan, and sandbox policy for explicit Gate 4 decision. | All D1–D20 governance | Gate 4 remains NOT GRANTED unless separately authorized; no implementation starts before it. |
| **M2 — Business configuration, credentials, and isolation foundation (R-D2/R-D3)** | Separate custom payment module; `appointment_razorpay` provider surface; encrypted per-business/environment credentials; route tokens; online availability gated by verified config + Test Mode; full automatic capture enforcement; no stock `payment_razorpay`. | D7, D14, D15; supports D11, D19 | After Gate 4. Local mocked tests for configuration, encryption/redaction, cross-business/environment denial, capture-mode enforcement; sandbox validation of provider account capture config in authorized test mode. |
| **M3 — Durable intent, immutable binding, and provider lookup (R-D4/R-D5)** | Intent persistence/state machine; dispatch markers/unknown outcome; unique immutable provider binding; fail-closed lookup/negative-result handling; payment DTO/service foundations; safe interaction with existing booking hold/status. | D8, D9, D10, D17 (preserve); supports D4, D5, D16 | After Gate 4; mock/fixture tests for timeout/lost response, duplicates, conflicts, immutability, no auto-confirm/refund/rebind. |
| **M4 — Payment API, secure webhook, outbox, quarantine, and native guards (R-D5/R-D6)** | Contract payment endpoints; ownership/idempotency/error mapping/rate limits; durable webhook receipt/outbox/leases/quarantine/retention; raw-body verification with per-business route token/no fallback; guards for all native bypasses and routes; no credential/payload leakage; lock-order-compliant worker processing. | D7, D11, D12, D13, D14, D15, D16, D18, D19 | After Gate 4. Negative/security/concurrency/crash-recovery tests; all native bypasses blocked; no stock Razorpay fallback. |
| **M5 — Reconciliation, late/cancelled flows, notifications, and final verification (R-D6)** | Manual reconciliation permission/evidence/append-only audit; immutable binding/late-success preservation; no reopen/reclaim/auto-refund; payment notifications through outbox; isolated full regression/security/migration checks; authorized Razorpay test-mode end-to-end and provider-guarantee evidence. | D2, D3, D4, D5, D6, D12, D13, D17, D18, D20 | After Gate 4 and M2–M4. Local isolated tests plus separately authorized sandbox test-mode evidence; no live/production calls. Final Gate 3/acceptance re-review by governance, not by this audit. |

**Sequencing constraints:** M0 precedes any claim of Gate 3 PASS. M1/Gate 4 must precede M2–M5 source changes. M5 provider sandbox evidence is test-mode only under separate written authorization/credentials policy; it cannot be replaced by production calls or faked with mocks for provider-guarantee claims. Existing booking/auth/notification foundation must retain its verified behavior and regression baseline throughout.

---

## 12. Gate Status, Project Progress Estimate, and Final Verdict

### 12.1 Gate statuses reported independently

| Gate | Status | Basis and boundary |
|---|---|---|
| **Gate 1 — Product Owner decision approval** | **APPROVED** | D1–D20 approved in `docs/WP2-E5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md`; preserved without modification. |
| **Gate 2 — API/contract approval** | **APPROVED** | Per explicit Product Owner approval previously recorded in the engagement record. Repository docs still carrying `PENDING` are stale; this audit does **not** re-request Gate 2 approval and did not edit those lines. |
| **Gate 3 — Technical verification / evidence closure** | **CONDITIONAL** | **`GATE 3 CONDITIONAL — SPECIFIC EVIDENCE STILL REQUIRED.`** Architecture/feasibility from Odoo 20 source is positive and the native bypass/lifecycle inventory is closed, but designated pre-implementation evidence items E4–E7 remain open. No unresolvable technical blocker was found; PASS is not yet evidenced and FAIL is not justified. |
| **Gate 4 — Explicit implementation authorization** | **NOT GRANTED** | No authorization is granted by this read-only audit or by Gate 3 conditional status. Any implementation, migrations, package installs, credentials, provider calls, runtime tests, integrations, commits, or pushes require separate explicit authorization. |

The four gates are independent. Gate 3 conditional does not grant Gate 4 and does not alter D1–D20 or payment policy.

### 12.2 Project progress estimate (workstream-separated)

| Workstream | Progress estimate | Basis |
|---|---|---|
| **Backend booking/auth/notification/API foundation (G-1e scope)** | **~90% complete for its existing scope** | Booking create/cancel/reschedule, availability, business/service/staff, auth/OTP/sessions, booking idempotency, notification outbox, fail-closed payment-option/hold metadata, and controlled Mark as Paid exist with prior isolated regression evidence (123/123 targeted, 795/795 full, 16/16 concurrency). Known limitations: stale gate/contract status text and no payment implementation. |
| **Group D payment integration and security controls** | **~5–10% complete** | Only booking-side fail-closed `_is_razorpay_configured()` / `_is_razorpay_test_mode_verified()`, payment option snapshot/order, hold metadata and Mark as Paid exist. Source analysis/architecture feasibility is substantially complete in this report, but payment module, credentials, intent/binding, payment API, webhook/outbox/quarantine, guards, reconciliation, and payment tests are absent. The percentage is a planning estimate, not acceptance evidence. |
| **Mobile app** | **0%** | `mobile/` contains only `.gitkeep`; no iOS/Swift/Xcode or other app exists. Payment endpoints and approved mobile contract behavior are unimplemented; out of scope for this audit and requires prior Product Owner notification before starting. |
| **Real-device and provider test-mode verification** | **0%** | No real-device APNs or payment test-mode evidence exists; no provider calls/credentials were used. Requires separate authorization, safe isolated environment, and test-mode-only execution. |
| **Overall WP2-E-5 delivery** | **Roughly half of planned deliverables are represented by the verified booking foundation; payment and mobile remain largely ahead** | Planning-level view only, not a contractual completion percentage: backend booking foundation is strong, while payment integration and mobile/testing are not started. A single weighted percentage would be misleading because Gate 4 has not authorized implementation and mobile scope is absent. |

### 12.3 Closure summary

- **What is now closed:** direct Odoo 20 source verification of the native payment lifecycle, bypass inventory, provider lookup/company scoping, capture/refund/void/confirm/processing paths, public portal routes, stock Razorpay route/credential/payload-logging behavior, transaction-first lock paths, and the feasibility of intercepting them via custom inheritance without changing Odoo source.
- **What remains open for Gate 3 PASS:** approved written guard/outbox/lock/credential/API design evidence; R-D1 sandbox/credential policy, Gate 3 evidence acceptance criteria, and isolated-environment runbook; authorized reconciliation of stale gate/contract docs and misleading prior report claims; provider-contract confirmation from approved sources without live production calls.
- **What is deliberately not counted as a Gate 3 failure:** absence of Gate 4 payment implementation and tests, absence of live Razorpay credentials/production calls, and untested post-implementation sandbox behavior. Those are post-Gate-4 implementation/acceptance items, not grounds to demand code before implementation authorization.
- **Safety confirmation:** this read-only audit created only `AUDIT_REPORT_WP2_E5_GATE_3_EVIDENCE_CLOSURE.md`; all pre-existing modified and untracked files were preserved; no existing report was overwritten; no database/test/provider operation was performed.

---

# FINAL VERDICT

# GATE 3 CONDITIONAL — SPECIFIC EVIDENCE STILL REQUIRED.
