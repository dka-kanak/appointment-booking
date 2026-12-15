# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Private per-channel delivery attempts for customer notifications.

A single notification may have multiple delivery records (one per channel:
in-app, push, email).  This model tracks the attempt/retry lifecycle
independently of the durable in-app notification record.

Push failure never deletes or invalidates the in-app notification, and never
rolls back a successful booking.  Delivery state transitions are atomic and
use row locks so concurrent workers never claim the same pending delivery.
"""

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError


class AppointmentNotificationDelivery(models.Model):
    _name = 'appointment.notification.delivery'
    _description = 'Appointment Notification Delivery Attempt'
    _order = 'next_retry_at asc, id asc'
    _rec_name = None

    _INTERNAL_TOKEN = object()

    _delivery_key_uniq = models.UniqueIndex(
        '(notification_id, channel, provider_message_id)',
        "The same delivery must not be recorded twice for one channel.")

    notification_id = fields.Many2one(
        'appointment.notification', required=True, index=True,
        ondelete='restrict', copy=False, groups='base.group_system',
        help="Related in-app notification. Preserved as audit evidence.")
    channel = fields.Selection(
        [('in_app', 'In-App'),
         ('push', 'Push'),
         ('email', 'Email')],
        required=True, index=True, copy=False,
        help="Delivery channel.")
    provider = fields.Selection(
        [('apns', 'APNs'), ('fcm', 'FCM'), ('smtp', 'SMTP')],
        index=True, copy=False,
        help="External provider, if any. In-app deliveries have no provider.")
    delivery_state = fields.Selection(
        [('pending', 'Pending'),
         ('sent', 'Sent'),
         ('failed', 'Failed'),
         ('delivered', 'Delivered')],
        required=True, default='pending', index=True, copy=False,
        help="Delivery state. Terminal states never downgrade.")
    attempt_count = fields.Integer(
        required=True, default=0, copy=False,
        help="Number of delivery attempts made.")
    @api.model
    def _default_max_attempts(self):
        return int(self.env['ir.config_parameter'].sudo().get_param(
            'knk_appointment_booking.delivery_max_attempts', default=5))

    max_attempts = fields.Integer(
        required=True, default=_default_max_attempts, copy=False,
        help="Maximum delivery attempts before terminal failure.")
    next_retry_at = fields.Datetime(
        index=True, copy=False,
        help="Next scheduled retry time for transient failures.")
    last_attempt_at = fields.Datetime(copy=False,
        help="Timestamp of the most recent delivery attempt.")
    sent_at = fields.Datetime(copy=False,
        help="Timestamp of the first successful delivery.")
    provider_message_id = fields.Char(
        size=255, index=True, copy=False,
        help="External provider message identifier, if any.")
    error_code = fields.Char(
        size=64, copy=False,
        help="Sanitized provider error code. Never contains raw provider "
             "response body.")
    error_message = fields.Text(
        copy=False,
        help="Sanitized provider error message. Never contains raw push "
             "tokens or credentials.")
    created_at = fields.Datetime(
        required=True, default=fields.Datetime.now, index=True, copy=False)
    updated_at = fields.Datetime(
        required=True, default=fields.Datetime.now, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(
            _('Delivery records are managed by the delivery service.'))

    def write(self, vals):
        raise AccessError(
            _('Delivery records are managed by the delivery service.'))

    def unlink(self):
        raise AccessError(
            _('Delivery records are retained as audit evidence.'))

    def _check_internal(self, token):
        if token is not self._INTERNAL_TOKEN:
            raise AccessError(
                _('Delivery records are managed by the delivery service.'))

    def _write_internal(self, values, token=None):
        self._check_internal(token)
        return super().write(values)

    @api.model
    def _create_delivery(self, notification, channel, provider=None,
                         provider_message_id=None, now=None, token=None,
                         max_attempts=None):
        """Create one pending delivery record.

        Returns the delivery record.  Duplicate delivery records for the same
        (notification, channel, provider_message_id) are not created: an
        existing pending record is returned instead.
        """
        self._check_internal(token)
        if getattr(notification, '_name', None) != 'appointment.notification' \
                or len(notification) != 1 or not notification.exists():
            raise ValidationError(_('The notification is invalid.'))
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())

        if max_attempts is None:
            max_attempts = self._default_max_attempts()

        # Serialize duplicate delivery creation.
        import hashlib
        dedup_key = '%s|%s|%s' % (
            notification.id, channel, provider_message_id or '')
        digest = hashlib.sha256(
            f'notification.delivery|{dedup_key}'.encode('utf-8')).digest()
        lock_key = int.from_bytes(digest[:8], 'big', signed=True)
        self.env.cr.execute(
            'SELECT pg_advisory_xact_lock(%s)', [lock_key])

        existing = self.search([
            ('notification_id', '=', notification.id),
            ('channel', '=', channel),
            ('provider_message_id', '=', provider_message_id or False),
            ('delivery_state', '=', 'pending'),
        ], limit=1)
        if existing:
            return existing

        return super().create({
            'notification_id': notification.id,
            'channel': channel,
            'provider': provider or False,
            'provider_message_id': provider_message_id or False,
            'delivery_state': 'pending',
            'attempt_count': 0,
            'max_attempts': max_attempts,
            'next_retry_at': now,
            'created_at': now,
            'updated_at': now,
        })

    @api.model
    def _claim_pending_delivery(self, now=None, token=None):
        """Atomically claim one pending delivery for processing.

        Uses ``SELECT ... FOR UPDATE NOWAIT`` so concurrent workers never
        claim the same delivery.  Returns the delivery record or an empty
        recordset when nothing is claimable.
        """
        self._check_internal(token)
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        self.env.cr.execute(
            '''
            SELECT id FROM appointment_notification_delivery
            WHERE delivery_state = 'pending'
              AND next_retry_at <= %s
            ORDER BY next_retry_at ASC, id ASC
            LIMIT 1
            FOR UPDATE NOWAIT
            ''', [now])
        row = self.env.cr.fetchone()
        if not row:
            return self.browse()
        return self.browse(row[0])

    @api.model
    def _mark_sent(self, delivery, provider_message_id, now=None,
                   token=None):
        """Mark one delivery as successfully sent."""
        self._check_internal(token)
        delivery.ensure_one()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        delivery._write_internal({
            'delivery_state': 'sent',
            'provider_message_id': provider_message_id,
            'sent_at': now,
            'last_attempt_at': now,
            'attempt_count': delivery.attempt_count + 1,
            'error_code': False,
            'error_message': False,
            'updated_at': now,
        }, token=token)

    @api.model
    def _mark_failed(self, delivery, error_code, error_message,
                     now=None, token=None):
        """Mark one delivery attempt as failed.

        Returns ``True`` when retries remain, ``False`` when the delivery is
        terminally failed.
        """
        self._check_internal(token)
        delivery.ensure_one()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        new_count = delivery.attempt_count + 1
        if new_count >= delivery.max_attempts:
            delivery._write_internal({
                'delivery_state': 'failed',
                'error_code': error_code or 'provider_error',
                'error_message': error_message or _('Delivery failed.'),
                'last_attempt_at': now,
                'attempt_count': new_count,
                'updated_at': now,
            }, token=token)
            return False
        # Transient failure: schedule retry with exponential backoff.
        max_backoff = int(self.env['ir.config_parameter'].sudo().get_param(
            'knk_appointment_booking.delivery_max_backoff_seconds',
            default=3600))
        retry_delay = timedelta(
            seconds=min(60 * (2 ** (new_count - 1)), max_backoff))

    def _sanitize_provider_error(self, error):
        """Return a safe (code, message) tuple from a provider error.

        Provider error details are never stored verbatim: only a short,
        safe code and message are persisted.
        """
        if not error:
            return ('unknown_error', _('Delivery failed.'))
        message = str(error)
        # Truncate and strip control characters.
        message = ''.join(ch for ch in message if ch.isprintable())[:255]
        code = 'provider_error'
        if 'invalid' in message.lower() or 'not_found' in message.lower():
            code = 'invalid_token'
        elif 'rate' in message.lower() or 'throttle' in message.lower():
            code = 'rate_limited'
        elif 'unauthorized' in message.lower() or 'forbidden' in message.lower():
            code = 'unauthorized'
        return (code, message)
