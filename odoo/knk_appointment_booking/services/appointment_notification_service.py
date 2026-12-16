# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Customer notification service layer.

Orchestrates the private ``appointment.notification`` and
``appointment.notification.delivery`` models.  Controllers delegate to this
service; callers must not invoke the underlying model's private methods
directly.

Security properties:

* customer identity is always an Odoo ``res.partner`` resolved server-side;
  no client-supplied identifier is accepted;
* only the notification service (internal token) mutates notification and
  delivery rows; the models block generic ORM mutation;
* notification rows are preserved as audit evidence; no post-expiry
  retention period has been approved and no automatic deletion is enabled;
* notification content may contain PII and is never logged in plaintext or
  exposed to another customer.
"""

from odoo import api, fields, models

from ..models.appointment_notification_delivery import (
    AppointmentNotificationDelivery)


class AppointmentNotificationService(models.AbstractModel):
    _name = 'appointment.notification.service'
    _description = 'Appointment Notification Service'

    @api.model
    def _notification_model(self):
        return self.env['appointment.notification']

    @api.model
    def _delivery_model(self):
        return self.env['appointment.notification.delivery']

    # ------------------------------------------------------------------
    # Creation with deduplication
    # ------------------------------------------------------------------

    @api.model
    def create_notification(self, customer, notification_type, title, body,
                            booking=None, business=None, event_key=None,
                            scheduled_datetime=None, now=None, token=None):
        """Create one in-app notification with deduplication.

        Returns ``(notification, created)``.  Duplicate event processing
        (same ``event_key``) is idempotent and returns the existing row.

        ``event_key`` must be stable for the logical business event, e.g.
        ``booking_created|<booking_id>``.
        """
        Notification = self._notification_model()
        TOKEN = Notification._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        return Notification._create_notification(
            customer, notification_type, title, body,
            booking=booking, business=business, event_key=event_key,
            scheduled_datetime=scheduled_datetime, now=now, token=TOKEN)

    # ------------------------------------------------------------------
    # Listing and detail
    # ------------------------------------------------------------------

    @api.model
    def list_notifications(self, customer, unread_only=False,
                           limit=None, offset=None, now=None, token=None):
        """Return paginated notifications for one customer.

        Returns ``(notifications, total)``.  Stable newest-first ordering.
        """
        Notification = self._notification_model()
        TOKEN = Notification._INTERNAL_TOKEN
        domain = [('customer_id', '=', customer.id)]
        if unread_only:
            domain.append(('is_read', '=', False))
        notifications = Notification.search(
            domain, order='created_at desc, id desc',
            limit=limit, offset=offset)
        total = Notification.search_count(domain)
        return notifications, total

    @api.model
    def get_notification(self, customer, notification_id, token=None):
        """Return one notification owned by the customer, or empty recordset.

        Raises no error for missing/not-owned; callers map to 404.
        """
        Notification = self._notification_model()
        TOKEN = Notification._INTERNAL_TOKEN
        notification = Notification.browse(int(notification_id))
        if not notification.exists() or notification.customer_id != customer:
            return self.env['appointment.notification']
        return notification

    # ------------------------------------------------------------------
    # Read/unread
    # ------------------------------------------------------------------

    @api.model
    def mark_read(self, customer, notification_id, now=None, token=None):
        """Mark one owned notification as read.  Idempotent.

        Returns the notification record or empty recordset if not owned.
        Marking read does not alter delivery state.
        """
        Notification = self._notification_model()
        TOKEN = Notification._INTERNAL_TOKEN
        notification = self.get_notification(customer, notification_id,
                                             token=TOKEN)
        if not notification:
            return self.env['appointment.notification']
        return Notification._mark_read(notification, now=now, token=TOKEN)

    @api.model
    def mark_all_read(self, customer, now=None, token=None):
        """Mark all of one customer's unread notifications as read.

        Idempotent.  Only affects the authenticated customer's
        notifications.
        """
        Notification = self._notification_model()
        TOKEN = Notification._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        return Notification._mark_all_read(customer, now=now, token=TOKEN)

    # ------------------------------------------------------------------
    # Delivery records
    # ------------------------------------------------------------------

    @api.model
    def create_delivery(self, notification, channel, provider=None,
                        provider_message_id=None, now=None, token=None):
        """Create one pending delivery record.

        Duplicate delivery records for the same
        (notification, channel, provider_message_id) are not created.
        """
        Delivery = self._delivery_model()
        TOKEN = Delivery._INTERNAL_TOKEN
        return Delivery._create_delivery(
            notification, channel, provider=provider,
            provider_message_id=provider_message_id, now=now, token=TOKEN)

    @api.model
    def claim_pending_delivery(self, now=None, token=None, delivery_id=None,
                               worker_id=None, lease_seconds=None):
        """Atomically claim one pending or stale-lease delivery.

        Uses ``FOR UPDATE SKIP LOCKED`` so concurrent workers never claim the
        same delivery.  Returns the delivery record or empty recordset.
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
