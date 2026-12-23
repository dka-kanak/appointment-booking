# M5 Progress — Mock-Only Reconciliation Completion

Baseline: `main` @ `211c578…` (M4 checkpointed). E7-B NOT authorized; readiness stays fail-closed.

## M5.1 — Architecture & state-transition design (DONE)
- Case classes (API_SPEC §7.8): outcome_unknown, zero-result lookups, signed-unbound quarantine,
  payment-ID/cross-business conflicts, late success after expiry, verified payment on cancelled booking.
- Dispositions (PO Q1): `record_payment_received`, `keep_booking_cancelled_payment_received`,
  `retain_unresolved`, `quarantine_unbound_payment`, `escalate_admin`, `mark_unresolvable`.
- Authority (PO Q1): Owner/Manager own-business; Staff/Portal none; SysAdmin cross-business/exceptional.
  Enforced in service methods, not only views.
- Audit (PRD §9.6): resolver, role, timestamp, disposition, mandatory rationale, provider
  identifiers, exact amount/currency, account/environment, evidence reference; never secrets.
  Append-only model mirroring credential audit (`credential.py:831+` pattern).
- Lock order: staff → booking → intent → transaction, all inside one transaction with the audit
  append (atomic: crash rolls everything back).
- Notifications (PO Q3): resolver emits **no** customer `payment_successful/failed`; internal
  visibility is the audit record + queue. Documented deviation risk: none — safest reading of Q3.
- Idempotency: per-subject idempotency key (unique partial indexes); same-key replay returns the
  original audit; terminal dispositions cannot be overwritten by a second resolution.

## M5.2 — Data model (DONE; runtime-verified Run30)
- `appointment.razorpay.reconciliation.audit`: append-only (create via service super() only;
  write/unlink/copy denied), exactly-one-subject constraint (intent XOR webhook event),
  scope constrains, unique (subject, idempotency_key) partial indexes.
- Intent resolution fields: `reconciliation_disposition`, `reconciled_by`, `reconciled_at`
  (additive; binding/reference fields untouched).

## M5.3 — Service + workflow (DONE; runtime-verified Run30)
- `resolve_case()` on the audit model: authorize → lock → re-read → eligibility → truth-preserving
  disposition write → audit append, one transaction.
- Queue/form views + wizard action on the intent form (internal users only; no public endpoint).

## M5.4 — Idempotency/concurrency/recovery (DONE; runtime-verified Run30)
- Same-key replay returns original audit; conflicting second terminal resolution rejected;
  row locks serialize concurrent resolvers (second sees terminal state and is rejected);
  crash before commit rolls back truth + audit together (single transaction).

## M5.5 — Security/truth hardening (DONE; runtime-verified Run30/Run31)
- Permission matrix, payment-truth preservation, per-transition native guard tests,
  cron-callback trigger test (see test file).

## M5.6 — Regression + closure (COMPLETE — see Final PO Closure below)
- Pure suite 181 OK; payment DB suites Run28–Run31; full core regression Run31
  (795/795 inventoried methods passed, denominator 797 incl. 2 web JS tests, 0 skips);
  independent closure audit PASS WITH LIMITATIONS; PO closure recorded below.

Progress: implementation 100% (mock scope), acceptance complete for M5 scope
(runtime evidence Run30/Run31; E7-B items explicitly deferred, §Final).

## Checkpoint log
- M5.1 design: complete (this file).
- M5.2 model: complete (static) — audit model + intent resolution fields + ACLs/views; py_compile OK.
- M5.3 service/workflow: complete (static) — resolve_case with lock order + wizard; no customer endpoint.
- M5.4 idempotency/concurrency/recovery: DB tests written and runtime-verified in Run30
  (replay, terminal-conflict, stale-owner, expired-lease, claim diagnostic).
- M5.5 security/truth: DB tests written and runtime-verified in Run30/Run31 (permission
  matrix, per-transition guard writes, cron direct-trigger); pure eligibility matrix passing.
- M5.6 regression/closure: pure suite 181 OK; DB regression Run30 (16/16) + Run31 core
  (795/795 methods, denominator 797, 0 skips); independent audit PASS WITH LIMITATIONS;
  PO closure recorded in the final section below.
- Unresolved: none in M5 mock scope; E7-B remains separately gated (below).

## Run28 failure record (2026-12-23, preserved)
- Single authorized invocation EXIT:255 during module installation, before any test execution.
- Cause: legacy view `attrs` on the new Reconcile button — Odoo 20 rejects `attrs`/`states`
  (`ParseError … payment_intent_views.xml:21`). DB `…_run28` left with payment module
  `uninstalled`; logs/data preserved untouched. No retry performed.
- Correction: button visibility now uses Odoo 20 expression syntax
  `invisible="not reconciliation_required"`. Full views audit: this was the only legacy
  `attrs`/`states` usage in payment or core views; all 10 view XML files parse cleanly.
- Status: source fix complete (static); Run29 fresh-DB runtime requires new PO authorization.

## Run29 record (2026-12-23, preserved)
- Single authorized invocation EXIT:1 — 14/15 passed (all reconciliation + Batch-1 webhook
  tests), 1 failure: cron-trigger test. Event stayed `accepted`.
- Root cause: code-cron server action runs as `base.user_admin`; with no groups on the
  action, Odoo requires write access to the target model (`ir_actions.py:1245-1252`), and
  the webhook-event model had **no ACL rows at all** → AccessError → job failed.
- Correction: least-privilege ACL `base.group_system` **u only** (update, no read/create/unlink) on
  `appointment.razorpay.webhook.event` + ceiling record rule mirroring intent scope.
  Superuser-cron alternative rejected (broader privilege). Runtime re-proof pending Run30.

## Run30 proposal (executed — see Run30 result below)
- Fresh DB `…_run30`; selection: 15 Run29 tests + new staff/portal-denial test = 16;
  executed under PO authorization; Run29 preserved untouched.

## Run30 result (2026-12-23, preserved)
- Single authorized invocation EXIT:0 — `0 failed, 0 error(s) of 16 tests`.
- Cron ACL defect runtime-verified fixed: scheduled job `Appointment Payments: Process
  Webhook Events (23) fully done` via `method_direct_trigger` as `base.user_admin`
  (write-only `u` ACL + restriction row loaded at install); committed event processed
  to `quarantined` by the cron path.
- Staff/Portal denial runtime-verified (new test PASS).
- Full core 793-method regression: completed in Run31 (see below).
- Independent M5 closure audit: PASS WITH LIMITATIONS (read-only; see Final section).

## Run31 result (2026-12-23, preserved)
- Single authorized invocation EXIT:0 — `0 failed, 0 error(s) of 797 tests`
  (795/795 inventoried core methods passed + 2 web JS unit tests via module-prefix
  tag matching; 0 skips — anticipated demo-data skips did not occur because base
  currency/country data is present despite `without_demo=all`).
- Payment addon installed alongside core; no provider/network calls.

## Final PO Closure (2026-12-23)
- **Formal PO approval: GRANTED.**
- **Final M5 status: `COMPLETE WITH LIMITATIONS`** (mock-only reconciliation scope).
- Acceptance date: 2026-12-23.
- Scope accepted: six-disposition manual reconciliation with service-enforced
  Owner/Manager/SysAdmin authority, append-only audit, immutable binding,
  late/cancelled truth preservation, internal-only notifications (none emitted
  to customers by the resolver), webhook worker lifecycle with lease/retry/cron.
- Evidence: Run30 (16/16, cron ACL runtime-verified) and Run31 (795/795 core
  methods; denominator 797 incl. 2 web tests; 0 skips) — DBs/logs preserved.
- Independent audit: PASS WITH LIMITATIONS. Accepted limitations remain visible:
  (1) some native guard paths rely on shared-guard evidence rather than fully
  independent transition-specific tests; (2) wall-clock scheduled cron triggering
  was not independently observed (direct cron job execution was runtime-verified);
  (3) this progress file's documentation currency was the remaining documentation
  issue, resolved by this update; (4) M2-A3b remains an accepted carry-forward
  limitation. None of these is claimed eliminated.
- **E7-B: NOT STARTED.** No Razorpay test/live calls were made; no production
  credentials used; `_is_razorpay_test_mode_verified()` remains fail-closed;
  online payment readiness must not be enabled until E7-B is separately
  authorized, implemented and accepted. Production deployment (Stage 10) and
  Android-first Flutter mobile development remain separately gated future work.

## Gate A Backend Contract Remediation (2026-12-23, master execution task)
- **Checkpoint:** T1/T2/T3/T4/T5 contract remediation per T0 package (D-T0-01/02/03/04/05/07/08/09/10/11-narrow/12/16 + 06-B/D/G).
- **Implemented (core addon only):** collection envelope `data`=array + meta pagination (all list endpoints); unified error codes (VALIDATION_ERROR 422, BAD_REQUEST 400, UNAUTHENTICATED/TOKEN_EXPIRED/FORBIDDEN); token_type + both expiries; PUT=full/PATCH=partial profile; null-only DTO convention; unknown-field rejection (auth OTP, refresh body, device register/update); booking source server-derived `android`; detail-only answers + canonical list form; notification `type`+`booking_number`; device rotation wired into PUT/PATCH (shared advisory lock, row lock, 409 conflict pre-check, preserves active/revoked state, one-transaction); discovery images populated from existing model fields, staff `description` added, `advance_payment_type` removed from DTO (storage retained).
- **Tests:** existing HttpCase suites updated to new contract (envelope/codes/token/profile/notification). `py_compile` OK on all changed files. Payment pure tests: **181 ran, OK** (includes WT M5 additions in pure_tests). **DB-backed Odoo tests NOT executed** — execution requires module install/DB writes, separately unauthorized in this task; prepared tests are unverified at runtime.
- **Deferred/blocked:** D-T0-11 intent resolver + D-T0-11b (future E7-B scope; DTO hardcoded null/false unchanged); 06-A/C/E/F (PO decisions; 06-E field needs DB authorization); access-token TOKEN_EXPIRED distinction (session service returns empty for all failures — single UNAUTHENTICATED implemented, granular expiry is future work); Gate 4 signature (D-T0-20-C instrument still unsigned); Stage 7 remainder/dashboard (Gate C).
- **Status:** Gate A implementation substantially prepared; runtime verification pending separately authorized isolated-DB execution. No commits made; user WT preserved.
