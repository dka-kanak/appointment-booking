# WP2-E-5 — M3 Closure Record (Product Owner Decision)

**Milestone:** M3 — Durable intent, immutable binding, API foundations (Gate 4 Authorization Package §8)
**Status:** `CLOSED — WITH LIMITATIONS` (Product Owner decision)
**Branch/HEAD at closure:** `main` @ `d3513e31ec016a9971241809f0a9248491ea4f03`
**Documentation-only record.** No production code, tests, databases, or prior evidence were changed by this closure. Git staging/commit of this record awaits separate explicit approval.

## Decision

The Product Owner approves closure of M3 with the two explicitly accepted coverage limitations below. These limitations are recorded as accepted risk/coverage gaps, **not** as passed tests.

## Acceptance evidence (Gate 4 §8, M3 row)

M3 acceptance evidence required by Gate 4 §8: *"Structural/unit/integration/concurrency tests on isolated DB; no auto second order; no native `done` truth."*

| Evidence | Result | Location |
|---|---|---|
| M3-A lifecycle/API runtime acceptance | PASS — 22/22 selected tests, one invocation, exit 0 | Run14: DB `knk_abook_disposable_d3513e3_run14`; `/Users/kanak/abook20-e2/logs/run14-odoo.log` (`0 failed, 0 error(s) of 22 tests`) |
| M3-B concurrency runtime acceptance | PASS — same-booking replay + cross-booking conflict with recovery evidence | Run18: `logs/run18-odoo.log` (`0 failed … of 2 tests`); reconfirmed in Run19 |
| M3-C HTTP verify acceptance (7 tests) | PASS — auth/strict-body, success+replay, tamper-422, binding-409, cross-customer/unknown-404, fail-closed 202, late-success reconcile | Run19: `logs/run19-odoo.log` (`0 failed, 0 error(s) of 31 tests`) |
| Selected M3 regression (31 selectors, one invocation) | PASS — 31/31, exit 0 | Run19 (same log) |
| Pure suite | 174 tests OK (static gate before Run19) | Pre-Run19 static verification |
| Independent final audit | PASS WITH LIMITATIONS | M3 Final Independent Closure Audit (read-only, this record's basis) |

Key guarantees thereby evidenced: durable intent state machine; idempotency (same-key replay, different-key conflicts, concurrent cross-booking recovery via fresh-cursor refetch); immutable binding via `UNIQUE(provider_code, provider_payment_id)` and related indexes; mock timeout/lost-response → `outcome_unknown` with no second provider order; native `done` alone never marks paid (transition only via dedicated booking transition after signature + provider verification); webhook durable acceptance/dedup/quarantine foundations; lock order staff → booking → intent → transaction; mock-only provider behavior (no live calls).

## Accepted limitations (explicit)

1. **No dedicated provider-status `pending` HTTP verify test.** Service classification returns not-verifiable for pending provider evidence (fail-closed by inspection), but no HTTP- or service-level test exercises a mock `pending` fetch outcome. Accepted coverage limitation — not claimed as tested.
2. **Webhook HTTP route has no dedicated HTTP integration coverage.** Webhook acceptance/dedup/quarantine are tested at service/model level (`accept_verified`); the `POST /payments/webhook/…` route itself was not exercised over HTTP. Accepted coverage limitation — not claimed as tested. (Provider header/canonicalization guarantees are in any case M5/E7-B.)

## Deferred work (not M3 defects)

- **M2 limitation A3b** (install-time stored-credential key-version rejection): source/pure-test verified only; hooks are install-only in Odoo 20 (`odoo/modules/loading.py:175,238`), faithful DB exercise would require an artificially pre-seeded schema. M2 stands `CLOSED — WITH LIMITATION A3b`.
- **M4:** webhook lease/retry workers and cron, crash re-drive, full native-guard suite, payment-truth hardening (Gate 4 §8 M4 row).
- **M5/E7-B:** reconciliation completion/audit, provider-guarantee verification, authorized test-mode E2E. **E7-B remains NOT STARTED**; online readiness remains fail-closed until then.
- Mobile stages (iOS Rollout 1 / Android Rollout 2 per PRD §21) remain future, separately approved work.

## Evidence preservation

Run07–Run19 databases, data directories, logs (incl. `run14/run18/run19-odoo.log`), and rendezvous artifacts are preserved untouched. Protected database `abook20_e2_base` untouched. This closure record modifies no evidence and no historical run records.

## Next step

M4 planning/authorization is a separate Product Owner decision. This record does not authorize M4, M5, E7-B, mobile work, production operations, or any Git commit.
