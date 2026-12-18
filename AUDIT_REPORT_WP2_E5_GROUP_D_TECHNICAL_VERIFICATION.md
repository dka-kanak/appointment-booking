# WP2-E-5 G-1e-6 — Group D Technical Verification and Database-Safety Reconciliation

**Date:** 2026-12-18  
**Task:** WP2-E-5-G-1e-6 (read-only verification)  
**Repository:** `/Users/kanak/workspace/appointment-booking`  
**Branch / HEAD:** `main` / `6e7feb475d6a08d267d929f54250584adb0158ad`  
**Mode:** Read-only. No source, documentation, Odoo-source, dependency, or database changes; no tests or migrations were run. The only file created by this task is this report.

> **Important scope note:** This report is evidence for Gate 3 review. Creating or reviewing this report does not itself mark Gate 3 passed and does not grant Gate 4.

---

## 1. Repository Baseline

### 1.1 Git baseline

The working tree already contained uncommitted work before G-1e-6 and remains preserved:

- **18 modified tracked files** (3 docs, 3 controllers, 3 models, 1 service, 8 test files), `4110` insertions and `270` deletions in total versus HEAD.
- **3 untracked files** (all pre-existing):
  - `AUDIT_RECONCILIATION_G1e4F.md`
  - `AUDIT_REPORT_WP2_E5_G1e.md`
  - `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md`
- G-1e-6 added only this report. No stage, commit, push, reset, rebase, merge, stash, clean, branch switch, or dependency change was performed.

Modified tracked files present at baseline:

- Docs: `docs/PRD.md`, `docs/API_SPECIFICATION.md`, `docs/DEVELOPMENT_PLAN.md`
- Controllers: `odoo/knk_appointment_booking/controllers/booking_controller.py`, `business_controller.py`, `service_controller.py`
- Models: `odoo/knk_appointment_booking/models/appointment_booking.py`, `appointment_business.py`, `appointment_service.py`
- Services: `odoo/knk_appointment_booking/services/booking_service.py`
- Tests: `test_api_booking_controller.py`, `test_api_device_notification_service.py`, `test_api_public_read_controller.py`, `test_api_res_config_settings.py`, `test_appointment_availability.py`, `test_appointment_concurrency.py`, `test_booking_idempotency.py`, `test_booking_service.py`

### 1.2 Module baseline (verified from source and DB metadata)

- Module: `odoo/knk_appointment_booking`, version `20.0.1.0.2`.
- `__manifest__.py:22-26` depends only on `base`, `resource`, and `mail`. It does **not** depend on `payment` or `payment_razorpay`.
- Controllers present: auth, business, category, service, staff, availability, booking, device, notification. There are **no payment controllers and no `/api/v1/payments/*` or `/payments/webhook/*` routes**.
- No payment models, payment services, payment ACLs, payment crons, payment intent/binding/quarantine/reconciliation models exist in the module. `models/` contains appointment business/service/staff/booking/availability/question/answer/auth/device/notification/idempotency/rate-limit models only.
- Payment-adjacent foundation that does exist:
  - Business flags `payment_pay_at_business_enabled` (default `True`) and `payment_online_enabled` (default `False`) in `models/appointment_business.py:133-140`.
  - Fail-closed stubs `_is_razorpay_configured()` and `_is_razorpay_test_mode_verified()` both return `False` (`models/appointment_business.py:147-167`); `_is_online_payment_ready()` requires both (`169-180`).
  - Effective options are exactly `online`, `pay_at_business` in that order, with online available only when enabled, ready, and allowed by the service (`models/appointment_business.py:142-145,182-232`).
  - Booking payment fields/status values and hold default range (`models/appointment_booking.py:75-78,228-256,297-341`).
  - Controlled Mark as Paid transition (`models/appointment_booking.py:700-823`).
  - Internal cancellation/reschedule policy (`services/booking_service.py:51-74,574-696`).
  - Notification delivery outbox (`models/appointment_notification_delivery.py`, `services/appointment_notification_delivery_service.py`).

### 1.3 Prior-report reliability warning

The existing untracked report `AUDIT_REPORT_WP2_E5_G1e.md` was **not modified**. Its claims are not relied upon here where they conflict with source or runtime evidence. In particular:

- It claims tests/logs ran on port `5434`/`abook20_e2`; the intended isolated cluster was shut down and the running cluster is on port `5432` (Section 2).
- It reports D4–D16 as implemented and cites payment-intent fields, `provider_payment_id` uniqueness, webhook route/signature handling, quarantine models, a `payment_service.py`, and a `payment` manifest dependency. Source inspection found none of those implementations: the manifest has no `payment` dependency and there are no payment models/controllers/services/ACLs/crons.
- It reports D19 native payment paths as partly guarded; no appointment-specific guards or hooks exist.

This report treats the source and observed database/process state as authoritative.

---

## 2. Database Safety Findings

### 2.1 Intended isolated E2 environment is shut down

Read-only checks of `/Users/kanak/abook20-e2`:

- `/Users/kanak/abook20-e2/conf/odoo-e2.conf` configures:
  - `db_host = /Users/kanak/abook20-e2/pgsocket`
  - `db_port = 5434`
  - `db_name = abook20_e2`
  - `dbfilter = ^abook20_e2$`
  - addons path including `/Users/kanak/workspace/appointment-booking/odoo`
- `/Users/kanak/abook20-e2/pgdata/PG_VERSION` is `16`.
- `pg_controldata /Users/kanak/abook20-e2/pgdata` reports **`Database cluster state: shut down`**.
- No `/Users/kanak/abook20-e2/pgdata/postmaster.pid` exists.
- `/Users/kanak/abook20-e2/pgsocket` is empty.
- No process is listening on TCP `5434`.
- `/Users/kanak/abook20-e2/logs/postgresql-e2.log` records:
  - `2026-12-18 01:24:19.968 IST ... received smart shutdown request`
  - `2026-12-18 01:24:20.082 IST ... database system is shut down`

### 2.2 Actual running PostgreSQL cluster is the default Homebrew cluster on 5432

Read-only process/socket/catalog checks:

- Running server: PID `578`, command `/opt/homebrew/opt/postgresql@16/bin/postgres -D /opt/homebrew/var/postgresql@16`, started `Fri Dec 18 10:21:19 2026`.
- Listening sockets: `127.0.0.1:5432` and `[::1]:5432`; Unix socket `/tmp/.s.PGSQL.5432`.
- `brew services list` shows `postgresql@16` started as the user LaunchAgent.
- Databases observed in this 5432 cluster (from a read-only `pg_database` query):
  - `abook20_e2_base`
  - `abook20_test`
  - `abook20_test_isolated_20261214`
  - `cpi_uat_ws`
  - `knk_hallview_throw1`
  - `knk_i9`
  - `knk_p1_throwaway`
  - `postgres`
  - `v18_cpi`
  - `v18_kanakinfo_live`
  - `v18_live_cpi`
  - `v19_geomarkleting_demo`
  - `v20_ai_img_video`
  - `v20_book_16dec`
- `abook20_e2_base` metadata query (read-only) showed:
  - `knk_appointment_booking`: installed, version `20.0.1.0.2`
  - `payment`: uninstalled
  - `payment_custom`: uninstalled
  - `payment_razorpay`: uninstalled

### 2.3 Protected-database exposure in the running cluster

The policy-protected database names present in the 5432 cluster are: `cpi_uat_ws`, `knk_hallview_throw1`, `knk_i9`, `v18_cpi`, `v18_kanakinfo_live`, `v19_geomarkleting_demo`, and `v20_ai_img_video`.

The remaining protected names from the policy list (`knk_showbook_baseline`, `knk_showbook_live_h`, `knk_showbook_live_qa`, `knk_showbook_pytest`, `showbook_demo_recording`, `v20_book_01`) were not present in this cluster's observed database list.

G-1e-6 performed no writes, no migrations, no upgrades, no drop/recreate, no database-backed tests, and no connections to the protected databases' business tables. Only read-only catalog/process/control-data inspection and a read-only module-state query on `abook20_e2_base` were used. No database server was started or stopped.

### 2.4 Test-run discrepancy (must not be minimized)

The prior G-1e-5 test execution occurred around **2026-12-18 05:24 UTC / 10:54 IST**, after:

- the isolated E2 cluster shut down at **01:24 IST**, and
- the default Homebrew cluster started at **10:21 IST**.

`abook20_e2_base` is the only installed copy of `knk_appointment_booking` observed in the running cluster. Therefore, the prior G-1e-5 test results cannot be represented as execution against the intended isolated E2 cluster `abook20_e2` on port `5434`; the available runtime evidence points to the default 5432 cluster (`abook20_e2_base`) instead. No recent G-1e-5 test log was found in the inspected `/Users/kanak/abook20-e2/logs` directory (latest Odoo E2 log is dated Dec 17 23:38, and PostgreSQL E2 log ends at the 01:24 shutdown). G-1e-6 did not rerun tests to resolve this.

**Database-safety conclusion:** the running database topology is not the approved isolated E2 topology, protected databases share the running cluster, and prior test evidence was executed in this mixed environment after the isolated cluster was down. This is a Gate 3 evidence/blocker item, not a reason to claim isolated verification.

---

## 3. D1–D20 Decision Matrix

Classification legend used below:

- **IMPLEMENTED AND VERIFIED** — matching source exists and repository tests directly exercise the decision; this is source/test verification, not a Gate 3 isolated-runtime pass.
- **PARTIALLY IMPLEMENTED** — a meaningful booking-side or unrelated foundation exists, but the decision's required end-to-end behavior is incomplete.
- **DESIGN ONLY** — approved policy/contract/design is documented, but no payment-specific implementation path was found.
- **NOT IMPLEMENTED** — the required behavior/guard is absent while a relevant native or source path remains unguarded/conflicting.
- **BLOCKED** — cannot be completed/verified without another gate or external evidence.
- **UNVERIFIED** — runtime/provider guarantee not established by source.

| ID | Classification | Evidence and assessment |
|---|---|---|
| **D1** | **PARTIALLY IMPLEMENTED** | Four independent gates are documented in `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md:14-23` and observed in governance: Gate 1 approved, Gate 2 explicitly PO-approved earlier in the engagement record, Gate 3 not passed, Gate 4 not granted. However, repository docs still state Gate 2 is `PENDING` (`docs/API_SPECIFICATION.md:3,137,949`; `docs/PRD.md:1796`; `docs/DEVELOPMENT_PLAN.md:304,332,336`). Docs were not edited in this read-only task. |
| **D2** | **IMPLEMENTED AND VERIFIED** | `pending_payment` is cancellable by customers with mandatory reason and idempotent repeat (`services/booking_service.py:63-74,630-696`); cancellation clears hold metadata only and does not change `payment_status` or call a refund (682-688). Covered by `test_booking_service.py:217-269,910`, `test_api_booking_controller.py:1099-1263`, and cancellation concurrency test `test_appointment_concurrency.py:1004`. No provider/refund integration exists. |
| **D3** | **IMPLEMENTED AND VERIFIED** | Reschedule policy sets `pending_payment: None` (`services/booking_service.py:51-62,574-627`); model reschedulable statuses exclude it (`models/appointment_booking.py:120-122`). Covered by `test_booking_service.py:285,1000` and `test_api_booking_controller.py:1263`. |
| **D4** | **PARTIALLY IMPLEMENTED** | Booking-side hold expiry/non-auto-confirm foundation exists: expired `pending_payment` stops blocking availability (`models/appointment_availability.py:287-302`), `hold_active` is derived without changing status (`controllers/booking_controller.py:128-135,175-184`). However, there is no late verified-payment path, manual reconciliation action/model, verified-evidence recording, or reconciliation audit. No payment success can currently be recorded against a booking. |
| **D5** | **PARTIALLY IMPLEMENTED** | Cancellation leaves booking `cancelled` and has no reopen/reclaim path (`services/booking_service.py:641-696`). However, there is no payment/provider identifier binding or late-success handler, so the required preservation of verified payment truth/evidence and immutable provider binding against the original booking is not implemented. |
| **D6** | **DESIGN ONLY** | Permission/immutable-binding/append-only-audit rules are approved in `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md:65` and PRD/API docs. No reconciliation model, service, controller action, ACL, or append-only audit evidence exists in the module. `security/ir.access.csv` has no payment/reconciliation models. |
| **D7** | **NOT IMPLEMENTED** | Native Odoo payment fully supports manual and partial capture: `payment.provider.capture_manually` and `support_manual_capture` (`full_only`/`partial`), `payment.transaction.action_capture`, `_capture`, and `payment.capture.wizard`. The appointment module has no payment dependency, no custom capture path, and no guard to disable manual/partial capture. Provider account capture configuration remains **UNVERIFIED**. |
| **D8** | **DESIGN ONLY** | Approved durable payment-intent state machine (`intent_persisted`, `dispatch_not_started`, `provider_request_in_progress`, `outcome_unknown`, `provider_order_bound`, `known_failed_no_order`) is documented in decision/PRD/API text. No intent model, fields, state transitions, dispatch marker, or `outcome_unknown` handling exists in source. |
| **D9** | **DESIGN ONLY** | `UNIQUE(provider_code, provider_payment_id)` immutable binding is documented only. No appointment binding model/constraint exists. Native `payment.transaction` only uniquely constrains `reference` (`payment_transaction.py:175`); `provider_reference` has no uniqueness or appointment-binding constraint (`63-65`). Provider global uniqueness remains **UNVERIFIED**. |
| **D10** | **DESIGN ONLY** | Fail-closed zero-result/negative-result policy is documented, but there is no provider lookup, pagination, or reconciliation implementation. Provider negative-result/order-lookup semantics remain **UNVERIFIED**. |
| **D11** | **DESIGN ONLY** | No appointment webhook controller exists; the route list contains no `/payments/webhook/...`. No opaque per-business route token, raw-body signature verification, business/account/environment mapping, or no-fallback-secret code exists. Stock Razorpay has only a fixed global route `/payment/razorpay/webhook` (`payment_razorpay/controllers/main.py:17,58-84`). |
| **D12** | **DESIGN ONLY** | No durable webhook acceptance, receipt, dedup, conflict, quarantine, lease, or retry-worker model/controller exists. Notification delivery outbox has lease/dedup mechanics but is notification-specific, not a payment webhook receiver or payment outbox. |
| **D13** | **DESIGN ONLY** | No quarantine models, size/count limits, admission rate limits, retention policies, or cleanup jobs exist. `data/ir_cron.xml` schedules only auth cleanup and notification reminder/delivery processing. |
| **D14** | **DESIGN ONLY** | Business model deliberately stores no Razorpay credentials (`models/appointment_business.py:127-132`) and predicates fail closed. No encrypted per-business/environment credential storage, rotation/overlap, or emergency revocation exists. |
| **D15** | **PARTIALLY IMPLEMENTED** | Negative constraint is satisfied: manifest does not depend on `payment`/`payment_razorpay`, and `payment`/`payment_razorpay` are uninstalled in `abook20_e2_base`. However, there is no `appointment_razorpay` provider code, no custom integration, and no verified business-aware native-framework reuse. |
| **D16** | **DESIGN ONLY** | `/payments/initiate` and `/payments/verify` endpoints do not exist, so payment API idempotency/conflict/one-owner/outcome-unknown behavior is absent. The module's existing 24-hour booking-create idempotency (`appointment.idempotency.request`, booking service) is booking-specific and not payment idempotency. |
| **D17** | **IMPLEMENTED AND VERIFIED** | `pending_payment` remains a status; no expired status exists (`models/appointment_booking.py:128-145`). `hold_active` and `hold_expires_at` are exposed in Booking DTOs (`controllers/booking_controller.py:129-160,174-209`) and hold expiry releases availability without status change (`models/appointment_availability.py:287-302`). Covered by `test_api_booking_controller.py:1577,1771,1797,1830,1844` and `test_appointment_booking.py:588`. |
| **D18** | **PARTIALLY IMPLEMENTED** | Custom booking flow is partially aligned: `_lock_staff_rows` orders staff IDs and uses `SELECT ... FOR UPDATE` plus a no-op `write_date` update for REPEATABLE READ snapshot semantics (`models/appointment_availability.py:244-282`); reservation locks staff before inserting/updating booking (`models/appointment_booking.py:866-925`); reschedule/cancel lock staff then modify booking. Mark as Paid locks only the booking row (`models/appointment_booking.py:753-823`). There is no payment transaction lock path, no cross-domain payment outbox, no native transaction-first guard, and no inventory/tests proving all mutation paths. |
| **D19** | **NOT IMPLEMENTED** | No native payment framework hooks, business-aware guards, or isolation exist. Native paths support manual confirmation (`action_confirm` → `_set_done`), capture/partial capture, refunds, validation, post-processing cron, portal/checkout routes, and generic `_post_process`; no appointment booking is consulted or protected. Mark as Paid is a separate Pay-at-Business operation and does not satisfy native online-payment guarding. |
| **D20** | **PARTIALLY IMPLEMENTED** | D1–D20 are reconciled into PRD/API/Development Plan and Group D historical status is recorded as executed read-only `READY WITH CONDITIONS — NOT PASSED` (e.g., `docs/PRD.md:1490,1617,1796`; `docs/DEVELOPMENT_PLAN.md:330,343,350`). But repo gate tables still say Gate 2 `PENDING` contrary to the explicit PO approval in the engagement record, and the pre-existing untracked audit report contains unsupported implementation/port claims. Docs/reports were left untouched in this read-only task. |

**Matrix result:** no D6–D16 or D19 payment-security capability is implemented; D4/D5/D15/D18/D20 are partial booking/negative-constraint foundations; D2/D3/D17 are implemented and verified at source/test level; D1 governance is partially reconciled in repository documentation.

---

## 4. Odoo 20 Native Payment Engine Findings

Source inspected read-only under `/Users/kanak/workspace/odoo/community/20.0/addons/payment` and `/Users/kanak/workspace/odoo/community/20.0/addons/payment_razorpay`. Native `payment` and `payment_razorpay` are uninstalled in `abook20_e2_base`; no provider calls were made.

### 4.1 Provider model

- `payment.provider` (`models/payment_provider.py`) has `code` selection extended by provider modules (`32-38`), `is_live` (`39-44`), `is_published` (`45-50`), `active` (`51`), payment methods (`57-73`), `support_manual_capture` (`full_only`/`partial`, `95-99`), `capture_manually` (`125-129`), and `company_id` pointing to `res.company` (`130-136`), not `appointment.business`.
- Provider lookup `_get_provider_domain` returns only `[("code", "=", provider_code)]` (`1191-1200`) — provider-code-only, with no appointment-business isolation.
- `_find_available_providers` filters installed/module state, company hierarchy, published status, partner country, currency, min/max amount, tokenization, and express checkout (`671-790`). It has no appointment-business or per-business merchant-account filter.
- Native ACLs for `payment.provider`, `payment.method`, `payment.transaction`, and `payment.data` are `base.group_system` plus company-scoped rules (`security/ir.access.csv:4-13`), not appointment-business-scoped manager rules. `payment.capture.wizard` is `base.group_user` with a creator rule (`2-3`).

### 4.2 Transaction model and lifecycle

- `payment.transaction` fields include `provider_id`/related `provider_code`, `company_id` related from provider, `payment_method_id`, `reference` with `unique(reference)` (`models/payment_transaction.py:40-175`), non-unique `provider_reference` (`63-65`), `amount`, `currency_id`, `state` (`draft`, `pending`, `authorized`, `done`, `cancel`, `error`), `is_live`, `operation`, `source_transaction_id`/child transactions, and `is_post_processed`.
- Direct `write()` is blocked unless context `payment_safe_write=True` (`301-310`). State setters enforce allowed source states (`1123-1208`).
- Manual actions bypass or supplement provider flow:
  - `action_confirm` manually sets `done` through `_set_done` and triggers `_try_post_process` (`473-485`).
  - `action_capture` opens `payment.capture.wizard` when any provider supports partial capture, otherwise calls `_capture()` (`373-400`). `_capture` creates a child transaction and sends a capture request (`756-790`).
  - `action_refund` and `_refund` exist (`426-445,828-850`); void also exists (`402-424,792-814`).
- `_record(payment_data)` persists a `payment.data` row and triggers the processing cron (`948-963`). `payment.data._cron_process` locks transactions/data, processes payloads, deletes successful rows, and leaves errored rows for manual intervention (`models/payment_data.py:39-120`). This is an internal pending-payload queue, not a durable business-aware webhook receipt/quarantine.
- `_post_process_with_lock` locks transactions, calls `_post_process()` only on unlocked/unprocessed rows, and the generic `_post_process()` merely sets `is_post_processed = True` (`1350-1378`). Business modules are expected to override it; the appointment module contains no override.
- `_try_post_process` protects the caller with a savepoint and triggers `payment.post_processing_cron` on failure (`1326-1348`). Native crons run processing/post-processing as root (`data/ir_cron_data.xml`).

### 4.3 Portal and checkout exposure

- `payment` exposes public/portal routes including `/payment/pay`, `/payment/transaction`, `/payment/confirmation`, `/payment/status`, `/payment/process`, `/my/payment_method`, and token archive (`controllers/portal.py:26-36,301-445`; `controllers/payment_status.py:15-103`).
- `_create_transaction` validates access token, partner/token ownership, provider active/published, flow/method, and creates a sudoed transaction (`portal.py:334-445`). These checks are not appointment-business scoped.
- `/payment/process` invokes `_run_processing()` for the session-monitored transaction (`payment_status.py:71-81`), and `_run_processing` locks/triggers the processing cron (`payment_transaction.py:967-982`).

### 4.4 Stock `payment_razorpay`

- Defines provider code `razorpay` and plain `Char` credential fields (`razorpay_key_id`, `razorpay_key_secret`, `razorpay_webhook_secret`, OAuth fields) in `payment_razorpay/models/payment_provider.py:23-50`; secret fields use group visibility, not appointment-business-isolated encryption.
- Fixed webhook route `/payment/razorpay/webhook` and return route `/payment/razorpay/return` (`payment_razorpay/controllers/main.py:16-84`). Signature calculation uses the provider's key/webhook secret (`payment_provider.py:217-239`). It looks transactions up by `provider_code` and `reference` (`payment_transaction.py:912-946`), not by appointment business/account/environment.
- No per-business opaque route token, durable receipt/quarantine, conflict model, replay/lease worker, body-size/count limits, or retention policy exists. The webhook logs received payloads (`controllers/main.py:65-66`).
- Stock `payment_razorpay` is **not installed** and the appointment manifest does **not** depend on it, satisfying D15/A7's prohibition. It must not be used for appointment payments; native framework reuse still requires custom business-aware isolation and guards.

### 4.5 Engine compatibility conclusion

Native Odoo payment framework is usable only as a re-used engine with appointment-specific compatibility guards. Current gaps are not merely missing UI: provider lookup/company scope, transaction/booking binding, portal/public payment exposure, manual confirm/capture/partial capture/refund paths, post-processing cron hooks, ACLs, lock ordering, and durable outbox/reconciliation all require custom isolation and verification before D7–D19 can be satisfied.

---

## 5. Concurrency, Lock Order, and Outbox Findings

### 5.1 Existing booking-side lock order

- Booking-create idempotency claims and locks the idempotency request row first (`services/booking_service.py:411-436`), then creates the booking only inside the claimed customer/customer-scoped transaction (`461-559`).
- Reservation validates payment option before locking (`models/appointment_booking.py:849-864`), then resolves staff candidates and calls `_lock_staff_rows(candidates.ids)` (`866-869`).
- `_lock_staff_rows` sorts unique staff IDs ascending and executes parameterized `SELECT ... FOR UPDATE` (`models/appointment_availability.py:244-270`), then executes `UPDATE appointment_staff SET write_date = write_date` (`275-281`). The comment explains this creates a row version so waiters under Odoo's REPEATABLE READ get serialization failure/retry and can see bookings committed after their snapshot. This is an important correctness measure.
- After the staff lock and post-lock availability validation, reservation creates a draft booking and transitions it to `pending_payment` with hold expiry or to confirmed/pending-confirmation inside a savepoint (`models/appointment_booking.py:884-926`).
- Reschedule locks current and candidate staff together in ascending ID order (`models/appointment_booking.py:928-989`). Cancellation locks the staff row, invalidates/re-reads the privileged booking, rechecks policy, and writes cancellation/hold cleanup (`services/booking_service.py:666-696`).
- Mark as Paid authorizes, locks the booking row with `SELECT ... FOR UPDATE`, rechecks authorization/eligibility under lock, and writes idempotently (`models/appointment_booking.py:731-823`). It does not acquire staff locks; it does not touch any payment transaction.

Observed custom lock order is effectively **idempotency request → staff rows (ascending) → booking row/update**. No custom path acquires a payment transaction lock because no payment transaction is integrated.

### 5.2 Gaps against D18

- **No payment transaction lock/order exists.** The required `staff → booking → payment transaction` sequence has not been implemented or tested because the module does not depend on or integrate native `payment.transaction`.
- **Mark as Paid locks booking only**; any future payment transition that needs both staff and booking must preserve the global ordering and avoid acquiring staff while holding booking/transaction locks. Current code does not document or enforce a cross-model lock API.
- **Native transaction-first paths:** `_post_process_with_lock` and `payment.data._cron_process` acquire transaction/data row locks before any business hooks. If an appointment override were added that touched booking/staff inside `_post_process` or `_process`, it would acquire booking/staff while holding transaction locks, violating D18. No such override exists today; no guard prevents a future one.
- **No payment outbox/cross-domain handoff:** there is no durable payment operation/outbox to serialize provider I/O with booking confirmation/reconciliation or recover after crash.
- **No native-path inventory tests:** no tests currently execute appointment behavior through native confirm/capture/partial/portal/cron paths or check that transaction-first paths never acquire booking/staff locks.

### 5.3 Notification outbox — reusable pattern, not a payment outbox

`appointment.notification.delivery` is a notification-specific transactional outbox:

- Unique index on `(notification_id, channel)` (`models/appointment_notification_delivery.py:35-37`).
- Advisory transaction lock + dedup key on creation (`128-173`).
- Atomic `WITH candidate ... FOR UPDATE SKIP LOCKED UPDATE ... RETURNING` claim with `processing` state, lease owner, and expiry (`204-269`).
- `expected_owner` guards for finalization (`272-396`), retry/backoff and terminal failure, sanitized errors, no automatic deletion.
- Detached three-phase worker: claim+commit lease, provider/transport outside DB transaction, finalize in fresh cursor with ownership check (`services/appointment_notification_delivery_service.py:460-556`); bounded cron processing (`558-592`).
- Tests cover dedup, concurrent SKIP LOCKED claims, lease reclaim, worker-crash recovery, retry, and booking-commit outbox behavior (`test_api_device_notification_service.py:293-1261`, especially `501-567,691-879,1000,1261`).

This validates an architectural pattern, but it does **not** implement payment dedup, durable webhook acceptance/quarantine, settlement/refund IDs, intent dispatch markers, provider retries, or reconciliation. It cannot be cited as satisfying D8, D11–D13, or D18's payment outbox requirement.

### 5.4 Hold/cancellation race coverage

Existing source/tests cover active/expired `pending_payment` hold release, sequential expiry/rebooking, cancellation race with competing reservation, online hold blocking, mark-as-paid concurrency, idempotent replay, and rollback before competitor (`test_booking_service.py:524-560,775-1000,1149`; `test_appointment_concurrency.py:531,850-1004,1106-1245`). These validate the booking foundation only; they do not exercise late-payment/refund/reconciliation races because those paths do not exist.

---

## 6. Security and Isolation Findings

| Area | Verified current state | Gap / risk |
|---|---|---|
| Appointment model ACLs | Business/manager-scoped ACL domains in `security/ir.access.csv:2-27`; groups in `security/security.xml:12-22`; admin `base.group_system` crud. | No payment/reconciliation models, provider config model, or webhook quarantine ACLs. |
| Payment configuration/secrets | Business flags only (`appointment_business.py:127-180`); fail-closed Razorpay stubs; no credential fields or secret stores; no plaintext `ir.config_parameter` payment secrets found. | No encrypted per-business/environment credential storage, rotation/overlap, or emergency revocation; online option cannot become available without future override. |
| Payment option isolation | Server-derived ordered options and service restriction; tests cover business isolation and fail-closed online gating (`test_api_public_read_controller.py:240,405-448`; `test_booking_service.py:1064,1201-1393`). | No payment account/merchant binding beyond business flag; no provider credentials/account verification. |
| API exposure | Booking DTO always emits `payment_reference: None` and `reconciliation_required: False` (`booking_controller.py:149-150,198-199`); tests assert no private payment fields (e.g., `test_api_booking_controller.py:1883-1923`); no `/payments` endpoints. | Payment API contract is documented in `docs/API_SPECIFICATION.md` but not implemented; no initiate/status/verify/webhook endpoints; no webhook admission or signature path. |
| Native payment isolation | Source inspected: provider lookup by `code` only; `company_id` is `res.company`; native payment ACLs are `base.group_system` + company rules; capture wizard `base.group_user`; portal routes public/authenticated to Odoo, not appointment-business scoped. | Native payment framework cannot safely back multi-business appointment payments without custom business/account/environment mapping, strict guards, and ACL extension. Stock Razorpay logs payloads and lacks business-aware routing/quarantine. |
| Mark as Paid authorization | Manager own business or System Administrator allowed; Staff/regular/customer denied; row lock; idempotent repeat; generic ORM write/create/atomic/lifecycle guards reject spoofing even for admins (`appointment_booking.py:547-598,620-728,731-823`). Tests cover roles, isolation, idempotency, generic-write rejection (`test_mark_as_paid.py`, 32 methods). | This is Pay-at-Business only. No equivalent authorization/audit for payment reconciliation (D6); no immutable provider-binding enforcement. |
| Webhook security | None implemented. No route token, raw-body HMAC verification, constant-time comparison, replay/dedup/conflict, quarantine, 200/400/503 semantics, or body-size/count/rate limits. | Entire D11–D13 security surface absent; no tests. |
| Rate limiting | Existing `appointment.rate.limit._consume` atomic fixed-window counters used by OTP/auth (`appointment_otp_service.py:84-92`; tests `test_api_otp_service.py`, `test_api_rate_limit_cleanup.py`). | No payment initiate/verify rate limits or webhook quarantine admission/global limits. |
| Audit/retention | Notification and booking chatter/audit behavior exists; auth cleanup and notification crons exist (`data/ir_cron.xml`). | No payment intent/binding/reconciliation append-only audit, no quarantine payload/metadata retention, no payment cron/worker. |
| Logging/secrets | Appointment code has no Razorpay credential logging or client secret exposure found. | Native Razorpay addon logs full webhook payloads; no appointment payment log redaction policy exists. |

---

## 7. Test Coverage and Verification Matrix

### 7.1 Repository test inventory and execution status

- Static inspection finds **793 `def test_` methods across 27 test files** in `odoo/knk_appointment_booking/tests/`.
- Prior task reporting claimed full-module/targeted test runs passing (including 123 targeted and 795 module tests). Those runs were **not** executed in G-1e-6 and, per Section 2, are not valid evidence of isolated E2 execution: the isolated 5434 cluster was down and the running installed copy was `abook20_e2_base` on the default 5432 cluster. No matching recent test log was found in the inspected E2 log directory.
- G-1e-6 ran no tests, no migrations, no DB writes, and no provider calls.

### 7.2 Existing coverage (booking/payment-adjacent foundation)

| Test area | Existing evidence | Status |
|---|---|---|
| Booking/service/availability foundation | `test_appointment_booking.py` (54), `test_appointment_availability.py` (70), `test_booking_service.py` (45), `test_appointment_business.py` (34), `test_appointment_service.py` (32), `test_appointment_staff.py` (23) | Source/test implemented; runtime re-verification on intended isolated cluster not done. |
| API booking/options/hold/cancel/reschedule/ownership | `test_api_booking_controller.py` (91), including payment-option validation `1379`, online hold `1399`, pending-payment cancellation active/expired/idempotent/no side effect `1099-1263`, DTO hold fields/no private fields `1546-1923`; `test_api_public_read_controller.py` (32) for option gating/isolation. | Source/test covered for booking/API foundation; no payment endpoints/webhooks. |
| Mark as Paid and protected ORM transitions | `test_mark_as_paid.py` (32) covering owner/manager/admin roles, staff/unrelated/customer denial, idempotent repeat, completed/pay-at-business/unpaid eligibility, audit fields, generic write/create/atomic/lifecycle bypass rejection, isolation. | Implemented and source/test verified. |
| Concurrency/locks/idempotency | `test_appointment_concurrency.py` (16): mark-as-paid race `531`, reschedule race `749`, online hold competition/expiry `850-952`, cancellation race `1004`, same-key online replay single hold/outbox `1106`, rollback before competitor `1245`. `test_booking_idempotency.py` (13): replay, conflict, rollback, expiry. | Foundation verified; actual execution environment discrepancy applies. No payment transaction/binding races. |
| Notification outbox | `test_api_device_notification_service.py` (43): dedup, concurrent creation, SKIP LOCKED claims, lease expiry/reclaim, worker-crash recovery, retry, commit/rollback with booking, reminders. | Implemented for notifications only. Not a payment outbox/quarantine/reconciliation test. |
| Payment config/settings/hold duration | `test_api_res_config_settings.py` (35), `test_booking_service.py:453-560,1177-1393`, `test_api_booking_controller.py:1577-1844`. | Implemented/source-test verified; online remains fail-closed without future config mechanism. |

### 7.3 Missing Group D verification/tests

No appointment tests exist for any of the following:

1. `payment`/`payment_razorpay` provider integration, per-business account/environment credentials, encrypted secret storage, rotation/overlap/revocation, or provider-code isolation.
2. Durable payment intent states, dispatch marker, timeout/`outcome_unknown`, no automatic second order, replay rules, or crash recovery.
3. `UNIQUE(provider_code, provider_payment_id)` binding validation/immutability/conflict handling and zero-result/negative-result lookup behavior.
4. Webhook route tokens, raw-body signature verification, invalid signature/unknown route 400 behavior, durable 200 acceptance, duplicate/no-op, unbound quarantine, 503 storage failure, lease recovery, size/count/rate limits, retention cleanup, or conflict records.
5. Full automatic capture only: native manual confirmation, capture, partial capture wizard, validation, refund/void, post-processing cron, portal/checkout exposure, and state-transition guards.
6. `staff → booking → payment transaction` lock ordering, transaction-first path safety, cross-domain outbox, and deadlock/serialization recovery.
7. Late verified success after hold expiry, cancelled-booking late payment, reconciliation permissions/append-only audit, immutable provider ID binding, and no-auto-refund behavior.
8. `/payments/initiate`, `/payments/{payment_reference}` GET, `/payments/verify` API contracts, ownership, envelopes, error mapping, and separate payment idempotency layers.
9. Provider-level guarantees: Razorpay receipt idempotency, order lookup pagination/completeness/consistency/negative result, timeout recovery, webhook retries/signature canonicalization/secret overlap, payment-ID global uniqueness, and account capture configuration — all remain **UNVERIFIED**.

---

## 8. Gate Status

| Gate | Status | Evidence / reporting note |
|---|---|---|
| **Gate 1 — Product Owner decision approval** | **APPROVED — D1–D20** | `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md` records approved decisions. Gate 1 approval does not approve contract wording, technical evidence, or implementation. |
| **Gate 2 — API/contract approval** | **APPROVED per explicit Product Owner approval in the engagement record** | The repository decision document and API/PRD/Development Plan text still show `PENDING`; those repository status lines are stale relative to the Product Owner's explicit earlier approval and were **not** edited in G-1e-6. This report does not re-request Gate 2 approval. |
| **Gate 3 — Technical verification with evidence** | **NOT PASSED** | This report supplies read-only technical evidence for Gate 3 review. Group D conditions remain unresolved: payment integration is absent, native payment paths are unguarded, required tests/provider evidence are missing, and the intended isolated E2 cluster is shut down while prior tests ran on the mixed default 5432 cluster. |
| **Gate 4 — Explicit implementation authorization** | **NOT GRANTED** | No implementation authorization exists for source changes, migrations, packages, provider calls, credentials, runtime tests, integrations, commits, or pushes. G-1e-6 itself was limited to this read-only report. |

The four gates remain independent; no gate implies another. Group D historical status remains **EXECUTED READ-ONLY — READY WITH CONDITIONS — NOT PASSED**; this G-1e-6 finding strengthens the blocker record rather than converting it into a pass.

---

## 9. Ranked Remaining Blockers

1. **Payment integration is not implemented at all.** There is no `payment` dependency, custom provider code `appointment_razorpay`, payment models/services/controllers/ACLs/crons, payment APIs/webhooks, durable intent, immutable binding, webhook receipt/quarantine, or reconciliation. D6–D16 and D19 are design-only/not-implemented/partial only.
2. **Native Odoo payment engine remains unguarded and not business-aware.** Source shows provider-code-only lookup, `res.company` scoping, public/portal payment routes, manual confirm, full/partial capture wizard, capture/refund/void methods, cron post-processing, and system/company-scoped payment ACLs. No appointment-specific isolation, full-capture lock, booking binding, or lock/outbox guard exists.
3. **Required Group D tests and provider evidence are absent.** There are zero tests for payment intents, webhook routing/signature/quarantine/replay, binding uniqueness/conflicts, native path guards, reconciliation permissions/audit, or cross-domain concurrency. Razorpay receipt idempotency, order lookup/negative-result semantics, timeout/lost-response recovery, webhook retries/secret rotation, global payment-ID uniqueness, and capture configuration remain UNVERIFIED.
4. **Database/runtime verification environment is wrong for prior evidence and unsafe to represent as isolated.** The intended `/Users/kanak/abook20-e2/pgdata` cluster on 5434 is shut down; the default Homebrew cluster on 5432 contains `abook20_e2_base` plus protected databases. Prior G-1e-5 tests ran after the isolated cluster was down, and no isolated E2 test evidence exists. Remediation/runtime verification requires separate authorization and must not touch protected databases.
5. **Reconciliation/security controls for late and cancelled payments are missing.** No manual reconciliation action, business/manager permission enforcement, append-only audit evidence, immutable provider payment binding, or late-success handling exists (D4–D6 partial/design-only).
6. **Repository documentation/report inconsistency remains.** Repo docs still show Gate 2 pending despite explicit Product Owner approval, and the pre-existing untracked audit report overstates port 5434 and unimplemented payment features. D20 is therefore only partially satisfied; these files were not edited under G-1e-6 read-only constraints.
7. **Gate 3/Gate 4 sequencing.** Gate 3 cannot pass from source inspection alone while the above implementation/evidence gaps remain; Gate 4 implementation authorization is not granted and must follow a separate approval process.

---

## 10. Verdict

# NOT READY — BLOCKERS REMAIN

The booking/API foundation and payment-adjacent configuration/hold/Mark-as-Paid behavior are partially or fully implemented at source/test level for D2, D3, and D17, with partial foundations for D4, D5, D15, D18, and D20. However, the approved Group D payment architecture is overwhelmingly **not implemented**: no payment dependency/models/controllers/services/ACLs/crons, no payment intent/binding/webhook/quarantine/reconciliation controls, no native payment engine guards, no Group D tests, and unverified Razorpay behavior. In addition, the intended isolated E2 PostgreSQL cluster is shut down and prior test evidence ran against the default 5432 cluster containing protected databases, which cannot be reported as isolated verification.

Gate 1 is APPROVED; Gate 2 is PO-approved per the engagement record despite stale repository status text; Gate 3 is **NOT PASSED** pending Gate 3 review of this evidence and closure of the blockers above; Gate 4 is **NOT GRANTED**.

---

## 11. Overall Progress (Separated by Workstream)

| Workstream | Status | Summary |
|---|---|---|
| **Backend / API** | **Substantially implemented for booking/auth/notification foundation; payment APIs absent** | Booking create/cancel/reschedule, availability, business/service/staff, auth/OTP/sessions, idempotency, notification outbox, payment options/config/hold, and controlled Mark as Paid exist with extensive tests. Prior test execution environment caveat applies. `/api/v1/payments/*` and payment webhook endpoints are not implemented. |
| **Payment integration** | **Early foundation only; Group D implementation not started** | Only fail-closed business flags/predicates, payment option snapshot/DTO fields, hold expiry metadata, and Pay-at-Business Mark as Paid exist. No provider integration, Razorpay credentials/account isolation, payment intent, transaction binding, webhook receiver, quarantine, reconciliation, native guards, or payment workers. Odoo native engine source findings are documented in this report; provider guarantees remain UNVERIFIED. |
| **iOS app** | **Not started / not present in repository** | `mobile/` contains only `.gitkeep`; the top-level `appointment-booking/` directory is empty; no Swift, Xcode project, Flutter, or Dart files were found. Mobile development is out of scope for payment groups and requires prior Product Owner notification before starting. |
| **Real-device testing** | **Not started / no evidence** | No iOS build/app or real-device test execution exists in the workspace. Backend notification/device registration and mock APNs paths exist, but no real-device APNs, payment-provider test-mode, or isolated E2 runtime evidence was produced. Any future runtime/provider test requires separate written authorization and safe isolated environment. |

---

**Report scope confirmation:** G-1e-6 created only this report. Existing uncommitted files, prior audit reports, docs, source, Odoo source, dependencies, and databases were preserved untouched; no tests or migrations were run.
