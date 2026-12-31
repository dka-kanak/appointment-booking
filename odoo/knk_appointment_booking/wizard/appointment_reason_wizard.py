# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Rejection and cancellation reason wizard (Task 2, T2.2 / PRD §4.7).

Collects the mandatory reason for internal reject and cancel transitions
and delegates directly to the authoritative Task 1 booking service
methods (``_reject_booking`` / ``_cancel_booking_internal``). No
lifecycle logic or direct status/reason write lives in the wizard.
"""

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError

from ..services.booking_service import BookingServiceError


class AppointmentReasonWizard(models.TransientModel):
    _name = 'appointment.reason.wizard'
    _description = 'Appointment Rejection / Cancellation Reason Wizard'

    booking_id = fields.Many2one(
        'appointment.booking', string='Booking', required=True,
        readonly=True, ondelete='cascade')
    action_type = fields.Selection(
        [('reject', 'Reject'),
         ('cancel', 'Cancel')],
        string='Action', required=True, readonly=True)
    booking_status = fields.Selection(
        related='booking_id.booking_status', string='Current Status',
        readonly=True, compute_sudo=False)
    reason = fields.Text(
        string='Reason', required=True,
        help="Mandatory reason recorded on the booking and in its chatter.")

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
                "You are not authorized to modify this booking."))
        return booking

    @api.model
    def _check_wizard_allowed(self, booking, action_type):
        """Fail fast before opening or submitting an unauthorized wizard."""
        if not booking or not booking.exists():
            raise AccessError(_("The booking was not found."))
        BookingService = self.env['appointment.booking.service']
        actor = BookingService._resolve_lifecycle_actor(booking)
        if actor != BookingService._ACTOR_MANAGER_ADMIN:
            raise AccessError(_(
                "You are not authorized to %(action)s this booking.",
                action=action_type))
        if action_type == 'reject':
            if booking.booking_status != 'pending_confirmation':
                raise ValidationError(_(
                    "Only pending confirmation bookings can be rejected."))
        elif action_type == 'cancel':
            policy = BookingService._CANCEL_POLICY.get(booking.booking_status)
            if policy not in ('customer', 'internal'):
                raise ValidationError(_(
                    "This booking status does not allow cancellation."))
        else:
            raise ValidationError(_("Invalid reason wizard action."))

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
        action_type = defaults.get('action_type') or self.env.context.get(
            'default_action_type')
        if booking_id:
            booking = self.env['appointment.booking'].browse(booking_id)
            booking.check_access('write')
            if action_type:
                self._check_wizard_allowed(booking, action_type)
            else:
                BookingService = self.env['appointment.booking.service']
                if BookingService._resolve_lifecycle_actor(booking) \
                        != BookingService._ACTOR_MANAGER_ADMIN:
                    raise AccessError(_(
                        "You are not authorized to modify this booking."))
        return defaults

    def action_confirm(self):
        self.ensure_one()
        reason = (self.reason or '').strip()
        if not reason:
            if self.action_type == 'reject':
                raise ValidationError(_("A rejection reason is required."))
            raise ValidationError(_("A cancellation reason is required."))
        BookingService = self.env['appointment.booking.service']
        try:
            if self.action_type == 'reject':
                BookingService._reject_booking(self.booking_id, reason)
            elif self.action_type == 'cancel':
                BookingService._cancel_booking_internal(
                    self.booking_id, reason)
            else:
                raise ValidationError(_("Invalid reason wizard action."))
        except BookingServiceError as exc:
            if exc.code in ('BOOKING_ACCESS_DENIED', 'BOOKING_NOT_FOUND'):
                raise AccessError(exc.message) from exc
            raise ValidationError(exc.message) from exc
        return {'type': 'ir.actions.act_window_close'}
