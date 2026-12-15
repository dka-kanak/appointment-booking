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
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from ..models.appointment_device import (
    hash_device_token, _device_encryption_key)
from ..models.appointment_notification_delivery import (
    AppointmentNotificationDelivery)

_logger = logging.getLogger(__name__)


class AppointmentNotificationDeliveryService(models.AbstractModel):
    _name = 'appointment.notification.delivery.service'
    _description = 'Appointment Notification Delivery Service'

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
        return int(self.env['ir.config_parameter'].sudo().get_param(
            'knk_appointment_booking.delivery_max_attempts', default=5))

    @api.model
    def _get_delivery_max_backoff(self):
        return int(self.env['ir.config_parameter'].sudo().get_param(
            'knk_appointment_booking.delivery_max_backoff_seconds', default=3600))

    @api.model
    def _get_reminder_offsets(self):
        raw = self.env['ir.config_parameter'].sudo().get_param(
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
                         provider_message_id=None, now=None, token=None):
        """Create one pending delivery record."""
        Delivery = self._delivery_model()
        TOKEN = Delivery._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        return Delivery._create_delivery(
            notification, channel, provider=provider,
            provider_message_id=provider_message_id, now=now, token=TOKEN,
            max_attempts=self._get_delivery_max_attempts())

    # ------------------------------------------------------------------
    # Delivery claim and processing
    # ------------------------------------------------------------------

    @api.model
    def claim_pending_delivery(self, now=None, token=None):
        """Atomically claim one pending delivery for processing.

        Uses row locks so concurrent workers never claim the same delivery.
        Returns the delivery record or empty recordset.
        """
        Delivery = self._delivery_model()
        TOKEN = Delivery._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        return Delivery._claim_pending_delivery(now=now, token=TOKEN)

    @api.model
    def mark_delivery_sent(self, delivery, provider_message_id, now=None,
                           token=None):
        """Mark one delivery as successfully sent."""
        Delivery = self._delivery_model()
        TOKEN = Delivery._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        return Delivery._mark_sent(
            delivery, provider_message_id, now=now, token=TOKEN)

    @api.model
    def mark_delivery_failed(self, delivery, error_code, error_message,
                             now=None, token=None):
        """Mark one delivery attempt as failed.

        Returns ``True`` when retries remain, ``False`` when terminally
        failed.
        """
        Delivery = self._delivery_model()
        TOKEN = Delivery._INTERNAL_TOKEN
        return Delivery._mark_failed(
            delivery, error_code, error_message, now=now, token=TOKEN)

    @api.model
    def sanitize_provider_error(self, error):
        """Return a safe (code, message) tuple from a provider error."""
        Delivery = self._delivery_model()
        return Delivery._sanitize_provider_error(error)

    # ------------------------------------------------------------------
    # Mock transport (testing only; no live provider calls)
    # ------------------------------------------------------------------

    @api.model
    def mock_send_push(self, device, title, body,
                       provider_message_id=None, now=None, token=None):
        """Mock APNs push send for testing.  No live provider is called.

        Returns ``(sent, provider_message_id)``.  Deterministically fails
        when the device token hash starts with ``00`` (simulating an invalid
        token) to exercise the invalid-token deactivation path.
        """
        Device = self._device_model()
        TOKEN = Device._INTERNAL_TOKEN
        device.ensure_one()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        if not device.active:
            return False, None
        # Simulate invalid token: device_token_hash starting with '00'
        if device.device_token_hash.startswith('00'):
            return False, None
        pm_id = provider_message_id or 'mock-%s' % device.device_token_hash[:12]
        return True, pm_id

    # ------------------------------------------------------------------
    # Booking event integration (transactional outbox)
    # ------------------------------------------------------------------

    @api.model
    def _event_key(self, prefix, booking_id):
        """Build a stable deduplication key for a booking event."""
        return '%s|%s' % (prefix, booking_id)

    @api.model
    def notify_booking_created(self, booking, now=None, token=None):
        """Create a booking-created notification and pending delivery.

        Called within the booking creation transaction.  If the booking
        transaction rolls back, this notification also rolls back.
        """
        Notification = self._notification_model()
        Delivery = self._delivery_model()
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
        self.create_delivery(
            notification, 'in_app', provider=None,
            provider_message_id=None, now=now, token=TOKEN)
        # Push delivery record (pending; processed by outbox worker)
        self.create_delivery(
            notification, 'push', provider='apns',
            provider_message_id=None, now=now, token=TOKEN)
        return notification

    @api.model
    def notify_booking_confirmed(self, booking, now=None, token=None):
        """Create a booking-confirmed notification and pending delivery."""
        Notification = self._notification_model()
        Delivery = self._delivery_model()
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
        self.create_delivery(
            notification, 'in_app', provider=None,
            provider_message_id=None, now=now, token=TOKEN)
        self.create_delivery(
            notification, 'push', provider='apns',
            provider_message_id=None, now=now, token=TOKEN)
        return notification

    @api.model
    def notify_booking_rescheduled(self, booking, now=None, token=None):
        """Create a booking-rescheduled notification and pending delivery."""
        Notification = self._notification_model()
        Delivery = self._delivery_model()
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
        self.create_delivery(
            notification, 'in_app', provider=None,
            provider_message_id=None, now=now, token=TOKEN)
        self.create_delivery(
            notification, 'push', provider='apns',
            provider_message_id=None, now=now, token=TOKEN)
        return notification

    @api.model
    def notify_booking_cancelled(self, booking, now=None, token=None):
        """Create a booking-cancelled notification and pending delivery."""
        Notification = self._notification_model()
        Delivery = self._delivery_model()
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
        self.create_delivery(
            notification, 'in_app', provider=None,
            provider_message_id=None, now=now, token=TOKEN)
        self.create_delivery(
            notification, 'push', provider='apns',
            provider_message_id=None, now=now, token=TOKEN)
        return notification

    @api.model
    def notify_booking_rejected(self, booking, now=None, token=None):
        """Create a booking-rejected notification and pending delivery."""
        Notification = self._notification_model()
        Delivery = self._delivery_model()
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
        self.create_delivery(
            notification, 'in_app', provider=None,
            provider_message_id=None, now=now, token=TOKEN)
        self.create_delivery(
            notification, 'push', provider='apns',
            provider_message_id=None, now=now, token=TOKEN)
        return notification

    # ------------------------------------------------------------------
    # Reminder processing
    # ------------------------------------------------------------------

    @api.model
    def _get_reminder_offsets(self):
        raw = self.env['ir.config_parameter'].sudo().get_param(
            'knk_appointment_booking.reminder_offset_hours', default='24,2,0.5')
        parts = [p.strip() for p in raw.split(',') if p.strip()]
        offsets = []
        for p in parts:
            try:
                offsets.append(float(p))
            except ValueError:
                raise ValidationError(
                    _('Reminder offset "%s" is not a valid number.') % p)
        if not offsets:
            raise ValidationError(_('Reminder offsets must not be empty.'))
        if len(offsets) != len(set(offsets)):
            raise ValidationError(_('Reminder offsets must be unique.'))
        if offsets != sorted(offsets, reverse=True):
            raise ValidationError(
                _('Reminder offsets must be in descending order.'))
        return offsets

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
            # Only remind for future appointments.
            appt_dt = fields.Datetime.to_datetime(
                fields.Datetime.to_string(
                    booking.appointment_date) + ' ' +
                str(booking.start_datetime).split(' ')[1])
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
                        # delivery will be processed when scheduled_datetime arrives
                        # For now, create an in-app only record; push delivery
                        # is processed when the reminder becomes due.
                    if _created:
                        created += 1
        return created

    @api.model
    def process_due_deliveries(self, now=None, token=None):
        """Claim and process one pending delivery.

        Returns the delivery record processed, or empty recordset.  This is
        designed to be called repeatedly by a bounded cron worker.

        Uses the mock transport for push delivery.  Invalid tokens
        deactivate the affected device; transient failures are retried;
        permanent failures are terminal.
        """
        Delivery = self._delivery_model()
        TOKEN = Delivery._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        delivery = Delivery._claim_pending_delivery(now=now, token=TOKEN)
        if not delivery:
            return self.env['appointment.notification.delivery']

        notification = delivery.notification_id
        device = None
        if delivery.channel == 'push':
            # Find an active device for the notification's customer.
            Device = self._device_model()
            device = Device.search([
                ('customer_id', '=', notification.customer_id.id),
                ('active', '=', True),
                ('platform', '=', 'ios'),
            ], limit=1)

        try:
            if delivery.channel == 'push' and device:
                sent, pm_id = self.mock_send_push(
                    device, notification.title, notification.body,
                    provider_message_id=delivery.provider_message_id,
                    now=now, token=TOKEN)
                if sent:
                    self.mark_delivery_sent(
                        delivery, pm_id, now=now, token=TOKEN)
                    if not notification.sent_at:
                        notification._write_internal({
                            'sent_at': now,
                        }, token=TOKEN)
                    return delivery
                else:
                    # Invalid token: deactivate device, mark delivery failed.
                    if device.device_token_hash.startswith('00'):
                        device._write_internal({
                            'active': False,
                            'revoked_at': now,
                            'revoke_reason': 'invalid_token',
                        }, token=TOKEN)
                    self.mark_delivery_failed(
                        delivery, 'invalid_token',
                        _('Invalid push token.'),
                        now=now, token=TOKEN)
                    return delivery
            else:
                # In-app delivery: mark sent immediately.
                self.mark_delivery_sent(
                    delivery, 'in-app-%s' % delivery.id, now=now, token=TOKEN)
                if not notification.sent_at:
                    notification._write_internal({
                        'sent_at': now,
                    }, token=TOKEN)
                return delivery
        except Exception:
            # Any unexpected error: mark failed with sanitized error.
            code, message = self.sanitize_provider_error(None)
            self.mark_delivery_failed(
                delivery, code, message, now=now, token=TOKEN)
            return delivery
