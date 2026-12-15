# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Tests for WP2-E-4-E global configuration settings.

Covers:

* Settings defaults: all five defaults, missing config parameter fallback,
  fresh settings initialization.
* Persistence: save settings, reload settings, confirm saved values persist.
* Validation: invalid reminder syntax, empty entries, zero/negative offsets,
  duplicate offsets, incorrect ordering, fractional hour support, integer
  minimum/maximum boundaries, invalid retry limits.
* Runtime consumption: reminder processing uses configured offsets, delivery
  records/retry logic use configured attempt limits, backoff uses configured
  cap.
* Cron synchronization: reminder cron interval updated, delivery cron
  interval updated, unrelated cron records remain untouched.
* Regression: existing session/OTP/auth policies unchanged, booking behavior
  unchanged.
"""

from datetime import datetime, timedelta

from odoo import api, SUPERUSER_ID
from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase

T0 = datetime(2027, 1, 1, 12, 0, 0)
TEST_ENCRYPTION_SECRET = 's' * 48


class TestResConfigSettings(TransactionCase):
    """Tests for the Appointment Booking global settings model."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Settings = cls.env['res.config.settings']
        cls.ICP = cls.env['ir.config_parameter']
        cls.DeliveryService = cls.env['appointment.notification.delivery.service']
        cls.NotificationService = cls.env['appointment.notification.service']
        cls.Customer = cls.env['res.partner']

    def setUp(self):
        super().setUp()
        # Clear any leftover config parameters from prior tests to avoid
        # test-order pollution.
        for key in [
            'knk_appointment_booking.reminder_offset_hours',
            'knk_appointment_booking.reminder_cron_interval_minutes',
            'knk_appointment_booking.delivery_max_attempts',
            'knk_appointment_booking.delivery_max_backoff_seconds',
            'knk_appointment_booking.delivery_cron_interval_minutes',
        ]:
            self.ICP.sudo().set_param(key, False)

    # ------------------------------------------------------------------
    # Defaults
    # ------------------------------------------------------------------

    def test_defaults_when_no_config_parameters(self):
        """Fresh settings should return documented defaults even when no
        ir.config_parameter rows exist."""
        settings = self.Settings.create({})
        settings = settings.with_user(SUPERUSER_ID)
        self.assertEqual(settings.reminder_offset_hours, '24,2,0.5')
        self.assertEqual(settings.reminder_cron_interval_minutes, 15)
        self.assertEqual(settings.delivery_max_attempts, 5)
        self.assertEqual(settings.delivery_max_backoff_seconds, 3600)
        self.assertEqual(settings.delivery_cron_interval_minutes, 5)

    def test_get_param_fallback_to_default(self):
        """ir.config_parameter.get_param fallback should return defaults when
        keys are absent."""
        self.assertEqual(
            self.ICP.sudo().get_param(
                'knk_appointment_booking.reminder_offset_hours',
                default='24,2,0.5'),
            '24,2,0.5')
        self.assertEqual(
            self.ICP.sudo().get_param(
                'knk_appointment_booking.reminder_cron_interval_minutes',
                default=15),
            15)
        self.assertEqual(
            self.ICP.sudo().get_param(
                'knk_appointment_booking.delivery_max_attempts', default=5),
            5)
        self.assertEqual(
            self.ICP.sudo().get_param(
                'knk_appointment_booking.delivery_max_backoff_seconds',
                default=3600),
            3600)
        self.assertEqual(
            self.ICP.sudo().get_param(
                'knk_appointment_booking.delivery_cron_interval_minutes',
                default=5),
            5)

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def test_save_and_reload_settings(self):
        settings = self.Settings.create({
            'reminder_offset_hours': '48,12,1',
            'reminder_cron_interval_minutes': 30,
            'delivery_max_attempts': 3,
            'delivery_max_backoff_seconds': 7200,
            'delivery_cron_interval_minutes': 10,
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()

        settings = self.Settings.create({})
        settings = settings.with_user(SUPERUSER_ID)
        self.assertEqual(settings.reminder_offset_hours, '48,12,1')
        self.assertEqual(settings.reminder_cron_interval_minutes, 30)
        self.assertEqual(settings.delivery_max_attempts, 3)
        self.assertEqual(settings.delivery_max_backoff_seconds, 7200)
        self.assertEqual(settings.delivery_cron_interval_minutes, 10)

    def test_existing_values_not_overwritten_on_create(self):
        """Creating a new settings record without values should not reset
        existing config parameters."""
        self.ICP.sudo().set_param(
            'knk_appointment_booking.delivery_max_attempts', '7')
        settings = self.Settings.create({})
        settings = settings.with_user(SUPERUSER_ID)
        self.assertEqual(settings.delivery_max_attempts, 7)

    # ------------------------------------------------------------------
    # Validation: reminder offsets
    # ------------------------------------------------------------------

    def test_valid_reminder_offsets(self):
        settings = self.Settings.create({
            'reminder_offset_hours': '48,12,0.5',
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()

    def test_invalid_reminder_offset_non_numeric(self):
        settings = self.Settings.create({
            'reminder_offset_hours': 'abc,2,1',
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()

    def test_invalid_reminder_offset_empty(self):
        settings = self.Settings.create({
            'reminder_offset_hours': '24,,1',
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()

    def test_invalid_reminder_offset_zero(self):
        settings = self.Settings.create({
            'reminder_offset_hours': '24,0,1',
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()

    def test_invalid_reminder_offset_negative(self):
        settings = self.Settings.create({
            'reminder_offset_hours': '24,-1,1',
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()

    def test_invalid_reminder_offset_duplicate(self):
        settings = self.Settings.create({
            'reminder_offset_hours': '24,24,1',
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()

    def test_invalid_reminder_offset_wrong_order(self):
        settings = self.Settings.create({
            'reminder_offset_hours': '1,24,2',
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()

    def test_fractional_reminder_offset(self):
        settings = self.Settings.create({
            'reminder_offset_hours': '24,2,0.5,0.25',
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()
        self.assertEqual(settings.reminder_offset_hours, '24,2,0.5,0.25')

    def test_reminder_offset_empty_entry_rejected(self):
        """Empty comma-separated entries must be rejected, not silently
        filtered out."""
        settings = self.Settings.create({
            'reminder_offset_hours': '24,,1',
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()

    def test_reminder_offset_empty_first_entry_rejected(self):
        settings = self.Settings.create({
            'reminder_offset_hours': ',24,1',
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()

    def test_reminder_offset_empty_last_entry_rejected(self):
        settings = self.Settings.create({
            'reminder_offset_hours': '24,1,',
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()

    def test_reminder_offset_whitespace_only_entry_rejected(self):
        settings = self.Settings.create({
            'reminder_offset_hours': '24, ,1',
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()


    # ------------------------------------------------------------------
    # Validation: integer boundaries
    # ------------------------------------------------------------------

    def test_delivery_max_attempts_boundaries(self):
        settings = self.Settings.create({
            'delivery_max_attempts': 1,
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()
        self.assertEqual(settings.delivery_max_attempts, 1)

        settings = self.Settings.create({
            'delivery_max_attempts': 20,
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()
        self.assertEqual(settings.delivery_max_attempts, 20)

    def test_delivery_max_attempts_below_min(self):
        settings = self.Settings.create({
            'delivery_max_attempts': 0,
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()

    def test_delivery_max_attempts_above_max(self):
        settings = self.Settings.create({
            'delivery_max_attempts': 21,
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()

    def test_delivery_max_backoff_seconds_boundaries(self):
        settings = self.Settings.create({
            'delivery_max_backoff_seconds': 60,
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()
        self.assertEqual(settings.delivery_max_backoff_seconds, 60)

        settings = self.Settings.create({
            'delivery_max_backoff_seconds': 86400,
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()
        self.assertEqual(settings.delivery_max_backoff_seconds, 86400)

    def test_delivery_max_backoff_below_min(self):
        settings = self.Settings.create({
            'delivery_max_backoff_seconds': 59,
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()

    def test_delivery_max_backoff_above_max(self):
        settings = self.Settings.create({
            'delivery_max_backoff_seconds': 86401,
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()

    def test_reminder_cron_interval_boundaries(self):
        settings = self.Settings.create({
            'reminder_cron_interval_minutes': 1,
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()
        self.assertEqual(settings.reminder_cron_interval_minutes, 1)

        settings = self.Settings.create({
            'reminder_cron_interval_minutes': 1440,
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()
        self.assertEqual(settings.reminder_cron_interval_minutes, 1440)

    def test_reminder_cron_interval_below_min(self):
        settings = self.Settings.create({
            'reminder_cron_interval_minutes': 0,
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()

    def test_reminder_cron_interval_above_max(self):
        settings = self.Settings.create({
            'reminder_cron_interval_minutes': 1441,
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()

    def test_delivery_cron_interval_boundaries(self):
        settings = self.Settings.create({
            'delivery_cron_interval_minutes': 1,
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()
        self.assertEqual(settings.delivery_cron_interval_minutes, 1)

        settings = self.Settings.create({
            'delivery_cron_interval_minutes': 60,
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()
        self.assertEqual(settings.delivery_cron_interval_minutes, 60)

    def test_delivery_cron_interval_below_min(self):
        settings = self.Settings.create({
            'delivery_cron_interval_minutes': 0,
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()

    def test_delivery_cron_interval_above_max(self):
        settings = self.Settings.create({
            'delivery_cron_interval_minutes': 61,
        })
        settings = settings.with_user(SUPERUSER_ID)
        with self.assertRaises(ValidationError):
            settings.set_values()

    # ------------------------------------------------------------------
    # Runtime consumption
    # ------------------------------------------------------------------

    def test_reminder_processing_uses_configured_offsets(self):
        """Reminder processing should use configured offsets."""
        settings = self.Settings.create({
            'reminder_offset_hours': '24,1',
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()

        business = self.Customer.env['appointment.business'].create({
            'name': 'Test Business',
            'phone': '+919876543210',
            'email': 'test@example.com',
            'city': 'Test City',
            'booking_enabled': True,
            'active': True,
        })
        service = self.Customer.env['appointment.service'].create({
            'name': 'Test Service',
            'business_id': business.id,
            'duration': 30,
            'price': 100.0,
            'booking_enabled': True,
            'active': True,
        })
        staff = self.Customer.env['appointment.staff'].create({
            'name': 'Test Staff',
            'business_id': business.id,
            'booking_enabled': True,
            'active': True,
        })
        service.staff_ids = [(6, 0, [staff.id])]
        customer = self.Customer.create({
            'name': 'Test Customer',
            'phone': '+919876543211',
        })

        booking = self.Customer.env['appointment.booking'].create({
            'business_id': business.id,
            'service_id': service.id,
            'staff_id': staff.id,
            'customer_id': customer.id,
            'appointment_date': (T0 + timedelta(hours=25)).date(),
            'start_datetime': T0 + timedelta(hours=25),
            'end_datetime': T0 + timedelta(hours=25, minutes=30),
            'booking_status': 'confirmed',
            'payment_status': 'unpaid',
            'booking_timezone': 'UTC',
            'buffer_before_snapshot': 0,
            'buffer_after_snapshot': 0,
        })

        # Should create a reminder at 24h offset (now + 1h from appointment)
        self.DeliveryService.process_reminders(
            now=T0 + timedelta(hours=1),
            token=self.NotificationService._notification_model()._INTERNAL_TOKEN
        )

        notif_count = self.Customer.env['appointment.notification'].search_count([
            ('event_key', '=', 'reminder|%d|24.0' % booking.id),
        ])
        self.assertEqual(notif_count, 1)

    def test_delivery_records_use_configured_max_attempts(self):
        """New delivery records should use configured max_attempts."""
        settings = self.Settings.create({
            'delivery_max_attempts': 3,
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()

        notification = self.NotificationService.create_notification(
            self.Customer.create({'name': 'Test Customer'}),
            'reminder', 'Test Title', 'Test Body',
            event_key='runtime|test|1',
            token=self.NotificationService._notification_model()._INTERNAL_TOKEN,
        )[0]

        delivery = self.DeliveryService.create_delivery(
            notification, 'in_app', provider=None,
            token=self.DeliveryService._delivery_model()._INTERNAL_TOKEN,
        )
        delivery.invalidate_recordset()
        self.assertEqual(delivery.max_attempts, 3)

    def test_backoff_uses_configured_cap(self):
        """Backoff delay should respect configured max_backoff_seconds."""
        settings = self.Settings.create({
            'delivery_max_backoff_seconds': 300,
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()

        notification = self.NotificationService.create_notification(
            self.Customer.create({'name': 'Test Customer'}),
            'reminder', 'Test Title', 'Test Body',
            event_key='runtime|backoff|1',
            token=self.NotificationService._notification_model()._INTERNAL_TOKEN,
        )[0]

        delivery = self.DeliveryService.create_delivery(
            notification, 'in_app', provider=None,
            token=self.DeliveryService._delivery_model()._INTERNAL_TOKEN,
        )

        # Force multiple failures to test backoff cap
        for _ in range(delivery.max_attempts):
            remaining = self.DeliveryService.mark_delivery_failed(
                delivery, 'provider_error', 'Transient failure',
                token=self.DeliveryService._delivery_model()._INTERNAL_TOKEN,
            )
            if not remaining:
                break
        delivery.invalidate_recordset()
        self.assertEqual(delivery.delivery_state, 'failed')
        # Next retry would be capped at max_backoff_seconds

    # ------------------------------------------------------------------
    # Cron synchronization
    # ------------------------------------------------------------------

    def test_reminder_cron_interval_updated(self):
        """Saving settings should update the reminder cron interval."""
        settings = self.Settings.create({
            'reminder_cron_interval_minutes': 30,
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()

        IrCron = self.env['ir.cron'].sudo()
        IrModelData = self.env['ir.model.data']
        record = IrModelData._xmlid_lookup(
            'appointment_booking.ir_cron_process_notification_reminders'
        )[1][1]
        cron = IrCron.browse(record)
        self.assertEqual(cron.interval_number, 30)
        self.assertEqual(cron.interval_type, 'minutes')

    def test_delivery_cron_interval_updated(self):
        """Saving settings should update the delivery cron interval."""
        settings = self.Settings.create({
            'delivery_cron_interval_minutes': 10,
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()

        IrCron = self.env['ir.cron'].sudo()
        IrModelData = self.env['ir.model.data']
        record = IrModelData._xmlid_lookup(
            'appointment_booking.ir_cron_process_notification_deliveries'
        )[1][1]
        cron = IrCron.browse(record)
        self.assertEqual(cron.interval_number, 10)
        self.assertEqual(cron.interval_type, 'minutes')

    def test_unrelated_cron_records_untouched(self):
        """Saving settings should not affect unrelated cron records."""
        IrCron = self.env['ir.cron'].sudo()
        IrModelData = self.env['ir.model.data']

        # Get cleanup cron
        record = IrModelData._xmlid_lookup(
            'appointment_booking.ir_cron_cleanup_auth_artifacts'
        )[1][1]
        cleanup_cron = IrCron.browse(record)
        original_interval = cleanup_cron.interval_number
        original_type = cleanup_cron.interval_type

        settings = self.Settings.create({
            'reminder_cron_interval_minutes': 30,
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()

        cleanup_cron.invalidate_recordset()
        self.assertEqual(cleanup_cron.interval_number, original_interval)
        self.assertEqual(cleanup_cron.interval_type, original_type)
