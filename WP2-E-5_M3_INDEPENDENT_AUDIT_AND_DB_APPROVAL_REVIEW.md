# Independent Audit — M3 Payment Lifecycle & §17 DB Execution Approval Review

## Verdict

**`DO NOT APPROVE — REQUIRED FIXES`**

The M3 source is substantially sound (fail-closed adapter, credential
verification wiring, durable intent/event models, guards, frozen-decision
compliance all confirmed), but three contract defects and one execution-
package gap must be corrected before the DB-backed suite is run. An audit
pass would not itself authorize execution; PO approval is still required
after fixes.

## Confirmed PASS

- Provider adapter: default HTTP adapter has no transport and raises
  `ProviderUnavailable` without network access; mock adapter is
  deterministic and receipt-idempotent; checkout/webhook HMAC helpers are
  constant-time. No Razorpay endpoints called anywhere.
- Credential verification: scope-checked, decrypts only inside the trusted
  service, rejected → failed evidence, timeout/unavailable → no evidence
  + sanitized fail-closed `UserError`, success → evidence +
  `verified_candidate` via existing pure transition; default
  `_verify_with_provider` remains fail-closed pre-E7-B.
- Intent model: one-active partial unique index; global
  `UNIQUE(provider_code, provider_payment_id)` partial index; unique
  stable `payment_reference`; snapshot amount/currency/credential.
- Lock order in initiate/verify: staff row → booking row → intent row →
  transaction row. No reversal found.
- Main-module truth transition: token-guarded (`_ONLINE_PAYMENT_TOKEN`),
  row-locked, eligibility rechecked; late/cancelled = paid-only +
  reconciliation flag, status untouched; native `done` never sufficient.
- Frozen decisions: no partial/advance, no refund endpoint/workflow, no
  `expired` booking status, no `payment_razorpay`, no manual/partial
  capture (order creation forces `payment_capture: 1`), no card storage,
  options remain exactly `online`/`pay_at_business`, no new DTO fields/
  endpoints/codes invented beyond §7.
- Readiness: `_is_razorpay_test_mode_verified` pinned False (E7-B gate);
  `_is_razorpay_configured` is sudo-internal and fail-closed (catch-all
  returns False).
- Webhook: raw-body ≤64 KiB checked before trust, digest-based route
  resolution, active+overlap credential attempts scoped to the route's
  business/provider/environment, invalid → 400 with no retention, durable
  accept before 200, quarantine/conflict states, capacity caps
  (500/business, 5000 global) → 503.
- Tests as written genuinely exercise ORM/ACL/guard/discovery paths with
  synthetic data; pure suites pass (123/123, launcher 20/20 — rerun
  evidence from implementation phase, not re-executed here beyond source
  inspection; counts in report §15–16 of the completion report match the
  files present).

## FAIL — required fixes before §17 execution

1. **Initiate replay after `known_failed_no_order` (payment_intent.py,
   `initiate_for_booking`)**: the existing-intent search filters to active
   states only, so a same-key replay of a terminal `known_failed_no_order`
   intent silently creates a *new* intent instead of returning the stored
   terminal replay (200). Contract §7.1 allows a new intent only with a
   **new** key after terminal failure. Fix: look up the latest intent for
   the booking regardless of state; if terminal and same key+fingerprint →
   replay; same key+different fingerprint → `IDEMPOTENCY_CONFLICT`.
2. **Idempotency-Key scoping (same method)**: lookup is per-booking only.
   Reusing the same key for a *different* booking (different fingerprint)
   silently creates a second intent instead of `409 IDEMPOTENCY_CONFLICT`.
   Fix: resolve prior intent by (customer, initiate_key) first and compare
   fingerprint before per-booking lookup.
3. **Replay HTTP status (controllers/payment_controller.py:64–66)**:
   replay of a non-terminal intent (`outcome_unknown`,
   `provider_request_in_progress`, `intent_persisted`) returns 200;
   contract requires 202 for all non-terminal states (200 only for
   already-bound order / terminal replay). Fix status mapping by intent
   state, not by token alone.
4. **§17 upgrade step is not executable via the launcher**: the package
   requires a one-time module upgrade to create intent/event tables, but
   `tools/odoo_local_launcher.py` supports only `-i` (install path) or
   test-mode (no `-i`/`-u`). Fix: add an approved `--upgrade-module`
   passthrough (or equivalent) to the launcher with tests, or amend §17
   to a precisely specified direct command that still injects the key via
   the launcher's env builder. As written, §17 cannot be followed safely.
5. **Booking audit write under customer env (main
   `appointment_booking._apply_verified_online_outcome`)**: `message_post`
   runs in the caller's (customer session) environment; if the share user
   lacks mail-post rights the whole verify transaction rolls back as a
   500. Fix: post as sudo (or skip mail post on failure), then cover in
   the DB suite.

## PASS WITH LIMITATIONS

- Webhook concurrent-duplicate race: a race between dedup precheck and
  insert surfaces as 503 instead of duplicate-200 (narrow window;
  sequential duplicates correct). Recommend catching the unique-violation
  and refetching as duplicate-ack.
- Webhook routes are created disabled and `_set_enabled` has no caller:
  endpoint correctly 400s everything until a separately approved
  enablement path exists (fail-closed; E7-B blocker, documented).
- Verify success path: eligibility rechecked inside
  `_apply_verified_online_outcome` can raise `AccessError` (500) instead
  of a 409/202 domain response in a narrow race (hold expires between
  classification and apply) — fail-closed (txn rolls back) but should be
  mapped to a domain error.
- HttpCase: `setUpClass` writes `web.base.url` (inside test transaction;
  rollback by TransactionCase design, but HttpCase also binds the HTTP
  port from config during the suite); sequence increments from
  `next_by_code` are non-transactional (gaps only, harmless). Cron does
  not fire during tests by default. No attachments created by suites.
- Brace-literal webhook/amount parsing edge cases fail closed (safe).
- DB suites assume main-module booking-fixture patterns (draft create +
  SQL state-setting, per existing convention) — plausible by inspection,
  unexecuted.

## UNVERIFIED (requires DB execution)

All §17 runtime assertions: actual provider-order/transaction creation
through native create with an appointment provider code, intent/webhook
table creation on upgrade, effective per-user ORM access, HttpCase
token flow against real controllers, log hygiene under Odoo's HTTP
stack. Disk (17 GiB free, rechecked), PG PID 25395/socket/5434, config
`0600`/single v1 key eligibility — rechecked read-only this audit: PASS.

## §17 package accuracy

Database/port/socket/config/HTTP port: correct. Auto-create risk:
correctly identified (server startup creates `-d` DB if missing; target
exists). Command as printed in the completion report §17: **not
executable via the launcher** (see FAIL 4) and its `-u` step is
underspecified (which module state transitions, post_init not run on
upgrade — acceptable here since new tables come from ORM init, but must
be stated). Recovery description (per-module commits, no auto-repair) is
accurate and safe. Pre/post checks in §17 are sufficient once FAIL 4 is
resolved.

## Missing tests (to add with fixes, in the same DB phase)

Replay-after-known-failed (same/different key), cross-booking key reuse,
initiated-replay 202 status, webhook concurrent-duplicate ack, verify
race mapping, HttpCase wrong-company/extra-field cases, verification-row
read-level test (fixture via service).

## Exact next action

Fix FAIL 1–5 in a bounded correction phase (source + pure tests),
re-audit the diff, then present a corrected §17 (with working launcher
upgrade passthrough) for a fresh PO execution approval. Do not execute
DB tests or installation retry before that.

## Safety confirmation

Read-only audit only: no DB connection, no Odoo/registry, no file
modifications except this new report, no Git mutation, no provider
contact, no key access beyond presence/metadata already established in
prior phases.
