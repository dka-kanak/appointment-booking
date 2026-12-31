# R1 Master Task Tracker — Appointment Booking

> **Single source of truth for remaining R1 execution.** Created from the
> Batch 3 read-only R1 Gap Register Audit (chat report, PO-authorised as source
> for this file on 2026-12-31; the full audit is **not** saved as a repo file —
> see §10 Ambiguities). Baseline code: `main` @ `ebf4389`.

## Progress Dashboard

| Metric | Value |
|---|---|
| **R1 Overall Progress (Batch 3 remaining scope)** | **66.2%** (66.20 / 100 renormalized weighted points earned — Task 0 + Task 1 + Task 2 + Task 3 + Task 5 + Task 6 complete) |
| Implementation progress | 78.8% (55.23 / 70.1 Impl points) |
| Verification / release progress | 36.7% (10.97 / 29.9 Verify points) |
| Completed tasks | 6 of 13 — Task 0 (product decisions/scope freeze, 2026-12-31), Task 1 (booking lifecycle backend, 2026-12-31), Task 2 (booking management UI, 2026-12-31), Task 3 (notification delivery, 2026-12-31), Task 5 (DTO and model fields, 2026-12-31), Task 6 (API and Flutter security, 2026-12-31) |
| In-progress tasks | 0 |
| Blocked tasks | 0 (Task 10/11 runtime subtasks are approval-gated, not yet blocked — see D7) |
| Pending tasks | 5 (T8, T9, T10, T11, T12); T4/T7 descoped tasks excluded |
| Formally descoped items | 2 tasks (T4 drag-drop, T7 reports) + elements: GAP-05 category, GAP-06 engine, GAP-08 preferences, GAP-09 Saved/Promo, GAP-15 monthly — see §4 Task 0 freeze outcomes |
| Deferred-R2 items (excluded from denominator) | 7 groups — see §6 |
| Last updated | 2026-12-31 |
| Latest verified milestone | Task 6 complete (Flutter cleartext Bearer enforcement incl. refresh + authenticated images, `192.168.*` full-IPv4 validation; backend `TOKEN_EXPIRED` vs `UNAUTHENTICATED` distinction; `ValidationError→422`/`AccessError→403` with no `str(exc)` leakage; Flutter 220/220 PASS; backend runtime on disposable DBs `knk_abook_task6_clean01` + `knk_abook_disposable_d3513e3_run06`: all Task-6 tests PASS — session service 47/47, error contract 7/7, image 19/19, auth 46/46 on correctly-named DB, device 34/34, notification 18/18, nearby 28/28; 3 known pre-existing booking-outbox failures reproduced and documented as NOT Task 6 regressions; OTP mock-delivery DB-name-prefix caveat documented in §4 Task 6 closure); prior: Task 5 complete @ `a317f8b` |

Baseline not counted in the % above: Batch 1 (aggregate categories, Category-UI-B
location, OTP-reuse fix) and Batch 2 (OWL dashboard, read-only calendar,
2.3A pivot, Cancellation Rate + Staff Utilization reports) are substantially
complete subject to their documented exceptions (Batch 3 audit §3).
Counting them would inflate remaining-work progress; they are tracked in §2
as COMPLETE-baseline context, not as earned Batch 3 points.

---

## MANDATORY RULES FOR EVERY FUTURE AI SESSION

1. **Always read `docs/R1_TASK_TRACKER.md` before starting R1 work**, plus the
   relevant PRD sections and the task's evidence links.
2. Read-only preflight first: branch, HEAD, staged/modified/untracked files.
   Preserve every existing modification and untracked file.
3. Work **only** on the explicitly requested task/sub-task. Never silently
   expand scope; never mix unrelated work in one execution.
4. Complete tasks sequentially according to dependencies (§4). Parallel work
   only where §4 marks tasks independent.
5. Run focused tests for the touched scope; do not repeat already-passed
   suites unnecessarily. Reuse Batch 1/2 evidence — do not reopen completed
   work without a concrete regression/requirement.
6. **Separate approvals** are required for: source changes, DB writes/upgrades,
   runtime/process/device operations, and Git stage/commit/push. A task
   approval does not imply any of the others.
7. Never touch protected databases or PostgreSQL **5432** without explicit
   authorization. Isolated environments only (see D7).
8. Never make live Razorpay/SMS/FCM calls in R1. Mock/stub testing only (§6).
9. Update this tracker **immediately after each task result**, recording
   PASS / FAIL / BLOCKED and the evidence (test run, report, checklist).
10. Do not mark failed or unverified work complete. Code existing ≠ task done.
11. Never claim R1 is 100% until every required acceptance and release gate
    (Tasks 10–12) is satisfied with evidence.
12. Never make a product decision (D1–D7) on the PO's behalf. Record PENDING
    until the PO answers; descoping changes the denominator only per §3.5.

### Progress reporting (mandatory in every task-completion report)

```
**R1 Overall Progress: XX%**
- Previous verified %:        XX%
- Current verified %:         XX%
- Percentage-point change:    ±XX pp
- Newly completed tasks:      <IDs or none>
- Remaining blockers:         <IDs or none>
- Next recommended task:      <ID>
```

The tracker must be updated **before** reporting the new percentage.

---

## 1. Project Overview

**R1 objective:** complete the first-release (Android, Pay-at-Business-only)
Appointment Booking product — Odoo 20 backend + Flutter customer app — to the
PRD §22 acceptance bar as clarified by PRD §9.11, with the Owner/Manager Odoo
workflows finished (Batch 3 GAP-02 is the critical path).

**R1 includes:** Pay-at-Business booking journey end-to-end; internal Odoo
Mark-as-Paid; complete customer app (auth/catalog/availability/booking/
cancel/reschedule/notifications/profile); Owner/Manager backend workflows and
Odoo UI (dashboard/calendar/reports); retained Razorpay/SMS/FCM code with
safe mocks/stubs for internal testing only.

**R1 excludes (→ §6 R2):** live Razorpay transactions, live SMS/OTP delivery,
live FCM push, token-pair atomicity enhancement, iOS/APNs, Owner/Manager
Flutter app.

**Authoritative links:**

- PRD: [`docs/PRD.md`](PRD.md) — esp. §4.7/§4.8/§8/§9.11/§15/§17/§21/§22
- API contract: [`docs/API_SPECIFICATION.md`](API_SPECIFICATION.md)
- Development plan: [`docs/DEVELOPMENT_PLAN.md`](DEVELOPMENT_PLAN.md)
- Batch 2.3B plan (reports): [`.kilo/plans/batch-2-3b-reports-enhancement-plan-revision-5.md`](../.kilo/plans/batch-2-3b-reports-enhancement-plan-revision-5.md)
- Test history: [`docs/TEST_HISTORY_AND_REGRESSION_PLAN.md`](TEST_HISTORY_AND_REGRESSION_PLAN.md)
- Device checklist: [`docs/CATEGORY_UI_B_DEVICE_ACCEPTANCE_CHECKLIST.md`](CATEGORY_UI_B_DEVICE_ACCEPTANCE_CHECKLIST.md)
- Batch 3 audit: **chat report of 2026-12-31, PO-authorised source for this
  tracker; not saved in repo** (see §10). Gap IDs/scopes below transcribe it.

## 2. Master Gap Register (GAP-01 … GAP-16)

**Count reconciliation (Batch 3 audit summary said "14 gaps"):** the audit's
detailed register defines **16 unique IDs, GAP-01…GAP-16**, all retained here.
No ID is dropped. Overlaps are handled by task mapping, not by merging IDs:
GAP-02 (transitions) ⊃ trigger wiring shared with GAP-08; GAP-03 depends on
GAP-02's reschedule service; GAP-15 (phone/monthly chart) splits across
Task 2 / Task 7. Progress is weighted by **task**, never by counting GAPs,
so overlaps cannot double-count.

Status vocabulary: `OPEN / IN PROGRESS / BLOCKED / COMPLETE / DEFERRED /
DESCOPED`. **No gap is COMPLETE on source existence alone** — acceptance
evidence (§3.3) is required. At Task 0 freeze (2026-12-31): GAP-16
`COMPLETE`, GAP-03/GAP-04 `DESCOPED`, GAP-05/06/08/09/15 `OPEN` with
descoped elements noted, remainder `OPEN` (source implementations exist
for parts, acceptance evidence does not).

| Gap | Description | PRD ref | Pri | Status | Tasks | Acceptance criteria (summary) | Test evidence today | Dependencies |
|---|---|---|---|---|---|---|---|---|
| GAP-01 | Flutter sends Bearer token over cleartext `http://` to remote hosts; `allowCleartextLocal` guard defined but never called | §17.1 | High | **COMPLETE** (T6.1 + T6.4 complete 2026-12-31) | T6.1 | Remote http → no Authorization header + clear error; HTTPS/local unchanged | `mobile/test/bearer_header_test.dart`: remote-http fail-fast (access + refresh + images, nothing sent), HTTPS/local Bearer unchanged, `auth:false` isolation, lookalike-host cases; full Flutter suite **220/220 PASS** | — |
| GAP-02 | No Odoo booking-lifecycle transitions (confirm/reject/check-in/start/complete/no-show/internal cancel/reschedule/create); `_write_lifecycle` allows cancel only; `pending_confirmation` in manual mode cannot be confirmed by anyone | §4.1, §4.7, §13.2 | **Critical** | **COMPLETE** (T1 backend + T2 UI complete 2026-12-31; notification wiring remains in GAP-08/T3) | T1, T2 | Full transition matrix via validated service+UI; audited; generic ORM still blocked | Clean-DB `knk_abook_disposable_t2_clean01`: 228/228 PASS; Phase A1/B browser verification PASS | D2; blocks GAP-03, GAP-08 wiring |
| GAP-03 | Calendar is read-only; no drag-drop reschedule with server validation | §4.8 | Medium | **DESCOPED** (drag-drop; wizard path in T2.2 — D2b, 2026-12-31) | T2.2 (wizard); T4 descoped | Wizard reschedule is the R1 mechanism; calendar stays read-only. Drag-drop post-R1 | `test_appointment_calendar_views` (read-only arch) | GAP-02 (T1.5/T2.2) |
| GAP-04 | §15 residue: service reports + revenue series (daily/weekly/monthly, service-wise) absent; pivot is counts-only by design | §15 | Medium | **DESCOPED** (D3: Batch-2 report set is sufficient for R1, 2026-12-31) | — (T7 descoped) | Batch-2 definition of R1 §15: dashboard + counts pivot + Cancellation Rate + Staff Utilization | Batch 2.3A/2.3B tests (Batch 2 evidence) | — |
| GAP-05 | DTO stubs: staff `specialization/experience_years=None` (no model fields); business `opening/closing_hours=None`; business `category_id` deferred in model | §4.2, §4.5, §5.6/5.9 | Medium | **COMPLETE** (staff fields + hours built and populated per D4b; category element **DESCOPED** — D4c) | T5.1, T5.2 (T5.3 descoped) | Staff fields + hours built and populated; business `category_id` not in R1 | `knk_abook_task5_clean01` (PG 5434): all T5-specific backend tests PASS, 0 errors; Flutter 207/207 PASS; static checks PASS | — |
| GAP-06 | No tax/discount engine; `discount/tax_amount` default 0 ("no engine implemented") | §5.11, §9.1, §11.4 | Medium | **COMPLETE** (zero-only scope frozen — D4a) | T5.4 (reduced) | Payable = server price snapshot; discount/tax displayed 0.00; no engine in R1 | `knk_abook_task5_clean01` (PG 5434): all T5-specific backend tests PASS, 0 errors; Flutter checkout displays Price/Discount 0.00/Tax 0.00/Total server-provided | — |
| GAP-07 | `rescheduled_from_id` always `None` (no lineage stored). *Note:* DTO `payment_reference` null is **correct** for R1 Pay-at-Business; its resolver is R2 (§6) | §7.2, §11.4 | Low | **COMPLETE** (after reschedule, prior slot lineage exposed in DTO/detail per D4b/T5.5) | T5.5 | After reschedule, prior slot lineage exposed in DTO/detail, or descope recorded | `knk_abook_task5_clean01` (PG 5434): `test_reschedule_confirmed_booking` PASS (previous_start/end_datetime snapshot in detail DTO, `rescheduled_from_id=None`); all T5.5 snapshot tests PASS | T1.5 |
| GAP-08 | Notification events unwired: `notify_booking_confirmed/rejected` have no callers; no completed event; `payment_successful/failed` unused; email channel not delivered; no preferences | §8.1–8.4 | High | **COMPLETE** (T3.1–T3.5 & T3.7 complete 2026-12-31; preferences element **DESCOPED** — D5b; live SMTP/FCM/Razorpay remain R2 per §6) | T3 (+T1/T2 triggers); T3.6 descoped | Each lifecycle event → exactly one deduped in-app + email delivery; no reminders for cancelled/rejected; no preference system in R1 | `knk_abook_disposable_t2_clean01`: 273/273 DB + 13/13 pure tests PASS; static checks PASS; physical Android verification deferred to mobile-fixing phase (T10) | GAP-02 |
| GAP-09 | Flutter missing items: Add-to-Calendar, Contact Business, Get Directions, Profile tiles (Saved/Notifications/Privacy/Terms), real Help contacts, promo banner/featured staff, offline cache stance | §5.12, §5.14, §5.15, §16.3 | Medium | OPEN (Saved + Promo/Featured **DESCOPED** — D6d/D6e; rest in scope — D6a/b/c/f) | T9.1–T9.4, T9.7, T9.8 (T9.5/T9.6 descoped) | PO-kept items work from real data; no fabricated contacts/content | Existing widget tests (pre-scope) | — |
| GAP-10 | No physical-device acceptance evidence (Category-UI-B checklist A–H unchecked; no device records in repo) | §5.7.1/5.7.2, §20 | High | OPEN | T10 | Checklist A–H evidenced + full journey on device | None (checklist PENDING separate approval) | D7 (device auth) |
| GAP-11 | No fresh-install/upgrade/full-regression evidence at HEAD; historical runs predate Batch 1/2; payment upgrade/hooks unverified; C1-R1 DB races opt-in-unrun; wall-clock cron unobserved | §20, §22 | High | OPEN | T11 | Fresh install (both modules) + upgrade + 0-fail full suites at final HEAD + C1-R1 + cron observation | Historical REPORTED counts only (TEST_HISTORY) | D7; all code tasks done |
| GAP-12 | Release readiness: debug signing key, no prod env/secret provisioning, no backup/restore drill or runbook | Stage 10, §22 | Medium | OPEN | T12 | Non-debug signed release build; restore drill succeeds; runbook reviewed — or formally deferred post-acceptance | None yet | GAP-11, D7 (restore drill) |
| GAP-13 | `TOKEN_EXPIRED` not distinguished on protected routes (always `UNAUTHENTICATED`); `AccessError→400 INVALID_REQUEST` leaking `str(exc)` | API §1.6/§3.3, §17 | Low | **COMPLETE** (T6.2 + T6.3 + T6.4 complete 2026-12-31) | T6.2, T6.3 | Expired → `401 TOKEN_EXPIRED`; revoked → `401 UNAUTHENTICATED`; validation → `422 VALIDATION_ERROR`, no internal text | Runtime-verified on disposable DBs (PG 5434): session-service detailed-outcome tests 47/47, protected-route expired/revoked/invalid/session-expired HTTP tests across auth/booking/device/notification/image controllers PASS, `test_api_error_contract` 7/7 (422/403/503/500 + domain passthrough + leak assertions) | — |
| GAP-14 | §14 menus absent as navigation (Today's/Upcoming/Pending/Cancelled actions, Staff Schedules, Configuration group) though filters/settings exist | §14 | Low | OPEN | T8 | Each §14 item reachable ≤2 clicks, correct domain/groups | None yet | — |
| GAP-15 | Dashboard: today's list omits customer phone; no monthly-revenue series (§4.1 chart list) | §4.1 | Low | **COMPLETE** (phone delivered in T2.4; monthly-series element **DESCOPED** — D3) | T2.4 (T7.1 descoped) | Today's list includes customer phone; no monthly series in R1 | `TestBookingManagementUI` + `TestDashboardViews` + Phase A1/B browser checks (`+1-555-0300`) | — |
| GAP-16 | Doc inconsistency: PRD §22 "both payment options" vs §9.11; Gate-4 "NOT GRANTED" lines vs committed M2–M5; T0 unsigned | §9.11 vs §22 | Low | **COMPLETE** (D1 option A executed 2026-12-31: §22 amended to R1 Pay-only; Gate-4 lines retained as historical NOT GRANTED with §9.11 precedence recorded here — no signed instrument asserted) | T0.1, T0.6 | R1 acceptance cites unambiguous §22 (Pay-at-Business-only) | PRD §22 diff (this task); `git diff --check` PASS | — |

## 3. Progress Calculation Method (binding for all future sessions)

1. **Denominator = 100 points** = approved Batch 3 remaining scope, split
   across Tasks 0–12 (§4). Weights reflect approved scope/effort, fixed at
   tracker creation. Batch 1/2 baseline and R2 (§6) are **excluded**.
2. **Worked example / sub-weights:** every sub-task carries points that sum
   to its task total (§4 tables). A sub-task earns its points **only** when
   its acceptance criteria pass with recorded evidence (test run ID/result,
   browser/device checklist, report file). Code written, or source-audited,
   earns **0**.
3. **Two sub-totals are always reported separately:**
   - *Implementation progress* = earned `Impl` points ÷ total `Impl` points.
   - *Verification/release progress* = earned `Verify` points ÷ total
     `Verify` points (Tasks 10/11 are entirely Verify; each task also has
     Verify subtasks).
   - *Overall* = total earned ÷ 100. The three numbers must reconcile:
     overall points = impl-earned + verify-earned.
4. **Statuses:** a sub-task is `COMPLETE` only with evidence; `FAIL`/
   `BLOCKED` earn 0 and are recorded with reason. Partial credit only where
   a sub-task's own criteria enumerate separable items (record which).
5. **Descoping:** formally descoped scope (PO decision recorded in §5) is
   removed from both numerator and denominator; the change, old denominator
   and new denominator are logged in the task's evidence cell. Never silently
   renormalise. Never invent completion evidence or percentages.
   **Task 0 freeze renormalisation (2026-12-31, PO decisions D1–D6):**
   descoped/reduced points removed — T4 drag-drop 5 + T7 7 + T3.6 0.5 +
   T5.3 1 + T5.4 reduction 1.5 + T9.5 1.5 + T9.6 1
   = 5 + 7 + 0.5 + 1 + 1.5 + 1.5 + 1 = **17.5 removed**.
   (T5.4 note: its own weight *falls* 2 → 0.5, a −1.5 delta to that
   sub-task; as a removal from the denominator it therefore contributes
   **+1.5** removed. Writing it as "−1.5" inside the removal sum was the
   Task 0 reporting ambiguity corrected 2026-12-31 — totals unchanged.)
   (denominator 100 → 82.5 in-scope), then remaining task weights scaled
   ×100/82.5 and rounded to integers summing to 100:
   T0 6→**7**, T1 18→**22**, T2 12→**15**, T3 8→**9** (7.5 in-scope),
   T4 5→**0 DESCOPED**, T5 7→**5** (4.5 in-scope), T6 6→**7**, T7 7→**0 DESCOPED**,
   T8 3→**4**, T9 10→**9** (7.5 in-scope), T10 6→**7**, T11 8→**10**, T12 4→**5**.
   Sub-task points in §4 remain the *original relative* weights within each
   task; earned task points = renormalized task weight × (earned in-scope
   sub-task points ÷ in-scope sub-task points). Impl total = 70.1 pts,
   Verify total = 29.9 pts under this method.
6. **Never 100%** until Tasks 10, 11 and 12 gates pass (device, fresh
   install/regression, release) or are formally descoped by the PO.

Current earned (2026-12-31, Task 0 + Task 1 + Task 2 + Task 3 + Task 5 + Task 6 complete): **Impl 55.23 points,
Verify 10.97 points → Overall 66.20 points = 66.2%** (Impl 55.23/70.1 = 78.8%;
Verify 10.97/29.9 = 36.7%). *(This paragraph previously lagged the Task 5 closure
recorded in §7; corrected at Task 6 closure to the cumulative total.)*

## 4. Task Roadmap (Task 0–12)

Conventions: **Pts** = weight (§3). **Type:** `I`=implementation,
`V`=verification. **Gate** = approval needed before executing that subtask
(S=source-change approval, DB=separate DB/runtime approval (D7),
DEV=device approval (D7), GIT=separate Git approval). All subtasks start
`PENDING`. Evidence cell = link/result once done (must be filled before any
points are earned).

### Task 0 — Product Decisions and Scope Freeze · **7 pts (renormalized)** · **COMPLETE 2026-12-31** · GAP-16 (+scopes GAP-03/04/05/06/08/09)

| ID | Sub-task (objective/scope) | Pts/Type | Deps | Expected files | Acceptance criteria | Gate |
|---|---|---|---|---|---|---|
| T0.1 | Record D1: PRD §22 + Gate-4 wording freeze (apply T0 E1/E3 or precedence note) | 2 I | — | `docs/PRD.md`, `docs/API_SPECIFICATION.md`, `docs/DEVELOPMENT_PLAN.md` (status lines only) | PO-signed decision text in §5; docs consistent | S |
| T0.2 | Record D2: lifecycle transition set/roles + calendar drag-vs-wizard | 1 I | — | this tracker §5 | D2 answered in §5 | — |
| T0.3 | Record D3: §15 reports scope for R1 | 1 I | — | this tracker §5 | D3 answered; GAP-04/15-monthly in or formally descoped | — |
| T0.4 | Record D4+D5: tax/discount, DTO fields, email/preferences scope | 1 I | — | this tracker §5 | D4, D5 answered | — |
| T0.5 | Record D6: Flutter extras itemised + POS/Hindi stance | 0.5 I | — | this tracker §5 | D6 answered per item | — |
| T0.6 | Scope-freeze review: every GAP mapped to in-scope or descoped (log denominator changes per §3.5) | 0.5 V | T0.1–T0.5 | this tracker §§2–5 | Freeze note + GAP→task matrix signed off by PO | — |

**Task 0 freeze outcomes (PO-confirmed 2026-12-31, T0.6):** D1 §22-only
amendment (GAP-16 COMPLETE; Gate-4 lines remain historical); D2a §13 role
split (T1/T2 scope unchanged); D2b wizard-only (T4/GAP-03-drag DESCOPED);
D3 Batch-2 reports sufficient (T7/GAP-04/GAP-15-monthly DESCOPED);
D4a zero-only tax/discount (T5.4 reduced to 0.5 rel. pts: record zero-only +
display 0.00 checks at T5); D4b build staff fields + hours (T5.1/T5.2);
D4c business category DESCOPED (T5.3); D5a email built (T3.4); D5b
preferences DESCOPED (T3.6); D6a/b/c/f built (T9.1–T9.4, T9.7); D6d Saved
DESCOPED (T9.5); D6e Promo/Featured DESCOPED (T9.6); D6g POS out + Hindi
deferred (no points); D7 record-now/request-later (authorisations NOT
granted by Task 0). Renormalisation per §3.5.6. Task 0 earns full
7 renormalized points (Impl 6.4 + Verify 0.6).

### Task 1 — Booking Lifecycle Backend · **22 pts (renormalized)** · GAP-02 (core), GAP-07(dep), GAP-08(triggers)

| ID | Sub-task | Pts/Type | Deps | Expected files | Acceptance criteria | Gate |
|---|---|---|---|---|---|---|
| T1.1 | Transition policy matrix (status×actor×action) + service design, incl. extending `_write_lifecycle` without generic-write backdoor | 2 I | T0.2 | `models/appointment_booking.py`, `services/booking_service.py` (design note in code/test docstrings) | Matrix reviewed; guards enumerated (admin included) | S |
| T1.2 | Confirm + Reject (reason mandatory) internal transitions | 3 I | T1.1 | same as T1.1 | `pending_confirmation→confirmed`; reject w/ reason + chatter; wrong-actor/state denied | S |
| T1.3 | Check-in / Start / Complete / No-show transitions | 3 I | T1.1 | same | Happy-path chain works; illegal jumps rejected; terminal states fail closed | S |
| T1.4 | Internal cancel (draft/internal statuses) reusing validated cancel flow | 2 I | T1.2 | `services/booking_service.py` | Internal cancel w/ reason; slot freed; payment_status untouched | S |
| T1.5 | Internal reschedule entry delegating to `_reschedule_atomic` (same-record, atomic swap) | 2 I | T1.1 | same | Success/failure parity with customer reschedule; original intact on failure | S |
| T1.6 | Internal booking creation via atomic flow (or T0.2 descope) | 2 I | T1.1 | same, `views/booking_views.xml` (hook) | Manager-created blocking booking only via atomic path; generic create still blocked | S |
| T1.7 | Chatter/audit note on every transition | 1 I | T1.2–T1.6 | `models/appointment_booking.py` | Each transition leaves audit message with actor+reason where applicable | S |
| T1.8 | Guard regression: generic ORM writes still cannot set status/payment fields (incl. admin) | 1 V | T1.2–T1.7 | tests only | Existing guard tests + new transition-adjacent probes PASS | S (test code) |
| T1.9 | Focused tests: transition matrix (Manager/Staff/Admin/Portal × statuses) | 2 V | T1.2–T1.7 | `tests/test_booking_service.py`, `tests/test_appointment_booking.py` (additions) | Matrix green on isolated DB (D7 run approval at execution time) | S + DB |

### Task 2 — Odoo Booking Management UI · **15 pts (renormalized)** · **COMPLETE 2026-12-31** · GAP-02 (UI), GAP-15(phone)

| ID | Sub-task | Pts/Type | Deps | Expected files | Acceptance criteria | Gate |
|---|---|---|---|---|---|---|
| T2.1 | Booking-form lifecycle buttons (confirm/reject/check-in/start/complete/no-show/cancel) wired to T1, group/domain-guarded | 3 I | T1.2–T1.4 | `views/booking_views.xml`, `models/appointment_booking.py` (button methods) | Buttons visible/actionable only in valid states; server re-validates | S |
| T2.2 | Reschedule wizard (new `wizard/` per PRD §3.3) using T1.5 | 3 I | T1.5 | `wizard/appointment_reschedule_wizard.py` (new), `views/booking_views.xml`, `__manifest__.py`, `tests/__init__.py` | Wizard reschedules same record; occupied slot rejected w/ message | S |
| T2.3 | Dashboard quick actions on today's/recent list (navigate + actionable states) | 2 I | T2.1 | `static/src/dashboard/**`, `models/appointment_dashboard.py` | Quick actions match §4.1; no action offered that server would reject | S |
| T2.4 | Today's list: add customer phone to provider + OWL row | 1 I | — | `models/appointment_dashboard.py`, `static/src/dashboard/components/dashboard_recent_appointments.*` | Phone rendered (access-filtered as today) | S |
| T2.5 | Mark-as-Paid UI regression (button/dialog/eligibility unchanged) | 1 V | T2.1 | tests only | `test_mark_as_paid` green; no lifecycle change broke eligibility | S + DB |
| T2.6 | Browser verification of T2 flows | 2 V | T2.1–T2.5 | evidence note in this tracker | Screenshots/checklist recorded; defects logged as FAIL not fixed silently | DB |

**Task 2 closure outcomes (2026-12-31):** T2.1–T2.6 **COMPLETE**
(**+15.00 renormalized pts**: Impl `11.25` [T2.1 `3.75`, T2.2 `3.75`, T2.3 `2.50`,
T2.4 `1.25`] + Verify `3.75` [T2.5 `1.25`, T2.6 `2.50`]). Wizard security fix
applied (`_check_booking_authorized`, `create()`/`write()` guards,
`compute_sudo=False` on related fields; 2 regression tests added). Clean-DB
`knk_abook_disposable_t2_clean01`: **228/228 PASS** (`0` fail, `0` error).
Browser verification (DOM/text/console/network, no screenshots) on
`knk_abook_disposable_t2_run01` passed **Phase A1 (Manager `manager1`)** and
**Part B (Staff `staff1`)** with zero unexpected HTTP ≥400 errors; Mark-as-Paid
dialogs verified Discard-only on both Dashboard and booking form.
*Intentional scope boundary:* Phase A2 state-mutating browser clicks were
excluded per PO approval (covered by the 228/228 backend lifecycle/payment
tests). *Non-blocking deferred UX finding (not fixed in Task 2):* selecting
`Custom Date Range` in `dashboard.js` (`onRangeChange`) immediately fires
`get_dashboard_data` before `From`/`To` dates are filled, briefly flashing
`ValidationError: Custom range requires both start and end dates.` (works
cleanly once dates are entered and `Apply range` is clicked). *Minor note:*
cross-staff/cross-business hidden-record isolation is covered by backend tests
(`t2_run01` holds only Business 24 / Staff 30).

### Task 3 — Notification Event Wiring and Delivery · **9 pts (renormalized; T3.6 descoped)** · **COMPLETE 2026-12-31** · GAP-08

| ID | Sub-task | Pts/Type | Deps | Expected files | Acceptance criteria | Gate |
|---|---|---|---|---|---|---|
| T3.1 | Fire `notify_booking_confirmed` from confirm transition (T1.2) | 1.5 I | T1.2 | `services/booking_service.py` (or booking model hooks) | Exactly one deduped event per confirm | S |
| T3.2 | Fire rejected + completed notifications (add completed notify method) | 1.5 I | T1.2, T1.3 | `services/appointment_notification_delivery_service.py` | One event each; terminal-state correct | S |
| T3.3 | Wire `payment_successful/failed` event creation for R1-available paths (mock-scope only; live = R2) | 1 I | T3.1 | delivery service + payment-module hooks | Events created in mock tests; no live provider call | S |
| T3.4 | Email channel delivery (`mail.mail` queue) for notification deliveries | 2 I | — | `services/appointment_notification_delivery_service.py`, `models/appointment_notification_delivery.py` | Email deliveries queued/recorded; failure retries per policy; no PII/secrets in logs | S |
| T3.5 | Reminder due-gating: deliveries only processed at/after `scheduled_datetime`; verify cron behaviour | 1 I | — | delivery service | Reminder created but not sent early; cancelled/rejected excluded | S |
| T3.6 | Notification preferences API/UI **iff** D5 requires; else record descope | 0.5 I | D5 | (TBD by D5) | Implemented per spec **or** descope logged in §5 — **DESCOPED (D5b)** | S |
| T3.7 | Tests: event→delivery matrix, dedup, exclusions, email queue | 0.5 V | T3.1–T3.6 | `tests/test_api_device_notification_service.py` | Green on isolated DB | S + DB |

**Task 3 closure outcomes (2026-12-31):** T3.1–T3.5 & T3.7 **COMPLETE**; T3.6
remains **DESCOPED** (D5b). Earned **`+9.00` renormalized pts** (`9 × 7.0/7.5 =
8.40` Impl + `9 × 0.5/7.5 = 0.60` Verify). Existing `booking_created` and
`rescheduled` behavior and dedup keys preserved; zero live SMTP/FCM/Razorpay
calls (`mail.mail.send()` never called; queue-only). Independent audit findings
fixed (`Markup('<br/>')` HTML newline escaping in `_queue_email_record()`,
`<br/>`/`&lt;br/&gt;` assertions, `booking_created` email preservation test,
and 4 detached-worker tests covering email queuing, lost-lease `mail.mail`
cleanup, rollback/retry, and terminal reminder exclusion). Verification on
`knk_abook_disposable_t2_clean01` (PostgreSQL 5434): **273/273 DB tests PASS**
(`0` fail, `0` error), **13/13 pure unit tests PASS**, static checks
(`PY_AST_OK`, `GIT_DIFF_CHECK_OK`) PASS. *Deferred (non-blocking):* physical
Android notification verification (inbox rendering, unread/mark-read, tap
navigation, mock push check) is deferred to the later mobile-side fixing phase
(Task 10).

### Task 4 — Calendar Rescheduling · **0 pts — DESCOPED 2026-12-31 (D2b wizard-only; rows below retained for history, earn no points)** · GAP-03

| ID | Sub-task | Pts/Type | Deps | Expected files | Acceptance criteria | Gate |
|---|---|---|---|---|---|---|
| T4.1 | Implement D2 outcome: drag-enabled calendar **or** wizard-from-calendar design | 1 I | T0.2, T2.2 | `views/calendar_views.xml` (plan in tracker evidence) | Chosen mechanism documented; read-only default preserved until safe | S |
| T4.2 | Server-validated reschedule path from calendar (atomic; write() routing cannot bypass) | 2 I | T4.1, T1.5 | `views/calendar_views.xml`, `models/appointment_booking.py` | Valid move succeeds atomically; invalid move leaves booking unchanged | S |
| T4.3 | Occupied/invalid-slot rejection UX (message, no silent loss) | 1 V | T4.2 | tests + browser check | Rejection evidenced | S + DB |
| T4.4 | Calendar tests (arch, filters, reschedule path, groups) | 1 V | T4.2 | `tests/test_appointment_calendar_views.py` | Suite green | S + DB |

### Task 5 — DTO and Model Fields · **5 pts (renormalized; T5.3 descoped, T5.4 reduced)** · GAP-05, GAP-06, GAP-07

| ID | Sub-task | Pts/Type | Deps | Expected files | Acceptance criteria | Gate |
|---|---|---|---|---|---|---|
| T5.1 | Staff `specialization` + `experience_years` fields (+views+DTOs) or descope | 1.5 I | D4 | `models/appointment_staff.py`, `views/staff_views.xml`, `controllers/{staff,service}_controller.py`, Flutter `models.dart` (consume) | DTO returns configured values; null only when unset — or descope logged | S |
| T5.2 | Business `opening_hours/closing_hours` derived from `working_schedule_id` in DTO | 1.5 I | D4 | `controllers/business_controller.py` (+helper) | Server-formatted values match schedule; empty schedule → explicit null | S |
| T5.3 | Business `category_id` model/view/DTO **iff** D4 requires; else descope | 1 I | D4 | `models/appointment_business.py`, `views/business_views.xml`, `controllers/business_controller.py` | Field enforced/integrity-checked; filter behaviour documented — or descope logged | S |
| T5.4 | Tax/discount: server computation into payable snapshot **or** zero-only recorded (D4) | 2 I | D4 | `models/appointment_booking.py`, `controllers/booking_controller.py`, Flutter checkout display | Payable breakdown server-derived; zero-payable path intact; client amounts never trusted | S |
| T5.5 | `rescheduled_from_id` lineage storage + DTO exposure | 1 I | T1.5 | `models/appointment_booking.py`, `controllers/booking_controller.py` | Post-reschedule DTO shows prior slot lineage | S |

**Task 5 closure outcomes (2026-12-31):** T5.1, T5.2, T5.4, T5.5 **COMPLETE**; T5.3 **DESCOPED (D4c)**. Earned **`+5.00`** renormalized pts (Impl `5.00`, all sub-tasks Type I). Backend verification on disposable `knk_abook_task5_clean01` (PostgreSQL 5434): **299 tests executed across 8 Task 5 regression classes; all Task 5-specific tests PASS; 0 errors.** Exactly 3 known pre-existing notification outbox assertion failures (`test_cancel_pending_payment_outbox_single_event_and_no_payment_side_effect` ×2 `hold='active'`/`hold='expired'`, `test_create_booking_replays_after_selected_option_disabled`) — outside Task 5 scope, transparently documented, NOT claimed as Task 5 regressions. Flutter: **207/207 PASS**; analyze 0 errors, 2 pre-existing warnings. Module `knk_appointment_booking` installed; all 4 required schema columns verified (`appointment_staff.specialization`, `appointment_staff.experience_years`, `appointment_booking.previous_start_datetime`, `appointment_booking.previous_end_datetime`). Pre-run SQL + filestore backups preserved. *Accepted Low finding:* Odoo `fields.Integer` cannot distinguish unset from explicit 0 at ORM level (both coerce to `0`). Approved contract: unset → API `0`, explicit `0` → API `0`, positive → actual value; `specialization` (Char) → `null` when unset. No source/Db/runtime/Git changes in this closure step; documentation only.

### Task 6 — API and Flutter Security · **7 pts (renormalized)** · **COMPLETE 2026-12-31** · GAP-01, GAP-13

| ID | Sub-task | Pts/Type | Deps | Expected files | Acceptance criteria | Gate |
|---|---|---|---|---|---|---|
| T6.1 | Cleartext enforcement: no Bearer (or fail-fast) for non-HTTPS non-local hosts in `ApiClient` + image provider | 2 I | — | `mobile/lib/core/{config,api_client,authenticated_image_provider}.dart` | Remote-http case blocked in tests; emulator/LAN/HTTPS unchanged | S |
| T6.2 | Backend `TOKEN_EXPIRED` distinction (expired-access vs revoked) through session service | 2 I | — | `services/appointment_session_service.py`, `controllers/api_base.py`, `controllers/auth_controller.py` | Expired→`401 TOKEN_EXPIRED`; revoked→`401 UNAUTHENTICATED`; no oracle leak beyond spec | S |
| T6.3 | Error mapping: model `ValidationError→422 VALIDATION_ERROR`; remove `str(exc)` leakage | 1 I | — | `controllers/api_base.py` | No internal exception text in bodies; stable codes | S |
| T6.4 | Tests: bearer-header remote-http, token-distinction, error-contract | 1 V | T6.1–T6.3 | `mobile/test/bearer_header_test.dart`, `tests/test_api_auth_*.py`, `tests/test_api_session_service.py` | Green (Flutter unit + isolated DB) | S (+DB for backend) |

**Task 6 closure outcomes (2026-12-31):** T6.1–T6.4 **COMPLETE**. Earned **`+7.00`** renormalized pts (Impl `5.83` [2+2+1 rel. pts ×7/6] + Verify `1.17` [1 rel. pt ×7/6]). *T6.1:* shared `AppConfig.isSecureOrLocalDev` policy fail-fast in `ApiClient` (incl. refresh path) and `AuthenticatedImageProvider`; `auth:false` never attaches stored tokens; `192.168.*` tightened to full dotted-quad IPv4 during T6.4 (lookalike-hostname bypass closed). *T6.2:* detailed session authentication outcome (`expired` only for a genuine token on a live session; revoked/unknown/session-expired indistinguishable) → `401 TOKEN_EXPIRED` vs `401 UNAUTHENTICATED` on all protected routes; legacy `authenticate_access_token` contract preserved. *T6.3:* `ValidationError→422 VALIDATION_ERROR`, `AccessError→403 FORBIDDEN`, fixed client-safe messages, no `str(exc)` anywhere in controllers; domain-error passthrough and generic safe `500` preserved (API_SPEC §1.6). *Verification:* Flutter **220/220 PASS** + analyze clean on touched files; backend runtime on disposable DBs `knk_abook_task6_clean01` + `knk_abook_disposable_d3513e3_run06` (isolated PG 5434): main run **304 tests** — all Task-6 tests PASS (session service 47/47, error contract 7/7, device 34/34, notification 18/18, nearby 28/28, expired-token HTTP checks on auth/booking/device/notification/image), `TestAuthController` **46/46 PASS** on the correctly-named DB, `TestCustomerImageController` **19/19 PASS** after two test-only latent-defect fixes (`revoke_reason='logout'` valid selection; same-business `category_id` on fixture services). *Documented non-Task-6 caveats (not regressions):* 3 known pre-existing booking-outbox assertion failures reproduced in `TestBookingController`; OTP request tests return `503` on DB names outside the mock-delivery fixture prefixes (`abook20_e2*`, `knk_abook_disposable_d3513e3_run*`) — environmental, green on correctly-named DB. Pre/post-install SQL + filestore backups and full logs preserved under `/Users/kanak/abook20-e2/task6_backup/` and `task6auth_backup/`; both disposable DBs retained; protected DBs and PG 5432 untouched. Documentation-only closure step: no Git staging/commit.

### Task 7 — Reports and Dashboard Completion · **0 pts — DESCOPED 2026-12-31 (D3 Batch-2 sufficient; rows retained for history)** · GAP-04, GAP-15(monthly)

| ID | Sub-task | Pts/Type | Deps | Expected files | Acceptance criteria | Gate |
|---|---|---|---|---|---|---|
| T7.1 | Monthly revenue/booking-value series chart (currency-separated) **iff** D3; else descope | 2 I | D3 | `models/appointment_dashboard.py`, `static/src/dashboard/**` | Series matches hand-calc; currencies never mixed | S |
| T7.2 | Service reports: most/least booked, service-wise cancellation (native views/models per Batch-2 pattern) | 2 I | D3 | `views/report_views.xml` (+models if needed), `tests/test_appointment_reports_views.py` | Figures verified vs fixtures; isolation holds | S |
| T7.3 | Revenue reports: daily/weekly/monthly + service-wise + payment-status analysis, never equating booking value with collected cash | 2 I | D3 | dashboard/report models + views | §15 wording honoured; Pay-at-Business never shown as collected | S |
| T7.4 | Report tests (hand-calculated, isolation, zero-denominator) | 1 V | T7.1–T7.3 | `tests/test_appointment_reports_views.py`, `tests/test_dashboard_views.py` | Green on isolated DB | S + DB |

### Task 8 — Odoo Menus and Navigation · **4 pts (renormalized)** · GAP-14

| ID | Sub-task | Pts/Type | Deps | Expected files | Acceptance criteria | Gate |
|---|---|---|---|---|---|---|
| T8.1 | Appointments submenu actions: Today's / Upcoming / Pending Confirmation / Cancelled (pre-filtered) | 1 I | — | `views/menu_views.xml`, `views/booking_views.xml` | Each opens correctly-domained list, group-guarded | S |
| T8.2 | Staff Schedules + Configuration menu group (Working Schedules, Booking/Reminder/Cancellation/API settings entry points) | 1 I | — | `views/menu_views.xml` (+links) | Every §14 item reachable ⌈2 clicks | S |
| T8.3 | Menu/action load tests | 1 V | T8.1–T8.2 | `tests/test_dashboard_views.py` (or existing view tests) | Actions load; groups enforced | S + DB |

### Task 9 — Flutter Customer App Completion · **9 pts (renormalized; T9.5/T9.6 descoped)** · GAP-09

| ID | Sub-task | Pts/Type | Deps | Expected files | Acceptance criteria | Gate |
|---|---|---|---|---|---|---|
| T9.1 | Add-to-Calendar from success + detail screens (generated calendar entry; no backend change) | 2 I | D6 | `mobile/lib/screens/{booking_flow,account_screens}.dart` (+helper) | Entry matches booking date/time/TZ/service | S |
| T9.2 | Contact Business + Get Directions (fetch business; `tel:`/WhatsApp/maps intents) | 2 I | D6 | `account_screens.dart`, `home_screens.dart`, `data/repositories.dart`, `pubspec.yaml` (intent pkg if approved) | Actions use real business phone/`google_maps_url`; absent data → graceful hide | S |
| T9.3 | Profile tiles: Notifications shortcut, Privacy Policy, Terms & Conditions | 1.5 I | D6 | `account_screens.dart` | Tiles navigate to real content lists; no dead ends | S |
| T9.4 | Help & Support with configured contacts (replace static placeholder) | 0.5 I | D6 | `account_screens.dart` (+config source per D6) | Contact shown from config/business data, not hard-coded fiction | S |
| T9.5 | Saved Businesses **iff** D6 pulls into R1 (note §23 conflict); else descope | 1.5 I | D6 | models/controllers (new) + Flutter profile/detail | Save/list/unsave works isolated per customer — or descope logged | S |
| T9.6 | Home promo banner + featured staff **iff** data source decided (D6); else descope | 1 I | D6 | `home_screens.dart` (+backend source if any) | Content from backend; empty → section hidden | S |
| T9.7 | Offline stance: cache non-sensitive catalogue/bookings with stale indicator; **never** cache availability as guarantee | 1 I | — | `mobile/lib/data/repositories.dart`, `mobile/lib/core/*` | Offline shows cached + stale warning; booking attempt fails safe w/ idempotent retry | S |
| T9.8 | Widget/unit tests for T9.1–T9.7 | 0.5 V | T9.1–T9.7 | `mobile/test/*.dart` | Green via `flutter test` (no DB) | S |

### Task 10 — Physical Device Acceptance · **7 pts renormalized (all Verify)** · GAP-10

| ID | Sub-task | Pts/Type | Deps | Expected files | Acceptance criteria | Gate |
|---|---|---|---|---|---|---|
| T10.1 | D7 device authorisation + session-preservation plan (no logout/OTP/reinstall) | 1 V | D7 | evidence note here | Written authorisation recorded; existing session preserved | DEV |
| T10.2 | Category-UI-B checklist A–H execution (Realme 11 Pro) | 3 V | T10.1, T9 code-complete for checked areas | `docs/CATEGORY_UI_B_DEVICE_ACCEPTANCE_CHECKLIST.md` (ticks+notes only when executed) | Every A–H item PASS or logged defect | DEV |
| T10.3 | Full R1 journey on physical device (register→book Pay-at-Business→cancel/reschedule→notifications in-app) | 2 V | T10.2 | evidence note here | Journey completes; screenshots/text evidence recorded without PII leaks | DEV |

### Task 11 — Fresh Install, Upgrade and Full Regression · **10 pts renormalized (all Verify)** · GAP-11

| ID | Sub-task | Pts/Type | Deps | Expected files | Acceptance criteria | Gate |
|---|---|---|---|---|---|---|
| T11.1 | D7 isolated-DB authorisation (exact DB name/port/operator; 5434-class isolation, never 5432/protected) | 1 V | D7 | evidence note here | Written authorisation naming operation+target | DB |
| T11.2 | Fresh install of core + payment modules on clean isolated DB | 2 V | T11.1, T1–T9 code-complete | run log reference | Installs clean; hooks/migrations pass; no Enterprise deps | DB |
| T11.3 | Upgrade path: prior-version DB → HEAD (data preserved: bookings/sessions/credentials) | 1.5 V | T11.2 | run log reference | Upgrade succeeds; spot-checks pass; legacy values readable | DB |
| T11.4 | Full backend regression: core + payment integration + pure suites at final HEAD | 2 V | T11.3 | run log reference | 0 fail/0 error (skips explained); counts recorded | DB |
| T11.5 | Full Flutter suite at final HEAD | 0.5 V | T9.8 | run log reference | 0 fail; counts recorded | S (run only) |
| T11.6 | C1-R1 disposable-DB race opt-in run + wall-clock cron observation | 1 V | T11.4 | run log reference | Race harness executes (not skipped); cron fires on schedule | DB |

### Task 12 — Release Readiness · **5 pts (renormalized)** · GAP-12

| ID | Sub-task | Pts/Type | Deps | Expected files | Acceptance criteria | Gate |
|---|---|---|---|---|---|---|
| T12.1 | Android release signing (non-debug keystore config, no secrets in repo) | 1.5 I | T11 PASS | `mobile/android/app/build.gradle.kts` (+git-ignored key props) | Release build signs with release key; debug path untouched | S (+GIT for keystore handling policy) |
| T12.2 | Production environment + secret provisioning design executed/recorded | 1 I | D7-prod (separate) | `odoo/knk_appointment_booking_payment/DEPLOYMENT.md` (extension) | Env vars/keyring provisioning documented & reviewed; local-dev launcher not used as prod mechanism | S + DB(prod, separate) |
| T12.3 | Backup → restore drill on isolated DB | 1 V | T12.2 | evidence note here | Restore succeeds; app smoke passes on restored DB | DB |
| T12.4 | Operations runbook (cron logs, failure recovery, rollback) | 0.5 I | T11, T12.3 | `docs/` runbook (new file requires its own approval scope) | Runbook reviewed against PRD §19/Stage 10 | S |

## 5. Product Decisions (D1–D7) — RESOLVED 2026-12-31 (PO-confirmed in Task 0)

All choices below were explicitly confirmed by the Product Owner on
2026-12-31 via the Task 0 decision workflow (batches: D1+D2, D3+D4, D5+D6a–c,
D6d–g+D7). Rationale recorded is the PO-confirmed option + its Batch 3
recommendation basis. Unaffected scope remains as written in §4.

| ID | Decision (exact intent) | Status / PO choice 2026-12-31 | Affected GAPs & scope change |
|---|---|---|---|
| D1 | §22/Gate-4 vs §9.11 Pay-only | **RESOLVED — Amend §22 only.** §22 bullet replaced with R1 Pay-at-Business-only criterion (online deferred R2, mock tests only). Gate-4 lines **unchanged** (historical NOT GRANTED); §9.11 precedence recorded here. No signed instrument asserted | GAP-16 COMPLETE; T0.1 done |
| D2a | Lifecycle transitions/roles | **RESOLVED — PRD §13 split.** Manager+Admin: all transitions incl. Mark-as-Paid. Staff: check-in/start/complete/notes on own assigned only. Portal/customer: none in Odoo | GAP-02 scope as T1/T2 written |
| D2b | Calendar mechanism | **RESOLVED — Wizard only.** Calendar stays read-only; reschedule via wizard (T2.2). True drag-drop post-R1 | GAP-03-drag + T4 DESCOPED (5 pts → 0, rebalanced §3.5.6) |
| D3 | §15 reports scope | **RESOLVED — Batch-2 set sufficient** (dashboard + counts pivot + Cancellation Rate + Staff Utilization = R1 §15 definition) | GAP-04, GAP-15-monthly, T7 DESCOPED (7 pts → 0) |
| D4a | Tax/discount | **RESOLVED — Zero-only R1.** Payable = server price snapshot; discount/tax 0.00 displayed; engine post-R1 (no tax rules invented) | GAP-06 scope frozen zero-only; T5.4 reduced |
| D4b | Staff fields + hours | **RESOLVED — Build both** (specialization/experience_yrs; opening/closing hours from schedule) | GAP-05 (part) in scope: T5.1/T5.2 |
| D4c | Business category_id | **RESOLVED — Descope R1** (service-category aggregate remains discovery mechanism) | GAP-05 (part) + T5.3 DESCOPED |
| D5a | Email notifications | **RESOLVED — Build** (mail.mail queue; no live sends in R1 tests) | GAP-08 email in scope: T3.4 |
| D5b | Notification preferences | **RESOLVED — Defer/descope R1** (all customers receive all types) | GAP-08 (part) + T3.6 DESCOPED |
| D6a | Add to Calendar | **RESOLVED — Build** (client .ics/intent; T9.1) | GAP-09 (part) |
| D6b | Contact + Directions | **RESOLVED — Build both** (tel/WhatsApp/maps intents; hidden if data absent; T9.2) | GAP-09 (part) |
| D6c | Profile tiles + Help | **RESOLVED — Build both** (tiles to real screens; Help from business phone/email, no invented desk/legal text; T9.3/T9.4) | GAP-09 (part) |
| D6d | Saved Businesses | **RESOLVED — Descope R1** (§23-future reading prevails over §5.15) | GAP-09 (part) + T9.5 DESCOPED |
| D6e | Promo banner / Featured Staff | **RESOLVED — Descope R1** (no backend data source; no fabricated content) | GAP-09 (part) + T9.6 DESCOPED |
| D6f | Offline cache | **RESOLVED — Build light cache** (catalogue/bookings + stale banner; availability/booking always live; T9.7) | GAP-09 (part) |
| D6g | POS + Hindi | **RESOLVED — POS out of R1; Hindi deferred** (English only; no infra built) | Recorded §6; no points |
| D7 | Verification authorisations | **RESOLVED — Record now, authorise later.** Requirements identified (T10.1/T11.1/T11.6/T12.2–12.3 gates); **nothing authorised by Task 0**; each runtime/DB/device op needs its own explicit approval when reached | Gates in T10/T11/T12 unchanged |

## 6. R2 Deferred Register (DEFERRED — excluded from R1 progress)

| Item | Retained in R1 codebase | R2 activation gate |
|---|---|---|
| Live Razorpay (E7-B) incl. booking-DTO `payment_reference/reconciliation_required` resolver | Mock-scope provider stack complete; `_is_razorpay_test_mode_verified()` hard-`False`; online unavailable to R1 customers | Separate PO authorisation + test-mode verification |
| Live SMS/OTP delivery | Mock on isolated test DB; prod `503 OTP_DELIVERY_UNAVAILABLE`; test fixture kept | Provider selection + credentials |
| Live FCM push | `mock_send_push` only; device API + encrypted token store complete; Flutter never fetches a real token; no `google-services.json` | FCM project + device E2E |
| Token-pair atomicity enhancement | Sequential two-key writes in `session_store.dart` (safe failure mode: re-login) | Explicitly deferred enhancement |
| iOS / APNs | Shared Flutter codebase; server platform-agnostic | Later rollout, separate approval |
| Owner/Manager Flutter app | None by design | PRD §23 future; needs mobile internal-auth design |
| SaaS billing, loyalty, ratings/reviews, favourites*, coupons/promos engine, walk-in, recurring, group bookings, resource booking, WhatsApp automation, web booking portal, white-label | Absent | §23 future (*Saved Businesses resolved by D6) |
| Live provider E2E of any kind | Mock/stub/unit tests only | Separate PO authorisation |

## 7. Evidence Log (append-only)

| Date | Task/Sub-task | Result | Evidence (run/checklist/report) | Points earned |
|---|---|---|---|---|
| 2026-12-31 | Tracker creation (pre-Task 0) | PASS (documentation) | This file; Batch 3 audit (chat, PO-authorised) | 0 (not a scored subtask) |
| 2026-12-31 | Task 0 (T0.1–T0.6) | **PASS** | PO-confirmed D1–D7 (§5); PRD §22 amendment diff; renormalisation §3.5.6; `git diff --check` PASS. No source/DB/runtime/Git ops | **7.0 renormalized pts** (Impl 6.4 + Verify 0.6) → Overall 7% |
| 2026-12-31 | T1.1 matrix/design (Impl only) | **PASS (Impl)** / Verify PENDING (T1.9) | `booking_service.py` `_TRANSITION_POLICY`+`_resolve_lifecycle_actor`+`_validate_transition`; `_write_lifecycle` design docstring; 4 matrix tests written in `test_booking_service.py` (not run — DB approval separate); `py_compile` OK; `git diff --check` PASS. No behaviour change | **+2.4 pts Impl** (22×2/18) → Overall 9.4% |
| 2026-12-31 | T1.2 Confirm/Reject (Impl only) | **PASS (Impl)** / Verify PENDING (T1.9) | `_confirm_booking`/`_reject_booking` via `_apply_lifecycle_transition` (manager_admin re-checked under booking-row lock, chatter, no notify — Task 3); `_write_lifecycle` enumerated pairs (confirm/reject/cancel only, per-transition key rules, hold-clear-only-on-cancel); 5 tests written (not run); `py_compile` OK; `git diff --check` PASS | **+3.7 pts Impl** (22×3/18) → Overall 13.1% |
| 2026-12-31 | T1.3 Check-in/Start/Complete/No-show (Impl only) | **PASS (Impl)** / Verify PENDING (T1.9) | `_check_in_booking`/`_start_booking`/`_complete_booking`/`_mark_no_show_booking` via generalized `_apply_lifecycle_transition` (per-action actor set re-checked under row lock; staff_own own-booking only; no-show manager_admin only; completion leaves payment_status/paid fields untouched); `_write_lifecycle` +4 status-only pairs; 3 tests written (not run); `py_compile` OK; `git diff --check` PASS. No notify (Task 3), no Staff write ACL | **+3.7 pts Impl** (22×3/18) → Overall 16.8% |
| 2026-12-31 | T1.4 Internal cancel (reuse + entry/tests, Impl only) | **PASS (Impl)** / Verify PENDING (T1.9) | Audit: existing `_cancel_booking(actor_kind='internal')` already satisfied AC (write-ACL Manager/Admin business-scoped; Staff/Portal denied; status policy pre/post staff-lock; reason mandatory; hold cleared; payment untouched; chatter). Added only thin `_cancel_booking_internal` entry delegate + 3 internal-actor tests (draft manager+repeat, pending_payment hold-clear, denied actors/reason/bad-state); `py_compile` OK; `git diff --check` PASS. No logic duplication, no ACL/notification changes | **+2.4 pts Impl** (22×2/18) → Overall 19.2% |
| 2026-12-31 | T1.5 Internal reschedule (reuse + entry/tests, Impl only) | **PASS (Impl)** / Verify PENDING (T1.9) | Audit: existing `_reschedule_booking(actor_kind='internal')`+`_reschedule_atomic` already satisfied AC (write-ACL Manager/Admin scoped; staff-lock asc. current+target; validate_slot excl. self; same-record `_write_atomic`; chatter old→new; failure raises pre-write). Added only thin `_reschedule_booking_internal` delegate + 3 internal tests (same-record delegate, denied actors never reach atomic, conflict/bad-status fail-closed); `py_compile` OK; `git diff --check` PASS. No drag-drop, no notification changes | **+2.4 pts Impl** (22×2/18) → Overall 21.7% |
| 2026-12-31 | T1.6 Internal creation (entry only, Impl) | **PASS (Impl)** / Verify PENDING (T1.9) | Audit: `_reserve_atomic` complete but its checks run on sudo recordset in customer path; no caller-authorised internal entry. Added `_create_booking_internal`: caller `business.check_access('write')` FIRST (Manager/Admin scoped; Staff/Portal denied), then existing `_coerce_business_service`+`_canonical_booking_request`+payment-availability reuse, `_reserve_atomic(booking_source='odoo')` in savepoint (+answers, `validate_required_answers`); no idempotency claim, no notify (Task 3), generic create untouched. 3 tests written (not run); `py_compile` OK; `git diff --check` PASS | **+2.4 pts Impl** (22×2/18) → Overall 24.1% |
| 2026-12-31 | T1.7 Chatter/audit coverage (Impl only) | **PASS (Impl)** / Verify PENDING (T1.9) | Matrix audit of 10 operations: confirm/reject/check-in/start/complete/no-show already post actor-named notes (+mail.thread status tracking); Mark-as-Paid compliant via `paid_confirmed_by/at`+note (untouched); reschedule posts old→new (atomic). Gaps fixed only: internal creation had no actor note → added `Appointment created by <user>` inside savepoint; internal cancel body now `cancelled by <user>` (customer text unchanged, substring-compatible); internal reschedule wrapper posts `rescheduled by <user>` after delegate success. Tests: actor assertions added to T1.4/T1.5/T1.6 tests (written, not run); `py_compile` OK; `git diff --check` PASS. All notes same-transaction (rollback-safe), no payment/notification changes | **+1.2 pts Impl** (22×1/18) → Overall 25.3% |
| 2026-12-31 | T1.8 Guard regression probes (Verify-type, test-code only) | **CODE PASS / Verify PENDING** (T1.9 DB run) | Existing coverage mapped (generic/internal/payment/create guards: `test_appointment_booking` 54 + `test_mark_as_paid` 32 methods — not duplicated). Added 5 probes in `test_booking_service.py`: hook allowed-pairs chain+reject+no-show+4 cancel pairs w/ hold-clear; 14 rejected pairs + payment-keys-per-transition + hold-set rejection; draft promotion blocked via write/_write_internal/_write_lifecycle; Staff/Portal generic-write denial; failed confirm/reject leave no orphan chatter. No production code changed; `py_compile` OK; `git diff --check` PASS | **+0 pts** (Verify credit only on T1.9 PASS) → Overall 25.3% |
| 2026-12-31 | T1.9 Focused verification run 01 | **FAIL** (2 failed, 8 errors / 157) | Disposable `knk_abook_disposable_t19_run01` @ isolated 5434 (cluster started per approval); install exit 0; focused classes run exit 1. Causes: (A) test bug — `_make_staff_booking` staff not assigned to service (4 errors); (B) **pre-existing production defect** — `appointment.notification` has zero ACL rows, dedup search in `_create_notification` fails as Manager/Staff env (API path masked via controller `.sudo()`), breaking internal cancel/reschedule notify step (3 cancel + 1 reschedule errors); (C) test methodology — denied-actor tests passed admin-env records so `check_access` ran as admin (2 failures). NO production fix applied (awaiting approval); log `t19_run01.log` preserved; DB retained. | **+0 pts** → Overall 25.3% |
| 2026-12-31 | T1.9 fix iteration + run 02 | **FAIL** (0 failed, 4 errors / 157) | PO-approved fixes: sudo dedup searches in notification + delivery models; staff-to-service assignment in test helper; denied-actor tests browse as actor. Run02 (`knk_abook_disposable_t19_run02`, install exit 0): A+C resolved (0 failures); remaining 4 errors = same defect class at third site (`_resolve_push_device` device search as Manager env, 3 errors) + one test-fixture assignment miss in `test_resolve_lifecycle_actor_staff_own_only` (1 error). Device-search sudo fix + fixture fix applied; **run03 approval pending**. Logs `t19_run02.log` preserved; both DBs retained | **+0 pts** → Overall 25.3% |
| 2026-12-31 | T1.9 fix iteration + run 03 / Task 1 complete | **PASS** (0 failed, 0 errors / 157, exit 0) | Device-search sudo fix (third site, same narrow pattern) + fixture assignment fix. Run03 (`knk_abook_disposable_t19_run03`, install exit 0): **157/157 PASS** across TestAppointmentBookingService + TestBookingPaymentOptionCreation + TestAppointmentBooking + TestMarkAsPaid. Production defect (notification/device ACL-less internal-token models searched as Manager env) fixed at all 3 sites; customer API path unchanged (already sudo). Logs `t19_run03.log` preserved; run01–03 disposable DBs retained; cluster 5434 left running per approval scope | **+3.7 pts Verify** (T1.8 1 + T1.9 2 rel. pts ×22/18) → Overall 29.0%; **Task 1 COMPLETE** |
| 2026-12-31 | M-1/M-2/L-1 corrective edits + run04c verification | **CODE PASS** / **Verify PASS** | `booking_service.py`: `_business_actor_kind()` helper + caller-first authorization in internal create/cancel/reschedule (M-2); `author_id=` + `_track_set_log_author` on lifecycle messages + reject body names actor + creation note author_id (M-1); stale `_validate_transition` docstring (L-1). Tests: author assertions on confirm/cancel/create/reschedule notes; `test_t18_internal_entries_deny_record_env_provenance` (staff caller + admin-env record denied). Run04c (`knk_abook_disposable_t19_run04`, install exit 0): **158/158 PASS, exit 0** — all corrected-probe tests green, pre-existing guard suites intact. Logs `t19_run04c.log` preserved; run04 DB retained; cluster 5434 untouched otherwise | **+1.2 pts Verify** (T1.8 probe points ×22/18) → Overall 30.2% |
| 2026-12-31 | Task 2 (T2.1–T2.6 source + tests + static checks) | **CODE PASS** / **DB & Browser Verify PENDING** | New `wizard/` (`appointment_reason_wizard.py`, `appointment_reschedule_wizard.py`), `views/wizard_views.xml`, `tests/test_booking_management_ui.py` (20 tests); updated `models/appointment_booking.py` (button wrappers, UI flags, `cancellation_reason` protected/readonly), `views/booking_views.xml` (9 unique lifecycle/payment buttons, statusbar, phone, readonly reason), `security/ir.access.csv` (wizard ACLs), `models/appointment_dashboard.py` (customer phone, chronological Today ordering, policy-gated quick-action flags), Dashboard OWL JS/XML/SCSS. Static: `py_compile`, manifest/XML/CSV/ref/button/field checks, `node --check`, wizard write/sudo safety, calendar read-only, `git diff --check` ALL PASS. No DB creation/writes, no Odoo core edits, no Git staging/commit | **+0 pts** (Verify credit pending approved disposable DB + browser run) → Overall 30.2% |
| 2026-12-31 | Task 2 closure (T2.1–T2.6: wizard security fix + clean-DB 228/228 + Phase A1/B browser verification) | **PASS WITH FINDINGS** (**Task 2 COMPLETE**) | Fixed cross-business metadata-disclosure finding on `appointment_reason_wizard.py` & `appointment_reschedule_wizard.py` (`_check_booking_authorized`, `create()`/`write()` guards, `compute_sudo=False` on related fields; +2 tests in `test_booking_management_ui.py`). Retained `booking_service.py` actor-before-state hardening (Task 1 compatible). Static checks (`PY_AST_OK: 10`, `XML_PARSE_OK: 7`, `NODE_CHECK_OK`, `GIT_DIFF_CHECK_OK`) + pure tests (13/13 OK). Clean-DB `knk_abook_disposable_t2_clean01` (PostgreSQL 5434, retained): **228/228 PASS, 0 fail, 0 error** (`TestAppointmentBooking` 54, `TestAppointmentBookingService` 51, `TestAppointmentCalendarViews` 19, `TestBookingManagementUI` 22, `TestBookingPaymentOptionCreation` 25, `TestDashboardViews` 25, `TestMarkAsPaid` 32). Browser verification (DOM/text/console/network, no screenshots) on `knk_abook_disposable_t2_run01`: **Phase A1 Manager (`manager1`) PASS** (Dashboard/Custom Date Range/phone/quick actions, forms 174–178, Mark-as-Paid Discard-only dialogs on Dashboard & form, Reject/Cancel/Reschedule validation & preview, read-only Calendar, 0 unexpected HTTP ≥400) & **Part B Staff (`staff1`) PASS** (Dashboard/Reports hidden, `/odoo/action-174` AccessError, read-only list/forms 174–178, exact own-ops button visibility, server-side wizard/dashboard AccessError, read-only Calendar). Phase A2 state-mutating browser actions intentionally excluded per approval (covered by backend suite). Fixtures 174–178 & reader rel `(24, 59)` verified unchanged. Deferred non-blocking UX finding: `dashboard.js` `onRangeChange` fires `get_dashboard_data` prematurely when selecting `Custom Date Range` before dates are entered. | **+15.00 renormalized pts** (Impl `11.25` + Verify `3.75`) → Overall **45.2%** (`45.20/100`); **Task 2 COMPLETE** |
| 2026-12-31 | Task 5 closure (T5.1–T5.5; T5.3 descoped per D4c; independent audit PASS) | **PASS** (**Task 5 COMPLETE**) | Backend verification on disposable `knk_abook_task5_clean01` (PostgreSQL 5434, isolated socket, user `kanak`): **299 tests across 8 Task 5 regression classes; all Task 5-specific tests PASS; 0 errors.** Exactly 3 known pre-existing notification outbox assertion failures (`test_cancel_pending_payment_outbox_single_event_and_no_payment_side_effect` ×2, `test_create_booking_replays_after_selected_option_disabled`) — outside Task 5 scope, documented transparently, NOT Task 5 regressions. Flutter: **207/207 PASS**, analyze 0 errors + 2 pre-existing warnings. Module installed; 4 schema columns verified (`appointment_staff.specialization`, `appointment_staff.experience_years`, `appointment_booking.previous_start_datetime`, `appointment_booking.previous_end_datetime`). Pre-run SQL + filestore backups preserved (`knk_abook_task5_clean01-pre-20261231-191555.sql`, `filestore-pre-20261231-191555/`); V2 test log `odoo-task5-test-v2-20261231-191555.log`; original V7 log preserved. Low finding accepted: `fields.Integer` cannot distinguish unset vs explicit 0 (both coerce to `0`); approved contract unset→`0`, explicit `0`→`0`, positive→actual value. No source/DB/runtime/Git ops; documentation only. `git diff --check` PASS; `py_compile` OK on all touched files | **+5.00 renormalized pts** (Impl `5.00`) → Overall **59.2%** (`59.20/100`); **Task 5 COMPLETE** |
| 2026-12-31 | Task 6 closure (T6.1–T6.4: cleartext security + token distinction + error contract + regression tests; final audit PASS) | **PASS WITH DOCUMENTED CAVEATS** (**Task 6 COMPLETE**) | Flutter (Batch 1+3): shared cleartext policy in `config.dart`/`api_client.dart`/`authenticated_image_provider.dart` (fail-fast `INSECURE_BASE_URL`, refresh-path guard, `auth:false` token isolation, image-provider enforcement, `192.168.*` full-IPv4 validation); **220/220 PASS**, analyze clean on touched files. Backend (Batch 2+3): detailed session outcome → `401 TOKEN_EXPIRED` (genuine-expired only) vs `401 UNAUTHENTICATED` (revoked/invalid/missing/session-expired, no oracle); `ValidationError→422 VALIDATION_ERROR` / `AccessError→403 FORBIDDEN` fixed messages, generic safe `500`, domain passthrough preserved; legacy `authenticate_access_token` contract intact. Runtime on disposable `knk_abook_task6_clean01` + `knk_abook_disposable_d3513e3_run06` (isolated PG 5434, retained): main run **304 tests — all Task-6 tests PASS** (session 47/47, error-contract 7/7, device 34/34, notification 18/18, nearby 28/28); auth **46/46 PASS** on correctly-named DB; image **19/19 PASS** after 2 test-only latent fixes (valid `revoke_reason='logout'`; same-business fixture `category_id`). Caveats (NOT Task 6 regressions): 3 known pre-existing booking-outbox failures reproduced; OTP `503`s on DB names outside mock-delivery fixture prefixes (environmental, green on correct DB). Pre/post-install backups + logs under `/Users/kanak/abook20-e2/task6_backup/` & `task6auth_backup/`; protected DBs/PG 5432 untouched; no live provider calls; combined targeted re-run RC=1 reflects only the documented OTP-environment trio (image+auth security tests green). `git diff --check` PASS. Documentation-only closure step; no Git staging/commit | **+7.00 renormalized pts** (Impl `5.83` + Verify `1.17`) → Overall **66.2%** (`66.20/100`); **Task 6 COMPLETE** |

## 8. GAP → Task Mapping (quick reference)

GAP-01→T6 · GAP-02→T1,T2 · GAP-03→T4 · GAP-04→T7 · GAP-05→T5 ·
GAP-06→T5 · GAP-07→T5 · GAP-08→T3(+T1/T2) · GAP-09→T9 · GAP-10→T10 ·
GAP-11→T11 · GAP-12→T12 · GAP-13→T6 · GAP-14→T8 · GAP-15→T2,T7 ·
GAP-16→T0

## 9. Update Protocol

After each subtask execution: set status, fill evidence, award points only
per §3, update the Progress Dashboard (counts + %), append §7, and only then
report using the mandated format. FAILED/BLOCKED subtasks stay at 0 points
with the blocker named; the next recommended task in every report must
respect §4 dependencies (critical path: **T0 → T1 → T2 → T3 → … → T10/T11 → T12**).

## 10. Unresolved Ambiguities

1. **Batch 3 audit location:** the full audit exists only as the 2026-12-31
   chat report (PO-authorised source for this tracker). It is not a repo
   file. Saving it verbatim needs a separate file authorisation; until then
   this tracker + §2 is the in-repo record, and future sessions must not
   invent audit content beyond it.
2. **"14 gaps" vs GAP-01…16:** resolved in §2 (16 IDs retained, weighted by
   task). No PO merge instruction received in Task 0; IDs stand as GAP-01…16.
3. **Resolved at Task 0 (2026-12-31):** GAP-04/GAP-15-monthly (D3), GAP-06
   zero-only + GAP-05 category (D4), GAP-09 Saved/Promo (D6) — all descoped
   or frozen per §5; weights renormalised per §3.5.6. T4 drag decided (D2b).
4. **T1.6 internal-create** remains decision-shaped within T1 (execute via
   atomic flow per T1.1 matrix; no separate PO question pending).
5. **T12.2/T12.3** production operations need their own D7-class
   authorisation beyond Batch 3 scope; flagged, not assumed.
6. **Gate-4 status** deliberately left as historical NOT GRANTED (D1);
   if a signed instrument exists outside the repo, PO may direct a follow-up
   doc-only correction — none asserted by Task 0.
