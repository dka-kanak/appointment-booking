# WP2-E-5-G-1e-9 — Isolated E2 Full Regression Verification Report

**Date:** 2026-12-18  
**Repository:** `/Users/kanak/workspace/appointment-booking`  
**Branch:** `main`  
**Expected HEAD:** `6e7feb475d6a08d267d929f54250584adb0158ad`  
**Actual HEAD:** `6e7feb475d6a08d267d929f54250584adb0158ad`  
**Odoo module:** `knk_appointment_booking`  
**Authorized database:** `abook20_e2_base` on isolated PostgreSQL cluster port `5434`

**Final Verdict:** **`PASS — ISOLATED REGRESSION VERIFIED`**

---

## 1. Repository Baseline

| Check | Result |
|---|---|
| Branch | `main` |
| HEAD | `6e7feb475d6a08d267d929f54250584adb0158ad` (matches expected) |
| `git diff --check` | Clean (exit code `0`) |
| Modified tracked files | 18 (pre-existing, preserved) |
| Untracked files | 5 (pre-existing, preserved) |

### `git status --short` at baseline

```text
 M docs/API_SPECIFICATION.md
 M docs/DEVELOPMENT_PLAN.md
 M docs/PRD.md
 M odoo/knk_appointment_booking/controllers/booking_controller.py
 M odoo/knk_appointment_booking/controllers/business_controller.py
 M odoo/knk_appointment_booking/controllers/service_controller.py
 M odoo/knk_appointment_booking/models/appointment_booking.py
 M odoo/knk_appointment_booking/models/appointment_business.py
 M odoo/knk_appointment_booking/models/appointment_service.py
 M odoo/knk_appointment_booking/services/booking_service.py
 M odoo/knk_appointment_booking/tests/test_api_booking_controller.py
 M odoo/knk_appointment_booking/tests/test_api_device_notification_service.py
 M odoo/knk_appointment_booking/tests/test_api_public_read_controller.py
 M odoo/knk_appointment_booking/tests/test_api_res_config_settings.py
 M odoo/knk_appointment_booking/tests/test_appointment_availability.py
 M odoo/knk_appointment_booking/tests/test_appointment_concurrency.py
 M odoo/knk_appointment_booking/tests/test_booking_idempotency.py
 M odoo/knk_appointment_booking/tests/test_booking_service.py
?? AUDIT_RECONCILIATION_G1e4F.md
?? AUDIT_REPORT_POSTGRESQL_E2_ISOLATION_RECOVERY.md
?? AUDIT_REPORT_WP2_E5_G1e.md
?? AUDIT_REPORT_WP2_E5_GROUP_D_TECHNICAL_VERIFICATION.md
?? docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md
```

All pre-existing modifications and untracked files were left untouched. No staging, commit, reset, stash, clean, or branch switch was performed.

---

## 2. PostgreSQL Pre-Test Identity

### Isolated E2 cluster

| Property | Verified Value |
|---|---|
| Process PID | `11066` (`PPID 1`) |
| Start time | Fri Dec 18 11:30:19 2026 |
| Binary | `/opt/homebrew/Cellar/postgresql@16/16.12/bin/postgres` |
| Version | PostgreSQL `16.12` (Homebrew) |
| Data directory | `/Users/kanak/abook20-e2/pgdata` (exact match) |
| Port | `5434` (exact match) |
| Unix socket | `/Users/kanak/abook20-e2/pgsocket` (exact match) |
| Listening address | `127.0.0.1:5434` (`lsof` verified) |
| `postmaster.pid` | PID `11066`, data dir `/Users/kanak/abook20-e2/pgdata`, port `5434`, socket `/Users/kanak/abook20-e2/pgsocket`, host `127.0.0.1`, status `ready` |
| Connection path | Host `/Users/kanak/abook20-e2/pgsocket`, port `5434`, user `kanak`, database `abook20_e2_base` |

Verified via direct `psql` connection exclusively to the isolated socket/port/database:

```text
current_database()              = abook20_e2_base
current_user                    = kanak
SHOW data_directory             = /Users/kanak/abook20-e2/pgdata
SHOW port                       = 5434
SHOW unix_socket_directories    = /Users/kanak/abook20-e2/pgsocket
knk_appointment_booking state   = installed
```

### Default cluster isolation

Verified through process and listener inspection only; **no connection to port `5432` was made**.

| Property | Verified Value |
|---|---|
| Process PID | `578` (`PPID 1`) |
| Start time | Fri Dec 18 10:21:19 2026 |
| Command / data directory | `/opt/homebrew/opt/postgresql@16/bin/postgres -D /opt/homebrew/var/postgresql@16` |
| Listening addresses | `[::1]:5432` and `127.0.0.1:5432` |
| Interaction by this task | None (inspection only; not stopped or restarted) |

---

## 3. Exact Commands Executed

### Common test invocation flags

- Python: `/Users/kanak/.pyenv/versions/3.12.2/bin/python` (Python `3.12.2`)
- Odoo source: `/Users/kanak/workspace/odoo/community/20.0`
- Addons path: `/Users/kanak/workspace/odoo/community/20.0/addons,/Users/kanak/workspace/odoo/community/20.0/odoo/addons,/Users/kanak/workspace/appointment-booking/odoo`
- Database connection: `--db_host=/Users/kanak/abook20-e2/pgsocket --db_port=5434 --db_user=kanak`
- Database filter: `--db-filter='^abook20_e2_base$'`
- Database: `-d abook20_e2_base`
- Data dir: `--data-dir=/Users/kanak/abook20-e2/data`
- HTTP port: `8079`
- Workers: `0`
- No `-i` or `-u` flags were used.

### D1 — Targeted booking and public-read controller tests

```bash
/Users/kanak/.pyenv/versions/3.12.2/bin/python \
  /Users/kanak/workspace/odoo/community/20.0/odoo-bin \
  --config=/dev/null \
  --addons-path=/Users/kanak/workspace/odoo/community/20.0/addons,/Users/kanak/workspace/odoo/community/20.0/odoo/addons,/Users/kanak/workspace/appointment-booking/odoo \
  --data-dir=/Users/kanak/abook20-e2/data \
  --db_host=/Users/kanak/abook20-e2/pgsocket \
  --db_port=5434 \
  --db_user=kanak \
  --db-filter='^abook20_e2_base$' \
  -d abook20_e2_base \
  --http-port=8079 \
  --workers=0 \
  --test-tags=/knk_appointment_booking:TestBookingController,/knk_appointment_booking:TestPublicReadController \
  --stop-after-init
```

Complete log: `/private/var/folders/x0/t1xwv7594bx4h6zjy5f22yth0000gn/T/opencode/g1e9_targeted.log`

Startup log evidence of isolated connection:

```text
odoo: database: kanak@/Users/kanak/abook20-e2/pgsocket:5434
odoo.service.server: HTTP service running on 127.0.0.1:8079
```

### D2 — Full module suite

```bash
/Users/kanak/.pyenv/versions/3.12.2/bin/python \
  /Users/kanak/workspace/odoo/community/20.0/odoo-bin \
  --config=/dev/null \
  --addons-path=/Users/kanak/workspace/odoo/community/20.0/addons,/Users/kanak/workspace/odoo/community/20.0/odoo/addons,/Users/kanak/workspace/appointment-booking/odoo \
  --data-dir=/Users/kanak/abook20-e2/data \
  --db_host=/Users/kanak/abook20-e2/pgsocket \
  --db_port=5434 \
  --db_user=kanak \
  --db-filter='^abook20_e2_base$' \
  -d abook20_e2_base \
  --http-port=8079 \
  --workers=0 \
  --test-tags=/knk_appointment_booking \
  --stop-after-init
```

Complete log: `/private/var/folders/x0/t1xwv7594bx4h6zjy5f22yth0000gn/T/opencode/g1e9_full.log`

Startup log evidence of isolated connection:

```text
odoo: database: kanak@/Users/kanak/abook20-e2/pgsocket:5434
odoo.service.server: HTTP service running on 127.0.0.1:8079
```

### D3 — Concurrency verification

No separate concurrency invocation was required because the full `--test-tags=/knk_appointment_booking` run executed the real concurrency class in place (16/16 tests). See Section 6.

---

## 4. Targeted Test Results (D1)

Exact tags were discovered from source: the test files contain standard Odoo test classes with no custom `@tagged` decorators, so class tags were used.

| Test Class | Tests | Passed | Failed | Errors | Skipped |
|---|---:|---:|---:|---:|---:|
| `TestBookingController` (`test_api_booking_controller.py`) | 91 | 91 | 0 | 0 | 0 |
| `TestPublicReadController` (`test_api_public_read_controller.py`) | 32 | 32 | 0 | 0 | 0 |
| **Total** | **123** | **123** | **0** | **0** | **0** |

- Exit code: `0`
- Odoo result line: `0 failed, 0 error(s) of 123 tests when loading database 'abook20_e2_base'`
- Duration: `5.30s` post-tests (wall-clock `7.206s`; `8,002` queries)

---

## 5. Full Module Test Results (D2)

| Suite | Tests | Passed | Failed | Errors | Skipped |
|---|---:|---:|---:|---:|---:|
| `knk_appointment_booking` module tests | 793 | 793 | 0 | 0 | 0 |
| Web JS tests selected by Odoo (`WebSuite.test_unit_desktop`, `MobileWebSuite.test_unit_mobile`) | 2 | 2 | 0 | 0 | 0 |
| **Total** | **795** | **795** | **0** | **0** | **0** |

- Exit code: `0`
- Odoo result line: `0 failed, 0 error(s) of 795 tests when loading database 'abook20_e2_base'`
- Duration: `43.70s` post-tests (wall-clock `45.134s`; `35,911` queries)
- Complete test logs captured at `/private/var/folders/x0/t1xwv7594bx4h6zjy5f22yth0000gn/T/opencode/g1e9_full.log`.
- No test was silently skipped. Three conditional `skipTest` guards exist in source for unavailable demo currency/country data, but none triggered during this run.

---

## 6. Concurrency Test Results (D3)

**Confirmed:** the full module run executed the real PostgreSQL transaction/concurrency tests.

- Exact class: `odoo.addons.knk_appointment_booking.tests.test_appointment_concurrency.TestAppointmentConcurrency`
- Tests executed inside the full run: **16**
- Passed: **16**
- Failed: **0**; Errors: **0**; Skipped: **0**
- No additional overlapping concurrency-only run was performed.

The class uses real subprocesses and independent PostgreSQL connections, verifies blocking via `pg_stat_activity`, and was confirmed to inherit the isolated connection configuration: the parsed test config resolves `db_host='/Users/kanak/abook20-e2/pgsocket'`, `db_port=5434` (int), `db_user='kanak'`, and the child script embeds those values explicitly.

Tests executed (all passed):

```text
TestAppointmentConcurrency.test_any_staff_rechecks_and_uses_least_loaded_staff
TestAppointmentConcurrency.test_cancellation_races_with_competing_reservation
TestAppointmentConcurrency.test_competing_online_customers_one_hold_then_expired_rebooking
TestAppointmentConcurrency.test_concurrent_mark_as_paid_preserves_original_audit
TestAppointmentConcurrency.test_different_staff_same_time_both_succeed
TestAppointmentConcurrency.test_failed_online_creation_rolls_back_claim_hold_outbox_before_competitor
TestAppointmentConcurrency.test_failed_reschedule_preserves_original_booking
TestAppointmentConcurrency.test_online_hold_blocks_pay_at_business_competitor_same_slot
TestAppointmentConcurrency.test_opposite_multi_staff_inputs_use_deterministic_lock_order
TestAppointmentConcurrency.test_partially_overlapping_slots_only_one_succeeds
TestAppointmentConcurrency.test_reschedule_races_with_reservation_without_losing_original
TestAppointmentConcurrency.test_rollback_releases_staff_lock_and_removes_booking
TestAppointmentConcurrency.test_same_staff_same_slot_only_one_reservation_succeeds
TestAppointmentConcurrency.test_separate_businesses_do_not_conflict_or_cross_select
TestAppointmentConcurrency.test_simultaneous_same_key_online_paid_replay_single_hold_outbox
TestAppointmentConcurrency.test_simultaneous_same_key_replays_one_committed_booking
```

---

## 7. Failure Analysis

Not applicable: **0 failures, 0 errors, 0 skips** in both targeted and full runs.

Note: the full log contains expected `ERROR`-level `odoo.sql_db: bad query` messages produced deliberately by negative tests (e.g., constraint violations, access denials, invalid writes). These were caught by the tests and did not produce test failures or errors; the authoritative Odoo result line reports `0 failed, 0 error(s) of 795 tests`.

No source code was modified to achieve the passing result. No provider calls or Razorpay credentials were used.

---

## 8. PostgreSQL Post-Test Identity

| Check | Post-Test Result |
|---|---|
| Isolated cluster PID | Still `11066` (same start time, Dec 18 11:30:19 2026) |
| Isolated `postmaster.pid` | Unchanged; data dir `/Users/kanak/abook20-e2/pgdata`, port `5434`, socket `/Users/kanak/abook20-e2/pgsocket` |
| Isolated listener | Still `127.0.0.1:5434` |
| Target DB identity | `abook20_e2_base`, user `kanak`, data dir `/Users/kanak/abook20-e2/pgdata`, port `5434`, socket `/Users/kanak/abook20-e2/pgsocket` |
| Module state | `knk_appointment_booking = installed` |
| Default cluster PID | Still `578` (same start time, Dec 18 10:21:19 2026) |
| Default cluster data dir | Still `/opt/homebrew/var/postgresql@16` |
| Default cluster listeners | Still `[::1]:5432` and `127.0.0.1:5432`; untouched |
| PostgreSQL stopped/restarted? | No |

---

## 9. Git Preservation and Diff Check

- Branch remains `main`; HEAD remains `6e7feb475d6a08d267d929f54250584adb0158ad`.
- `git status --short` after testing was identical to the baseline: 18 pre-existing modified files and 5 pre-existing untracked files.
- `git diff --check` returned exit code `0` (no whitespace errors).
- No existing source or documentation files were modified by this task.
- The only file created by this task is the required, previously non-existent report `AUDIT_REPORT_G1E9_ISOLATED_REGRESSION.md` (untracked; no existing reports were overwritten).

---

## 10. Comparison with Previous 795-Test Report

| Item | Previous G-1e-5 Report | This G-1e-9 Verification |
|---|---|---|
| Targeted tests | 123 passed | **123 passed** (91 + 32) |
| Full module tests | 795 passed | **795 passed** (793 module + 2 web JS) |
| Failures / Errors / Skips | 0 / 0 / 0 | **0 / 0 / 0** |
| Concurrency tests | Reported passing (later source has 16; prior full log shows 16) | **16/16 executed inside full run and passed** |
| Database runtime target | Accidentally default cluster `127.0.0.1:5432` | **Verified isolated socket `/Users/kanak/abook20-e2/pgsocket` port `5434`** |
| Database name | `abook20_e2_base` on default cluster | **`abook20_e2_base` on isolated E2 cluster** |
| Evidence validity | Invalid environment evidence (per G-1e-6 finding) | **Valid isolated-cluster regression evidence** |

Test counts and pass status match the previous 795-test baseline exactly, now established with verified isolated PostgreSQL execution. Durations differed due to runtime variance (targeted `5.30s` vs prior `8.11s` post-tests; full `43.70s` vs prior `58.65s` post-tests), with near-identical query totals.

---

## 11. Final Verdict

**`PASS — ISOLATED REGRESSION VERIFIED`**

- D1 targeted suite: **123/123 passed**, 0 failed, 0 errors, 0 skipped.
- D2 full module suite: **795/795 passed**, 0 failed, 0 errors, 0 skipped.
- D3 concurrency: **16/16 genuine PostgreSQL concurrency tests passed** within the full run, against the isolated cluster.
- Both test logs confirm connections to `kanak@/Users/kanak/abook20-e2/pgsocket:5434` and database `abook20_e2_base`.
- Isolated cluster and default cluster identities remained unchanged before and after testing; default cluster was never connected to.
- Repository source and documentation were not modified by this task; all pre-existing working-tree changes were preserved.
