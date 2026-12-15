# PRODUCT REQUIREMENTS DOCUMENT (PRD)
# Appointment & Booking Management System

**Product Name:** Appointment & Booking Management System  
**Odoo Version:** Odoo 20.0  
**Backend:** Odoo 20 Custom Module  
**Mobile Application:** Flutter – iOS (Apple iPhone) — Phase 1, first release
**Architecture:** Odoo Backend + REST API + iOS App (Phase 1); Android App (Phase 2, future)
**Target Market:** India initially, expandable globally  
**Document Version:** 1.0  
**Product Type:** Multi-industry appointment scheduling SaaS

---

# 1. Product Overview

## 1.1 Vision

Build a complete appointment and booking management solution using Odoo 20 as the central backend and a Flutter-based iOS application for Apple iPhone for customers. The first mobile release targets iOS only; Android is deferred to Phase 2 (future).

The system should allow businesses to manage their services, employees, schedules, availability, appointments, customers, payments and reminders from Odoo.

Customers should be able to discover services, select staff members, check available time slots, book appointments, make payments and manage their appointments through the iOS application.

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
8. Synchronize iOS application and Odoo data.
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
- Flutter iOS application for Apple iPhone (Phase 1, first release). Android application development is Phase 2 (future) and is not part of the current development scope.
- Secure API integration.
- Odoo dashboard and reports.

Advanced features such as subscriptions, loyalty points, advanced marketing and multiple payment providers can be added in later phases.

---

# 2. Technical Architecture

## 2.1 Overall Architecture

```text
                 CUSTOMER
                    |
                    v
        FLUTTER iOS APP (IPHONE)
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

### B. iOS Application (Phase 1 – First Release)

Flutter application for Apple iPhone responsibilities. The same platform-agnostic Flutter codebase, Odoo backend, and REST API architecture will support Android in Phase 2 (future); no backend or API component may depend on iOS-specific functionality:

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

- Appointment created in iOS application → saved in Odoo.
- Appointment created in Odoo → visible in iOS application.
- Staff availability changed in Odoo → reflected in iOS application.
- Appointment cancelled in Odoo → reflected in iOS application.
- Payment status updated in Odoo → reflected in iOS application.

The iOS application (Phase 1) — and the future Android application (Phase 2) — must never independently decide whether a slot is available or whether a booking is confirmed.

---

# 3. Odoo 20 Module Architecture

## 3.1 Main Custom Module

Suggested technical module name:

`knk_appointment_booking`

Display name:

**Appointment & Booking Management**

The custom module should extend standard Odoo functionality wherever appropriate instead of rebuilding existing features.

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
| `payment` | Odoo payment integration |
| `appointment` | Integrate existing Odoo Appointments functionality if installed and compatible |
| `sms` | SMS reminders, if supported by configured providers |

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
│   └── notification_controller.py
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
| Advance Payment | Optional prepayment |
| Booking Questions | Custom questions |
| Active | Service availability |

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
| Payment Status | Payment state |
| Booking Source | iOS (Phase 1), Android (Phase 2, future), Odoo, Website, Admin |
| Booking Status | Appointment lifecycle |
| Customer Notes | Customer instructions |
| Internal Notes | Staff/admin notes |

### Appointment Statuses

- Draft.
- Pending Confirmation.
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

Every important status change should be recorded in the Odoo chatter or an appropriate audit log.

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
12. Pending bookings should block availability only according to a clearly configured hold policy.

### Double Booking Prevention

Availability shown in the iOS application is only an initial indication.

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
changes whether the booking blocks availability; a future hold/payment
lifecycle service must validate and write it transactionally.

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
separate; refunds and provider calls are outside this stage.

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
request model. Payment idempotency remains a separate future operation.

---

# 5. iOS Application – UI/UX Requirements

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

### iOS-Native User Experience

The iOS application must provide an iOS-native user experience on Apple iPhone while retaining Flutter and the existing Material 3 design-system decision above (see also §16.1). A complete Cupertino-only rewrite is not required.

Requirements:

- Follow iOS navigation conventions, including swipe-back handling where supported.
- Use native-feeling dialogs and interactions.
- Use iOS-style date and time picker experiences where appropriate.
- Apply proper safe-area and notch handling on supported iPhone models.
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

If advance payment is required, show the payment step before final confirmation.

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

# 6. Complete iOS Customer Booking Flow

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
 Payment Required?
      / \
    Yes  No
     |    |
     v    |
 Payment  |
     |    |
     +----+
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
- A failed or abandoned payment must not create a falsely confirmed booking.
- If payment is pending, maintain a clearly defined temporary booking state with an expiry policy.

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
11. Initiate refund if applicable.
12. Send cancellation notification.

The approved starting lifecycle policy allows customers to cancel only
`pending_confirmation` and `confirmed` bookings. A `draft` booking is
cancellable only by authorized internal staff or an administrator. Customer
cancellation is prohibited for `checked_in`, `in_progress`, `completed`,
`rejected`, `no_show`, and unknown statuses. Repeating cancellation for an
already cancelled booking returns its existing result. A non-empty reason is
required for the first cancellation. The booking service records the reason
and an audit note in the same transaction; cancelling a pending booking
clears its hold expiry without changing payment status. Refund eligibility
and provider behavior remain separate policy/integration decisions.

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
- iOS Push Notifications through the Apple Push Notification service (APNs) for Mobile Rollout Phase 1. Firebase Cloud Messaging (FCM) for Android push notifications will be added in Mobile Rollout Phase 2 (future).

The notification architecture must remain platform-independent. Notification types, content/templates, scheduling and reminder rules, delivery-status tracking, and retry handling are platform-independent business logic above the delivery layer. APNs (Mobile Rollout Phase 1) and FCM (Mobile Rollout Phase 2, future) are delivery transports only; notification business logic must not be designed specifically for APNs.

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

Payment should be optional and configurable.

Supported booking modes:

1. Pay at Business.
2. Full Advance Payment.
3. Partial Advance Payment.

Payment requirements:

- Service amount.
- Discount.
- Tax.
- Advance amount.
- Remaining amount.
- Payment method.
- Transaction reference.
- Payment status.

Payment statuses:

- Unpaid.
- Pending.
- Paid.
- Failed.
- Partially Paid.
- Refunded.

Use Odoo payment infrastructure when the relevant payment module and provider are available.

For India, potential payment providers can include UPI-supported gateways such as Razorpay, subject to availability, configuration and provider approval.

**Security:** Never store card numbers, CVV or sensitive payment credentials in custom Odoo models.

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

Use a secure customer session/token mechanism. Do not expose administrator credentials or a shared Odoo API key inside the iOS application.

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
  "customer_notes": "Please confirm before arrival"
}
```

The authenticated customer must be identified from the server-side session. Do not trust a customer ID sent by the application.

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
- advance_payment_type
- advance_payment_amount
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
- payment_status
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

Permissions through the iOS application (Phase 1):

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

Reports must use actual payment and accounting data where integrated. Do not equate booking value with collected revenue.

---

# 16. Flutter Application Technical Requirements

## 16.1 Recommended Technology

- Flutter.
- Dart.
- Material 3 with a custom theme.
- REST API integration.
- Apple Push Notification service (APNs) for iOS push notifications in Mobile Rollout Phase 1, within a platform-independent notification architecture (see §8.2). Firebase Cloud Messaging (FCM) for Android will be added in Mobile Rollout Phase 2 (future). Notification business logic must not be designed specifically for APNs.
- Secure token storage (iOS Keychain in Phase 1).
- Xcode for iOS build, run, and testing on Apple iPhone (simulator and device).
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
- iOS-native user experience within the retained Material 3 design system (see §5.1): iOS navigation conventions including swipe-back handling where supported, native-feeling dialogs and interactions, iOS-style date and time picker experiences where appropriate, and proper safe-area and notch handling. A complete Cupertino-only rewrite is not required.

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
15. Payment information must be handled by approved providers.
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
- Booking data must remain consistent between Odoo and the iOS application.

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

## iOS Tests

Run in Xcode on the iOS Simulator and on a physical Apple iPhone:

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

1. Create service in Odoo → Display in iOS application.
2. Create staff in Odoo → Display in iOS application.
3. Change schedule in Odoo → Update available slots in iOS application.
4. Book from iOS application → Appointment appears in Odoo.
5. Book from Odoo → Appointment appears in iOS application.
6. Cancel in iOS application → Status changes in Odoo.
7. Cancel in Odoo → iOS application reflects cancellation.
8. Reminder sent from Odoo → iOS application receives notification.

---

# 21. Development Phases

### Mobile Rollout Phases

- **Mobile Rollout Phase 1 – iOS (first release):** Flutter iOS application development for Apple iPhone and its initial release. The iOS application is built, run, and tested with Xcode. This is the only mobile platform in the current development scope.
- **Mobile Rollout Phase 2 – Android (future):** Flutter Android application development, postponed until after the iOS first release. Android-specific implementation tasks are future scope, not current implementation requirements.

The Odoo 20 backend and the REST API architecture must remain platform-agnostic and must not depend on iOS-specific functionality, so the Android application can be added in Mobile Rollout Phase 2 without changing the backend architecture or API functionality.

These Mobile Rollout Phases are a separate numbering scheme from the internal development phases below. The internal development phases (Phases 1–7) are unchanged and are not renumbered by the Mobile Rollout Phases: internal Phase 5 delivers the iOS application for Mobile Rollout Phase 1, and the Android application for Mobile Rollout Phase 2 follows as future work after internal Phase 7.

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

## Phase 5 – iOS UI (Mobile Rollout Phase 1 – First Release)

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

**Deliverable:** Functional Flutter iOS application for Apple iPhone, built, run, and tested with Xcode.

## Phase 6 – Integration

Develop:

- Odoo API integration.
- Authentication integration.
- Booking synchronization.
- Cancellation synchronization.
- Rescheduling synchronization.
- Push notifications.
- Payment integration if enabled.

**Deliverable:** Fully connected Odoo and iOS application.

## Phase 7 – Final QA

Perform:

- Functional testing.
- Integration testing.
- Security testing.
- Performance testing.
- Concurrent booking testing.
- iPhone device and iOS Simulator testing in Xcode.
- Odoo installation and upgrade testing.

**Deliverable:** Production-ready MVP (iOS first release).

## Future – Android Application (Mobile Rollout Phase 2)

**Future scope only — not part of the current development scope or the iOS first release.**

Develop later, after the iOS initial release:

- Flutter Android application using the same platform-agnostic Odoo 20 backend and REST API.
- Android push notifications (e.g., Firebase Cloud Messaging).
- Android device testing.

**Deliverable:** Functional Flutter Android application. This future work must be achievable without changing Odoo business logic, data models, or API functionality. It is Mobile Rollout Phase 2 only and does not renumber internal development Phases 1–7.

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
- [ ] Customers can register/login in the iOS application.
- [ ] Customers can browse services.
- [ ] Customers can select staff.
- [ ] Customers can select dates and slots.
- [ ] Customers can create appointments.
- [ ] Appointments appear in Odoo.
- [ ] Appointment changes synchronize with the iOS application.
- [ ] Double booking is prevented.
- [ ] Cancellation works correctly.
- [ ] Rescheduling works correctly.
- [ ] Appointment reminders are sent.
- [ ] Customer data is protected.
- [ ] Business data is isolated.
- [ ] API authentication and permissions work.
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

- Android application (Phase 2, future — after the iOS first release).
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
2. Target iOS (Apple iPhone) for the Phase 1 first release; use Xcode to build, run, and test the iOS application. Android (Phase 2) is future scope and must not be implemented in the current scope.
3. Keep all UI, API integration, and business-rule enforcement platform-agnostic: the Odoo 20 backend and REST API must not depend on iOS-specific functionality, so Android can be added in Phase 2 without backend or API changes.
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

**Flutter iOS – Customer Booking Application (Apple iPhone, Phase 1 – First Release)**

Customers use the iOS application to:

- Discover services.
- Select staff.
- View availability.
- Book appointments.
- Make payments.
- Manage bookings.
- Receive reminders.

Both applications communicate with one Odoo backend through a secure, versioned API. The Android application is Phase 2 (future) and will reuse the same platform-agnostic backend and API without changes to Odoo business logic or API functionality.

**Core architectural principle:**

Odoo owns all business data and business rules. Flutter provides the customer experience. Neither application should maintain a separate competing booking system.

**End Result:** A reusable, multi-industry Appointment & Booking Management product built on Odoo 20, with a modern iOS application for the Phase 1 first release, an Android application planned for Phase 2 (future), and a scalable foundation for future SaaS commercialization.
