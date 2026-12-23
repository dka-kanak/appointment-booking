# WP2-E-5 — M3 C1-R1 Correction Report

## Verdict

**`C1-R1 PARTIAL — SPECIFIC REQUIREMENTS REMAIN`**

The production recovery path was changed to use a fresh Odoo registry cursor,
set and verify `READ COMMITTED` before selecting the winner, avoid broad
exception-to-`None` masking, and return a safe replay DTO from the fresh-cursor
snapshot when the booking/fingerprint match. Optional in-process test seams and
static pure-test assertions were added.

The mandatory deterministic **database** race coverage was **not** completed:
the C1 concurrency test methods are explicitly skipped pending an approved
disposable-database harness and E7-B readiness authorization. No actual
winner-commit / winner-rollback race tests, full committed-fixture cleanup, or
residue assertions were implemented. Therefore this report does not claim C1-R1
complete or authorize any DB activity.

## 1. Initial branch, HEAD, and Git status

- Initial observed branch: `main`
- Initial observed HEAD: `d3513e31ec016a9971241809f0a9248491ea4f03`
- Final branch: `main`
- Final HEAD: `d3513e31ec016a9971241809f0a9248491ea4f03`
- No staged changes; `git diff --cached --stat` was empty.

At task start, the existing working-tree changes documented in
`WP2-E-5_M3_C1_R1_INTERRUPTED_WORK_AUDIT.md` were present. They included the
15 tracked modified project files and accumulated untracked product, test,
tooling, and report files. This task did not change those unrelated tracked
files. The relevant target source/test files were already untracked before this
work; the new `WP2-E-5_M3_C1_R1_INTERRUPTED_WORK_AUDIT.md` was already present.

`git status --short` at task end was the same pre-existing status, plus this
new correction report. The target module files remain untracked as before, so
`git diff --stat` does not show their content changes. `git diff --check`
completed without output. No staging or Git history mutation occurred.

## 2. C1-R0 defect and Odoo 20/PostgreSQL evidence

The C1-R0 implementation attempted to see the winner in a transaction whose
snapshot had already been established under Odoo's default `REPEATABLE READ`
isolation. Under PostgreSQL repeatable read, later statements keep the same
snapshot; `ROLLBACK TO SAVEPOINT` does not refresh it. Thus the losing request
could encounter `UniqueViolation`, roll back its insert savepoint, still fail
to see the committed winner, and re-raise the violation.

Read-only inspection of the supplied Odoo 20 source established:

- `odoo/sql_db.py`'s `PsycoConnection.cursor()` sets the psycopg2 session
  isolation to `ISOLATION_LEVEL_REPEATABLE_READ` for each cursor.
- Odoo model `self.pool` is the registry; `env.registry.cursor()` opens a new
  pooled cursor and a distinct database transaction.
- Odoo's `Cursor.close()` rolls back the uncommitted read-only recovery
  transaction and releases its connection to the pool.
- Odoo's own test cursor uses `SET TRANSACTION ...` as the first transaction
  statement. PostgreSQL permits `SET TRANSACTION ISOLATION LEVEL ...` before
  the first query/data-modification statement; the recovery helper then checks
  the effective value using `SHOW transaction_isolation`.

No PostgreSQL connection or SQL was used to test these claims in this task.
They are source-level design evidence, not runtime database evidence.

## 3. Exact files changed and reasons

1. `odoo/knk_appointment_booking_payment/models/payment_intent.py`
   - Reworked `_refetch_winner_rc` to open `self.env.registry.cursor()` only
     after `UniqueViolation` exits the create savepoint.
   - Sets `READ COMMITTED` as the first statement, checks
     `SHOW transaction_isolation`, then performs a parameterized lookup by the
     exact `(customer_id, initiate_key)`.
   - Fetches winner booking/fingerprint and the allowlisted DTO fields needed
     for a same-booking replay. Uses a plain `SELECT`, no `sudo()` and no
     `FOR UPDATE`. Closes the recovery cursor in `finally`.
   - Removed the broad exception handler that treated all failures as an empty
     winner. Only a genuine empty result returns `None`; cursor/isolation/SQL
     errors now propagate rather than masquerading as “winner not found”.
   - Compares both `booking_id` and `initiate_fingerprint`; changed request
     returns frozen `409 IDEMPOTENCY_CONFLICT`. Same booking/fingerprint
     returns a replay token and DTO from the fresh-cursor snapshot, because the
     original REPEATABLE READ ORM cursor cannot browse a row committed after its
     snapshot.
   - Consolidated ORM and recovery DTO rendering in `_payment_intent_dto`.
   - Added optional in-process registry callback seams for the lookup boundary
     and recovery-branch observation. Production defaults are no-ops and no
     public/env-var control was added.

2. `odoo/knk_appointment_booking_payment/pure_tests/test_payment_lifecycle.py`
   - Strengthened source-level wiring checks for fresh cursor, explicit and
     verified isolation, exact identity lookup, booking/fingerprint comparison,
     test seams, and absence of broad silent exception masking.
   - Added a source-level check of the replay DTO's allowlisted shape. These are
     static source assertions, not a concurrency proof.

3. `odoo/knk_appointment_booking_payment/tests/test_payment_lifecycle_integration.py`
   - Replaced the former before-method-barrier concurrency implementation with
     explicitly skipped C1 DB cases. The old code attempted explicit commits
     from a `TransactionCase` cursor and could leave synthetic rows; its setup
     also depended on the online readiness path.
   - Added a small barrier callback helper intended for a future disposable-DB
     harness. It is not installed or executed in this task.
   - No new DB fixture was committed, and no concurrency test was run.

4. `WP2-E-5_M3_C1_R1_CORRECTION_REPORT.md` — this report.

No other implementation or test files were intentionally changed by this task.

## 4. Fresh-cursor recovery design and transaction justification

Recovery runs only after the `UniqueViolation` escapes the `with
self.env.cr.savepoint()` block. Odoo's savepoint context manager rolls back the
failed insert to the savepoint before the `except UniqueViolation` handler
runs, leaving the original request transaction usable. That transaction is
not used to re-read the winner.

The helper obtains a distinct cursor from `self.env.registry.cursor()`. Since
Odoo initializes that cursor at REPEATABLE READ too, the helper's first
statement is `SET TRANSACTION ISOLATION LEVEL READ COMMITTED`. It then checks
the effective setting before issuing the winner `SELECT`. READ COMMITTED gives
each statement a fresh snapshot; the winner's commit must have completed
before PostgreSQL can report the unique conflict against it, while a winner
rollback would allow the loser's insert rather than produce this violation.

The query is parameterized and customer/key scoped. It reads only winner
identity and customer-safe DTO data, does not escalate ORM privileges, acquire
row locks, alter the original transaction, or dispatch a provider call. The
recovery cursor closes in `finally`; Odoo's `Cursor.close()` rolls back the
read-only lookup transaction and releases its pooled connection.

These conclusions are source-reviewed, **not runtime-verified** against a live
PostgreSQL instance, per the task restrictions.

## 5. Exception-handling behavior

- Fresh cursor creation, isolation setup/check, SQL, and fetch failures are not
  caught by `_refetch_winner_rc`; they propagate fail-closed.
- An exact lookup that finds no committed winner returns `None`; the caller
  uses bare `raise` inside the original `except UniqueViolation` handler to
  preserve the original database error for unrelated uniqueness violations.
- A matching winner is compared by booking and fingerprint. A mismatch raises
  `PaymentDomainError("IDEMPOTENCY_CONFLICT", ..., 409)`; a match returns the
  winner snapshot and `replay_token_for_state(winner.state)`.
- Provider dispatch occurs only after normal successful creation, below the
  recovery handler. The loser recovery return/conflict occurs before provider
  adapter dispatch.

## 6–8. Synchronization, recovery assertion, and winner coverage

**Implemented only as seams/static checks:**

- `_c1r1_after_lookup()` calls a callback only if the registry has the
  `_c1r1_after_lookup_hook` attribute. It is positioned after prior-key and
  per-booking lookups and before intent creation.
- `_c1r1_recovery_observed()` similarly calls an observer only when the
  registry has `_c1r1_recovery_observer`; the call is after a winner is read
  and before booking/fingerprint decision.
- The payment pure test checks those seam references exist.

**Not implemented/verified:**

- There is no executable two-transaction test that installs the hook on two
  independent connections, proves both passed lookup, and asserts one blocks
  on/loses the unique race.
- There is no test that records and asserts recovery observer events against
  the actual branch, no winner commit/rollback integration tests, and no
  running evidence that a same-booking request replays or a different booking
  conflicts through the recovery path.
- Cross-customer same-key, differing-fingerprint (the current canonical
  initiate fingerprint is based on `booking_id`), terminal-state replay, NULL
  keys, unrelated uniqueness, and same-booking serialization are not newly
  verified by a C1-R1 database test. Existing baseline tests/source behavior
  are not substitutes for the required new deterministic race proof.
- The two C1 concurrency test methods in the integration test file call
  `skipTest` with the disposable-database/E7-B limitation. They do not test
  concurrency.

## 9. Fixture cleanup and residue protection

C1-R1 did not implement or execute the requested committed-fixture lifecycle.
The earlier C1-R0 fixture code was removed from the C1 concurrency class so the
skipped C1 cases do not attempt to create/commit another set of credentials or
provider history. The C1 tests create no fixtures as currently written.

This is not a completed cleanup solution. The provider/credential subsystem
contains immutable verification, credential, route, and audit history; source
inspection shows several of those models deliberately reject `unlink()`, and
providers also reject deletion. Consequently, a shared-database test that
commits these records cannot meet the prompt's full cleanup requirement using
ordinary model deletion. A disposable database lifecycle (approved separately)
or a cleanup architecture that preserves the append-only product invariants
is needed before such test execution. The non-C1 integration suite's existing
fixtures were not refactored here.

No residue assertions for a real committed C1 fixture set exist. No claim of
complete cleanup is made.

## 10. Frozen behavior and security review

The source changes do not alter the partial unique index, customer-scoped key
namespace, lock order, ownership check, booking eligibility checks, provider
code, amount, payment states, DTO fields, native-payment guard, readiness
predicate, webhook activation, or E7-B status. No new `sudo()` was introduced
in recovery. The fresh-cursor `SELECT` is read-only and parameterized.

The replay response uses the shared DTO builder, avoiding a second independent
DTO field mapping. Static tests ensure provider payment identifiers are not
included in the replay DTO helper.

## 11. Verification executed

Commands/checks run in this task:

- `.venv-odoo20/bin/python -m py_compile` on:
  - `models/payment_intent.py`
  - `tests/test_payment_lifecycle_integration.py`
  - `pure_tests/test_payment_lifecycle.py`
  - `controllers/payment_controller.py`
  - `services/payment_lifecycle.py`
  - `services/provider_adapter.py`
  Result: **clean**.
- Ran each `odoo/knk_appointment_booking_payment/pure_tests/test_*.py` file
  individually. Result: **10 files passed**. `test_payment_lifecycle.py` ran
  **15 tests, OK**.
- `.venv-odoo20/bin/python tools/test_odoo_local_launcher.py`:
  **23 tests, OK**.
- Static manifest literal parse: **OK**.
- Static XML parse of all module XML files: **OK**.
- `git diff --check`: **clean**.

The initial pure-test invocation used a wrong relative venv path and did not
run; it was corrected and the complete pure suite was then run successfully.

## 12. Tests NOT executed

- All `TransactionCase` and `HttpCase` tests, including the two skipped C1
  concurrency methods and existing payment lifecycle/security/http suites.
- Any database concurrency, winner-commit, winner-rollback, residue, or
  fixture-cleanup test.
- PostgreSQL connections or SQL; Odoo startup/registry initialization;
  module install/upgrade/migrations; provider/network calls.

## 13. Remaining limitations and exact next work

1. Obtain a separately approved disposable test database/lifecycle before any
   committed concurrency fixtures. Do not use the protected current database
   or run the §17 upgrade as part of this report.
2. Resolve the test fixture policy for immutable provider/credential/route/audit
   history without weakening those append-only product invariants. The test
   must prove it cannot target or delete pre-existing user data and must assert
   residue in the disposable DB before disposal.
3. Implement a genuine two-connection race test using the after-lookup barrier:
   record both lookup arrivals; release both; assert the losing transaction
   enters recovery via the observer; assert the fresh-cursor winner identity,
   exactly one provider dispatch, same-booking replay, different-booking
   409, and same-customer/different-customer namespace behavior.
4. Add deterministic winner-rollback coverage (loser insert succeeds and does
   not manufacture a replay), NULL-key and unrelated-constraint coverage in
   the approved disposable test context, and terminal replay / same-booking
   concurrency checks.
5. Add failure-atomic fixture cleanup and post-cleanup residue assertions for
   every committed synthetic row; ensure worker threads are joined and fail if
   still alive.
6. Re-audit the production helper statically and then, only after separate
   explicit approval, run the approved DB test plan. This report grants no
   authorization for that execution.

## 14. Safety statement

No PostgreSQL connection or SQL was executed. No Odoo startup or registry
initialization, module install/upgrade/migration, TransactionCase/HttpCase,
database concurrency test, provider call, or network request occurred. No Git
mutation occurred: no stage, commit, push, reset, restore, revert, stash, clean,
rebase, merge, checkout, or branch switch. Only read-only Git/source inspection,
static Python compilation, pure Python tests, launcher unit tests, and static
manifest/XML parsing were performed. The only new file created by this stage is
this report; no implementation or test file was staged or committed.
