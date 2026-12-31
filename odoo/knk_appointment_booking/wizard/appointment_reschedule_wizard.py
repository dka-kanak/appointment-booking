# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Atomic internal reschedule wizard (Task 2, T2.2/T2.3 / PRD §3.3, §4.7).

Calendar views remain read-only (PO decision D2b). Internal rescheduling
must pass through this wizard, which delegates exclusively to the Task 1
``appointment.booking.service._reschedule_booking_internal`` entry point.
No scheduling fields are written directly from the wizard.
"""

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError

from ..services.booking_service import BookingServiceError


class AppointmentRescheduleWizard(models.TransientModel):
    _name = 'appointment.reschedule.wizard'
    _description = 'Appointment Reschedule Wizard'

    _MAX_DISPLAYED_SLOTS = 24

    booking_id = fields.Many2one(
        'appointment.booking', string='Booking', required=True,
        readonly=True, ondelete='cascade')
    business_id = fields.Many2one(
        'appointment.business', related='booking_id.business_id',
        readonly=True, compute_sudo=False)
    service_id = fields.Many2one(
        'appointment.service', related='booking_id.service_id',
        readonly=True, compute_sudo=False)
    current_staff_id = fields.Many2one(
        'appointment.staff', related='booking_id.staff_id',
        string='Current Staff', readonly=True, compute_sudo=False)
    current_start_datetime = fields.Datetime(
        related='booking_id.start_datetime', string='Current Start',
        readonly=True, compute_sudo=False)
    current_end_datetime = fields.Datetime(
        related='booking_id.end_datetime', string='Current End',
        readonly=True, compute_sudo=False)
    booking_timezone = fields.Char(
        related='booking_id.booking_timezone', string='Timezone',
        readonly=True, compute_sudo=False)
    new_date = fields.Date(
        string='New Date', required=True,
        help="Target appointment date in the business timezone.")
    new_time = fields.Char(
        string='New Start Time (HH:MM)', required=True,
        help="Target start time in 24-hour HH:MM format in the business "
             "timezone (for example, 09:30 or 14:00).")
    staff_id = fields.Many2one(
        'appointment.staff', string='Staff Member',
        domain="[('business_id', '=', business_id), "
               "('service_ids', 'in', [service_id]), ('active', '=', True)]",
        help="Optional target staff member. Leave blank to keep automatic "
             "least-loaded eligible staff selection.")
    available_slot_info = fields.Text(
        string='Available Start Times',
        compute='_compute_available_slot_info', readonly=True,
        help="Preview of currently available start times in the business "
             "timezone. Availability is revalidated atomically on submit.")

    @api.model
    def _check_booking_authorized(self, booking_id):
        """Authorize direct ORM/RPC access to the target booking."""
        if not booking_id or isinstance(booking_id, bool):
            raise AccessError(_("The booking was not found."))
        booking = self.env['appointment.booking'].browse(booking_id)
        if not booking.exists():
            raise AccessError(_("The booking was not found."))
        booking.check_access('write')
        BookingService = self.env['appointment.booking.service']
        if BookingService._resolve_lifecycle_actor(booking) \
                != BookingService._ACTOR_MANAGER_ADMIN:
            raise AccessError(_(
                "You are not authorized to reschedule this booking."))
        return booking

    @api.model
    def _check_wizard_allowed(self, booking):
        """Fail fast before opening an unauthorized/invalid wizard."""
        if not booking or not booking.exists():
            raise AccessError(_("The booking was not found."))
        BookingService = self.env['appointment.booking.service']
        actor = BookingService._resolve_lifecycle_actor(booking)
        if actor != BookingService._ACTOR_MANAGER_ADMIN:
            raise AccessError(_(
                "You are not authorized to reschedule this booking."))
        if booking.booking_status not in booking._RESCHEDULABLE_STATUSES:
            raise ValidationError(_(
                "This booking status does not allow rescheduling."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            booking_id = vals.get('booking_id') or self.env.context.get(
                'default_booking_id')
            if booking_id is not None and booking_id is not False:
                self._check_booking_authorized(booking_id)
        return super().create(vals_list)

    def write(self, vals):
        if 'booking_id' in vals:
            self._check_booking_authorized(vals.get('booking_id'))
        return super().write(vals)

    @api.model
    def default_get(self, fields_list):
        defaults = super().default_get(fields_list)
        booking_id = defaults.get('booking_id') or self.env.context.get(
            'default_booking_id')
        if booking_id:
            booking = self.env['appointment.booking'].browse(booking_id)
            booking.check_access('write')
            self._check_wizard_allowed(booking)
            if 'new_date' in fields_list and not defaults.get('new_date'):
                defaults['new_date'] = booking.appointment_date
            if 'staff_id' in fields_list and not defaults.get('staff_id'):
                defaults['staff_id'] = booking.staff_id.id
        return defaults

    @api.depends('booking_id', 'new_date', 'staff_id')
    def _compute_available_slot_info(self):
        Availability = self.env['appointment.availability']
        for wizard in self:
            if not wizard.booking_id or not wizard.new_date:
                wizard.available_slot_info = False
                continue
            booking = wizard.booking_id
            staff = wizard.staff_id or None
            if staff and (staff.business_id != booking.business_id
                          or staff not in booking.service_id.staff_ids):
                wizard.available_slot_info = _(
                    "Selected staff member is not eligible for this service.")
                continue
            slots = Availability.get_available_slots(
                booking.business_id,
                booking.service_id,
                wizard.new_date,
                staff=staff,
                exclude_booking=booking,
            )
            if not slots:
                wizard.available_slot_info = _(
                    "No available slots found for the selected date.")
                continue
            labels = [slot['local_start'] for slot in slots]
            if len(labels) > self._MAX_DISPLAYED_SLOTS:
                shown = ', '.join(labels[:self._MAX_DISPLAYED_SLOTS])
                wizard.available_slot_info = _(
                    "%(shown)s ... (%(total)s total slots)",
                    shown=shown, total=len(labels))
            else:
                wizard.available_slot_info = ', '.join(labels)

    def action_confirm(self):
        self.ensure_one()
        booking = self.booking_id
        if not self.new_date:
            raise ValidationError(_("A new appointment date is required."))
        time_text = (self.new_time or '').strip()
        if not time_text:
            raise ValidationError(_(
                "A new start time (HH:MM) is required."))
        try:
            self.env['appointment.availability']._parse_time(time_text)
        except (TypeError, ValueError) as exc:
            raise ValidationError(_(
                "Enter a valid start time in 24-hour HH:MM format "
                "(for example, 09:30 or 14:00).")) from exc
        if self.staff_id:
            if self.staff_id.business_id != booking.business_id \
                    or self.staff_id not in booking.service_id.staff_ids:
                raise ValidationError(_(
                    "The selected staff member is not eligible for this "
                    "booking's service."))
        BookingService = self.env['appointment.booking.service']
        try:
            BookingService._reschedule_booking_internal(
                booking,
                self.new_date,
                time_text,
                staff=self.staff_id or None,
            )
        except BookingServiceError as exc:
            if exc.code in ('BOOKING_ACCESS_DENIED', 'BOOKING_NOT_FOUND'):
                raise AccessError(exc.message) from exc
            raise ValidationError(exc.message) from exc
        return {'type': 'ir.actions.act_window_close'}
