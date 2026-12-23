# WP2-E-5 M3 C1-R1 Test Completion Report

## Verdict

**C1-R1 TESTS PARTIAL — SPECIFIC GAPS REMAIN**

No race test or cleanup harness was added. The existing two C1 methods still
only call `skipTest`. The source review below establishes concrete harness
requirements, but writing those tests safely requires a purpose-built runner
that bypasses Odoo's `TransactionCase` cursor substitution and maintains
independent committed fixtures. Nothing in this report claims a DB test passed.

## Initial and final repository state

- Initial branch: `main`
- Initial HEAD: `d3513e31ec016a9971241809f0a9248491ea4f03`
- Final branch: `main`
- Final HEAD: `d3513e31ec016a9971241809f0a9248491ea4f03`
- Initial `git status --short`: the already-present modified and untracked files
  recorded at task start; preserved in full. Target module files were untracked.
- Final status: same existing status, plus this untracked report.
- No files under `odoo/knk_appointment_booking_payment` were changed. Their
  before and after SHA-256 values are therefore identical to the initial
  recorded module inventory. The initial complete inventory was emitted by
  `find ... -type f -print0 | sort -z | xargs -0 shasum -a 256` before inspection.

## Step 0 findings (Odoo 20 source reviewed)

1. **Locks and reachability.** `payment_intent.py:192-197` takes the staff
   row lock first and then the booking row lock. `initiate_for_booking()` does
   this before its idempotency and per-booking lookups (`:343-373`); the
   after-lookup seam runs at `:403-404`, after provider and active credential
   lookup and immediately before sequence allocation and insert (`:390-405`).
   Same-booking requests serialize on the booking lock. Different bookings
   assigned to the same staff serialize on the staff lock. Thus same-booking
   replay and same-staff cross-booking races cannot have both requests reach
   this seam concurrently. The reachable cross-booking race needs distinct
   staff rows (or no staff) and the same customer/key. Lock order was not
   changed. Same-booking replay and same-staff scenarios need sequential tests.

2. **Odoo test cursors.** Odoo 20 `BaseCase.registry_test_mode()` patches
   `registry.cursor()` to return `TestCursor` wrapping the test cursor
   (`odoo/tests/common.py:1078-1099`). `TestCursor` uses the existing
   connection, emulates commit/rollback with savepoints, and serializes access
   with a lock (`odoo/tests/test_cursor.py:18-54, 110-115`). Therefore the two
   request transactions and the production recovery cursor are *not*
   independent if exercised through the normal `TransactionCase` environment.
   A safe harness must use real cursors from `db_connect`/the registry's
   underlying pool for both worker requests and arrange for the recovery
   `registry.cursor()` to resolve to that real-cursor factory during the test.
   Odoo's normal connection cursor sets REPEATABLE READ
   (`odoo/sql_db.py:799-808`); production recovery then changes its fresh
   transaction to READ COMMITTED before querying (`payment_intent.py:258-286`).
   No harness implementing this bypass exists in the current integration
   tests, so their methods cannot prove independent transactions.

3. **Opt-in database naming.** Odoo test `get_db_name()` reads configured
   `db_name` and requires a single database (`odoo/tests/common.py:124-134`).
   This only identifies a target; it does not establish that it is disposable
   or protect against accidental selection. Current C1 tests have no explicit
   opt-in database-name guard. No disposable database was created.

4. **Readiness and fixtures.** Insert reachability requires an eligible
   pending-payment online booking with an unexpired hold, an active business,
   one unpublished appointment test provider, and exactly one active,
   verified, decryptable test credential. The business predicate is
   `appointment_business.py:123-160`; initiation checks booking eligibility,
   configuration, provider, and credential at `payment_intent.py:357-401`.
   Payment readiness must be patched only within future tests, restored in a
   `finally`/patch context, and listed as a test-only patch; E7-B remains
   NOT STARTED. The current setup uses `verify_with_adapter(MockRazorpayAdapter())`
   for synthetic verification only. Credential history, verification evidence,
   webhook route history, and payment audit history reject non-empty
   `unlink()` (`credential.py:179-182, 646-649, 724-727, 911-914`). Provider
   unlink behavior also requires explicit source review before cleanup design.
   Those append-only rows must be tracked and asserted as the exact residue set
   in a disposable database, then removed by disposing that database.

## Race design and proof status

The required barrier must be reached by two distinct-customer-transaction
workers after their lookup phase. It must release both workers without waiting
for either insert. The winner can then commit or roll back while the loser's
insert is blocked. Every barrier/event/join needs a timeout; worker exceptions
and live threads fail the test. Each real connection needs bounded
`lock_timeout` and `statement_timeout` set before work begins.

Current code has only a barrier callback helper and two skipped methods in
`tests/test_payment_lifecycle_integration.py`; there is no real connection
harness, observer assertion, commit/rollback race, timeout setup, or residue
cleanup. Recovery observer invocation is placed after a fresh winner row is
read (`payment_intent.py:427-432`), which is the appropriate proof seam, but
no test currently observes it.

## Coverage status

Not written as C1 tests: winner-commit conflict/replay, winner-commit
cross-booking 409, winner-rollback fresh creation, recovery empty/failure
fail-closed behavior, different customers with same key, NULL keys, unrelated
integrity propagation, terminal replay, same-booking/different-fingerprint
using a test stub, exact provider dispatch count, or cleanup/residue assertions.
Existing tests in the integration file are not evidence for these C1 race
requirements.

## Commands and results

- Read-only source/document inspection only.
- No py_compile, pure tests, launcher tests, manifest/XML parsing, or
  `git diff --check` were run in this completion stage.
- No DB connection or SQL, Odoo startup/registry, module install/upgrade/
  migration, DB-backed test, provider call, network call, or Git mutation was
  performed.

## Remaining limitations

A follow-up must implement an explicitly opt-in disposable-database runner
that refuses an unapproved database name, opens genuinely independent cursors
for both workers and recovery, provisions/tracks fixtures before commits,
limits transaction waits, and performs dependency-safe deletion of only
tracked deletable rows. It must track append-only history and assert its exact
expected residue before database disposal. It must also cover sequential
same-booking/same-staff cases and all listed C1 outcomes. Any test-only
readiness patch must be scoped and restored. Mock provider results will not
establish Razorpay connectivity.
