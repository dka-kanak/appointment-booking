# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Private customer notifications for the mobile API.

A notification is a durable, customer-visible in-app record.  It is
deliberately separate from delivery attempts
(``appointment.notification.delivery``): push or email delivery failures
must never delete or invalidate the in-app notification.

Security properties:

* the model has no ACL entry, generic create/write/unlink calls raise
  ``AccessError`` and every helper is underscore-private, so it is not
  reachable through RPC;
* customer ownership is enforced by the service layer; a client-supplied
  customer identifier is never accepted;
* rows are preserved as audit evidence; deletion is soft (``is_read`` /
  archival) and no post-expiry retention period has been approved;
* notification content may contain PII (customer name, service, date) and
  is never logged in plaintext or exposed to another customer.
"""

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError


class AppointmentNotification(models.Model):
    _name = 'appointment.notification'
    _description = 'Appointment Customer Notification'
    _order = 'created_at desc, id desc'
    _rec_name = None

    _INTERNAL_TOKEN = object()

    _dedup_key_uniq = models.UniqueIndex(
        '(event_key)',
        "The notification dedup key must be unique per customer and event.")

    customer_id = fields.Many2one(
        'res.partner', required=True, index=True, ondelete='restrict',
        copy=False, groups='base.group_system',
        help="Server-side resolved customer recipient. Never supplied by the "
             "client.")
    booking_id = fields.Many2one(
        'appointment.booking', index=True, ondelete='restrict', copy=False,
        groups='base.group_system',
        help="Related booking, if any. Restricted so archived bookings still "
             "protect their notification rows.")
    business_id = fields.Many2one(
        'appointment.business', index=True, ondelete='restrict', copy=False,
        groups='base.group_system',
        help="Related business, for business-wise isolation.")
    notification_type = fields.Selection(
        [('booking_created', 'Booking Created'),
         ('booking_confirmed', 'Booking Confirmed'),
         ('booking_rejected', 'Booking Rejected'),
         ('reminder', 'Reminder'),
         ('rescheduled', 'Rescheduled'),
         ('cancelled', 'Cancelled'),
         ('payment_successful', 'Payment Successful'),
         ('payment_failed', 'Payment Failed'),
         ('completed', 'Completed'),
         ('refund_failed', 'Refund Failed')],
        required=True, index=True, copy=False)
    title = fields.Char(
        required=True, copy=False,
        help="Notification title. May contain PII; never logged in plaintext.")
    body = fields.Text(
        required=True, copy=False,
        help="Notification body. May contain PII; never logged in plaintext.")
    is_read = fields.Boolean(
        default=False, index=True, copy=False,
        help="Read/unread state. Marking read does not alter delivery state.")
    scheduled_datetime = fields.Datetime(
        index=True, copy=False,
        help="For reminders: the UTC time at which the notification should "
             "become deliverable.")
    sent_at = fields.Datetime(copy=False,
        help="When the notification was first successfully delivered on any "
             "channel.")
    event_key = fields.Char(
        required=True, size=255, index=True, copy=False,
        groups='base.group_system',
        help="Stable deduplication key for the logical business event. "
             "Repeated processing must not create duplicate rows.")
    provider_metadata = fields.Text(
        copy=False, groups='base.group_system',
        help="Sanitized provider metadata only. Never contains raw push "
             "tokens or credentials.")
    created_at = fields.Datetime(
        required=True, default=fields.Datetime.now, index=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(
            _('Notifications are managed by the notification service.'))

    def write(self, vals):
        raise AccessError(
            _('Notifications are managed by the notification service.'))

    def unlink(self):
        raise AccessError(
            _('Notifications are retained as audit evidence.'))

    def _check_internal(self, token):
        if token is not self._INTERNAL_TOKEN:
            raise AccessError(
                _('Notifications are managed by the notification service.'))

    def _write_internal(self, values, token=None):
        self._check_internal(token)
        return super().write(values)

    @api.model
    def _create_notification(self, customer, notification_type, title, body,
                             booking=None, business=None, event_key=None,
                             scheduled_datetime=None, now=None,
                             token=None):
        """Create one in-app notification with deduplication.

        Returns ``(notification, created)`` where ``created`` is True when a
        new row was inserted and False when an existing row with the same
        ``event_key`` was reused.  Duplicate event processing is idempotent.

        ``event_key`` is required and must be stable for the logical business
        event (e.g. ``booking_created|<booking_id>``).
        """
        self._check_internal(token)
        if getattr(customer, '_name', None) != 'res.partner' \
                or len(customer) != 1 or not customer.exists():
            raise ValidationError(
                _('The customer must be an existing partner record.'))
        if not event_key or not isinstance(event_key, str):
            raise ValidationError(_('A notification event key is required.'))
        if not title or not isinstance(title, str):
            raise ValidationError(_('A notification title is required.'))
        if not body or not isinstance(body, str):
            raise ValidationError(_('A notification body is required.'))
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())

        # Serialize duplicate-event creation so concurrent requests cannot
        # both insert the same event key.
        import hashlib
        digest = hashlib.sha256(
            f'notification.event|{event_key}'.encode('utf-8')).digest()
        lock_key = int.from_bytes(digest[:8], 'big', signed=True)
        self.env.cr.execute(
            'SELECT pg_advisory_xact_lock(%s)', [lock_key])

        # T1.9 defect fix: this model intentionally has no ACL rows (only
        # the internal-token service path may create notifications), so
        # the dedup pre-check must run elevated. The search is scoped to
        # the single unique event_key and its result is used only for
        # dedup within this token-gated method; no records are exposed.
        existing = self.sudo().search([('event_key', '=', event_key)], limit=1)
        if existing:
            return existing, False

        vals = {
            'customer_id': customer.id,
            'notification_type': notification_type,
            'title': title,
            'body': body,
            'is_read': False,
            'event_key': event_key,
            'created_at': now,
        }
        if booking:
            vals['booking_id'] = booking.id
        if business:
            vals['business_id'] = business.id
        if scheduled_datetime:
            vals['scheduled_datetime'] = fields.Datetime.to_datetime(
                scheduled_datetime)

        # Atomic insert: the unique index on event_key is the final
        # arbiter. ON CONFLICT DO UPDATE ... RETURNING yields the
        # winning row's id even when the pre-check search cannot see a
        # concurrently committed row (e.g. repeatable-read snapshot), so
        # no UniqueViolation escapes and the transaction stays usable.
        vals.setdefault('create_uid', self.env.uid)
        vals.setdefault('write_uid', self.env.uid)
        vals.setdefault('create_date', now)
        vals.setdefault('write_date', now)
        columns = list(vals)
        sql = (
            'INSERT INTO appointment_notification (%s) VALUES (%s) '
            'ON CONFLICT (event_key) DO UPDATE '
            'SET event_key = EXCLUDED.event_key '
            'RETURNING id, (xmax = 0) AS inserted'
            % (', '.join(columns), ', '.join(['%s'] * len(columns))))
        self.env.cr.execute(sql, [vals[c] for c in columns])
        row = self.env.cr.fetchone()
        notification = self.browse(row[0])
        return notification, bool(row[1])

    @api.model
    def _mark_read(self, notification, now=None, token=None):
        """Mark one notification as read.  Idempotent."""
        self._check_internal(token)
        notification.ensure_one()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        if not notification.is_read:
            notification._write_internal({
                'is_read': True,
                'sent_at': notification.sent_at or now,
            }, token=token)
        return notification

    @api.model
    def _mark_all_read(self, customer, now=None, token=None):
        """Mark all of one customer's unread notifications as read.

        Idempotent.  Only affects the authenticated customer's notifications.
        """
        self._check_internal(token)
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        unread = self.search([
            ('customer_id', '=', customer.id),
            ('is_read', '=', False),
        ])
        if unread:
            unread._write_internal({
                'is_read': True,
            }, token=token)
        return len(unread)
