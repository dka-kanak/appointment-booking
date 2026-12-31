# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Notification delivery and outbox service layer.

Orchestrates the private ``appointment.notification`` and
``appointment.notification.delivery`` models.  Implements the transactional
outbox pattern: notification and delivery rows are created within the same
Odoo transaction as the triggering business event, and external delivery
processing happens after commit through bounded workers/cron.

Security properties:

* delivery records are preserved as audit evidence; no automatic deletion;
* provider error details are sanitized before persistence;
* raw push tokens are never stored in delivery records;
* concurrent workers never claim the same pending delivery (row locks);
* push failure never deletes or invalidates the in-app notification and
  never rolls back a successful booking.
"""

import logging
import math
from datetime import datetime, timedelta

from markupsafe import Markup, escape
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import config

from ..models.appointment_device import (
    hash_device_token, _device_encryption_key)
from ..models.appointment_notification_delivery import (
    AppointmentNotificationDelivery)

_logger = logging.getLogger(__name__)

# Registered device platform -> notification delivery provider mapping.
PLATFORM_PUSH_PROVIDERS = {
    'ios': 'apns',
    'android': 'fcm',
}
PROVIDER_PUSH_PLATFORMS = {v: k for k, v in PLATFORM_PUSH_PROVIDERS.items()}


class AppointmentNotificationDeliveryService(models.AbstractModel):
    _name = 'appointment.notification.delivery.service'
    _description = 'Appointment Notification Delivery Service'

    DEFAULT_DELIVERY_BATCH_SIZE = 20

    @api.model
    def _notification_model(self):
        return self.env['appointment.notification']

    @api.model
    def _delivery_model(self):
        return self.env['appointment.notification.delivery']

    @api.model
    def _device_model(self):
        return self.env['appointment.device']

    # ------------------------------------------------------------------
    # Delivery record creation
    # ------------------------------------------------------------------

    @api.model
    def _get_delivery_max_attempts(self):
        return int(self.env['ir.config_parameter'].sudo().get_int(
            'knk_appointment_booking.delivery_max_attempts', default=5))

    @api.model
    def _get_delivery_max_backoff(self):
        return int(self.env['ir.config_parameter'].sudo().get_int(
            'knk_appointment_booking.delivery_max_backoff_seconds', default=3600))

    @api.model
    def _get_reminder_offsets(self):
        raw = self.env['ir.config_parameter'].sudo().get_str(
            'knk_appointment_booking.reminder_offset_hours', default='24,2,0.5')
        parts = raw.split(',')
        offsets = []
        for p in parts:
            stripped = p.strip()
            if not stripped:
                raise ValidationError(
                    _('Reminder offsets must not contain empty entries.'))
            try:
                val = float(stripped)
            except ValueError:
                raise ValidationError(
                    _('Reminder offset "%s" is not a valid number.') % stripped)
            if not math.isfinite(val):
                raise ValidationError(
                    _('Reminder offset "%s" must be a finite number.') % stripped)
            if val <= 0:
                raise ValidationError(
                    _('Reminder offset "%s" must be positive.') % stripped)
            offsets.append(val)
        if not offsets:
            raise ValidationError(_('Reminder offsets must not be empty.'))
        if len(offsets) != len(set(offsets)):
            raise ValidationError(_('Reminder offsets must be unique.'))
        if offsets != sorted(offsets, reverse=True):
            raise ValidationError(_('Reminder offsets must be in descending order.'))
        return offsets

    @api.model
    def _create_delivery(self, notification, channel, provider=None,
                         provider_message_id=None, now=None, token=None,
                         next_retry_at=None):
        """Create one pending delivery record."""
        Delivery = self._delivery_model()
        TOKEN = Delivery._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        return Delivery._create_delivery(
            notification, channel, provider=provider,
            provider_message_id=provider_message_id, now=now, token=TOKEN,
            max_attempts=self._get_delivery_max_attempts(),
            next_retry_at=next_retry_at)

    @api.model
    def _recipient_email(self, customer, booking=None):
        """Resolve recipient email (booking snapshot preferred, no logging)."""
        if booking is not None and booking.exists():
            snap = (booking.sudo().customer_email or '').strip()
            if snap:
                return snap
        if customer and customer.exists():
            addr = (customer.sudo().email or '').strip()
            if addr:
                return addr
        return None

    @api.model
    def _create_event_deliveries(self, notification, customer, booking=None,
                                 now=None, token=None, next_retry_at=None):
        """Create deduped outbox deliveries for in_app, push, and email."""
        self._create_delivery(
            notification, 'in_app', provider=None,
            provider_message_id=None, now=now, token=token,
            next_retry_at=next_retry_at)
        self._create_delivery(
            notification, 'push',
            provider=self._resolve_push_provider(customer, booking=booking),
            provider_message_id=None, now=now, token=token,
            next_retry_at=next_retry_at)
        if self._recipient_email(customer, booking=booking):
            self._create_delivery(
                notification, 'email', provider='smtp',
                provider_message_id=None, now=now, token=token,
                next_retry_at=next_retry_at)

    @api.model
    def _queue_email_record(self, env_target, subject, body, email_to,
                            email_from=None):
        """Queue one mail.mail record (R1 queue-only; never calls .send())."""
        vals = {
            'subject': subject or '',
            'body_html': str(
                Markup('<p>%s</p>')
                % escape(body or '').replace('\n', Markup('<br/>'))
            ),
            'email_to': email_to,
            'auto_delete': False,
            'state': 'outgoing',
        }
        if email_from:
            vals['email_from'] = email_from
        return env_target['mail.mail'].sudo().create(vals)

    @api.model
    def _reminder_exclusion_code(self, notification):
        """Return terminal exclusion error code if a reminder is invalid."""
        if notification.notification_type != 'reminder':
            return None
        booking = notification.sudo().booking_id
        if booking and booking.booking_status in ('cancelled', 'rejected'):
            return 'booking_%s' % booking.booking_status
        return None

    # ------------------------------------------------------------------
    # Delivery claim and processing
    # ------------------------------------------------------------------

    @api.model
    def claim_pending_delivery(self, now=None, token=None, delivery_id=None,
                               worker_id=None, lease_seconds=None):
        """Atomically claim one pending or stale-lease delivery.

        Uses ``FOR UPDATE SKIP LOCKED`` and transitions the claimed row to
        ``processing`` with persisted lease ownership.
        Returns the delivery record or empty recordset.
        """
        Delivery = self._delivery_model()
        TOKEN = Delivery._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        return Delivery._claim_pending_delivery(
            now=now, token=TOKEN, delivery_id=delivery_id,
            worker_id=worker_id, lease_seconds=lease_seconds)

    @api.model
    def mark_delivery_sent(self, delivery, provider_message_id, now=None,
                           token=None, expected_owner=None):
        """Mark one delivery as successfully sent."""
        Delivery = self._delivery_model()
        TOKEN = Delivery._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        return Delivery._mark_sent(
            delivery, provider_message_id, now=now, token=TOKEN,
            expected_owner=expected_owner)

    @api.model
    def mark_delivery_failed(self, delivery, error_code, error_message,
                             now=None, token=None, expected_owner=None):
        """Mark one delivery attempt as failed.

        Returns ``True`` when retries remain, ``False`` when terminally
        failed or ownership/state guard failed.
        """
        Delivery = self._delivery_model()
        TOKEN = Delivery._INTERNAL_TOKEN
        return Delivery._mark_failed(
            delivery, error_code, error_message, now=now, token=TOKEN,
            expected_owner=expected_owner)

    @api.model
    def sanitize_provider_error(self, error):
        """Return a safe (code, message) tuple from a provider error."""
        Delivery = self._delivery_model()
        return Delivery._sanitize_provider_error(error)

    # ------------------------------------------------------------------
    # Mock transport (testing only; no live provider calls)
    # ------------------------------------------------------------------

    @api.model
    def _evaluate_push_delivery(self, device_active, device_token_hash,
                                provider_message_id=None):
        """Pure mock-transport evaluation without holding DB locks."""
        if not device_active:
            return False, None
        if not device_token_hash or device_token_hash.startswith('00'):
            return False, None
        pm_id = provider_message_id or 'mock-%s' % device_token_hash[:12]
        return True, pm_id

    @api.model
    def mock_send_push(self, device, title, body,
                       provider_message_id=None, now=None, token=None):
        """Mock APNs push send for testing.  No live provider is called.

        Returns ``(sent, provider_message_id)``.  Deterministically fails
        when the device token hash starts with ``00`` (simulating an invalid
        token) to exercise the invalid-token deactivation path.
        """
        device.ensure_one()
        return self._evaluate_push_delivery(
            device.active, device.device_token_hash,
            provider_message_id=provider_message_id)

    # ------------------------------------------------------------------
    # Booking event integration (transactional outbox)
    # ------------------------------------------------------------------

    @api.model
    def _resolve_push_device(self, customer, preferred_platform=None,
                             device_model=None):
        """Return an active registered device for ``customer``, if any.

        When ``preferred_platform`` is a supported mobile platform, prefer an
        active device matching that platform; otherwise fall back to the most
        recently used active device with a supported platform.
        """
        # T1.9 defect fix (same class as notification dedup search):
        # appointment.device has no ACL rows by design (token-encrypted,
        # internal-service only), so resolution runs elevated. Both
        # searches stay scoped to the single validated customer, active
        # devices and supported platforms; the result is used only to
        # pick a delivery provider/device inside this trusted service.
        Device = (device_model or self._device_model()).sudo()
        supported = tuple(PLATFORM_PUSH_PROVIDERS)
        if preferred_platform in PLATFORM_PUSH_PROVIDERS:
            device = Device.search([
                ('customer_id', '=', customer.id),
                ('active', '=', True),
                ('platform', '=', preferred_platform),
            ], order='last_used_at desc, id desc', limit=1)
            if device:
                return device
        return Device.search([
            ('customer_id', '=', customer.id),
            ('active', '=', True),
            ('platform', 'in', supported),
        ], order='last_used_at desc, id desc', limit=1)

    @api.model
    def _resolve_push_provider(self, customer, booking=None):
        """Map the customer's registered active device platform to a provider.

        Returns ``'fcm'`` for Android, ``'apns'`` for iOS, or ``None`` when no
        active supported device is registered (safe no-device behavior).
        """
        preferred = None
        if booking is not None and booking.booking_source in PLATFORM_PUSH_PROVIDERS:
            preferred = booking.booking_source
        device = self._resolve_push_device(
            customer, preferred_platform=preferred)
        if not device:
            return None
        return PLATFORM_PUSH_PROVIDERS.get(device.platform)

    @api.model
    def _event_key(self, prefix, booking_id):
        """Build a stable deduplication key for a booking event."""
        return '%s|%s' % (prefix, booking_id)

    @api.model
    def notify_booking_created(self, booking, now=None, token=None):
        """Create a booking-created notification and pending deliveries.

        Called within the booking creation transaction.  If the booking
        transaction rolls back, this notification also rolls back.
        """
        Notification = self._notification_model()
        TOKEN = Notification._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        customer = booking.customer_id
        notification, _created = Notification._create_notification(
            customer, 'booking_created',
            _('Booking Created'),
            _('Your appointment %(booking)s has been created.',
              booking=booking.name),
            booking=booking, business=booking.business_id,
            event_key=self._event_key('booking_created', booking.id),
            now=now, token=TOKEN)
        self._create_event_deliveries(
            notification, customer, booking=booking, now=now, token=TOKEN)
        return notification

    @api.model
    def notify_booking_confirmed(self, booking, now=None, token=None):
        """Create a booking-confirmed notification and pending deliveries."""
        Notification = self._notification_model()
        TOKEN = Notification._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        customer = booking.customer_id
        notification, _created = Notification._create_notification(
            customer, 'booking_confirmed',
            _('Booking Confirmed'),
            _('Your appointment %(booking)s on %(date)s is confirmed.',
              booking=booking.name,
              date=fields.Date.to_string(booking.appointment_date)),
            booking=booking, business=booking.business_id,
            event_key=self._event_key('booking_confirmed', booking.id),
            now=now, token=TOKEN)
        self._create_event_deliveries(
            notification, customer, booking=booking, now=now, token=TOKEN)
        return notification

    @api.model
    def notify_booking_rescheduled(self, booking, now=None, token=None):
        """Create a booking-rescheduled notification and pending deliveries."""
        Notification = self._notification_model()
        TOKEN = Notification._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        customer = booking.customer_id
        notification, _created = Notification._create_notification(
            customer, 'rescheduled',
            _('Booking Rescheduled'),
            _('Your appointment %(booking)s has been rescheduled to %(date)s %(time)s.',
              booking=booking.name,
              date=fields.Date.to_string(booking.appointment_date),
              time=fields.Datetime.to_string(
                  booking.start_datetime).split(' ')[1]),
            booking=booking, business=booking.business_id,
            event_key=self._event_key('rescheduled', booking.id),
            now=now, token=TOKEN)
        self._create_event_deliveries(
            notification, customer, booking=booking, now=now, token=TOKEN)
        return notification

    @api.model
    def notify_booking_cancelled(self, booking, now=None, token=None):
        """Create a booking-cancelled notification and pending deliveries."""
        Notification = self._notification_model()
        TOKEN = Notification._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        customer = booking.customer_id
        notification, _created = Notification._create_notification(
            customer, 'cancelled',
            _('Booking Cancelled'),
            _('Your appointment %(booking)s on %(date)s has been cancelled.',
              booking=booking.name,
              date=fields.Date.to_string(booking.appointment_date)),
            booking=booking, business=booking.business_id,
            event_key=self._event_key('cancelled', booking.id),
            now=now, token=TOKEN)
        self._create_event_deliveries(
            notification, customer, booking=booking, now=now, token=TOKEN)
        return notification

    @api.model
    def notify_booking_rejected(self, booking, now=None, token=None):
        """Create a booking-rejected notification and pending deliveries."""
        Notification = self._notification_model()
        TOKEN = Notification._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        customer = booking.customer_id
        notification, _created = Notification._create_notification(
            customer, 'booking_rejected',
            _('Booking Rejected'),
            _('Your appointment %(booking)s on %(date)s has been rejected.',
              booking=booking.name,
              date=fields.Date.to_string(booking.appointment_date)),
            booking=booking, business=booking.business_id,
            event_key=self._event_key('booking_rejected', booking.id),
            now=now, token=TOKEN)
        self._create_event_deliveries(
            notification, customer, booking=booking, now=now, token=TOKEN)
        return notification

    @api.model
    def notify_booking_completed(self, booking, now=None, token=None):
        """Create a booking-completed notification and pending deliveries."""
        Notification = self._notification_model()
        TOKEN = Notification._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        customer = booking.customer_id
        notification, _created = Notification._create_notification(
            customer, 'completed',
            _('Appointment Completed'),
            _('Your appointment %(booking)s on %(date)s has been completed.',
              booking=booking.name,
              date=fields.Date.to_string(booking.appointment_date)),
            booking=booking, business=booking.business_id,
            event_key=self._event_key('completed', booking.id),
            now=now, token=TOKEN)
        self._create_event_deliveries(
            notification, customer, booking=booking, now=now, token=TOKEN)
        return notification

    @api.model
    def notify_payment_successful(self, booking, now=None, token=None):
        """Create a payment-successful notification and pending deliveries."""
        Notification = self._notification_model()
        TOKEN = Notification._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        customer = booking.customer_id
        notification, _created = Notification._create_notification(
            customer, 'payment_successful',
            _('Payment Successful'),
            _('Payment for your appointment %(booking)s has been confirmed.',
              booking=booking.name),
            booking=booking, business=booking.business_id,
            event_key=self._event_key('payment_successful', booking.id),
            now=now, token=TOKEN)
        self._create_event_deliveries(
            notification, customer, booking=booking, now=now, token=TOKEN)
        return notification

    @api.model
    def notify_payment_failed(self, booking, now=None, token=None):
        """Create a payment-failed notification and pending deliveries."""
        Notification = self._notification_model()
        TOKEN = Notification._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        customer = booking.customer_id
        notification, _created = Notification._create_notification(
            customer, 'payment_failed',
            _('Payment Failed'),
            _('Payment for your appointment %(booking)s could not be completed.',
              booking=booking.name),
            booking=booking, business=booking.business_id,
            event_key=self._event_key('payment_failed', booking.id),
            now=now, token=TOKEN)
        self._create_event_deliveries(
            notification, customer, booking=booking, now=now, token=TOKEN)
        return notification

    # ------------------------------------------------------------------
    # Reminder processing
    # ------------------------------------------------------------------

    @api.model
    def process_reminders(self, now=None, token=None):
        """Process due reminders for confirmed/pending bookings.

        Finds bookings whose appointment_date minus the reminder offset is
        now or earlier, creates reminder notifications (deduplicated), and
        creates pending delivery records.  Never modifies booking lifecycle
        status.

        Reminder offsets (hours before appointment) are read from the global
        configuration parameter ``knk_appointment_booking.reminder_offset_hours``
        (default ``24,2,0.5``).
        """
        Notification = self._notification_model()
        Delivery = self._delivery_model()
        TOKEN = Notification._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())

        offsets = self._get_reminder_offsets()

        Booking = self.env['appointment.booking']
        bookings = Booking.search([
            ('booking_status', 'in', ('confirmed', 'pending_confirmation')),
        ])
        created = 0
        for booking in bookings:
            if not booking.appointment_date:
                continue
            # Only remind for future appointments. ``start_datetime``
            # is stored as a UTC instant; reminder offsets are elapsed
            # hours before that instant, and ``now`` is UTC-naive (the
            # cron passes fields.Datetime.now()). The business-local
            # appointment_date is display/check data only.
            appt_dt = fields.Datetime.to_datetime(booking.start_datetime)
            if appt_dt <= now:
                continue
            for offset_hours in offsets:
                reminder_at = appt_dt - timedelta(hours=offset_hours)
                if reminder_at <= now:
                    event_key = 'reminder|%d|%s' % (
                        booking.id, offset_hours)
                    notification, _created = Notification._create_notification(
                        booking.customer_id, 'reminder',
                        _('Appointment Reminder'),
                        _('Your appointment %(booking)s is in %(hours)s hour(s).',
                          booking=booking.name,
                          hours=int(offset_hours)
                          if offset_hours == int(offset_hours) else offset_hours),
                        booking=booking, business=booking.business_id,
                        event_key=event_key,
                        scheduled_datetime=reminder_at, now=now, token=TOKEN)
                    # T3.5: create deduped pending delivery rows gated on
                    # reminder_at so reminders are never processed early.
                    self._create_event_deliveries(
                        notification, booking.customer_id, booking=booking,
                        now=now, token=TOKEN, next_retry_at=reminder_at)
                    if _created:
                        created += 1
        return created

    @api.model
    def _process_one_in_current_tx(self, now, worker_id=None,
                                   lease_seconds=None, delivery_id=None):
        """Claim and finalize one delivery within the caller's transaction.

        Used inside single-transaction tests where fixtures are uncommitted
        on ``self.env.cr``.  Still exercises ``_claim_pending_delivery``
        (``processing`` + lease) and ``expected_owner`` verification.
        """
        Delivery = self._delivery_model()
        TOKEN = Delivery._INTERNAL_TOKEN
        Device = self._device_model()
        delivery = Delivery._claim_pending_delivery(
            now=now, token=TOKEN, delivery_id=delivery_id,
            worker_id=worker_id, lease_seconds=lease_seconds)
        if not delivery:
            return False

        owner = delivery.claimed_by
        notification = delivery.notification_id
        exclusion_code = self._reminder_exclusion_code(notification)
        if exclusion_code:
            Delivery._mark_failed_with_status(
                delivery, exclusion_code,
                _('Reminder skipped because booking is cancelled or rejected.'),
                now=now, token=TOKEN, expected_owner=owner,
                force_terminal=True)
            return delivery.id

        device = None
        if delivery.channel == 'push':
            preferred = PROVIDER_PUSH_PLATFORMS.get(delivery.provider)
            device = self._resolve_push_device(
                notification.customer_id, preferred_platform=preferred,
                device_model=Device)

        try:
            if delivery.channel == 'email':
                booking = notification.sudo().booking_id
                business = notification.sudo().business_id
                email_to = self._recipient_email(
                    notification.customer_id, booking=booking)
                if not email_to:
                    Delivery._mark_failed_with_status(
                        delivery, 'missing_email',
                        _('Customer email address is unavailable.'),
                        now=now, token=TOKEN, expected_owner=owner,
                        force_terminal=True)
                else:
                    email_from = (
                        (business.sudo().email or '').strip() or None
                        if business else None)
                    mail_rec = self._queue_email_record(
                        self.env, notification.title, notification.body,
                        email_to, email_from=email_from)
                    applied = self.mark_delivery_sent(
                        delivery, 'mail-%s' % mail_rec.id, now=now,
                        token=TOKEN, expected_owner=owner)
                    if applied and not notification.sent_at:
                        notification._write_internal({
                            'sent_at': now,
                        }, token=notification._INTERNAL_TOKEN)
            elif delivery.channel == 'push' and device:
                sent, pm_id = self.mock_send_push(
                    device, notification.title, notification.body,
                    provider_message_id=delivery.provider_message_id,
                    now=now, token=TOKEN)
                if sent:
                    applied = self.mark_delivery_sent(
                        delivery, pm_id, now=now, token=TOKEN,
                        expected_owner=owner)
                    if applied and not notification.sent_at:
                        notification._write_internal({
                            'sent_at': now,
                        }, token=notification._INTERNAL_TOKEN)
                else:
                    applied, _retries = Delivery._mark_failed_with_status(
                        delivery, 'invalid_token', _('Invalid push token.'),
                        now=now, token=TOKEN, expected_owner=owner)
                    if applied and device.device_token_hash.startswith('00'):
                        device._write_internal({
                            'active': False,
                            'revoked_at': now,
                            'revoke_reason': 'invalid_token',
                        }, token=Device._INTERNAL_TOKEN)
            else:
                applied = self.mark_delivery_sent(
                    delivery, 'in-app-%s' % delivery.id, now=now, token=TOKEN,
                    expected_owner=owner)
                if applied and not notification.sent_at:
                    notification._write_internal({
                        'sent_at': now,
                    }, token=notification._INTERNAL_TOKEN)
        except Exception:
            code, message = self.sanitize_provider_error(None)
            Delivery._mark_failed_with_status(
                delivery, code, message, now=now, token=TOKEN,
                expected_owner=owner)
        return delivery.id

    @api.model
    def _process_one_detached(self, now, worker_id=None, lease_seconds=None):
        """Two-phase claim -> transport -> finalize across detached cursors.

        Phase 1 claims and commits the ``processing`` lease so no DB row lock
        is held during provider I/O.  Phase 2 executes transport outside any
        DB transaction.  Phase 3 opens a fresh cursor and finalizes only if
        ``claimed_by`` still matches ``owner``.
        """
        registry = self.env.registry
        uid = self.env.uid

        # Phase 1: Claim and commit lease.
        payload = None
        with registry.cursor() as cr_claim:
            env_claim = api.Environment(cr_claim, uid, {})
            Delivery = env_claim['appointment.notification.delivery']
            Device = env_claim['appointment.device']
            delivery = Delivery._claim_pending_delivery(
                now=now, token=Delivery._INTERNAL_TOKEN,
                worker_id=worker_id, lease_seconds=lease_seconds)
            if not delivery:
                return False
            notification = delivery.notification_id
            exclusion_code = self._reminder_exclusion_code(notification)
            device_id = None
            device_active = False
            device_hash = None
            email_to = None
            email_from = None
            if not exclusion_code and delivery.channel == 'push':
                preferred = PROVIDER_PUSH_PLATFORMS.get(delivery.provider)
                device = self._resolve_push_device(
                    notification.customer_id, preferred_platform=preferred,
                    device_model=Device)
                if device:
                    device_id = device.id
                    device_active = bool(device.active)
                    device_hash = device.device_token_hash
            elif not exclusion_code and delivery.channel == 'email':
                booking = notification.sudo().booking_id
                business = notification.sudo().business_id
                email_to = self._recipient_email(
                    notification.customer_id, booking=booking)
                email_from = (
                    (business.sudo().email or '').strip() or None
                    if business else None)
            payload = {
                'delivery_id': delivery.id,
                'owner': delivery.claimed_by,
                'channel': delivery.channel,
                'provider_message_id': delivery.provider_message_id,
                'notification_id': notification.id,
                'title': notification.title,
                'body': notification.body,
                'exclusion_code': exclusion_code,
                'email_to': email_to,
                'email_from': email_from,
                'device_id': device_id,
                'device_active': device_active,
                'device_hash': device_hash,
            }
            cr_claim.commit()

        # Phase 2: Transport outside any DB lock/transaction.
        try:
            if payload['exclusion_code']:
                outcome = (
                    'failed_terminal', payload['exclusion_code'],
                    _('Reminder skipped because booking is cancelled or rejected.'))
            elif payload['channel'] == 'email':
                if not payload['email_to']:
                    outcome = (
                        'failed_terminal', 'missing_email',
                        _('Customer email address is unavailable.'))
                else:
                    outcome = ('queue_email', None)
            elif payload['channel'] == 'push' and payload['device_id']:
                sent, pm_id = self._evaluate_push_delivery(
                    payload['device_active'], payload['device_hash'],
                    provider_message_id=payload['provider_message_id'])
                outcome = ('sent', pm_id) if sent else (
                    'failed', 'invalid_token', _('Invalid push token.'))
            else:
                outcome = ('sent', 'in-app-%s' % payload['delivery_id'])
        except Exception:
            code, message = self.sanitize_provider_error(None)
            outcome = ('failed', code, message)

        # Phase 3: Finalize in a fresh cursor with ownership verification.
        with registry.cursor() as cr_fin:
            env_fin = api.Environment(cr_fin, uid, {})
            Delivery = env_fin['appointment.notification.delivery']
            Notification = env_fin['appointment.notification']
            Device = env_fin['appointment.device']
            delivery = Delivery.browse(payload['delivery_id'])
            notification = Notification.browse(payload['notification_id'])
            if outcome[0] == 'queue_email':
                try:
                    mail_rec = self._queue_email_record(
                        env_fin, payload['title'], payload['body'],
                        payload['email_to'], email_from=payload['email_from'])
                    applied = Delivery._mark_sent(
                        delivery, 'mail-%s' % mail_rec.id, now=now,
                        token=Delivery._INTERNAL_TOKEN,
                        expected_owner=payload['owner'])
                    if not applied:
                        mail_rec.unlink()
                    elif notification.exists() and not notification.sent_at:
                        notification._write_internal({
                            'sent_at': now,
                        }, token=Notification._INTERNAL_TOKEN)
                except Exception:
                    cr_fin.rollback()
                    code, message = self.sanitize_provider_error(None)
                    Delivery._mark_failed_with_status(
                        delivery, code, message, now=now,
                        token=Delivery._INTERNAL_TOKEN,
                        expected_owner=payload['owner'])
            elif outcome[0] == 'sent':
                applied = Delivery._mark_sent(
                    delivery, outcome[1], now=now,
                    token=Delivery._INTERNAL_TOKEN,
                    expected_owner=payload['owner'])
                if applied and notification.exists() and not notification.sent_at:
                    notification._write_internal({
                        'sent_at': now,
                    }, token=Notification._INTERNAL_TOKEN)
            elif outcome[0] == 'failed_terminal':
                Delivery._mark_failed_with_status(
                    delivery, outcome[1], outcome[2], now=now,
                    token=Delivery._INTERNAL_TOKEN,
                    expected_owner=payload['owner'],
                    force_terminal=True)
            else:
                applied, _retries = Delivery._mark_failed_with_status(
                    delivery, outcome[1], outcome[2], now=now,
                    token=Delivery._INTERNAL_TOKEN,
                    expected_owner=payload['owner'])
                if applied and payload['device_id'] and (
                        payload['device_hash'] or '').startswith('00'):
                    device = Device.browse(payload['device_id'])
                    if device.exists():
                        device._write_internal({
                            'active': False,
                            'revoked_at': now,
                            'revoke_reason': 'invalid_token',
                        }, token=Device._INTERNAL_TOKEN)
            cr_fin.commit()

        return payload['delivery_id']

    @api.model
    def process_due_deliveries(self, now=None, token=None, batch_size=None,
                               worker_id=None, lease_seconds=None,
                               use_independent_tx=None):
        """Claim and process a bounded batch of due pending/expired deliveries.

        Uses two-phase detached transactions outside test mode (or when
        ``use_independent_tx=True``) so DB locks are never held across
        transport calls.  Inside uncommitted test transactions
        (``config['test_enable']`` with ``use_independent_tx`` unset), runs in
        the caller's transaction while still enforcing ``processing`` leases
        and ``expected_owner`` finalization guards.
        """
        Delivery = self._delivery_model()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        limit = max(1, min(int(
            self.DEFAULT_DELIVERY_BATCH_SIZE
            if batch_size is None else batch_size), 100))
        detached = (
            (not config['test_enable'])
            if use_independent_tx is None else bool(use_independent_tx)
        )

        processed_ids = []
        for _ in range(limit):
            if detached:
                did = self._process_one_detached(
                    now, worker_id=worker_id, lease_seconds=lease_seconds)
            else:
                did = self._process_one_in_current_tx(
                    now, worker_id=worker_id, lease_seconds=lease_seconds)
            if not did:
                break
            processed_ids.append(did)
        return Delivery.browse(processed_ids)
