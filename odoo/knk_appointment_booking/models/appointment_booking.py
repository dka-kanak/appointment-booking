# Part of Odoo. See LICENSE file for full copyright and licensing details.

from pytz import UnknownTimeZoneError, timezone as pytz_timezone, utc

from odoo import SUPERUSER_ID, api, fields, models, _
from odoo.exceptions import AccessError, ValidationError


class AppointmentBooking(models.Model):
    """Appointment booking record (PRD §4.7, §11.4).

    This stage implements the booking **data foundation** only: required
    relationships, historical snapshots, financial fields, question
    answers and backend views. The availability engine, atomic slot
    reservation, pending-payment holds, cancellation/rescheduling
    workflows, notifications and the REST API belong to later stages
    and are intentionally not implemented here.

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
    keep unrestricted access, and trusted server code can bypass the
    guard through the private ``_write_internal`` hook (leading
    underscore methods are not exposed over RPC). This stage does not
    implement status transitions or payment integration; those will
    call the private hook from dedicated server-side services.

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

    # Fields that ordinary (non-administrator) users must not change after
    # creation. They are historical snapshots, financial snapshots or
    # lifecycle states. Class-level so tests and future server-side
    # transitions share the exact same definition.
    _PROTECTED_WRITE_FIELDS = frozenset({
        'service_name', 'staff_name', 'customer_name', 'customer_phone',
        'customer_email', 'duration', 'service_price', 'discount',
        'tax_amount', 'total_amount', 'currency_id', 'booking_timezone',
        'appointment_date', 'booking_status', 'payment_status',
        'buffer_before_snapshot', 'buffer_after_snapshot',
    })

    # --- Booking identity ---------------------------------------------
    name = fields.Char(
        string='Booking Number', required=True, copy=False, index=True,
        help="Automatically generated booking reference (e.g. APT00001).")
    booking_status = fields.Selection(
        [('draft', 'Draft'),
         ('pending_confirmation', 'Pending Confirmation'),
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
             "the field is not freely editable.")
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

    # --- Notes and cancellation ---------------------------------------
    customer_notes = fields.Text(
        help="Customer instructions (PRD §4.7).")
    internal_notes = fields.Text(
        help="Staff/admin notes. Internal only; never exposed to customers.")
    cancellation_reason = fields.Char(help="Reason of a cancellation (PRD §7.1).")

    # --- Deferred-stage support fields --------------------------------
    reminder_state = fields.Char(
        readonly=True,
        help="Reminder delivery state, managed by the later notification "
             "stage. The PRD does not enumerate its values yet.")
    hold_expires_at = fields.Datetime(
        readonly=True, index=True,
        help="End of the pending-payment hold. The five-minute hold "
             "policy and its expiry are enforced by the later booking "
             "stage (approved decision D2).")
    idempotency_key = fields.Char(
        readonly=True, index=True, copy=False,
        help="Client-provided idempotency key for booking creation. "
             "Replay handling is implemented in the later API stage.")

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
                # users always create draft/unpaid bookings. Later stages
                # move them through the private ``_write_internal`` hook.
                vals['booking_status'] = 'draft'
                vals['payment_status'] = 'unpaid'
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
    def _protected_write_changes(self, vals):
        """Labels of protected fields whose value would actually change."""
        changed = []
        for fname in self._PROTECTED_WRITE_FIELDS:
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
        """Private server-side write hook for controlled transitions.

        Leading-underscore methods are not exposed over RPC. Future
        lifecycle/payment services must validate their transition and
        then call this to bypass the non-admin protected-field guard;
        normal ACL and field-access checks still apply.
        """
        return super().write(vals)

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
