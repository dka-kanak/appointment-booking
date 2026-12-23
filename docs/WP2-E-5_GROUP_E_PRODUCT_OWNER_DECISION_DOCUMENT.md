# WP2-E-5 Group E — Product Owner Decision Document

> **Status:** Product Owner MVP decision baseline — **APPROVED** for D1–D20 by Product Owner delegation.
>
> **Scope note:** This document records product/security decisions. It does not approve the API/contract text, does not satisfy technical verification, and does not authorize implementation, database changes, package installation, provider calls, credentials, runtime tests, or external integrations.

## Revision history

- **Initial review (historical):** Decision register prepared as read-only input; D1–D20 were **PENDING** at that time; no file changes were made. Current status: D1–D20 **APPROVED**; see the current gate table in §1 below.
- **Decision closure and documentation reconciliation:** Product Owner delegated the pending MVP decisions. D1–D20 are recorded as **APPROVED** and reconciled into `docs/PRD.md`, `docs/API_SPECIFICATION.md`, and `docs/DEVELOPMENT_PLAN.md`. This canonical document preserves the prior register structure; no separate decision file previously existed in the repository.
- **2026-12-18 — Combined M0 + E5 governance acceptance (Gate 3):** The Product Owner accepts `WP2-E-5_M0_GATE_3_EVIDENCE_CLOSURE_PACKAGE.md` together with `WP2-E-5_E5_DOCUMENTATION_RECONCILIATION_AND_GATE_3_REASSESSMENT.md` as the formal Gate 3 evidence baseline. This acceptance covers the M0 architecture/native-lifecycle guard design, security/sandbox/credential/execution policies, E7-A official Razorpay documentation review, D1–D20 frozen decisions, E5 documentation reconciliation, and combined Gate 3 traceability. It is acceptance of documented evidence only — **not** a claim that payment implementation, provider integration, or runtime verification is complete, and **not** Gate 4 authorization. Recorded in `WP2-E-5_M0_E5_COMBINED_GOVERNANCE_ACCEPTANCE_AND_GATE_3_FINAL_VERDICT.md`. Gate 3 is therefore **PASS**; Gate 4 remains **NOT GRANTED**.
- **2026-12-18 — Gate 4 conditional implementation approval:** The Product Owner approves Gate 4 with conditions per `WP2-E-5_GATE_4_IMPLEMENTATION_AUTHORIZATION_PACKAGE.md`. This authorizes M2–M5 local implementation and mocked-provider development/testing within the bounded scope defined in that package. Gate 4 is **APPROVED WITH CONDITIONS**. E7-B Razorpay test-mode verification and all database operations remain separately unauthorized and require explicit written approval. No Git commits or pushes are authorized.

---

## 1. Four separate approval gates

| Gate | Current status | Meaning |
|---|---|---|
| 1. Product Owner decision approval | **APPROVED — D1–D20** | Product policy/security decisions recorded in this document. Does not approve API wording, technical evidence, or implementation. |
| 2. API/contract approval | **APPROVED** | Approved by explicit Product Owner approval recorded earlier in the engagement record; exact DTO fields, error-code names, envelopes, and contract wording are frozen in `docs/API_SPECIFICATION.md`. This does not grant Gate 4 implementation authorization. |
| 3. Technical verification with evidence | **PASS** | Product Owner governance acceptance of the combined M0 + E5 evidence baseline recorded 2026-12-18 (see revision history above and `WP2-E-5_M0_E5_COMBINED_GOVERNANCE_ACCEPTANCE_AND_GATE_3_FINAL_VERDICT.md`); E5 documentation reconciliation executed 2026-12-18. This is pre-implementation evidence acceptance only. Provider test-mode runtime behavior remains E7-B post-Gate-4 verification. |
| 4. Explicit implementation authorization | **APPROVED WITH CONDITIONS — IMPLEMENTATION AUTHORIZED WITH BOUNDARIES** | Authorizes M2–M5 local implementation and mocked-provider development/testing per `WP2-E-5_GATE_4_IMPLEMENTATION_AUTHORIZATION_PACKAGE.md`. E7-B Razorpay test-mode verification, database operations (migrations, module upgrades, any DB writes), and Git commits/pushes remain separately unauthorized and require explicit written approval. No provider calls, credentials, or production access. |

**Rule:** approval or completion of one gate never implies any other gate.

---

## 2. Decision register

### 2.1 Already-finalized payment policies — APPROVED

These are the preserved Product Owner baseline policies; this document does not reinterpret them.

| ID | Approved decision | Source | Impact |
|---|---|---|---|
| A1 | Exactly two positive-payable customer payment options: `online` (Online Payment — Razorpay, 100% of payable amount) and `pay_at_business`. Zero-payable bookings have `payment_option = null` and do not introduce a third option. No partial payment, percentage/fixed advance, remaining balance, or Pay Later. | PRD §9, §9.1–9.5; API §7 | PRD / API / implementation |
| A2 | Pay at Business creates no `payment.transaction` and records no payment method or collection ledger. Payment is marked paid only through the Odoo-internal Mark as Paid transition. | PRD §9.2–9.3; API §7.7 | PRD / API / implementation |
| A3 | Booking status and payment status are independent. Active payment statuses: `unpaid`, `pending`, `paid`, `failed`. Legacy `partially_paid`/`refunded` remain readable and are not produced by new flows. | PRD §9.3–9.4, §9.9; API §7 | PRD / API / implementation |
| A4 | Mark as Paid eligibility: `completed + pay_at_business + unpaid`; Business Owner/Manager for own business or System Administrator; Staff never authorized; confirmation prompt, row lock, idempotent repeat, audit fields, no booking-status change, generic ORM guards. | PRD §9.3; API §7.7 | PRD / API / implementation |
| A5 | Defaults: Pay at Business enabled; Online Payment disabled until business Razorpay configuration and Test Mode verification. Disabling Online Payment must not invalidate existing transactions or reconciliation. | PRD §9.5 | PRD / API / implementation |
| A6 | Ten-minute configurable hold. `pending_payment` blocks only while hold is valid; expiry releases availability without changing status and never auto-confirms. No new expired booking status. | PRD §9.6; API §5, §7 | PRD / API / implementation |
| A7 | Option A: never install, depend on, or reuse stock `payment_razorpay`. Reuse only the native Odoo payment framework with verified business-aware isolation. Each business settles directly to its own Razorpay merchant account; no shared platform account or split settlement. SaaS subscription only; no platform commission. Secrets encrypted/isolated per business/environment; never plaintext `ir.config_parameter`, logs, or client exposure. | PRD §9.7–9.8; API §7, §8.5 | PRD / API / implementation |
| A8 | No automatic refunds and no refund endpoint/workflow in MVP; cancellation does not initiate provider refund. No card data storage; client success/amount/status never trusted; underpayment never successful. Legacy payment fields and historical values preserved without invented backfills. | PRD §9.9–9.10; API §7.6 | PRD / API / implementation |
| A9 | Booking-create `Idempotency-Key` retention is 24 hours. Payment idempotency remains a separate layer. | API §1.10 | API / implementation |

### 2.2 Explicitly rejected alternatives — REJECTED

| ID | Rejected option | Reason / source |
|---|---|---|
| R1 | Partial payment, percentage/fixed advance, remaining-balance, separate Pay Later, collection ledger/cash/UPI/card collection workflow. | Removed active MVP scope — PRD §9.9 |
| R2 | Automatic refunds, refund endpoint, provider refund on cancellation. | Removed active MVP scope — PRD §9.9, API §7.6 |
| R3 | Installing/reusing stock `payment_razorpay` or provider-code-only transaction lookup. | Fails business-specific credential routing — PRD §9.7 |
| R4 | Shared platform Razorpay account or platform commission/split settlement on service payments. | Violates per-business settlement/isolation — PRD §9.7–9.8 |
| R5 | Auto-confirming an expired hold or adding an expired booking status without separate lifecycle/API/migration review. | PRD §9.6 |
| R6 | Plaintext payment secrets, client-trusted success flags, storing card data, or generic ORM bypass of protected payment transitions. | PRD §9.3, §9.10; API §8 |

### 2.3 Approved Group E decisions — D1–D20

| ID | Approved Product Owner decision | Status | Implementation / contract note |
|---|---|---|---|
| **D1** | Maintain four independent gates: Product Owner decisions, API/contract approval, technical verification, and implementation authorization. | **APPROVED** | No gate implies another. Gate 2 (API/contract) is **APPROVED**; Gate 3 is **PASS** (combined M0 + E5 governance acceptance recorded 2026-12-18; evidence acceptance only); Gate 4 (implementation) is **APPROVED WITH CONDITIONS** (M2–M5 local implementation and mocked-provider testing authorized; E7-B, database operations, Git commits/pushes remain separately unauthorized). |
| **D2** | Customers may cancel their own `pending_payment` booking whether its hold is active or expired. Cancellation reason is mandatory. Repeated cancellation is idempotent. | **APPROVED** | Payment status is not automatically changed; no automatic refund; later verified success follows D5/D6. |
| **D3** | Rescheduling `pending_payment` bookings is prohibited in the MVP. | **APPROVED** | Preserve existing reschedule rules for confirmed/pending_confirmation only. |
| **D4** | Verified payment success after hold expiry requires manual reconciliation. Never automatically confirm the booking, even if the slot currently appears available. | **APPROVED** | Record verified payment truth/evidence; no automatic refund. |
| **D5** | A cancelled booking remains cancelled after late verified payment success. Preserve payment truth and evidence against the original booking. No automatic refund. | **APPROVED** | Never auto-reopen, reclaim the slot, or rebind the provider payment ID to another booking/transaction. |
| **D6** | Reconciliation permissions: Business Owner/Manager for own-business cases only; Staff has no authority; System Administrator handles cross-business and exceptional reconciliation. No role may rebind an immutable provider payment ID or transaction binding. All reconciliation actions require append-only audit evidence. | **APPROVED** | Evidence includes resolver, role, timestamp, disposition, rationale, verified provider identifiers/amount/currency/account/environment, and evidence reference; never secrets. |
| **D7** | Full automatic capture only. Disable partial capture and manual capture paths in the MVP. | **APPROVED** | Applies to native Odoo payment paths and custom integration; provider account capture configuration must be verified. |
| **D8** | Durable payment intent is authoritative. Maintain one active intent per booking. Explicit states: `intent_persisted`, `dispatch_not_started`, `provider_request_in_progress`, `outcome_unknown`, `provider_order_bound`, `known_failed_no_order`. Ambiguous timeout/crash becomes `outcome_unknown`. Never automatically create another order until reconciliation establishes a safe outcome. | **APPROVED** | Intent persistence and dispatch marker precede provider order creation; same-key replay only while unresolved. Provider receipt idempotency remains UNVERIFIED. |
| **D9** | Enforce global local uniqueness: `UNIQUE(provider_code, provider_payment_id)`. The binding is immutable. Conflicts must never silently rebind an existing payment ID. | **APPROVED** | Binding validates business, account, environment, order, transaction/intent, amount, and currency. Provider global uniqueness remains UNVERIFIED. |
| **D10** | Zero results from provider lookup do not prove non-creation. Keep `outcome_unknown` until authoritative negative-result semantics are independently verified. | **APPROVED** | No automatic second order; requires complete pagination, reliable coverage, consistency/visibility and defensible negative-result evidence. |
| **D11** | Use an opaque per-business webhook route token mapped server-side to business, account, environment, and secret. The route token is only a routing hint. Verify raw-body signature and transaction/business binding. No fallback secret. | **APPROVED** | Unknown route/account or invalid signature: 400, telemetry only, no raw-body storage. |
| **D12** | Webhook acknowledgement: HTTP 200 only after durable acceptance. Already-processed duplicate: 200, no-op. Active processing duplicate: 200, no-op. Valid signed unknown transaction: durable signed-unbound quarantine then 200. Durable conflict record: 200 after commit. Storage failure before durable acceptance: 503. Invalid signature/unknown route/account: 400, no raw body stored. Worker crash after acknowledgement: recover through lease expiry and retry worker. | **APPROVED** | 200 means durable receipt, not processing success. Permanent conflicts are durably recorded and never mutate/rebind. |
| **D13** | Initial configurable quarantine controls: maximum body 64 KiB; per-business 500 records or 5 MiB; global 5,000 records or 50 MiB; signed quarantine admission 30/minute/business, burst 60; global signed admission 300/minute; raw verified quarantine payload 30 days; audit/evidence metadata 1 year; invalid-signature telemetry 7 days, no raw body. When limits are reached, do not silently discard or falsely acknowledge; return 503 if durable acceptance is impossible. | **APPROVED** | Initial MVP defaults, not provider guarantees. Controls are configurable and must not create unbounded storage. |
| **D14** | Credentials encrypted and isolated per business/environment. Rotation: new credential → verify → activate → overlap → retire. Default webhook-secret overlap 30 days, extended if verified provider retry requirements demand it. Emergency revocation supported. | **APPROVED** | No cross-business/environment secret fallback; provider retry/rotation behavior remains UNVERIFIED. |
| **D15** | Custom provider code: `appointment_razorpay`. Do not install, depend on, or reuse Odoo's standard `payment_razorpay` addon. Reuse native Odoo payment framework only with verified business-aware isolation. | **APPROVED** | Stock Razorpay webhook/portal/checkout exposure must not be used for appointment payments. |
| **D16** | API idempotency applies to `/payments/initiate` and `/payments/verify`. Same key and same canonical request: safe replay. Same key with changed request: 409 conflict. Concurrent identical request: one operation owner. Ambiguous timeout: outcome unknown. API idempotency, provider event deduplication, and payment-operation idempotency remain separate layers. | **APPROVED** | Exact DTO fields, response envelopes, and stable error-code names remain subject to API/contract approval. |
| **D17** | Keep `pending_payment`; do not introduce an expired booking status. Expose `hold_active` and `hold_expires_at` in the appropriate API DTO. | **APPROVED** | `pending_payment` may remain after expiry; `hold_active` is derived from expiry and does not by itself confirm booking status. |
| **D18** | Booking-side lock order: staff → booking → payment transaction, with deterministic ordering. Native transaction-first paths must not acquire booking/staff locks while holding transaction locks. Use durable outbox processing for cross-domain transitions. Do not claim global serialization until every mutation path is verified. | **APPROVED** | All custom and native mutation paths require inventory, guard/isolation, and concurrency verification. |
| **D19** | Verify and guard all relevant native Odoo payment paths, including confirmation, capture, partial capture, validation, cron, portal/checkout exposure, and transaction state transitions. `done` alone must never mark an appointment booking paid. Payment truth must pass through the dedicated business-aware transition. | **APPROVED** | Native compatibility and guards remain subject to technical verification and isolated tests. |
| **D20** | Reconcile the approved decisions into PRD, API Specification, and Development Plan. Keep documentation consistent and record Group D status accurately: executed read-only, READY WITH CONDITIONS, NOT PASSED. | **APPROVED** | Documentation reconciliation performed; no code, database, provider, test, or implementation authorization. |

---

## 3. PRD / API / development-plan impact matrix

| Decision area | PRD impact | API impact | Development-plan / implementation impact |
|---|---|---|---|
| Cancellation, rescheduling, late success, cancelled-booking later payment | §7.1, §7.2, §9.6 | §5.8, §5.9, §7 intro, §7.4–7.5, §7.8 | §16 Stage E/F; booking/payment lifecycle services |
| Reconciliation permissions/evidence | §9.6, §17 | §7.4–7.5, §7.8 | Stage E/F; backend actions, audit evidence |
| Automatic full capture only | §9.1, §9.7 | §7 intro, §7.4–7.5 | Stage E/F; provider config and native-action guards |
| Durable intent, payment-ID uniqueness, zero-result policy | §9.7 | §1.10, §7.1, §7.4–7.5 | Stage D/E/F; payment intent/binding models, workers |
| Webhook routing, acknowledgement, quarantine/retention | §9.7 | §7.5, §8.5 | Stage E/F; controller, event/lease/quarantine models |
| Credential rotation/retention, provider code/account config | §9.7–9.8 | §7, §8.5 | Stage D/E/F; provider/account config, secrets |
| Exact DTOs, errors, idempotency, hold status fields | §9–10 | §1.5, §1.10, §5.4–5.7, §7, §9 | Stage E/F; controllers, error mapping, idempotency |
| B1 locking and C1 native compatibility | §4.9, §9.6–9.7 | §5, §7 | Stage E/F; locking contract, outbox, guards, tests |
| Four-gate governance | No payment policy change | No contract semantic change | Development-plan governance/authorization process |
| Documentation reconciliation | §9.7 | Header, §7, §9 | §16 status/dependency wording |

---

## 4. Group D historical status

**EXECUTED READ-ONLY — READY WITH CONDITIONS — NOT PASSED.**

- The prior technical feasibility spike was executed read-only and returned **READY WITH CONDITIONS**. It was neither “never executed” nor “passed”.
- Unresolved conditions: independent per-business credentials; secure encrypted storage; exact transaction→business/provider/account mapping; business-aware webhook routing and secret selection; signature verification using the correct business secret; dedup/replay/lease recovery; native `payment.transaction` lifecycle compatibility; transaction↔booking consistency.
- Provider-level items remain UNVERIFIED unless independently tested: receipt idempotency; order lookup completeness/pagination/consistency/negative-result semantics; timeout/lost-response recovery; webhook retries/secret rotation/duplicate behavior; Razorpay payment-ID global uniqueness; provider account capture configuration.
- PRD §9.7, API §7 status/introduction, and Development Plan §16 have been reconciled to this historical status.
- **E5 cross-reference (2026-12-18):** the M0 evidence package (§1 architecture/guard design, §4 E7-A official-documentation review) does not change this historical Group D status. Design guards/policies recorded there are design evidence only — Group D conditions are not implementation-complete, no provider runtime/account condition is marked tested, and E7-B test-mode runtime verification remains post-Gate-4 work, not started.

---

## 5. Technical verification tracker

None of these items is passed by Product Owner decision approval. The tracker wording below is preserved as the historical tracker; for current evidence, see the note after the table (§5.1).

| # | Verification item | Status |
|---|---|---|
| 1 | Razorpay receipt idempotency guarantees | **UNVERIFIED** |
| 2 | Provider order lookup completeness, pagination, consistency and negative-result semantics | **UNVERIFIED** |
| 3 | Timeout/lost-response recovery | **UNVERIFIED** |
| 4 | Webhook signature, retries, secret rotation and duplicate behavior | **UNVERIFIED** |
| 5 | Odoo native payment lifecycle compatibility (confirmation, capture, partial capture, validation, cron, portal/checkout, state transitions) | **UNVERIFIED — source inspection required, then isolated tests** |
| 6 | Transaction/booking/staff locking and concurrency | **UNVERIFIED — source inventory and concurrency tests required** |
| 7 | Durable outbox crash recovery | **UNVERIFIED** |
| 8 | Business/account/environment isolation | **UNVERIFIED** |
| 9 | API DTO and error contract completeness | **APPROVED — Gate 2** (contract text approved; implementation of the contract remains not authorized until Gate 4) |
| 10 | Runtime tests in the isolated approved development environment | **NOT RUN — separate authorization required** |

### 5.1 Current evidence distinction (E5 reconciliation, 2026-12-18)

- **E7-A complete:** official public Razorpay documentation review recorded 2026-12-18 in the M0 evidence package (§4). This closes only the pre-implementation desk review.
- **E7-B not started:** provider-level runtime/account items in rows 1–4 and 7–8 remain **UNVERIFIED** at runtime and require authorized Test-mode verification after Gate 4; no provider guarantee is marked proven.
- **Native-source items (rows 5–6):** covered by M0 §1.6 design evidence (guard matrix) as design requirements; the guards and their tests remain unimplemented.
- **Row 10:** runtime tests remain not run pending separate authorization. Row 9 is resolved by Gate 2 **APPROVED** (see §1).

---

## 6. Remaining blockers and classification

### 6.1 Actual security / correctness blockers

- Group D conditions remain unresolved; the spike has not passed.
- Provider receipt idempotency, order lookup/zero-result proof, and payment-ID uniqueness scope remain UNVERIFIED; design must fail closed (`outcome_unknown`, no automatic second order, immutable local binding).
- Native Odoo payment paths, B1 locking order, durable outbox recovery, webhook routing/secret handling, and reconciliation guards remain unverified and unimplemented.
- API/contract approval (Gate 2) is **APPROVED** and exact DTO fields, envelopes, and stable error-code names are frozen in `docs/API_SPECIFICATION.md`; implementing that contract now has Gate 4 **APPROVED WITH CONDITIONS** for local implementation and mocked-provider testing.
- Explicit implementation authorization is **APPROVED WITH CONDITIONS** per `WP2-E-5_GATE_4_IMPLEMENTATION_AUTHORIZATION_PACKAGE.md`. Scope: M2–M5 local implementation and mocked-provider testing only. E7-B, database operations, and Git operations remain separately unauthorized.

### 6.2 Runtime verification required

- All items in §5, including isolated provider test-mode verification (E7-B) only after separate written authorization and credentials policy.
- Source-level gap closure and test-case preparation must precede runtime verification.
- E7-B requires separate explicit Product Owner authorization covering credentials, provider calls, test account/environment, and permitted operations.
- Database operations (migrations, module upgrades, any DB writes) require separate explicit Product Owner authorization before execution.

### 6.3 Deferred non-MVP enhancements

- Refunds/refund workflow, partial payments/advances/remaining balance, Pay Later, collection ledger, platform settlement/commission, Android rollout, and native mobile implementation beyond the approved backend/API sequence. Mobile-specific implementation requires prior Product Owner notification (Xcode will be installed before iOS stage).

---

## 7. Ordered minimal next work plan

1. **Close source-level technical verification gaps:** inspect and record native Odoo payment paths, locking order, outbox/isolation design, provider lookup/idempotency assumptions, and guard requirements. No runtime/provider calls.
2. **Prepare exact test cases:** native `payment.transaction` paths, webhook signature/retry/rotation/quarantine, API/payment idempotency, concurrency/locking, crash recovery, business/account/environment isolation, and reconciliation.
3. **Begin M2–M5 local implementation and mocked-provider testing** per Gate 4 conditional approval (`WP2-E-5_GATE_4_IMPLEMENTATION_AUTHORIZATION_PACKAGE.md`):
   - M2: configuration, provider implementation, credential architecture and business isolation.
   - M3: durable payment intent, immutable binding, API foundations and mocked-provider behavior.
   - M4: webhook implementation, outbox, quarantine, native Odoo lifecycle guards and controlled payment-truth transition.
   - M5: reconciliation, late/cancelled payment handling, audit and final local implementation evidence.
4. **Preserve all safety boundaries:**
   - No Razorpay dashboard access, Test Mode credentials, or real API calls (E7-B remains separately unauthorized).
   - No database writes, migrations, or module upgrades (separate explicit approval required).
   - No Git commits, pushes, or broad staging (separate explicit approval required).
   - Work in small logical milestones; preserve all pre-existing modified/untracked files.
5. **Complete backend payment integration and API before mobile work:** do not begin mobile-specific implementation without notifying the Product Owner first.

---

## 8. Exact next Product Owner action

Review this reconciled decision document and the updated PRD/API/Development Plan for accuracy. Gate 2 (API/contract approval) is already **APPROVED** and must not be re-requested. Combined M0 + E5 governance acceptance is recorded 2026-12-18 (Gate 3 **PASS**; evidence acceptance only, not implementation). Gate 4 is **APPROVED WITH CONDITIONS** per `WP2-E-5_GATE_4_IMPLEMENTATION_AUTHORIZATION_PACKAGE.md`, authorizing M2–M5 local implementation and mocked-provider testing with the following mandatory conditions:

### A. Razorpay E7-B remains separately unauthorized
- No Razorpay dashboard access or configuration.
- No Test Mode credentials.
- No real Razorpay API calls or webhook delivery.
- E7-B requires separate explicit written Product Owner authorization.
- M5 may prepare E7-B test scenarios and implementation, but must not execute provider-dependent verification without that separate approval.
- Live/production credentials and provider calls remain prohibited.

### B. Database operations remain separately unauthorized
- Migration/schema code may be authored as part of implementation.
- Applying migrations or Odoo module upgrades/installations requires separate explicit written approval.
- This includes `abook20_e2_base` on port 5434.
- No database writes, upgrades, migrations, installation, or DB-backed test execution until separately approved.
- Port 5432 and all protected databases remain prohibited.
- Before any subsequently approved E2 operation, fresh verification of PostgreSQL PID, data directory, socket, port and database identity is mandatory.

### C. Git operations require separate approval
- Work must preserve all pre-existing modified and untracked files.
- No broad staging.
- No `git add .` or `git add -A`.
- No commits, pushes, resets, rebases, merges, stashes, cleanup or branch changes without separate explicit Product Owner approval.
- Implementation should be divided into small logical milestones and reviewed before checkpoint commits.

### D. Frozen decisions remain unchanged
- D1–D20 remain frozen.
- No partial payments, advances, refunds, shared platform merchant accounts or stock `payment_razorpay` dependency.
- No automatic confirmation after expired holds.
- No automatic reopening of cancelled bookings after late payment.
- Payment truth and booking confirmation must remain separate.

### E. Existing safety and regression requirements
- Existing Mark as Paid behavior remains restricted to `pay_at_business`.
- Existing regression suite must remain green; baseline must be freshly verified before implementation.
- All 19 native Odoo lifecycle guard paths require evidence.
- Full regression, security, concurrency, webhook recovery and reconciliation evidence must be delivered before final acceptance.
- Gate 4 approval does not mean M2, M3, M4 or M5 are completed or passed.

The next separate governance actions are: (1) separate explicit approval for E7-B Razorpay test-mode verification when M5 preparation is complete; (2) separate explicit approval for database operations when migration code is ready; (3) separate explicit approval for Git commits/pushes at implementation checkpoints.
