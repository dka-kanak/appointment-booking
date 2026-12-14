# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Private durable idempotency claims for customer booking operations.

Rows are created and changed only through the private helpers used by the
booking service. The model intentionally has no ACL entry and rejects generic
ORM create/write/unlink calls, including calls made by administrators.
"""

from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import AccessError


class AppointmentIdempotencyRequest(models.Model):
    _name = 'appointment.idempotency.request'
    _description = 'Appointment Idempotency Request'
    _order = 'id desc'

    _unique_customer_operation_key = models.UniqueIndex(
        '(customer_id, operation, key)',
        "An idempotency key can be used once per customer and operation.",
    )

    _INTERNAL_TOKEN = object()
    RETENTION_HOURS = 24

    customer_id = fields.Many2one(
        'res.partner', required=True, index=True, ondelete='restrict')
    operation = fields.Selection(
        [('booking_create', 'Booking Creation')], required=True, index=True)
    key = fields.Char(required=True, index=True, copy=False)
    request_fingerprint = fields.Char(required=True, size=64, copy=False)
    state = fields.Selection(
        [('processing', 'Processing'), ('completed', 'Completed')],
        required=True, default='processing', index=True)
    booking_id = fields.Many2one(
        'appointment.booking', index=True, ondelete='restrict', copy=False)
    result_reference = fields.Char(copy=False)
    created_at = fields.Datetime(required=True, default=fields.Datetime.now,
                                 index=True, copy=False)
    completed_at = fields.Datetime(copy=False)
    expires_at = fields.Datetime(required=True, index=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Idempotency requests are managed by the booking service.'))

    def write(self, vals):
        raise AccessError(_('Idempotency requests are managed by the booking service.'))

    def unlink(self):
        raise AccessError(_('Idempotency requests are retained for booking recovery.'))

    @api.model
    def _create_claim(self, values, token=None):
        if token is not self._INTERNAL_TOKEN:
            raise AccessError(_('Idempotency requests are managed by the booking service.'))
        return super(AppointmentIdempotencyRequest, self).create(values)

    def _restart_expired_claim(self, fingerprint, created_at, expires_at, token=None):
        if token is not self._INTERNAL_TOKEN:
            raise AccessError(_('Idempotency requests are managed by the booking service.'))
        self.ensure_one()
        return super(AppointmentIdempotencyRequest, self).write({
            'request_fingerprint': fingerprint,
            'state': 'processing',
            'booking_id': False,
            'result_reference': False,
            'created_at': created_at,
            'completed_at': False,
            'expires_at': expires_at,
        })

    def _complete_claim(self, booking, completed_at, token=None):
        if token is not self._INTERNAL_TOKEN:
            raise AccessError(_('Idempotency requests are managed by the booking service.'))
        self.ensure_one()
        completed_at = fields.Datetime.to_datetime(completed_at)
        return super(AppointmentIdempotencyRequest, self).write({
            'state': 'completed',
            'booking_id': booking.id,
            'result_reference': booking.name,
            'completed_at': completed_at,
            'expires_at': completed_at + timedelta(hours=self.RETENTION_HOURS),
        })

    @api.model
    def _claim_values(self, customer, operation, key, fingerprint, now):
        return {
            'customer_id': customer.id,
            'operation': operation,
            'key': key,
            'request_fingerprint': fingerprint,
            'state': 'processing',
            'created_at': now,
            'expires_at': fields.Datetime.to_string(
                fields.Datetime.to_datetime(now) + timedelta(hours=self.RETENTION_HOURS)),
        }
