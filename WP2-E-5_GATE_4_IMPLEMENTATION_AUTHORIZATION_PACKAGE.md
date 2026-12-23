# WP2-E-5 — Gate 4 Implementation Authorization Package

**Date:** 2026-12-18  
**Repository:** `/Users/kanak/workspace/appointment-booking`  
**Branch / HEAD:** `main` / `1ddb1270346115d7fe7b1850f4f97cdd61a2dc5a`  
**Preceding evidence baseline:** `WP2-E-5_M0_GATE_3_EVIDENCE_CLOSURE_PACKAGE.md` (M0) + `WP2-E-5_E5_DOCUMENTATION_RECONCILIATION_AND_GATE_3_REASSESSMENT.md` (E5)  
**Governance acceptance record:** `WP2-E-5_M0_E5_COMBINED_GOVERNANCE_ACCEPTANCE_AND_GATE_3_FINAL_VERDICT.md`  
**Product Owner decision document:** `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md`  
**Frozen API contract:** `docs/API_SPECIFICATION.md` §7, §5.10, §1.6  
**Frozen PRD payment policy:** `docs/PRD.md` §9  
**Frozen development plan:** `docs/DEVELOPMENT_PLAN.md` §16

> **This document is an explicit Product Owner authorization request. Creating it does not grant Gate 4. Gate 4 remains NOT GRANTED until a separate written Product Owner decision approves the exact bounded scope below.**

---

## 1. Executive Summary and Governance Status

| Gate | Status | Basis |
|------|--------|-------|
| **Gate 1 — Product Owner decision approval** | **APPROVED** | D1–D20 frozen and reconciled (PO decision doc §2.1–§2.3) |
| **Gate 2 — API/contract approval** | **APPROVED** | Explicit Product Owner engagement record; frozen contract in API_SPEC §7, §5.10, §1.6 |
| **Gate 3 — Technical verification with evidence** | **PASS** | Combined M0 + E5 governance acceptance recorded 2026-12-18 (governance acceptance of pre-implementation evidence baseline only) |
| **Gate 4 — Explicit implementation authorization** | **NOT GRANTED** | This package requests it; no implementation may begin without separate written approval |

**Additional frozen records:**
- Group B and C completed (prior milestones)
- Group D historical status: **EXECUTED READ-ONLY — READY WITH CONDITIONS — NOT PASSED** (PO decision doc §4)
- E7-A (official Razorpay public documentation review): **COMPLETE** (2026-12-18, M0 §4, 19 sources)
- E7-B (authorized Razorpay test-mode runtime verification): **NOT STARTED** — post-Gate-4 work
- D1–D20 traceability: all **APPROVED** and frozen (PO decision doc §2.3)

---

## 2. Exact Scope Being Requested

The following bounded scope is requested for Gate 4 authorization. All items reference existing frozen evidence; no new design is introduced.

| Scope element | Reference |
|---------------|-----------|
| **Custom provider code:** `appointment_razorpay` — never install, depend on, or reuse stock `payment_razorpay` | D15; API_SPEC §7.0; M0 §1.1 |
| **Native Odoo `payment` framework** reused behind business-aware guards only (creation, confirmation, capture, validation, cron, portal/checkout, admin/ORM, superuser paths) | M0 §1.6 (19-path guard matrix) |
| **Per-business merchant isolation:** each appointment business owns its Razorpay merchant account, credentials, environment, and opaque webhook route token; no shared platform account, split/commission, or cross-business fallback | A7, D14, D15; M0 §1.2 |
| **Encrypted credential handling:** per-business/environment key-secret pairs, webhook secrets; rotation/overlap/revocation; no plaintext storage, no `ir.config_parameter`, no log/DTO/client exposure | D14; M0 §3.1 |
| **Durable payment intent:** one active intent per booking; explicit states `intent_persisted`, `dispatch_not_started`, `provider_request_in_progress`, `outcome_unknown`, `provider_order_bound`, `known_failed_no_order`; persist before dispatch; ambiguous timeout/crash → `outcome_unknown`; no auto second order | D8; M0 §1.3 |
| **Immutable provider-payment binding:** `UNIQUE(provider_code, provider_payment_id)`; validates business, account, environment, order, amount, currency; no silent rebinding; zero lookup ≠ proof of non-creation | D9, D10; M0 §1.3 |
| **Customer payment API endpoints (frozen contract):** `POST /api/v1/payments/initiate`, `GET /api/v1/payments/{payment_reference}`, `POST /api/v1/payments/verify` — exact DTOs, idempotency, error codes, hold/reconciliation semantics per API_SPEC §7.1–§7.4 | API_SPEC §7; D16 |
| **Provider-facing webhook:** `POST /payments/webhook/appointment_razorpay/{route_token}` — opaque per-business route token, raw-body signature verification, durable receipt/dedup/quarantine/conflict, 200 only after durable acceptance, 503 on storage failure, 400 on invalid/unknown | D11, D12, D13; API_SPEC §7.5; M0 §1.5 |
| **Durable outbox and worker processing:** lease/owner `FOR UPDATE SKIP LOCKED`, backoff, crash recovery via lease expiry, lock order `staff → booking → payment transaction`, no cross-domain mutation in native transaction locks | D18; M0 §1.4, §1.5 |
| **Native Odoo payment lifecycle protection:** all 19 paths in M0 §1.6 guarded — creation, `action_confirm`/`done`, capture/partial capture, validation, cancellation/void, refund, `payment.data`/cron, post-processing/cron, portal/checkout, admin/ORM, superuser/`sudo()`, stock `payment_razorpay` fallback, provider config, booking payment-truth boundary | D19; M0 §1.6 |
| **Expiry, late-success, `outcome_unknown` handling:** `pending_payment` hold (default 10 min, configurable); expiry never auto-confirms and never reclaims or silently reserves the released slot; late verified success after expiry or on cancelled booking → `payment_status: "paid"`, `reconciliation_required: true`, booking stays `pending_payment`/`cancelled` (booking is **not** marked confirmed), manual reconciliation only; no auto-refund, no slot reclaim, no rebinding. The `payment_status: "paid"` + `reconciliation_required: true` combination describes **payment truth and reconciliation state**, not booking confirmation. | D4, D5, D6, D17; API_SPEC §7.4, §7.5, §7.8 |
| **Audit and operational visibility:** append-only reconciliation evidence (resolver/role/timestamp/disposition/rationale/verified provider identifiers/amount/currency/account/environment/evidence reference); no secrets; webhook payload/secret never logged; quarantine retention (30 days raw, 1 year audit); invalid-signature telemetry (7 days, no raw body) | D12, D13; M0 §1.5; API_SPEC §7.5, §7.8 |

---

## 3. Frozen Business and Technical Rules (D1–D20 Traceability)

| ID | Rule (frozen) | Trace |
|----|---------------|-------|
| D1 | Four independent gates; no gate implies another. Gate 2 APPROVED, Gate 3 PASS (evidence acceptance), Gate 4 NOT GRANTED. | PO decision §2.3 |
| D2 | Customer cancels own `pending_payment` (active/expired hold); mandatory reason; idempotent; no payment-status change, no refund. | API_SPEC §5.8 |
| D3 | Reschedule `pending_payment` prohibited in MVP. | PO decision §2.3 |
| D4 | Verified late success after hold expiry → manual reconciliation; no auto-confirm, no auto-refund. Payment truth recorded as paid; booking stays `pending_payment`; enters reconciliation-required path. | PO decision §2.3; API_SPEC §7.4 |
| D5 | Cancelled booking + late verified success → booking stays cancelled; preserve payment truth/evidence; no auto-refund/reopen/rebind. Payment truth recorded as paid; enters reconciliation-required path. | PO decision §2.3; API_SPEC §7.4 |
| D6 | Reconciliation permissions: Owner/Manager own-business only; Staff none; SysAdmin cross-business/exceptional; no rebind; append-only audit. | PO decision §2.3; API_SPEC §7.8 |
| D7 | Full automatic capture only; disable partial/manual capture in MVP. | PO decision §2.3; API_SPEC §7.0 |
| D8 | Durable intent authoritative; one active per booking; explicit states; persist before dispatch; ambiguous → `outcome_unknown`; no auto second order. | PO decision §2.3; M0 §1.3 |
| D9 | `UNIQUE(provider_code, provider_payment_id)`; binding immutable; conflicts never silently rebind. | PO decision §2.3; M0 §1.3 |
| D10 | Zero provider lookup results ≠ proof of non-creation; keep `outcome_unknown` until authoritative negative-result semantics verified. | PO decision §2.3; M0 §1.3 |
| D11 | Opaque per-business webhook route token; server-side resolve to business/account/environment/secret; raw-body signature; no fallback secret. | PO decision §2.3; API_SPEC §7.5 |
| D12 | Webhook 200 only after durable acceptance; duplicate → 200 no-op; unknown → durable quarantine + 200; conflict → durable conflict + 200; storage fail → 503; invalid/unknown → 400 no raw body. | PO decision §2.3; API_SPEC §7.5 |
| D13 | Quarantine defaults: body 64 KiB; per-business 500/5 MiB; global 5000/50 MiB; signed admission 30/min/biz burst 60; global 300/min; raw 30 days; audit 1 year; invalid telemetry 7 days no raw body; capacity exhaustion → 503 not silent discard. | PO decision §2.3; API_SPEC §7.5 |
| D14 | Credentials encrypted/isolated per business/environment; rotation verify→activate→overlap→retire; webhook secret overlap 30 days default; emergency revocation; no cross-scope fallback. | PO decision §2.3; M0 §3.1 |
| D15 | Provider code `appointment_razorpay`; never stock `payment_razorpay`; native `payment` framework only behind verified isolation. | PO decision §2.3; API_SPEC §7.0 |
| D16 | API idempotency on `/payments/initiate` and `/payments/verify`; same key+same body → safe replay; same key+changed → 409; concurrent → one owner; ambiguous → outcome unknown; three layers (API, provider-event, operation). | PO decision §2.3; API_SPEC §1.10, §7.1, §7.4 |
| D17 | Keep `pending_payment`; no expired status; expose `hold_active`/`hold_expires_at`. | PO decision §2.3; API_SPEC §5.10, §7.3 |
| D18 | Lock order `staff → booking → payment transaction`; native transaction-first paths must not acquire booking/staff locks; durable outbox for cross-domain. | PO decision §2.3; M0 §1.4 |
| D19 | Guard all native payment paths (19-path matrix); native `done` alone never marks booking paid; payment truth only via dedicated business-aware transition. | PO decision §2.3; M0 §1.6 |
| D20 | Documentation reconciled; Group D status recorded accurately; no code/DB/provider/test authorization. | PO decision §2.3 |

**No decision is changed by this package. No new customer payment option or policy is introduced.**

---

## 4. Native Odoo 20 Lifecycle Protection — Measurable Acceptance Requirements

The 19-path guard matrix in **M0 §1.6** is the authoritative design reference. Gate 4 implementation must deliver measurable regression evidence for every row:

| Path category | Measurable acceptance requirement |
|---------------|-----------------------------------|
| **Creation** (`payment.transaction.create`, provider lookup) | Unit tests: direct ORM create, forged provider/business/account/environment, wrong customer/booking/amount/currency, unbound transaction, stock provider code absent → all denied, no booking mutation/rebind/provider call |
| **Manual confirmation / `done`** (`action_confirm`, `_set_done`, `_try_post_process`, state setters) | Integration tests: admin/superuser `action_confirm`/`_set_done` on appointment tx → fail-closed, booking payment truth unchanged; valid controlled transition only after full verified data |
| **Capture / full automatic only** (`action_capture`, `_capture`, `capture_manually`, `support_manual_capture`) | Config + guard tests: manual/partial capture config rejected; admin `action_capture`/`_capture` denied; partial/under-capture never marks paid |
| **Partial capture wizard** (`payment.capture.wizard.action_capture`) | ACL + action tests: wizard creation/action for appointment tx denied/excluded; no leftover void |
| **Cancellation/void** (custom + native `action_void`/`_void`/`_set_canceled`) | Preserve D2 behavior; native void on appointment tx fails closed unless explicitly authorized reconciliation (not in MVP) |
| **Refund** (`action_refund`/`_refund`) | All native refund paths denied; no refund endpoint/workflow in MVP |
| **Payment data / `_record` / cron** (`_record`, `payment.data.create`, `_run_processing`, `_cron_process`) | Custom durable receipt/outbox is authoritative; native processing cannot mutate booking/payment truth; crash/retry safe |
| **Post-processing cron** (`_cron_post_process`, `_post_process_with_lock`, `_try_post_process`, `_post_process`) | Appointment effects deferred to outbox worker; no staff/booking locks inside native transaction lock; idempotent, no auto-confirm/rebind |
| **Cron execution as `base.user_root`** (`payment.processing_cron`, `payment.post_processing_cron`) | Defense-in-depth: superuser/root cron cannot bypass business isolation, guards, binding, capture/refund/void restrictions |
| **Portal/checkout routes** (`/payment/pay`, `/payment/transaction`, `/payment/confirmation`, `/payment/status`, `/payment/process`) | Appointment tx excluded from all native portal/checkout/status routes; cross-business access denied |
| **Admin/ORM state changes** (`write` with `payment_safe_write`, `create`, `unlink`, state setters, direct RPC) | Model/service guards independent of user/ACL; generic write on appointment payment truth fields denied; controlled transition only via verified adapter |
| **Superuser/`sudo()` paths** (root cron, sudoed controllers, ACL bypass) | Guard suite rerun with `env(user=base.user_root)` and `.sudo()` → deny matrix holds; no appointment mutation without controlled service context/audit |
| **Stock `payment_razorpay` routes/provider fallback** | Static: manifest has no `payment_razorpay` dependency; route tests: stock routes unavailable/denied for appointment scope; grep: no stock imports/credentials |
| **Provider capture configuration** | Custom provider config enforces full automatic capture only; unsafe external account config detected at acceptance |
| **Booking payment-truth boundary** (custom transition vs existing Mark as Paid) | Mark as Paid preserved for `pay_at_business` only; the existing regression suite (`test_mark_as_paid.py`, 32 test methods) must remain green. Its baseline test count and result must be freshly verified before implementation. Native `done` never marks booking paid; late/expired/cancelled reconciliation permissions/audit/immutability tests must pass. Late verified payment sets `payment_status: "paid"` + `reconciliation_required: true` — this describes **payment truth and reconciliation state**, not booking confirmation. | D19; M0 §1.6 |

**Explicit prohibition:** `payment.transaction.state = done` alone must never mark an appointment booking paid. Payment truth passes only through the dedicated business-aware transition after verified immutable binding + custom provider evidence + authorized context.

---

## 5. Security, Webhook and API Acceptance Criteria

| Criterion | Acceptance requirement | Reference |
|-----------|------------------------|-----------|
| **Business/account/environment isolation** | Every payment config, intent, binding, transaction, webhook token, quarantine, outbox, reconciliation record carries explicit `appointment.business` identity from trusted server context; cross-business read/write/action denied; errors reveal no existence/secrets | D11, D14, D15; M0 §1.2 |
| **Credential encryption and rotation** | Per-business/environment; encrypted at rest; secret helper with least privilege; rotation verify→activate→overlap→retire; default webhook secret overlap 30 days; emergency revocation; no cross-scope fallback | D14; M0 §3.1 |
| **Raw-body signature verification** | Exact raw request bytes preserved (no parse/cast/re-serialize); HMAC-SHA256 constant-time with resolved account/environment active/overlap secret; no global/cross-business fallback; header/algorithm per Razorpay contract (E7-A documented, E7-B runtime verified) | D11, D12; API_SPEC §7.5; M0 §1.5 |
| **No fallback secret** | Unknown/inactive route/account/environment → 400 telemetry only; never try another business's secret | D11; API_SPEC §7.5 |
| **Durable deduplication and quarantine** | Duplicate provider event (event-ID/raw-body-hash) → one durable receipt, 200 no-op; distinct provider events for same payment preserved (auth vs capture vs failure); valid signed unknown → durable signed-unbound quarantine; binding conflict → durable conflict record; never mutate/rebind | D12, D13; API_SPEC §7.5; M0 §1.5 |
| **Unknown transaction and crash recovery** | 200 only after durable commit; worker crash after 200 → recovery via lease expiry/retry; duplicate delivery/retry safe at receipt/processing/binding/booking-truth layers; lock order `staff → booking → payment transaction` | D12, D18; M0 §1.4, §1.5 |
| **API idempotency and concurrency** | `/payments/initiate` & `/payments/verify`: same key+same body → safe replay (201/200/202 per durable state); same key+changed → 409; concurrent identical → one owner; ambiguous timeout → 202 `outcome_unknown`; no silent cross-customer/business reuse | D16; API_SPEC §1.10, §7.1, §7.4 |
| **HTTP acknowledgment only after durable acceptance** | Webhook: 200 only after receipt/quarantine/conflict committed; storage fail → 503 no partial state; invalid/unknown → 400 no raw body stored | D12; API_SPEC §7.5 |

---

## 6. Testing and Environment Boundaries

| Test category | Scope | Evidence required |
|---------------|-------|-------------------|
| **Static/source-level checks** | Manifest dependency (`payment_razorpay` absent), grep for stock imports/credentials, route exposure, plaintext secrets | Automated CI gates |
| **Unit/security tests** | All 19 native guard paths (creation, confirm/done, capture, partial capture, validation, cancel/void, refund, payment-data, post-processing, crons, portal/checkout, admin/ORM, superuser, stock fallback, provider config, payment-truth) — normal, admin, superuser, sudo contexts | Isolated test DB; `base.user_root` variants |
| **Native lifecycle bypass tests** | Direct ORM/RPC attempts to create/confirm/capture/void/refund appointment transactions outside controlled adapter | All fail-closed; booking payment truth unchanged |
| **Concurrency/idempotency** | Concurrent initiate/verify with same/different keys; duplicate webhook delivery; webhook during booking create/cancel/expire; worker crash mid-lease | Isolated DB; serialization failure handling; Odoo HTTP retry boundary covered |
| **Webhook recovery** | Durable receipt commit before 200; storage fail → 503 rollback; capacity exhaustion → 503; worker crash → lease expiry reclaim; duplicate processing → no double effect | Isolated DB; bounded workers |
| **API contract tests** | All payment endpoints per API_SPEC §7.1–§7.4: DTOs, idempotency, error codes, hold/reconciliation semantics, existence-hiding (404), 403/422/409/503 boundaries | Customer token auth; server-resolved context |
| **Full regression** | Existing booking/auth/notification tests (795/795, concurrency 16/16) remain green; G-1e-9 isolated results preserved | No modification of settled foundation |

**Environment constraints (from M0 §3.3, E6 runbook):**
- **Isolated PostgreSQL/Odoo only:** port `5434`, socket `/Users/kanak/abook20-e2/pgsocket`, data dir `/Users/kanak/abook20-e2/pgdata`, DB `abook20_e2_base`, Python `/Users/kanak/.pyenv/versions/3.12.2/bin/python`
- **Port `5432` is explicitly prohibited** for any project test or operation
- **Protected databases never touched**
- **Fresh environment verification mandatory** before each authorized test run
- **E7-B Razorpay test-mode runtime verification** only after separate written credential/provider approval (see §7)

---

## 6.1 Database Migration and Module-Upgrade Authorization Matrix

The following matrix explicitly distinguishes what Gate 4 does and does not authorize regarding database operations. Gate 4 approval **does not** grant unrestricted database write access.

| Operation | Authorization status | Scope and safeguards |
|-----------|---------------------|----------------------|
| **Source-code/model changes** (new models, fields, methods, Python code) | **Authorized by Gate 4** | Implementation of `appointment_razorpay` provider, intent/binding/quarantine/outbox/reconciliation models, payment controllers, native guards, and all code defined in §2 scope. Authored in the custom module(s) only. |
| **Schema changes and migration code** (XML/CSV data, `_auto_init`, `migrations/*`, SQL migration scripts) | **Authored by Gate 4; applying requires separate explicit approval** | Migration code is part of the implementation deliverables (M2–M4). Applying any migration to any database — including the isolated authorized E2 database (`abook20_e2_base` on port 5434) — requires a separate, explicit written approval that names the exact migration, target database, and operator. |
| **Applying Odoo module upgrade/install (`-u`, `-i`, `--init`, `--update`)** to `abook20_e2_base` on the isolated E2 cluster (port 5434) | **Not authorized by Gate 4 alone** | Requires separate explicit written approval covering: exact module(s) to upgrade/install, target database identity (must be `abook20_e2_base`), port 5434 verification, fresh PostgreSQL PID/data directory/socket/port/database identity check, and operator. No `base`, `payment`, or other core module upgrades are implied. |
| **Any operation against production databases** | **Prohibited** | Never authorized by this package. Requires entirely separate production deployment authorization. |
| **Any operation against databases other than `abook20_e2_base` on port 5434** | **Prohibited** | Includes port 5432, any other port, any other database name, any other host. Port 5432 is explicitly prohibited for all project testing and project database operations. |
| **Fresh environment verification before authorized E2 database operation** | **Mandatory prerequisite** | Before any approved migration/upgrade on `abook20_e2_base` (port 5434), the operator must verify: PostgreSQL PID, data directory (`/Users/kanak/abook20-e2/pgdata`), socket (`/Users/kanak/abook20-e2/pgsocket`), port 5434, database name `abook20_e2_base`, and Python interpreter (`/Users/kanak/.pyenv/versions/3.12.2/bin/python`). Operation must not proceed without this verification. |

**Key principle:** Gate 4 authorizes *writing the code* (including migration code). It does **not** authorize *executing* migrations, module upgrades, or any database writes against any database without a separate explicit approval for each such operation.

---

## 7. Credential and Provider Authorization

**Critical distinction:** Gate 4 implementation authorization and Razorpay Test Mode (E7-B) authorization are **separate, independent approvals**. Gate 4 alone does **not** authorize any Razorpay dashboard access, Test Mode credentials, or provider calls.

| Aspect | Policy |
|--------|--------|
| **Local implementation (Gate 4 scope)** | All source implementation, unit tests, static checks, and isolated integration tests run **without any Razorpay credentials or provider calls**. Mocked provider responses only. Gate 4 authorizes this work exclusively. |
| **Razorpay Test Mode (E7-B)** | **Requires separate, explicit written authorization** covering: exact gate/scope (E7-B), environment (`test` only), Razorpay merchant account, operator, credential policy, permitted API calls, webhook delivery, and test scenarios. Not granted by Gate 4. |
| **Live credentials** | **Prohibited** in development, test, isolated, and staging environments. No production/live payment calls authorized by this package. |
| **Production webhook registration** | Not authorized. |
| **Production API calls** | Not authorized. |
| **Credential creation/management** | Only by authorized operator via Razorpay dashboard; never committed, transmitted via repository/chat/logs, or exposed to client apps. |
| **Future separate approvals required** | (1) Test-mode credential/sandbox authorization for E7-B; (2) Any live/production credential or webhook registration; (3) Any production database operation or migration. |

---

## 8. Implementation Stages and Checkpoints (M0→M1→M2→M3→M4→M5)

| Stage | Objective | Key deliverables | Acceptance evidence | Commit checkpoint |
|-------|-----------|------------------|---------------------|-------------------|
| **M0** (done) | Gate 3 evidence closure | Architecture, guard matrix, policies, E7-A, D1–D20, Gate 3 PASS | M0 package accepted 2026-12-18 | — |
| **M1** (this request) | **Gate 4 authorization** | Explicit Product Owner approval for M2–M5 scope | Written Gate 4 decision (APPROVE / APPROVE WITH CONDITIONS / REJECT-HOLD) | — |
| **M2** | Configuration, credentials, business isolation | `appointment_razorpay` provider module; per-business/account/env config; encrypted credentials; fail-closed online readiness; full auto-capture config | Static checks; unit/integration/ACL/isolation tests; manifest/dependency checks | Small logical commits; no push without separate approval |
| **M3** | Durable intent, immutable binding, API foundations | Intent state machine; binding uniqueness/immutability/conflict; payment API endpoints per frozen contract; mocked timeout/lost-response/duplicate/negative lookup; lock/outbox foundations | Structural/unit/integration/concurrency tests on isolated DB; no auto second order; no native `done` truth | Small logical commits; no push without separate approval |
| **M4** | Webhook/outbox/quarantine + native guards + payment truth transition | Custom webhook route/receipt/dedup/quarantine/conflict/workers; all 19 native guards; controlled online payment truth transition; no fallback stock routes; reconciliation permissions/audit | Security/negative/concurrency/crash tests; full guard suite normal/admin/superuser/cron/portal/ORM; existing regression preserved | Small logical commits; no push without separate approval |
| **M5** | Reconciliation, late/cancelled flows, E7-B Test-mode E2E, final acceptance | Complete manual reconciliation/audit/notifications; late/expired/cancelled preservation; authorized Test-mode E2E + provider-guarantee verification; final security/regression/migration checks; governance re-review | Full isolated test evidence + sanitized E7-B evidence; final Gate re-review/acceptance package | Final commit only after all evidence accepted; no push without separate approval |

**Dependency chain:** M0 → M1 (Gate 4) → M2 → M3 → M4 → M5  
**E7-B sandbox execution** is not required for M2–M4 and does not authorize implementation; it is required for final acceptance of provider-dependent behavior in M5.

---

## 9. Rollback and Recovery

| Scenario | Rollback / recovery action |
|----------|----------------------------|
| **Code rollback** | Revert to pre-M2 commit; no database migration in M2–M4 that cannot be reverted by code rollback alone; M5 migration (if any) requires separate approval with tested rollback script. |
| **Intent/transaction preservation** | Durable payment intents and immutable bindings are never deleted by rollback; they remain for reconciliation/audit. |
| **Unknown-outcome reconciliation** | `outcome_unknown` intents persist; manual reconciliation (D6) resolves them; no automatic resolution on rollback. |
| **Webhook/outbox recovery** | Durable receipt/quarantine/conflict records survive code rollback; lease-based workers reclaim after expiry; idempotent processing ensures no double mutation. |
| **Credential rotation/revocation** | Emergency revocation supported (D14); rotated secrets apply to new operations; in-flight operations bound to secret version at dispatch. |
| **No destructive payment-history rollback** | Historical intent/payment bindings, stable `payment_reference`, and reconciliation evidence are never deleted or rebound. |

---

## 10. Explicit Product Owner Decision

**Gate 4 remains NOT GRANTED.** Creating this document does not grant authorization.

**Gate 4 and E7-B are separate approvals.** Approving Gate 4 does **not** authorize Razorpay Test Mode credentials, dashboard access, or provider calls (E7-B). E7-B requires a separate, explicit written approval.

| Choice | Meaning |
|--------|---------|
| **APPROVE Gate 4 with exact bounded scope** | Authorizes M2–M5 **local implementation and mocked-provider testing** per §2, §3, §4, §5, §8, subject to isolated environment constraints (§6, §6.1) and credential policy (§7). **Separate Test-mode credential authorization still required for E7-B (M5).** |
| **APPROVE WITH CONDITIONS** | Authorizes implementation with explicit additional constraints/requirements documented in the decision record. Conditions must be satisfied before any stage begins. Does not grant E7-B. |
| **REJECT / HOLD** | Gate 4 not authorized. No implementation, provider calls, credentials, database operations, or runtime tests may begin. |

**Next action:** Product Owner records decision in `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md` revision history and updates Gate 4 row in §1 table.

---

## 11. Exclusions (Not Authorized by This Package)

| Excluded item | Reason |
|---------------|--------|
| **Production/live Razorpay** | Test mode only after separate authorization; live prohibited in all non-production environments |
| **Production database operations** | Isolated environment only (port 5434); port 5432 prohibited; protected DBs never touched |
| **Mobile/Flutter/Android implementation** | Backend payment integration/API and its approved test evidence must precede mobile payment work; Product Owner notification required before mobile-specific implementation |
| **Changes to D1–D20** | Frozen; require separate Product Owner approval |
| **Refunds/refund workflow** | Removed from MVP (A8, D2, API_SPEC §7.6) |
| **Partial/advance/remaining-balance/Pay Later** | Rejected alternatives (R1, R5) |
| **Shared platform Razorpay account / commission** | Rejected (R4) |
| **Stock `payment_razorpay` dependency or reuse** | Rejected (R3, D15) |
| **Plaintext secrets, client-trusted status, card storage** | Rejected (R6) |
| **Auto-confirm expired hold / expired booking status** | Rejected (R5, D17) |
| **Any work outside explicitly approved scope in §2** | Not authorized |

---

## 12. Safety Confirmation

This package is a **read-only authorization request**. It:
- Creates exactly one new file: `WP2-E-5_GATE_4_IMPLEMENTATION_AUTHORIZATION_PACKAGE.md`
- Modifies no existing files
- Makes no source, test, configuration, database, credential, or Git history changes
- Performs no database operations, tests, migrations, package installations, or provider calls
- Stages, commits, or pushes nothing
- Preserves the clean Git baseline (`main` / `1ddb1270346115d7fe7b1850f4f97cdd61a2dc5a`)

**Gate 4 remains NOT GRANTED until explicit Product Owner decision per §10.**