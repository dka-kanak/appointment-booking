# WP2-E-5 M3 C1 Concurrency Correction Report

## Verdict

**`C1 COMPLETE — READY FOR INDEPENDENT RE-AUDIT`**
(DB execution remains unauthorized; nothing was executed against any DB.)

## 1–2. Branch/HEAD and preservation

`main` @ `d3513e31ec016a9971241809f0a9248491ea4f03` at start and end.
Initial status matched the known baseline (H5.2/M3-modified tracked files,
untracked `.kilo/`, `.venv-odoo20/`, `tools/`, `tests/`, Gate-4 package,
three reports). All preserved; this phase touched only the files in §3.
Final status adds only this phase's modifications within already-known
paths plus this report. No staging/commits/branch operations.

## 3. Exact changed files

- `odoo/knk_appointment_booking_payment/models/payment_intent.py` — C1 index + savepoint race recovery; replay-token reuse.
- `odoo/knk_appointment_booking_payment/services/payment_lifecycle.py` — `replay_token_for_state` pure helper.
- `odoo/knk_appointment_booking_payment/pure_tests/test_payment_lifecycle.py` — replay-token + wiring tests.
- `odoo/knk_appointment_booking_payment/tests/test_payment_lifecycle_integration.py` — concurrent cross-booking race test, null-key and unrelated-integrity tests (written, not executed).
- This report (new).

## 4. New partial unique index and Odoo 20 compatibility

In `AppointmentRazorpayPaymentIntent` (customer_id is a stored related
body column from `booking_id.customer_id`; `initiate_key` is the existing
Char field), following the file's existing `models.UniqueIndex`
conventions and Odoo 20 `table_objects.py` (`Constraint`/`UniqueIndex`
apply via `ALTER … ADD CONSTRAINT`/index DDL in `init_models`, name =
`{table}_{attribute}`):

```python
_customer_initiate_key_uniq = models.UniqueIndex(
    "(customer_id, initiate_key) WHERE initiate_key IS NOT NULL",
    "An idempotency key may be used only once per customer.")
```

Existing one-active-intent and provider-payment unique indexes and the
payment_reference constraint are untouched. NULL keys never conflict
(partial predicate; service also rejects empty keys before create).
Existing data compatibility: the new intent table does not exist in the
DB yet (created at the future upgrade), so no dedup migration is needed;
the index will be created with the table.

## 5. IntegrityError/savepoint recovery implementation

The intent `create` in `initiate_for_booking` is wrapped in
`with self.env.cr.savepoint():`. On `psycopg2.errors.UniqueViolation`
(the project's existing convention, cf. `payment_provider.py`):

1. Savepoint rollback restores a usable transaction (no aborted-txn
   queries).
2. Re-fetch winner by exact `(customer_id, initiate_key)` (sudo, this
   customer's namespace only — no cross-customer disclosure).
3. Fingerprint or booking mismatch → frozen 409 `IDEMPOTENCY_CONFLICT`.
4. Match → return stored intent with `replay_token_for_state(state)`
   (shared with the sequential prior-lookup path), no second
   intent/order (loser never reaches adapter dispatch).
5. No winner → **re-raise** the original violation (unrelated failures
   such as one-active-index or payment_reference collisions propagate
   fail-closed, never converted to a false conflict).

## 6. Unrelated IntegrityErrors

Only `UniqueViolation` is caught, and only converted when a winner with
the exact customer+key identity exists *and* fingerprint/booking
comparison justifies replay/conflict. All other integrity/DB errors
propagate unchanged (controller surfaces generic 500 after rollback —
fail-closed, no state change).

## 7. Lock-order and security preservation

Unchanged: staff row → booking row (`_lock_booking_row`) → intent ->
transaction; ownership check precedes the customer+key lookup result
being returned; no new sudo in the idempotency path (existing sudo
service pattern only); token guards, fingerprint rules, stable
references, provider binding, and one-active index all intact.

## 8. Test names and assertions

Executed (pure): `test_replay_token_for_state` (known_failed/outcome_unknown/
bound/persisted mapping), `test_customer_key_unique_index_and_race_recovery_wired`
(index definition, `UniqueViolation` import, savepoint, refetch domain,
fingerprint comparison present in source).

Written, **NOT EXECUTED** (require §17-style approval + upgrade first):
- `TestPaymentInitiateConcurrency.test_concurrent_cross_booking_same_key_exactly_one_intent`
  — two threads/two independent cursors/two bookings/one customer/one key:
  asserts exactly one surviving intent row, outcomes {ok, 409}, and
  `create_order_calls == 1` (winner-only dispatch).
- `TestNullKeyAndUnrelatedIntegrity.test_null_initiate_keys_coexist` —
  two NULL-key intents for one customer both persist.
- `…test_unrelated_integrity_error_not_converted` — duplicate
  `payment_reference` raises raw `UniqueViolation`, not a domain conflict.

## 9. Executed vs unexecuted results

Executed: payment pure **126/126 OK** (124 + 2 new), launcher **23/23 OK**,
`py_compile` clean on all changed files, manifest literal-parse OK,
sequence XML parse OK. Not executed: all DB-backed tests (TransactionCase/
HttpCase), upgrade, registry — per boundaries. No DB verification is
claimed.

## 10. Concurrency test limitations

The concurrency test necessarily commits fixtures (independent
connections can't see uncommitted TransactionCase data) and cleans up in
`tearDownClass` via committed deletes — it therefore does **not** enjoy
TransactionCase rollback and must run only in its dedicated approved
session, in isolation, with residue checks (0 rows) after. Thread
scheduling makes the race probabilistic: the barrier maximizes overlap
and the unique index makes the *outcome* deterministic (exactly one
winner) regardless of interleaving, but a run where requests fully
serialize would still pass via the sequential lookup path — the test
proves the invariant (one intent/one order), not that the race window
was hit every run. The subclassed null/integrity tests inherit the
parent suite (parent tests will run twice in a DB session; harmless
under rollback).

## 11. API contract and frozen-decision compliance

No endpoint/DTO/code changes; recovery returns only frozen 200/202/409
semantics already in §7. No partial/advance/refund/capture changes, no
`payment_razorpay`, no shared merchant, no `expired` status, native
`done` still insufficient, routes still disabled, E7-B untouched.

## 12. Remaining blockers

Independent re-audit of C1; then PO approval of the corrected §17
package (upgrade creates intent/event tables *with* the C1 index, then
test-mode suite). Until then: DB EXECUTION NOT AUTHORIZED.

## 13. Safety confirmation

No PostgreSQL connection, no Odoo/registry, no install/upgrade, no cron,
no provider/network calls, no key generation/exposure, no Git mutation,
no file deletions. Only the §3 files changed.
