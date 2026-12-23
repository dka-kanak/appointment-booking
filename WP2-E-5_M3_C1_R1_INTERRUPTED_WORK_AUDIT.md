# WP2-E-5 — M3 C1-R1 Interrupted Work Recovery Audit

## Verdict

**`INTERRUPTED WORK AUDIT COMPLETE — SAFE TO PLAN NEXT STEP`**

The interrupted C1-R1 agent produced only C1-R0 (first correction round) work
— not C1-R1 work. No file in the working tree contains any C1-R1 change (no
fresh READ COMMITTED cursor, no recovery-cursor visibility fix, no mid-method
synchronization hook, no recovery-branch instrumentation, no complete fixture
cleanup). Every C1-R1 requirement is `NOT STARTED`. The C1-R0 state that IS
present is the exact state already independently re-audited and failed by
`WP2-E-5_M3_C1_INDEPENDENT_REAUDIT.md` (FAIL — C1 CORRECTION NOT SAFE due to
REPEATABLE READ snapshot invisibility). That state compiles, all pure/launcher
tests pass, and nothing regressed further; it is simply **not corrected**.
Therefore the partial state is internally consistent and safe to sit on
(indistinguishable from the re-audited C1-R0 baseline) and the next step is to
plan and implement the C1-R1 correction — it is not an unexpected/unreviewed
partial edit requiring repair.

This audit is read-only. No implementation/test files were modified.

---

## 1. Actual branch and HEAD

- Branch: `main`
- HEAD: `d3513e31ec016a9971241809f0a9248491ea4f03` (`feat: add appointment Razorpay payment foundation`)
- No staged changes (`git diff --cached --stat` empty).

## 2. Starting and ending Git status

Recorded before inspection and re-issued after the read-only audit; **identical**
both times (only this report added, untracked).

### `git status --short` (tracked modifications)

```
 M docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md
 M odoo/knk_appointment_booking/models/appointment_booking.py
 M odoo/knk_appointment_booking_payment/DEPLOYMENT.md
 M odoo/knk_appointment_booking_payment/__manifest__.py
 M odoo/knk_appointment_booking_payment/controllers/__init__.py
 M odoo/knk_appointment_booking_payment/models/__init__.py
 M odoo/knk_appointment_booking_payment/models/appointment_business.py
 M odoo/knk_appointment_booking_payment/models/credential.py
 M odoo/knk_appointment_booking_payment/models/hooks.py
 M odoo/knk_appointment_booking_payment/models/native_payment_guards.py
 M odoo/knk_appointment_booking_payment/pure_tests/test_catalog_validators.py
 M odoo/knk_appointment_booking_payment/pure_tests/test_source_guards.py
 M odoo/knk_appointment_booking_payment/security/ir.access.csv
 M odoo/knk_appointment_booking_payment/services/__init__.py
 M odoo/knk_appointment_booking_payment/services/native_security.py
?? .kilo/
?? .venv-odoo20/
?? WP2-E-5_GATE_4_IMPLEMENTATION_AUTHORIZATION_PACKAGE.md
?? WP2-E-5_M3_C1_CONCURRENCY_CORRECTION_REPORT.md
?? WP2-E-5_M3_C1_CORRECTION_REPORT.md
?? WP2-E-5_M3_C1_INDEPENDENT_REAUDIT.md
?? WP2-E-5_M3_CORRECTION_COMPLETION_AND_REAUDIT_REPORT.md
?? WP2-E-5_M3_INDEPENDENT_AUDIT_AND_DB_APPROVAL_REVIEW.md
?? WP2-E-5_M3_POST_CORRECTION_INDEPENDENT_REAUDIT.md
?? WP2-E-5_PAYMENT_LIFECYCLE_COMPLETION_REPORT.md
?? odoo/knk_appointment_booking_payment/controllers/payment_controller.py
?? odoo/knk_appointment_booking_payment/controllers/webhook_controller.py
?? odoo/knk_appointment_booking_payment/data/payment_sequence.xml
?? odoo/knk_appointment_booking_payment/models/payment_intent.py
?? odoo/knk_appointment_booking_payment/pure_tests/test_payment_lifecycle.py
?? odoo/knk_appointment_booking_payment/services/payment_lifecycle.py
?? odoo/knk_appointment_booking_payment/services/provider_adapter.py
?? odoo/knk_appointment_booking_payment/tests/
?? odoo/knk_appointment_booking_payment/views/payment_intent_views.xml
?? tools/
```

### `git diff --stat` (tracked files only)

```
 docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md |  69 ++++++++--
 odoo/knk_appointment_booking/models/appointment_booking.py | 93 ++++++++++++++
 odoo/knk_appointment_booking_payment/DEPLOYMENT.md |  28 +++++
 odoo/knk_appointment_booking_payment/__manifest__.py |   2 +
 odoo/knk_appointment_booking_payment/controllers/__init__.py | 2 +
 odoo/knk_appointment_booking_payment/models/__init__.py | 1 +
 odoo/knk_appointment_booking_payment/models/appointment_business.py | 52 ++++++++
 odoo/knk_appointment_booking_payment/models/credential.py | 139 ++++++++++++++++++++-
 odoo/knk_appointment_booking_payment/models/hooks.py |  36 +++---
 odoo/knk_appointment_booking_payment/models/native_payment_guards.py | 42 +++++++
 odoo/knk_appointment_booking_payment/pure_tests/test_catalog_validators.py | 64 ++++++++++
 odoo/knk_appointment_booking_payment/pure_tests/test_source_guards.py | 15 ++-
 odoo/knk_appointment_booking_payment/security/ir.access.csv | 3 +
 odoo/knk_appointment_booking_payment/services/__init__.py | 1 +
 odoo/knk_appointment_booking_payment/services/native_security.py | 54 ++++++++
 15 files changed, 567 insertions(+), 34 deletions(-)
```

Untracked files (expanded): the above untracked entries; `.venv-odoo20/`
expands to the Python virtualenv, `.kilo/` to one plan file, `tests/` to
`__init__.py`, `test_payment_http.py`, `test_payment_lifecycle_integration.py`,
`test_security_integration.py`; `tools/` to `odoo_local_launcher.py`,
`test_odoo_local_launcher.py`.

### Ending Git status

Re-checked after all inspection/test execution: byte-identical to the above,
plus the newly created `WP2-E-5_M3_C1_R1_INTERRUPTED_WORK_AUDIT.md`
(untracked, this report). No staging.

## 3. All modified and untracked files

See §2. Tracked modifications are all pre-existing H5.2/M3/H5.4 work
(authorization package, decision doc, provider/credential/security/native
guards). Untracked paths fall into four groups:

- **Virtualenv / tooling**: `.venv-odoo20/`, `.kilo/`, `tools/`.
- **Predating C1-R0 (H5.2–H5.4 accumulation)**: `payment_intent.py`,
  `payment_lifecycle.py`, `provider_adapter.py`, `payment_controller.py`,
  `webhook_controller.py`, `payment_sequence.xml`, `payment_intent_views.xml`,
  `tests/` (all four), `pure_tests/test_payment_lifecycle.py`.
- **Phase reports (pre-C1 and C1-R0)**: `WP2-E-5_GATE_4_*`,
  `WP2-E-5_PAYMENT_LIFECYCLE_COMPLETION_REPORT.md`,
  `WP2-E-5_M3_INDEPENDENT_AUDIT_AND_DB_APPROVAL_REVIEW.md`,
  `WP2-E-5_M3_CORRECTION_COMPLETION_AND_REAUDIT_REPORT.md`,
  `WP2-E-5_M3_POST_CORRECTION_INDEPENDENT_REAUDIT.md`,
  `WP2-E-5_M3_C1_CONCURRENCY_CORRECTION_REPORT.md`,
  `WP2-E-5_M3_C1_INDEPENDENT_REAUDIT.md`, `WP2-E-5_M3_C1_CORRECTION_REPORT.md`.
- **This audit report** (new): `WP2-E-5_M3_C1_R1_INTERRUPTED_WORK_AUDIT.md`.

## 4. Which changes belong to the interrupted C1-R1 task

**None were found.** Evidence that no C1-R1-specific edit landed:

- Timestamps (all on 2026-12-22): the C1-R0 implementation files carry the
  C1-R0 write times — `payment_lifecycle.py` 15:55:32,
  `test_payment_lifecycle_integration.py` 15:56:02,
  `test_payment_lifecycle.py` 16:04:03,
  `WP2-E-5_M3_C1_CONCURRENCY_CORRECTION_REPORT.md` 15:56:13 (C1-R0 report),
  `WP2-E-5_M3_C1_INDEPENDENT_REAUDIT.md` 15:58:55 (C1-R0 re-audit FAIL),
  `payment_intent.py` 16:01:00, `WP2-E-5_M3_C1_CORRECTION_REPORT.md` 16:05:04
  (a second C1-R0-style completion report, after the FAIL re-audit).
  The last tool artifacts are `__pycache__` from 16:04–16:05 (a pure-test run
  and `py_compile`). No source file has a post-16:05 mtime, i.e. nothing was
  written in the interrupted C1-R1 session.
- No file matches `C1-R1` / `C1 R1` (grep over `.md` and `.py`).
- No `R1` report exists (`WP2-E-5_M3_C1_R1_CORRECTION_REPORT.md` absent).
- Defect-signature grep across the four C1 files for
  `READ COMMITTED|READ_COMMITTED|SET TRANSACTION|pool.cursor|_refetch_winner|UniqueViolation|threading|Barrier|hook`
  returns **only** the pre-existing C1-R0 artifacts:
  `_refetch_winner_rc` at `payment_intent.py:205` (still on the **ORIGINAL**
  `self.env` cursor, not a fresh cursor), `UniqueViolation` catch at
  `payment_intent.py:327`, `threading.Barrier(2)` at
  `test_payment_lifecycle_integration.py:391` (a Barrier **before**
  `initiate_for_booking`, not between lookup and insert). No sync hook in
  `payment_intent.py` or `provider_adapter.py`; no instrumentation.

## 5. Which changes predate the task

Everything in the working tree predates C1-R1:

- All **tracked modifications** — pre-existing H5.2/M3 authored changes (not
  the interrupted session).
- Untracked product files (`payment_intent.py`, `payment_lifecycle.py`,
  `payment_controller.py`, `webhook_controller.py`, `provider_adapter.py`,
  views/sequence, `tests/`, `pure_tests/test_payment_lifecycle.py`) — authored
  across H5.2–H5.4 and last touched by the **C1-R0** correction round
  (15:50–16:05), which is the failed state the re-audit examined.
- The C1-R0 reports including `WP2-E-5_M3_C1_CORRECTION_REPORT.md` at 16:05:04.
  This report asserts `C1 COMPLETE` and describes the same recovery-after-
  RR-snapshot design that `WP2-E-5_M3_C1_INDEPENDENT_REAUDIT.md` (15:58:55)
  failed; it is a C1-R0 document, not C1-R1 work. (Its mtime only slightly
  post-dates the 16:01 `payment_intent.py` edit, so that edit is C1-R0
  polish — e.g. docstring wording — not a C1-R1 correction; the source still
  contains no fresh cursor.)

## 6. Requirement-by-requirement completion matrix

Requirements from the C1-R1 prompt (minor prompt items are paraphrased; each
maps to a line of `WP2-E-5_M3_C1_INDEPENDENT_REAUDIT.md` §11 and the audit
focus list). Coverage split: **Impl** (source implementation) / **Test** (test
coverage).

| # | C1-R1 requirement | Impl | Test | Basis |
|---|---|---|---|---|
| 1 | Fresh cursor from `self.pool`/registry for winner re-fetch | **NOT STARTED (C1-R1)** / pre-existing C1-R0 code | n/a | `payment_intent.py:220` `cr = self.pool.cursor()` exists but is the **C1-R0** method (see §4/§7); the C1-R1 prompt's fresh-cursor fix was not implemented. It uses the ORM panel registry pool and swallows setup errors (defect §7.1). |
| 2 | Explicit `READ COMMITTED` isolation on the recovery cursor before its first query | **PARTIAL / NOT STARTED (pre-existing)** | n/a | `payment_intent.py:222` `cr.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")` exists — but this is C1-R0 code the independent re-audit judged **FAIL**; it is wrapped in a `try/except Exception: return None`, so any failure silently falls back to `None` → re-raise original `UniqueViolation` (500). No C1-R1 change. |
| 3 | Recovery only after the intended savepoint rollback | **COMPLETE (pre-existing)** | pre-existing | `payment_intent.py:314` `with self.env.cr.savepoint():` wraps create; `except UniqueViolation:` at 327 is the only recovery trigger. Correct structure, unchanged by C1-R1. |
| 4 | Recovery cursor's DB/transaction lifecycle correct (rollback + close in finally) | **PARTIAL** | n/a | `finally: cr.close()` at 233–237 calls Odoo `Cursor.close()` (rollback + release). Correct. But **the `except Exception: return None` at 231–232 swallows real failures** (e.g. wrong DB, permission, syntax) as "no winner" — a defect the re-audit did not flag but C1-R1 must not carry forward. |
| 5 | Original request transaction remains safe after recovery | **COMPLETE (pre-existing)** | n/a | Savepoint rollback occurs before recovery; recovery uses a separate cursor; original `env.cr` is untouched. No C1-R1 change. |
| 6 | Winner booking/fingerprint comparison (replay vs 409) | **COMPLETE (pre-existing)** | pre-existing | `payment_intent.py:341–349` compares `winner_fingerprint`/`winner_booking_id`, emits `IDEMPOTENCY_CONFLICT` or `IDEMPOTENCY_IN_PROGRESS`. This is C1-R0 logic (frozen; matches API_SPEC §1/§7.1). |
| 7 | Winner rollback cannot cause wrong response | **COMPLETE (pre-existing)** | n/a | If winner rolls back, loser's insert succeeds (no UniqueViolation → recovery never runs). `_refetch_winner_rc` returning `None` → re-raise is only for genuinely unrelated violations. Unchanged. |
| 8 | Concurrent winner readable without privilege escalation (`sudo`) | **COMPLETE (pre-existing)** | n/a | Recovery SELECT is plain raw SQL on `customer_id`, `initiate_key`, identity columns only, no `sudo` needed, customer-scoped namespace. Unchanged. |
| 9 | Provider dispatch cannot happen twice | **COMPLETE (pre-existing)** | pre-existing | Loser returns before `adapter.create_order` (dispatch at 365); `_customer_initiate_key_uniq` index serializes. Unchanged. |
| 10 | Recovery branch instrumentation (outcome codes / winner=created, loser=409-from-recovery) | **NOT STARTED** | **NOT STARTED** | No instrumentation in `payment_intent.py`; `initiate_for_booking` returns no branch tag; concurrency test asserts only `{ok, domain}` kinds and one order, not that the loser traversed the recovery branch. |
| 11 | Deterministic mid-method synchronization hook (between prior-lookup and insert), **test-only** | **NOT STARTED** | **NOT STARTED** | No hook/event in `payment_intent.py` or `provider_adapter.py`; test Barrier is before `initiate_for_booking` (`test_payment_lifecycle_integration.py:400`), exactly the "would not catch §5" flaw the re-audit identified. |
| 12 | Concurrency test asserts loser actually traversed UniqueViolation recovery | **NOT STARTED** | **NOT STARTED** | As above — no such assertion. |
| 13 | Fixture tracking + complete cleanup (users/partner/company/calendar/staff/service/provider/credential/route) | **PARTIAL** | **PARTIAL** | `tearDownClass` (334–358) deletes intents, transactions, bookings, business only; users (`h56conc_manager`), customer partner, calendar, staff, service, provider, credential, route are **left behind** — exactly the incomplete cleanup the re-audit §7 found. No C1-R1 change. |
| 14 | Winner commit/rollback tests (explicit) | **NOT STARTED** | **NOT STARTED** | No test exercises winner-rollback or winner-commit deterministically. |
| 15 | Cleanup failure-atomicity + residue assertions | **NOT STARTED** | **NOT STARTED** | `tearDownClass` has no `finally` residue assertions; no `try/finally` around the concurrency assertions. |

Note on requirement 1: `payment_intent.py:220` already reads `self.pool.cursor()`,
which the re-audit's §11(1) wording ("open a fresh cursor from the registry")
describes. That line is **C1-R0 code that the re-audit validated as the required
fix approach but then the re-audit FAILED the overall C1 because the isolation
fix was not effective in situ** — the re-audit's §11 is *prescriptive of C1-R1*,
and line 220 is the pre-C1-R1 attempt. Because no C1-R1 edit exists, the
requirement is `NOT STARTED` for C1-R1. The critical C1-R1 unresolved item is
the **hidden `except Exception: return None`** that makes a failed isolation
`SET` indistinguishable from "no winner", plus the missing test
instrumentation/synchronization/cleanup.

## 7. Source-level defects or incomplete code

1. **C1-R0 recovery hides its own failures (defect, pre-C1-R1).**
   `payment_intent.py:231–232`:
   ```python
   except Exception:
       return None
   ```
   If `SET TRANSACTION ISOLATION LEVEL READ COMMITTED` (or the SELECT) raises
   for any reason (wrong pool/database, permission, psycopg error), the
   recovery silently returns `None` and the caller re-raises the original
   `UniqueViolation` — the exact 500 the correction was supposed to eliminate.
   The docstring at 217–218 documents "Any failure returns None", so this is
   deliberate but observationally identical to "no winner". C1-R1 should
   distinguish "cursor/isolation setup failed" from "no row found" (log and/or
   re-raise, or fail closed with a documented code) and not swallow silently.

2. **C1-R0 concurrency test does not prove the recovery branch was entered**
   (`test_payment_lifecycle_integration.py:383–429`). Barrier at 391 is before
   `initiate_for_booking`; both workers can fully serialize → loser never hits
   `UniqueViolation` → recovery branch untested. This is precisely re-audit §7
   and the C1-R1 requirement set (items 10–12, 14). No change.

3. **Incomplete fixture cleanup** (re-audit §7; `tearDownClass` 334–358 leaves
   manager user, customer partner, calendar, staff, service, provider,
   credential, route). Requirement 13; no C1-R1 change.

4. **Redundant `_customer_initiate_key_uniq` query in `_refetch_winner_rc` (minor, pre-existing)**
   The recovery SELECT matches `(customer_id, initiate_key)` field values
   without an explicit company (multi-company) restriction; it is
   customer-scoped and identity-columns-only, so the namespace is bounded, but
   it relies on the stored related `customer_id` column being current. No
   C1-R1 change.

5. **`IDEMPOTENCY_IN_PROGRESS` branch returns a 409 for same-booking race**
   (`payment_intent.py:346–349`). Matches API_SPEC §1.10/§7.1 ("only when
   existing state cannot safely be returned"), so not a defect; noted as frozen
   behavior preserved by C1-R1.

6. **No syntax/import regressions.** `py_compile` clean on the six relevant
   files (see §8).

No other source-level defect related to C1-R1 was found in the files read
(`payment_intent.py` lines 1–480, `payment_lifecycle.py` full,
`payment_controller.py` full, `test_payment_lifecycle_integration.py` 1–459,
`test_payment_lifecycle.py` tail). The wider C1-R0 fixes are unchanged and
already independently reviewed.

## 8. Tests implemented versus tests executed

### Implemented (present in working tree)

- `pure_tests/test_payment_lifecycle.py` (14 tests): `test_replay_token_for_state`,
  `test_customer_key_unique_index_and_race_recovery_wired` (source-string
  assertions only), `test_initiate_http_status_mapping`, plus existing cases.
- `tests/test_payment_lifecycle_integration.py`:
  - `TestPaymentInitiateConcurrency.test_concurrent_cross_booking_same_key_exactly_one_intent`
    (written, NOT executed; requires DB/upgrade).
  - `TestNullKeyAndUnrelatedIntegrity.test_null_initiate_keys_coexist`,
    `…test_unrelated_integrity_error_not_converted` (written, NOT executed).
  - Existing `TestPaymentLifecycleIntegration` suite (DB-backed, NOT executed here).

**None of the C1-R1 tests (instrumentation, mid-method hook, winner
commit/rollback, residue assertions) exist.**

### Executed in this audit (read-only-safe only)

| Suite | Result |
|---|---|
| `py_compile` on `payment_intent.py`, `payment_lifecycle.py`, `test_payment_lifecycle_integration.py`, `test_payment_lifecycle.py`, `payment_controller.py`, `provider_adapter.py` | clean |
| 10 pure-test files in `pure_tests/` (`test_acl_submission`, `test_catalog_validators`, `test_encryption`, `test_install_preflight`, `test_native_security`, `test_payment_lifecycle`, `test_rotation`, `test_routing`, `test_source_guards`, `test_verification`) | **all OK** (sizes: 8, 6, 19, 4, 17, 14, 24, 5, 18, 11) |
| `tools/test_odoo_local_launcher.py` | **23/23 OK** |

### Not executed (prohibited)

All DB-backed tests (`TransactionCase`/`HttpCase`): the concurrency test, null-key
and unrelated-integrity tests, and all integration/http/security tests. No
PostgreSQL connection, no Odoo startup/registry, no module upgrade. The C1-R1
behavior (fresh-cursor RR→RC visibility, recovery branch entry, cleanup) remains
`UNVERIFIED — DB EVIDENCE REQUIRED`.

## 9. Fixture cleanup assessment

- `TestPaymentInitiateConcurrency.tearDownClass` deletes only: intents for the
  customer, their `payment_transaction` rows (raw SQL), `appointment_booking`
  for the business, and `appointment_business`. Commits cleanup on separate
  cursors.
- **Not cleaned (committed synthetic residue per run):** manager user
  (`h56conc_manager`), customer `res.partner`, `resource.calendar`, `appointment_staff`,
  `appointment_service`, `payment.provider`, `appointment.razorpay.credential`,
  and any webhook route. In a shared dev DB these accumulate; in an isolated
  DB they are inert but unbounded.
- Cleanup is **not failure-atomic**: assertions in the test run inside `try`
  blocks only for worker exceptions; a hard thread hang/timeout can bypass
  residue checks (threads joined with `timeout=120`, no post-condition
  assertion on thread liveness). No `finally` residue assertions.
- This is the re-audit §7 finding; C1-R1 cleanup work is **NOT STARTED**.

## 10. Any unsafe partial implementation

**No unsafe partial C1-R1 implementation exists** (zero C1-R1 edits). The
pre-existing C1-R0 state is the already-audited FAIL state, not a new hazard:

- It cannot silently corrupt data: the unique index is valid; the failure mode
  is a re-raised `UniqueViolation` (HTTP 500) rather than a wrong success.
- No provider double-dispatch, no privilege escalation, no lock-order inversion,
  no new `sudo`, no secret exposure.
- The one latent risk is defect §7(1): the silently swallowed `except Exception`
  could mask a misconfigured isolation statement as a generic 500; this is
  pre-C1-R1 (documented) and must be addressed in the C1-R1 implementation, not
  treated as a new regression.

Because nothing was half-written, there is no partially-applied edit to repair.

## 11. Exact remaining work

All C1-R1 items from §6, none started:

1. **Recovery visibility fix + hardening** (`models/payment_intent.py`,
   `_refetch_winner_rc`): use a genuine fresh cursor, ensure READ COMMITTED is
   effective before the first query, and stop swallowing setup failures as
   "no winner" (distinguish failure from empty result; keep re-raise of
   unrelated `UniqueViolation`). Preserve lock order, no `sudo`, identity-column
   SELECT only, rollback+close in `finally`.
2. **Test-only mid-method synchronization hook** (in `initiate_for_booking`
   or adapter seam) so both transactions pass the prior lookup before insert.
   Must be inert/non-production (guarded by test flag/env) or injected.
3. **Recovery-branch instrumentation** (outcome tag: winner `created`,
   loser `IDEMPOTENCY_CONFLICT`/`IDEMPOTENCY_IN_PROGRESS` via recovery) and
   assertion in the concurrency test that the loser traversed it.
4. **Deterministic winner commit/rollback tests**.
5. **Complete fixture tracking + cleanup** in `tearDownClass` (users, partner,
   company, calendar, staff, service, provider, credential, route) and
   residue assertions, failure-atomic.
6. Re-run pure suite/launcher after edits; write
   `WP2-E-5_M3_C1_R1_CORRECTION_REPORT.md`.

## 12. Recommended smallest next implementation task

**Bounded C1-R1 correction in `models/payment_intent.py` `_refetch_winner_rc`
only**: make the fresh recovery cursor's READ COMMITTED isolation effective and
stop `except Exception: return None` from masking setup failures (distinguish
"empty winner" from "recovery infrastructure failed"), preserving all lock
order/security and the existing booking+fingerprint decision. Then, in a
separate test commit, add the test-only mid-method hook + recovery-branch
instrumentation + full cleanup, and only after an independent re-audit present
the §17 DB package. Do **not** run any DB/upgrade against the current FAIL
recovery code. Do not authorize §17 in this audit.

## 13. Explicit safety statement

No PostgreSQL connection or SQL was executed. No Odoo startup/registry
initialization, no module install/upgrade, no `TransactionCase`/`HttpCase`, no
database concurrency test, no provider/network call. No Git mutation of any
kind occurred: no reset, restore, revert, stash, clean, checkout, branch switch,
stage, or commit. Only read-only Git/source inspection, `py_compile`, the pure
Python test files, and the launcher unit tests were executed; the only file
written is this audit report. No implementation or test file was modified.
