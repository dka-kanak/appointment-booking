# WP2-E-5 — G-1e Completion Verification and Group D Implementation Roadmap

**Date:** 2026-12-18  
**Repository:** `/Users/kanak/workspace/appointment-booking`  
**Branch:** `main`  
**HEAD:** `6e7feb475d6a08d267d929f54250584adb0158ad`  
**Mode:** Read-only audit/report. No source, documentation, dependency, database, configuration, or Git-history changes were made. No tests, migrations, upgrades, provider calls, or credentials were used.  
**Only file created by this task:** this report (`WP2-E-5_G1E_COMPLETION_AND_GROUP_D_IMPLEMENTATION_ROADMAP.md`).

> **Authority and reconciliation note:** This report treats observable source code, the current Git baseline, and the latest audit/recovery reports as authoritative. It does **not** rely on the pre-existing untracked `AUDIT_REPORT_WP2_E5_G1e.md` where that report conflicts with source or newer evidence. In particular, that report's port/`5434` claim for its own test run, its double-counted “1,057” test total, and its claimed payment implementations are superseded by `AUDIT_RECONCILIATION_G1e4F.md`, `AUDIT_REPORT_WP2_E5_GROUP_D_TECHNICAL_VERIFICATION.md`, `AUDIT_REPORT_POSTGRESQL_E2_ISOLATION_RECOVERY.md`, and `AUDIT_REPORT_G1E9_ISOLATED_REGRESSION.md`.
>
> **Working-tree preservation:** Before this report, the repository had **18 pre-existing modified tracked files** and **6 pre-existing untracked files**. All were preserved untouched. This report is the only file added.

---

## Executive Summary

| Question | Answer |
|---|---|
| **G-1e verdict (one of the three completion options)** | **`G-1e COMPLETE WITH KNOWN LIMITATIONS`** — booking/API/notification foundation implemented and isolated-regression verified; Razorpay integration and provider-dependent security paths are not implemented, so “COMPLETE AND VERIFIED” is not justified; the G-1e booking-side scope itself is not incomplete. |
| **Latest valid regression evidence** | G-1e-9 isolated E2 run on **`abook20_e2_base`**, isolated PostgreSQL cluster **port `5434`** at `/Users/kanak/abook20-e2/pgsocket`: targeted **123/123**, full **795/795** (793 module + 2 web JS), concurrency **16/16**, zero failures/errors/skips. |
| **Razorpay integration** | **Not implemented at all.** No `payment` dependency, no custom provider `appointment_razorpay`, no payment models/services/controllers/ACLs/crons, no `/payments/*` routes, no webhook/quarantine/intent/binding/reconciliation code. Online payment remains fail-closed (`_is_razorpay_configured()` and `_is_razorpay_test_mode_verified()` both return `False`). |
| **Group D status** | **EXECUTED READ-ONLY — READY WITH CONDITIONS — NOT PASSED.** Technical verification report (`AUDIT_REPORT_WP2_E5_GROUP_D_TECHNICAL_VERIFICATION.md`) confirms blockers. |
| **Gates** | **Gate 1 APPROVED** (D1–D20); **Gate 2 APPROVED** per explicit Product Owner approval recorded earlier in the engagement record (repository docs still show `PENDING` — stale, not re-requested); **Gate 3 NOT PASSED**; **Gate 4 NOT GRANTED**. |
| **Overall project progress (updated estimate)** | **~48% of Rollout 1 (planning estimate, ±5 pp)** — backend foundation ~80%, payment stream ~25% (foundations only; provider integration 0%), Flutter iOS app 0%, real-device E2E 0%, production release 0%. See Part G for the explicit weighting. |
| **Mobile app** | Not started; `mobile/` contains only `.gitkeep`; no Flutter/Dart/Xcode files. No mobile development is authorized or started by this report. |

---

# PART A — G-1e Completion Verification and Classification

## A1. G-1e Verdict

**Selected verdict: `G-1e COMPLETE WITH KNOWN LIMITATIONS`.**

Among the three completion options (`COMPLETE AND VERIFIED` / `COMPLETE WITH KNOWN LIMITATIONS` / `INCOMPLETE`):

- **Not `COMPLETE AND VERIFIED`:** G-1e's booking-side foundation is implemented and tested, but (a) Razorpay/provider integration, payment APIs/webhooks, native Odoo payment-path guards, and reconciliation are absent, (b) repository docs still conflict with the recorded Gate 2 approval status and the implemented `status_group` filter, and (c) the prior untracked audit report contains unsupported claims that had to be reconciled.
- **Not `INCOMPLETE`:** The G-1e booking-side scope (booking service/DTOs/cancellation/reschedule/hold/idempotency/options/Mark as Paid/notification outbox/concurrency) is present in source and passed the full isolated regression run (795/795) including 16/16 real PostgreSQL concurrency tests.
- **`COMPLETE WITH KNOWN LIMITATIONS`:** The implemented G-1e foundation is complete for what it covers; the limitations are explicit, documented below, and owned by Group D/E/F and the gate process rather than hidden inside G-1e.

**Provider integration statement:** **Razorpay integration is not implemented.** Online Payment remains fail-closed and unavailable; all payment-intent, webhook, quarantine, credential, native-path guard, payment-API, and reconciliation capabilities remain design-only, not implemented, or partial. Group D did not pass and Gate 3 remains NOT PASSED.

## A2. Latest Regression Evidence (authoritative: G-1e-9)

Evidence source: `AUDIT_REPORT_G1E9_ISOLATED_REGRESSION.md` (verdict `PASS — ISOLATED REGRESSION VERIFIED`). No tests were run by this roadmap task.

| Evidence item | Verified value |
|---|---|
| Branch / HEAD | `main` / `6e7feb475d6a08d267d929f54250584adb0158ad` |
| Isolated PostgreSQL cluster | PID `11066`, data dir `/Users/kanak/abook20-e2/pgdata`, port **`5434`**, Unix socket `/Users/kanak/abook20-e2/pgsocket`, listener `127.0.0.1:5434` |
| Database | **`abook20_e2_base`**, user `kanak`, module `knk_appointment_booking` installed |
| Odoo connection line in logs | `odoo: database: kanak@/Users/kanak/abook20-e2/pgsocket:5434` |
| Targeted tests | **123/123 passed** (91 `TestBookingController` in `test_api_booking_controller.py` + 32 `TestPublicReadController` in `test_api_public_read_controller.py`), 0 failed, 0 errors, 0 skipped |
| Full module suite | **795/795 passed** = **793 module tests across 27 test files** + **2 selected web JS tests** (`WebSuite.test_unit_desktop`, `MobileWebSuite.test_unit_mobile`), 0 failed, 0 errors, 0 skipped |
| Concurrency tests | **16/16** `TestAppointmentConcurrency` tests executed inside the full run against real PostgreSQL subprocesses/independent connections, all passed |
| Default 5432 cluster | PID `578` untouched; no connection made by the G-1e-9 test task; identity verified unchanged pre/post |
| Test logs | `/private/var/folders/x0/t1xw7594bx4h6zjy5f22yth0000gn/T/opencode/g1e9_targeted.log` (`0 failed, 0 error(s) of 123 tests`) and `g1e9_full.log` (`0 failed, 0 error(s) of 795 tests`) |
| Post-test DB identity | Same isolated PID/data dir/port/socket; DB `abook20_e2_base`; module still installed; no PostgreSQL stop/restart |

**Chronology / superseded evidence:**

1. G-1e-6 found the earlier G-1e-5 test run had occurred after intended isolated cluster shutdown and was executed against the default 5432 cluster containing protected databases (`abook20_e2_base` only installed copy). That early evidence was invalid as isolated verification.
2. `AUDIT_REPORT_POSTGRESQL_E2_ISOLATION_RECOVERY.md` verified the isolated cluster data dir was cleanly shut down (`pg_controldata`: `shut down`; no `postmaster.pid`; clean smart-shutdown log), port `5434` and socket directory clear, and proposed recovery after explicit PO approval.
3. G-1e-9 then executed the targeted, full-module, and concurrency tests against the restored isolated cluster on **port 5434 / socket `/Users/kanak/abook20-e2/pgsocket` / DB `abook20_e2_base`**, with pre/post cluster identity and logs proving isolation. This is the latest valid regression evidence.

**Test-count note:** 793 `def test_` methods were confirmed across 27 module test files. The “795” full count includes Odoo's 2 web JS tests selected by the full module run. Targeted (123) and concurrency (16) tests are subsets of the 793 module tests; they must not be added together as a unique total.

## A3. G-1e Area Classification

Classification labels used exactly as requested: **COMPLETE AND VERIFIED** / **COMPLETE WITH KNOWN LIMITATIONS** / **INCOMPLETE** / **BLOCKED BY PROVIDER INTEGRATION**.

| # | G-1e area | Classification | Evidence / reason |
|---|---|---|---|
| 1 | Booking creation, payment-option snapshot validation, zero-payable handling | **COMPLETE AND VERIFIED** | `models/appointment_booking.py` (`_normalize_creation_payment_option`, `_reserve_atomic`) and `services/booking_service.py` (`_resolve_creation_payment_option`, `_canonical_booking_request`) enforce positive-payable requires `online`/`pay_at_business`; zero-payable accepts omitted/null and stores `NULL`; server-side availability checked; no client amount/status/option trust. Tests: `test_booking_service.py` `TestBookingPaymentOptionCreation`, `test_api_booking_controller.py` create/payment-option tests. |
| 2 | Business/service effective payment options and fail-closed Online Payment gate | **COMPLETE AND VERIFIED** (with explicitly intended provider dependency) | `models/appointment_business.py` `_is_razorpay_configured()` / `_is_razorpay_test_mode_verified()` return `False`; `_get_effective_payment_options()` returns exactly ordered `online`, `pay_at_business` with server availability; business/service DTOs expose options. Online stays disabled until an approved integration overrides the predicates. Tests in `test_api_public_read_controller.py` and `test_booking_service.py` cover defaults, gating, service restriction, business isolation. |
| 3 | Pending-payment hold lifecycle, expiry metadata, configurable duration | **COMPLETE WITH KNOWN LIMITATIONS** | Booking-side hold complete: `pending_payment` is kept (no expired booking status), default 10 min configurable via `res.config.settings.payment_hold_minutes` with validated range, `hold_expires_at` set only for online creation, availability stops blocking at expiry, DTOs expose `hold_active`/`hold_expires_at`. Tests cover active/expired boundary, no auto-confirm, sequential expiry/rebooking. **Limitation:** late verified payment handling after expiry is impossible/absent until payment integration exists (see area 12). |
| 4 | Cancellation policy (incl. `pending_payment` active/expired) | **COMPLETE WITH KNOWN LIMITATIONS** | `services/booking_service.py` `_CANCEL_POLICY` allows customer cancellation of `pending_payment` active or expired, mandatory non-empty reason, idempotent repeat, clears hold metadata only, leaves `payment_status` unchanged, no provider/refund call; controller/API covered (`test_api_booking_controller.py` 1099–1263; `test_booking_service.py` 217–269; cancellation concurrency test). **Limitation:** D5 late-verified-success preservation against cancelled booking cannot be exercised until payment truth/binding exists. |
| 5 | Rescheduling policy, including `pending_payment` prohibition | **COMPLETE AND VERIFIED** | `_RESCHEDULE_POLICY` maps `pending_payment` to `None`; reschedule rejected with no side effects for active/expired hold; existing reschedule rules for `confirmed`/`pending_confirmation` preserved; `test_booking_service.py:285,1000` and controller tests cover it. |
| 6 | Controlled Mark as Paid transition and ORM protection | **COMPLETE AND VERIFIED** | `models/appointment_booking.py` `_mark_as_paid()` / `_write_mark_as_paid()` locks booking row, rechecks authorization/eligibility under lock (`completed + pay_at_business + unpaid`; Owner/Manager own business or System Administrator; Staff/customer denied), idempotent repeat returns paid without second write/audit, sets `paid_confirmed_by_id`/`paid_confirmed_at` only; generic `create`/`write`/`_write_internal`/`_write_atomic`/`_write_lifecycle` guards reject payment-field bypass even for admins. `test_mark_as_paid.py` (32 tests) + concurrency race test cover it. |
| 7 | Booking API DTOs, envelopes, error mapping, ownership, upcoming/past filtering | **COMPLETE WITH KNOWN LIMITATIONS** | Implemented: `/api/v1/bookings` POST/GET, `/bookings/{id}`, `/cancel`, `/reschedule`; `{data, meta}` / `{error, meta}` envelopes and `X-Request-ID`; strict body allow-lists; cross-customer 404; pagination default 20/max 100; `status_group=upcoming|past` filtering; DTO exposes decimal string amounts, ISO currency, hold fields, `payment_reference: null` and `reconciliation_required: false` until payment integration; no private fields. **Limitations:** (a) repository API spec still labels a separate `/bookings/upcoming` proposal while implementation uses `GET /api/v1/bookings?status_group=upcoming` — documented contract discrepancy needing authorized doc/contract reconciliation; (b) payment fields are placeholders until Group E. |
| 8 | Booking-create idempotency | **COMPLETE AND VERIFIED** | `services/booking_service.py` + `models/appointment_idempotency_request.py`: customer/operation/key scoped unique claim, canonical SHA-256 fingerprint (timezone/date/time normalization, sorted answers, payment option), 24-hour retention, replay returns safe DTO with 200 vs new 201, changed request → `409 IDEMPOTENCY_CONFLICT`, rollback on failed reservation, expired-key restart without deleting booking, no fingerprint/raw answers exposed. `test_booking_idempotency.py` (13) + `test_appointment_concurrency.py` same-key race tests cover it. |
| 9 | Notifications/device registration/delivery outbox foundation | **COMPLETE WITH KNOWN LIMITATIONS** | Device encryption keyring (`KNK_ABOOK_DEVICE_TOKEN_SECRET` env), device/notification controllers, notification creation, per-channel delivery outbox (`appointment.notification.delivery`) with dedup, lease claim (`SKIP LOCKED`), retries/backoff, worker-crash recovery, reminder and delivery crons. `test_api_device_controller.py` (16), `test_device_notification_service.py` (43), `test_notification_controller.py` (17), etc. **Limitations:** APNs transport is mocked/no real APNs delivery; real OTP/SMS provider selection is still unapproved; real-device push verification deferred to mobile Stages 8–9. |
| 10 | Authentication, sessions, OTP, refresh-token keyring, rate limiting, public reads | **COMPLETE WITH KNOWN LIMITATIONS** | Auth/OTP/session/refresh/lineage/keyring controllers/services and tests implemented (33+10+7+10+42+23+7+9+39 tests etc.); public business/service/staff/category/availability reads implemented with isolation and 32 tests; rate-limit cleanup etc. **Limitations:** real SMS/OTP provider and sender identity undecided (production OTP disabled until separate approval); password login disabled per spec; keyring v2 issuance disabled by default; environment/gate docs stale lines remain. |
| 11 | Concurrency verification and booking-side lock ordering | **COMPLETE WITH KNOWN LIMITATIONS** | Real PostgreSQL concurrency suite (16 tests) passes on isolated cluster; `_lock_staff_rows` sorts staff IDs and uses `SELECT ... FOR UPDATE` + write-date bump for REPEATABLE READ snapshot retry semantics; reservation locks idempotency→staff→booking; reschedule/cancel lock staff; Mark as Paid locks booking row; tests cover races/replays/rollback/expires. **Limitation:** `staff → booking → payment transaction` ordering cannot be completed or tested for payment paths because no payment transaction integration exists; native transaction-first paths unguarded (Group D D18 partial). |
| 12 | Razorpay online payment integration, payment API/webhook, intent/binding, native payment guards, reconciliation, payment notifications | **BLOCKED BY PROVIDER INTEGRATION** (capability is **not implemented**; design/gates not passed) | Current source has **no** payment dependency (`__manifest__.py` depends only `base`, `resource`, `mail`), **no** payment models/controllers/services/ACLs/crons, **no** `/api/v1/payments/*` or webhook route, **no** `appointment_razorpay` provider, **no** durable intent/binding/quarantine/reconciliation, **no** native `payment.transaction` guards. Online payment is fail-closed. Group D report confirms D6–D16 and D19 are design-only/not implemented/partial; provider guarantees and sandbox behavior UNVERIFIED; Gate 3 NOT PASSED; Gate 4 NOT GRANTED. |

## A4. Remaining Limitations and Discrepancies (must not be hidden)

1. **No Razorpay integration exists.** Zero payment-specific source files, models, services, controllers, ACLs, crons, webhook routes, or tests. `payment`/`payment_razorpay` are uninstalled in `abook20_e2_base`. The online option can never become available until an approved payment module overrides the fail-closed predicates. This is expected for G-1e foundation scope but blocks Group D/E/F completion and Online Payment.
2. **Native Odoo payment engine is unguarded.** Native provider lookup is by `code` only; `payment.provider.company_id`/native ACLs are `res.company` + `base.group_system` scoped; native confirmation/capture/partial-capture wizard/refund/void/validation/post-processing cron/portal/checkout/status routes exist but have no appointment-business binding, isolation, or guards. A `payment.transaction` state of `done` alone does not mark a booking paid (there is no integration to mark it at all).
3. **Provider behavior remains UNVERIFIED:** Razorpay receipt idempotency; order lookup completeness/pagination/consistency/negative-result semantics; timeout/lost-response recovery; exact webhook header names/signature canonicalization/event-ID schema/retries/rotation/duplicate behavior; global Razorpay payment-ID uniqueness scope; provider account capture configuration (auto/full capture only). Designs must fail closed (`outcome_unknown`, no automatic second order, immutable local binding).
4. **Payment API contract status/reconciliation:** the payment API contract text is frozen as a reviewable candidate in `docs/API_SPECIFICATION.md` §1.6/§5.10/§7.0–§7.9, but the repository docs still display Gate 2 `PENDING` (stale relative to the explicit earlier Product Owner approval in the engagement record). This report records Gate 2 as **APPROVED per the engagement record** and does **not** re-request approval; repository documentation reconciliation requires separate authorization and was not performed.
5. **`/bookings/upcoming` contract inconsistency:** implementation exposes `GET /api/v1/bookings?status_group=upcoming|past`; API_SPEC §5.6 still lists a separate `/bookings/upcoming` as a proposal. Tests explicitly assert the shortcut route is not exposed. This must be reconciled in documentation/contract through the authorized process (not by silent code changes).
6. **Prior audit report unreliable:** `AUDIT_REPORT_WP2_E5_G1e.md` misstates its own test port/run environment, double-counts tests (1,057), and claims unimplemented payment features (`payment_intent_state`, `provider_payment_id` uniqueness, webhook service/route, payment service, `payment` dependency, native guards). It must not be used as evidence of implementation or isolated verification.
7. **Real OTP/SMS and real APNs are not verified:** SMS/OTP provider/sender identity is an unapproved open item; notification transport is mock-tested; real iPhone APNs delivery requires the mobile app/physical device in Stages 8–9.
8. **Legacy payment data policy:** legacy service fields (`advance_payment_type`, `advance_payment_percentage`, `advance_payment_amount`) and legacy statuses (`partially_paid`, `refunded`) are preserved and untouched; no backfill mapping or migration is invented. A reviewed migration strategy remains future work (PRD §9.9).

---

# PART B — Group D Implementation Dependency Roadmap (Roadmap D1–D6)

> **Naming warning:** The six roadmap groups **D1–D6 below are roadmap workstreams**, distinct from the approved Product Owner decision IDs **D1–D20** in `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md`. Every roadmap group must preserve all approved constraints (Option A, `appointment_razorpay`, never stock `payment_razorpay`, per-business merchant accounts, no platform split/commission, full 100% online payment only, `pending_payment` 10-min configurable hold with no expired status, no auto-refund, immutable payment binding `UNIQUE(provider_code, provider_payment_id)`, durable intent states/`outcome_unknown` fail-closed, opaque per-business webhook route token + raw-body signature + durable quarantine/503 semantics, encrypted per-business/environment secrets never in plaintext `ir.config_parameter`, lock order `staff → booking → payment transaction` with durable outbox, native-path guards so `done` alone never marks paid, and reconciliation permissions/append-only audit).
>
> **Implementation module boundary:** Approved architecture (`docs/DEVELOPMENT_PLAN.md` §2.1/§16, PRD §9.7, API_SPEC §7.0) places the integration in a separate custom module **`knk_appointment_booking_payment`** depending on `knk_appointment_booking` and Odoo's native `payment` framework — **never `payment_razorpay`**. The core module currently has no `payment` dependency; it should remain payment-framework-free where possible, with the payment module inheriting core models/controllers or using narrowly scoped approved hooks. Exact hook design is subject to implementation authorization/review. Paths below are **expected/planned** and none were created/modified by this report.
>
> **Gate prerequisites for all implementation work:** Gate 2 is recorded as approved earlier in the engagement record (not re-requested here); Gate 3 must pass with evidence (including Group D conditions closed); Gate 4 implementation authorization is NOT GRANTED and no implementation may start until separately granted. Provider calls are test-mode/sandbox only and require separate authorization/credentials policy.

## Dependency Graph (ordered, minimal)

```text
R-D1 (prerequisites, safe isolated env, Gate 3 evidence plan)
  └─> R-D2 (encrypted per-business/account/env config + provider setup)
        └─> R-D3 (durable intent + immutable binding + operation outbox/locking)
              └─> R-D4 (Odoo native payment framework integration + path guards)
                    └─> R-D5 (payment API initiate/status/verify + checkout integration)
                          └─> R-D6 (webhook receipt/quarantine + reconciliation + notifications + full security/sandbox verification)
```

R-D2/R-D3 design can be developed against local/mocked provider adapters; real Razorpay sandbox access is **not** required for structural/local implementation and unit/concurrency tests, but is **required** before final acceptance of provider-dependent items in R-D2 (test-mode/account capture configuration), R-D4 (capture-mode/native integration behavior), R-D5 (order creation, checkout signature, timeout/lost-response, receipt idempotency/order-lookup semantics), and R-D6 (webhook headers/signature canonicalization/event schema/retries/rotation/duplicate behavior and end-to-end sandbox flows). No live Razorpay calls.

---

## R-D1 — Prerequisites, Safe Isolated Environment, and Gate 3 Evidence Closure

**Objective:** Close governance/evidence prerequisites and establish a safe, isolated, reproducible verification environment and exact provider test matrix without touching protected databases or running provider calls prematurely.

**Dependencies:** None beyond approved D1–D20 decisions; Gate 4 for any new runtime/implementation work; existing G-1e-9 isolated regression evidence as baseline.

**Expected files/models/controllers to change:** No payment source files in this group initially. Only after separate authorization: documentation reconciliation of stale repository status/contract text (`docs/API_SPECIFICATION.md`, `docs/DEVELOPMENT_PLAN.md`, `docs/PRD.md` — stale Gate 2 `PENDING` lines and `/bookings/upcoming` vs `status_group=upcoming` discrepancy); a future gate/evidence report; test-plan documentation. No models/controllers expected.

**Odoo native APIs reused:** None newly; existing isolated Odoo 20 test invocation (`--db_host=/Users/kanak/abook20-e2/pgsocket --db_port=5434 --db-filter='^abook20_e2_base$'`) as proven by G-1e-9; no `-i`/`-u` without separate authorization.

**Custom functionality:** None implemented here. Produce/approve: (1) sandbox access and secret-handling policy; (2) provider guarantee evidence matrix; (3) isolated environment runbook using the verified `abook20_e2_base`/5434 cluster (or a separate approved isolated sandbox DB, never the default 5432 cluster/protected DBs); (4) gate/status reconciliation plan.

**Required tests:** No new product tests in this group; verify/record baseline 795/795 and 16/16 from G-1e-9 remains the reference; define exact future test catalog per Parts B/D below; ensure all future tests can run on the isolated cluster with no live provider calls.

**Risks:** Treating G-1e-9 isolated regression pass as Gate 3/Gate 4 approval; doc/gate confusion; running provider tests without authorization; touching default 5432 cluster containing protected databases.

**Acceptance criteria:** Written sandbox/credential policy and Gate 3 evidence acceptance criteria recorded; isolated environment/test runbook approved; repository doc-reconciliation scope explicitly authorized and completed through proper process; no protected DB access, no provider calls, no unapproved implementation. **Real Razorpay sandbox access required in this group?** **No** for local source/source-level closure and test planning; **Yes** to complete the provider-guarantee portion of the Gate 3 evidence package (test-mode only).

**Recommended milestones:**
- **R-D1.1:** Confirm gate record (Gate 1/2/3/4 as stated), authorize doc-reconciliation scope, and record provider sandbox policy/test matrix.
- **R-D1.2:** Validate isolated test environment runbook and prepare the future payment-module test catalog with explicit sandbox vs local-only markers.

---

## R-D2 — Encrypted Per-Business Razorpay Accounts, Credentials, Rotation, and Provider Configuration

**Objective:** Provide the business/account/environment configuration foundation and custom provider code `appointment_razorpay` without ever installing/depending on stock `payment_razorpay`, and with online availability still fail-closed until verified Test Mode configuration exists.

**Dependencies:** R-D1; Gate 4 implementation authorization.

**Expected files/models/controllers (planned, not created):**

- New module `odoo/knk_appointment_booking_payment/__manifest__.py` — depends on `knk_appointment_booking` and `payment`; **must not** list `payment_razorpay`.
- New `odoo/knk_appointment_booking_payment/models/appointment_payment_account.py` (per-business Razorpay merchant account/environment/route token and encrypted credential reference).
- New `.../models/appointment_payment_secret.py` (credential versions: encrypted key secret + webhook secret, active/accepted/previous overlap, retired/revoked states; rotation metadata).
- New `.../services/payment_credential_service.py` (encryption/decryption with env-key-managed AEAD, no plaintext `ir.config_parameter`/logs/DTO; rotation workflow new→verify→activate→overlap→retire/emergency revoke).
- New/inherited `.../models/payment_provider.py` — define provider code `appointment_razorpay`; keep/guard company field mapping to appointment business/account; expose only public key id; disable/forbid partial/manual capture configuration for appointment provider.
- New/inherited `.../models/appointment_business.py` — override `_is_razorpay_configured()` and `_is_razorpay_test_mode_verified()` with authoritative per-business account checks; preserve fail-closed defaults and business isolation; keep `_get_effective_payment_options()` semantics/ordering.
- New `.../models/appointment_payment_route_token.py` or field on account model for opaque per-business route tokens (server-side mapping to business/account/environment/secrets; never exposed as customer credential).
- New `.../security/ir.access.csv`, `.../security/security.xml` / record rules — business-manager/system-admin authorization matching existing groups; no cross-business access; no customer API exposure.
- New `.../views/appointment_payment_account_views.xml`, `.../views/appointment_payment_provider_views.xml` (backend config UI, secrets masked; optional settings entry); inherit `views/appointment_settings_views.xml` only if approved.
- New tests `.../tests/test_payment_credentials.py`, `test_payment_configuration.py`, `test_payment_provider_isolation.py`.

**Odoo native APIs reused:** `payment.provider` model/extension (`code` selection, `is_published`, capture-related fields where guarded), `res.company` linkage constrained with appointment-business mapping, ORM constraints/savepoints, `ir.model.access`/record rules, existing module's environment-key/AES-GCM encryption pattern (not plaintext config), `res.config.settings` only for non-secret settings.

**Custom functionality:** Per-business/per-environment merchant accounts; encrypted secrets with rotation overlap (~30 days default or verified provider requirement), emergency revocation, no fallback across business/account/environment; server-side readiness/Test Mode verification; custom provider code; capture configuration locked to full automatic capture; route tokens; secrets never in `ir.config_parameter`, logs, or any DTO; online option remains unavailable until configuration + Test Mode verification are both true.

**Required tests:** Encryption round-trip/tamper/wrong-key/key-length; secret absence from DTOs/logs/config params; per-business/account/environment ACL/isolation/IDOR; rotation overlap/retire/emergency revocation with no fallback; provider-code gate (stock `payment_razorpay` absent/not depended on); online/pay-at-business option availability transitions; capture-mode constraints; configuration UI/security tests.

**Risks:** Secret leakage in logs/views/DTOs; accidental fallback to another business/account secret; misusing native `payment.provider` company scope instead of per-business account; allowing online before verification; installing stock `payment_razorpay`; migration of secrets if key changes.

**Acceptance criteria:** Business can configure its own test-mode credentials/account securely; Online Payment appears available only after verified config + Test Mode; secrets never exposed/plaintext; full automatic capture enforced by config; business/account/environment isolation proven by tests; stock Razorpay addon never installed/depended on. **Real Razorpay sandbox access required?** **No** for local unit/mocked configuration and isolation tests; **Yes** for verifying real test-mode credentials/account capture configuration and provider setup semantics before exit.

**Recommended milestones:**
- **R-D2.1:** Add encrypted credential/account models + rotation/revocation services + ACLs/rules/views; prove encryption/isolation/no-secret-leak tests locally.
- **R-D2.2:** Add custom `appointment_razorpay` provider code + readiness overrides + capture constraints + route tokens; verify with local/mocked adapter.
- **R-D2.3:** Sandbox-verify test-mode credential readiness and provider account full-auto-capture configuration (separate authorization).

---

## R-D3 — Durable Payment Intent, Immutable Binding, Operation Idempotency, Outbox, and Lock Ordering

**Objective:** Build the authoritative local payment intent/binding/operation state machine and durable cross-domain handoff so no provider call can occur without durable persistence and no ambiguous outcome can auto-create a second provider order.

**Dependencies:** R-D2 (business/account/route-token config); Gate 4.

**Expected files/models/controllers (planned, not created):**

- New `.../models/appointment_payment_intent.py` — one active intent per booking; stable customer-facing `payment_reference`; states `intent_persisted`, `dispatch_not_started`, `provider_request_in_progress`, `outcome_unknown`, `provider_order_bound`, `known_failed_no_order`; booking/business/account/environment/amount/currency bindings; timestamps; payment status mapping (`unpaid`/`pending`/`paid`/`failed`; `outcome_unknown` is not a payment status).
- New `.../models/appointment_payment_binding.py` — immutable `(provider_code, provider_payment_id)` global local uniqueness (`UniqueIndex`/SQL constraint), validates business/account/environment/order/intent/transaction/exact amount/currency; no silent rebinding; conflict records.
- New `.../models/appointment_payment_operation.py` (operation/idempotency layer + durable outbox item/lease) — separate from provider event dedup and API idempotency; dispatch marker persisted before provider order creation; lease owner/expiry, retry/backoff, crash recovery.
- New `.../models/appointment_payment_webhook_receipt.py` / placeholder quarantine linkage reserved for R-D6, or schema prepared here without premature controller (design coordination required).
- New `.../services/payment_intent_service.py`, `.../services/payment_outbox_service.py`.
- New/inherited `.../models/appointment_booking.py` — controlled online payment-truth transition hook (only path to mark online payment truth; preserves booking status/payment status independence; links intent/binding), plus `reconciliation_required`/late-success flags and immutable evidence links. Any core hook in `odoo/knk_appointment_booking/models/appointment_booking.py` must stay under approved controlled-token pattern; no generic ORM bypass.
- New `.../data/ir_cron.xml` — bounded outbox/dispatch recovery cron(s) with lease claims; no unbounded loops.
- New `.../security/ir.access.csv` + record rules for intents/bindings/operations.
- New tests `.../tests/test_payment_intent_states.py`, `test_payment_binding_uniqueness.py`, `test_payment_outbox_recovery.py`, `test_payment_lock_order.py`, `test_payment_idempotency_layers.py`.

**Odoo native APIs reused:** `payment.transaction` reference linkage (no business truth inferred from it), ORM constraints/unique indexes/savepoints/transaction retry, PostgreSQL row locks (`SELECT ... FOR UPDATE`), `SKIP LOCKED` CTE lease pattern already proven in notification delivery outbox, `fields.Datetime`, Odoo cron framework; existing booking locking helpers (`_lock_staff_rows`, booking row lock) and lock-order conventions.

**Custom functionality:** Durable intent is authoritative; state transitions explicit/fail-closed; ambiguous timeout/crash → `outcome_unknown` (HTTP/API contract later returns durable non-terminal state; never auto second order); one active intent per booking; stable reference never overwritten/rebound (new intent only after authoritative `known_failed_no_order` with no active intent); dispatch marker committed before provider call; operation idempotency with one owner; zero-result provider lookup remains `outcome_unknown` until independently verified negative-result semantics; cross-domain transitions via durable outbox; lock order `staff → booking → payment transaction`; native transaction-first paths must not acquire booking/staff locks; no global serialization claim until every path verified; no automatic refund.

**Required tests:** State-machine unit/transition tests (all six states, invalid transitions fail); one-active-intent and booking timing; `UNIQUE(provider_code, provider_payment_id)` conflict/immutability/no-rebind/no-cross-business; dispatch-before-provider-call ordering; concurrent same/different key operation ownership; timeout/crash/lost-response → `outcome_unknown`; zero-result lookup fail-closed; outbox lease crash/retry/recovery; real PostgreSQL concurrency tests for lock order and deadlock/serialization safety; generic ORM write/create protection on new models and booking payment fields; migration/upgrade safety for new models (no legacy drops/backfills).

**Risks:** Partial commit/dispatch ordering bug creating duplicate provider orders; transaction snapshot visibility issues (REPEATABLE READ) around unique claims; lock-order inversion/deadlock with native paths; reference reuse/rebinding; stale lease double-processing; overstating serialization; accidental coupling to native paid state.

**Acceptance criteria:** Intent persisted/committed before provider dispatch; unique immutable provider-payment binding enforced; no duplicate order/intent under concurrency and retries; ambiguous outcomes remain fail-closed `outcome_unknown`; outbox recovers from worker crash; lock order documented/inventoried/tested; generic ORM cannot bypass payment transition; immutable reference/binding preserved. **Real Razorpay sandbox access required?** **No** for local structural/concurrency/outbox tests with mocked provider adapter; **Yes** for later provider order-creation behavior/receipt idempotency/negative-result verification (primarily R-D5/R-D6).

**Recommended milestones:**
- **R-D3.1:** Implement intent/binding/operation schema, constraints, controlled booking truth transition, ACLs; add state/uniqueness/immutability tests.
- **R-D3.2:** Implement durable outbox/leases/dispatch marker and lock-order/hook boundaries; add crash-recovery and real PostgreSQL concurrency tests.

---

## R-D4 — Odoo 20 Native Payment Framework Integration and Guarded Mutation Paths

**Objective:** Integrate the appointment payment flow with Odoo's native `payment.transaction`/provider framework only behind verified business-aware isolation and exhaustive guards, ensuring every native path fails closed for appointment transactions and `done` alone never marks an appointment booking paid.

**Dependencies:** R-D2, R-D3; Gate 4; sandbox for provider capture configuration verification.

**Expected files/models/controllers (planned, not created):**

- `.../models/payment_provider.py` — complete custom provider `appointment_razorpay` implementation; override provider resolution/availability helpers where needed (`_get_provider_domain`, `_find_available_providers`) to require appointment-business/account mapping and reject unsafe stock-style provider-code-only lookup for appointment flows; guard publication/capture flags.
- `.../models/payment_transaction.py` — inherit `payment.transaction`: bind appointment intents/transactions to business/account/environment; block generic/manual confirmation (`action_confirm`/`_set_done`), manual/partial capture (`action_capture`, `_capture`, `payment.capture.wizard` path), refund/void (`action_refund`, `_refund`, `action_void` unless explicitly out-of-MVP/fail closed), validation overrides, `_record`, `_process`, `_post_process`/`_post_process_with_lock`, `_create_*`/transaction state setters, and processing cron effects for appointment provider transactions so no native path can mutate booking payment truth or cross-access data.
- `.../models/payment_data.py` (inherit or guard) — ensure native `payment.data._cron_process` cannot create/confirm/rebind appointment payments outside the dedicated controlled transition; record/reject unsafe payload injection as appropriate; do not treat `payment.data` as webhook quarantine.
- `.../controllers/portal_guard.py` (or inherited native portal/payment-status controllers in payment module) — block/exclude appointment transactions from stock `/payment/pay`, `/payment/transaction`, `/payment/confirmation`, `/payment/status`, `/payment/process`, `/my/payment_method`, token archive/checkout exposure unless an approved appointment-safe route/flow exists; prevent cross-business/account exposure.
- `.../models/appointment_payment_binding.py` / `appointment_payment_intent.py` — link native `payment.transaction` IDs/references as non-authoritative; full binding validation.
- `.../models/appointment_booking.py` (payment module inherit) and, only if approved, core `odoo/knk_appointment_booking/models/appointment_booking.py` / `services/booking_service.py` controlled hook — dedicated business-aware online payment truth transition; booking confirmation/paid only after exact verified amount/currency/status/business/account/environment/binding checks; late/cancelled/expired paths route to reconciliation, never auto-confirm/reopen.
- `.../security/ir.access.csv`, record rules, possibly `.../views` for provider/transaction visibility limited to authorized internal roles.
- New tests `.../tests/test_native_payment_guards.py`, `test_native_capture_guards.py`, `test_native_portal_exposure.py`, `test_native_postprocess_cron.py`, `test_native_transaction_isolation.py`, `test_payment_truth_transition.py` plus concurrency tests with native paths.

**Odoo native APIs reused:** `payment.provider` fields/methods; `payment.transaction` model, fields, state constants, `reference` uniqueness, `provider_reference`, `state`, amount/currency fields, `_set_done`, `_capture`, `_post_process`/`_post_process_with_lock`, `payment.data._cron_process` boundaries; native portal/status controllers only to disable/guard; Odoo ORM/ACL/record-rule mechanisms; Odoo cron boundaries; **never** `payment_razorpay` provider/webhook/checkout code.

**Custom functionality:** Business-aware isolation overlay around native engine; full automatic capture only (disable partial capture/manual capture/manual confirmation/refund-or-void exposure per MVP); provider code `appointment_razorpay`; exact immutable transaction↔intent↔booking↔business↔account↔environment/amount/currency binding; native `done` never equals paid/confirmed; all native mutation hooks route through fail-closed guards/outbox; native transaction-first code never acquires staff/booking locks; stock portal/checkout cannot expose appointment transactions; audit/chatter only on controlled transitions.

**Required tests:** For every native path listed in Part C: prove default/crafted calls fail closed or are blocked: `action_confirm`, `_set_done`, `action_capture`, `_capture`, partial-capture wizard (`support_manual_capture` full_only/partial), `capture_manually`, `action_refund`, `_refund`, `action_void`, validation/state setters, `_record`/`payment.data._cron_process`, `_post_process_with_lock`/`_post_process`, `payment.post_processing_cron`, `/payment/*` portal/status routes, `/my/payment_method`, token archive. Verify `done` alone never pays/confirms booking; underpayment/mismatch rejected; cross-business/account/environment IDOR rejected; transaction-first paths do not take booking/staff locks; concurrent native vs custom paths respect lock/outbox (real PostgreSQL); provider code never safe without business context; no `payment_razorpay` installed.

**Risks:** Native hooks are numerous/version-specific (Odoo 20 source reviewed in Group D report but full coverage must be re-verified); missing one hook allows manual confirmation/capture/portal leak; native transaction-first locking can deadlock if hooks touch booking/staff; stock portal exposure may bypass API ownership; provider capture configuration mismatch (partial capture enabled on account) undermines D7; over-restricting admin flows could impact reconciliation.

**Acceptance criteria:** Complete inventory of native payment paths with tests proving fail-closed/guarded behavior for appointment transactions; no stock `payment_razorpay` usage; appointment transactions isolated by business/account/environment; `done` never marks booking paid; only full auto-capture path supported; portal/checkout exposure blocked or proven appointment-safe; all native hooks preserve lock order/outbox; existing core regression still passes.

**Real Razorpay sandbox access required?** **No** for local code/guard/unit/portal/concurrency tests with mocked provider; **Yes** for verifying real provider account capture mode (auto full capture), native provider flow compatibility, and actual sandbox payment lifecycle behavior.

**Recommended milestones:**
- **R-D4.1:** Implement `appointment_razorpay` provider mapping + transaction/intent/binding linkage + ACLs and business-aware isolation; prove provider lookup not business-unsafe.
- **R-D4.2:** Guard/disable all native mutation/capture/refund/void/validation/cron/portal paths and add exhaustive guard tests.
- **R-D4.3:** Verify controlled online truth transition/lock order/outbox integration and sandbox capture configuration.

---

## R-D5 — Payment API Endpoints: Initiate, Status Read, Verify, Checkout Integration

**Objective:** Implement the frozen payment API contract under `/api/v1/payments/*` with strict validation, idempotency, ownership, durable-intent semantics, server verification, and safe mobile recovery behavior.

**Dependencies:** R-D2, R-D3, R-D4; frozen/approved contract per Gate 2 record (repository doc reconciliation tracked in R-D1); Gate 4 implementation authorization; sandbox access for provider behavior.

**Expected files/models/controllers (planned, not created):**

- New `.../controllers/payment_controller.py`:
  - `POST /api/v1/payments/initiate`
  - `GET /api/v1/payments/{payment_reference}`
  - `POST /api/v1/payments/verify`
- New `.../services/payment_service.py` — orchestration: server-side resolution (authenticated customer → owned booking → payment option/payable/currency → business/account/environment), durable intent creation/continuation, provider order creation adapter call, signature verification, provider re-query, exact binding/amount/currency validation, authoritative outcome (success/failure) handling, HTTP 201/202/200/409/422 mapping, rate limiting/audit.
- New `.../services/payment_provider_adapter.py` (or client service) — official Razorpay SDK/API integration in test mode only, credential isolation, timeout/ambiguous outcome handling, order lookup; no live key leakage.
- New/inherited `.../models/appointment_payment_operation.py` / operation idempotency layer (if not fully in R-D3) — API idempotency keys scoped per authenticated customer/operation (`payment_initiate`, `payment_verify`), canonical request fingerprints, one owner, safe replay/conflict/in-progress; separate from intent/outbox and webhook-event dedup.
- Modify/check `odoo/knk_appointment_booking/controllers/booking_controller.py` (and payment-module inherit) — Booking DTO must return real `payment_reference` and `reconciliation_required` (currently hard-coded `None`/`False`), preserve all existing DTO fields/order/decimal strings; wire payment fields without breaking core tests.
- Modify/check `odoo/knk_appointment_booking/services/booking_service.py` / `controllers/business_controller.py` / `service_controller.py` — ensure booking creation with `online` yields `pending_payment` hold as already implemented; availability/options resolve through payment-module readiness override; no client amount/status trust; keep zero-payable null option; no auto-confirm on expiry; cancellation/reschedule policies preserved.
- New `.../security/ir.access.csv`/rules for payment operation/idempotency models; possibly `.../data/ir_cron.xml` for cleanup/rate-limit helpers if not existing.
- New tests `.../tests/test_payment_api_initiate.py`, `test_payment_api_status.py`, `test_payment_api_verify.py`, `test_payment_api_idempotency.py`, `test_payment_api_ownership_security.py`, `test_payment_api_outcomes.py`, `test_payment_api_checkout_contract.py`.

**Odoo native APIs reused:** Existing core API envelope/parsing/token helpers in `controllers/api_base.py` (`require_access_token`, `success_response`, `error_response`, `parse_json_body`, `APIError`, `paginate_params`, `reject_unsupported_params`); `payment.transaction` records created/validated through guarded R-D4 flow; Odoo ORM/savepoint/transaction retry; `appointment.notification`/delivery service for `payment_successful`/`payment_failed` notifications through outbox; rate-limit model/pattern used by OTP/auth; official Razorpay API/SDK (not native `payment_razorpay`).

**Custom functionality:**

- **Strict contract:** exact request bodies; unknown fields rejected `422 VALIDATION_ERROR`; decimal-string amounts with 2 fraction digits; ISO 4217 currency; no customer/business/service/amount/currency/account/environment/status/provider fields accepted from client; `payment_reference` stable per intent; `provider_order_id` opaque checkout handle only returned to owner; `provider_key_id` public only; never secrets.
- **Ownership/status:** unknown or non-owned booking/payment → `404` (existence hiding); booking not online/not payable/not `pending_payment`/already paid/etc. → `422`; hold expired new initiation → `409 PAYMENT_HOLD_EXPIRED`; Option unavailable → `422 PAYMENT_OPTION_NOT_AVAILABLE/PAYMENT_REQUIRED` per policy; unresolved/existing active intent → `409 PAYMENT_IN_PROGRESS`/`RECONCILIATION_REQUIRED` for ineligible new attempts; disabling Online Payment after intent exists does not break replay/status/reconciliation.
- **Initiate semantics:** durable intent persisted/committed before provider call; `201` only new durable intent + bound provider order; `202` durable non-terminal states incl. `outcome_unknown`/`provider_request_in_progress`; `200` replay/current terminal state; `409 IDEMPOTENCY_IN_PROGRESS` only when existing state cannot safely be returned; same key same canonical body → replay/no second order; changed body → `409 IDEMPOTENCY_CONFLICT`; new key while unresolved/active blocked; new intent only after authoritative `known_failed_no_order` and active hold/eligibility.
- **Status read:** side-effect-free `GET /payments/{payment_reference}` always `200` for owner with current DTO (including `outcome_unknown`/reconciliation); no provider call required.
- **Verify semantics:** strict four-field body (`payment_reference`, `provider_order_id`, `provider_payment_id`, `signature`); signature verified server-side with business/account/environment secret (constant-time, no fallback); re-query provider with business credentials; compare exact immutable binding (business/account/environment/order/payment ID/intent/transaction/amount/currency); underpayment/mismatch → `409 PAYMENT_BINDING_CONFLICT`; invalid/unverifiable/incomplete evidence → `422 PAYMENT_NOT_VERIFIABLE`; authoritative failure → `200` Payment DTO `payment_status: failed` (no booking confirm/refund); active-hold success → controlled transition; expired-hold/cancelled late success → record truth + `reconciliation_required`, never auto-confirm/reopen/rebind; same-key replay safe; different key same binding returns current state as per contract; rate limits/`429 Retry-After` on initiate/verify.

**Required tests:** Contract tests for every endpoint/field/status/error code/envelope/response DTO/no secret exposure; auth missing/invalid/IDOR/cross-customer/cross-business 404; unknown-field rejection; server-computed amount/currency/account cannot be overridden; initiate 201/202/200/409 semantics and idempotency replay/conflict/in-progress/concurrency; status read idempotent/no side effects; verify success/failure/unverifiable/binding conflict/underpayment/amount-currency mismatch/replay; hold expiry/cancelled/late success/reconciliation; notification emission through outbox; rate-limiter/429; mobile contract attributes (hold fields, options ordering, eligibility, error semantics); mocked provider tests for timeouts/lost responses; sandbox tests for real provider order creation/signature/requery/receipt/idempotency/lookup behavior.

**Risks:** Ambiguous provider outcomes causing duplicate orders; signature/verification canonicalization mistakes; trust in client success/amount; IDOR or reference leakage; status read accidentally mutating state; idempotency collision across customers/operations; provider SDK timeout behavior/negative-result semantics unknown; webhook/API races on same intent; returning provider secrets/internal IDs.

**Acceptance criteria:** All contract routes/DTOs/errors implemented exactly and covered by tests; ownership/auth/no-secret invariants pass; durable intent/idempotency/one-owner/outcome-unknown semantics pass concurrency tests; server-side verification is sole path to online payment truth; no duplicate provider order; mobile-recovery status endpoint safe; sandbox end-to-end online payment (test mode) succeeds/fails correctly with evidence; full regression passes on isolated cluster.

**Real Razorpay sandbox access required?** **Yes** for acceptance: order creation API, checkout signature semantics, provider re-query/verification, timeout/lost-response/lookup/negative-result/receipt behavior. Local mocked-adapter tests can proceed without it, but cannot close provider conditions.

**Recommended milestones:**
- **R-D5.1:** Implement strict API schema/DTO/status/error mapping + ownership/idempotency storage/tests with mocked provider adapter.
- **R-D5.2:** Integrate official provider SDK/API adapter, verify signature/requery/binding/outcome handling, rate limiting, notifications, and sandbox test-mode end-to-end flows (separate authorization).

---

## R-D6 — Webhook Receiver, Durable Quarantine/Dedup, Reconciliation, Notifications, and Full Security/Sandbox Verification

**Objective:** Complete provider-to-platform event ingestion and exception handling with durable acknowledgement/quarantine, strict business isolation, manual reconciliation controls/audit, notifications, and all Group F security/concurrency/sandbox evidence.

**Dependencies:** R-D4, R-D5; R-D1 sandbox policy; Gate 4; Gate 3 evidence acceptance for provider conditions.

**Expected files/models/controllers (planned, not created):**

- New `.../controllers/payment_webhook_controller.py` — provider-facing route `POST /payments/webhook/appointment_razorpay/{route_token}` outside `/api/v1/`, no customer token, CSRF-disabled, raw-body access; never trusts route token alone; constant-time signature verification against resolved business/account/environment accepted secret(s), no fallback; `400` invalid signature/unknown route/account with bounded telemetry only/no raw-body storage; `200` only after durable acceptance; `503` on storage unavailable/capacity exhaustion.
- New `.../models/appointment_webhook_event.py` / `.../models/appointment_webhook_quarantine.py` (or combined receipt/quarantine model) — durable event receipt/dedup key, status/lease owner/expiry, signed-unbound quarantine, permanent conflict records, bounded payload/metadata retention; separate from notification outbox and onboarding intent/binding models.
- New `.../services/payment_webhook_service.py` — raw-body signature verification, duplicate/already-processed/no-op, active-processing no-op, durable signed-unbound quarantine, conflict recording, lease-based bounded worker processing, crash recovery/retry worker, retention/admission limits, provider/business/transaction binding verification, event→outcome processing respecting lock order/outbox.
- New `.../models/appointment_payment_reconciliation.py` / `.../models/appointment_payment_audit.py` (or append-only evidence model) + `.../services/payment_reconciliation_service.py` — manual reconciliation cases/permissions (`Business Owner/Manager` own business only; `Staff` no authority; `System Administrator` cross-business/exception), append-only evidence fields (resolver identity/role, timestamp, disposition, rationale, verified provider/order/payment IDs, amount/currency, business/account/environment, evidence/hash reference; never secrets), no rebinding/overwrite/fabrication, booking remains cancelled/not auto-confirmed, no auto-refund.
- New `.../wizard/payment_reconciliation_wizard.py` (internal-only Odoo wizard/action; no public/customer endpoint) and `.../views/appointment_payment_reconciliation_views.xml`/menus/ACL entries in `.../security/ir.access.csv`/record rules.
- New/inherited `.../models/appointment_booking.py` — `reconciliation_required` computation/persistence, late-success/cancelled preservation links, controlled reconciliation transitions; notification hooks (`payment_successful`/`payment_failed` where approved, no refund notifications beyond removed MVP) through existing `appointment.notification`/delivery outbox.
- New `.../data/ir_cron.xml` entries — bounded webhook/outbox retry worker, quarantine admission/retention cleanup (30-day raw verified quarantine payload, 1-year audit/evidence metadata, 7-day invalid-signature telemetry with no raw body), outbox/worker recovery; `.../__manifest__.py` data list updated accordingly.
- New tests `.../tests/test_payment_webhook_security.py`, `test_payment_webhook_quarantine_limits.py`, `test_payment_webhook_replay_leases.py`, `test_payment_reconciliation.py`, `test_payment_reconciliation_permissions.py`, `test_payment_late_cancelled_success.py`, `test_payment_notifications.py`, plus full security/concurrency/regression suites (Group F).

**Odoo native APIs reused:** Odoo HTTP routing (`http.route`, `auth='public'`, `csrf=False`, raw request body extraction), Odoo cron/ORM/transaction retry/savepoints, `payment.transaction` records through guarded R-D4 integration, existing notification models/delivery outbox/cron pattern for customer notifications, existing mail chatter as supplementary audit if appropriate (append-only evidence must remain authoritative), rate-limit/admission counters via existing pattern if suitable, existing auth/ACL groups (`group_appointment_manager`, `base.group_system`, `share`/customer denial).

**Custom functionality:** Per-business opaque route token → single business/account/environment/secret set; raw-body signature verification constant time/no fallback; durable receipt before HTTP 200; dedup/replay/active-processing/outcome semantics; signed-unbound quarantine; permanent conflict record; **initial configurable limits**: max body 64 KiB; per-business 500 records or 5 MiB; global 5,000 records or 50 MiB; signed quarantine admission 30/minute/business with burst 60; global signed admission 300/minute; raw verified quarantine payload 30 days; audit/evidence metadata 1 year; invalid-signature telemetry 7 days with no raw body; when limits hit never discard/false-ack — return `503` if durable acceptance impossible; lease claim/expiry retry worker crashes; webhook processing respects `staff → booking → payment transaction` order via outbox; late success after hold expiry/cancelled → record payment truth/evidence against original booking + manual reconciliation, never auto-confirm/reopen/reclaim slot/rebind/refund; disabling Online Payment doesn't break existing reconciliation; customer notifications via outbox.

**Required tests (Group F/security/sandbox):**

- Webhook signature/header/canonicalization/event-schema tests with **real sandbox provider events** (provider behavior currently UNVERIFIED); invalid signature/unknown route/account/environment → 400, no raw body storage, bounded telemetry; no other business/account/environment secret accepted/fallback.
- Durable acceptance: crash/storage failure before commit → 503; 200 only after commit; duplicate already-processed → 200 no-op; active processing → 200 no-op; signed-unbound quarantine before 200; malformed signed event handling; permanent conflict recorded/200 after commit; retention cleanup boundaries.
- Limits: 64 KiB/body, per-business 500/5 MiB, global 5000/50 MiB, admission 30/min burst 60 per business, global 300/min, 503 at limits without silent discard; out-of-order/delayed/replayed events; lease expiry/crash recovery/retry/backoff; secret rotation overlap/retired/emergency revocation; duplicate/out-of-order with rotation.
- Amount/currency/underpayment/mismatch/unknown provider payment ID/cross-business payment ID → fail closed/binding conflict; `UNIQUE(provider_code, provider_payment_id)` conflicts never rebind; multiple provider payment IDs for same intent flagged reconciliation.
- Late verified success after hold expiry (active/available slot) → `reconciliation_required`, no auto-confirm; cancelled booking late success stays cancelled with preserved evidence; no auto-refund; reconciliation permissions (owner/manager own business only, staff denied, sysadmin cross-business), row locking/idempotency, append-only audit evidence/no secrets/no evidence overwrite/no rebind.
- API idempotency vs operation idempotency vs webhook-event dedup separation; concurrency races between verify/webhook/initiate/cancel/expiry/native hooks; durable outbox crash recovery; lock order/real PostgreSQL tests (`staff → booking → payment transaction`), native transaction-first no booking/staff locks.
- Payment notifications outbox/delivery and failure rollback; disabling online payment doesn't break existing transaction reconciliation; migration/legacy test strategy per PRD §9.9 (no drops/backfill invented); full module + web regression on isolated approved cluster with zero provider live calls outside approved test-mode sandbox; static/security checklist and no-secret/log/PII review.

**Risks:** Provider webhook header/signature/event-ID/retry/rotation semantics still unverified; signature canonicalization mismatch causing dropped/forged events; quarantine storage exhaustion or false acknowledgements; duplicate/out-of-order event races; lock-order deadlock with native paths/outbox; reconciliation permission or audit gaps; accidental auto-confirm/refund/rebind on late success; secret exposure in logs/payloads; retention/cron unbounded growth; provider sandbox behavior differing from production mode (must stay test mode).

**Acceptance criteria:** All D1–D20/Group F verification conditions closed with evidence; webhook contract (D11–D14) proven incl. 400/200/503, durable queue/lease recovery, limits/retention, signature/rotation/isolation; reconciliation permissions/evidence/immutability proven; late/cancelled flows preserve truth, never auto-confirm/refund/rebind; notifications delivered via outbox; lock order/concurrency/crash recovery proven; native path guards proven; API/payment flows verified end-to-end in provider test mode with separate authorization; full regression green on isolated cluster; Gate 3 evidence package ready for acceptance (does not itself grant Gate 4 or alter gates).

**Real Razorpay sandbox access required?** **Yes, required** for real webhook header/signature canonicalization/event schema/retry/rotation/duplicate behavior, sandbox end-to-end payment success/failure/refund-absence/late-event flows, and provider account capture configuration confirmation. Local fixtures/mocks are necessary but not sufficient.

**Recommended milestones:**
- **R-D6.1:** Webhook receiver + durable receipt/quarantine/dedup/limits/lease worker + signature/isolation tests (local fixtures).
- **R-D6.2:** Controlled late/cancelled payment handling + reconciliation models/permissions/audit/wizard UI + notifications/outbox integration + security tests.
- **R-D6.3:** Sandbox provider evidence (webhook real headers/signature/retry/rotation/duplicate, capture config, end-to-end flows), full concurrency/security/full regression verification on isolated environment, and Gate 3 evidence package.

---

# PART C — Odoo 20 Native Payment Compatibility Conclusions

Source basis: read-only inspection reported in `AUDIT_REPORT_WP2_E5_GROUP_D_TECHNICAL_VERIFICATION.md` of `/Users/kanak/workspace/odoo/community/20.0/addons/payment` and `payment_razorpay`; both addons are uninstalled in `abook20_e2_base`.

## C1. Verified Native Engine Facts and Implications

| Native Odoo 20 area | Verified finding | Required appointment-payment conclusion |
|---|---|---|
| Provider resolution | `payment.provider` has `code`, `is_live`, `is_published`, `active`, payment methods, `support_manual_capture` (`full_only`/`partial`), `capture_manually`, `company_id` → `res.company`. `_get_provider_domain` returns only `[('code','=',provider_code)]`; `_find_available_providers` filters company/publication/currency/method/amount but not appointment business or merchant account. | Provider-code-only lookup is **not** business/account/environment safe. A custom `appointment_razorpay` provider plus appointment account/business guards is mandatory; never reuse stock `payment_razorpay` or its provider/checkout/webhook routes. |
| Native ACLs | Native payment model ACLs are `base.group_system` + company-scoped rules (`payment.security/ir.access.csv`); `payment.capture.wizard` is `base.group_user` with creator rule. | Must add appointment business/manager/system-admin isolation and prevent default company/system-only or unrelated-user access to appointment payment records/provider credentials. |
| Transaction model | `payment.transaction` fields include provider/company, method, `reference` (unique), non-unique `provider_reference`, amount/currency, state (`draft`, `pending`, `authorized`, `done`, `cancel`, `error`), `is_live`, operation, source/child transactions, `is_post_processed`; direct `write()` requires `payment_safe_write` context; state setters enforce source states. | Reuse the transaction model only as a guarded lifecycle store linked to immutable appointment intent/binding; `done` alone is never proof of appointment payment truth or booking confirmation. |
| Manual/alternate lifecycle actions | Native `action_confirm` sets `done` via `_set_done` and triggers post-process; `action_capture` may open capture wizard when partial supported or call `_capture` creating child transaction; `action_refund`/`_refund`; `action_void`; `_record(payment_data)` persists `payment.data` and triggers processing cron. | All these paths must be disabled/guarded for appointment transactions. MVP allows **full automatic capture only**; partial/manual capture, manual confirm, refund/void exposure, and unrelated provider mutation must fail closed. Provider account configuration must independently verify auto/full capture. |
| `payment.data` and crons | `payment.data._cron_process` locks transactions/data, processes payloads, deletes successful rows, leaves errors; `_post_process_with_lock` locks transactions and calls `_post_process()`; native `_post_process` only sets `is_post_processed = True`; post-processing cron runs as root. | `payment.data` is an internal pending-payload queue, **not** a durable business-aware webhook receipt/quarantine. Do not use it to satisfy D11–D13. Native transaction-first lock acquisition must not acquire booking/staff locks via appointment hooks; use durable outbox handoff. |
| Portal/checkout exposure | Native routes include `/payment/pay`, `/payment/transaction`, `/payment/confirmation`, `/payment/status`, `/payment/process`, `/my/payment_method`, token archive. `_create_transaction` checks access token/partner ownership/provider active/published/flow/method but not appointment business/account; `/payment/process` invokes `_run_processing`. | Appointment transactions must be blocked from stock portal/checkout/status exposure or placed behind appointment-controlled routes; no cross-business/account exposure of transaction/provider data. Stock routes are not customer-API safe for appointment payments as-is. |
| Stock `payment_razorpay` | Provider code `razorpay`; plain `Char` credential fields (`razorpay_key_id`, `razorpay_key_secret`, `razorpay_webhook_secret`, OAuth); fixed global webhook route `/payment/razorpay/webhook` and return route `/payment/razorpay/return`; looks up transactions by provider code + reference; logs received webhook payload; no per-business opaque route token/quarantine/lease/body limits/durable receipt. | Must **never** be installed, listed as a dependency, or reused. Current baseline satisfies the prohibition (uninstalled and not in manifest), but no replacement integration exists yet. Introducing `payment_razorpay` at any later point would violate approved architecture. |

## C2. Compatibility Conclusion

- **Usable only as a re-used engine with appointment-specific guards:** Odoo 20 native `payment.transaction`/provider framework can support the online transaction lifecycle **only** after implementing the separate custom module (`knk_appointment_booking_payment`, provider code `appointment_razorpay`) with business/account/environment isolation, immutable intent/binding, ACL/record-rule hardening, lock-order/outbox integration, capture-path restrictions, portal blocking, and exhaustive guard tests.
- **Current state:** zero appointment-specific native payment hooks/guards exist. Native manual confirm/capture/partial capture/refund/void/validation/cron/portal/state paths remain open to any user/system process with native payment access and are not connected to appointment bookings at all. This is why D7, D19, and much of D18 are not implemented/partial, and why Gate 3 cannot pass.
- **`done` is not payment truth:** Even after integration, booking `payment_status=paid`/appropriate status handling must be applied only by the dedicated business-aware transition after exact provider verification and immutable binding checks; native `payment.transaction.state = 'done'` alone must never mark an appointment booking paid or confirm it.
- **Capture and provider configuration:** Native code supports manual and partial capture, so disabling/guarding those paths in code is necessary but insufficient; the business's Razorpay account capture configuration must also be verified in sandbox (full automatic capture) before Gate 3 can pass.

---

# PART D — Required Sandbox / Security Verification Matrix

The following tests are required before Gate 3 technical verification can pass. Items marked **[SANDBOX]** require real Razorpay **test-mode** sandbox access under separate written authorization and credentials policy; all others must run locally/isolated with mocks/fixtures and **no live provider calls**.

| # | Verification area | Required test cases | Sandbox needed? |
|---|---|---|---|
| D-1 | Credentials/secrets/isolation | Encryption round-trip/tamper/wrong-key/key-length; no secret in `ir.config_parameter`/logs/DTOs/views; per-business/account/environment IDOR; rotation overlap/activate/retire/emergency revoke; no cross-business/account/env fallback; ACLs/record rules; stock `payment_razorpay` absent. | Local; **[SANDBOX]** to confirm real test-mode credential/account capture config. |
| D-2 | Provider/account setup | Custom `appointment_razorpay` code resolves only with business mapping; provider-code-only lookup blocked for appointment flows; online availability enabled only with verified config + Test Mode; capture mode full auto only; disabled online payment does not invalidate existing intents/reconciliation. | Local; **[SANDBOX]** account capture configuration. |
| D-3 | Durable intent/reference lifecycle | Six explicit states; transitions fail closed; one active intent/booking; stable unique `payment_reference`; dispatch marker/commit before provider call; ambiguous timeout/crash → `outcome_unknown`; no auto second order; safe same-key replay; new intent only after authoritative `known_failed_no_order`; no reference overwrite/rebind across cancellation/late success/reconciliation. | Local; **[SANDBOX]** timeout/lost-response and real provider lookup/negative-result behavior. |
| D-4 | Immutable payment binding | `UNIQUE(provider_code, provider_payment_id)` across local DB; full binding validation (business/account/env/order/intent/transaction/amount/currency); conflicts never rebind; known-failed-no-order + new intent preserves prior binding; provider payment ID global uniqueness scope. | Local; **[SANDBOX]** provider payment-ID uniqueness scope. |
| D-5 | API initiate/status/verify | Exact routes/bodies/allow-lists; unknown field 422; ownership 404/IDOR; server-computed amount/currency/account/env; 201/202/200/409/422 semantics; idempotency replay/conflict/in-progress/concurrent one-owner; status GET side-effect-free/including `outcome_unknown`; verify signature/requery/binding/underpayment/mismatch; authoritative failure; rate limit/429; no secrets/provider internals in DTO; notifications via outbox. | Local mocked adapter; **[SANDBOX]** order creation, checkout signature, requery, negative-result/lost-response/receipt idempotency. |
| D-6 | Native Odoo path guards | Confirm/capture/partial capture wizard/manual capture/capture_manually/refund/void/validation/state setters/`payment.data` cron/post-process cron/post-processing/portal/status/token archive routes all fail closed/guarded for appointment transactions; `done` never marks paid; business/account/environment isolation; provider lookup/ACL checks; concurrent native vs custom paths; transaction-first paths never acquire booking/staff locks. | Local; **[SANDBOX]** real provider capture-flow compatibility. |
| D-7 | Webhook receiver | Exact endpoint outside `/api/v1/`; opaque per-business route token maps only correct business/account/env/secrets; raw-body signature constant-time; no secret fallback; invalid signature/unknown route/account → 400 with bounded telemetry/no raw-body storage; durable acceptance before 200; duplicate/in-flight no-op; signed-unbound quarantine; conflict recorded; storage failure/limits → 503; lease worker crash recovery; replay/out-of-order/delayed; secret rotation overlap/retired/revoked. | Local fixtures/worker tests; **[SANDBOX]** callback headers/signature canonicalization/event schema/retry/rotation/duplicate/503 behavior. |
| D-8 | Quarantine limits/retention | Body max 64 KiB; per-business 500 records/5 MiB; global 5,000/50 MiB; signed admission 30/min/business burst 60; global 300/min; payload retention 30 days; audit/evidence 1 year; invalid telemetry 7 days no raw body; bounded storage; never silently discard/false-ack; cleanup cron works; configurable limits. | Local. |
| D-9 | Reconciliation/late/cancelled outcomes | Late verified success after hold expiry (even slot available) → `reconciliation_required`, never auto-confirm; cancelled booking late success stays cancelled, truth/evidence preserved against original booking; no auto-refund/reopen/slot reclaim/rebind; repeated events/verify safe; permissions Owner/Manager own business, Staff denied, System Admin cross-business/exception; append-only audit fields; no evidence overwrite/fabrication; wizard internal-only/no mobile endpoint. | Local; **[SANDBOX]** end-to-end late/out-of-order webhook scenarios. |
| D-10 | Locking/outbox/concurrency/crash | Real PostgreSQL tests for `staff → booking → payment transaction`, deterministic ordering/deadlock safety, transaction-first no booking/staff lock acquisition, concurrent verify/webhook/initiate/cancel/expiry, outbox dispatch/claim/lease/worker crash/retry, idempotency layer separation, cross-business isolation, rollback safety. | Local; **[SANDBOX]** provider timeout/concurrency behavior where applicable. |
| D-11 | Notifications/device/auth regression | `payment_successful`/`payment_failed` notifications through existing outbox; delivery failure doesn't corrupt payment/booking; existing booking/auth/OTP/session/device/notification/public-read regression green; no secrets/PII in logs; rate limit. | Local. |
| D-12 | Migration/legacy/full regression | Legacy service advance fields and legacy `partially_paid`/`refunded` statuses preserved/readable; no invented backfill/mapping; no column deletion; full module + web JS suite on approved isolated environment; static checks/security checklist; Gate 3 evidence package. | Local isolated; sandbox only for provider-guarantee items. |

**Provider-level UNVERIFIED checklist that only sandbox evidence can close:**

1. Razorpay receipt idempotency guarantees.
2. Order lookup completeness, pagination, consistency, and negative-result semantics.
3. Timeout/lost-response recovery semantics and behavior.
4. Real webhook header names, signature canonicalization, event-ID schema/uniqueness, retries, ordering/duplicates, secret-rotation overlap, 503 handling.
5. Razorpay payment-ID global uniqueness scope.
6. Business account capture configuration (full automatic capture only; partial/manual disabled).
7. Any provider-supported guarantee claimed by the implementation.

---

# PART E — Mobile Readiness Requirements (No Mobile Development Started)

**Current state:** `mobile/` contains only `.gitkeep`; top-level `appointment-booking/` is empty. No Flutter/Dart/Xcode/Swift files exist. Mobile development is **out of scope for all payment groups** and is **not started or authorized** by this report. Do not begin mobile-specific implementation without notifying the Product Owner first (Product Owner decision document §6.3/§7 step 6; Development Plan §16).

## E1. Backend/API Prerequisites Before Mobile Work

Mobile (Stage 8) depends on Stage 7 backend go-ahead and an API stable/frozen contract. Required prerequisites:

1. **Gate/contract record settled:** Gate 2 recorded approved per engagement record (not re-requested); repository doc discrepancy (`PENDING` lines, `/bookings/upcoming` vs `status_group=upcoming`) reconciled through authorized documentation process so the API contract/mobile team has one consistent contract. Gate 3 evidence must pass and Stage 7 backend security/go-ahead completed before mobile Stage 8.
2. **Payment backend complete before payment UI:** `/api/v1/payments/initiate`, `GET /api/v1/payments/{payment_reference}`, `POST /api/v1/payments/verify` implemented and sandbox-verified per API_SPEC §7.0–§7.9; Booking DTO carries real `payment_reference`/`reconciliation_required` (currently hard-coded null/False); payment status/booking status independence and `hold_active`/`hold_expires_at` exact semantics proven; errors (`PAYMENT_REQUIRED`, `PAYMENT_OPTION_NOT_AVAILABLE`, `PAYMENT_HOLD_EXPIRED`, `PAYMENT_IN_PROGRESS`, `RECONCILIATION_REQUIRED`, `PAYMENT_BINDING_CONFLICT`, `PAYMENT_NOT_VERIFIABLE`, `IDEMPOTENCY_CONFLICT`, `IDEMPOTENCY_IN_PROGRESS`, `VALIDATION_ERROR`, 401/404/409/422/429/202) stable; booking cancellation (incl. `pending_payment` active/expired, mandatory reason, idempotent) and reschedule prohibition for `pending_payment` confirmed; `payment_options` ordered `online`, `pay_at_business` with server availability; no client-trusted success/amount/status.
3. **Mobile client behavior contract available:** API_SPEC §7.9 requirements: render options order/availability; zero-payable `payment_option: null`; online `pending_payment` with server-based hold countdown; generate one opaque `Idempotency-Key` per payment attempt and reuse only identical retries; use `provider_order_id`/`provider_key_id`/amount/currency from server for Razorpay checkout SDK; `201`/`200` vs `202` neutral pending; never treat SDK return/callback/app reopen as paid; call verify only with real checkout result fields; on network loss retry same key or poll `GET /payments/{reference}`; never auto-create second booking/order; handle `outcome_unknown` neutrally; refresh booking/payment on foreground/push/pull; late cancelled-booking payment message neutral/no refund promise; never compute price/tax/amount/eligibility locally; never embed secrets/keys.
4. **Notifications/device/auth APIs:** device registration/update/deregister and notification list/detail/read/read-all endpoints stable with encryption-key env contract (`KNK_ABOOK_DEVICE_TOKEN_SECRET`); APNs mock transport exists but real APNs credentials/sandbox delivery requires physical iPhone later; OTP/session/token/keyring APIs and contract stable; SMS/OTP provider/sender identity decision must be resolved for live OTP (production OTP disabled until approved) before release/E2E; password login remains disabled unless approved.
5. **Stable public API contract reviewed for Flutter:** base `/api/v1/`, envelopes `{data, meta}`/`{error, meta}`, request IDs, decimal string amounts/ISO currency, timezone fields, pagination (20/100), `status_group` filter (`upcoming`/`past`) not nonexistent `/bookings/upcoming`, ownership 404 behavior, rate-limit `429 Retry-After`, error codes.
6. **Decisions for Stage 8:** Flutter state management (Riverpod vs Bloc) is still undecided in Development Plan §12 (Stage 8); resolve via approved decision before implementation. Public opaque IDs vs integer IDs remains pre-launch item, not blocking if contract stable.

## E2. When Xcode and Physical iPhone Become Necessary

- **Not now and not for Group D/E/F payment backend work.** No Flutter/Xcode/iPhone work should be started during payment implementation/verification.
- **Xcode installation/preparation:** becomes necessary **immediately before/at the start of Development Plan Stage 8 (Flutter iOS application)** — after Stage 7 backend go-ahead/API stable and explicit authorization to start mobile. Xcode is needed to build/run iOS Simulator and Flutter iOS targets; do not install/prepare it as part of this task. Development Plan §16 notes Xcode will be installed before the iOS stage.
- **Physical iPhone:** becomes necessary for **real-device testing in Stages 8–9** — real APNs device-token registration via `POST /devices`, sandbox APNs push delivery, Xcode-run UI/integration/E2E journeys against `abook20_test`/approved API. It is not required for backend implementation, payment Group D/E/F, or mocked notification tests. Real-device payment sandbox verification for the app belongs to Stage 9 E2E / mobile rollout validation, not Group D.
- **Android:** deferred to Rollout 2/future after Rollout 1; not part of current mobile scope.

---

# PART F — Gate Status and Sequencing

| Gate | Status (authoritative for this report) | Evidence / note |
|---|---|---|
| **Gate 1 — Product Owner decision approval** | **APPROVED** (D1–D20) | `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md`; PRD/API/Development Plan reconciled. Does not approve contract wording, technical evidence, or implementation. |
| **Gate 2 — API/contract approval** | **APPROVED** per explicit Product Owner approval recorded earlier in the engagement record | Repository docs still display `PENDING` in `docs/API_SPECIFICATION.md`, `docs/PRD.md`, `docs/DEVELOPMENT_PLAN.md`, and the decision document header/table; those status lines are stale relative to the explicit earlier PO approval in the engagement record. This report does **not** re-request Gate 2 approval; authorized documentation reconciliation is tracked as future doc work only. |
| **Gate 3 — Technical verification with evidence** | **NOT PASSED** | G-1e-9 isolated regression (`PASS — ISOLATED REGRESSION VERIFIED`, 123/123, 795/795, 16/16) verifies the existing booking/auth/notification foundation only. Group D conditions remain unresolved: payment integration absent, native payment paths unguarded, required payment tests/provider evidence absent, provider semantics UNVERIFIED. |
| **Gate 4 — Explicit implementation authorization** | **NOT GRANTED** | No authorization for source changes, migrations, packages, provider calls, credentials, runtime tests, integrations, or Git commits/pushes. Payment Group D/E/F implementation awaits separate authorization. |

**Group D historical/current status:** **EXECUTED READ-ONLY — READY WITH CONDITIONS — NOT PASSED.** It was executed (not “never executed”) and did not pass. Four gates remain independent; no gate implies another.

**Sequencing for next work (minimal, authorized only):**
1. Accept/review Gate 3 evidence status; keep Gate 4 not granted unless separately authorized.
2. Authorized documentation reconciliation for stale Gate 2 `PENDING` lines and `/bookings/upcoming` vs `status_group=upcoming` discrepancy (do not re-request Gate 2 approval).
3. When separately authorized, execute roadmap R-D1→R-D6 with small milestones above, keeping implementation in the separate custom payment module; preserve core/legacy data; test-mode only.
4. Complete payment backend/API and sandbox evidence before mobile work; notify Product Owner before starting mobile; install Xcode at Stage 8; physical iPhone for Stages 8–9 real APNs/E2E; no Flutter/Xcode files now.

---

# PART G — Updated Overall Project Progress

**Basis:** Planning estimate derived from Development Plan Stages 1–10 (Rollout 1) and workstream evidence in this report; **not** a contractual KPI and not measured by test pass count alone. Mobile (0%) and provider payment integration (basically 0% implemented) heavily affect overall completion despite strong backend foundation.

| Workstream / scope | Weight (Rollout 1) | Current completion | Weighted contribution | Basis |
|---|---:|---:|---:|---|
| Backend core foundation: module/models, business/service/staff, availability/booking engine, auth/OTP/session/device/notification APIs, booking APIs, idempotency, DTOs, non-payment safety/regression | 55% | ~80% | ~44% | 795/795 isolated regression pass; Stages 2–5 foundation strong; remaining: Stage 7 full UI/reports/security sign-off, doc reconciliation, real OTP/SMS provider decision, real APNs pending mobile, payment integration excluded from this line. |
| Payment architecture/implementation (Group A–F; includes approved foundation + Mark as Paid + future provider integration) | 15% | ~25% | ~4% | Group A docs/contract freeze complete; Group B core payment snapshot/config/guards + Group C Pay at Business/Mark as Paid implemented and tested; Group D executed read-only NOT PASSED; Group E/F not started; Razorpay integration 0%. |
| Flutter iOS application (Stage 8) | 15% | 0% | 0% | `mobile/` only `.gitkeep`; no Flutter/Dart/Xcode files; not started; requires prior PO notification. |
| iOS–Odoo integration / real-device E2E (Stage 9) | 8% | 0% | 0% | No app/build/real-device/APNs E2E evidence. |
| Production readiness & iOS release (Stage 10) | 7% | 0% | 0% | Not started; environment/ops proposals only; real APNs/provider sandbox not verified. |
| **Overall Rollout 1** | **100%** | — | **~48% (±5 pp)** | Rounded planning estimate; if payment/mobile scopes are re-weighted differently the backend-only subscore is materially higher (~80–85%) while full product completion stays around half. |

**Progress interpretation notes:**
- The isolated regression pass raises confidence in the **existing backend/API foundation**, but does not advance **provider integration** (not implemented), **mobile app** (0%), **real-device push/E2E** (0%), or **production release** (0%).
- The previous audit report's suggestion that payment security capabilities (intents/webhooks/quarantine/native guards) were implemented is incorrect; using that claim would materially overstate payment progress.
- Once R-D2–R-D6 are authorized/implemented with sandbox evidence, payment stream completion can move substantially; mobile remains the largest untouched workstream.

---

# PART H — Verdict and Immediate Boundaries

## Final Verdict

- **G-1e completion verdict (three-option scale): `G-1e COMPLETE WITH KNOWN LIMITATIONS`.**
  - G-1e booking/API/notification foundation is implemented at source and regression-verified on the isolated PostgreSQL cluster port `5434`, DB `abook20_e2_base`: targeted **123/123**, full **795/795** (793 module + 2 web JS), concurrency **16/16**, 0 failures/errors/skips.
  - Known limitations: Razorpay integration not implemented (online payment fail-closed), payment APIs/webhooks/intents/bindings/quarantine/reconciliation/native guards absent, provider behavior UNVERIFIED, repository docs stale on Gate 2 `PENDING` and `/bookings/upcoming`, real OTP/SMS and real APNs unverified, mobile not started.
- **Group D verdict remains: `READY WITH CONDITIONS — NOT PASSED`** (executed read-only; blockers documented; R-D1–R-D6 roadmap provided).
- **Gates:** Gate 1 **APPROVED**; Gate 2 **APPROVED per earlier explicit PO approval in engagement record** (repository status text stale; not re-requesting); Gate 3 **NOT PASSED**; Gate 4 **NOT GRANTED**.
- **Razorpay integration status: NOT IMPLEMENTED**; it is **BLOCKED BY PROVIDER INTEGRATION** and requires separate implementation authorization (Gate 4), closure of Group D/Gate 3 conditions, and test-mode sandbox verification.
- **Mobile status:** not started; no Flutter/Xcode files created; backend/API prerequisites and Stage 8 Xcode / Stages 8–9 physical iPhone timing documented in Part E.

## Scope confirmation

- This task created **only** `WP2-E-5_G1E_COMPLETION_AND_GROUP_D_IMPLEMENTATION_ROADMAP.md`.
- No source, existing documentation, tests, manifests, ACLs, CRONs, dependencies, databases, cluster configuration, or Git history were modified.
- All pre-existing working-tree modifications/untracked reports were preserved; nothing staged, committed, pushed, reset, rebased, stashed, cleaned, or branch-switched.
- No tests, migrations, upgrades, provider calls, credentials, or mobile-scaffold files were executed/created.

