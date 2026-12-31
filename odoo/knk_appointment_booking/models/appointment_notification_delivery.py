# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Private per-channel delivery attempts for customer notifications.

A single notification may have multiple delivery records (one per channel:
in-app, push, email).  This model tracks the attempt/retry lifecycle
independently of the durable in-app notification record.

Push failure never deletes or invalidates the in-app notification, and never
rolls back a successful booking.  Delivery state transitions are atomic and
use row locks so concurrent workers never claim the same pending delivery.
"""

import os
import secrets
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError


VALID_CHANNELS = {'in_app', 'push', 'email'}
VALID_PROVIDERS = {'apns', 'fcm', 'smtp'}


class AppointmentNotificationDelivery(models.Model):
    _name = 'appointment.notification.delivery'
    _description = 'Appointment Notification Delivery Attempt'
    _order = 'next_retry_at asc, id asc'
    _rec_name = None

    _INTERNAL_TOKEN = object()
    DEFAULT_CLAIM_LEASE_SECONDS = 300

    _notification_channel_uniq = models.UniqueIndex(
        '(notification_id, channel)',
        "At most one delivery record may exist per notification and channel.")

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
         ('processing', 'Processing'),
         ('sent', 'Sent'),
         ('failed', 'Failed'),
         ('delivered', 'Delivered')],
        required=True, default='pending', index=True, copy=False,
        help="Delivery state. Terminal states never downgrade.")
    claimed_by = fields.Char(
        size=128, index=True, copy=False, groups='base.group_system',
        help="Worker identifier holding the active processing lease.")
    claimed_at = fields.Datetime(
        copy=False,
        help="UTC timestamp when the current processing lease was acquired.")
    claim_expires_at = fields.Datetime(
        index=True, copy=False,
        help="UTC timestamp when the active processing lease expires for "
             "stale-claim recovery.")
    attempt_count = fields.Integer(
        required=True, default=0, copy=False,
        help="Number of delivery attempts made.")
    @api.model
    def _default_max_attempts(self):
        return int(self.env['ir.config_parameter'].sudo().get_int(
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
                         max_attempts=None, next_retry_at=None):
        """Create one pending delivery record with outbox deduplication.

        At most one logical delivery record exists per
        ``(notification, channel)``.  Replaying an event while pending,
        processing, sent, or failed returns the existing record without
        creating duplicates.
        """
        self._check_internal(token)
        if getattr(notification, '_name', None) != 'appointment.notification' \
                or len(notification) != 1 or not notification.exists():
            raise ValidationError(_('The notification is invalid.'))
        if channel not in VALID_CHANNELS:
            raise ValidationError(_('Invalid delivery channel.'))
        if provider and provider not in VALID_PROVIDERS:
            raise ValidationError(_('Invalid delivery provider.'))
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())

        if max_attempts is None:
            max_attempts = self._default_max_attempts()

        # Serialize duplicate delivery creation per (notification, channel).
        import hashlib
        dedup_key = '%s|%s' % (notification.id, channel)
        digest = hashlib.sha256(
            f'notification.delivery|{dedup_key}'.encode('utf-8')).digest()
        lock_key = int.from_bytes(digest[:8], 'big', signed=True)
        self.env.cr.execute(
            'SELECT pg_advisory_xact_lock(%s)', [lock_key])

        # Same T1.9 defect class as appointment.notification: no ACL rows
        # by design (internal-token creation only), so the dedup pre-check
        # runs elevated, scoped to the single unique delivery key.
        existing = self.sudo().search([
            ('notification_id', '=', notification.id),
            ('channel', '=', channel),
        ], limit=1)
        if existing:
            return existing

        retry_at = fields.Datetime.to_datetime(next_retry_at or now)
        vals = {
            'notification_id': notification.id,
            'channel': channel,
            'delivery_state': 'pending',
            'attempt_count': 0,
            'max_attempts': max_attempts,
            'next_retry_at': retry_at,
            'created_at': now,
            'updated_at': now,
            'create_uid': self.env.uid,
            'write_uid': self.env.uid,
            'create_date': now,
            'write_date': now,
        }
        if provider:
            vals['provider'] = provider
        if provider_message_id:
            vals['provider_message_id'] = provider_message_id

        columns = list(vals)
        sql = (
            'INSERT INTO appointment_notification_delivery (%s) VALUES (%s) '
            'ON CONFLICT (notification_id, channel) DO UPDATE '
            'SET notification_id = EXCLUDED.notification_id '
            'RETURNING id'
            % (', '.join(columns), ', '.join(['%s'] * len(columns))))
        self.env.cr.execute(sql, [vals[c] for c in columns])
        row = self.env.cr.fetchone()
        delivery = self.browse(row[0])
        delivery.invalidate_recordset()
        return delivery

    @api.model
    def _new_worker_id(self):
        return 'worker-%d-%s' % (os.getpid(), secrets.token_hex(8))

    @api.model
    def _claim_pending_delivery(self, now=None, token=None, delivery_id=None,
                                worker_id=None, lease_seconds=None):
        """Atomically claim one pending or expired-lease delivery.

        Uses ``FOR UPDATE SKIP LOCKED`` inside a single atomic ``UPDATE`` CTE
        so concurrent workers skip locked rows instead of failing with
        ``LockNotAvailable``, transition the claimed row to ``processing``,
        and persist lease ownership (``claimed_by``, ``claimed_at``,
        ``claim_expires_at``).
        """
        self._check_internal(token)
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        lease_secs = int(
            self.DEFAULT_CLAIM_LEASE_SECONDS
            if lease_seconds is None else lease_seconds)
        if lease_secs < 1:
            raise ValidationError(
                _('Claim lease duration must be positive.'))
        owner = worker_id.strip() if isinstance(worker_id, str) else ''
        if not owner:
            owner = self._new_worker_id()
        expires_at = now + timedelta(seconds=lease_secs)

        self.env.flush_all()
        self.env.cr.execute(
            '''
            WITH candidate AS (
                SELECT d.id
                FROM appointment_notification_delivery d
                JOIN appointment_notification n ON n.id = d.notification_id
                WHERE (
                    (d.delivery_state = 'pending' AND d.next_retry_at <= %s)
                    OR
                    (d.delivery_state = 'processing'
                     AND d.claim_expires_at IS NOT NULL
                     AND d.claim_expires_at <= %s)
                )
                  AND (n.scheduled_datetime IS NULL OR n.scheduled_datetime <= %s)
                  AND (%s IS NULL OR d.id = %s)
                ORDER BY
                    CASE
                        WHEN d.delivery_state = 'pending' THEN d.next_retry_at
                        ELSE d.claim_expires_at
                    END ASC,
                    d.id ASC
                LIMIT 1
                FOR UPDATE OF d SKIP LOCKED
            )
            UPDATE appointment_notification_delivery d
            SET delivery_state = 'processing',
                claimed_by = %s,
                claimed_at = %s,
                claim_expires_at = %s,
                updated_at = %s,
                write_uid = %s,
                write_date = %s
            FROM candidate
            WHERE d.id = candidate.id
            RETURNING d.id
            ''',
            [now, now, now, delivery_id, delivery_id,
             owner, now, expires_at, now, self.env.uid, now])
        row = self.env.cr.fetchone()
        if not row:
            return self.browse()
        delivery = self.browse(row[0])
        delivery.invalidate_recordset()
        return delivery

    @api.model
    def _mark_sent(self, delivery, provider_message_id, now=None,
                   token=None, expected_owner=None):
        """Atomically mark one delivery as successfully sent.

        When ``expected_owner`` is supplied, the transition succeeds only if
        the delivery is currently ``processing`` and owned by
        ``expected_owner``.  When ``expected_owner`` is omitted, only an
        unclaimed ``pending`` delivery may transition.  Terminal or
        reassigned rows are never overwritten and return ``False``.
        """
        self._check_internal(token)
        delivery.ensure_one()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        delivery.flush_recordset()
        self.env.cr.execute(
            '''
            SELECT delivery_state, claimed_by, attempt_count
            FROM appointment_notification_delivery
            WHERE id = %s
            FOR UPDATE
            ''', [delivery.id])
        row = self.env.cr.fetchone()
        if not row:
            return False
        state, current_owner, attempt_count = row
        if expected_owner is not None:
            if state != 'processing' or current_owner != expected_owner:
                return False
        elif state != 'pending':
            return False

        delivery.invalidate_recordset()
        delivery._write_internal({
            'delivery_state': 'sent',
            'provider_message_id': provider_message_id,
            'sent_at': now,
            'last_attempt_at': now,
            'attempt_count': attempt_count + 1,
            'error_code': False,
            'error_message': False,
            'claimed_by': False,
            'claimed_at': False,
            'claim_expires_at': False,
            'updated_at': now,
        }, token=token)
        return True

    @api.model
    def _mark_failed_with_status(self, delivery, error_code, error_message,
                                 now=None, token=None, expected_owner=None,
                                 force_terminal=False):
        """Atomically record one failed delivery attempt.

        Returns ``(applied, retries_remain)`` so callers know both whether
        the state/ownership guard matched (``applied``) and whether the
        delivery remains retryable (``retries_remain``).
        """
        self._check_internal(token)
        delivery.ensure_one()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        delivery.flush_recordset()
        self.env.cr.execute(
            '''
            SELECT delivery_state, claimed_by, attempt_count, max_attempts
            FROM appointment_notification_delivery
            WHERE id = %s
            FOR UPDATE
            ''', [delivery.id])
        row = self.env.cr.fetchone()
        if not row:
            return False, False
        state, current_owner, attempt_count, max_attempts = row
        if expected_owner is not None:
            if state != 'processing' or current_owner != expected_owner:
                return False, False
        elif state != 'pending':
            return False, False

        delivery.invalidate_recordset()
        new_count = attempt_count + 1
        if force_terminal or new_count >= max_attempts:
            delivery._write_internal({
                'delivery_state': 'failed',
                'error_code': error_code or 'provider_error',
                'error_message': error_message or _('Delivery failed.'),
                'last_attempt_at': now,
                'attempt_count': new_count,
                'claimed_by': False,
                'claimed_at': False,
                'claim_expires_at': False,
                'updated_at': now,
            }, token=token)
            return True, False
        # Transient failure: schedule retry with exponential backoff and
        # release processing lease back to pending.
        max_backoff = int(self.env['ir.config_parameter'].sudo().get_int(
            'knk_appointment_booking.delivery_max_backoff_seconds',
            default=3600))
        retry_delay = timedelta(
            seconds=min(60 * (2 ** (new_count - 1)), max_backoff))
        delivery._write_internal({
            'delivery_state': 'pending',
            'attempt_count': new_count,
            'error_code': error_code or 'provider_error',
            'error_message': error_message or _('Delivery failed.'),
            'last_attempt_at': now,
            'next_retry_at': now + retry_delay,
            'claimed_by': False,
            'claimed_at': False,
            'claim_expires_at': False,
            'updated_at': now,
        }, token=token)
        return True, True

    @api.model
    def _mark_failed(self, delivery, error_code, error_message,
                     now=None, token=None, expected_owner=None):
        """Mark one delivery attempt as failed.

        Returns ``True`` when retries remain, ``False`` when the delivery is
        terminally failed or when the state/ownership guard rejects the write.
        """
        _applied, retries_remain = self._mark_failed_with_status(
            delivery, error_code, error_message, now=now, token=token,
            expected_owner=expected_owner)
        return retries_remain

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
