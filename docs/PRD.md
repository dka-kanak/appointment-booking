# PRODUCT REQUIREMENTS DOCUMENT (PRD)
# Appointment & Booking Management System

**Product Name:** Appointment & Booking Management System  
**Odoo Version:** Odoo 20.0  
**Backend:** Odoo 20 Custom Module  
**Mobile Application:** Flutter – Android — first release (Mobile Rollout Phase 1); iOS later using the planned shared Flutter codebase, subject to separate planning and approval
**Architecture:** Odoo Backend + REST API + Android App (Mobile Rollout Phase 1); iOS App (later rollout, future)
**Target Market:** India initially, expandable globally  
**Document Version:** 1.0  
**Product Type:** Multi-industry appointment scheduling SaaS

## Roadmap Decision History

- **Mobile platform roadmap (latest Product Owner decision; approval date not recorded in source documents):** Android is the first mobile release, developed with Flutter (Mobile Rollout Phase 1). iOS is deferred to a later rollout, planned to reuse the shared Flutter codebase subject to separate planning and approval. The Odoo backend and REST API must remain platform-independent. No Android or iOS mobile implementation has started, and neither platform is described in this PRD as already implemented. This decision supersedes the previous iOS-first / Android-Phase-2 wording throughout this document.

---

# 1. Product Overview

## 1.1 Vision

Build a complete appointment and booking management solution using Odoo 20 as the central backend and a Flutter-based Android application for customers. The first mobile release targets Android only; iOS is deferred to a later rollout, planned to reuse the shared Flutter codebase subject to separate planning and approval.

The system should allow businesses to manage their services, employees, schedules, availability, appointments, customers, payments and reminders from Odoo.

Customers should be able to discover services, select staff members, check available time slots, book appointments, make payments and manage their appointments through the Android application.

Both applications must stay synchronized in real time through secure APIs.

## 1.2 Target Industries

The application should be generic enough to support multiple business types.

| Industry | Example services |
|---|---|
| Salon & Beauty | Haircut, facial, spa, makeup |
| Clinics | Consultation, dental checkup, therapy |
| Consultants | Business, legal, financial consultation |
| Fitness | Personal training, fitness sessions |
| Wellness | Massage, yoga, wellness sessions |
| Other services | Any business offering scheduled appointments |

**Important:** Build a configurable booking engine rather than separate hardcoded logic for salons, clinics and consultants.

## 1.3 Product Goals

1. Allow customers to book appointments online.
2. Allow businesses to manage their services and staff.
3. Automatically calculate employee availability.
4. Prevent double bookings.
5. Support booking confirmation, cancellation and rescheduling.
6. Send automated appointment reminders.
7. Provide centralized appointment management in Odoo.
8. Synchronize Android application and Odoo data.
9. Support multiple businesses and multiple staff members.
10. Keep the system modular and easy to extend.

## 1.4 MVP Scope

The first version must include:

- Business profile and configuration.
- Service management.
- Employee/staff management.
- Staff working schedules.
- Service-wise staff assignment.
- Availability and slot generation.
- Online appointment booking.
- Appointment confirmation.
- Appointment cancellation and rescheduling.
- Customer management.
- Appointment reminders.
- Payment option selection at booking: **Online Payment (Razorpay)** or **Pay at Business** (see §9 — final policy, exactly these two options architecturally; R1 customer-facing exposes **Pay at Business only**, see §9.11).
- Flutter Android application (Mobile Rollout Phase 1, first release). iOS application development is a later rollout (future, shared Flutter codebase planned) and is not part of the current development scope.
- Secure API integration.
- Odoo dashboard and reports.

Advanced features such as loyalty points, advanced marketing and additional payment providers can be added in later phases. The product is a SaaS subscription business: the platform earns subscription fees separately and takes no commission on customer service payments (§9.8, §24).

---

# 2. Technical Architecture

## 2.1 Overall Architecture

```text
                 CUSTOMER
                    |
                    v
        FLUTTER ANDROID APP
                    |
                    v
              REST API
                    |
                    v
              ODOO 20.0
                    |
          CUSTOM BOOKING MODULE
                    |
       +------------+------------+
       |            |            |
       v            v            v
    Services      Staff       Customers
       |            |            |
       +------------+------------+
                    |
                    v
             BOOKING ENGINE
                    |
        +-----------+-----------+
        |           |           |
        v           v           v
   Availability  Appointments  Payments
        |           |           |
        +-----------+-----------+
                    |
                    v
             POSTGRESQL DB
```

## 2.2 Development Components

### A. Odoo Backend

All business operations must be handled inside Odoo.

Responsibilities:

- Business configuration.
- Service management.
- Staff management.
- Working schedules.
- Availability calculations.
- Appointment creation.
- Appointment lifecycle.
- Customer management.
- Payment status.
- Notifications.
- Reports.
- User permissions.

### B. Android Application (Mobile Rollout Phase 1 – First Release)

Flutter application for Android responsibilities. The same platform-agnostic Flutter codebase, Odoo backend, and REST API architecture will support iOS in a later rollout (future, subject to separate planning and approval); no backend or API component may depend on Android-specific functionality:

- Customer registration/login.
- Browse businesses and services.
- View staff profiles.
- Check available slots.
- Book appointments.
- Manage appointments.
- Make payments.
- Receive notifications.
- View booking history.

### C. API Layer

Create custom API controllers inside the Odoo custom module.

Suggested API prefix:

`/api/v1/`

Do not expose unrestricted Odoo ORM methods or database access to the mobile application.

All business operations must go through validated API methods.

## 2.3 Source of Truth

Odoo must remain the single source of truth.

Examples:

- Appointment created in Android application → saved in Odoo.
- Appointment created in Odoo → visible in Android application.
- Staff availability changed in Odoo → reflected in Android application.
- Appointment cancelled in Odoo → reflected in Android application.
- Payment status updated in Odoo → reflected in Android application.

The Android application (Mobile Rollout Phase 1) — and the future iOS application (later rollout) — must never independently decide whether a slot is available or whether a booking is confirmed.

---

# 3. Odoo 20 Module Architecture

## 3.1 Main Custom Module

Suggested technical module name:

`knk_appointment_booking`

Display name:

**Appointment & Booking Management**

The custom module should extend standard Odoo functionality wherever appropriate instead of rebuilding existing features.

**Final payment architecture decision (see §9):** the MVP does **not** install or depend on Odoo's standard `payment_razorpay` addon. The custom module reuses Odoo's native `payment.transaction` model and payment framework for the online transaction lifecycle, and implements its own Appointment Booking Razorpay integration (official Razorpay SDK/API, secure webhook controller, per-business credential routing, server-side signature verification, event deduplication). The integration is reusing the standard Odoo `payment` module (native `payment.transaction`) but never `payment_razorpay`.

## 3.2 Odoo Dependencies

Recommended initial manifest:

```python
{
    "name": "Appointment & Booking Management",
    "version": "20.0.1.0.0",
    "category": "Services/Appointment",
    "depends": [
        "base",
        "contacts",
        "calendar",
        "resource",
        "mail",
        "website",
        "portal",
    ],
    "data": [
        # Security
        # Sequences
        # Groups
        # Access rights
        # Record rules
        # Scheduled actions
        # Mail templates
        # Views
        # Menus
    ],
    "installable": True,
    "application": True,
}
```

This is a proposed starting manifest. Final dependencies must be validated against the actual Odoo 20 Community/Enterprise source and the selected deployment.

### Standard Odoo modules and their responsibilities

| Technical module | Purpose |
|---|---|
| `base` | Core Odoo functionality |
| `contacts` | Customer and contact management |
| `calendar` | Calendar integration |
| `resource` | Working schedules and availability |
| `mail` | Chatter, email and activities |
| `website` | Optional online business/booking pages |
| `portal` | Portal-related functionality |

### Optional integrations

| Module | When needed |
|---|---|
| `hr` | Use Odoo Employees for staff records |
| `hr_holidays` | Employee leave management |
| `sale_management` | Sales orders and service sales |
| `payment` | Odoo payment framework — provides the native `payment.transaction` model reused for the online payment lifecycle (§9.1, §9.7) |
| `appointment` | Integrate existing Odoo Appointments functionality if installed and compatible |
| `sms` | SMS reminders, if supported by configured providers |

**Never add `payment_razorpay` to any manifest.** Odoo's standard Razorpay provider addon is not installed, not depended on and not reused: its webhook looks transactions up by provider code alone and cannot route to business-specific Razorpay credentials (§9.7). Customer service payments must settle to the respective business's own Razorpay merchant account, never the platform's.

**Dependency rule:**

Do not add every optional module to the main manifest just because it might be useful in the future.

If an optional feature is enabled, use a separate integration module or a clearly controlled optional integration. The base appointment module should remain lightweight.

For example:

- `knk_appointment_booking_hr`
- `knk_appointment_booking_payment`
- `knk_appointment_booking_sms`

Each integration module should depend on the main module and the corresponding standard Odoo module.

## 3.3 Suggested Folder Structure

```text
knk_appointment_booking/
│
├── __init__.py
├── __manifest__.py
│
├── models/
│   ├── __init__.py
│   ├── appointment_business.py
│   ├── appointment_service.py
│   ├── appointment_staff.py
│   ├── appointment_schedule.py
│   ├── appointment_booking.py
│   ├── appointment_slot.py
│   ├── appointment_question.py
│   ├── appointment_location.py
│   └── res_partner.py
│
├── controllers/
│   ├── __init__.py
│   ├── auth_controller.py
│   ├── business_controller.py
│   ├── service_controller.py
│   ├── availability_controller.py
│   ├── booking_controller.py
│   ├── customer_controller.py
│   ├── notification_controller.py
│   └── payment_controller.py   # Razorpay integration (Option A, §9.7); webhook controller; not stock payment_razorpay
│
├── services/
│   ├── __init__.py
│   ├── availability_service.py
│   ├── booking_service.py
│   ├── reminder_service.py
│   └── notification_service.py
│
├── security/
│   ├── security.xml
│   └── ir.model.access.csv
│
├── data/
│   ├── sequence.xml
│   ├── cron.xml
│   └── mail_template.xml
│
├── views/
│   ├── appointment_dashboard_views.xml
│   ├── appointment_business_views.xml
│   ├── appointment_service_views.xml
│   ├── appointment_staff_views.xml
│   ├── appointment_booking_views.xml
│   ├── appointment_schedule_views.xml
│   ├── appointment_configuration_views.xml
│   └── menu_views.xml
│
├── wizard/
│   ├── __init__.py
│   └── appointment_reschedule_wizard.py
│
├── report/
│   ├── appointment_report.xml
│   └── appointment_report_templates.xml
│
├── static/
│   └── description/
│       └── icon.png
│
└── tests/
    ├── __init__.py
    ├── test_booking.py
    ├── test_availability.py
    ├── test_cancellation.py
    ├── test_security.py
    └── test_api.py
```

---

# 4. Odoo Backend Functional Requirements

## 4.1 Appointment Dashboard

Create a professional dashboard as the first screen when opening the application.

Dashboard should include:

### KPI Cards

- Total Appointments Today.
- Confirmed Appointments.
- Pending Appointments.
- Completed Appointments.
- Cancelled Appointments.
- Total Customers.
- Revenue Today.
- Upcoming Appointments.

### Dashboard Charts

- Appointments by Day.
- Appointments by Service.
- Appointments by Staff.
- Appointment Status Distribution.
- Monthly Revenue.

### Today's Appointment List

Display:

- Booking Number.
- Customer Name.
- Customer Phone.
- Service Name.
- Staff Member.
- Appointment Date.
- Appointment Time.
- Booking Status.
- Payment Status.

Quick actions:

- View.
- Confirm.
- Cancel.
- Reschedule.
- Mark as Completed.
- Mark as Paid (only for eligible Pay at Business bookings — §9.3).

Dashboard must respect the logged-in user's access permissions.

## 4.2 Business Configuration

Create a Business Profile configuration.

Fields:

- Business Name.
- Business Logo.
- Cover Image.
- Description.
- Business Category.
- Email.
- Phone.
- WhatsApp Number.
- Address.
- City.
- State.
- Country.
- Google Maps Location URL.
- Timezone.
- Currency.
- Business Opening Hours.
- Business Closing Hours.
- Booking Enabled.
- Advance Booking Limit.
- Minimum Booking Notice.
- Cancellation Policy.
- Rescheduling Policy.

Business settings should also support:

- Appointment confirmation mode.
- Default appointment buffer.
- Customer booking instructions.
- Terms and conditions.
- Privacy policy.

Payment configuration (final policy, §9):

- **Pay at Business**: enabled by default.
- **Online Payment (Razorpay)**: disabled by default until the business has completed Razorpay configuration and Test Mode verification (§9.5).
- Per-business Razorpay merchant credentials/account and the business-specific webhook configuration. Each appointment business uses its own Razorpay merchant account; credentials are never shared with or reused from the platform account.
- If a paid service has no enabled payment option, public booking must be rejected with a clear error (§9.5).
- Disabling Online Payment must not invalidate already-created transactions or break their reconciliation (§9.5).

## 4.3 Service Management

Menu:

Appointments → Services

Each business can create multiple services.

Example:

Salon:
- Haircut.
- Hair Spa.
- Facial.
- Hair Coloring.
- Makeup.

Clinic:
- General Consultation.
- Dental Consultation.
- Follow-up Consultation.

Fields:

| Field | Description |
|---|---|
| Service Name | Name of service |
| Service Code | Unique service reference |
| Image | Service image |
| Category | Service category |
| Description | Service details |
| Duration | Total service duration |
| Price | Service price |
| Currency | Business currency |
| Buffer Before | Preparation time |
| Buffer After | Cleanup/rest time |
| Slot Interval | Slot generation interval |
| Assigned Staff | Eligible staff members |
| Location | Service location |
| Online Booking | Enable/disable |
| Booking Questions | Custom questions |
| Active | Service availability |

Derive payment requirement from the final server-calculated payable amount, not a service flag (§9.5). Retain legacy advance-payment fields for compatibility only (§9.9).

### Service Rules

- One business can have multiple services.
- Each service can have multiple assigned staff members.
- A staff member can provide multiple services.
- Each service can have a different duration.
- Each service can have a different price.
- Services can be temporarily disabled.
- Service duration must be used by the availability engine.
- Service price must be retrieved from Odoo, not calculated or trusted from the mobile application.

## 4.4 Service Categories

Create service categories.

Examples:

- Hair Services.
- Skin Care.
- Dental Services.
- Consultation.
- Fitness Training.

Fields:

- Category Name.
- Description.
- Image.
- Display Sequence.
- Active.

## 4.5 Staff Management

Menu:

Appointments → Staff

Staff should be linked to Odoo employee/resource functionality where applicable.

Fields:

- Staff Name.
- Profile Image.
- Employee Reference.
- Contact Number.
- Email.
- Description/Bio.
- Assigned Services.
- Working Schedule.
- Break Time.
- Weekly Off.
- Leave Information.
- Active Status.
- Online Booking Enabled.

### Staff Features

- Create staff members.
- Assign multiple services.
- Set individual working hours.
- Configure weekly off days.
- Configure breaks.
- Manage staff leaves.
- Enable/disable online booking.
- View staff appointment history.
- View staff-wise booking statistics.

### Important

Staff availability must be calculated using the staff member's actual working schedule, approved leave and existing appointments.

Do not rely only on a manually stored available/unavailable flag.

## 4.6 Working Schedule Management

Menu:

Appointments → Configuration → Working Schedules

Allow businesses to define working schedules.

Example:

| Day | Start | End | Status |
|---|---|---|---|
| Monday | 09:00 | 18:00 | Working |
| Tuesday | 09:00 | 18:00 | Working |
| Wednesday | 09:00 | 18:00 | Working |
| Thursday | 09:00 | 18:00 | Working |
| Friday | 09:00 | 18:00 | Working |
| Saturday | 10:00 | 16:00 | Working |
| Sunday | - | - | Closed |

Additional configuration:

- Multiple working intervals.
- Lunch breaks.
- Tea breaks.
- Staff-specific schedules.
- Temporary schedule changes.
- Public holidays.
- Special working days.

Use Odoo's resource calendar functionality where appropriate.

## 4.7 Appointment Management

Menu:

Appointments → Appointments

This is the core business feature.

Each appointment should contain:

| Field | Description |
|---|---|
| Booking Number | Automatically generated |
| Customer | res.partner reference |
| Service | Selected service |
| Staff | Assigned staff member |
| Business | Related business |
| Appointment Date | Booking date |
| Start Time | Appointment start |
| End Time | Appointment end |
| Duration | Calculated duration |
| Price | Service price snapshot |
| Discount | Optional discount |
| Total Amount | Final amount |
| Payment Option | Snapshot of the booking's payment option: Online Payment (Razorpay) or Pay at Business (§9) |
| Payment Status | Payment state — independent of booking status (§9.3) |
| Paid Confirmed By / At | Audit of a manual Mark as Paid confirmation (§9.3) |
| Booking Source | Android (Mobile Rollout Phase 1), iOS (later rollout, future), Odoo, Website, Admin |
| Booking Status | Appointment lifecycle |
| Customer Notes | Customer instructions |
| Internal Notes | Staff/admin notes |

### Appointment Statuses

- Draft.
- Pending Payment (`pending_payment`, online only; §9.6).
- Pending Confirmation (`pending_confirmation`, awaiting business confirmation, not online payment).
- Confirmed.
- Checked In.
- In Progress.
- Completed.
- Cancelled.
- No Show.
- Rejected.

Use controlled state transitions. Not every status should be directly editable by every user.

### Appointment Actions

- Confirm Appointment.
- Reject Appointment.
- Cancel Appointment.
- Reschedule Appointment.
- Check In.
- Start Service.
- Complete Appointment.
- Mark as No Show.
- Mark as Paid (completed, unpaid Pay at Business only; assigned Business Owner/Manager or System Administrator through the same controlled transition — §9.3).

Every important status change should be recorded in the Odoo chatter or an appropriate audit log.

**Booking status and payment status are independent (final decision, §9.3).** A booking may be `completed + unpaid`; this is a valid state (the normal state for Pay at Business until the business confirms receipt of payment). The payment-status write and creation guards in §9.3 apply even to administrators.

## 4.8 Appointment Calendar

Provide multiple calendar views:

- Day View.
- Week View.
- Month View.
- Staff-wise Calendar.
- Service-wise Filter.
- Status Filter.

Calendar requirements:

- Display appointments based on start/end time.
- Display staff name.
- Display customer name.
- Use status-based visual indicators.
- Allow authorized users to open an appointment.
- Support rescheduling by drag and drop only after server-side availability validation.

## 4.9 Availability Engine

This is one of the most important components.

The availability engine must calculate available slots dynamically.

Inputs:

- Business ID.
- Service ID.
- Date.
- Staff ID (optional).
- Business timezone.
- Service duration.
- Staff working schedule.
- Breaks.
- Staff leave.
- Existing appointments.
- Buffer time.
- Booking horizon.
- Minimum booking notice.

### Slot Generation Example

Business hours: 09:00 AM – 06:00 PM.

Service: Haircut.

Duration: 30 minutes.

Slot interval: 30 minutes.

Buffer: 10 minutes after service.

Possible slots:

- 09:00 AM.
- 09:30 AM.
- 10:00 AM.
- 10:30 AM.
- And so on, subject to actual availability.

### Availability Rules

1. Only active services can be booked.
2. Only assigned staff members can provide the service.
3. Staff must be working at the requested time.
4. Breaks and leave must be excluded.
5. Existing appointments must be considered.
6. Service duration must fit into the available interval.
7. Buffer times must be respected.
8. Past slots must not be offered.
9. Slots outside the booking horizon must not be offered.
10. Minimum notice must be respected.
11. Cancelled appointments should no longer block availability.
12. New online bookings in `pending_payment` block availability only while `hold_expires_at` is in the future. At expiry the hold stops blocking without a booking status change. Preserve legacy hold data and behavior (§9.9).

### Double Booking Prevention

Availability shown in the Android application is only an initial indication.

When a customer submits a booking:

- Recalculate availability on the server.
- Lock/check the relevant booking interval transactionally.
- Validate overlapping appointments.
- Create the booking only if the slot remains available.
- Return a clear conflict response if another customer has already booked it.

Do not rely on Flutter-side validation.

The booking creation and related availability checks must be handled in a single server-side transaction.

The authoritative backend flow is the private atomic reservation method. It
locks eligible staff rows in ascending ID order, rechecks availability, and
creates the booking in the same Odoo transaction. Generic ORM creation must
not create a blocking booking, and generic writes must not move a booking or
change it from a non-blocking to a blocking status. Administrators use the
same atomic flow for normal blocking bookings; no silent overlap override is
provided. Odoo HTTP/RPC transaction retry handling must enclose the complete
operation so serialization failures rerun from a fresh transaction snapshot.
Generic writes also cannot change a pending hold expiry because that value
changes whether the booking blocks availability; the payment/hold lifecycle service must validate and write it transactionally, and generic writes
must never change `payment_status` (including for administrators — §9.3).

**Payment/hold locking order (approved).** Booking-side mutation paths that
involve payments must acquire locks in deterministic order: eligible
`appointment.staff` rows (ascending ID) → `appointment.booking` rows
(ascending ID) → linked `payment.transaction` rows (ascending ID), skipping
locks that are not required but never reversing the order. After locking,
invalidate cached records and re-read authoritative database values. Native
Odoo transaction-first paths must not acquire booking or staff locks while
holding transaction locks; cross-domain transitions use a durable outbox
processed under the booking-side order. No global serialization guarantee is
claimed until every custom and native mutation path is inventoried and
verified.

Booking orchestration belongs in a dedicated private booking service. It
resolves the authenticated customer to a server-side partner, checks business
and service eligibility and booking ownership, then delegates reservation
and rescheduling to the authoritative atomic booking methods. Customer
identity is never accepted as an arbitrary client-supplied partner ID.
Customer operations may use a narrowly scoped privileged model call only
after the service validates the exact customer, business, service, staff and
company relationships; customers do not receive manager ACLs. Generic ORM
status writes, including administrator cancellation, cannot bypass lifecycle
policy. Cancellation is transactional, requires a reason, clears a pending
hold when applicable, and records a chatter audit note. Payment status remains
separate; refunds and provider calls are outside this stage (and no automatic
refund exists in the MVP — §9.9).

**STEP 9D-C idempotency:** booking creation claims a persistent
`appointment.idempotency.request` row scoped by authenticated customer,
operation, and key. PostgreSQL enforces uniqueness for
`(customer_id, operation, key)`. The request stores a SHA-256 fingerprint of
validated material input and a booking reference, not raw credentials or a
serialized response. Same-key/same-request submissions reconstruct the
customer-safe booking DTO; a changed request returns `IDEMPOTENCY_CONFLICT`.
Claims, booking creation, validated answer rows, and completion are committed
or rolled back in the same Odoo transaction. Duplicate-key races rely on the
unique index and Odoo's outer transaction retry boundary; model code does not
run its own retry loop. Completed keys remain valid for 24 hours. After
expiry, reuse of that customer/operation/key deterministically starts a new
claim and booking attempt; no cleanup cron is installed. The legacy
`appointment.booking.idempotency_key` field and its unique index are retained
for compatibility, but new replay behavior is authoritative in the dedicated
request model. Payment idempotency remains a separate future operation
(development stage E — Razorpay implementation; §9.7).

## 4.10 Payment Policy, Status Independence and Hold (final)

This subsection is the authoritative summary of the payment policy. §9 holds the full policy; the API contract lives in `docs/API_SPECIFICATION.md` §7 and the delivery sequence in `docs/DEVELOPMENT_PLAN.md` §16.

### 4.10.1 Exactly two payment options

1. **Online Payment (Razorpay)** — the customer must pay **100% of the payable amount** during booking. No partial payment, percentage advance, fixed advance or remaining-balance model. Underpayment must never be treated as successful payment. The amount, currency, transaction status and signature are verified server-side. Only a verified successful online transaction can mark the booking payment as paid. Native Odoo `payment.transaction` is used for the online transaction lifecycle and tracking.
2. **Pay at Business** — the customer books without online payment. The booking is created successfully with payment status `unpaid`. The customer pays the business directly after receiving the service (cash, UPI, card or any other method, outside the system). The application does **not** record the payment method and does not maintain a collection ledger. No separate Pay Later option exists. No `payment.transaction` is created for Pay at Business.

**R1/R2 payment policy scope (see §9.11):** Architecturally both `online` (Razorpay) and `pay_at_business` exist in the codebase and the API DTOs represent both options. **R1 customer-facing exposes Pay at Business only.** Online Payment (Razorpay) remains disabled and unexposed for R1 customers; no live Razorpay provider calls, no real third-party credentials, no fake payment-success records are permitted in R1. Internal unit, mock, stub and provider-independent tests are allowed in R1. Live Razorpay/FCM/SMS provider E2E testing is deferred to R2 and requires separate PO authorization.

### 4.10.2 Booking status and payment status are independent

A booking may be `completed + unpaid`; this is a valid state. For Pay at Business, the booking can complete while payment remains `unpaid`; an authorized Business Owner/Manager later uses a controlled **Mark as Paid** action (§9.3). After confirmation the payment status becomes `paid` and the booking status remains `completed`. The UI shows Paid in green and Unpaid with a warning indicator.

Mark as Paid eligibility:

- Booking is `completed`.
- Payment option is Pay at Business.
- Payment status is currently `unpaid`.
- The user is an Owner/Manager assigned to that booking's business or a System Administrator acting through the same audited transition. Staff must never be authorized.

Mark as Paid is an Odoo UI action only, with a dedicated row-locked, idempotent server transition and audit fields (`paid_confirmed_by_id`, `paid_confirmed_at`). No separate API route. See §9.3 for the full authorization, audit and ORM rules.

### 4.10.3 Payment hold (online)

- Default hold: **10 minutes**; configurable through Odoo Settings (§4.10.4).
- `pending_payment` blocks while the hold is valid; at `hold_expires_at` the hold stops blocking the slot.
- Expiry never automatically confirms a booking. Any verified payment success after hold expiry—including when the slot currently appears available—requires manual reconciliation and never auto-confirms (§9.6).
- A cancelled booking remains cancelled after late verified payment success; payment truth and evidence are preserved against the original booking with no automatic refund (§7.1, §9.6).
- Customers may cancel their own `pending_payment` booking whether the hold is active or expired; cancellation reason is mandatory and repeated cancellation is idempotent. Rescheduling `pending_payment` is prohibited in the MVP (§7.1–7.2).
- No automatic refund functionality in the MVP.
- Booking status and payment status stay independent.

### 4.10.4 Configuration defaults (settings)

- Pay at Business: enabled by default.
- Online Payment: disabled by default until the business has completed Razorpay configuration and Test Mode verification.
- Payment hold duration: default 10 minutes, configurable in Odoo Settings (operational setting with a safe default; not every constant becomes a setting).
- A positive final payable amount requires a supported, available `payment_option`; zero-payable bookings proceed without payment (§9.5).
- Disabling Online Payment must not invalidate already-created transactions or break their reconciliation.
- Configuration is business-specific wherever required.
- Secrets (Razorpay keys, webhook secrets) must never be stored as new plaintext `ir.config_parameter` values (§9.7).

---

# 5. Android Application – UI/UX Requirements

## 5.1 Design Direction

Use the uploaded Appointment & Booking App screenshot as the primary visual reference.

The application should have a modern, premium, clean and friendly design.

Reference design characteristics:

- White/light background.
- Pink/magenta primary color.
- Rounded cards.
- Rounded buttons.
- Clean typography.
- Service images.
- Staff profile photos.
- Bottom navigation.
- Simple appointment calendar.
- Attractive booking experience.

### Design System

| Element | Specification |
|---|---|
| Primary Color | Pink/Magenta (#D633A6) |
| Secondary Color | Light Pink (#FCE7F3) |
| Background | #FFFFFF |
| Surface | #F8F8FA |
| Main Text | #202124 |
| Secondary Text | #777777 |
| Success | Green |
| Warning | Orange |
| Error | Red |
| Card Radius | 16–20 px |
| Button Radius | 12–16 px |
| Design Style | Modern, minimal, rounded |

The theme should eventually be configurable by the business.

### Android-Native User Experience

The Android application must provide an Android-native user experience while retaining Flutter and the existing Material 3 design-system decision above (see also §16.1).

Requirements:

- Follow Android navigation conventions, including platform back handling where supported.
- Use native-feeling dialogs and interactions.
- Use Android-style date and time picker experiences where appropriate.
- Apply proper safe-area handling on supported Android devices.
- Maintain consistent visual design across all screens, using the shared design system.

## 5.2 App Navigation

Use a bottom navigation bar with four primary sections:

1. Home.
2. Explore.
3. My Bookings.
4. Profile.

Notifications should be accessible through the top app bar.

## 5.3 Splash Screen

Requirements:

- Application logo.
- Application name.
- Brand background.
- Loading animation.
- Automatic session check.
- Navigate to Home or Login.

## 5.4 Onboarding Screens

Introduce the application's main benefits.

Screen 1: Discover Services.

Screen 2: Choose Your Preferred Staff.

Screen 3: Book Your Appointment.

Screen 4: Get Appointment Reminders.

Include:

- Skip.
- Next.
- Get Started.

Onboarding should appear only when appropriate, not every time the app opens.

## 5.5 Authentication

Screens:

- Login.
- Register.
- Forgot Password.
- OTP Verification.
- Reset Password.

Recommended login methods:

- Mobile Number + OTP.
- Email + Password.

For the initial Indian market, mobile OTP should be prioritized.

Customer registration fields:

- Full Name.
- Mobile Number.
- Email (optional).
- Password, if password login is enabled.

Customer account must map to an Odoo `res.partner` record and an appropriately secured authentication identity.

Do not create unrestricted internal Odoo users for every customer.

## 5.6 Home Screen

The home screen should follow the visual reference.

### Header

- Greeting: "Hello, Customer".
- Customer profile image.
- Location/business selector where applicable.
- Notification icon.

### Search

Placeholder:

"Search services or businesses..."

### Promotional Banner

- Promotional image.
- Offer title.
- Short description.
- Book Now CTA.

### Service Categories

Horizontal scrollable category cards:

- Hair.
- Skin.
- Spa.
- Dental.
- Consultation.
- Fitness.

### Popular Services

Display service cards containing:

- Service image.
- Service name.
- Duration.
- Price.
- Business name.
- Rating, when supported by verified review data.
- Book Now.

### Featured Staff

Display:

- Staff image.
- Name.
- Specialization.
- Available status based on current availability.
- View Profile.

### Upcoming Appointment

If the customer has an upcoming booking, display:

- Service.
- Date.
- Time.
- Staff.
- Booking status.
- View Details.

## 5.7 Explore Screen

Allow customers to explore available services and businesses.

Features:

- Search.
- Categories.
- Filters.
- Sort options.
- Service list.
- Business list.
- Service details.
- Business details.

Filters:

- Service category.
- Price range.
- Date.
- Available staff.
- Location, if enabled.

### 5.7.1 Category filter drawer (Stage Category-UI-B)

- A filter button sits next to the main search field. Tapping it opens a right-side drawer.
- The drawer has its own category-search field, independent of the main business/service search.
- Categories are shown in a two-column grid, each with a generic icon/image centered above its name, roughly 10 rows (20 categories) visible initially; the rest scroll inside the drawer (lazy grid, suitable for thousands of categories).
- The selected category is highlighted; an "All categories" option resets the category filter.
- Changing the category never clears the main search; changing the main search never clears the category. The selected category's active-chip delete clears only the category.
- Category images stay the generic fallback until the aggregate API supplies a real image contract (v1 returns `image_url: null`).
- Business Detail's per-business category chips are unchanged by this drawer.

### 5.7.2 Location selection (Stage Category-UI-B)

- **Location is optional in R1.** A compact location selector near the search area shows the current selection ("All locations", a city name, or "Near me · <radius> km"), a "Near me" action, and a clear control.
- **Permission policy:** GPS permission (foreground/when-in-use only) is requested **only** when the user taps "Near me". Browsing, search, categories and manual city selection never require location permission. No background tracking or continuous location streams are used.
- **Denial / disabled / timeout handling:** permission denied, permanently denied, GPS disabled, timeout and unavailable states each show a clear message with a manual fallback; the user can still browse.
- **Manual location:** the supported city list comes from `GET /locations` (cities derived from eligible businesses — never a hardcoded list). A searchable city picker lets the user choose, change or clear the city without using GPS.
- **Nearby radius:** default **25 km**, changeable from the UI presets (5/10/25/50/100 km; API allows 0.1–500 km). Results are limited to the radius; no result outside the radius is returned. Empty in-radius results show a clear empty state.
- **Business coordinates:** maintained by an authorized business administrator on the business record. Coordinates are never fabricated, inferred from a city name, or parsed from a Google Maps URL as verified. Businesses without verified coordinates never appear in GPS results.
- **Ordering:** "Near me" orders nearest first (server-side, by distance); manual city selection filters to that city; no location keeps the default browsing order.
- **Combined filters:** search text + category + location (city or GPS+radius) always combine with AND. Clearing one filter keeps the others. When a location is active, results are businesses (so category + location + search apply together server-side); when only a category is selected, the existing service list is shown.

## 5.8 Service Details Screen

Display:

- Service image gallery.
- Service name.
- Business name.
- Description.
- Duration.
- Price.
- Available staff.
- Booking instructions.
- Cancellation policy.
- Book Appointment button.

The price and duration must be retrieved from Odoo.

## 5.9 Staff Selection Screen

Display available staff for the selected service.

Staff card:

- Profile image.
- Name.
- Specialization.
- Experience, if configured.
- Short description.
- Availability indicator.

Selection options:

- Any Available Staff.
- Select a Specific Staff Member.

If the customer selects Any Available Staff, the Odoo booking engine should select an eligible staff member based on actual availability and configured assignment rules.

## 5.10 Appointment Date & Time Screen

This is a key screen and should follow the second mobile screen in the reference image.

UI components:

- Monthly date selector.
- Horizontal date strip.
- Available dates.
- Unavailable dates.
- Morning slots.
- Afternoon slots.
- Evening slots.
- Selected slot indicator.

Example:

```text
Select Appointment Date

       Mon  Tue  Wed  Thu  Fri
        12   13   14   15   16

Available Time

Morning
[09:00] [09:30] [10:00]

Afternoon
[12:00] [12:30] [01:00]

Evening
[04:00] [04:30] [05:00]
```

Only show slots returned by Odoo's availability API.

When the selected date changes, reload availability.

When a slot is selected, revalidate it before final booking.

## 5.11 Booking Confirmation Screen

Display a booking summary:

- Business Name.
- Service Name.
- Selected Staff.
- Appointment Date.
- Appointment Time.
- Duration.
- Service Price.
- Tax, if applicable.
- Discount, if applicable.
- Total Amount.

Customer details:

- Name.
- Mobile Number.
- Email.
- Additional Notes.

Custom questions configured by the business should appear here.

CTA:

**Confirm Appointment**

The customer must choose one of the available payment options for the booking (§9): **Online Payment (Razorpay)** (pay 100% of the payable amount during booking) or **Pay at Business** (no online payment; payment status `unpaid`). If a paid service has no enabled payment option, the server rejects the booking with a clear error. Zero-payable bookings proceed without payment.

## 5.12 Booking Success Screen

After successful booking:

- Success animation.
- Booking reference number.
- Business name.
- Service.
- Staff.
- Date and time.
- Payment status.

Buttons:

- View Appointment.
- Add to Calendar.
- Back to Home.

Only display a successful booking confirmation after Odoo has successfully created the appointment.

## 5.13 My Bookings Screen

Tabs:

- Upcoming.
- Completed.
- Cancelled.

Booking card:

- Service image.
- Service name.
- Business name.
- Date.
- Time.
- Staff.
- Booking number.
- Status.

Actions:

- View Details.
- Reschedule.
- Cancel Appointment.

Only show actions allowed by the business's cancellation and rescheduling policies.

## 5.14 Appointment Details Screen

Display:

- Booking reference.
- Business details.
- Service details.
- Staff details.
- Date and time.
- Price.
- Payment status.
- Booking status.
- Cancellation policy.
- Booking history, where appropriate.

Actions:

- Reschedule.
- Cancel.
- Contact Business.
- Get Directions.
- Add to Calendar.

## 5.15 Profile Screen

Sections:

- Profile Information.
- Edit Profile.
- My Appointments.
- Saved Businesses.
- Notifications.
- Help & Support.
- Privacy Policy.
- Terms & Conditions.
- Logout.

---

# 6. Complete Android Customer Booking Flow

The primary booking journey should be:

```text
Open Application
       |
       v
   Splash Screen
       |
       v
  Login / Register
       |
       v
    Home Screen
       |
       v
 Select Business / Service
       |
       v
   Service Details
       |
       v
   Select Staff
       |
       v
 Select Appointment Date
       |
       v
 Fetch Available Slots from Odoo
       |
       v
   Select Time Slot
       |
       v
   Booking Summary
       |
       v
 Customer Information
       |
       v
 Payment Option?
     /  \
Online   Pay at
Payment  Business
     |      |
 Pay 100%   |
     |      |
     +------+
        |
        v
 Odoo Validates Availability
       |
       v
 Create Appointment
       |
       v
 Confirmation / Pending Status
       |
       v
 Booking Success Screen
       |
       v
 Send Notification
       |
       v
    My Bookings
```

### Important Booking Flow Rules

- Never confirm a booking based only on the mobile app response from a cached slot.
- The server must validate the slot again.
- If a slot is taken during checkout, show a friendly message and return the customer to slot selection.
- If payment is required, handle payment confirmation separately from booking creation.
- Only two options exist: Online Payment (Razorpay, 100% of the payable amount) or Pay at Business (§9).
- A failed or abandoned online payment must not create a falsely confirmed booking.
- An online booking starts in `pending_payment`; its slot is held for the configured duration (default 10 minutes) and released at expiry (§9.6).
- If payment succeeds after hold expiry and the slot is no longer available, do not auto-confirm the booking; route to manual exception/reconciliation (§9.6).
- Pay at Business creates the booking with payment status `unpaid`; the business later uses Mark as Paid (§9.3).

---

# 7. Appointment Cancellation & Rescheduling

## 7.1 Cancellation

Customer cancellation flow:

1. Open My Bookings.
2. Select upcoming appointment.
3. Tap Cancel.
4. Display cancellation policy.
5. Ask for cancellation reason.
6. Confirm cancellation.
7. Send cancellation request to Odoo.
8. Odoo validates cancellation deadline.
9. Update booking status.
10. Release the slot.
11. No automatic refund is performed by the MVP (§9.9); if a refund is later approved it is a separate server-side policy decision.
12. Send cancellation notification.

The approved starting lifecycle policy allows customers to cancel only
`pending_confirmation` and `confirmed` bookings. A `draft` booking is
cancellable only by authorized internal staff or an administrator. Customer
cancellation is prohibited for `checked_in`, `in_progress`, `completed`,
`rejected`, `no_show`, and unknown statuses. Customer cancellation is also allowed for their own `pending_payment` booking
whether its hold is active or expired. Repeating cancellation for an already
cancelled booking returns its existing result. A non-empty reason is mandatory
for the first cancellation. The booking service records the reason and an
audit note in the same transaction; cancelling an eligible booking clears its
pending hold expiry without changing payment status or initiating a provider
call or refund. A cancelled booking remains cancelled if a payment is later
verified; payment truth and evidence are preserved against the original
booking and routed to manual reconciliation (§9.6). No automatic refunds
(§9.9).

Cancellation reasons:

- Personal reason.
- Schedule conflict.
- Wrong appointment.
- Other.

## 7.2 Rescheduling

Customer flow:

1. Open appointment details.
2. Tap Reschedule.
3. Select a new date.
4. Fetch available slots.
5. Select new slot.
6. Confirm changes.
7. Odoo validates the new slot.
8. Update the existing appointment.
9. Notify customer and staff.

Rescheduling should update the existing appointment rather than unnecessarily creating duplicate bookings.

The old slot should be released and the new slot reserved atomically.

Only `confirmed` and `pending_confirmation` bookings may be rescheduled by a
customer. A `draft` booking may be rescheduled only by authorized internal
staff or an administrator, never by a customer. `checked_in`, `in_progress`, `completed`, `cancelled`,
`rejected`, `no_show`, and unknown statuses are not reschedulable. The backend
must enforce this policy inside its authoritative reschedule method, preserve
the same booking record, and leave it unchanged when validation fails.
Rescheduling `pending_payment` is prohibited in the MVP. The customer may
cancel and rebook under §7.1; no hold or transaction-binding reschedule path
is created for pending payment.

---

# 8. Notification & Reminder System

## 8.1 Notification Types

- Booking Created.
- Booking Confirmed.
- Booking Rejected.
- Appointment Reminder.
- Appointment Rescheduled.
- Appointment Cancelled.
- Payment Successful.
- Payment Failed.
- Appointment Completed.

## 8.2 Notification Channels

Initial implementation:

- In-app notifications.
- Email notifications.
- Android Push Notifications through Firebase Cloud Messaging (FCM) for Mobile Rollout Phase 1. Apple Push Notification service (APNs) for iOS push notifications will be added in a later rollout (future, when the iOS phase is approved). Neither push integration is implemented yet; both are future delivery transports.

The notification architecture must remain platform-independent. Notification types, content/templates, scheduling and reminder rules, delivery-status tracking, and retry handling are platform-independent business logic above the delivery layer. FCM (Mobile Rollout Phase 1) and APNs (later rollout, future) are delivery transports only; notification business logic must not be designed specifically for either transport.

Optional integrations:

- SMS.
- WhatsApp Business API.

External messaging integrations must be configurable and must not be required to install the core module.

## 8.3 Reminder Configuration

Business should be able to configure:

- 24 hours before appointment.
- 2 hours before appointment.
- 30 minutes before appointment.

These are default examples; the administrator should be able to change the reminder offsets.

Example:

```text
Hello Rahul,

Your appointment is coming up!

Service: Haircut
Staff: Priya
Date: 15 December
Time: 04:30 PM

Booking ID: APT00025

Thank you!
```

## 8.4 Reminder Processing

Use Odoo scheduled actions (cron) for reminder processing.

Requirements:

- Avoid sending duplicate reminders.
- Track reminder delivery status.
- Retry temporary failures where appropriate.
- Respect customer notification preferences.
- Do not send reminders for cancelled or rejected appointments.

---

# 9. Payment Management

> **Status: FINAL APPROVED CONTRACT (WP2-E-5-E3).** This section supersedes earlier payment wording in this PRD, `docs/API_SPECIFICATION.md` and `docs/DEVELOPMENT_PLAN.md`.

The MVP supports **exactly two payment options architecturally**: `online` (**Online Payment (Razorpay)**) and `pay_at_business` (**Pay at Business**). Store the selected option in the booking's `payment_option` snapshot. Zero-payable bookings have no option, not a third option (§9.5). **R1 customer-facing exposes Pay at Business only** (§9.11).

## 9.1 Online Payment (Razorpay)

- The customer must pay **100% of the payable amount** during booking.
- No partial payment, percentage advance, fixed advance, or remaining-balance model.
- Underpayment must never be treated as successful payment.
- Verify amount, currency, transaction status and signature server-side.
- Only a verified successful online transaction can mark the booking payment as paid.
- Use native Odoo `payment.transaction` for the online transaction lifecycle and tracking, with verified business-aware isolation.
- Full automatic capture only. Partial capture and manual capture paths are disabled in the MVP.
- A native `payment.transaction` state of `done` alone never marks an appointment booking paid. Payment truth must pass through the dedicated business-aware transition after exact amount, currency, transaction status, signature and business/account binding verification; relevant native Odoo paths (confirmation, capture, partial capture, validation, cron, portal/checkout exposure and state transitions) must be guarded.
- The payable amount is computed server-side from Odoo (service price snapshot, discount, tax per §11.4). Client-supplied amounts or status are never trusted.

## 9.2 Pay at Business

- The customer books without online payment.
- The booking is created successfully with payment status `unpaid`.
- The customer pays the business directly after receiving the service.
- Payment can be made outside the system through cash, UPI, card or another method.
- The application does **not** record the payment method and does **not** maintain a collection ledger.
- No separate Pay Later option exists.
- No `payment.transaction` is created for Pay at Business.

## 9.3 Booking Status and Payment Status Are Independent (final decision)

A booking may be `completed + unpaid`. This is a valid state.

- For Pay at Business, the booking can be completed while payment remains unpaid.
- An authorized user can use the **Mark as Paid** button in Odoo, backed by a dedicated server-side transition. There is no separate API route, public endpoint or mobile/customer-token action.
- The action shows the confirmation question: **"Have you received the payment?"**
- After confirmation, payment status becomes `paid`.
- Booking status remains `completed`.
- The UI shows Paid in green and Unpaid with a warning indicator.

### Mark as Paid eligibility

- Booking must be `completed`.
- Payment option must be Pay at Business.
- Payment status must currently be `unpaid`.
- A Business Owner/Manager may act only for a business they are assigned to under the existing `appointment.business` manager policy.
- A System Administrator may act through the same audited transition with the same booking eligibility checks.
- Staff must never be authorized. Button visibility does not replace server-side authorization.

### Required implementation properties (future stage)

- Lock the booking row and recheck authorization and eligibility under the lock.
- An authorized repeat of a recorded confirmation returns the current paid state without another write or audit event.
- Set `paid_confirmed_by_id` and `paid_confirmed_at` server-side in the same transaction; leave booking status unchanged.

**ORM protection:** `write()`, `_write_internal()`, `_write_atomic()`, `_write_lifecycle()` and generic create paths must not bypass payment-status protection, even for administrators. Generic creation cannot set a caller-selected payment status. Only the dedicated controlled transition may mark Pay at Business as paid; online payment truth is controlled by the dedicated business-aware transition after verification of the native transaction in the later Razorpay stage, and a native transaction `done` state alone never marks the appointment booking paid. Client data, caller-supplied context and elevated ORM privileges do not authorize either transition.

Use `MARK_AS_PAID_NOT_ALLOWED` internally for an authorized but ineligible action; authorization failures remain access denials. This does not define an HTTP endpoint.

No payment method, collection amount, collector, collection timestamp or payment ledger fields are added for Pay at Business.

## 9.4 Payment statuses (MVP)

The active MVP payment statuses are:

- `unpaid` — no successful payment yet (the default for Pay at Business, and for online payment before verification).
- `pending` — an online payment transaction is in progress (online payment only).
- `paid` — a verified successful online payment, or a confirmed Mark as Paid for Pay at Business.
- `failed` — the online payment attempt failed.

Removed from the active MVP flow: **Partially Paid**, **Refunded** (no automatic refunds in the MVP). Historical records carrying legacy values (e.g. `partially_paid`, `refunded`) are preserved and handled by the migration/compatibility strategy in §9.9.

Payment status values are intentionally independent from booking statuses (§4.7).

## 9.5 Payment Configuration Defaults

- **Pay at Business**: enabled by default.
- **Online Payment**: disabled by default until the business has completed Razorpay configuration and Test Mode verification.
- A positive final payable amount requires a supported, available `payment_option`; zero-payable bookings proceed without payment (§9.5).
- Disabling Online Payment must not invalidate already-created transactions or break their reconciliation.
- Configuration is business-specific wherever required.
- Operational settings use Odoo Settings where appropriate, with safe defaults. Not every constant becomes a setting.
- Secrets must never be stored as new plaintext `ir.config_parameter` values (§9.7).

Derive payment requirement from the authoritative final payable amount, including applicable discounts and taxes. Do not add a `payment_required` Boolean to `appointment.service` or accept a client-supplied amount or payment requirement. Use `PAYMENT_REQUIRED` when a payable booking has no available option and `PAYMENT_OPTION_NOT_AVAILABLE` when the requested supported option is unavailable but another is available.

For zero payable, accept omitted or null `payment_option`, store `NULL`, keep `payment_status = unpaid`, and create no `payment.transaction`. Follow normal business confirmation rules; no payment hold or Mark as Paid. Zero payable is not an option code.

## 9.6 Online Payment Hold Policy (approved)

- Default payment hold: **10 minutes**.
- Hold duration is configurable through Odoo Settings.
- Use `pending_payment` for online reservations awaiting payment. `pending_confirmation` remains the separate business-confirmation state.
- `pending_payment` blocks availability while its hold is valid. At `hold_expires_at` the hold stops blocking without waiting for a status change. Expiry must never auto-confirm a booking.
- Keep `pending_payment`; do not introduce an expired booking status. API DTOs expose `hold_active` and `hold_expires_at` (derived from expiry), and booking status remains `pending_payment` after expiry.
- Any verified payment success after hold expiry—including when the slot currently appears available—requires manual reconciliation and never automatically confirms the booking. The expired hold cannot be relied on for confirmation.
- Customers may cancel their own `pending_payment` booking whether the hold is active or expired; the cancellation reason is mandatory and repeated cancellation is idempotent. Payment status is not automatically changed, and no automatic refund or provider call is made. Rescheduling `pending_payment` is prohibited in the MVP (§§7.1–7.2).
- A cancelled booking remains cancelled if a payment is later verified. Preserve payment truth and evidence against the original booking, route to manual reconciliation, and never automatically reopen the booking, reclaim its slot, rebind the provider payment ID or issue a refund.
- Reconciliation authority: Business Owner/Manager may reconcile own-business cases only; Staff has no reconciliation authority; System Administrator handles cross-business and exceptional reconciliation. No role may rebind an immutable provider payment ID or transaction binding. All reconciliation actions require append-only audit evidence (resolver, role, timestamp, disposition, rationale, verified provider identifiers, exact amount/currency, account/environment and evidence reference; never secrets).
- No automatic refunds. Booking and payment statuses remain independent.

## 9.7 Razorpay Architecture — Final Decision (Option A)

**The MVP will NOT install or depend on Odoo's standard `payment_razorpay` addon.** `payment_razorpay` must never be added to any manifest dependency list.

Preferred architecture — **Option A**:

- Official Razorpay SDK/API for provider communication.
- Reuse Odoo's native `payment.transaction` model and payment framework only with verified business-aware isolation (the standard `payment` module, not `payment_razorpay`).
- Custom provider code **`appointment_razorpay`**; never reuse the stock Razorpay provider code/webhook/portal flow.
- Implement our own custom Appointment Booking Razorpay integration.
- Implement our own secure webhook controller with an opaque per-business route token.
- Implement business-specific provider/account/environment routing.
- Implement server-side raw-body signature verification, event deduplication, leases and idempotency.
- Bind every online transaction to its booking, business, Razorpay account and environment.
- Enforce business-level isolation throughout initiation, verification and webhook processing.
- Full automatic capture only; disable partial capture and manual capture paths in the MVP.
- Guard relevant native Odoo payment paths; `done` alone never marks an appointment booking paid; payment truth passes through the dedicated business-aware transition.
- Use the approved booking-side lock order (staff → booking → payment transaction, deterministic ordering), never acquire booking/staff locks in native transaction-first paths, and process cross-domain transitions through a durable outbox. No global serialization guarantee is claimed until every mutation path is verified.

**Per-business merchant accounts.** Each appointment business must use its own Razorpay merchant credentials/account. All businesses must never be routed through the platform's single Razorpay merchant account.

Do not reuse the standard `payment_razorpay` addon or its webhook. Provider-code-only transaction lookup does not establish safe business-specific credential routing.

**Durable payment intent and binding.** One active durable payment intent per booking is authoritative. Explicit states are `intent_persisted`, `dispatch_not_started`, `provider_request_in_progress`, `outcome_unknown`, `provider_order_bound` and `known_failed_no_order`. Intent persistence and the dispatch marker precede provider order creation. An ambiguous timeout or crash becomes `outcome_unknown`; never automatically create another provider order until reconciliation establishes a safe outcome. Same-key API retries replay the existing intent/state; different-key initiation is blocked while unresolved. Zero provider lookup results do not prove non-creation and remain `outcome_unknown` until authoritative negative-result semantics are independently verified. Enforce global local uniqueness `UNIQUE(provider_code, provider_payment_id)` with an immutable binding (business, account, environment, order, transaction/intent, exact amount and currency); conflicts never silently rebind an existing payment ID. Razorpay receipt idempotency, order lookup/negative-result guarantees, timeout recovery and provider payment-ID uniqueness scope remain **UNVERIFIED**; designs must fail closed.

**Webhook routing, acknowledgement and quarantine.** The webhook URL carries an opaque per-business route token mapped server-side to business, account, environment and active/accepted secret versions. The token is only a routing hint, not proof of authenticity. Verify the exact raw body with the resolved account's active/accepted secret(s) using constant-time comparison; never fall back to another business, account or environment secret. HTTP `200` is returned only after durable acceptance and means receipt accepted, not processing completed: already-processed and actively-processing duplicates return `200` no-op; valid signed events with an unknown transaction are durably stored as signed-unbound quarantine before `200`; durable conflict records return `200` after commit; storage failure before durable acceptance returns `503`; invalid signature/unknown route/account returns `400` with bounded telemetry only and no raw-body storage; worker crashes after acknowledgement recover through lease expiry and a retry worker. Initial configurable quarantine controls: maximum body 64 KiB; per-business 500 records or 5 MiB; global 5,000 records or 50 MiB; signed quarantine admission 30/minute/business with burst 60; global signed admission 300/minute; raw verified quarantine payload 30 days; audit/evidence metadata 1 year; invalid-signature telemetry 7 days with no raw body. At a limit, never silently discard or falsely acknowledge; return `503` if durable acceptance is impossible. These are initial MVP defaults, not provider guarantees.

**Reconciliation.** Late verified success (including cancelled bookings) is routed to manual reconciliation, never automatic confirmation/reopening or refund. Business Owner/Manager handles own-business cases; Staff has no authority; System Administrator handles cross-business and exceptional cases. No role may rebind an immutable provider payment ID or transaction binding. All reconciliation requires append-only audit evidence (§9.6).

**Technical spike historical status.** The Razorpay feasibility spike was **executed read-only** and returned **READY WITH CONDITIONS — NOT PASSED**. No Razorpay integration is implemented in this stage, and nothing in this document claims the spike passed. Conditions remain unresolved and must be cleared with evidence before Group E implementation:

1. Multiple businesses with independent Razorpay credentials.
2. Secure credential storage/encryption and rotation/retention.
3. Exact transaction-to-business/provider/account/environment mapping.
4. Business-aware webhook route/secret selection and signature verification using the correct business secret.
5. Webhook event deduplication, replay, lease recovery and retry/rotation behavior.
6. Native `payment.transaction` lifecycle compatibility, including confirmation, capture, partial capture, validation, cron, portal/checkout exposure and state transitions.
7. Transaction-to-booking state consistency, locking order and durable outbox recovery.
8. Provider receipt idempotency, order lookup completeness/pagination/consistency/negative-result semantics, timeout/lost-response recovery, payment-ID uniqueness scope and capture configuration behavior.

**Secrets and rotation.** Razorpay key secrets and webhook secrets are encrypted and isolated per business/environment (encrypted storage or environment configuration) — never new plaintext `ir.config_parameter` values, never logged, never exposed to the mobile client. Rotation sequence: new credential → verify → activate → overlap → retire. Default webhook-secret overlap is 30 days, extended if verified provider retry requirements demand it. Emergency revocation must be supported. No cross-business, cross-account or cross-environment secret fallback is allowed; provider retry/rotation behavior remains UNVERIFIED until independently tested.

## 9.8 SaaS and Business Isolation

- Product business model is **SaaS subscription**.
- Platform earns subscription fees separately.
- No commission on customer service bookings in the MVP.
- Customer's service payment goes directly to the respective salon/clinic's own Razorpay merchant account.
- SaaS subscription billing is separate from customer service payments.
- Each appointment business has isolated Razorpay configuration.
- No shared platform merchant settlement for business service payments.

## 9.9 Removed Concepts and Legacy Migration Strategy

Removed from the active MVP behaviour:

- Partial Advance.
- Percentage Advance.
- Fixed Advance.
- Remaining Amount.
- Separate Pay Later option.
- Partially Paid as an active MVP payment flow.
- Cash collection workflow.
- UPI/card collection workflow.
- Collection ledger.
- Automatic refunds.
- Platform commission on customer service payments.

**Existing data (compatibility, not deletion):** the current code base already contains legacy advance-payment fields on `appointment.service` (`advance_payment_type` with values `none`/`full`/`percentage`/`fixed`, `advance_payment_percentage`, `advance_payment_amount`) and the legacy `partially_paid` (and `refunded`) payment-status values on `appointment.booking`. This documentation freeze does not modify code or data.

The migration/compatibility strategy is:

- Do **not** casually drop legacy database fields or historical values.
- Preserve existing legacy fields/columns and historical records until a dedicated, reviewed migration stage (Development Plan stage B) decides their fate.
- Do **not** invent a backfill mapping where the correct historical meaning is unknown (e.g. a `percentage`/`fixed` advance does not map unambiguously to either new option).
- Legacy records remain readable, including `partially_paid` and `refunded`; neither is produced by new flows. Unknown historical options remain unset unless established by evidence. A null historical option does not prove a booking was zero-payable.
- Preserve `hold_expires_at` data and the behavior of existing `pending_confirmation` holds. Inventory the data before a reviewed migration; do not reclassify rows as `pending_payment` from a timestamp or legacy payment status alone.
- Do not drop columns or invent mappings. New payable bookings use one of the two approved options; zero-payable bookings use no option.
- The new payment-option snapshot on the booking, the business-level payment configuration, and the Mark as Paid audit fields are introduced in stage B (model/migration preparation), not in this documentation stage.

## 9.10 Security

**Security:** Never store card numbers, CVV or sensitive payment credentials in custom Odoo models. Payment information is handled by the approved provider (Razorpay) through provider-hosted handling only. Server-side verification only — a client "success" callback is never trusted. No automatic refunds in the MVP.

## 9.11 R1/R2 Payment Policy Scope

**A. Architecture availability (R1):**
- Razorpay provider integration code remains present in the R1 codebase (provider code `appointment_razorpay`, custom webhook controller, secure raw-body signature verification, event deduplication, business-specific account/environment routing).
- Odoo's standard `payment_razorpay` addon is **not** installed, not depended on, and must never be added to any manifest (§9.7).
- FCM integration code remains present in the R1 codebase (Android push transport; iOS/APNs is a later rollout).
- SMS provider integration code remains present in the R1 codebase.
- No third-party integration code is removed merely because live testing is deferred.

**B. R1 customer-facing behavior:**
- Customer-facing R1 payment option is **Pay at Business only**.
- Online payment is **disabled and unexposed** for R1 customers (`payment_online_enabled` defaults to `False`; `_is_online_payment_ready()` returns `False`).
- No live Razorpay API calls, no real FCM provider calls, no real SMS provider calls, no real OTP delivery in R1.
- No real third-party credentials in seed data.
- No fake payment-success records.

**C. R1 internal testing:**
- Internal unit tests, mock tests, stub tests, source guards and provider-independent lifecycle tests are permitted in R1.
- Online-payment architecture tests (idempotency, locking, state transitions, validation) may run when they make no real provider calls.
- Do not remove or skip tests simply because online payment is disabled for customers.

**D. R2 (deferred):**
- Live/sandbox Razorpay provider E2E testing, webhook verification and real provider verification testing are deferred to R2.
- FCM real push notification testing is deferred to R2.
- SMS/OTP real delivery testing is deferred to R2.
- Activation of deferred customer-facing integrations requires separate PO authorization.

---

# 10. API Requirements

## 10.1 API Design

Base URL:

```text
https://your-odoo-domain.com/api/v1/
```

Use JSON request/response format.

All APIs should have:

- Authentication.
- Input validation.
- Permission validation.
- Standard error responses.
- Rate limiting where appropriate.
- Logging for important operations.
- Versioned routes.

## 10.2 Authentication APIs

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/auth/register` | Customer registration |
| POST | `/auth/login` | Customer login |
| POST | `/auth/send-otp` | Send OTP |
| POST | `/auth/verify-otp` | Verify OTP |
| POST | `/auth/logout` | Logout |
| POST | `/auth/refresh` | Refresh session |
| POST | `/auth/forgot-password` | Password recovery |

Use a secure customer session/token mechanism. Do not expose administrator credentials or a shared Odoo API key inside the Android application.

## 10.3 Business APIs

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/businesses` | Business listing |
| GET | `/businesses/{id}` | Business details |
| GET | `/businesses/{id}/categories` | Categories |
| GET | `/businesses/{id}/services` | Services |

## 10.4 Service APIs

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/services` | Service listing |
| GET | `/services/{id}` | Service details |
| GET | `/services/{id}/staff` | Assigned staff |

## 10.5 Availability APIs

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/availability/dates` | Available dates |
| GET | `/availability/slots` | Available slots |
| POST | `/availability/validate` | Validate selected slot |

Example request:

```json
{
  "business_id": 1,
  "service_id": 10,
  "staff_id": 5,
  "date": "2026-12-15"
}
```

Example response:

```json
{
  "success": true,
  "date": "2026-12-15",
  "timezone": "Asia/Kolkata",
  "slots": [
    {
      "start": "09:00",
      "end": "09:30",
      "available": true
    },
    {
      "start": "09:30",
      "end": "10:00",
      "available": true
    }
  ]
}
```

This is an illustrative contract; actual slots must be generated by the Odoo availability engine.

## 10.6 Booking APIs

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/bookings` | Create booking |
| GET | `/bookings` | Customer booking list |
| GET | `/bookings/{id}` | Booking details |
| POST | `/bookings/{id}/cancel` | Cancel booking |
| POST | `/bookings/{id}/reschedule` | Reschedule booking |

Example booking request:

```json
{
  "business_id": 1,
  "service_id": 10,
  "staff_id": 5,
  "appointment_date": "2026-12-15",
  "start_time": "09:00",
  "payment_option": "pay_at_business",
  "customer_notes": "Please confirm before arrival"
}
```

For positive-payable bookings the request must include `payment_option` (`online` or `pay_at_business`); zero-payable bookings omit it or send `null` (PRD §9.5). The authenticated customer must be identified from the server-side session. Do not trust a customer ID sent by the application.

The payment endpoints (`POST /payments/initiate`, `GET /payments/{payment_reference}`, `POST /payments/verify`, and the provider-facing `POST /payments/webhook/appointment_razorpay/{route_token}`), booking/payment DTOs, error mapping and mobile-client behavior are specified in `docs/API_SPECIFICATION.md` §1.6, §5.10 and §7.0–§7.9. Payment policy remains §9; Mark as Paid and manual reconciliation have no customer/mobile endpoint. The WP2-E-5 Step 2 payment API contract text is frozen and Gate 2 (API/contract approval) is **APPROVED** by the explicit Product Owner approval recorded in the engagement record. Gate 3 (technical verification with evidence) is **PASS** following Product Owner governance acceptance on 2026-12-18 of the combined M0 evidence package (`WP2-E-5_M0_GATE_3_EVIDENCE_CLOSURE_PACKAGE.md`) and E5 reconciliation (`WP2-E-5_E5_DOCUMENTATION_RECONCILIATION_AND_GATE_3_REASSESSMENT.md`; executed 2026-12-18) as the formal Gate 3 evidence baseline — evidence acceptance only, not implementation; provider test-mode runtime verification is E7-B post-Gate-4 work. Gate 4 (implementation authorization) remains **NOT GRANTED**.

## 10.7 Profile APIs

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/customers/me` | Customer profile |
| PUT | `/customers/me` | Update profile |
| GET | `/customers/me/bookings` | Booking history |
| GET | `/notifications` | Notifications |
| POST | `/notifications/{id}/read` | Mark notification as read |

## 10.8 Standard API Response

Success:

```json
{
  "success": true,
  "message": "Appointment created successfully",
  "data": {
    "booking_id": 25,
    "booking_number": "APT00025",
    "status": "confirmed"
  }
}
```

Error:

```json
{
  "success": false,
  "error": {
    "code": "SLOT_UNAVAILABLE",
    "message": "This time slot is no longer available."
  }
}
```

Use consistent HTTP status codes, including 400, 401, 403, 404, 409 and 422 where appropriate.

---

# 11. Odoo Data Models

Suggested custom models:

## 11.1 `appointment.business`

Business configuration.

Important fields:

- name
- logo
- cover_image
- category_id
- partner_id
- company_id
- phone
- email
- address
- timezone
- currency_id
- working_schedule_id
- booking_enabled
- payment configuration: Pay at Business enabled (default on), Online Payment enabled (default off until Razorpay configuration and Test Mode verification succeed), per-business Razorpay merchant account references (encrypted/secret references only — never plaintext secrets), hold duration configured separately through Odoo Settings (§9.5–§9.7)
- cancellation_policy
- reschedule_policy
- active

## 11.2 `appointment.service`

Service definitions.

Important fields:

- name
- code
- business_id
- category_id
- description
- image
- duration
- slot_interval
- buffer_before
- buffer_after
- price
- currency_id
- staff_ids
- advance_payment_type, advance_payment_percentage, advance_payment_amount (legacy; retained for compatibility only — §9.9). Payment requirement is derived, not stored on the service (§9.5).
- booking_enabled
- active

## 11.3 `appointment.staff`

Staff-to-business and service assignment.

Important fields:

- name
- business_id
- employee_id
- resource_id
- user_id
- service_ids
- working_schedule_id
- profile_image
- description
- active

Where appropriate, use standard Odoo employee and resource relationships rather than duplicating employee data.

## 11.4 `appointment.booking`

Main appointment record.

Important fields:

- name
- business_id
- customer_id
- service_id
- staff_id
- appointment_date
- start_datetime
- end_datetime
- duration
- service_price
- discount
- tax_amount
- total_amount
- currency_id
- booking_status
- payment_status (controlled transition only; never writable through generic ORM — §9.3)
- payment_option (immutable snapshot: `online` or `pay_at_business`; null for zero payable and for unknown historical options — §9)
- paid_confirmed_by_id, paid_confirmed_at (Mark as Paid audit, Pay at Business only — §9.3)
- hold_expires_at (online payment hold expiry — §9.6)
- booking_source
- customer_notes
- internal_notes
- cancellation_reason
- rescheduled_from_id
- reminder_state

## 11.5 `appointment.question`

Custom customer questions.

Fields:

- name
- business_id
- service_ids
- question_type
- is_required
- selection_options
- active

Question types:

- Text.
- Multiline Text.
- Dropdown.
- Yes/No.

## 11.6 `appointment.answer`

Customer responses.

Fields:

- booking_id
- question_id
- answer_text
- answer_value

## 11.7 `appointment.notification`

Notification tracking.

Fields:

- booking_id
- customer_id
- notification_type
- channel
- scheduled_datetime
- sent_datetime
- delivery_status
- error_message

## 11.8 Data Model Relationships

```text
appointment.business
       |
       +---- appointment.service
       |             |
       |             +---- appointment.staff
       |
       +---- appointment.staff
       |
       +---- appointment.booking
                     |
                     +---- res.partner
                     |
                     +---- appointment.service
                     |
                     +---- appointment.staff
                     |
                     +---- appointment.answer
                     |
                     +---- appointment.notification
```

The exact relationships and model boundaries should be finalized during technical design. Avoid duplicating standard Odoo fields and records.

---

# 12. Multi-Business Architecture

The product should be designed with multi-business capability in mind.

A business must only see its own:

- Services.
- Staff.
- Customers where access is restricted.
- Appointments.
- Schedules.
- Reports.
- Configuration.

### Multi-Business Requirements

- Business-wise record isolation.
- Business-specific services.
- Business-specific staff.
- Business-specific working schedules.
- Business-specific booking policies.
- Business-specific notifications.
- Business-specific payment configuration.
- Business-specific (isolated) Razorpay merchant account and credentials: customer service payments settle directly to the respective business's own Razorpay account. No shared platform merchant settlement for business service payments; no commission on customer service bookings in the MVP (§9.7–§9.8).
- SaaS subscription billing is separate from customer service payments.

Use Odoo company and record-rule mechanisms where appropriate.

For a SaaS deployment, decide whether businesses will share one Odoo database/company environment or receive separate databases. This deployment decision must not be hidden inside the booking logic.

**Important:** Record rules must be tested against both backend and mobile API access. Hiding a menu is not a security mechanism.

---

# 13. User Roles & Permissions

## 13.1 System Administrator

Permissions:

- Full configuration.
- Manage all businesses.
- Manage all services.
- Manage all staff.
- Manage all appointments.
- Manage users.
- View all reports.
- Configure integrations.
- May perform the controlled Mark as Paid transition (same eligibility validation; never via generic ORM write — §9.3).

## 13.2 Business Owner / Manager

Permissions:

- Manage assigned business.
- Manage services.
- Manage staff.
- Manage schedules.
- View appointments.
- Confirm/reject appointments.
- Cancel/reschedule appointments.
- View reports.
- Manage business settings.
- Mark as Paid for completed, unpaid `pay_at_business` bookings of the assigned business through the controlled Odoo action (§9.3).

## 13.3 Staff Member

Permissions:

- View assigned appointments.
- View personal schedule.
- Check in customers.
- Start service.
- Complete service.
- Update permitted appointment notes.

Staff should not access other staff members' private data or unrelated business configuration.

## 13.4 Customer

Permissions through the Android application (Mobile Rollout Phase 1):

- View public services.
- View eligible staff.
- Check availability.
- Create own bookings.
- View own appointments.
- Cancel/reschedule eligible bookings.
- Update own profile.
- View own notifications.

---

# 14. Odoo Backend Menu Structure

Suggested menu hierarchy:

```text
Appointment Management
│
├── Dashboard
│
├── Appointments
│   ├── All Appointments
│   ├── Today's Appointments
│   ├── Upcoming Appointments
│   ├── Pending Confirmation
│   ├── Calendar
│   └── Cancelled Appointments
│
├── Services
│   ├── All Services
│   └── Service Categories
│
├── Staff
│   ├── Staff Members
│   └── Staff Schedules
│
├── Customers
│   └── Customers
│
├── Reports
│   ├── Appointment Analysis
│   ├── Staff Performance
│   ├── Service Analysis
│   └── Revenue Analysis
│
└── Configuration
    ├── Business Profile
    ├── Working Schedules
    ├── Booking Settings
    ├── Reminder Settings
    ├── Cancellation Policies
    └── API / Mobile Settings
```

---

# 15. Reporting & Analytics

Reports should be available in Odoo.

### Appointment Reports

- Total Appointments.
- Confirmed Appointments.
- Completed Appointments.
- Cancelled Appointments.
- No-Show Appointments.

### Staff Reports

- Total Appointments per Staff.
- Completed Appointments per Staff.
- Cancellation Rate.
- Staff Utilization.

### Service Reports

- Most Booked Services.
- Least Booked Services.
- Service-wise Revenue.
- Service-wise Cancellation.

### Revenue Reports

- Daily Revenue.
- Weekly Revenue.
- Monthly Revenue.
- Service-wise Revenue.
- Payment Status Analysis.

Use appropriate Odoo graph, pivot and list views.

Reports must use actual payment and accounting data where integrated. Do not equate booking value with collected revenue. Pay at Business payments are not recorded in the system (no collection ledger — §9.2); revenue figures based on payment status must not imply collected cash for Pay at Business bookings.

---

# 16. Flutter Application Technical Requirements

## 16.1 Recommended Technology

- Flutter.
- Dart.
- Material 3 with a custom theme.
- REST API integration.
- Firebase Cloud Messaging (FCM) for Android push notifications in Mobile Rollout Phase 1, within a platform-independent notification architecture (see §8.2). Apple Push Notification service (APNs) for iOS will be added in a later rollout (future, when the iOS phase is approved). Notification business logic must not be designed specifically for either transport. Neither push integration is implemented yet.
- Secure token storage (Android secure storage in Mobile Rollout Phase 1).
- Android Studio / Android SDK for Android build, run, and testing on Android emulator and device. (Xcode will be required only when the later iOS phase is approved.)
- Local caching for non-sensitive display data.

## 16.2 Suggested Project Structure

```text
appointment_booking_app/
│
├── lib/
│   ├── main.dart
│   │
│   ├── core/
│   │   ├── config/
│   │   ├── constants/
│   │   ├── network/
│   │   ├── storage/
│   │   ├── theme/
│   │   ├── utils/
│   │   └── widgets/
│   │
│   ├── features/
│   │   ├── splash/
│   │   ├── onboarding/
│   │   ├── authentication/
│   │   ├── home/
│   │   ├── business/
│   │   ├── categories/
│   │   ├── services/
│   │   ├── staff/
│   │   ├── availability/
│   │   ├── booking/
│   │   ├── payments/
│   │   ├── appointments/
│   │   ├── notifications/
│   │   └── profile/
│   │
│   ├── models/
│   ├── repositories/
│   └── routes/
│
├── assets/
│   ├── images/
│   ├── icons/
│   └── fonts/
│
└── test/
```

Use a feature-based architecture with a clear separation between UI, state management, repositories and API services.

Recommended state management: Riverpod or Bloc. Choose one and use it consistently.

## 16.3 Mobile Application Quality

- Responsive layouts.
- Loading states.
- Empty states.
- Error states.
- API retry handling.
- Form validation.
- Secure authentication.
- Offline-friendly cached content.
- Accessible text sizes.
- Smooth transitions.
- Android-native user experience within the retained Material 3 design system (see §5.1): Android navigation conventions including platform back handling where supported, native-feeling dialogs and interactions, Android-style date and time picker experiences where appropriate, and proper safe-area handling.

The app must never show cached availability as guaranteed bookability.

---

# 17. Security Requirements

Security is mandatory because the application exposes customer and appointment information.

Requirements:

1. HTTPS for all production API traffic.
2. Secure token storage.
3. Token expiration and revocation (access token 30 minutes; refresh token 30 days sliding; session idle 30 days; session absolute 90 days; six active sessions with LRU eviction; refresh grace 60 seconds).
4. OTP expiration and attempt limits (OTP validity 300 seconds; maximum 5 wrong attempts, locking on the fifth; 30-second resend cooldown; 5 requests per 10 minutes per mobile, 10 per 10 minutes per IP).
5. Rate limiting for authentication endpoints (dedicated READ COMMITTED rate-limit cursor; atomic once-only consumption; approved OTP thresholds).
6. Server-side authorization.
7. Customer data isolation.
8. Business record isolation.
9. Input validation.
10. Protection against IDOR vulnerabilities.
11. Safe image upload validation.
12. Audit logs for important booking operations.
13. No API secrets embedded in Flutter source code.
14. No unrestricted public access to internal Odoo models.
15. Payment information must be handled by approved providers. Payment status is changed only through validated server-side transitions; generic ORM `write()`/`_write_internal()` never modify `payment_status` (§9.3). Razorpay credentials/secrets are per-business, stored encrypted or in environment configuration, never plaintext `ir.config_parameter`, never exposed to clients (§9.7).
16. Sensitive customer information must not appear in application logs.

Use dedicated API methods with narrowly scoped permissions.

Use Odoo's ORM and access controls. Never build raw SQL booking logic that bypasses Odoo security.

---

# 18. Booking Engine Edge Cases

The following cases must be tested:

| Scenario | Expected behavior |
|---|---|
| Two customers book same slot | Only one succeeds |
| Staff is on leave | Staff slots unavailable |
| Service becomes inactive | New bookings blocked |
| Business is closed | No slots returned |
| Customer selects past date | Request rejected |
| Appointment is cancelled | Slot released |
| Appointment is rescheduled | Old slot released and new slot reserved |
| Staff schedule changes | Future availability recalculated |
| Payment fails | No false payment confirmation |
| Payment succeeds after hold expiry and slot is gone | Booking not auto-confirmed; routed to manual exception/reconciliation |
| Underpayment / wrong amount or currency | Treated as failed verification, never as paid |
| Mark as Paid on non-eligible booking | Rejected (status, option, or authorization mismatch) |
| Mark as Paid repeated (double tap) | Idempotent; no second audit write |
| Generic ORM write to `payment_status` | Rejected, including for administrators |
| API request times out | Client can safely retry |
| Customer taps Book twice | Duplicate booking prevented |
| Business timezone differs from phone | Correct business-local time displayed |
| Appointment duration changes | Existing booking snapshots remain correct |

Use idempotency keys for booking submission and payment callbacks where appropriate.

---

# 19. Non-Functional Requirements

## Performance

- Home screen should load efficiently.
- API calls should be optimized.
- Availability queries should avoid unnecessary database queries.
- Use pagination for large lists.
- Use appropriate database indexes.
- Avoid N+1 ORM query patterns.

## Scalability

- Support multiple businesses.
- Support multiple services.
- Support multiple staff.
- Support multiple bookings per day.
- Keep integrations modular.
- Keep the booking engine reusable.

## Reliability

- Booking operations must be transactional.
- Payment callbacks must be idempotent.
- Notifications must have retry/error tracking.
- Booking data must remain consistent between Odoo and the Android application.

## Localization

- English initially.
- Hindi support should be possible.
- Indian Rupee support.
- Configurable currency.
- Timezone-aware appointment display.
- Date/time formatting based on locale.

---

# 20. Testing & Quality Assurance

## Odoo Module Tests

- Module installation.
- Module upgrade.
- Service creation.
- Staff creation.
- Schedule creation.
- Appointment creation.
- Availability calculation.
- Double booking prevention.
- Cancellation.
- Rescheduling.
- Permissions.
- Record rules.
- Reminder cron.
- API authentication.
- API validation.

## Android Tests

Run in Android Studio on the Android Emulator and on a physical Android device:

- Splash screen.
- Registration.
- Login.
- OTP verification.
- Home screen.
- Service browsing.
- Staff selection.
- Date selection.
- Slot selection.
- Booking creation.
- Booking success.
- Cancellation.
- Rescheduling.
- Notifications.
- Profile updates.

## Integration Tests

Test complete journeys:

1. Create service in Odoo → Display in Android application.
2. Create staff in Odoo → Display in Android application.
3. Change schedule in Odoo → Update available slots in Android application.
4. Book from Android application → Appointment appears in Odoo.
5. Book from Odoo → Appointment appears in Android application.
6. Cancel in Android application → Status changes in Odoo.
7. Cancel in Odoo → Android application reflects cancellation.
8. Reminder sent from Odoo → Android application receives notification.

---

# 21. Development Phases

### Mobile Rollout Phases

- **Mobile Rollout Phase 1 – Android (first release):** Flutter Android application development and its initial release. The Android application is built, run, and tested with Android Studio / Android SDK. This is the only mobile platform in the current development scope. No mobile implementation has started yet.
- **Later rollout – iOS (future):** Flutter iOS application development, planned to reuse the shared Flutter codebase, postponed until after the Android first release and subject to separate planning and approval. iOS-specific implementation tasks are future scope, not current implementation requirements.

The Odoo 20 backend and the REST API architecture must remain platform-agnostic and must not depend on Android-specific functionality, so the iOS application can be added in a later rollout without changing the backend architecture or API functionality.

These Mobile Rollout Phases are a separate numbering scheme from the internal development phases below. The internal development phases (Phases 1–7) are unchanged and are not renumbered by the Mobile Rollout Phases: internal Phase 5 delivers the Android application for Mobile Rollout Phase 1, and the iOS application follows as future work after internal Phase 7.

## Phase 1 – Odoo Foundation

Develop:

- Module structure.
- Manifest and dependencies.
- Business configuration.
- Service categories.
- Service management.
- Staff management.
- Working schedules.
- Security groups.
- Access rights.

**Deliverable:** Installable Odoo 20 module with functional master data management.

## Phase 2 – Booking Engine

Develop:

- Availability engine.
- Slot generation.
- Appointment model.
- Booking creation.
- Booking confirmation.
- Cancellation.
- Rescheduling.
- Double booking protection.

**Deliverable:** Fully working booking engine from Odoo backend.

## Phase 3 – Odoo UI

Develop:

- Dashboard.
- Appointment list.
- Calendar.
- Service views.
- Staff views.
- Customer views.
- Reports.
- Configuration screens.

**Deliverable:** Complete Odoo management interface.

## Phase 4 – API Development

Develop:

- Authentication.
- Business APIs.
- Service APIs.
- Staff APIs.
- Availability APIs.
- Booking APIs.
- Customer APIs.
- Notification APIs.

**Deliverable:** Tested API layer connected to Odoo business logic.

## Phase 5 – Android UI (Mobile Rollout Phase 1 – First Release)

Develop:

- Design system.
- Splash screen.
- Onboarding.
- Authentication.
- Home.
- Explore.
- Services.
- Staff.
- Availability.
- Booking.
- My Bookings.
- Profile.

**Deliverable:** Functional Flutter Android application, built, run, and tested with Android Studio / Android SDK.

## Phase 6 – Integration

Develop:

- Odoo API integration.
- Authentication integration.
- Booking synchronization.
- Cancellation synchronization.
- Rescheduling synchronization.
- Push notifications.
- Payment integration: Online Payment (Razorpay, Option A — §9.7) and Pay at Business (§9.2), per the final payment policy in §9.

**Deliverable:** Fully connected Odoo and Android application.

## Phase 7 – Final QA

Perform:

- Functional testing.
- Integration testing.
- Security testing.
- Performance testing.
- Concurrent booking testing.
- Android device and Android Emulator testing in Android Studio.
- Odoo installation and upgrade testing.

**Deliverable:** Production-ready MVP (Android first release).

## Future – iOS Application (later rollout)

**Future scope only — not part of the current development scope or the Android first release. Subject to separate planning and approval.**

Develop later, after the Android initial release:

- Flutter iOS application reusing the shared Flutter codebase, with the same platform-agnostic Odoo 20 backend and REST API.
- iOS push notifications (Apple Push Notification service, APNs) when the iOS phase is approved.
- iOS device testing (Xcode required at that stage).

**Deliverable:** Functional Flutter iOS application. This future work must be achievable without changing Odoo business logic, data models, or API functionality. It is a later rollout only and does not renumber internal development Phases 1–7.

---

# 22. MVP Acceptance Criteria

The first release is considered complete only when all the following work:

- [ ] Odoo custom module installs successfully on Odoo 20.
- [ ] Required standard dependencies install automatically.
- [ ] Business configuration works.
- [ ] Services can be created and managed.
- [ ] Staff can be assigned to services.
- [ ] Staff schedules can be configured.
- [ ] Staff leaves and breaks affect availability.
- [ ] Available time slots are generated correctly.
- [ ] Customers can register/login in the Android application.
- [ ] Customers can browse services.
- [ ] Customers can select staff.
- [ ] Customers can select dates and slots.
- [ ] Customers can create appointments.
- [ ] Appointments appear in Odoo.
- [ ] Appointment changes synchronize with the Android application.
- [ ] Double booking is prevented.
- [ ] Cancellation works correctly.
- [ ] Rescheduling works correctly.
- [ ] Appointment reminders are sent.
- [ ] Customer data is protected.
- [ ] Business data is isolated.
- [ ] API authentication and permissions work.
- [ ] Both payment options work end-to-end: Online Payment (Razorpay, 100% of payable amount, server-verified) and Pay at Business (booking created `unpaid`, Mark as Paid by authorized Owner/Manager after completion, booking stays `completed`).
- [ ] Paid and Unpaid payment statuses are shown distinctly (Paid green, Unpaid with warning indicator).
- [ ] Main booking flow passes end-to-end tests.

---

# 23. Future Enhancements – Version 2+

The architecture should allow the following future features without rebuilding the core booking engine.

### Customer Features

- Favourite businesses.
- Appointment ratings and reviews.
- Loyalty points.
- Referral rewards.
- Coupons and promotional offers.
- Multiple saved addresses.
- Family member bookings.
- Waitlist for fully booked slots.

### Business Features

- Subscription plans.
- Staff commission management.
- Advanced analytics.
- Customer CRM.
- Automated marketing.
- WhatsApp automation.
- Multiple business branches.
- Resource/room/equipment booking.
- Group appointments.
- Recurring appointments.
- Walk-in customer management.

### Platform Features

- iOS application (later rollout, future — after the Android first release; shared Flutter codebase planned, subject to separate approval).
- Customer-facing web booking portal.
- Business owner mobile application.
- SaaS subscription billing.
- Centralized platform administration.
- White-label mobile applications.

---

# 24. Product Monetization

The reference concept suggests a possible price of ₹299–₹799/month.

This can be treated as an initial pricing hypothesis, not a validated market price.

Suggested packages:

| Feature | Starter | Professional |
|---|---|---|
| Monthly Price | ₹299 | ₹799 |
| Services | Limited | Higher/unlimited |
| Staff | Limited | Higher/unlimited |
| Online Booking | Yes | Yes |
| Appointment Calendar | Yes | Yes |
| Customer Management | Basic | Advanced |
| Email Reminders | Yes | Yes |
| Push Notifications | Yes | Yes |
| Reports | Basic | Advanced |
| WhatsApp Integration | Optional paid add-on | Optional paid add-on |

Final limits, pricing and operating costs should be decided after market validation.

**Monetization model (final, §9.8):** the product is a SaaS subscription business. The platform earns subscription fees separately. There is **no commission on customer service bookings** in the MVP, and customer service payments settle directly to each business's own Razorpay merchant account. SaaS subscription billing is separate from customer service payments.

---

# 25. Important Development Instructions for AI Coding Agents

The following instructions must be followed when implementing this product.

## Odoo Development Rules

1. Target Odoo 20.0 only.
2. Follow native Odoo 20 development conventions.
3. Use standard Odoo modules whenever possible.
4. Do not unnecessarily recreate standard Odoo functionality.
5. Keep custom functionality inside `knk_appointment_booking`.
6. Keep optional integrations in separate modules.
7. Use proper Python models, ORM methods, XML views and security files.
8. Do not use deprecated Odoo APIs.
9. Use Odoo 20-compatible OWL components where custom frontend functionality is necessary.
10. Keep business logic out of controllers.
11. Keep booking operations transactional.
12. Write automated tests for core functionality.
13. Ensure module installation and upgrade compatibility.
14. Do not hardcode database IDs.
15. Do not use unrestricted `sudo()` to bypass security.
16. Follow company and record-rule restrictions.

## Flutter Development Rules

1. Use Flutter and Dart.
2. Target Android for Mobile Rollout Phase 1 (first release); use Android Studio / Android SDK to build, run, and test the Android application. iOS is future scope (later rollout, shared Flutter codebase planned) and must not be implemented in the current scope. No mobile implementation has started yet.
3. Keep all UI, API integration, and business-rule enforcement platform-agnostic: the Odoo 20 backend and REST API must not depend on Android-specific functionality, so iOS can be added in a later rollout without backend or API changes.
4. Build reusable UI components.
5. Follow the approved design system.
6. Separate UI and API/business integration.
7. Use secure token storage.
8. Handle loading, error and empty states.
9. Do not hardcode business data.
10. Fetch all dynamic content from Odoo.
11. Never calculate final availability or booking confirmation locally.
12. Follow the API contract.

## API Development Rules

1. Use versioned custom API routes.
2. Validate all input.
3. Validate customer identity.
4. Validate business ownership and access.
5. Validate service/staff relationships.
6. Recheck availability during booking.
7. Prevent duplicate requests.
8. Return structured error responses.
9. Use secure authentication.
10. Do not expose internal Odoo records without authorization.

## AI Agent Workflow

Do not generate the entire product in one uncontrolled coding pass.

Work phase by phase:

1. First inspect the existing Odoo 20 source and available standard modules.
2. Prepare a technical implementation plan.
3. Create the custom module skeleton.
4. Implement and test Phase 1.
5. Continue to Phase 2 only after Phase 1 passes.
6. Complete and test each phase before starting the next.
7. Keep a development progress document.
8. Report completed features, pending work and test results.
9. Never mark a feature complete without testing it.

---

# 26. Final Product Definition

The final product consists of two connected applications.

**Odoo 20 – Business Management System**

The business owner and staff use Odoo to manage the complete appointment business.

It controls:

- Business settings.
- Services.
- Staff.
- Availability.
- Appointments.
- Customers.
- Payments.
- Notifications.
- Reports.

**Flutter Android – Customer Booking Application (Mobile Rollout Phase 1 – First Release)**

Customers use the Android application to:

- Discover services.
- Select staff.
- View availability.
- Book appointments.
- Make payments.
- Manage bookings.
- Receive reminders.

Both applications communicate with one Odoo backend through a secure, versioned API. The iOS application is a later rollout (future) and is planned to reuse the shared Flutter codebase and the same platform-agnostic backend and API without changes to Odoo business logic or API functionality, subject to separate planning and approval.

**Core architectural principle:**

Odoo owns all business data and business rules. Flutter provides the customer experience. Neither application should maintain a separate competing booking system.

**End Result:** A reusable, multi-industry Appointment & Booking Management product built on Odoo 20, with a modern Android application for the Mobile Rollout Phase 1 first release, an iOS application planned for a later rollout (future, shared Flutter codebase), and a scalable foundation for future SaaS commercialization.
