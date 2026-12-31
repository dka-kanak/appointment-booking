# Part of Odoo. See LICENSE file for full copyright and licensing details.

import logging

from datetime import timedelta

from pytz import UnknownTimeZoneError, timezone as pytz_timezone, utc

from odoo import SUPERUSER_ID, api, fields, models, _

_logger = logging.getLogger(__name__)
from odoo.exceptions import AccessError, ValidationError


class MarkAsPaidNotAllowed(ValidationError):
    """Frozen internal error for an authorized but ineligible Mark as Paid."

    This is an internal Odoo action error (PRD §9.3, API §7.7); it does not
    define a public HTTP endpoint or status code.
    """

    code = 'MARK_AS_PAID_NOT_ALLOWED'


class AppointmentBooking(models.Model):
    """Appointment booking record (PRD §4.7, §11.4).

    The model stores booking relationships and historical snapshots and
    provides private atomic reservation/rescheduling entry points backed by
    the availability engine. Generic ORM operations cannot create or move
    blocking bookings or change lifecycle status. A private booking service
    orchestrates reservation, rescheduling and cancellation. Payment-provider
    integration, notifications and the REST API belong to later stages.

    Historical snapshots (approved decisions D5/D6/D7): the fields
    ``service_name``, ``staff_name``, ``customer_name``,
    ``customer_phone``, ``customer_email``, ``duration``,
    ``service_price``, ``currency_id`` and ``booking_timezone`` are
    copied explicitly at creation and are never related fields. Editing
    the service, staff, customer or business afterwards therefore
    cannot rewrite an existing booking.

    Write protection (Step 9B-B): after creation, non-administrators
    cannot change the historical snapshots, the financial snapshots or
    the booking/payment statuses through the ORM. No-op writes are
    accepted; real changes raise ``AccessError``. System Administrators
    likewise cannot change ``payment_status`` through generic ORM paths
    (PRD §9.3): only a future dedicated, controlled payment transition
    may modify it. Trusted server code can bypass other guards through
    the private ``_write_internal`` hook (leading underscore methods are
    not exposed over RPC). This stage does not implement status
    transitions or payment integration; those will call the private hook
    from dedicated server-side services.

    Deletion policy (Step 9B, extending Step 8B): Appointment Managers
    cannot unlink bookings; System Administrators retain unrestricted
    deletion. All historical references (business, service, staff,
    customer, question) use ``ondelete='restrict'`` so a booking that
    still exists protects the records it depends on.

    ``rescheduled_from_id`` from the PRD field list is deliberately not
    implemented (approved decision D1): rescheduling updates the same
    booking and the chatter on this record keeps the audit trail.
    """
    _name = 'appointment.booking'
    _description = 'Appointment Booking'
    _order = 'start_datetime desc, id desc'
    _inherit = ['mail.thread']
    # Step 9B: opt in to automatic company-consistency checks for the
    # business/service/staff references (all share the business company).
    _check_company_auto = True
    _ATOMIC_WRITE_TOKEN = object()
    _LIFECYCLE_WRITE_TOKEN = object()
    _MARK_AS_PAID_TOKEN = object()
    _ONLINE_PAYMENT_TOKEN = object()
    _PAYMENT_OPTION_VALUES = frozenset({'online', 'pay_at_business'})
    _PAYMENT_HOLD_DEFAULT_MINUTES = 10
    _PAYMENT_HOLD_MIN_MINUTES = 1
    _PAYMENT_HOLD_MAX_MINUTES = 10080

    _unique_booking_reference = models.UniqueIndex(
        '(name)',
        "The booking reference must be unique.",
    )
    # Idempotency support for the later API stage (behaviour deferred):
    # the same client key cannot create two bookings for one customer.
    _unique_customer_idempotency = models.UniqueIndex(
        '(customer_id, idempotency_key)',
        "The same idempotency key cannot be used twice for one customer.",
    )
    # Availability engine overlap query (STEP 9C-B): filter by staff and
    # interval. The composite index supports the (staff, period) search
    # without scanning every booking of the business.
    _booking_slot_idx = models.Index(
        "(staff_id, start_datetime, end_datetime)")
    _booking_slot_idx.message = (
        "Booking staff/period lookup index used by the availability engine.")

    # Fields ordinary users must not change after creation. Scheduling
    # invariants below additionally apply to administrators. Class-level so
    # tests and future server-side transitions share one definition.
    _PROTECTED_WRITE_FIELDS = frozenset({
        'service_name', 'staff_name', 'customer_name', 'customer_phone',
        'customer_email', 'duration', 'service_price', 'discount',
        'tax_amount', 'total_amount', 'currency_id', 'booking_timezone',
        'appointment_date', 'booking_status', 'payment_status',
        'payment_option', 'paid_confirmed_by_id', 'paid_confirmed_at',
        'buffer_before_snapshot', 'buffer_after_snapshot',
        'cancellation_reason',
        'previous_start_datetime', 'previous_end_datetime',
    })
    _SCHEDULING_WRITE_FIELDS = frozenset({
        'business_id', 'service_id', 'staff_id', 'appointment_date',
        'start_datetime', 'end_datetime', 'booking_timezone',
        'buffer_before_snapshot', 'buffer_after_snapshot',
    })
    _AVAILABILITY_WRITE_FIELDS = _SCHEDULING_WRITE_FIELDS | frozenset({
        'hold_expires_at',
    })
    _NON_BLOCKING_STATUSES = frozenset({
        'draft', 'cancelled', 'rejected', 'no_show',
    })
    _RESCHEDULABLE_STATUSES = frozenset({
        'confirmed', 'pending_confirmation', 'draft',
    })

    # --- Booking identity ---------------------------------------------
    name = fields.Char(
        string='Booking Number', required=True, copy=False, index=True,
        help="Automatically generated booking reference (e.g. APT00001).")
    booking_status = fields.Selection(
        [('draft', 'Draft'),
         ('pending_confirmation', 'Pending Confirmation'),
         ('pending_payment', 'Pending Payment'),
         ('confirmed', 'Confirmed'),
         ('checked_in', 'Checked In'),
         ('in_progress', 'In Progress'),
         ('completed', 'Completed'),
         ('cancelled', 'Cancelled'),
         ('no_show', 'No Show'),
         ('rejected', 'Rejected')],
        string='Booking Status', required=True, default='draft',
        readonly=True, tracking=True, index=True,
        help="Appointment lifecycle state (PRD §4.7). Controlled "
             "transitions are implemented by the later booking service; "
             "the field is not freely editable. ``pending_payment`` is "
             "reserved for online bookings awaiting Razorpay payment "
             "(PRD §9.6); cancellation/rescheduling policy for it remains "
             "deferred to Group E.")
    booking_source = fields.Selection(
        [('ios', 'iOS'),
         ('android', 'Android'),
         ('odoo', 'Odoo'),
         ('website', 'Website'),
         ('admin', 'Admin')],
        string='Booking Source', required=True, default='odoo',
        tracking=True,
        help="Where the booking was created (PRD §4.7).")

    # --- Relationships ------------------------------------------------
    business_id = fields.Many2one(
        'appointment.business', string='Business', required=True,
        ondelete='restrict', check_company=True, index=True)
    service_id = fields.Many2one(
        'appointment.service', string='Service', required=True,
        ondelete='restrict', check_company=True, index=True, tracking=True)
    staff_id = fields.Many2one(
        'appointment.staff', string='Staff', required=True,
        ondelete='restrict', check_company=True, index=True, tracking=True)
    customer_id = fields.Many2one(
        'res.partner', string='Customer', required=True,
        ondelete='restrict', index=True, tracking=True,
        help="Customer record, always a res.partner (PRD §4.7, §5.5).")
    company_id = fields.Many2one(
        'res.company', related='business_id.company_id', store=True,
        readonly=True, index=True)
    answer_ids = fields.One2many(
        'appointment.answer', 'booking_id', string='Question Answers',
        readonly=True)

    # --- Date and time ------------------------------------------------
    appointment_date = fields.Date(
        required=True, index=True, tracking=True,
        help="Appointment date in the booking (business-local) timezone.")
    start_datetime = fields.Datetime(
        required=True, index=True, tracking=True)
    end_datetime = fields.Datetime(required=True, tracking=True)
    # Reschedule lineage snapshots (Task 5 / GAP-07, approved Option 2A):
    # rescheduling updates the same booking record (decision D1), so there
    # is no separate previous booking to reference. ``rescheduled_from_id``
    # is therefore deliberately absent and the DTO returns it as null; the
    # immediately previous slot is recorded atomically by
    # ``_reschedule_atomic`` and exposed in the detail-only Booking DTO.
    previous_start_datetime = fields.Datetime(
        readonly=True, copy=False,
        help="Start of the immediately previous slot (UTC) recorded by the "
             "most recent successful reschedule, if any.")
    previous_end_datetime = fields.Datetime(
        readonly=True, copy=False,
        help="End of the immediately previous slot (UTC) recorded by the "
             "most recent successful reschedule, if any.")
    booking_timezone = fields.Char(
        required=True,
        default=lambda self: self.env.company.tz or 'UTC',
        help="Timezone snapshot used for the business-local date/time. "
             "Historical bookings keep the timezone used at creation.")
    duration = fields.Integer(
        help="Service duration snapshot in minutes (PRD §4.7).")

    # --- Historical snapshots (D5) ------------------------------------
    service_name = fields.Char(string='Service Name (Snapshot)')
    staff_name = fields.Char(string='Staff Name (Snapshot)')
    customer_name = fields.Char(string='Customer Name (Snapshot)')
    customer_phone = fields.Char(string='Customer Phone (Snapshot)')
    customer_email = fields.Char(string='Customer Email (Snapshot)')

    # Buffer snapshots (STEP 9C-B): the effective buffers used when the
    # booking was created. Availability uses these stored values rather
    # than the service's current configuration, so editing a service later
    # cannot retroactively change how historical bookings block new slots.
    # Existing rows are backfilled with 0 on upgrade (safe default).
    buffer_before_snapshot = fields.Integer(
        required=True, default=0, readonly=True, copy=False,
        help="Preparation buffer (minutes) active when the booking was created.")
    buffer_after_snapshot = fields.Integer(
        required=True, default=0, readonly=True, copy=False,
        help="Cleanup buffer (minutes) active when the booking was created.")

    # --- Financial fields (PRD §4.7, §9) ------------------------------
    service_price = fields.Monetary(
        currency_field='currency_id',
        help="Service price snapshot taken from Odoo at booking creation.")
    discount = fields.Monetary(
        currency_field='currency_id', default=0.0,
        help="Optional discount amount (no discount engine is implemented).")
    tax_amount = fields.Monetary(
        currency_field='currency_id', default=0.0,
        help="Optional tax amount (no tax engine is implemented).")
    total_amount = fields.Monetary(
        currency_field='currency_id', compute='_compute_total_amount',
        store=True, readonly=True)
    currency_id = fields.Many2one(
        'res.currency', string='Currency', required=True,
        default=lambda self: self.env.company.currency_id)
    payment_status = fields.Selection(
        [('unpaid', 'Unpaid'),
         ('pending', 'Pending'),
         ('paid', 'Paid'),
         ('failed', 'Failed'),
         ('partially_paid', 'Partially Paid'),
         ('refunded', 'Refunded')],
        string='Payment Status', required=True, default='unpaid',
        readonly=True, tracking=True, index=True,
        help="Payment lifecycle (PRD §9), intentionally separate from "
             "the booking lifecycle. Payment integration is deferred.")
    # Customer-facing payment option snapshot (PRD §9, Group B). Exactly two
    # active values: `online` and `pay_at_business`. Null for zero-payable
    # bookings and for legacy/historical records whose option is unknown.
    payment_option = fields.Selection(
        [('online', 'Online Payment (Razorpay)'),
         ('pay_at_business', 'Pay at Business')],
        string='Payment Option', default=None,
        help="Customer-facing payment option snapshot. Exactly `online` or "
             "`pay_at_business`; NULL for zero-payable bookings. Not a third "
             "option code.")
    # Mark as Paid audit fields (PRD §9.3, future dedicated transition).
    # Set server-side only by the controlled Mark as Paid transition.
    paid_confirmed_by_id = fields.Many2one(
        'res.users', string='Paid Confirmed By', readonly=True, copy=False,
        help="User who confirmed the booking as paid (Mark as Paid).")
    paid_confirmed_at = fields.Datetime(
        string='Paid Confirmed At', readonly=True, copy=False,
        help="When the booking was confirmed as paid (Mark as Paid).")

    # --- Notes and cancellation ---------------------------------------
    customer_notes = fields.Text(
        help="Customer instructions (PRD §4.7).")
    internal_notes = fields.Text(
        help="Staff/admin notes. Internal only; never exposed to customers.")
    cancellation_reason = fields.Char(
        string='Cancellation / Rejection Reason', readonly=True,
        help="Reason of a cancellation or rejection (PRD §4.7, §7.1).")
    can_manage_lifecycle = fields.Boolean(
        compute='_compute_ui_action_flags',
        help="UI visibility helper for Manager/Admin lifecycle actions. "
             "Server-side authorization remains authoritative.")
    can_operate_booking = fields.Boolean(
        compute='_compute_ui_action_flags',
        help="UI visibility helper for operational lifecycle actions "
             "(check-in, start, complete). Server-side authorization "
             "remains authoritative.")

    # --- Deferred-stage support fields --------------------------------
    reminder_state = fields.Char(
        readonly=True,
        help="Reminder delivery state, managed by the later notification "
             "stage. The PRD does not enumerate its values yet.")
    hold_expires_at = fields.Datetime(
        readonly=True, index=True,
        help="End of the pending-payment hold. The 10-minute hold "
             "policy and its expiry are enforced by the later booking "
             "stage (approved decision D2).")
    idempotency_key = fields.Char(
        readonly=True, index=True, copy=False,
        help="Legacy compatibility field retained for existing records. "
             "Booking-create idempotency is enforced by "
             "appointment.idempotency.request.")

    # --- Computed totals ----------------------------------------------
    @api.depends('service_price', 'discount', 'tax_amount')
    def _compute_total_amount(self):
        for booking in self:
            booking.total_amount = (
                (booking.service_price or 0.0)
                - (booking.discount or 0.0)
                + (booking.tax_amount or 0.0))

    # --- Helpers ------------------------------------------------------
    def _is_system_admin(self):
        """Whether the current user is a System Administrator."""
        if self.env.uid == SUPERUSER_ID:
            return True
        return self.env.user.has_group('base.group_system')

    @api.model
    def _get_payment_hold_minutes(self):
        """Return validated payment hold duration from Odoo Settings."""
        raw = self.env['ir.config_parameter'].sudo().get_str(
            'knk_appointment_booking.payment_hold_minutes')
        if raw in (False, None, ''):
            return self._PAYMENT_HOLD_DEFAULT_MINUTES
        try:
            minutes = int(str(raw).strip())
        except (TypeError, ValueError):
            minutes = None
        if minutes is None or not (
                self._PAYMENT_HOLD_MIN_MINUTES <= minutes
                <= self._PAYMENT_HOLD_MAX_MINUTES):
            _logger.warning(
                'Invalid payment_hold_minutes configuration %r; using '
                'default %s minutes.',
                raw, self._PAYMENT_HOLD_DEFAULT_MINUTES)
            return self._PAYMENT_HOLD_DEFAULT_MINUTES
        return minutes

    @api.model
    def _normalize_creation_payment_option(self, service, payment_option):
        """Validate the booking-create payment option snapshot.

        Positive-payable bookings require exactly ``online`` or
        ``pay_at_business``. Zero-payable bookings accept omitted/null only
        and persist NULL; no third option exists.
        """
        # Creation snapshots service.price into service_price while discount
        # and tax_amount default to 0, so service.price is the payable
        # amount used by the existing total_amount computation.
        payable = float(service.price or 0.0)
        if payable > 0.0:
            if not isinstance(payment_option, str) \
                    or payment_option not in self._PAYMENT_OPTION_VALUES:
                raise ValidationError(_(
                    "A valid payment option is required for a payable "
                    "booking."))
            return payment_option
        if payment_option is not None:
            raise ValidationError(_(
                "A payment option is not allowed for a zero-payable "
                "booking."))
        return None

    @api.model
    def _date_in_timezone(self, value, tz_name):
        """Convert a UTC datetime value to its date in ``tz_name``."""
        dt = fields.Datetime.to_datetime(value)
        if not dt:
            return False
        try:
            tz = pytz_timezone(tz_name or 'UTC')
        except UnknownTimeZoneError:
            tz = utc
        return utc.localize(dt).astimezone(tz).date()

    # --- Defaults / snapshots on creation -----------------------------
    @api.model_create_multi
    def create(self, vals_list):
        Business = self.env['appointment.business']
        Service = self.env['appointment.service']
        Staff = self.env['appointment.staff']
        Partner = self.env['res.partner']
        is_admin = self._is_system_admin()

        # Mark as Paid audit fields are server-owned: generic creation (by
        # any user, including administrators) never accepts them (PRD §9.3).
        for vals in vals_list:
            vals.pop('paid_confirmed_by_id', None)
            vals.pop('paid_confirmed_at', None)

        # Generic ORM creation may create non-blocking drafts or historical
        # terminal records, but it must never create a booking that occupies
        # staff time. Blocking bookings go through _reserve_atomic().
        if is_admin:
            for vals in vals_list:
                status = vals.get('booking_status', 'draft')
                if status not in self._NON_BLOCKING_STATUSES:
                    raise ValidationError(_(
                        "Blocking bookings must be created through the "
                        "atomic reservation flow."))
                # Generic creation cannot set a caller-selected payment
                # status (PRD §9.3). Payment status always starts as
                # 'unpaid' regardless of who creates the booking.
                vals.pop('payment_status', None)
                # Generic creation cannot inject a caller-selected payment
                # option either (PRD §9.3). payment_option is a
                # server-controlled booking snapshot; it starts as NULL
                # and is set only by the future dedicated payment creation
                # flow (Group E online payment) or the Mark as Paid
                # transition (Group C Pay at Business).
                vals.pop('payment_option', None)

        # Cross-business hardening: a non-administrator may only create
        # bookings for a business they can write (i.e. manage). The
        # ir.access domain is evaluated on the referenced business; a
        # plain create check would not evaluate it.
        if not is_admin:
            for vals in vals_list:
                if vals.get('business_id'):
                    Business.browse(vals['business_id']).check_access('write')

        for vals in vals_list:
            business = Business.browse(vals.get('business_id'))
            service = Service.browse(vals.get('service_id'))
            staff = Staff.browse(vals.get('staff_id'))
            customer = Partner.browse(vals.get('customer_id'))

            if is_admin:
                # Administrators keep full CRUD: explicit values are
                # preserved and only missing values are derived. The
                # currency consistency constraint still applies.
                if not vals.get('booking_timezone'):
                    vals['booking_timezone'] = (
                        business.timezone if business else False) or 'UTC'
                if not vals.get('currency_id'):
                    currency = business.currency_id if business else False
                    if not currency and service:
                        currency = service.currency_id
                    if currency:
                        vals['currency_id'] = currency.id
                if not vals.get('duration') and service:
                    vals['duration'] = service.duration
                if service and not vals.get('service_price'):
                    vals['service_price'] = service.price
                if service:
                    buffer_before, buffer_after = service._effective_buffers(
                        business)
                    vals.setdefault('buffer_before_snapshot', buffer_before)
                    vals.setdefault('buffer_after_snapshot', buffer_after)
                if not vals.get('appointment_date') \
                        and vals.get('start_datetime'):
                    vals['appointment_date'] = self._date_in_timezone(
                        vals['start_datetime'], vals.get('booking_timezone'))

                # Historical name/contact snapshots.
                if service and not vals.get('service_name'):
                    vals['service_name'] = service.name
                if staff and not vals.get('staff_name'):
                    vals['staff_name'] = staff.name
                if customer:
                    if not vals.get('customer_name'):
                        vals['customer_name'] = customer.name
                    if not vals.get('customer_phone'):
                        vals['customer_phone'] = customer.phone
                    if not vals.get('customer_email'):
                        vals['customer_email'] = customer.email
            else:
                # Server-truth creation (PRD §4.3, §5.8, §18): ordinary
                # users cannot forge snapshots or financial values. The
                # values are always derived from the selected records and
                # any incoming value for these fields is discarded. The
                # UI onchange helpers also send these fields, so silently
                # correcting them is safer than rejecting a normal create.
                if business:
                    vals['booking_timezone'] = business.timezone or 'UTC'
                    if business.currency_id:
                        vals['currency_id'] = business.currency_id.id
                if service:
                    vals['service_name'] = service.name
                    vals['duration'] = service.duration
                    vals['service_price'] = service.price
                    buffer_before, buffer_after = service._effective_buffers(
                        business)
                    vals['buffer_before_snapshot'] = buffer_before
                    vals['buffer_after_snapshot'] = buffer_after
                if staff:
                    vals['staff_name'] = staff.name
                if customer:
                    vals['customer_name'] = customer.name
                    vals['customer_phone'] = customer.phone
                    vals['customer_email'] = customer.email
                # Initial lifecycle states are server-controlled: ordinary
                # users always create draft/unpaid bookings with no payment
                # option. Later stages move them through the private
                # ``_write_internal`` hook or a dedicated payment transition.
                vals['booking_status'] = 'draft'
                vals['payment_status'] = 'unpaid'
                vals['payment_option'] = None
                if vals.get('start_datetime'):
                    vals['appointment_date'] = self._date_in_timezone(
                        vals['start_datetime'],
                        vals.get('booking_timezone'))

            if not vals.get('name'):
                vals['name'] = (
                    self.env['ir.sequence'].next_by_code('appointment.booking')
                    or _('New'))
        return super().create(vals_list)

    # --- Write protection (Step 9B-B) ---------------------------------
    @api.model
    def _protected_value_equal(self, field, current, new):
        """Whether a protected field is being written with its current value.

        Used to accept harmless no-op writes while rejecting real changes.
        """
        if field.type == 'many2one':
            new_id = new.id if hasattr(new, 'id') else new
            return (current.id if current else False) == (new_id or False)
        if field.type in ('integer', 'float', 'monetary'):
            try:
                return float(current or 0.0) == float(new or 0.0)
            except (TypeError, ValueError):
                return current == new
        if field.type == 'date':
            try:
                new_date = fields.Date.to_date(new) if new else False
            except (TypeError, ValueError):
                return False
            return (current or False) == new_date
        return (current or False) == (new or False)

    @api.model
    def _protected_write_changes(self, vals, field_names=None):
        """Labels of protected fields whose value would actually change."""
        changed = []
        for fname in (field_names or self._PROTECTED_WRITE_FIELDS):
            if fname not in vals:
                continue
            field = self._fields[fname]
            if not all(self._protected_value_equal(field, record[fname],
                                                   vals[fname])
                       for record in self):
                changed.append(field.string or fname)
        return changed

    def write(self, vals):
        is_admin = self._is_system_admin()
        if 'booking_status' in vals:
            changed_status = self._protected_write_changes(
                vals, {'booking_status'})
            if changed_status:
                raise AccessError(_(
                    "Booking lifecycle changes must use a validated "
                    "internal lifecycle operation."))
        self._check_booking_write_invariants(vals)
        availability_changes = self._protected_write_changes(
            vals, self._AVAILABILITY_WRITE_FIELDS)
        if availability_changes:
            raise AccessError(_(
                "Availability-affecting fields can only be changed through "
                "validated atomic booking flows: %(fields)s.",
                fields=", ".join(availability_changes)))
        # The payment option snapshot, payment status and the Mark as Paid
        # audit fields are protected even for System Administrators
        # (PRD §9.3). Only a dedicated, controlled payment operation may
        # change them.
        payment_status_change = self._protected_write_changes(
            vals, {'payment_option', 'payment_status',
                   'paid_confirmed_by_id', 'paid_confirmed_at'})
        if payment_status_change:
            raise AccessError(_(
                "Payment fields must use a dedicated controlled payment "
                "transition."))
        if not is_admin:
            changed = self._protected_write_changes(vals)
            if changed:
                raise AccessError(_(
                    "The following booking fields are historical or "
                    "controlled and cannot be changed directly: %(fields)s.",
                    fields=", ".join(changed)))
        # Cross-business hardening: non-admins cannot move a booking to
        # a business they do not manage (the ACL write domain is checked
        # on the current record, not on the new value).
        if not is_admin and vals.get('business_id'):
            self.env['appointment.business'].browse(
                vals['business_id']).check_access('write')
        return super().write(vals)

    def _write_internal(self, vals):
        """Apply internal non-scheduling changes without bypassing invariants.

        Status changes that would newly block a slot and all scheduling-field
        changes still require the atomic reservation/reschedule methods.
        """
        self._check_booking_write_invariants(vals)
        if 'booking_status' in vals and self._protected_write_changes(
                vals, {'booking_status'}):
            raise AccessError(_(
                "Booking lifecycle changes must use a validated "
                "internal lifecycle operation."))
        availability_changes = self._protected_write_changes(
            vals, self._AVAILABILITY_WRITE_FIELDS)
        if availability_changes:
            raise AccessError(_(
                "Availability-affecting fields can only be changed through "
                "validated atomic booking flows: %(fields)s.",
                fields=", ".join(availability_changes)))
        # Payment status and the Mark as Paid audit fields are protected
        # even for System Administrators (PRD §9.3). Only a future
        # dedicated, controlled payment transition may change them.
        payment_status_change = self._protected_write_changes(
            vals, {'payment_status', 'paid_confirmed_by_id',
                   'paid_confirmed_at'})
        if payment_status_change:
            raise AccessError(_(
                "Payment status and Mark as Paid audit fields must use a "
                "dedicated controlled payment transition."))
        return super().write(vals)

    def _check_booking_write_invariants(self, vals):
        """Reject status changes that would occupy an unreserved slot."""
        if 'booking_status' not in vals \
                and 'hold_expires_at' not in vals:
            return
        Availability = self.env['appointment.availability']
        now_naive = fields.Datetime.to_datetime(fields.Datetime.now())
        for record in self:
            new_status = vals.get('booking_status', record.booking_status)
            new_hold = vals.get('hold_expires_at', record.hold_expires_at)
            new_hold = fields.Datetime.to_datetime(new_hold) if new_hold else False
            was_blocking = Availability._status_blocks(
                record.booking_status, record.hold_expires_at, now_naive)
            will_block = Availability._status_blocks(
                new_status, new_hold, now_naive)
            if will_block and not was_blocking:
                raise AccessError(_(
                    "A booking can only enter a blocking state through an "
                    "atomic reservation or validated lifecycle service."))

    def _write_atomic(self, vals, *, token=None):
        """Write fields after an atomic reservation/reschedule validated them.

        This private hook is used only after the staff locks and authoritative
        availability check. It intentionally delegates to the next ORM layer
        so mail.thread tracking and standard ORM constraints remain active.
        """
        if token is not self._ATOMIC_WRITE_TOKEN:
            raise AccessError(_(
                "Atomic booking writes are only available to the validated "
                "reservation and rescheduling flows."))
        # Payment status and Mark as Paid audit fields are never writable
        # through the atomic reservation/reschedule path, even with its
        # token (PRD §9.3). Only the dedicated controlled transition may
        # change them.
        if set(vals) & {'payment_status', 'paid_confirmed_by_id',
                        'paid_confirmed_at', 'payment_option'}:
            raise AccessError(_(
                "Payment fields must use a dedicated controlled payment "
                "transition."))
        if 'hold_expires_at' in vals \
                and vals.get('booking_status') != 'pending_payment':
            raise AccessError(_(
                "A hold expiry can only be set when creating a pending "
                "payment booking."))
        if 'booking_status' in vals:
            new_status = vals['booking_status']
            if self.booking_status != 'draft' or new_status not in {
                    'confirmed', 'pending_confirmation', 'pending_payment'}:
                raise AccessError(_(
                    "The atomic reservation path can only confirm a new "
                    "draft booking."))
            if new_status == 'pending_payment':
                if self.payment_option != 'online':
                    raise AccessError(_(
                        "A pending payment booking requires the online "
                        "payment option."))
                hold = vals.get('hold_expires_at')
                try:
                    hold_value = (
                        fields.Datetime.to_datetime(hold) if hold else None)
                except (TypeError, ValueError):
                    hold_value = None
                if not hold_value:
                    raise AccessError(_(
                        "A pending payment booking requires a valid hold "
                        "expiry."))
            elif 'hold_expires_at' in vals:
                raise AccessError(_(
                    "Only a pending payment booking can carry a hold expiry."))
        return super().write(vals)

    def _write_lifecycle(self, vals, *, token=None):
        """Write a status transition after lifecycle policy validation.

        Task 1 design note (T1.1/T1.2): this hook permits only the
        enumerated (from_status, to_status) pairs of
        ``appointment.booking.service._TRANSITION_POLICY`` (confirm,
        reject) plus the pre-existing cancel pairs — never an open
        status field. Invariants that must survive that extension:
        payment fields are always rejected; only
        ``booking_status``/``cancellation_reason``/``hold_expires_at`` may
        be written; a reason is mandatory for cancel/reject; a hold expiry
        may only be cleared on cancel; and a draft may never be promoted
        to a blocking status here (atomic reservation owns that path).
        """
        if token is not self._LIFECYCLE_WRITE_TOKEN:
            raise AccessError(_(
                "Lifecycle writes are only available to validated internal "
                "booking operations."))
        # Payment fields are outside the lifecycle allow-list below and are
        # explicitly rejected here as well (defence in depth, PRD §9.3).
        if set(vals) & {'payment_status', 'paid_confirmed_by_id',
                        'paid_confirmed_at', 'payment_option'}:
            raise AccessError(_(
                "Payment fields must use a dedicated controlled payment "
                "transition."))
        allowed = {'booking_status', 'cancellation_reason', 'hold_expires_at'}
        if set(vals) - allowed:
            raise AccessError(_(
                "A lifecycle operation cannot change unrelated booking fields."))
        # T1.2: enumerated (from_status, to_status) pairs only — never an
        # open status field. Mirrors booking_service._TRANSITION_POLICY
        # (confirm/reject) and _CANCEL_POLICY (cancel). Draft promotion to
        # a blocking status is deliberately absent here.
        transitions = {
            ('pending_confirmation', 'confirmed'): 'confirm',
            ('pending_confirmation', 'rejected'): 'reject',
            # T1.3 status-only chain (no reason/hold/payment keys ever):
            ('confirmed', 'checked_in'): 'status_only',
            ('checked_in', 'in_progress'): 'status_only',
            ('in_progress', 'completed'): 'status_only',
            ('confirmed', 'no_show'): 'status_only',
            ('draft', 'cancelled'): 'cancel',
            ('pending_confirmation', 'cancelled'): 'cancel',
            ('confirmed', 'cancelled'): 'cancel',
            ('pending_payment', 'cancelled'): 'cancel',
        }
        transition = transitions.get(
            (self.booking_status, vals.get('booking_status')))
        if transition is None:
            raise AccessError(_(
                "The lifecycle operation does not allow this status transition."))
        if transition in ('confirm', 'status_only'):
            if set(vals) != {'booking_status'}:
                raise AccessError(_(
                    "This transition may only change booking_status."))
        elif transition == 'reject':
            if set(vals) - {'booking_status', 'cancellation_reason'}:
                raise AccessError(_(
                    "The reject transition may only change booking_status "
                    "and cancellation_reason."))
            if not isinstance(vals.get('cancellation_reason'), str) \
                    or not vals['cancellation_reason'].strip():
                raise ValidationError(_("A rejection reason is required."))
        else:  # cancel
            if not isinstance(vals.get('cancellation_reason'), str) \
                    or not vals['cancellation_reason'].strip():
                raise ValidationError(_("A cancellation reason is required."))
            if vals.get('hold_expires_at'):
                raise AccessError(_(
                    "A lifecycle operation may only clear a pending hold."))
        return super().write(vals)

    def _write_mark_as_paid(self, vals, *, token=None):
        """Write the Mark as Paid transition and its audit fields.

        Only the dedicated ``_mark_as_paid`` transition may call this hook
        with the private class-level token. The caller cannot supply audit
        values through generic ORM writes (PRD §9.3).
        """
        if token is not self._MARK_AS_PAID_TOKEN:
            raise AccessError(_(
                "Mark as Paid writes are only available to the controlled "
                "payment transition."))
        allowed = {'payment_status', 'paid_confirmed_by_id',
                   'paid_confirmed_at'}
        if set(vals) != allowed or vals.get('payment_status') != 'paid':
            raise AccessError(_(
                "The Mark as Paid transition may only mark the booking as "
                "paid and record its audit fields."))
        for record in self:
            if record.booking_status != 'completed' \
                    or record.payment_option != 'pay_at_business' \
                    or record.payment_status != 'unpaid':
                raise MarkAsPaidNotAllowed(_(
                    "MARK_AS_PAID_NOT_ALLOWED: This booking cannot be "
                    "marked as paid."))
            if record.paid_confirmed_by_id or record.paid_confirmed_at:
                raise AccessError(_(
                    "The Mark as Paid audit fields are already recorded and "
                    "cannot be overwritten."))
        return super().write(vals)

    def _write_online_payment_truth(self, vals, *, token=None):
        """Write verified online-payment truth (M3 lifecycle, PRD §9.1/§9.6).

        Only ``_apply_verified_online_outcome`` may call this hook with the
        private token. Allowed writes are exactly: paid-only (late/cancelled
        reconciliation), paid+confirmation status, or failed-only. Native
        payment state alone never reaches here; the payment integration must
        have completed signature + provider verification under lock first.
        """
        if token is not self._ONLINE_PAYMENT_TOKEN:
            raise AccessError(_(
                "Online payment writes are only available to the verified "
                "payment transition."))
        keys = set(vals)
        allowed_combos = (
            {'payment_status'},
            {'payment_status', 'booking_status'},
        )
        if keys not in allowed_combos \
                or vals.get('payment_status') not in {'paid', 'failed'}:
            raise AccessError(_(
                "The online payment transition may only record verified "
                "paid/failed truth (and, on timely success, confirmation)."))
        if 'booking_status' in vals and (
                vals['payment_status'] != 'paid'
                or vals['booking_status'] not in {'confirmed', 'pending_confirmation'}):
            raise AccessError(_(
                "Only a timely verified success may confirm a booking."))
        for record in self:
            if record.payment_option != 'online':
                raise AccessError(_(
                    "Online payment truth requires the online payment option."))
        return super().write(vals)

    def _apply_verified_online_outcome(self, outcome):
        """Apply a *verified* provider outcome to this booking (M3).

        ``outcome`` is one of ``paid_confirm`` (timely success on an active
        hold: marks paid and confirms per business confirmation mode),
        ``paid_reconcile`` (late/cancelled success: marks paid only, booking
        status preserved for manual reconciliation), or ``failed``
        (authoritative provider failure: marks failed only). The booking
        row is locked and eligibility rechecked under the lock; repeats of
        an already-recorded outcome are no-ops. Caller must have completed
        signature/provider/business binding verification before calling.
        """
        self.ensure_one()
        if outcome not in {'paid_confirm', 'paid_reconcile', 'failed'}:
            raise AccessError(_("Unknown online payment outcome."))
        self._lock_booking_row()
        if not self.exists():
            raise AccessError(_("Booking is unavailable."))
        if outcome == 'paid_confirm':
            now = fields.Datetime.to_datetime(fields.Datetime.now())
            hold = fields.Datetime.to_datetime(self.hold_expires_at) \
                if self.hold_expires_at else None
            if self.booking_status != 'pending_payment' or not hold or hold <= now:
                raise AccessError(_(
                    "Timely confirmation requires an active pending-payment "
                    "hold; use the reconciliation outcome instead."))
            if self.payment_status == 'paid':
                return True
            if self.payment_status not in {'unpaid', 'pending'}:
                raise AccessError(_("Booking payment state cannot be confirmed."))
            mode = self.sudo().business_id.confirmation_mode
            new_status = 'confirmed' if mode == 'auto' else 'pending_confirmation'
            self._write_online_payment_truth({
                'payment_status': 'paid', 'booking_status': new_status,
            }, token=self._ONLINE_PAYMENT_TOKEN)
        elif outcome == 'paid_reconcile':
            if self.payment_status == 'paid':
                return True
            if self.payment_status not in {'unpaid', 'pending', 'failed'}:
                raise AccessError(_("Booking payment state cannot be reconciled."))
            self._write_online_payment_truth(
                {'payment_status': 'paid'}, token=self._ONLINE_PAYMENT_TOKEN)
        else:  # failed
            if self.payment_status == 'failed':
                return True
            if self.payment_status == 'paid':
                raise AccessError(_("A paid booking cannot be marked failed."))
            self._write_online_payment_truth(
                {'payment_status': 'failed'}, token=self._ONLINE_PAYMENT_TOKEN)
        # Internal audit note only: post as sudo so a customer-session
        # caller without mail-post rights cannot fail the (already
        # verified) payment transition. Record/company context unchanged;
        # message contains no payment data beyond the fixed outcome text.
        privileged = self.sudo()
        privileged.message_post(
            body=_("Online payment outcome recorded after server verification."),
            subtype_xmlid='mail.mt_note')
        # Task 3 (T3.1/T3.3): create payment/auto-confirm notifications in
        # the same transaction (mock-scope only; no live provider calls).
        notifier = self.env['appointment.notification.delivery.service']
        notify_now = fields.Datetime.to_datetime(fields.Datetime.now())
        if outcome in ('paid_confirm', 'paid_reconcile'):
            notifier.notify_payment_successful(privileged, now=notify_now)
            if outcome == 'paid_confirm' \
                    and privileged.booking_status == 'confirmed':
                notifier.notify_booking_confirmed(privileged, now=notify_now)
        elif outcome == 'failed':
            notifier.notify_payment_failed(privileged, now=notify_now)
        return True

    # --- Mark as Paid (controlled payment transition, PRD §9.3) --------
    def _is_authorized_to_mark_as_paid(self, user=None):
        """Whether ``user`` may act on this booking's business.

        Allowed: System Administrators and assigned Business Managers of the
        booking's business. Staff and readers are never authorized.
        """
        self.ensure_one()
        user = user or self.env.user
        if self.env.uid == SUPERUSER_ID or user.id == SUPERUSER_ID:
            return True
        if user.has_group('base.group_system'):
            return True
        if user.share:
            return False
        manager_group = self.env.ref(
            'knk_appointment_booking.group_appointment_manager',
            raise_if_not_found=False)
        if not manager_group or manager_group not in user.all_group_ids:
            return False
        business = self.sudo().business_id
        return bool(business and user in business.manager_user_ids)

    def _lock_booking_row(self):
        """Serialize on the booking row inside the caller's transaction."""
        self.ensure_one()
        self.env.cr.execute(
            'SELECT id FROM appointment_booking WHERE id = %s FOR UPDATE',
            [self.id])
        self.invalidate_recordset()

    def _mark_as_paid(self):
        """Controlled Mark as Paid transition for Pay at Business.

        Authorization is derived from the authenticated environment. The
        booking row is locked before eligibility is evaluated and before the
        payment state is changed. A repeat on an already paid completed
        Pay at Business booking returns the current paid state without a
        write or a second audit event. No argument is accepted, so callers
        cannot supply statuses, audit users or timestamps.
        """
        self.ensure_one()
        actor = self.env.user
        if not self._is_authorized_to_mark_as_paid(actor):
            raise AccessError(_(
                "You are not authorized to confirm payment for this "
                "booking."))
        self._lock_booking_row()
        if not self.exists():
            raise AccessError(_(
                "You are not authorized to confirm payment for this "
                "booking."))
        # Re-check authorization and eligibility under the row lock.
        if not self._is_authorized_to_mark_as_paid(actor):
            raise AccessError(_(
                "You are not authorized to confirm payment for this "
                "booking."))
        if self.booking_status != 'completed' \
                or self.payment_option != 'pay_at_business':
            raise MarkAsPaidNotAllowed(_(
                "MARK_AS_PAID_NOT_ALLOWED: This booking cannot be marked "
                "as paid."))
        if self.payment_status == 'paid':
            # Authorized repeat of a recorded confirmation: current paid state
            # is returned without another write or audit event.
            return True
        if self.payment_status != 'unpaid':
            raise MarkAsPaidNotAllowed(_(
                "MARK_AS_PAID_NOT_ALLOWED: This booking cannot be marked "
                "as paid."))
        if self.paid_confirmed_by_id or self.paid_confirmed_at:
            raise MarkAsPaidNotAllowed(_(
                "MARK_AS_PAID_NOT_ALLOWED: This booking cannot be marked "
                "as paid."))
        self._write_mark_as_paid({
            'payment_status': 'paid',
            'paid_confirmed_by_id': actor.id,
            'paid_confirmed_at': fields.Datetime.now(),
        }, token=self._MARK_AS_PAID_TOKEN)
        self.message_post(
            body=_("Payment confirmed as received (Mark as Paid)."),
            subtype_xmlid='mail.mt_note',
        )
        # Task 3 (T3.3): Pay-at-Business payment confirmation event in the
        # same transaction (repeat already returned True above).
        self.env['appointment.notification.delivery.service'].notify_payment_successful(
            self,
            now=fields.Datetime.to_datetime(fields.Datetime.now()))
        return True

    def action_mark_as_paid(self):
        """Odoo backend button entry point for the Mark as Paid action.

        Thin wrapper over the controlled ``_mark_as_paid`` transition. All
        authorization and eligibility checks happen server-side there.
        """
        self.ensure_one()
        self._mark_as_paid()
        return True

    # --- UI lifecycle button entry points (Task 2, T2.1–T2.3) ---------
    def _compute_ui_action_flags(self):
        BookingService = self.env['appointment.booking.service']
        for booking in self:
            if not booking.id or not isinstance(booking.id, int):
                booking.can_manage_lifecycle = False
                booking.can_operate_booking = False
                continue
            actor = BookingService._resolve_lifecycle_actor(booking)
            booking.can_manage_lifecycle = (
                actor == BookingService._ACTOR_MANAGER_ADMIN)
            booking.can_operate_booking = actor in (
                BookingService._ACTOR_MANAGER_ADMIN,
                BookingService._ACTOR_STAFF_OWN)

    def _run_lifecycle_service_action(self, method_name):
        """Invoke a private Task 1 lifecycle service method and map errors."""
        self.ensure_one()
        BookingService = self.env['appointment.booking.service']
        service_method = getattr(BookingService, method_name)
        from ..services.booking_service import BookingServiceError
        try:
            service_method(self)
        except BookingServiceError as exc:
            if exc.code in ('BOOKING_ACCESS_DENIED', 'BOOKING_NOT_FOUND'):
                raise AccessError(exc.message) from exc
            raise ValidationError(exc.message) from exc
        return True

    def action_confirm_booking(self):
        """Confirm a pending_confirmation booking (Manager/Admin only)."""
        return self._run_lifecycle_service_action('_confirm_booking')

    def action_check_in_booking(self):
        """Check in a confirmed booking (Manager/Admin or assigned Staff)."""
        return self._run_lifecycle_service_action('_check_in_booking')

    def action_start_booking(self):
        """Start service on a checked_in booking (Manager/Admin/Staff)."""
        return self._run_lifecycle_service_action('_start_booking')

    def action_complete_booking(self):
        """Complete an in_progress booking; payment_status untouched."""
        return self._run_lifecycle_service_action('_complete_booking')

    def action_mark_no_show_booking(self):
        """Mark a confirmed booking as no-show (Manager/Admin only)."""
        return self._run_lifecycle_service_action('_mark_no_show_booking')

    def _open_reason_wizard(self, action_type, title):
        """Open the mandatory reason dialog for reject or cancel."""
        self.ensure_one()
        self.env['appointment.reason.wizard']._check_wizard_allowed(
            self, action_type)
        view = self.env.ref(
            'knk_appointment_booking.appointment_reason_wizard_form')
        return {
            'type': 'ir.actions.act_window',
            'name': title,
            'res_model': 'appointment.reason.wizard',
            'view_mode': 'form',
            'view_id': view.id,
            'views': [(view.id, 'form')],
            'target': 'new',
            'context': {
                'default_booking_id': self.id,
                'default_action_type': action_type,
            },
        }

    def action_open_reject_wizard(self):
        """Open rejection reason wizard (Manager/Admin only)."""
        return self._open_reason_wizard('reject', _('Reject Appointment'))

    def action_open_cancel_wizard(self):
        """Open cancellation reason wizard (Manager/Admin only)."""
        return self._open_reason_wizard('cancel', _('Cancel Appointment'))

    def action_open_reschedule_wizard(self):
        """Open atomic reschedule wizard (Manager/Admin only)."""
        self.ensure_one()
        self.env['appointment.reschedule.wizard']._check_wizard_allowed(self)
        view = self.env.ref(
            'knk_appointment_booking.appointment_reschedule_wizard_form')
        return {
            'type': 'ir.actions.act_window',
            'name': _('Reschedule Appointment'),
            'res_model': 'appointment.reschedule.wizard',
            'view_mode': 'form',
            'view_id': view.id,
            'views': [(view.id, 'form')],
            'target': 'new',
            'context': {
                'default_booking_id': self.id,
                'default_new_date': (
                    fields.Date.to_string(self.appointment_date)
                    if self.appointment_date else False),
                'default_staff_id': self.staff_id.id if self.staff_id else False,
            },
        }

    @api.model
    def _reserve_atomic(self, business, service, customer, local_date,
                        start_time, staff=None, booking_source='website',
                        customer_notes=False, now=None, payment_option=None):
        """Atomically reserve an available slot and create its booking.

        This private server-side entry point is intended for trusted booking
        services. Generic create/write cannot create or move blocking
        bookings. For Any Staff, all eligible staff rows are locked before availability and
        least-loaded selection are recalculated. The lock and booking write
        belong to the caller's Odoo transaction; this method never commits.
        """
        Availability = self.env['appointment.availability']
        business = Availability._coerce_business(business)
        service = Availability._coerce_service(service)
        staff = Availability._coerce_staff(staff)
        if isinstance(customer, int):
            customer = self.env['res.partner'].browse(customer)
        if not business or not business.exists() \
                or not service or not service.exists() \
                or not customer or not customer.exists():
            raise ValidationError(_(
                "Business, service and customer are required."))

        business.check_access('read')
        service.check_access('read')
        if not self._is_system_admin():
            business.check_access('write')
        reason = Availability._check_configuration(business, service)
        if reason:
            raise ValidationError(_(
                "The business or service is not available for booking."))
        payment_option = self._normalize_creation_payment_option(
            service, payment_option)
        if payment_option:
            if payment_option not in \
                    business._get_available_payment_option_codes(
                        service=service):
                raise ValidationError(_(
                    "The selected payment option is not available."))

        candidates = Availability._resolve_candidates(business, service, staff)
        if not candidates:
            raise ValidationError(_("No eligible staff member is available."))
        Availability._lock_staff_rows(candidates.ids)

        result = Availability.validate_slot(
            business, service, local_date, start_time, staff=staff, now=now)
        if not result.get('available'):
            # Safe diagnostic: machine reason + business/service ids only
            # (no customer, token or contact details).
            _logger.warning(
                'Slot validation rejected: reason=%s business_id=%s '
                'service_id=%s local_date=%s start_time=%s',
                result.get('reason'), business.id, service.id,
                local_date, start_time)
            raise ValidationError(_(
                "The requested appointment slot is no longer available."))

        selected_staff = result['staff']
        slot = result['slot']
        buffer_before, buffer_after = service._effective_buffers(business)
        status = 'confirmed' if business.confirmation_mode == 'auto' \
            else 'pending_confirmation'
        with self.env.cr.savepoint():
            booking = self.create({
                'business_id': business.id,
                'service_id': service.id,
                'staff_id': selected_staff.id,
                'customer_id': customer.id,
                'booking_source': booking_source,
                'customer_notes': customer_notes or False,
                # Generic create is intentionally limited to non-blocking states.
                'booking_status': 'draft',
                'payment_status': 'unpaid',
                'booking_timezone': result['timezone'],
                'appointment_date': fields.Date.to_date(local_date),
                'start_datetime': fields.Datetime.to_string(
                    slot['start'].replace(tzinfo=None)),
                'end_datetime': fields.Datetime.to_string(
                    slot['end'].replace(tzinfo=None)),
                'buffer_before_snapshot': buffer_before,
                'buffer_after_snapshot': buffer_after,
            })
            if payment_option:
                booking._write_internal({'payment_option': payment_option})
            # The staff lock and slot validation above authorize this transition.
            if payment_option == 'online':
                hold_base = (
                    Availability._as_utc(now).replace(tzinfo=None)
                    if now else fields.Datetime.to_datetime(
                        fields.Datetime.now()))
                hold_expires_at = hold_base + timedelta(
                    minutes=self._get_payment_hold_minutes())
                booking._write_atomic({
                    'booking_status': 'pending_payment',
                    'hold_expires_at': fields.Datetime.to_string(hold_expires_at),
                }, token=self._ATOMIC_WRITE_TOKEN)
            else:
                booking._write_atomic(
                    {'booking_status': status}, token=self._ATOMIC_WRITE_TOKEN)
        return booking

    def _reschedule_atomic(self, local_date, start_time, staff=None, now=None):
        """Atomically move one booking to a freshly validated slot.

        The current staff and every eligible target staff member are locked
        together in ascending ID order. The current booking is excluded from
        the post-lock availability check and changed in this transaction.
        """
        self.ensure_one()
        self.check_access('write')
        if self.booking_status not in self._RESCHEDULABLE_STATUSES:
            raise ValidationError(_(
                "This booking status does not allow rescheduling."))
        Availability = self.env['appointment.availability']
        business = self.business_id
        service = self.service_id
        staff = Availability._coerce_staff(staff)
        candidates = Availability._resolve_candidates(business, service, staff)
        if not candidates:
            raise ValidationError(_("No eligible staff member is available."))
        Availability._lock_staff_rows(candidates.ids + [self.staff_id.id])

        result = Availability.validate_slot(
            business, service, local_date, start_time, staff=staff,
            exclude_booking=self, now=now)
        if not result.get('available'):
            # Safe diagnostic: machine reason + business/service ids only
            # (no customer, token or contact details).
            _logger.warning(
                'Slot validation rejected: reason=%s business_id=%s '
                'service_id=%s local_date=%s start_time=%s',
                result.get('reason'), business.id, service.id,
                local_date, start_time)
            raise ValidationError(_(
                "The requested appointment slot is no longer available."))
        selected_staff = result['staff']
        slot = result['slot']
        buffer_before, buffer_after = service._effective_buffers(business)
        old_start = self.start_datetime
        old_end = self.end_datetime
        self._write_atomic({
            'staff_id': selected_staff.id,
            'staff_name': selected_staff.name,
            'appointment_date': fields.Date.to_date(local_date),
            'start_datetime': fields.Datetime.to_string(
                slot['start'].replace(tzinfo=None)),
            'end_datetime': fields.Datetime.to_string(
                slot['end'].replace(tzinfo=None)),
            'buffer_before_snapshot': buffer_before,
            'buffer_after_snapshot': buffer_after,
            # Approved Option 2A lineage snapshot: the immediately previous
            # slot, recorded atomically with the move.
            'previous_start_datetime': fields.Datetime.to_string(old_start),
            'previous_end_datetime': fields.Datetime.to_string(old_end),
        }, token=self._ATOMIC_WRITE_TOKEN)
        self.message_post(
            body=_(
                "Appointment rescheduled from %(old_start)s–%(old_end)s "
                "to %(new_start)s–%(new_end)s.",
                old_start=fields.Datetime.to_string(old_start),
                old_end=fields.Datetime.to_string(old_end),
                new_start=fields.Datetime.to_string(self.start_datetime),
                new_end=fields.Datetime.to_string(self.end_datetime),
            ),
            subtype_xmlid='mail.mt_note',
        )
        return self

    # --- Validity -----------------------------------------------------
    @api.constrains('business_id', 'service_id')
    def _check_service_business(self):
        for booking in self:
            if booking.service_id \
                    and booking.service_id.business_id != booking.business_id:
                raise ValidationError(_(
                    "The service must belong to the same business as the "
                    "booking."))

    @api.constrains('business_id', 'staff_id')
    def _check_staff_business(self):
        for booking in self:
            if booking.staff_id \
                    and booking.staff_id.business_id != booking.business_id:
                raise ValidationError(_(
                    "The staff member must belong to the same business as "
                    "the booking."))

    @api.constrains('service_id', 'staff_id')
    def _check_staff_assigned_to_service(self):
        for booking in self:
            if booking.staff_id and booking.service_id \
                    and booking.staff_id not in booking.service_id.staff_ids:
                raise ValidationError(_(
                    "The staff member is not assigned to the selected "
                    "service."))

    @api.constrains('start_datetime', 'end_datetime')
    def _check_datetime_order(self):
        for booking in self:
            if booking.start_datetime and booking.end_datetime \
                    and booking.end_datetime <= booking.start_datetime:
                raise ValidationError(_(
                    "The end date/time must be after the start date/time."))

    @api.constrains('appointment_date', 'start_datetime', 'booking_timezone')
    def _check_appointment_date(self):
        for booking in self:
            if not booking.start_datetime or not booking.appointment_date:
                continue
            try:
                pytz_timezone(booking.booking_timezone or 'UTC')
            except UnknownTimeZoneError:
                raise ValidationError(_(
                    "The booking timezone '%(tz)s' is not valid.",
                    tz=booking.booking_timezone)) from None
            expected = self._date_in_timezone(
                booking.start_datetime, booking.booking_timezone)
            if expected != booking.appointment_date:
                raise ValidationError(_(
                    "The appointment date must match the start date/time "
                    "in the booking timezone."))

    @api.constrains('duration')
    def _check_duration(self):
        for booking in self:
            if booking.duration is not None and booking.duration <= 0:
                raise ValidationError(_(
                    "The booking duration must be positive."))

    @api.constrains('buffer_before_snapshot', 'buffer_after_snapshot')
    def _check_buffer_snapshots(self):
        for booking in self:
            if (booking.buffer_before_snapshot or 0) < 0 \
                    or (booking.buffer_after_snapshot or 0) < 0:
                raise ValidationError(_(
                    "Booking buffers cannot be negative."))

    @api.constrains('business_id', 'service_id', 'currency_id')
    def _check_currency_consistency(self):
        for booking in self:
            if not booking.currency_id or not booking.business_id:
                continue
            if booking.currency_id != booking.business_id.currency_id:
                raise ValidationError(_(
                    "The booking currency must match the business currency."))
            if booking.service_id \
                    and booking.service_id.currency_id \
                    != booking.business_id.currency_id:
                raise ValidationError(_(
                    "The service currency must match the business currency "
                    "used by the booking."))

    @api.constrains('service_price', 'discount', 'tax_amount', 'total_amount')
    def _check_amounts(self):
        for booking in self:
            if (booking.service_price or 0.0) < 0:
                raise ValidationError(_("The service price cannot be negative."))
            if (booking.discount or 0.0) < 0:
                raise ValidationError(_("The discount cannot be negative."))
            if (booking.tax_amount or 0.0) < 0:
                raise ValidationError(_("The tax amount cannot be negative."))
            if (booking.total_amount or 0.0) < 0:
                raise ValidationError(_("The total amount cannot be negative."))

    # --- Question answers ---------------------------------------------
    def validate_required_answers(self):
        """Ensure every active required service question is answered.

        Used by the later booking submission step. Optional questions
        without an answer do not need an answer row (see
        ``appointment.answer``).
        """
        self.ensure_one()
        answered_question_ids = set(self.answer_ids.mapped('question_id').ids)
        missing = [
            question for question in self.service_id.question_ids
            if question.active and question.is_required
            and question.id not in answered_question_ids
        ]
        if missing:
            raise ValidationError(_(
                "Answers are required for: %(questions)s.",
                questions=", ".join(question.name for question in missing)))
        return True

    # --- UI convenience ----------------------------------------------
    @api.onchange('business_id')
    def _onchange_business_id(self):
        if self.business_id:
            if not self.booking_timezone:
                self.booking_timezone = self.business_id.timezone or 'UTC'
            if not self.currency_id:
                self.currency_id = self.business_id.currency_id

    @api.onchange('service_id')
    def _onchange_service_id(self):
        if self.service_id:
            self.service_price = self.service_id.price
            self.duration = self.service_id.duration
            self.currency_id = self.service_id.currency_id

    @api.onchange('start_datetime', 'booking_timezone')
    def _onchange_start_datetime(self):
        if self.start_datetime:
            self.appointment_date = self._date_in_timezone(
                self.start_datetime, self.booking_timezone)
