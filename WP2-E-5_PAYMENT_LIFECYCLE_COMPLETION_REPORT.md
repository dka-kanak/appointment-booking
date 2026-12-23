# WP2-E-5 Payment Lifecycle Completion Report (Master Assignment)

## 1. Executive verdict

**PASS WITH LIMITATIONS** — M3 lifecycle source implementation complete and
pure/mock-tested; DB-backed integration/HttpCase tests WRITTEN but NOT
EXECUTED (separate approval required, §17); E7-B NOT STARTED.

## 2. Starting state

`main` @ `d3513e31ec016a9971241809f0a9248491ea4f03` verified at start;
pre-existing modified/untracked entries preserved (see §19). No DB
connection, registry init, install/upgrade, cron execution, or provider
contact occurred during this assignment.

## 3. Authoritative documents inspected

PRD, API_SPECIFICATION (§§1.6, 5, 7.0–7.9), DEVELOPMENT_PLAN (§16),
PO Decision Document (D1–D20), Gate-4 package, payment DEPLOYMENT.md,
payment module source/tests, Odoo 20 source (tools/config.py,
tools/sql.py, orm/table_objects.py, modules/loading.py, tests/common.py,
addons/payment models, addons/portal+onboarding+web manifests).

## 4. Existing architecture found (M2 foundations reused)

Credential/verification/route/audit models with private lifecycle
services, encrypted-at-rest storage + versioned keyring, provider
provisioning + discovery guards, native transaction/method/token guards,
credential-submission controller, overlap-retirement cron, main-module
booking lifecycle with protected payment-status writes (token-guarded
transitions) and token-authenticated `/api/v1/` controllers. Gaps found:
no payment-intent or webhook-event models, no provider adapter,
`_verify_with_provider` always raised, no initiate/verify/webhook
endpoints, no online-payment truth transition, no DB lifecycle tests for
the payment module.

## 5. Implemented features

- Provider adapter (`services/provider_adapter.py`): deterministic
  `MockRazorpayAdapter`, transport-gated `HttpRazorpayAdapter`
  (fail-closed `ProviderUnavailable` with no transport; full-capture
  order creation), checkout/webhook HMAC-SHA256 signature helpers
  (constant-time). COMPLETE (mocked); real transport NOT EXECUTED.
- Pure lifecycle policies (`services/payment_lifecycle.py`): initiate
  decisions, verify classification (signature-first, binding conflicts,
  ambiguous), success disposition, webhook dedup/ack table. PASS.
- Credential verification (`models/credential.py`): `_decrypt_secrets`,
  `verify_with_adapter` (rejected→failed evidence; timeout/unavailable→
  no evidence, sanitized fail; success→evidence + verified_candidate via
  existing `apply_verification_evidence`), `_verify_with_provider`
  delegates with fail-closed default adapter. PASS (pure+source tests;
  DB execution pending §17).
- Readiness: payment module overrides `_is_razorpay_configured`
  (authoritative sudo credential/provider check) and pins
  `_is_razorpay_test_mode_verified` to False until E7-B — customer-facing
  online availability stays off.
- Durable intent + webhook-event models (`models/payment_intent.py`):
  one-active-intent partial unique index, immutable
  `UNIQUE(provider_code, provider_payment_id)`, stable payment_reference
  (sequence `PAY…`), idempotency key/fingerprint columns for initiate and
  verify, reconciliation flag, snapshot amount/currency/credential.
- Initiate service: ownership/eligibility/hold/readiness checks, lock
  order staff→booking→(intent)→transaction, persist-before-dispatch,
  outcome_unknown on timeout/unavailable, known_failed_no_order on
  authoritative rejection, replay/in-progress/conflict decisions.
- Verify service: ownership, signature-first classification, provider
  re-fetch, amount/currency/order binding, immutable payment binding,
  confirm only on timely success, late/cancelled → paid+reconciliation,
  authoritative failure → failed, ambiguous → outcome_unknown (202).
- Webhook (§7.5): raw-body ≤64 KiB, route digest→business/account/env,
  active+overlap secret attempts constant-time, durable accept before
  200, dedup by account-scoped event identity/body hash, quarantine for
  unknown, conflict recording + reconciliation flag, 503 on storage
  failure/capacity (500/business, 5000 global), 400 invalid/unknown with
  no raw retention. Signature header `X-Razorpay-Signature` per E7-A docs;
  exact provider runtime behavior remains E7-B-unverified.
- Booking truth transition (main module): `_write_online_payment_truth`
  + `_apply_verified_online_outcome` — token-guarded, row-locked,
  eligibility-rechecked; native `done` alone never marks paid.
- Trusted native creation helpers in guards (appointment-scoped
  transaction/method creation only from intent service); generic paths
  remain denied.
- Controllers: `POST /api/v1/payments/initiate`, `GET /api/v1/payments/{ref}`,
  `POST /api/v1/payments/verify` (strict allow-lists, Idempotency-Key
  required, frozen envelopes/codes), webhook controller (§7.5).
- Backend intent views, ACL rows (manager/system read + restriction
  ceiling; webhook events service-only), payment-reference sequence,
  manifest data registration. NOT INSTALLED (upgrade required, §17).

## 6–12. Lifecycle behavior summaries

Initiation: 201 bound / 202 non-terminal-or-unknown / 200 replay-or-
known-failed; 404 non-owned; 409 hold-expired/in-progress/conflict/
reconciliation; 422 ineligible/unavailable. Verification: 200 paid or
authoritative-failed; 202 unknown; 422 not-verifiable (signature-first);
409 binding-conflict. Webhook: 200 only after durable commit (duplicate
no-op, quarantine, conflict), 400 invalid/unknown/oversize, 503 storage.
Idempotency: three separate layers (API key+fingerprint on intent,
durable intent state machine, webhook dedup key) with immutable bindings
and stable references never rebound. Reconciliation: late/cancelled
success preserves paid truth + flag, booking status untouched, evidence
via intent failure codes + webhook event records; no auto-confirm/
reopen/reclaim/refund anywhere. Cron: only pre-existing overlap
retirement (bounded 100, sudo, no provider calls); webhook processing is
synchronous post-acceptance with lease fields reserved on the event model.

## 13. Security/access-control matrix (design; DB execution pending)

Public/portal/customer: no direct model ACL (service-mediated, ownership
checked); assigned manager: metadata read own business only, no generic
CRUD; system admin: read within companies, generic CRUD still model-
guarded; other-business/other-company: domain+restriction denial; sudo:
ACL bypassed but credential/verification/route/audit create/write/unlink
guards remain unconditional. Secret fields `groups="."`; no secrets in
DTOs, logs (fixed messages), argv, or `ir.config_parameter`.

## 14. Odoo 20 compatibility evidence

Source-verified against installed 20.0: unified `ir.access`
(`model_id/id` external-id CSV form, permission/restriction semantics),
`models.Constraint`/`UniqueIndex` (table_objects.py), `sql.add_constraint`
comment mechanism, token-auth API base helpers reused, lock helper
`_lock_booking_row` reused, mail.thread posting reused. All new Python
compiles; XML parses; manifest literal-parses.

## 15–16. Tests created / executed

Created: `pure_tests/test_payment_lifecycle.py` (11 tests: signatures,
mock adapter, fail-closed HTTP adapter + fake transport, decision
matrices); DB suites `tests/test_payment_lifecycle_integration.py`
(TransactionCase, 7 methods) and `tests/test_payment_http.py`
(HttpCase, 3 methods) — written to run via launcher test-tags.
Executed: pure payment suite **123/123 PASS** (112 baseline + 11 new;
2 outdated source-guard assertions updated to the new intended
behavior, 1 real defect caught and fixed: `verification_repeated` added
to audit operation selection); launcher **20/20 PASS** (+1 argv test).
Also caught and fixed in self-review: signature-first classification
(tampered signature must yield 422 even when fetch is unknown).

## 17. Tests not executed and why

DB integration + HttpCase suites: **NOT EXECUTED** — execution requires
DB writes (synthetic records in rolled-back txns) and a module upgrade
to create the new intent/event tables; per assignment §8 this needs a
separate approval package: DB `abook20_e2_base` on socket/5434
(PID 25395-class cluster), disk 17 GiB at last check (recheck), exact
command = launcher test-mode argv plus a one-time `-u knk_appointment_booking_payment`
upgrade step, TransactionCase rollback (synthetic users/businesses/
providers/credentials/intents rolled back; HttpCase additionally writes
`web.base.url` in its setUp within its transaction), no external network
(mock adapter / transport-less HTTP adapter), recovery = preserve logs,
no auto-retry. E7-B: NOT EXECUTED (separate gate, §20).

## 18. Mock-provider evidence

Pure tests prove: mock credential acceptance/rejection, receipt-
idempotent order creation, timeout ambiguity, fetch by payment id,
signature roundtrip/tamper, webhook HMAC over exact bytes, and
transport-less HTTP adapter raising `ProviderUnavailable` without any
network call. No real endpoints contacted; `urllib_transport` exists
only as injectable code, never invoked.

## 19. Exact changed files

New: `services/provider_adapter.py`, `services/payment_lifecycle.py`,
`models/payment_intent.py`, `controllers/payment_controller.py`,
`controllers/webhook_controller.py`, `data/payment_sequence.xml`,
`views/payment_intent_views.xml`,
`pure_tests/test_payment_lifecycle.py`,
`tests/test_payment_lifecycle_integration.py`, `tests/test_payment_http.py`,
this report. Modified: `models/credential.py`,
`models/appointment_business.py` (payment), `models/native_payment_guards.py`,
`models/hooks.py` (H5.2, pre-existing this session), `models/__init__.py`,
`services/__init__.py`, `controllers/__init__.py`,
`security/ir.access.csv`, `__manifest__.py`, `DEPLOYMENT.md`,
`services/native_security.py` (H5.2), main
`models/appointment_booking.py`, `pure_tests/test_source_guards.py`,
`tools/odoo_local_launcher.py` + tests. No Git staging/commits; all
pre-existing user changes preserved.

## 20. E7-B readiness (NOT EXECUTED — separate approval required)

Required before E7-B: Razorpay Test Mode merchant account per business;
test-mode key_id/secret + webhook secret entered via backend form on the
test environment; explicit transport injection for
`HttpRazorpayAdapter` (urllib_transport) under approval; webhook URL
registration with the route token (requires enabling a route via
`_set_enabled` under approval); then scripted scenarios: credential
verify → activate, order create, checkout signature, payment fetch,
webhook signature/duplicates/retry behaviour, secret rotation overlap;
rollback = disable route + revoke credential (evidence preserved); never
live keys in this environment. Exact steps require PO approval of
credentials handling, network egress, dashboard changes, and DB writes.

## 21. Known limitations

DB suites unexecuted; webhook processing is synchronous (lease/worker
fields present, no retry worker cron yet); customer DTO online
availability stays false until E7-B predicate is revisited; intent
dispatch commits at request end (provider-orphan window on hard crash
between provider call and commit is inherent without a two-phase
outbox dispatch — timeout path correctly lands in outcome_unknown);
`markdown2` optional package absent (unrelated mail warning).

## 22. Recommended next step

Approve the §17 package (upgrade + DB-backed mocked suites), then a
separate E7-B authorization decision. No further code changes needed
before that gate.
