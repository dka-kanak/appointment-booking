# WP2-E-5 M3 C1 Independent Re-Audit (Partial Unique Index & Concurrency Recovery)

## Verdict

**`FAIL — C1 CORRECTION NOT SAFE`**

The partial unique index itself is valid and will be created correctly,
but the savepoint recovery path cannot work under Odoo 20's actual
transaction isolation (REPEATABLE READ): after losing the insert race,
the loser's re-fetch runs in its original snapshot and cannot see the
winner, so the intended 409/replay recovery degenerates into a re-raised
`UniqueViolation` (HTTP 500). The concurrency test as written would not
reliably catch this. One narrow correction (below) is required.

## 1–3. Baseline, preservation, files audited

`main` @ `d3513e31ec016a9971241809f0a9248491ea4f03` start/finish; status
byte-identical to the known baseline (H5.2 + M3 modified tracked files;
untracked `.kilo/`, `.venv-odoo20/`, `tools/`, `tests/`, reports). Audited:
`models/payment_intent.py` (complete), `models/credential.py` (verify
path), `controllers/payment_controller.py`, `controllers/webhook_controller.py`,
`services/payment_lifecycle.py`, `services/provider_adapter.py`,
`tools/odoo_local_launcher.py`, `tests/test_payment_lifecycle_integration.py`,
`pure_tests/test_payment_lifecycle.py`; Odoo sources `orm/table_objects.py`,
`tools/sql.py`, `sql_db.py`; PG 16.12 installed HTML docs
(`transaction-iso.html`). No files modified except this report.

## 4. UniqueIndex compatibility (B) — PASS

- Declaration `(customer_id, initiate_key) WHERE initiate_key IS NOT NULL`
  via `models.UniqueIndex` (payment_intent.py:145) follows the file's
  existing, install-proven partial-index pattern (`_one_active_intent`,
  `_one_active_credential` — the latter created successfully in H5.4).
- SQL generation (`orm/table_objects.py:221`, `Index.apply_to_database`;
  `tools/sql.py:624 add_index`): `CREATE UNIQUE INDEX <name> ON
  appointment_razorpay_payment_intent (customer_id, initiate_key) WHERE
  initiate_key IS NOT NULL` — a genuine PG partial unique *index* (not a
  table constraint), valid PG16 syntax. Name via `full_name` +
  `make_identifier` (sql.py:776): 66 chars → truncated to 54 + `_` +
  crc32 hex = 63, valid and deterministic.
- Existing one-active, provider-payment, and payment-reference
  constraints untouched (diff-verified); NULL keys excluded by predicate.
- **Related field (B3):** `customer_id` is `related="booking_id.customer_id",
  store=True` (payment_intent.py:96) — a real stored column populated at
  row creation from the booking; Odoo recomputes stored related fields on
  source change, so the indexed value tracks the booking's customer
  through ORM paths. Initialization order is safe: the table (and column)
  is created by `init_models` before index creation in the same schema
  sync, and rows only exist via the service with booking already set.
  (Direct-SQL tampering with `customer_id` could stale the index value —
  outside the ORM threat model, same as every stored related field.)

## 5. Savepoint / UniqueViolation recovery (C) — FAIL

Code structure is as claimed (savepoint around create, refetch by
customer+key, fingerprint+booking compare, re-raise if no winner) and
savepoint rollback itself is correct (`sql_db.py:113 Savepoint`, flushed
`_FlushingSavepoint` at :158/:308 — rollback on exception, txn usable
after). **But the recovery query cannot see the winner:**

- Odoo cursors default to `ISOLATION_LEVEL_REPEATABLE_READ`
  (`sql_db.py:804`, rationale docstring l.201–240: snapshot isolation
  chosen deliberately; applications must retry transactions).
- PG 16.12 docs (`transaction-iso.html`): under REPEATABLE READ *"a query
  in a repeatable read transaction sees a snapshot as of the start of the
  first non-transaction-control statement in the transaction … successive
  SELECT commands within a single transaction see the same data, i.e.,
  they do not see changes made by other transactions that committed after
  their own transaction started."* `ROLLBACK TO SAVEPOINT` is
  transaction-column: it does not refresh the snapshot.
- Timeline: loser snapshots at its first SELECT (booking lock/lookup) →
  blocks on speculative insertion → winner commits → loser gets
  `UniqueViolation` → savepoint rollback → refetch search runs in the
  **original snapshot** → winner invisible → `winner` empty → original
  violation re-raised → unhandled 500 (controller catches only domain/
  API errors). Claims 4–6 of the C1 report therefore fail under real
  concurrency, while sequential behavior (separate transactions) works.

## 6. Concurrency analysis (D)

Confirms §5: the partial unique index correctly serializes conflicting
inserts (loser waits for winner commit/abort — DB-level guarantee holds),
but recovery visibility fails under RR as above. Winner-rollback case is
safe (loser insert then succeeds). Same-booking concurrency remains safe
(booking row lock serializes before lookup; RR snapshot then already
includes any prior committed intent, and the one-active index backstops).
Different customers/same key: independent (index key includes
customer). NULL keys: never conflict (predicate). No lock-order
inversion introduced (index insertion happens after staff→booking locks;
the speculative wait is on the index tuple, consistent with those locks).

## 7. Test quality (E) — FAIL (would not catch §5)

- The concurrency test synchronizes threads with a `Barrier` **before**
  calling `initiate_for_booking`, not between the prior-lookup and the
  insert. A fully serialized execution (likely: one thread completes
  initiation+commit before the other thread's lookup) passes via the
  sequential conflict path and never exercises UniqueViolation recovery —
  precisely the masking failure the audit brief warned about. It proves
  the final invariant (one intent, one order) under *some* interleavings,
  not the recovery path.
- It does not prove both transactions passed the lookup before insert
  (no mid-method synchronization hook).
- **Cleanup incomplete:** `tearDownClass` deletes intents, their
  transactions, bookings, and the business, but leaves committed synthetic
  residues: manager/customer users, partner, standalone company fixtures,
  calendar, staff, service, provider, credential, route. In a shared
  dev DB these accumulate every run; in an isolated test DB they are inert
  but unbounded. Cleanup also isn't failure-atomic (assertions inside
  `try` still run tearDownClass, but a hard thread hang/timeout can skip
  residue checks).
- Null-key and unrelated-integrity tests are sound in design (direct ORM
  creates; duplicate `payment_reference` inside savepoint asserting raw
  `UniqueViolation`), still unexecuted.

## 8. Pure tests (F)

Executed by this audit: payment pure **126/126 OK**, launcher **23/23 OK**.
Replay-token mapping verified for all states incl. terminal/non-terminal.
However, the C1 "wiring" pure tests are source-string assertions
(index text, `UniqueViolation`, savepoint presence) — they cannot detect
the RR visibility defect and give false confidence; they supplement, not
prove, concurrency behavior. The genuine concurrency test is the DB one
(§7), which as designed would likely pass without exercising recovery.

## 9. Frozen decisions / security (G) — PASS

No changes to options, amounts, capture, refunds, provider code,
credentials, states, DTOs, or locks beyond C1's index+recovery as
reviewed. Ownership-before-disclosure and customer-scoped namespaces
intact; disabled routes still disabled; E7-B untouched.

## 10. §17 readiness (I)

Upgrade command via launcher `--upgrade-module knk_appointment_booking_payment`
is correctly formed and would create the intent table **with** the C1
index in one pass. But executing DB tests against the current recovery
code would certify a broken race path (and the race test might not even
exercise it). §17 must not run until §11's correction lands.

## 11. Smallest required correction (not implemented here)

Make the winner re-fetch visible under REPEATABLE READ, contained to the
recovery branch:
1. On `UniqueViolation` (post-savepoint-rollback), open a **fresh cursor**
   from the registry, set it to READ COMMITTED *before its first query*,
   and re-fetch `(customer_id, initiate_key)` there (read-only; close and
   roll back that cursor). Compare fingerprint/booking from that row;
   replay or 409 exactly as now.
2. If still not found there, re-raise original (genuinely unrelated).
3. Strengthen the concurrency test: synchronize *inside* both requests
   between prior-lookup and create (e.g. adapter/order hook or an
   engine-level event/barrier in a test-only wrapper around the create),
   assert the loser actually traversed the `UniqueViolation` recovery
   branch (instrument via outcome codes: winner=created, loser=409
   *from recovery*, one order), and complete cleanup (users/partner/
   company/calendar/staff/service/provider/credential/route) in
   `finally` with residue assertions.
Alternative acceptable design: take a customer+key advisory xact lock as
the transaction's first statement and run the initiate endpoint's
transaction at READ COMMITTED — larger blast radius; the fresh-cursor
refetch is smaller.

## 12. Executed vs unexecuted

Executed: pure 126, launcher 23, parser/source probes from prior phases
re-verified by reading. Not executed: all DB-backed tests, upgrade,
registry — by design. Live-catalog facts (index DDL at upgrade, RR
behavior in situ) remain `UNVERIFIED — DB EVIDENCE REQUIRED` until the
corrected §17 runs.

## 13. Safety confirmation

Read-only audit: no DB connections, no Odoo/registry, no provider/network,
no Git mutation, no key exposure; only this report file created. Working
tree otherwise byte-identical to baseline.

## 14. Recommended next step

Implement §11(1)+(3) in a bounded correction (source + tests), re-audit
C1, then present the corrected §17 package for PO approval. Do not run
the §17 upgrade or DB suite against the current recovery code.
