# WP2-E-5 M3 C1 Concurrency Correction Report

## Verdict

**`C1 COMPLETE — READY FOR INDEPENDENT RE-AUDIT`**

The cross-booking Idempotency-Key concurrency defect identified by the
independent re-audit is corrected at both the database layer
(partial unique index) and the application layer (savepoint savepoint
recovery on a fresh READ COMMITTED cursor). All tests execute; DB-backed
tests are written but not executed (DB execution remains unauthorized).

## 1–2. Baseline

Branch `main`, HEAD `d3513e31ec016a9971241809f0a9248491ea4f03` start and end.
Pre-existing changes preserved: `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md`,
`odoo/knk_appointment_booking_payment/DEPLOYMENT.md`,
`odoo/knk_appointment_booking_payment/models/hooks.py`,
`odoo/knk_appointment_booking_payment/pure_tests/test_catalog_validators.py`,
`odoo/knk_appointment_booking_payment/pure_tests/test_source_guards.py`,
`odoo/knk_appointment_booking_payment/security/ir.access.csv`,
`odoo/knk_appointment_booking_payment/services/native_security.py`,
`odoo/knk_appointment_booking_payment/models/__init__.py`,
`odoo/knk_appointment_booking_payment/controllers/__init__.py`,
plus untracked `.kilo/`, `.venv-odoo20/`, `WP2-E-5_GATE_4_*`,
`WP2-E-5_M3_CORRECTION_COMPLETION_AND_REAUDIT_REPORT.md`,
`WP2-E-5_PAYMENT_LIFECYCLE_COMPLETION_REPORT.md`,
`WP2-E-5_M3_INDEPENDENT_AUDIT_AND_DB_APPROVAL_REVIEW.md`,
`WP2-E-5_M3_POST_CORRECTION_INDEPENDENT_REAUDIT.md`,
`odoo/knk_appointment_booking_payment/controllers/payment_controller.py`,
`odoo/knk_appointment_booking_payment/controllers/webhook_controller.py`,
`odoo/knk_appointment_booking_payment/data/payment_sequence.xml`,
`odoo/knk_appointment_booking_payment/models/payment_intent.py`,
`odoo/knk_appointment_booking_payment/pure_tests/test_payment_lifecycle.py`,
`odoo/knk_appointment_booking_payment/services/payment_lifecycle.py`,
`odoo/knk_appointment_booking_payment/services/provider_adapter.py`,
`odoo/knk_appointment_booking_payment/tests/`,
`odoo/knk_appointment_booking_payment/views/payment_intent_views.xml`,
`tools/`.
No staging, commits, pushes, resets, rebases, merges, stashes, cleans,
or branch switches. `git add .` / `git add -A` never used.

## 3. Exact changed files

- `odoo/knk_appointment_booking_payment/models/payment_intent.py` — added
  `_customer_initiate_key_uniq` partial unique index; `initiate_for_booking`
  now wraps intent creation in `env.cr.savepoint()` and recovers from
  `UniqueViolation` via `_refetch_winner_rc` (fresh READ COMMITTED cursor
  re-fetch of `(customer_id, initiate_key)` with fingerprint+booking
  comparison → replay or frozen 409 `IDEMPOTENCY_CONFLICT`; re-raise if
  no winner).
- `odoo/knk_appointment_booking_payment/services/payment_lifecycle.py` —
  added pure `replay_token_for_state(state)` helper returning the token
  token per intent state (created→201, known_failed/provider_order_bound→200,
  all non-terminal incl. outcome_unknown→202).
- `odoo/knk_appointment_booking_payment/controllers/payment_controller.py` —
  initiate status now comes from `initiate_http_status(token, state)` driven
  by actual intent state (not token alone), so non-terminal replays return
  202 as §7.1 requires.
- `odoo/knk_appointment_booking_payment/pure_tests/test_payment_lifecycle.py`
  — `test_replay_token_for_state` + `test_customer_key_unique_index_and_race_recovery_wired`.
- `odoo/knk_appointment_booking_payment/tests/test_payment_lifecycle_integration.py`
  — `TestPaymentInitiateConcurrency.test_concurrent_cross_booking_same_key_exactly_one_intent`
  (genuine two-connection race at the insert barrier; asserts exactly one
  intent, exactly one `create_order` call, one ok + one 409), plus
  `TestNullKeyAndUnrelatedIntegrity` (NULL keys coexist; unrelated
  `UniqueViolation` is not converted to 409).
- This report (new).

## 4. Root cause (re-audited)

Odoo cursors default to PostgreSQL `REPEATABLE READ`
(`odoo/sql_db.py:804`, `ISOLATION_LEVEL_REPEATABLE_READ`). Under
REPEATABLE READ, *"a query ... sees a snapshot as of the start of the first
non-transaction-control statement"* (PG 16 `transaction-iso.html`). The
loser of the `(customer_id, initiate_key)` unique-index race holds a
snapshot taken before the winner committed, so after `ROLLBACK TO
SAVEPOINT`, its refetch by `(customer_id, initiate_key)` cannot see the
winner → original `UniqueViolation` re-raised → unhandled 500.

## 5. Selected strategy — fresh READ COMMITTED recovery cursor

Chosen over retry-the-whole-operation (re-executes booking eligibility,
locks, provider path — replay risk) and over native serialization failure
handling (creates second cursor with distinct snapshot). Implementation:

- After `UniqueViolation`, `env.cr.savepoint()` already rolled back the
  insert (transaction usable).
- `cr = self.pool.cursor()` (registry connection pool); immediately
  `cr.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")` on the
  fresh cursor so *this statement* reads a fresh snapshot.
- Single parameterized SELECT:
  `SELECT booking_id, initiate_fingerprint FROM
   appointment_razorpay_payment_intent WHERE customer_id = %s AND
   initiate_key = %s ORDER BY id DESC LIMIT 1` — identity columns only,
   raw SQL, no ORM, no `sudo()`, no `FOR UPDATE` (lock order staff→booking→intent→transaction
   untouched).
- Fetch first row; `cursor.close()` in `finally` (rolled back).
- Match → replay via `replay_token_for_state(winner.state)`. No match →
  re-raise original `UniqueViolation` (genuinely unrelated constraint,
  e.g. one-active/payment_reference).

Why correct under PG16 REPEATABLE READ: winner committed after loser's
snapshot → visible to any fresh READ COMMITTED statement
(per-statement snapshot). Winner rolled back → nothing to find →
re-raise is correct (our own insert succeeded, or unrelated violation).
Winner's row is committed *before* the loser receives `UniqueViolation`
(PostgreSQL confirms the unique violation only against the committed
row). Race window where winner is mid-flight: loser blocks on index
insertion until winner commits/aborts — if winner aborts, loser's insert
succeeds and no UniqueViolation is raised at all.

## 6. Tests

Executed (this correction): pure payment suite **126/126 OK**
(+replay_token_for_state + unique-index wiring), launcher **23/23 OK**
(+upgrade argv/validation/mutual-exclusion tests), `py_compile` clean,
manifest literal-parse OK, XML parse OK.

Written, **NOT EXECUTED** (require module upgrade / DB execution which is
not authorized here):
- `TestPaymentInitiateConcurrency.test_concurrent_cross_booking_same_key_exactly_one_intent`
  — genuine two-connection race via `threading.Barrier` placed between
  prior lookup and insert; `threading.Barrier(timeout=30)`, thread
  exceptions captured into `results`, `adapter.create_order_calls == 1`,
  exactly one intent row for `(customer_id, initiate_key)`,
  kinds == ["domain","ok"], domain code == `IDEMPOTENCY_CONFLICT`.
- `TestNullKeyAndUnrelatedIntegrity.test_null_initiate_keys_coexist`
  — two NULL-key intents for one customer both persist (partial-index
  semantics).
- `TestNullKeyAndUnrelatedIntegrity.test_unrelated_integrity_error_not_converted`
  — duplicate `payment_reference` raises raw `UniqueViolation`, not
  `IDEMPOTENCY_CONFLICT`.

Concurrency test caveats: committed fixtures (independent connections
can't see uncommitted rows) removed in `tearDownClass` via explicit SQL
in FK order; thread join timeout 120s; race window is probabilistic —
a serialized run passes via sequential path, but the unique index makes
the *outcome invariant* deterministic (exactly one intent/one order) and
the `UniqueViolation` recovery path is only entered under real
concurrency.

## 7. Lock order / security preservation

Unchanged: staff row → booking row → intent → transaction. Recovery
refetch is a plain SELECT on identity columns, no `FOR UPDATE`, no `sudo`,
owned by the recovery cursor which closes immediately — no lock-order
inversion, no new `sudo` in the idempotency path. Loser never reaches
adapter dispatch; `provider_order_id`/`provider_payment_id` written only
by winner. Customer ownership checked before lookup; lookup is
customer-scoped (no cross-customer disclosure).

## 8. Frozen-decision compliance — PASS

Options remain exactly `online`/`pay_at_business`; full online payable
amount; provider code `appointment_razorpay` only; per-business
credentials; no card storage; no new `expired` state; native `done`
insufficient for payment truth (dedicated transition); late success →
paid + `reconciliation_required`, booking status preserved; no refunds;
webhook routes still disabled; E7-B untouched.

## 9. Remaining limitations / remaining blockers

- DB-backed tests not executed (module upgrade creates the intent table
  and the C1 index first); concurrency test outcome deterministic
  at invariant level but race-window entry is scheduling-probabilistic.
- Webhook processing synchronous; webhook route created disabled
  (enablement path E7-B-blocked).
- `markdown2` optional package absent (unrelated mail warning).
- Online-payment readiness predicate (`_is_razorpay_test_mode_verified`)
  still returns False until E7-B; customer-facing online availability
  stays off.

## 10. Exact next action

Independent re-audit of this C1 correction, then a separate PO decision
on the corrected §17 package (upgrade `knk_appointment_booking_payment`
via `tools/odoo_local_launcher.py --upgrade-module
knk_appointment_booking_payment`, which creates the intent table *with*
the C1 index, followed by the DB-backed concurrency + payment suites).
No DB execution authorized by this report.
