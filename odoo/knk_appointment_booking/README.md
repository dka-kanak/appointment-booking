# Appointment & Booking Management

`knk_appointment_booking` is an Odoo 20 Community addon for managing appointment businesses and their bookings. Its manifest depends on Odoo's `base`, `resource`, and `mail` modules; it has no Enterprise dependency.

## Implemented scope

- **Businesses:** business profile, company, timezone, managers and read-only users, working schedule, booking horizon, minimum notice, default buffer, and booking configuration.
- **Services and categories:** business-owned service categories and services, with duration, slot interval, buffers, price/currency, advance-payment configuration, assigned staff, and service-specific questions.
- **Staff and schedules:** business-owned staff, service assignments, resource links, and staff working schedules. Schedules use Odoo resource calendars.
- **Booking questions and answers:** typed questions, required/optional validation, answer validation, and answer snapshots linked to bookings.
- **Bookings:** booking records with business/service/staff/customer references, lifecycle and payment status fields, time and financial snapshots, buffer snapshots, and question answers. The lifecycle values are represented in the model; controlled transitions and payment processing are not implemented.
- **Availability:** an internal availability model that resolves staff or business calendars, applies attendance and applicable calendar leaves, checks blocking bookings and their stored buffer snapshots, and generates business-timezone slots.
- **Backend security and views:** Appointment User and Manager groups, business assignment and reader restrictions, company/business consistency checks, and backend views. Managers cannot delete protected business, service, category, staff, question, or booking records; applicable catalogue records are archived through their active flag. Historical booking references restrict deletion. System Administrator permissions are broader as configured by the addon security rules.

## Not implemented

There are no REST controllers or public API endpoints, customer OTP/authentication, booking creation or atomic reservation flow, concurrency locking, cancellation or rescheduling workflows, payment processing or webhooks, notification delivery or expiry cron, or mobile application in this addon yet. Advance-payment fields describe service configuration only; they do not process payments.

## Layout

- `models/` — business, service, category, staff, question, answer, booking, and availability models.
- `security/` — access control and business record rules.
- `data/` — booking sequence.
- `views/` — backend forms, lists, and menus.
- `tests/` — addon model and availability tests.
