# WP2-E-5 — M4 Closure Record (Product Owner-Authorized Execution)

**Milestone:** M4 — Webhook/outbox/quarantine + native guards + payment truth transition (Gate 4 Authorization Package §8)
**Status:** `COMPLETE — PASS` (evidence below; documentation-only record, no separate commit authorized)
**Branch/HEAD at closure:** `main` @ `d3513e31ec016a9971241809f0a9248491ea4f03`

## Acceptance evidence (Gate 4 §8, M4 row)

Required: *"Security/negative/concurrency/crash tests; full guard suite normal/admin/superuser/cron/portal/ORM; existing regression preserved."*

| Run | Database | Selection | Result | Log |
|---|---|---|---|---|
| Run25 | `knk_abook_disposable_d3513e3_run25` | 8 Batch-1 webhook worker tests | PASS 8/8, exit 0 | `/Users/kanak/abook20-e2/logs/run25-odoo.log` |
| Run26 | `knk_abook_disposable_d3513e3_run26` | 7 new-coverage tests (webhook HTTP ×2, provider-pending verify, crash recovery, two-cursor claim, native done, native method create) | PASS 7/7, exit 0 | `logs/run26-odoo.log` |
| Run27 | `knk_abook_disposable_d3513e3_run27` | 44-test full M4 regression (lifecycle/http/concurrency/webhook/guard) + core device suite | PASS 44/44 + 18/18 core, exit 0 ×2 | `logs/run27-odoo.log` |

Pure suite: 176 tests OK (pre-Run25 static gate). All runs mock-only on the isolated PG 16.12 cluster (port 5434); Run22–Run24 failure evidence preserved untouched.

## What M4 delivered

- Asynchronous webhook processing: durable accept (200 = receipt committed) → bounded worker (`run_webhook_worker_once`, cron 1 min, batch 50) with lease claiming (`FOR UPDATE SKIP LOCKED`, owner + 120s expiry, reclaim after expiry), bounded retries (max 5 attempts, 60→3600s backoff), terminal conflict at cap.
- Lease ownership hardening: mandatory keyword-only owner, pre-processing lease re-verification, conditional owner/state-guarded SQL writes with rowcount checks, ORM cache invalidation after guarded writes.
- Flush consistency: transaction flush before raw-SQL claim SELECT and targeted lease-field flush after lease write (Run24 root cause).
- Crash recovery: abandoned/expired leases reclaimed and processed exactly once (two-cursor and crash tests, Run26).
- Webhook HTTP route integration tests (valid signature async accept, invalid signature 400/no retention) and provider-`pending` HTTP verify test (422 not-verifiable) — closing both accepted M3 limitations.
- Native guard evidence across creation/write/lineage/truth paths (see closure audit matrix); payment truth only via dedicated transition.

## Explicit deferrals (not M4 defects)

- M5: manual reconciliation completion/audit workflow, late/cancelled completion, final acceptance.
- E7-B: test-mode provider guarantees (webhook canonicalization, retry/rotation semantics) — **NOT STARTED**, separately authorized; online readiness remains fail-closed until then.
- M2 limitation A3b (install-time stored-version rejection: source/pure-verified only) remains as recorded in the M2 closure.

## Preservation

Run07–Run27 databases, data directories, logs and rendezvous evidence preserved; protected `abook20_e2_base` untouched. This record is documentation-only; Git staging/commit awaits separate explicit approval.
