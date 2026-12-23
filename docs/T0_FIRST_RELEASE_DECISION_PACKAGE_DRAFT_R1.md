# T0 First Release Decision Package — DRAFT R1

> **Status: PROPOSED — AWAITING PO SIGNATURE**
> This draft records selected Product Owner decisions and proposes a fresh Gate 4
> authorization instrument. **Nothing in this document is approved, granted, or
> effective until the Product Owner signs §B.8.** Signing this package does not
> authorize any activity listed as excluded in §B.5.
>
> Baseline: `main` @ `211c578e59270d549b79dd7e57996b0de49bfb55` (committed HEAD).
> Working-tree note: 8 modified payment-module files (+698/−0, WT-only M5
> reconciliation additions) and untracked `docs/m5_progress.md` exist and are
> **not** treated as committed behavior anywhere in this draft.

---

## A. PO Decision Record

The Product Owner has selected (recorded here for signature; selections do not
by themselves authorize implementation — see §B):

| ID | Selection | Consequence | Exclusions |
|---|---|---|---|
| **D-T0-20-C** | Issue a fresh, explicit, bounded Gate 4 authorization instrument (this draft §B) | One canonical Gate 4 record replaces the contradictory status wording, prospectively only | Does not retroactively authorize past work; does not broaden the original package scope |
| **D-T0-19-A** | First release: **Pay-at-Business only** | PRD §22 amended (§E1); Razorpay deferred behind separate E7-B authorization; online payment stays fail-closed | No Razorpay calls/credentials (test or live); no fake checkout UI |
| **D-T0-18-A** | Three-gate sequencing (Gate A coding start / Gate B staging E2E / Gate C release) | DEVPLAN §§9–11 clarified (§E2); **Stage 7 remains intact** — Gate A is not Stage 7 completion | Does not authorize Flutter/Android work by itself (Gate A evidence still required) |

All other T0 decisions (D-T0-01…17 except as noted in §F) remain **PENDING — PO APPROVAL**.

## B. Fresh Gate 4 Authorization Instrument (PROPOSED — AWAITING PO SIGNATURE)

### B.1 Historical contradiction this instrument resolves
- Gate 2 = APPROVED; Gate 3 = PASS (2026-12-18 governance acceptance of evidence
  only) — agreed in all records.
- Commit `9329f04` (2026-12-23, "record Gate 4 approval") set the WP decision
  document to *APPROVED WITH CONDITIONS*, while PRD §10.6, API_SPEC (header,
  §1.6 note, §7 status, §9), DEVPLAN (§§15–16), and the Gate 4 package itself
  retained **NOT GRANTED**. The package (`WP2-E-5_GATE_4_IMPLEMENTATION_AUTHORIZATION_PACKAGE.md`)
  is framed as a *request* whose §10 lists approval options for the PO to choose;
  no signed choice exists in the repository. No record revokes `9329f04`.
- **Conservative operational status until this instrument is signed:
  Gate 4 = contested / NOT GRANTED for new work.** A Git commit does not prove PO
  authorization, and completed code proves none either.

### B.2 Supersession (effective only upon PO signature below)
Upon signature, this instrument supersedes the disputed Gate-4 *status wording*
in `9329f04` and all conflicting status lines listed in B.1. Historical records
are preserved verbatim; nothing is rewritten. If never signed, B.1's conservative
status continues indefinitely.

### B.3 Authorized scope (only if signed) — unchanged from the original package
- Local M2–M5 implementation: `appointment_razorpay` provider (never stock
  `payment_razorpay`), durable payment intent + immutable binding, payment
  controllers, webhook/outbox/quarantine, native payment-lifecycle guards,
  reconciliation — exactly the original package §2 scope (D8–D19).
- **Mocked-provider testing only.** No Razorpay credentials, no provider calls.
- **Isolated test environment only:** DB `abook20_e2_base` on port 5434 cluster;
  port 5432 and all other databases/hosts prohibited; fresh PID/data-dir/socket/
  port/DB/Python verification mandatory before any separately approved E2 operation.

### B.4 Database boundary (unchanged from original package §6.1)
Writing source/migration *code* is implementation; **applying** any migration or
module install/upgrade (`-i/-u/--init/--update`) to any database — including
`abook20_e2_base` — requires a **separate explicit written approval** naming the
exact operation, target DB, and operator. No core-module upgrades implied.
Production database operations are prohibited under this instrument.

### B.5 Exclusions — remain unauthorized regardless of signature
E7-B Razorpay test-mode verification (separate authorization required; test
environment only when granted) · live credentials/calls · production webhook
registration · production database/deployment activity · Git stage/commit/push/
branch/reset/stash operations · Android/Flutter implementation or toolchain
installation · any change to frozen policies (§C.3).

### B.6 Conditions
D1–D20 frozen decisions unchanged · per-business credentials encrypted per
environment, never plaintext `ir.config_parameter`, never logged/exposed ·
native `done` alone never marks a booking paid · full-capture only · Phase-1
release scope per §C (Pay-at-Business only) does not depend on this instrument's
online-payment scope.

### B.7 Effect of signature
Signature makes §B.3 effective and §B.2 supersession operative. It does **not**
authorize any §B.5 activity, T1–T8 work beyond §B.3's M2–M5 bounds, or Android
work (Gate A governs that separately).

### B.8 PO signature
Product Owner: ______________________  Date: ______________
(Leave blank until PO review is complete.)

## C. First Release Scope (no expansion)

### C.1 Included — existing PRD customer journey only (PRD §6)
OTP login/register (§5.5) → home/explore & search (§5.6–5.7) → service categories
(§4.4) → business/service detail (§§5.7–5.8) → staff selection incl. Any Available
Staff (§5.9) → dates/slots from server only (§5.10) → booking summary → create
booking **Pay-at-Business** (§9.2) → success/my-bookings (§§5.12–5.13) → detail
(§5.14), cancel (§7.1), reschedule confirmed/pending-confirmation (§7.2), profile
(§5.15), in-app notifications + reminders (§8), push registration (FCM, DEVPLAN §11).

### C.2 Deferred — explicitly not first release
Razorpay online payment & E7-B (D-T0-19-A) · Owner/Manager **mobile** modes
(backend/web roles preserved) · iOS (DEVPLAN Stage 11) · loyalty/coupons/wallet/
subscriptions/chat/social/analytics (no such PRD requirements; none added) ·
business-category customer filter, weekly-hours DTO, specialization/experience
fields (pending D-T0-06-A/C/E/F — see §F).

### C.3 Frozen policies (unchanged)
Full payable only, no partial/advance · no automatic refunds · Pay-at-Business
creates no payment transaction and guarantees no specific payment method (cash/
UPI/card is determined by the business, outside the system) · pending-payment
cancel requires reason, idempotent · pending-payment not reschedulable · late/
cancelled success → manual reconciliation · `appointment_razorpay` only.

## D. Three-Gate Clarification (D-T0-18-A; Stage 7 intact)
- **Gate A — Android coding start:** T0 contract decisions for the customer API
  made (§F blockers) + T1–T6 remediation done + API/security test subset green
  (DEVPLAN §9 tasks: IDOR pass, OTP/rate evidence, log hygiene) + toolchain/
  architecture decisions recorded. **Gate A ≠ Stage 7 complete.**
- **Gate B — staging E2E:** full regression green; Android build against staging
  DB copy; real-device FCM incl. token rotation (DEVPLAN §11); Pay-at-Business
  E2E; concurrent-booking race passes.
- **Gate C — production release:** **all** remaining existing requirements —
  Stage 7 remainder (owner dashboard/KPIs/calendar/reports, full suite, signed
  PRD §17 checklist, NFR, upgrade-path proof), Stage 9 checkpoint, Stage 10
  production readiness, PRD §22 **as amended per §E1**. Nothing is removed.

## E. Proposed Minimal Documentation Amendments (NOT applied)

### E1 — PRD §22 (target: `docs/PRD.md` line 2589 bullet)
Current: *"Both payment options work end-to-end: Online Payment (Razorpay…) and Pay at Business…"*
Proposed replacement: *"Pay at Business works end-to-end for the first release (booking created `unpaid`, Mark as Paid by authorized Owner/Manager after completion, booking stays `completed`). Online Payment (Razorpay) is deferred to a later, separately authorized release (E7-B); it remains fail-closed until then."*

### E2 — DEVPLAN (targets: `docs/DEVELOPMENT_PLAN.md` §9 completion :217, §10 dependencies :223, §16 gate lines)
Proposed addition (no stage restructured): *"Gate clarification (D-T0-18-A): Stage 7 is split for sequencing only — its API/security subset gates Android coding start (Gate A); the remainder (owner UI, full suite, signed checklist, NFR, upgrade proof) remains mandatory before production release (Gate C). Stage 7 is not complete at Gate A. Stage 8's 'Stage 7 go-ahead' dependency is read as Gate-A go-ahead."*

### E3 — Gate 4 status references (targets: PRD §10.6, API_SPEC header/§§1.6/7/9, DEVPLAN §§15–16)
Proposed: upon signature of §B, replace each `Gate 4 … NOT GRANTED` status with *"Gate 4 APPROVED WITH CONDITIONS per the signed Gate 4 Authorization Instrument (D-T0-20-C) — M2–M5 local/mocked scope only; E7-B, DB deployment/migration execution, and Git operations remain separately unauthorized."* Until signature, texts remain unchanged and the conservative status applies.

### E4 — T0 decision register
Proposed: record D-T0-18-A/19-A selections and this package's signature status in the T0 register; all unlisted decisions remain pending (§F).

## F. Pending Decisions — blockers vs deferrable
- **Block contract freeze / Gate A:** D-T0-01, 02, 03, 04, 05, 07, 08 (incl. inactive-rotation sub-choice), 09, 10, 11 (Option A/B), 11b (flag-clear behavior), 12, 16.
- **Block Gate B:** D-T0-06-B, 06-D.
- **Block Gate C:** D-T0-06-A disposition, D-T0-06-E (fund field or formal descope).
- **Safely deferrable:** D-T0-06-C, 06-F, 13, 14, 15, 17 (ratify/confirm anytime).
- **Selected by PO (this package):** D-T0-18-A, D-T0-19-A, D-T0-20-C.

## G. Conflicts & unverified items
1. Gate-4 contradiction (B.1) — unresolved until §B.8 signed; instrument narrows,
   never broadens, the original package bounds.
2. PRD §22 vs D-T0-19-A — resolved by selection, **unrecorded in PRD** until §E1 applied.
3. DEVPLAN Stage-8 dependency vs Gate A — clarified by §E2, **unrecorded** until applied.
4. *UNVERIFIED:* whether `paid_confirm` clearing the reconciliation flag (11b-B)
   matches any existing test expectation — HEAD source proves the flag is never
   cleared; no test was run or located for that path in this drafting pass.
5. WT M5 code (+698/−0) is uncommitted and referenced nowhere above as behavior.
