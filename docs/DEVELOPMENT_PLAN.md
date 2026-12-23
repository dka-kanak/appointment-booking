# Development Plan — Appointment & Booking Management System

> **Authority:** `docs/PRD.md` (esp. §3 architecture, §20 testing, §21 phases, §25 workflow) and `docs/API_SPECIFICATION.md` (API contract). This plan implements them; it does not change them. Items marked **PROPOSAL — approval required** need sign-off before the phase that depends on them starts.
> **Stack:** Odoo 20 (Community-compatible) custom module `knk_appointment_booking` · Flutter Android (Mobile Rollout Phase 1, first release) · iOS later rollout (future, shared Flutter codebase planned) · Odoo is the single source of truth · REST prefix `/api/v1/`.

---

## 1. Phase numbering — mapping (read first)

The PRD defines **two separate numbering schemes** (PRD §21, clarified Step 2). Both are preserved; neither is renumbered.

- **Internal Development Phases 1–7** (PRD §21): Odoo Foundation → Booking Engine → Odoo UI → API Development → (Android) UI → Integration → Final QA.
- **Mobile Rollout Phases** (PRD §21): **Rollout 1 = Android first release (Flutter)**, **later rollout = iOS (future, shared Flutter codebase planned)**.

This plan's **Stages 1–11** are the delivery sequence. Mapping:

| Plan Stage | Delivers | PRD Internal Phase | Mobile Rollout |
|---|---|---|---|
| 1. Architecture & documentation approval | Approved design + contracts | — (precondition for Phase 1) | — |
| 2. Module foundation | Installable skeleton, security groups | Phase 1 – Odoo Foundation | — |
| 3. Business/service/staff management | Master data models + Odoo UI for them | Phase 1 (cont.) + Phase 3 – Odoo UI (partial) | — |
| 4. Availability & booking engine | Services logic, transactional booking | Phase 2 – Booking Engine | — |
| 5. REST API & authentication | `/api/v1/` controllers, OTP/tokens | Phase 4 – API Development | Enables Rollout 1 |
| 6. Notifications & payments | FCM transport (Android), notifications; payment delivered via §16 payment stages (A–F) | Phase 4/6 (cont.) | Rollout 1 (FCM); APNs later |
| 7. Odoo testing & security verification | Test suite green, security review | Phase 3 (completion) + Phase 7 – Final QA (backend part) | Rollout 1 (backend-ready) |
| 8. Flutter Android application | Android app (Android Studio/SDK) | Phase 5 – Android UI | **Rollout 1** |
| 9. Android–Odoo integration & E2E testing | Connected app, E2E journeys | Phase 6 – Integration + Phase 7 (mobile part) | Rollout 1 |
| 10. Production readiness & Android release | Production MVP | Phase 7 deliverable | **Rollout 1 release** |
| 11. iOS future rollout | Flutter iOS + APNs (shared codebase) | Future work after internal Phase 7 | **Later rollout** |

> Sequencing note: PRD internal Phase 3 (Odoo UI) is split across Stages 3 and 7 (master-data screens early, full dashboard/reports completed and verified in Stage 7). The PRD numbering itself is unchanged.

---

## 2. Cross-cutting standards (apply to every stage)

### 2.1 Odoo module structure (PRD §3.3 — target layout, `appointment-booking/odoo/knk_appointment_booking/`)

```text
knk_appointment_booking/
├── __init__.py  __manifest__.py
├── models/        # business, service, staff, booking, question, answer, notification, res_partner ext.
├── controllers/   # auth, business, service, availability, booking, customer, device, notification, payment
├── services/      # availability_service, booking_service, notification_service, payment_service, token_service
├── security/      # security.xml (groups), ir.model.access.csv
├── data/          # sequence.xml, cron.xml, mail_template.xml
├── views/         # dashboard, business, service, staff, booking, schedule, configuration, menus
├── wizard/        # appointment_reschedule_wizard.py
├── report/        # appointment_report.xml + templates
├── static/description/icon.png
└── tests/         # test_availability, test_booking, test_cancellation, test_security, test_api, test_payment, test_notification
```

Optional integrations are **separate modules** depending on the core (PRD §3.2 pattern): `knk_appointment_booking_payment` (Razorpay — see §16, Option A), `knk_appointment_booking_hr` (`hr`/`hr_holidays`), `knk_appointment_booking_sms` (OTP/reminders), and — only if ever approved — `knk_appointment_booking_appointment` (Enterprise bridge). **The core module must never depend on Enterprise modules** (Community-compatible requirement).

**Payment module dependency rule (final, PRD §9.7):** Odoo's standard `payment_razorpay` addon is **never** installed, listed in a manifest dependency, or reused. The payment integration reuses only Odoo's native `payment` framework (`payment.transaction`) and implements its own Razorpay integration (official Razorpay SDK/API, webhook controller, per-business credential routing, signature verification, event deduplication).

### 2.2 Model and controller implementation order

1. **Models:** security groups → `appointment.business` → category/service → `appointment.staff` (link `resource.resource`, optional `hr.employee`) → `appointment.question/answer` → `appointment.booking` (link `calendar.event`) → `appointment.notification` → device/token models → payment-state models (core) .
2. **Services before controllers** (PRD §25: business logic out of controllers): availability → booking → notification → token/auth → payment.
3. **Controllers:** auth → business/service/staff reads → availability → booking lifecycle → notifications/devices → payments (webhook last, behind signature verification).

### 2.3 Security implementation (PRD §17, API_SPEC §8)

Groups (Administrator, Business Owner/Manager, Staff, Customer — PRD §13) → `ir.model.access.csv` → record rules for business isolation → controller authorization checks → OTP/token hashing & rotation → rate limiting → audit logging. Security is implemented per-stage (models ship with their rules), then independently verified in Stage 7.

### 2.4 Testing standards (PRD §20)

- **Unit/service tests (TransactionCase):** availability computation, double-booking prevention, cancellation/rescheduling policies, slot generation, payment state machine and payment-status transition protection (generic ORM write rejection, Mark as Paid concurrency/idempotency), notification dedup.
- **API tests (HttpCase):** every endpoint — auth flows (OTP expiry/attempts, refresh rotation/reuse, logout revocation), authorization (other-customer access → 404), business isolation, validation, error contracts, idempotency replay.
- **Edge cases (PRD §18):** same-slot race, leave/inactive/closed, past dates, timezone mismatch, duplicate taps, payment failure, underpayment, payment-after-hold-expiry, Mark as Paid replays, timeouts.
- **Mobile (Stages 8–9):** Flutter widget/unit tests + Android Studio-run integration on Emulator and physical Android device.
- A phase is **not** complete until its tests pass (PRD §25 workflow rule 9).

### 2.5 Database safety & environments

- Dedicated test database **`abook20_test`** (name fixed by instruction). **It must not be created until Stage 2 execution is explicitly approved** — this plan creates nothing.
- The existing running Odoo instance and **all existing databases remain untouched**; this project runs in its own process (own port, e.g. 8091 **PROPOSAL**, `--db-filter=abook20_test`, addons path including `appointment-booking/odoo/`). Never install/upgrade modules against any pre-existing database.
- Environments: `abook20_test` (dev/test) → staging (**PROPOSAL:** `abook20_stage`) → production (**PROPOSAL:** name at Stage 10). Backups before any upgrade; migrations are forward-only from tested states.

### 2.6 Git workflow & review checkpoints

- Work on the selected branch only (no branch switching without instruction); small, phase-scoped commits **only when instructed** — no auto-commit/push during development stages unless told.
- **Never** `git add .` / `git add -A`; stage explicit paths. Preserve unrelated pre-existing modifications (`docs/PRD.md` edits, any Odoo source local changes) — surface them, never sweep them in.
- Checkpoints: end of Stages 1, 4, 5, 7, 9, 10 require explicit review/approval before proceeding (see each stage's Completion conditions).

---

## 3. Stage 1 — Architecture and documentation approval

- **Objective:** Freeze the design basis so later stages implement an approved contract, not interpretations.
- **Scope:** This plan + `API_SPECIFICATION.md`; resolve §12 decisions; confirm Enterprise-independence and module name/deps (core: `base, contacts, calendar, resource, mail, portal`; `website` optional — PRD §3.2).
- **Dependencies:** PRD (complete), Step-1 audit findings.
- **Tasks:** review API_SPEC proposals (§12); decide mobile auth parameters; confirm business-isolation model (shared DB + record rules vs per-business DB — PRD §12 leaves this open); confirm Android-first scope.
- **Deliverables:** approved API_SPEC + this plan (decisions recorded in §12).
- **Acceptance criteria:** every §12 decision either approved or explicitly deferred with owner; no open contradiction with PRD.
- **Testing requirements:** none (documentation stage) — consistency checklist in §11.
- **Completion conditions:** written approval to start Stage 2. *No code, no database in this stage.*

## 4. Stage 2 — Odoo Community-compatible module foundation

- **Objective:** Installable empty-but-secure module skeleton on the isolated test DB. *(PRD Internal Phase 1)*
- **Scope:** directory structure (§2.1), manifest (Odoo 20.0, deps above), security groups + empty access rules, sequences, menus skeleton, install/upgrade cleanliness.
- **Dependencies:** Stage 1 approval; explicit approval to create `abook20_test`.
- **Tasks:** scaffold module in `appointment-booking/odoo/knk_appointment_booking/`; create `abook20_test` (own process/port per §2.5); install module; smoke-test install/upgrade/uninstall-reinstall cycle.
- **Deliverables:** `knk_appointment_booking` skeleton installing cleanly on `abook20_test`; zero Enterprise dependencies (`grep` manifest + imports).
- **Acceptance criteria:** module installs on fresh `abook20_test`; no Enterprise imports; existing databases untouched (verify by listing before/after).
- **Testing requirements:** install/upgrade test in `TransactionCase`; CI-style rerun instructions documented.
- **Completion conditions:** clean install demonstrated; Stage 3 approved.

## 5. Stage 3 — Business, service and staff management

- **Objective:** Master data the booking engine operates on. *(PRD Phases 1-cont. + 3-partial)*
- **Scope:** models `appointment.business`, service category/service, `appointment.staff` (linked to `resource.resource`, optional `hr.employee`), working schedules via `resource.calendar`, questions; Odoo views/menus for these (PRD §4.2–4.6, §14); access rules per business.
- **Dependencies:** Stage 2.
- **Tasks (model order §2.2):** business → category/service → staff/schedule → question/answer; views; seed/demo-data strategy (**PROPOSAL:** demo data module-flagged, never in production data files).
- **Deliverables:** master-data CRUD in Odoo backend with business isolation enforced.
- **Acceptance criteria:** create/configure business+services+staff+schedules; record rules hide other businesses' data at ORM level (tested, not just UI).
- **Testing requirements:** TransactionCase: CRUD, assignment rules (staff↔service), isolation, schedule interval computation via `resource.calendar`.
- **Completion conditions:** master data usable end-to-end in Odoo UI.

## 6. Stage 4 — Availability and booking engine

- **Objective:** The transactional core (PRD §4.9, §4.7–4.8, §18). *(PRD Internal Phase 2)*
- **Scope:** `services/availability_service.py` (work intervals − breaks − leaves − existing bookings; duration/buffers/min-notice/horizon), `services/booking_service.py` (single-transaction create with re-validation + locking, confirm/cancel/reschedule state machine PRD §4.7, idempotency), `appointment.booking` (+ `calendar.event` link, alarms), reschedule wizard, calendar views integration.
- **Dependencies:** Stage 3.
- **Tasks:** slot generation; pending-hold policy with expiry (default 10 minutes, configurable in Odoo Settings — PRD §9.6, WP2-E-5-E1); race-safe creation; cancellation releases slot; reschedule atomic swap; chatter/audit on status changes.
- **Deliverables:** booking engine usable from Odoo backend (no mobile API yet); PRD §18 edge cases handled server-side.
- **Acceptance criteria:** double-booking impossible under concurrent creation (test); past/horizon/leave rules enforced; cancelled slot rebookable.
- **Testing requirements:** TransactionCase heavy — availability matrix, concurrency/duplicate-submit, cancel/reschedule, timezone cases (PRD §18 table verbatim as test list).
- **Completion conditions:** engine tests green; **checkpoint review** before API stage.

**Atomic ORM enforcement (STEP 9C-E):** `appointment.booking._reserve_atomic()`
and `_reschedule_atomic()` are the authoritative flows for creating or moving
blocking bookings. Generic ORM create may not create a blocking status; generic
write may not change scheduling fields or promote a non-blocking booking into
a blocking status, including for administrators. Generic writes also cannot
change pending hold expiry because it controls whether a booking blocks.
Draft rescheduling is restricted to authorized internal users and
administrators; only confirmed and pending-confirmation bookings are customer
reschedulable. Checked-in, in-progress, completed, cancelled, rejected,
no-show, and unknown statuses fail closed. The atomic methods lock eligible
staff in ascending ID order, revalidate availability, and write in the
caller transaction without committing. HTTP and RPC callers must keep the
whole operation inside Odoo's transaction retry boundary; direct internal or
scheduled callers must provide an appropriate caller-level retry strategy.

**Stage 5 integration requirements:** derive customer identity from the
authenticated principal, never trust a client-supplied customer ID, and verify
booking ownership before rescheduling. Cross-customer booking access must be
denied using the API existence-hiding rules. Booking-create idempotency and
replay are implemented in STEP 9D-C; the legacy booking-level uniqueness
constraint alone was not replay handling.

**STEP 9D-B implementation boundary:** `services/booking_service.py` has
private methods forming the orchestration boundary for server-resolved customer identity,
business/service eligibility, ownership, atomic reservation/rescheduling,
cancellation, lifecycle policy, and stable domain errors. It does not repeat
availability or lock logic. Customer calls use manager-free ACLs and a
narrowly scoped privileged call only after relationship checks. Cancellation
is a same-transaction status/reason/hold update plus chatter audit; no refund
or provider call occurs in the retryable transaction. Generic ORM writes may
not change lifecycle status. Booking-create idempotency persistence/replay is
implemented in STEP 9D-C as described below.

Lifecycle baseline: customers may cancel only `pending_confirmation` or
`confirmed` bookings; internal staff/admin may also cancel `draft`; terminal,
in-progress, and unknown states fail closed. Cancellation requires a reason,
replays an already-cancelled result, clears a pending hold expiry, and writes
an audit note without changing payment status or calling a provider.

**STEP 9D-C idempotency implementation:** `appointment.idempotency.request`
stores customer-scoped booking-create claims with a unique
`(customer_id, operation, key)` index, SHA-256 request fingerprints, booking
references, and a 24-hour expiration. Claims and completed bookings share one
transaction, so failed reservations roll back both. Same-payload retries
rebuild the customer-safe booking DTO; changed payloads return
`IDEMPOTENCY_CONFLICT`. Unique-key races use a savepoint and delegate stale
snapshot retries to Odoo's outer transaction retry boundary. Expired keys are
reused by restarting their existing request row; no cleanup cron runs. The
legacy `appointment.booking.idempotency_key` field/index remain for existing
data but are not used for replay. Payment request idempotency remains future
work.

## 7. Stage 5 — REST API and authentication

- **Objective:** Full `/api/v1/` surface per API_SPEC §§2–6 (reads, availability, booking lifecycle, profile). *(PRD Internal Phase 4)*
- **Scope:** `services/token_service.py` (OTP issue/verify, access+refresh issuance hashed, rotation, revocation, reuse-revocation), auth controllers (§3 API_SPEC), customer identity→`res.partner` mapping, business/service/staff read controllers, availability + booking controllers delegating to Stage-4 services, device registration (§6.1–6.3), notifications list/read (§6.4–6.5, in-app/email channels), rate limiting + audit logging hooks.
- **Dependencies:** Stage 4; OTP/SMS provider decision (§12) for real delivery (dev may stub transport behind the same interface).
- **Tasks:** implement in controller order §2.2; strict validation + §1.6 error contract; idempotency on booking create; never trust client customer ids/prices.
- **Deliverables:** API testable via HttpCase/curl against `abook20_test`; API_SPEC endpoint checklist fully implemented.
- **Acceptance criteria:** OTP→tokens→refresh-rotation→logout flows pass; expired/reused tokens rejected; cross-customer access → 404; slot conflict → `409 SLOT_UNAVAILABLE`.
- **Testing requirements:** HttpCase per endpoint (happy + auth/validation/error paths); TransactionCase for token/session lifecycle.
- **Completion conditions:** API acceptance suite green; **checkpoint review**.

## 8. Stage 6 — Notifications and payment integration

- **Objective:** Push delivery (FCM for Android Rollout 1; APNs deferred to the later iOS rollout) + modular payments. *(PRD Internal Phases 4/6)*
- **Scope:** `appointment.device`, `appointment.notification`, `appointment.notification.delivery` models; `appointment.device.service`, `appointment.notification.service`, `appointment.notification.delivery.service` services; device/notification controllers (register/update/deregister, list/detail/read/read-all); reminder and delivery cron jobs; booking event integration hooks (create/cancel/reschedule → notification + pending delivery within same transaction); FCM transport mock for testing (APNs adapter deferred to the later iOS rollout). **Payment implementation is split out of Stage 6** and sequenced in §16 (stages A–F): Stage 6 covers notifications only; payment model/configuration, Pay at Business + Mark as Paid, the Razorpay spike, Razorpay integration, and payment security/migration testing are separate stages per §16. The core payment state machine + initiation/status/verify/webhook endpoints are no longer claimed as a Stage 6 deliverable and are not scheduled before their §16 stage dependencies are met.
- **Dependencies:** Stage 5; device-token encryption key from `KNK_ABOOK_DEVICE_TOKEN_SECRET` environment variable (never `ir.config_parameter`, never committed).
- **Tasks:** server-side device-token lifecycle (register/update/deregister per API_SPEC §6.6); notification creation with event-key deduplication; delivery record creation, claim, mark-sent/mark-failed; booking-event notification hooks; reminder cron with delivery tracking; mock FCM transport (no live provider calls).
- **Deliverables:** device registration/update/deregister endpoints; notification list/detail/read/read-all endpoints; booking event → notification/outbox integration; reminder + delivery processing cron; FCM transport proven by automated/unit tests with mocked transport. *(Real-device FCM delivery is verified later — Stages 8–9 — once the Flutter Android app exists; no physical device is required in this stage.)*
- **Acceptance criteria:** no duplicate reminders; notification dedup by event key; delivery claim concurrency safe (one worker per delivery); push failure does not roll back booking or invalidate in-app notification; no live provider calls.
- **Testing requirements:** HttpCase device controller tests; HttpCase notification controller tests; TransactionCase encryption round-trip/nonce-uniqueness/wrong-key/tampering tests; TransactionCase device concurrency/ownership tests; TransactionCase delivery state-machine tests; TransactionCase concurrent delivery worker claim tests; TransactionCase transactional outbox rollback/commit tests; TransactionCase reminder cron tests. Real Android device-token registration and end-to-end FCM delivery verification are deferred to Stages 8–9, when the Flutter Android application exists.
- **Completion conditions:** device+notification acceptance tests green; no live provider calls.

## 9. Stage 7 — Odoo backend testing and security verification

- **Objective:** Prove the backend is safe to connect a customer app to. *(PRD Internal Phase 3 completion + Phase 7 backend part)*
- **Scope:** complete Odoo UI (dashboard/KPIs/charts, calendar views, reports — PRD §4.1, §4.8, §15); full test-suite run; security verification per PRD §17/API_SPEC §8; NFR checks (pagination/indexes/no-N+1 — PRD §19).
- **Dependencies:** Stages 3–6.
- **Tasks:** dashboard/reports views; IDOR/isolation penetration pass (other-customer & cross-business probes); rate-limit/OTP brute-force tests; log-hygiene check (no tokens/OTPs/PII); upgrade-path test (install → upgrade on copy of `abook20_test`).
- **Deliverables:** complete backend UI; test report; security checklist signed off line-by-line (PRD §17 items 1–16).
- **Acceptance criteria:** PRD §22 backend criteria met (module installs, master data, availability, double-booking, cancel/reschedule, reminders, isolation); zero critical security findings open.
- **Testing requirements:** entire TransactionCase + HttpCase suites; manual security checklist execution recorded.
- **Completion conditions:** **checkpoint review** — go/no-go for mobile connection.

## 10. Stage 8 — Flutter Android application

- **Objective:** Native-feeling Android app for Mobile Rollout Phase 1 (first release). *(PRD Internal Phase 5)* **Planning only in this document; no Flutter files in earlier stages. No mobile implementation has started.**
- **Scope:** Flutter/Dart, Material 3 custom theme + Android-native UX (PRD §5.1), feature-based structure (PRD §16.2): splash/onboarding/auth(OTP)/home/explore/services/staff/availability/booking/payments/My Bookings/notifications/profile; Android secure storage; FCM registration; Android Studio/Android SDK build/run/test on Emulator + physical Android device; **state management decision (Riverpod vs Bloc — PRD §16.2, §12)**.
- **Dependencies:** Stage 7 go-ahead (API stable); API_SPEC contract frozen.
- **Tasks:** implement screens/flows (PRD §5.3–5.15, §6 flow) against API_SPEC; loading/empty/error states; platform-back/safe-area handling; date/time pickers Android-style where appropriate.
- **Deliverables:** Android build running against `abook20_test` API.
- **Acceptance criteria:** full customer journey (register→browse→book→pay-as-required→cancel/reschedule→notifications) completable in-app; no cached-availability-as-guaranteed behaviour.
- **Testing requirements:** Flutter unit/widget tests; Android Studio UI/integration tests on Emulator + device; **real-device FCM verification begins here**: register the physical Android device's FCM token via `POST /devices` (API_SPEC §6.1) and verify FCM push delivery to that device.
- **Completion conditions:** Android app feature-complete against API_SPEC v1.

## 11. Stage 9 — Android–Odoo integration and end-to-end testing

- **Objective:** Prove the connected system. *(PRD Internal Phase 6 + Phase 7 mobile part)*
- **Scope:** end-to-end journeys (PRD §20 integration list: Odoo↔Android sync both directions, cancel/reschedule sync, reminder→push), concurrent-booking test (two devices, same slot), payment E2E in provider test mode incl. webhook only after §16 stage E (Pay at Business E2E does not depend on Razorpay), offline/retry behaviour, timezone cases, and **end-to-end FCM delivery verification on a physical Android device** (device-token registration §6.1 → booking/payment/reminder events → push received; token rotation §6.2 and removal on logout §6.3 also exercised here).
- **Dependencies:** Stages 6–8.
- **Tasks:**scripted E2E suite; defect fix loop (fixes land in owning stage's code, retest full suite); performance smoke (availability/list endpoints under fixture load — PRD §19).
- **Deliverables:** E2E test report; known-defect list (empty or accepted).
- **Acceptance criteria:** PRD §22 MVP criteria all demonstrated end-to-end; only one of two racing bookings succeeds.
- **Testing requirements:** E2E + regression of Stages 4–8 suites.
- **Completion conditions:** **checkpoint review** — release decision for Stage 10.

## 12. Stage 10 — Production readiness and Android release

- **Objective:** Ship Mobile Rollout Phase 1. *(PRD Internal Phase 7 deliverable)*
- **Scope:** production environment (separate DB/host — §2.5), HTTPS/TLS, backups, config (no secrets in code), App Store submission (Apple Developer Program, signing, privacy nutrition labels, review), Razorpay live-mode cutover only after §16 stage E/F are complete and the §16 stage D spike has passed (each business uses its own Razorpay merchant credentials — no shared platform settlement), monitoring/logging, support/rollback runbook.
- **Dependencies:** Stage 9 checkpoint go.
- **Tasks:** prod provisioning; data-migration plan (fresh prod vs `abook20_test` is disposable — production starts clean unless a seed/migration is approved); release checklist (PRD §22 verbatim); staged rollout plan.
- **Deliverables:** production Odoo + released Android MVP; operational runbook.
- **Acceptance criteria:** PRD §22 checklist fully ticked on production-like environment; rollback tested.
- **Testing requirements:** prod-config smoke tests; upgrade test from release candidate.
- **Completion conditions:** Android release live/approved; **checkpoint review** before any iOS work.

## 13. Stage 11 — iOS future rollout (later rollout)

- **Objective:** iOS app **after** Android release. Future scope only — not current implementation.
- **Scope:** Flutter iOS target reusing the same shared Flutter codebase and platform-agnostic API; APNs transport added behind the platform-independent notification layer (API_SPEC §6); iOS secure storage (Keychain); App Store release process. Subject to separate planning and approval.
- **Dependencies:** Stage 10 complete; explicit instruction to start (iOS is postponed per PRD §21 until then).
- **Tasks/Deliverables/Acceptance:** mirror Stage 8–10 for iOS/APNs/App Store; acceptance = same PRD §22 journeys on iOS with zero backend/API changes required.
- **Testing requirements:** iOS device matrix + APNs delivery verification (Xcode required at that stage).
- **Completion conditions:** iOS release approved as its own checkpoint.

---

## 14. Consistency review (Step 2, Task 3)

Checked against PRD before finalizing this plan:

- ✅ API endpoints cover all mobile workflows (auth/OTP, browse, availability, booking lifecycle, notifications/devices, payments incl. webhook) — API_SPEC §§3–7 trace PRD §§5–10.
- ✅ Every PRD §21 internal phase appears in Stages 2–10; Mobile Rollout 1 (Android) = Stages 8–10, later iOS rollout = Stage 11 only.
- ✅ Payment/notification architecture identical in both documents: platform-independent notification logic, FCM now (Android)/APNs later (iOS). Payment architecture is now the FINAL policy in PRD §9 / API_SPEC §7 and the §16 stage sequence (two options only; Razorpay Option A without `payment_razorpay`; native `payment.transaction` for online only; Pay at Business with no transaction/collection ledger; independent booking/payment status; 10-minute configurable hold; server-side verification, per-business isolation).
- ✅ Core module has **no Enterprise dependency** (deps §2.1); optional integrations separate (PRD §3.2 pattern); `website` optional.
- ✅ Database isolation (`abook20_test`, own process) and untouched existing DBs/instance stated (§2.5).
- ✅ Unresolved decisions are listed, not silently resolved by editing the PRD (§15 below). PRD itself untouched in Step 2.

## 15. Remaining decisions requiring approval

| # | Decision | Proposal in documents | Needed by |
|---|---|---|---|
| 1 | Access-token lifetime | 30 min (API_SPEC §2.1) | Stage 5 — now approved (product owner §7) |
| 2 | Refresh-token lifetime + sliding rotation | 30 days, rotate on use, reuse revokes family | Stage 5 — now approved (product owner §7) |
| 3 | OTP validity / attempts / resend cooldown / per-mobile & per-IP caps | 300 s / 5 wrong attempts (lock on 5th) / 30 s cooldown / mobile 5 per 10 min, IP 10 per 10 min | Stage 5 — now approved (product owner §7) |
| 4 | Max concurrent sessions per customer | 6 (oldest revoked first / LRU; previously approved, unchanged) | Stage 5 — approved (product owner §7); corrects the earlier "5 sessions" reference |
| 4a | Session idle expiry | 30 days | Stage 5 — now approved (product owner §7) |
| 4b | Session absolute expiry | 90 days | Stage 5 — now approved (product owner §7) |
| 4c | Activity timestamp write throttle | Maximum once per 5 minutes | Stage 5 — now approved (product owner §7) |
| 4d | Refresh grace period | 60 seconds (previously approved, unchanged) | Stage 5 — approved (product owner §7) |
| 4e | Refresh signing-key rotation | Versioned signing keys with controlled retirement of old keys | Stage 5 — now approved (product owner §7) |
| 4f | Production OTP delivery | Disabled until SMS provider selection/configuration is separately approved | Stage 5 — now approved (product owner §7) |
| 4g | Failed OTP delivery | Must not leave a usable OTP | Stage 5 — now approved (product owner §7) |
| 4h | Rate-limit cursor | Dedicated READ COMMITTED cursor; retry-safe (once) consumption | Stage 5 — now approved (product owner §7) |
| 4i | Retention and account deletion | Preserve session audit history; no silent cascade-delete of authentication lineage; controlled retention/anonymization | Stage 5 — now approved (product owner §7) |
| 5 | SMS/OTP provider + sender identity | Undecided (interface-first in Stage 5) | Stage 5 (live OTP) |
| 6 | Password login endpoints enabled? | Disabled at OTP launch (API_SPEC §2.2/§3.8) | Stage 5 |
| 7 | Public (unauthenticated) business/service browsing | Public read-only | Stage 5 |
| 8 | Pagination defaults/max | 20 / 100 | Stage 5 |
| 9 | Money representation in JSON | Decimal strings with two fraction digits; currency ISO 4217 — frozen approved contract text in API_SPEC §7.0/§5.10 (Gate 2 **APPROVED**) | Stage 5 contracts |
| 10 | Idempotency-Key retention | 24 h per customer — approved in STEP 9D-C | Implemented |
| 11 | Pending-payment/online payment hold duration before slot release | **APPROVED (WP2-E-5-E1 / D1–D20): default 10 minutes, configurable through Odoo Settings; expired hold may release the slot and status remains `pending_payment`; all late verified success → manual exception/reconciliation (never auto-confirm); cancelled booking remains cancelled; no automatic refund; `hold_active`/`hold_expires_at` exposed** (PRD §9.6, decision document) | Payment stage B/D/E (§16) |
| 12 | Custom-question answer payload typing | Typed value fields per question type | Stage 4/5 |
| 13 | Multi-business deployment: shared DB + record rules vs separate DBs (PRD §12 open point) | Shared DB + record rules (assumed) | Stage 3 |
| 14 | Flutter state management: Riverpod vs Bloc (PRD §16.2) | Undecided | Stage 8 |
| 15 | Environment naming/ports (staging DB name, test port 8091, production DB) | `abook20_stage`, port 8091 proposals in §2.5 | Stage 2/10 |
| 16 | Demo/seed data in module | Flagged demo data only, never production | Stage 3 |
| 17 | Public opaque IDs (UUID) vs integer ids in v1 | Integer ids per PRD examples; revisit pre-launch | Stage 5 (contract) |
| 18 | WP2-E-5 Group E payment/security decisions D1–D20 | **APPROVED by Product Owner delegation** — recorded in `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md` and reconciled into PRD/API. WP2-E-5 Step 2 exact payment API contract text is frozen and approved in API_SPEC §1.6/§5.10/§7.0–§7.9; the gates remain separate and currently stand at Gate 2 **APPROVED** (explicit Product Owner engagement record), Gate 3 **PASS** (combined M0 + E5 governance acceptance recorded 2026-12-18; evidence acceptance only), Gate 4 **NOT GRANTED** | Group E (§16) |

## WP2-D-B — Versioned signing-key architecture (decision 4e implemented)

Refresh signing keys are versioned and configured exclusively through environment variables (never `ir.config_parameter`):

- `KNK_ABOOK_AUTH_SECRET_KEYS`: comma-separated `kid:base64secret` entries (≥ 32-byte keys).
- `KNK_ABOOK_AUTH_ACTIVE_KID`: kid used for new v2 issuance.
- `KNK_ABOOK_AUTH_LEGACY_V1_KID`: kid used exclusively to verify legacy v1 tokens.
- `KNK_ABOOK_AUTH_DISABLED_KIDS`: comma-separated disabled kids (fail closed).
- `KNK_ABOOK_AUTH_V2_ISSUANCE_ENABLED`: defaults to `false` (disabled).

Token formats:
- Legacy v1: `v1.{session_key}.{generation}.{signature}`
- Versioned v2: `v2.{kid}.{session_key}.{generation}.{signature}` (kid bound to the signature)

Semantics: active key issues new v2 tokens (only when issuance is enabled); previous key verifies tokens issued before rotation but never issues; disabled/retired keys fail closed. Invalid signatures, unknown/disabled kids, and malformed tokens **never** revoke sessions — only a cryptographically verified old-generation replay revokes the lineage (reason `reuse`).

Deployment: dual v1/v2 verification with v2 issuance disabled; keyring configured separately; v2 issuance enabled only on explicit approval; rollback is not safe after v2 tokens are issued. No production keys are generated or activated; v2 issuance remains disabled by default. Full details: API_SPECIFICATION.md §8.7.

## WP2-E-4-K — Consolidated backend defect remediation (implemented, pending E2 verification)

Source/test corrections from the WP2-E-4-I audit (43F/150E of 626; baseline `BASELINE UNKNOWN`) were implemented on 2026-12-16: controller diagnostic logging, single strict reminder-offset parser (`get_str`/`get_int`, finite-positive-unique-descending) with identical settings constraint, cron XML-ID/index fixes, `_create_generation` hash argument, booking-service phantom-token removal, business/service DTO field corrections, AES-GCM key-length validation with controlled `DeviceTokenError` → HTTP 500, error-envelope `meta` (API_SPEC §1.5), and Stage 2/3 test-infrastructure/runtime-parser corrections. Static verification only (compile/XML/`git diff --check`); **no database-backed tests have been run for this change set** — E2 upgrade/test verification requires separate explicit approval with fresh pre/post backups. Do not record WP2-E-4-K as test-passed until a runner confirms it.

## 16. Payment work stages (WP2-E-5-E3 contract freeze)

The core payment contract is frozen in PRD §§4, 7, 9 and API_SPEC §§4–5, 7. Group A (E1 policy freeze, E2 readiness audit, E3 contract freeze) is complete; Groups B and C are implemented in local commits; Group D was executed read-only with verdict **READY WITH CONDITIONS — NOT PASSED**. Group E product/security decisions D1–D20 are approved in `docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md` and reconciled into PRD/API. Payment work is split from Stage 6 into Groups A–F. **Mobile development (Flutter, iOS and Android) is out of scope for all payment groups.** Group E requires Group D to pass, API/contract approval, technical verification evidence and separate implementation authorization; Group F requires the successful Group D evidence and completed Groups C and E. Current gate status (E5 reconciliation): Gate 2 **APPROVED** per explicit Product Owner engagement record; Gate 3 **PASS** (combined M0 + E5 governance acceptance recorded 2026-12-18; evidence acceptance only); Gate 4 **NOT GRANTED**; implementation prerequisites remain outstanding and no gate implies another. Group D historical status above (**READY WITH CONDITIONS — NOT PASSED**) is unchanged.

### WP2-E-5 Step 2 — Final Payment API contract freeze (contract frozen; Gate 2 APPROVED; implementation not authorized)

Documentation-only contract freeze completed (including the Step 2A correction pass): `docs/API_SPECIFICATION.md` contains the frozen approved contract for the exact payment API — route inventory and decisions (§7.0), `POST /payments/initiate` (§7.1), single `GET /payments/{payment_reference}` status read (§7.2), Payment DTO (§7.3), `POST /payments/verify` (§7.4), provider webhook `POST /payments/webhook/appointment_razorpay/{route_token}` (§7.5), Booking DTO (§5.10), consolidated error mapping (§1.6) and mobile-client contract behavior (§7.9). The frozen contract uses the consistent `reconciliation_required` field in Booking and Payment DTOs; a stable `payment_reference` lifecycle that never silently overwrites/rebinds an existing intent reference after cancellation, late payment or reconciliation and preserves historical bindings; initiate status semantics (`201` durable intent + bound provider order, `202` durable non-terminal states including `provider_request_in_progress`/`outcome_unknown`, `200` replay/current terminal state, `409 IDEMPOTENCY_IN_PROGRESS` only when existing operation state cannot safely be returned); verification semantics (`422 PAYMENT_NOT_VERIFIABLE` for invalid/inconsistent/incomplete/unverifiable provider evidence, `200 Payment DTO payment_status: failed` for authoritative provider-confirmed failure) with explicit contract test expectations; and webhook malformed-event distinction (`400` invalid signature/unknown route with no raw-body persistence, valid signature + malformed/unmatched event durably quarantined/recorded before `200`, `503` when durable storage is unavailable/capacity exhausted). The redundant booking payment-history endpoint is removed; Mark as Paid and manual reconciliation remain internal-only; no refund/Pay-at-Business collection endpoints exist.

**Dependencies and gates:** Gate 2 (API/contract approval): **APPROVED** per explicit Product Owner engagement record (frozen contract; not re-requested). Gate 3 (technical verification with evidence): **PASS** — combined M0 + E5 governance acceptance recorded 2026-12-18 (evidence acceptance only; E5 documentation reconciliation executed 2026-12-18); provider runtime items remain E7-B post-Gate-4 verification (E7-A official-documentation review complete 2026-12-18; E7-B not started), and Group D conditions are deliberately not invented in the contract. Gate 4 (implementation authorization): **NOT GRANTED**. Implementation dependencies: Group B shared model/configuration/security; passing Group D evidence; approved Gate 2 contract; verified provider assumptions; separate Group E authorization (including any package/credential/runtime-test authorization). Contract text must not be silently changed during implementation; any change re-enters review.

| Stage | Objective | Scope | Dependencies |
|---|---|---|---|
| **A. Documentation and contract freeze (complete)** | Freeze the approved core contract | Documentation only: `online` / `pay_at_business`, zero payable with no option, distinct `pending_payment`, 10-minute configurable hold, internal Mark as Paid, frozen error names, Option A and legacy preservation | E1 policy and E2 readiness audit |
| **B. Core payment model, configuration, snapshots, security, migration preparation** | Model + configuration foundation shared by both options | Nullable immutable `payment_option` snapshot; derive payability from the final server-calculated amount, not a service Boolean; per-business settings (Pay at Business on, Online Payment off until configuration and Test Mode verification); `pending_payment` status and availability/expiry semantics, with a 10-minute default in Odoo Settings; payment-status protection across `write()`, `_write_internal()`, `_write_atomic()`, `_write_lifecycle()` and generic create (including administrators); `paid_confirmed_by_id`, `paid_confirmed_at`; legacy preservation and migration preparation. No provider activation or collection ledger | A; existing booking model (§6) |
| **C. Pay at Business implementation and Mark as Paid** | Deliver the no-online-payment option end-to-end | Expose `payment_options` in business/service detail; validate selection and frozen errors; `pay_at_business` starts `unpaid`; zero payable uses null option and stays `unpaid`; neither creates a transaction. Odoo-only Mark as Paid button asks “Have you received the payment?”; completed + unpaid + `pay_at_business` only, assigned Owner/Manager or System Administrator through one row-locked, idempotent, audited transition; never Staff; no endpoint or booking-status change. Green/warning status display | B. **Does not wait for Razorpay** (§16 dependency note) |
| **D. Razorpay technical spike** | Prove Option A feasibility before implementation | Official SDK usage; multiple businesses with independent Razorpay credentials; secure credential storage/encryption and rotation/retention; exact transaction→business/provider/account/environment mapping; webhook routing/secret selection/signature verification; webhook deduplication, replay, retries, leases and rotation; native `payment.transaction` lifecycle compatibility (confirmation, capture, partial capture, validation, cron, portal/checkout, state transitions); transaction↔booking state consistency and locking/outbox; provider receipt idempotency, order lookup/pagination/consistency/negative-result semantics, timeout/lost-response recovery, payment-ID uniqueness scope and capture configuration | B; PRD §9.7 items 1–8 plus decision document §5 tracker. **Executed read-only — READY WITH CONDITIONS, NOT PASSED. Conditions remain unresolved; clear with evidence before Group E.** |
| **E. Razorpay implementation and webhook integration** | Online Payment (100% of payable amount) using native `payment.transaction` | Custom Razorpay integration module (`knk_appointment_booking_payment`, provider code `appointment_razorpay`, **never `payment_razorpay`**); initiation (§7.1), status (§7.2), verify (§7.4), business-aware opaque-token webhook (§7.5), internal reconciliation (§7.8); durable authoritative payment intent (one active per booking; explicit states; `outcome_unknown` fail-closed); immutable global local payment-ID binding (`UNIQUE(provider_code, provider_payment_id)`, no rebinding); auto-capture only; bounded webhook quarantine controls; payment hold (default 10 min, configurable; `hold_active`/`hold_expires_at`; all late success → manual reconciliation; cancelled booking remains cancelled; no auto-refund); notifications `payment_successful`/`payment_failed`; disabling Online Payment must not break existing transaction reconciliation | **D must pass first**; approved decisions D1–D20; separate API/contract approval and implementation authorization required. C not required to start (shared B model is used) |
| **F. Security, concurrency, migration and regression testing** | Prove the payment work is safe and consistent | Cross-business/account/environment isolation and IDOR probes; wrong-business/wrong-environment webhook route/signature rejection; underpayment/amount/currency/payment-ID binding mismatch rejection; webhook duplicate/replay/out-of-order/lease expiry/secret rotation/quarantine-limit tests; durable-intent crash/timeout/lost-response tests; B1 lock-order/concurrency and durable outbox crash-recovery tests; C1 native `payment.transaction` path guard tests (`done` alone never pays; confirmation/capture/partial/validation/cron/portal/state transitions); API idempotency tests; Mark as Paid concurrency + idempotency; generic-ORM `payment_status` rejection (incl. admin); legacy field/value migration tests (using the stage B strategy); full regression of §§4–7 suites; no live provider calls outside the approved test mode and separate authorization | C and E |

**Dependency notes.**

- Stage C (Pay at Business) depends only on B and must **not** wait for the Razorpay spike or integration (stage D/E). A business can go live with Pay at Business while Online Payment stays disabled by default.
- Group D verifies Option A against PRD §9.7 and records its evidence. **Historical status: executed read-only, READY WITH CONDITIONS, NOT PASSED.** It was not “never executed”. Conditions remain unresolved and must be cleared with evidence before Group E. The WP2-E-5 Step 2 payment API contract is frozen and **APPROVED** (Gate 2, explicit Product Owner engagement record) in API_SPEC §1.6, §5.10 and §7.0–§7.9; it is not re-requested, and remaining actions are M0 governance acceptance (E5 reconciliation executed 2026-12-18) plus separate Gate 4 implementation authorization. E7-A official-documentation review is complete; account-specific provider runtime guarantees (webhook header/canonicalization/event-schema, retry/rotation) remain **UNVERIFIED** until E7-B authorized test-mode verification; do not invent them. Not in Group B or C.
- Group E requires a passing Group D, API/contract approval, technical verification evidence and separate implementation authorization. Approved online lifecycle decisions (D1–D20): customers may cancel their own `pending_payment` booking (active or expired hold; mandatory reason; idempotent; no auto-refund); rescheduling `pending_payment` is prohibited in the MVP; any late verified success after hold expiry requires manual reconciliation (never auto-confirm, even if slot appears available); a cancelled booking remains cancelled after late verified success, preserving payment truth/evidence against the original booking; keep `pending_payment` (no expired status) and expose `hold_active`/`hold_expires_at`; full automatic capture only; auto-capture/manual/partial native paths guarded; `done` alone never marks the booking paid; durable intent/immutable payment binding/webhook acknowledgement/quarantine/reconciliation controls per the decision document. Preserve existing lifecycle rules; adding an expired booking status would require separate review of lifecycle, API and migration impact. No automatic refund.
- **Approval gates are independent:** Product Owner decisions (D1–D20 approved) do not equal API/contract approval, technical verification, or implementation authorization. No source changes, migrations, packages, provider calls, credentials, runtime tests, integrations, or Git operations are authorized by the decision baseline.
- Group F requires D to have passed and Groups C and E to be complete; it verifies the Group B guards and migration compatibility as well, and covers all security/concurrency/native-path/idempotency/crash-recovery tests in its scope.
- Groups D/E use provider test mode only; no live Razorpay calls in development/testing; any runtime verification requires separate written authorization and credentials policy.
- Group B preserves all legacy advance fields, historical `partially_paid`/`refunded` values and existing hold data and behavior (PRD §9.9). No guessed backfills, historical status reclassification or dropped columns.

**Next work plan (ordered, minimal):** (1) close source-level technical verification gaps (read-only: native payment paths, locking, outbox/isolation, provider assumptions/guards) — source-level verification report complete, findings remain to be cleared; (2) prepare exact test cases for native Odoo transaction paths, webhook/idempotency/concurrency, using the Step 2 contract; (3) perform approved isolated runtime verification only after separate authorization (including provider webhook header/signature/event-schema/retry/rotation checks); (4) obtain governance acceptance of the M0 evidence package and E5 documentation reconciliation executed 2026-12-18 (Gate 2 already **APPROVED**; do not re-request); (5) request separate Gate 4 implementation authorization; (6) complete backend payment integration and API before mobile work. Do not begin mobile-specific implementation without notifying the Product Owner first (Android Studio/Android SDK will be installed before the Android stage; Xcode only before a later iOS stage).

*End of plan. No Group E implementation starts until Group D passes, API/contract approval is granted, technical verification evidence is accepted and separate implementation authorization is issued.*
