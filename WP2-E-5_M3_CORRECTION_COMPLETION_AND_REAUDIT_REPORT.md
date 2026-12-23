# WP2-E-5 M3 Correction Completion and Re-Audit Report

## Verdict

**`CORRECTIONS COMPLETE — READY FOR INDEPENDENT RE-AUDIT`**
(5/5 mandatory fixes, 2/2 secondary findings addressed; no DB execution
performed or authorized by this report.)

## 1–2. Baseline and preservation

`main` @ `d3513e31ec016a9971241809f0a9248491ea4f03` at start and end.
Pre-existing modified/untracked entries (PO doc, DEPLOYMENT.md, H5.2 files,
`tests/`, `tools/`, `.kilo/`, `.venv-odoo20/`, Gate-4 package, both prior
reports) preserved; this phase modified only the files in §3 and created
this report. No staging/commit/branch operations.

## 3. The five mandatory fixes

1. **Initiate replay after `known_failed_no_order`** —
   `models/payment_intent.py:initiate_for_booking` now resolves a prior
   intent by (customer, Idempotency-Key) *including terminal states*
   before the per-booking active lookup: same key + same fingerprint →
   stored replay (`known_failed`/`replay`/`outcome_unknown` tokens), no
   second intent/order; same key + different fingerprint → frozen 409
   `IDEMPOTENCY_CONFLICT`; a new intent after terminal failure requires a
   new key. Uniqueness constraints untouched.
2. **Cross-booking key reuse** — same customer-scoped lookup compares the
   full fingerprint (which includes booking_id) and booking identity;
   other customers' keys are an independent namespace (lookup is
   customer-scoped, so no existence leak). Concurrency still serialized
   by staff→booking row locks + partial one-active unique index.
3. **Replay HTTP status (§7.1)** — new pure `initiate_http_status(token,
   state)` in `services/payment_lifecycle.py`, used by
   `controllers/payment_controller.py`: created→201; known_failed and
   provider_order_bound replays→200; every non-terminal state
   (intent_persisted/dispatch_not_started/provider_request_in_progress/
   outcome_unknown) incl. replays→202.
4. **Launcher upgrade passthrough** — `tools/odoo_local_launcher.py`:
   `--upgrade-module NAME` validated by `^[a-z][a-z0-9_]*$` (rejects
   commas/fragments), emits exactly `-u NAME`, mutually exclusive with
   `--test-enable`, never combined with `-i`; DB/config selection
   unchanged (explicit `-d abook20_e2_base`, anchored filter, protected
   config). **Not invoked** in this phase.
5. **Customer-safe audit post** — main-module
   `_apply_verified_online_outcome` now posts via `self.sudo().message_post`
   (fixed outcome text only); token guards, locks, and eligibility
   rechecks unchanged; whole workflow not sudo'd.

## 4. Secondary findings

- **A. Webhook concurrent-duplicate race:** `accept_verified` now catches
  the insert race, re-fetches by dedup key, and acks as duplicate **only**
  when the stored body hash matches exactly; otherwise 503. Uniqueness
  constraint unchanged.
- **B. Verify race mapping:** `AccessError` from the success application
  (eligibility changed under lock) is mapped to the frozen ambiguous
  outcome — intent `outcome_unknown` + `reconciliation_required`, HTTP
  202 — instead of an unhandled 500. Fail-closed throughout.
- **C. Disabled routes:** unchanged by design (fail-closed; enablement
  requires a separately approved path — no public endpoint added).

## 5. Tests added / executed

Executed (non-DB): payment pure suite **124/124 OK** (new:
`initiate_http_status` matrix incl. terminal replay + conflict decision);
launcher suite **23/23 OK** (new: upgrade argv, module-name validation,
upgrade×test mutual exclusion, upgrade exec argv). Python compile clean
for all changed files.

Written, **NOT EXECUTED** (require §10 approval): TransactionCase additions
(known-failed replay + cross-booking conflict + new-key creation,
expired-hold verify → paid_reconcile, webhook quarantine) in
`tests/test_payment_lifecycle_integration.py`; HttpCase additions
(non-terminal replay 202, other-customer status 404) in
`tests/test_payment_http.py`. Signature-first classification ordering
(tamper → 422 even when fetch unknown) is covered by the pure
`classify_verification` tests.

## 6. Odoo 20 compatibility / frozen decisions

All mechanisms verified against installed 20.0 source in prior phases
(unified `ir.access`, token-guarded booking writes, test loader paths,
comment-first constraint lookup). No frozen decision changed: no partial/
advance/refund/manual-capture/`payment_razorpay`/shared-merchant/`expired`
status/card storage; options remain `online`/`pay_at_business`; late
success still paid+reconcile without confirm/reopen/reclaim/rebind.

## 7. Security and idempotency review (self-audit)

Diff reviewed end-to-end: no invariant removed; duplicate intent creation
via replay paths closed (customer+key lookup precedes creation);
concurrent duplicates still serialized by row locks + partial unique
index (loser gets replay/conflict, never a second order); webhook dedup
remains durable-first with hash-checked race recovery; no secret in argv,
logs, errors, or responses (fixed messages; parser/launcher errors never
echo input); sudo scope limited to the audit post and existing service
boundaries.

## 8. Corrected §17 DB execution package (for separate PO approval)

- **Target:** `abook20_e2_base` only, PG 16.12 isolated cluster
  (socket `/Users/kanak/abook20-e2/pgsocket`, port 5434, PID to be
  re-verified), config `odoo-e2-appointment.conf` (0600), disk recheck
  (17 GiB at last check).
- **Step 1 — upgrade (creates intent/event tables, loads new ACL/views/
  sequence):** `.venv-odoo20/bin/python tools/odoo_local_launcher.py --upgrade-module knk_appointment_booking_payment`
  (expands to odoo-bin with `-u knk_appointment_booking_payment --stop-after-init`;
  only this module; dependencies already installed; no `-i all`, no `-u all`).
- **Step 2 — tests:** `.venv-odoo20/bin/python tools/odoo_local_launcher.py --test-enable --test-tags=/knk_appointment_booking_payment`
  (no `-i`/`-u`; TransactionCase rolls back; HttpCase additionally writes
  `web.base.url` within its transaction and binds the configured HTTP port
  on loopback during the suite).
- **Expected writes:** upgrade DDL/data for the payment module only;
  test fixtures rolled back (sequences may gap). **No network** (mock
  adapter / transport-less HTTP adapter).
- **Pre-checks:** git HEAD/status, disk, PG identity, DB identity
  read-only, config mode/key presence (names only). **Post-checks:**
  module states/versions, tables, all CHECKs+UNIQUE, ACL/XMLIDs/cron,
  residue counts = 0, pure suites rerun.
- **Recovery:** stop on failure, preserve DB/logs, no auto-retry/repair/
  restore without PO instruction (per-module commit semantics apply).

## 9. Remaining blockers

PO approval of §8 (upgrade + DB test execution); E7-B remains a separate
gate (transport injection, real credentials, route enablement) — NOT
STARTED. Webhook processing remains synchronous (lease fields reserved).

## 10. Final Git state

`main` @ `d3513e3…`; modified: pre-existing entries + H5.2 files +
`models/payment_intent.py`, `services/payment_lifecycle.py`,
`controllers/payment_controller.py`, `models/credential.py`,
`models/appointment_business.py`, `models/native_payment_guards.py`,
main `models/appointment_booking.py`, `__manifest__.py`, ACL CSV,
`DEPLOYMENT.md`, `tools/odoo_local_launcher.py` (+tests), pure-test files;
untracked: new service/model/controller/data/view/test files, `tests/`,
`tools/`, reports. Nothing staged or committed.

## 11. Next action requiring PO approval

Independent re-audit of this correction, then PO decision on §8. No DB
execution is authorized by this report.
