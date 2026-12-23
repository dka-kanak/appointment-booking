# WP2-E-5 M3 Post-Correction Independent Re-Audit

## Verdict

**`PASS WITH LIMITATIONS — SPECIFIC ITEMS UNVERIFIED`**

No critical security or frozen-decision failure remains. One narrow
concurrency defect (cross-booking same-key race, §4 Fix 2) must be fixed
before DB execution, and all DB-backed behavior remains UNVERIFIED until
the §17 suite runs. This verdict recommends; it does not authorize.

## 1–3. Baseline, preservation, files audited

`main` @ `d3513e31ec016a9971241809f0a9248491ea4f03` start/finish; status
byte-identical (pre-existing modified: PO doc, DEPLOYMENT.md, H5.2 files,
main booking model, manifest, ACL, inits; untracked: `.kilo/`,
`.venv-odoo20/`, reports, `tests/`, `tools/`, new M3 files). Audited in
full: `models/payment_intent.py`, `models/credential.py` (verify path),
`models/native_payment_guards.py`, `models/appointment_business.py`
(payment), `models/appointment_booking.py` (main, new hook),
`controllers/payment_controller.py`, `controllers/webhook_controller.py`,
`services/provider_adapter.py`, `services/payment_lifecycle.py`,
`tools/odoo_local_launcher.py`, manifest/ACL/sequence/views,
`pure_tests/test_payment_lifecycle.py`, `tests/test_payment_lifecycle_integration.py`,
`tests/test_payment_http.py`, `tools/test_odoo_local_launcher.py`, plus
Odoo 20 sources (loading.py, tests/common.py+loader.py, tools/sql.py,
orm/table_objects.py, addons/payment models).

## 4. Mandatory fixes

### Fix 1 — Terminal `known_failed_no_order` replay: PASS
`initiate_for_booking` now resolves prior intent by
`(customer_id, initiate_key)` over **all** states before per-booking
lookup (after booking lock + ownership check): same fingerprint →
returns stored intent with `known_failed` token, no new intent/order;
changed fingerprint → frozen 409. New intent after terminal failure
requires a new key (prior found → replay/conflict stops creation).
Authorization precedes disclosure (ownership failure → 404 before
lookup); lookup is customer-scoped (no cross-customer leak). One-active
and payment-binding unique indexes unchanged.

### Fix 2 — Cross-booking Idempotency-Key: PASS WITH LIMITATION (sequential PASS, concurrent race FAIL)
Sequential behavior verified in code: fingerprint includes `booking_id`,
so same key + different booking → 409; different customer → independent
namespace; same key+request → replay. **Remaining defect:** no DB unique
constraint on `(customer_id, initiate_key)` (partial). Two *concurrent*
requests reusing one key for *different* bookings (different booking
locks) both pass the prior-lookup and create two intents sharing the key
(later lookup by `id desc` shadows the older). Same-booking concurrency
is safe (booking row lock serializes; one-active index backstops). No
duplicate provider order for one booking and no cross-customer leak can
result, hence non-critical — but the §17 upgrade must first add:
`UniqueIndex("(customer_id, initiate_key) WHERE initiate_key IS NOT NULL")`
with IntegrityError→409 mapping on create. Condition C1 below.

### Fix 3 — HTTP replay status mapping: PASS
`initiate_http_status(token, state)` (payment_lifecycle.py:43) is driven
by actual intent state: created→201, known_failed/provider_order_bound
replay→200, all non-terminal incl. outcome_unknown→202; controller uses
it directly (payment_controller.py). Token cannot fake state because
state comes from the persisted intent returned by the service.

### Fix 4 — Launcher upgrade passthrough: PASS
`--upgrade-module` validated by `^[a-z][a-z0-9_]*$` (`validate_module_name`,
rejects commas/fragments/injection), emits exactly `-u NAME`, mutually
exclusive with `--test-enable` (checked in `main` before key loading),
never combined with `-i`, DB/config unchanged (`-d abook20_e2_base`,
anchored filter, protected config, existing env sanitization). Note:
direct `odoo_argv(upgrade+test)` API-level calls prioritize upgrade —
the CLI `main` guard is the enforced boundary. Not invoked during audit.

### Fix 5 — Customer-safe audit post: PASS WITH LIMITATION
Only `message_post` in `_apply_verified_online_outcome` switched to
`self.sudo().message_post` with fixed text (appointment_booking.py:818);
token guard, lock, eligibility recheck unchanged; whole workflow not
sudoed. In service paths the booking record arrives via sudo intent
searches, so the guarded write also executes in sudo env; a hypothetical
direct customer-env call would fail closed at ACL write (safe direction,
no paid marking). Customer-session verify via controllers therefore does
not depend on mail-post rights (sudo post) — limitation noted, not a
failure. No secrets in the message.

## 5. Secondary findings

- **Webhook concurrent duplicate:** passive precheck + savepoint insert;
  on exception re-fetch by exact dedup key and ack-duplicate **only** on
  body-hash equality, else 503 — PASS. Residual: winner still in-flight
  (uncommitted) → 503 (safe retry semantics per contract).
- **Verify eligibility race:** `AccessError` from `_apply_success` is
  caught, intent persisted as `outcome_unknown` +
  `reconciliation_required`, controller returns 202 — PASS. Caveat:
  booking transition runs before intent write inside `_apply_success`, so
  a failure *after* booking write would leave paid booking with
  outcome_unknown intent (fail-closed, reconcilable; narrow).
- **Disabled routes:** routes still created disabled; `_set_enabled` has
  no caller; no enablement endpoint added — PASS (fail-closed, E7-B gate
  intact).

## 6. Frozen decisions & API contract — PASS

No partial/advance/refund/manual-or-partial capture/shared merchant/
platform settlement/`payment_razorpay`/`expired` status/card storage/Pay
Later found (grep-verified + code read). Options remain exactly
`online`/`pay_at_business`; late success = paid + reconciliation, booking
status preserved; native `done` never sufficient (guards + dedicated
transition); DTO/envelope/codes match §7 (strict allow-lists, stable
reference, disclaimers in code). No invented endpoints/codes/fields.

## 7. Test review

- Pure (executed this audit): payment **124/124 OK**, launcher **23/23 OK**
  — counts match files present; lifecycle tests assert real behavior
  (signature tamper, timed/driven adapter outcomes, decision matrices,
  HTTP-status mapping incl. terminal replay; launcher argv/validation/
  mutual-exclusion).
- DB suites (written, **NOT EXECUTED**): TransactionCase covers
  initiation/idempotency/known-failed replay/cross-booking conflict,
  expired-hold reconcile, webhook quarantine+duplicate, guards, ACL
  actors (H5.6 suite retained); HttpCase covers auth, extra-field 422,
  default-adapter 202 fail-closed, replay-202, other-customer 404.
  Gaps: no verification-row read-level test (search-denial only),
  wrong-*company* HttpCase case absent (other-customer 404 covers
  ownership, not company), concurrent cross-booking race test absent
  (see Fix 2), mail-post-rights absence is implicit (sudo post) rather
  than an explicit customer-env assertion. Fixtures follow existing
  main-module conventions (draft booking + SQL state setting); plausible
  by inspection, unproven until execution.

## 8. Corrected §17 package assessment

Now executable as written: upgrade step via
`tools/odoo_local_launcher.py --upgrade-module knk_appointment_booking_payment`
(exactly `-u` that module, isolated config/DB, `--stop-after-init`), then
separate test-mode run (no `-u`). Auto-create risk correctly stated
(target DB exists, verified H5.3/H5.4). Expected writes accurately
described in correction report §8 (upgrade DDL/data for payment module
only; test txn rollback; sequence gaps harmless; HttpCase `web.base.url`
write inside its transaction + loopback HTTP bind during suite).
Recovery guidance (stop, preserve, no auto-repair; per-module commits)
matches loading.py semantics. Disk 17 GiB free / PG PID 25395 rechecked
read-only this audit. Condition: fold Fix-2 unique index into the same
upgrade (C1) so tables are created correctly the first time.

## 9. Conditions before §17 execution

- **C1:** Add partial unique index `(customer_id, initiate_key) WHERE
  initiate_key IS NOT NULL` on the intent model + IntegrityError→409
  mapping in `initiate_for_booking`; add concurrent cross-booking test.
- **C2:** Fresh preflight in the execution session (git HEAD, disk, PG
  identity, DB identity read-only, config mode) immediately before.
- **C3:** PO approval of the corrected §17 package (this audit does not
  grant it).

## 10. Safety confirmation

Read-only audit: no DB connection, no Odoo/registry, no test execution
beyond pure/launcher suites, no file modifications except this report,
no provider/network/Git mutation. Working tree identical to baseline
plus this report.

## 11. Progress estimate (estimates, not acceptance metrics)

- Backend MVP (Odoo modules incl. lifecycle source): ~85% (was ~80% at
  previous audit; M3 source complete modulo C1, DB execution pending).
- Full first release (incl. mobile/production): ~45% (unchanged; mobile
  and E7-B/production work dominate remaining scope).
