# WP2-E-5 M3 C1-R1 Phase 1 Harness Report

## Verdict

**PHASE 1 PARTIAL**

Harness primitives and pure tests are written and the requested static checks
pass. No DB race tests were added or run. Part 1 source analysis concludes
that same-booking and same-staff serialization does not itself imply a
serialization failure: initiation holds but does not update those locked rows.
The scenarios instead proceed with the lock and stale RR lookup, then reach
the relevant unique constraint/recovery branch after the winner commits.

## Part 1: reachability and RR outcomes

Odoo 20 `Connection.cursor()` starts a non-autocommit transaction at
`REPEATABLE READ` (`/Users/kanak/workspace/odoo/community/20.0/odoo/sql_db.py:799-808`).
The first statement in this request is the staff lock when staff exists, or
the booking lock otherwise. The lock SQL is exactly
`SELECT id FROM {table} WHERE id = %s FOR UPDATE`
(`odoo/knk_appointment_booking_payment/models/payment_intent.py:117-120`);
booking locking uses `SELECT id FROM appointment_booking WHERE id = %s FOR
UPDATE` (`odoo/knk_appointment_booking/models/appointment_booking.py:846-852`).
Thus the losing request establishes its RR snapshot while acquiring its first
lock, before either idempotency lookup (`payment_intent.py:337-350`).

After locking, initiation searches prior key and active booking intent, checks
provider and credential, then reaches the seam (`payment_intent.py:347-404`).
The winner's path creates and updates the intent, creates/links a native
transaction, dispatches the mock/provider adapter, and updates intent state
(`payment_intent.py:409-468`). It does not write the locked staff or booking
row. There is no explicit booking write in this path; the only booking values
read here include `total_amount`, a stored computed field
(`appointment_booking.py:224,284`), and no write follows from reading it.
Booking tracking hooks run through ORM writes (`appointment_booking.py:527-568,
621-671`); no such write is invoked on the booking during initiation. Ordinary
ORM flush therefore has no dirty locked staff/booking record from this method
to write. This is the source-level basis for saying neither locked row is
updated before winner commit. Writes performed externally by unrelated code
are outside this path and are **UNPROVEN** here.

Scenario outcomes, assuming only the shown initiation path and a winner that
commits successfully:

| Scenario | Both can reach seam? | Loser after winner commit |
| --- | --- | --- |
| Same booking | No. The loser waits on the staff lock (if present), otherwise the booking lock, before its lookup. | Lock is released without a staff/booking update. Loser's original RR snapshot remains stale; prior-key lookup misses. Insert then conflicts on the applicable unique intent index and raises `UniqueViolation`; recovery is expected. No `SerializationFailure` is induced by these locks alone. |
| Different bookings, same staff | No. Staff lock is acquired first and serializes them. | Same stale RR lookup then insert/unique violation/recovery path. Booking-specific active-intent index does not collide across bookings; same customer/key index does. |
| Different bookings, different staff | Yes. The lock rows differ, so both can pass lookups and arrive at the seam. | If loser took its snapshot before winner commit, its lookup is stale. Its same-customer/key insert then raises `UniqueViolation` and recovery is expected. |

The applicable Odoo service retry wrapper retries serialization failures
(`odoo/service/model.py:96-104`, with retry implementation in
`odoo/http/retrying.py`). The source reviewed does not establish a retry in
these cases because no locked-row update occurs. If a concurrent path updates
one of those rows, PostgreSQL RR locking can instead raise a serialization
failure; that external mutation case is **UNPROVEN** and not asserted by these
tests. These are source-based predictions, not runtime results.

## Harness design

Added `tests/c1_r1_harness.py` with injected `db_connect` and registry
dependencies. Its real cursor factory opens a new pooled cursor for each call
and temporarily patches `registry.cursor()` to the same real-cursor factory,
so production recovery does not resolve through `TransactionCase`'s
`TestCursor` wrapper. Patch contexts restore registry methods and seam
attributes on normal and exceptional exits. Every transaction cursor receives
bounded `lock_timeout` and `statement_timeout` before work. The harness has
timeout-enforced event/barrier waits and joins, plus worker exception/live
thread failure helpers.

The disposable guard requires `KNK_C1R1_DISPOSABLE_DB` to name a database with
the `odoo_c1r1_disposable_` prefix and exactly match the configured database.
Missing opt-in and mismatches raise before a caller can open a cursor. No
database was created or opened. The harness supports (1) both workers waiting
at the after-lookup barrier and (2) holding a loser after its lookup/snapshot
until the winner commit event. These are primitives only; no race cases are
present yet.

Added pure tests for the opt-in guard, timeout statements and invalid values,
event/barrier timeout propagation, live worker and exception propagation,
independent cursor creation with fake objects, patch restoration after
failure, and the ordering gates. They do not import/bootstrap Odoo or access a
database.

## Changed files and SHA-256

- `odoo/knk_appointment_booking_payment/tests/c1_r1_harness.py` — added;
  SHA-256: `5bd1775409d5b6104708848afb0dfb7d281fa247e30008bfc5837ee3efc60773`.
- `odoo/knk_appointment_booking_payment/pure_tests/test_c1_r1_harness.py` —
  added; SHA-256: `9ad113c9c3bea8dd04e70f0935cd8b74a301ceb8e44db57ab546cdd382c31e4d`.
- `WP2-E-5_M3_C1_R1_PHASE1_HARNESS_REPORT.md` — added; its final SHA-256 is
  included in the completion message.

No production file was changed. Existing modified and untracked files were
preserved. Branch remains `main`; HEAD remains
`d3513e31ec016a9971241809f0a9248491ea4f03`.

## Checks actually run

- `.venv-odoo20/bin/python -m py_compile` on the new harness, new pure test,
  and existing integration test — exit 0.
- `.venv-odoo20/bin/python -m unittest discover -s
  odoo/knk_appointment_booking_payment/pure_tests -p 'test_*.py'` — 136 tests,
  OK, including the new harness tests.
- `.venv-odoo20/bin/python tools/test_odoo_local_launcher.py` — 23 tests, OK.
- Manifest literal parse and XML parse — manifest OK; 5 XML files OK.
- `git diff --check` — exit 0, no output.

## Not executed and remaining limitations

No PostgreSQL connection/SQL, Odoo startup or registry, DB-backed test,
TransactionCase/HttpCase, module installation/upgrade/migration, provider
call, network call, or Git mutation was performed. The worker cursor design
and recovery cursor replacement have only fake-object pure tests; they are
not validated against Odoo runtime behavior. The disposable guard is a
callable harness guard and is not yet wired into a DB test class because Phase
1 has no race tests. No fixture provisioning, cleanup, residue checks,
commit/rollback race, recovery proof, provider dispatch assertion, or
same-booking sequential behavior test was written. E7-B remains NOT STARTED.
