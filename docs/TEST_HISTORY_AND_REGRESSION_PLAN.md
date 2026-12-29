# Test History and Regression Plan

**Status:** UPDATED (Stage 12C.1 cleanup output). Historical entries marked
`REPORTED` where they come from repository execution reports but were not
independently re-executed in this audit. Marked `NOT YET RUN` where
verification against the new master database is pending.

## 1. Source of record

- Repository: `/Users/kanak/workspace/appointment-booking`
- Branch: `main`
- HEAD (at audit time): `d3513e31ec016a9971241809f0a9248491ea4f03`
- PostgreSQL cluster: isolated 5434, PGDATA
  `/Users/kanak/abook20-e2/pgdata`
- Databases present at audit time: `abook20_e2` (retained temporary fallback),
  `abook20_e2_base` (protected). All 40 disposable databases and their
  filestores were removed in Stage 12B. Obsolete runNN-data folders and
  orphaned seed/launcher scripts removed in Stage 12C.1.
- Authoritative documents: `docs/PRD.md`, `docs/API_SPECIFICATION.md`,
  `docs/DEVELOPMENT_PLAN.md`

## 2. Completed stages and test batches (historical)

The following entries are drawn from repository audit/completion reports.
`REPORTED` = count/outcome stated in a repository report, not independently
re-executed in this audit. `UNVERIFIED` = no repository report confirms the
count/outcome. `NOT YET RUN` = verification against `abook20_e2_master`
pending (database does not yet exist).

| Stage / batch | Report file | Tests executed | Outcome | Status |
|---|---|---|---|---|
| Stage 11E backend | User-provided (Stage 12C.1) | 877 backend tests | Reported PASS | REPORTED (not re-executed) |
| Stage 11O Flutter | User-provided (Stage 12C.1) | 129 Flutter tests | Reported PASS | REPORTED (not re-executed) |
| C1-R0 (first correction round) | `WP2-E-5_M3_C1_R1_INTERRUPTED_WORK_AUDIT.md` | pure + launcher tests | Pass; not corrected | UNVERIFIED |
| Independent re-audit (C1-R0) | `WP2-E-5_M3_C1_INDEPENDENT_REAUDIT.md` | C1 correction review | FAIL — not safe | UNVERIFIED |
| C1-R1 test completion | `WP2-E-5_M3_C1_R1_TEST_COMPLETION_REPORT.md` | C1 methods | `skipTest` only; partial | UNVERIFIED |
| G-1e-9 isolated regression | `AUDIT_REPORT_G1E9_ISOLATED_REGRESSION.md`; `WP2-E-5_G1E_COMPLETION_AND_GROUP_D_IMPLEMENTATION_ROADMAP.md` | targeted 123/123; full 795/795; concurrency 16/16 | Pass on isolated `abook20_e2_base`/5434 | REPORTED (historical, against old DB) |
| Payment lifecycle | `WP2-E-5_PAYMENT_LIFECYCLE_COMPLETION_REPORT.md` | payment tests | — | UNVERIFIED |
| Gate 3 evidence closure | `WP2-E-5_M0_GATE_3_EVIDENCE_CLOSURE_PACKAGE.md` | — | — | UNVERIFIED |
| Gate 4 authorization | `WP2-E-5_GATE_4_IMPLEMENTATION_AUTHORIZATION_PACKAGE.md` | — | — | UNVERIFIED |
| WP2-E-5 M3 closure | `WP2-E-5_M3_CLOSURE_RECORD.md` | — | — | UNVERIFIED |
| WP2-E-5 M4 closure | `WP2-E-5_M4_CLOSURE_RECORD.md` | — | — | UNVERIFIED |

Historical reported counts (Stage 11E: 877; Stage 11O: 129; G-1e-9: 123/123,
795/795, concurrency 16/16) are recorded exactly as stated in the source
reports. They are NOT independently verified by this audit and were run
against the previous database environment (`abook20_e2` / `abook20_e2_base`),
not against `abook20_e2_master`.

## 3. Tests already executed (inventory, not results)

Backend (Odoo 20, under `odoo/`):
- `knk_appointment_booking/tests/` — 29 test modules:
  API controllers (auth, booking, device, image, keyring, notification, OTP,
  public read, rate limit, refresh token, res config, session service),
  appointment (answer, availability, booking, business, concurrency, question,
  service, staff), booking (idempotency, service), mark_as_paid.
- `knk_appointment_booking_payment/pure_tests/` — 12 pure test modules
  (ACL, C1-R1 harness, catalog validators, encryption, install preflight,
  native security, payment lifecycle, rotation, routing, source guards,
  verification).
- `knk_appointment_booking_payment/tests/` — 3 integration modules
  (payment HTTP, payment lifecycle integration, security integration).
- `tools/test_odoo_local_launcher.py` — launcher test.

Mobile (Flutter, under `mobile/test/`):
- 9 Dart test modules: authenticated image provider, bearer header, category
  widget, image resolution, onboarding navigation, session resilience,
  session store, stabilization, widget test.
- Platform runner tests: `macos/RunnerTests/RunnerTests.swift`,
  `ios/RunnerTests/RunnerTests.swift`.

## 4. Backend test results

Stage 11E reported 877 backend tests (historical, from user-provided record;
not independently re-executed in this audit). G-1e-9 isolated regression
reported 795/795 full + 123/123 targeted + concurrency 16/16 on
`abook20_e2_base`/port 5434 (historical, against old DB). All backend results
against `abook20_e2_master` are `NOT YET RUN` (master does not yet exist).

## 5. Flutter test results

Stage 11O reported 129 Flutter tests (historical, from user-provided record;
not independently re-executed in this audit). All Flutter results against
the new master environment are `NOT YET RUN`.

## 6. Physical-device verification

No physical-device verification records found in the repository. Marked
`UNVERIFIED`.

## 7. API verification

API controller test modules exist (see section 3) but no API verification
report with counts/outcomes is present beyond the historical Stage 11E and
G-1e-9 reports. Marked `REPORTED` (historical) / `NOT YET RUN` (new master).

## 8. Category verification

`mobile/test/category_widget_test.dart` exists; no category verification
report with counts/outcomes is present beyond Stage 11O. Marked
`REPORTED` (historical) / `NOT YET RUN` (new master).

## 9. Booking verification

Booking test modules exist (`test_appointment_booking.py`,
`test_booking_service.py`, `test_booking_idempotency.py`, `test_mark_as_paid.py`)
but no booking verification report with counts/outcomes is present beyond the
historical Stage 11E and G-1e-9 reports. Marked `REPORTED` (historical) /
`NOT YET RUN` (new master).

## 10. Concurrency discrepancy — investigation

**Finding:** There is NO actual contradiction between the two apparently
conflicting reports; they refer to two different test suites:

- **16/16 passed** — Refers to `TestAppointmentConcurrency` (16 booking
  concurrency tests) executed inside the full isolated regression run
  (`--test-tags=/knk_appointment_booking`) on `abook20_e2_base`/port 5434.
  Evidence: `AUDIT_REPORT_G1E9_ISOLATED_REGRESSION.md` (§6, line ~172),
  `WP2-E-5_G1E_COMPLETION_AND_GROUP_D_IMPLEMENTATION_ROADMAP.md` (line ~56),
  `docs/m5_progress.md` (Run30: 16/16). These are genuine PostgreSQL
  concurrency tests using real subprocesses/independent connections.

- **skipTest** — Refers to the C1-R1 concurrency HARNESS work, which is a
  SEPARATE effort (payment/recovery-cursor concurrency, bypassing Odoo's
  `TransactionCase` cursor substitution for independent committed fixtures).
  Evidence: `WP2-E-5_M3_C1_R1_TEST_COMPLETION_REPORT.md` ("No race test or
  cleanup harness was added. The existing two C1 methods still only call
  `skipTest`.") and `WP2-E-5_M3_C1_R1_INTERRUPTED_WORK_AUDIT.md` (C1-R1
  work NOT STARTED).

**Conclusion:** The 16/16 `TestAppointmentConcurrency` booking-concurrency
suite is settled prior evidence on the old DB. The C1-R1 payment/recovery
concurrency harness is NOT STARTED (skipTest). These are different test
domains; no data was invented or overwritten. Both remain `NOT YET RUN`
against `abook20_e2_master`.

**Minor count note:** `AUDIT_RECONCILIATION_G1e4F.md` references "15
concurrency tests" as a subset of the 784 unique full-suite tests, while
other reports reference "16/16". The 16 figure is the one consistently tied
to `TestAppointmentConcurrency` execution evidence; the 15 figure appears to
be a reconciliation/counting artifact. Both are historical and not
independently verified here.

## 11. Known deviations and unresolved issues

- C1-R1 correction NOT STARTED (interrupted-work audit).
- C1-R1 payment/recovery concurrency harness: `skipTest` only; no race test
  or cleanup harness added.
- No harness exists that bypasses Odoo `TransactionCase` cursor substitution
  for independent committed fixtures (test completion report).
- No physical-device verification records.
- Disposable databases and filestores removed in Stage 12B; obsolete
  runNN-data folders and orphaned seed/launcher scripts removed in Stage
  12C.1. Any test or seed script referencing a deleted disposable DB is now
  orphaned (scripts already removed).
- All historical test results were run against `abook20_e2` /
  `abook20_e2_base`, NOT against `abook20_e2_master`.

## 12. Tests that must not be unnecessarily repeated

Reusable regression suites that remain valid against the new master database
(`abook20_e2_master`) once it is created:
- All API contract tests (`test_api_*`).
- Auth/session tests (`test_api_auth_*`, `test_api_session_service.py`).
- Business/service/category/staff tests.
- Booking/cancellation/idempotency tests.
- Payment lifecycle and security tests.
- Flutter widget/repository/model tests.
- `TestAppointmentConcurrency` (16 booking-concurrency tests).

Do not delete these (Stage 12H restriction).

## 13. Tests that must be rerun after relevant code changes

All backend and mobile tests must be rerun after:
- Creation of `abook20_e2_master` and `abook20_e2_test`.
- Any schema or seed-data change to the master.
- Any Odoo model/controller change.
- Any payment or security guard change.

## 14. Tests not yet verified against the new master database

ALL tests are `NOT YET RUN` against `abook20_e2_master`, because that
database does not exist yet (Stage 12C/12D does not create it). Full
verification is required after master creation and seeding, including
re-execution of the historically reported 877 backend and 129 Flutter tests.

## 15. Regression plan (proposed)

1. Create `abook20_e2_master` from an approved seed (Stage 12D, pending PO
   approval).
2. Clone master to `abook20_e2_test`.
3. Run the full backend regression suite against `abook20_e2_test`.
4. Run the Flutter test suite.
5. Record pass/fail counts in this document (replace `REPORTED`/`UNVERIFIED`
   entries with independently verified results).
6. On destructive tests, reset `abook20_e2_test` from a fresh master clone.
