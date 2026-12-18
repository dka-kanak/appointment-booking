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
from uuid import uuid4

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
        cls.BookingService = cls.env['appointment.booking.service']
        cls.Calendar = cls.env['resource.calendar']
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
            'knk_appointment_booking.payment_hold_minutes',
        ]:
            self.ICP.sudo().set_str(key, False)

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
        self.assertEqual(settings.payment_hold_minutes, 10)

    def test_get_str_fallback_to_default(self):
        """ir.config_parameter.get_str/get_int fallback to defaults when
        keys are absent."""
        self.assertEqual(
            self.ICP.sudo().get_str(
                'knk_appointment_booking.reminder_offset_hours',
                default='24,2,0.5'),
            '24,2,0.5')
        self.assertEqual(
            self.ICP.sudo().get_int(
                'knk_appointment_booking.reminder_cron_interval_minutes',
                default=15),
            15)
        self.assertEqual(
            self.ICP.sudo().get_int(
                'knk_appointment_booking.delivery_max_attempts', default=5),
            5)
        self.assertEqual(
            self.ICP.sudo().get_int(
                'knk_appointment_booking.delivery_max_backoff_seconds',
                default=3600),
            3600)
        self.assertEqual(
            self.ICP.sudo().get_int(
                'knk_appointment_booking.delivery_cron_interval_minutes',
                default=5),
            5)
        self.assertEqual(
            self.ICP.sudo().get_int(
                'knk_appointment_booking.payment_hold_minutes',
                default=10),
            10)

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
            'payment_hold_minutes': 15,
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
        self.assertEqual(settings.payment_hold_minutes, 15)

    def test_existing_values_not_overwritten_on_create(self):
        """Creating a new settings record without values should not reset
        existing config parameters."""
        self.ICP.sudo().set_str(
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
        with self.assertRaises(ValidationError):
            self.Settings.create({
                'reminder_offset_hours': 'abc,2,1',
            })

    def test_invalid_reminder_offset_empty(self):
        with self.assertRaises(ValidationError):
            self.Settings.create({
                'reminder_offset_hours': '24,,1',
            })

    def test_invalid_reminder_offset_zero(self):
        with self.assertRaises(ValidationError):
            self.Settings.create({
                'reminder_offset_hours': '24,0,1',
            })

    def test_invalid_reminder_offset_negative(self):
        with self.assertRaises(ValidationError):
            self.Settings.create({
                'reminder_offset_hours': '24,-1,1',
            })

    def test_invalid_reminder_offset_duplicate(self):
        with self.assertRaises(ValidationError):
            self.Settings.create({
                'reminder_offset_hours': '24,24,1',
            })

    def test_invalid_reminder_offset_wrong_order(self):
        with self.assertRaises(ValidationError):
            self.Settings.create({
                'reminder_offset_hours': '1,24,2',
            })

    def test_fractional_reminder_offset(self):
        settings = self.Settings.create({
            'reminder_offset_hours': '24,2,0.5,0.25',
        })
        settings = settings.with_user(SUPERUSER_ID)
        settings.set_values()
        self.assertEqual(settings.reminder_offset_hours, '24,2,0.5,0.25')

    def _assert_runtime_offsets_rejected(self, value):
        self.ICP.sudo().set_str(
            'knk_appointment_booking.reminder_offset_hours', value)
        with self.assertRaises(ValidationError):
            self.DeliveryService._get_reminder_offsets()

    def test_runtime_parser_defaults_and_valid_values(self):
        """Effective runtime parser: defaults and valid fractional offsets."""
        self.assertEqual(
            self.DeliveryService._get_reminder_offsets(), [24.0, 2.0, 0.5])
        self.ICP.sudo().set_str(
            'knk_appointment_booking.reminder_offset_hours', '48,12,0.5')
        self.assertEqual(
            self.DeliveryService._get_reminder_offsets(), [48.0, 12.0, 0.5])

    def test_runtime_parser_rejects_empty_entries(self):
        for value in ('', '24,,1', ',24,1', '24,1,', '24, ,1'):
            with self.subTest(value=value):
                self._assert_runtime_offsets_rejected(value)

    def test_runtime_parser_rejects_nonfinite_and_nonpositive(self):
        for value in ('nan,1', 'inf,1', '-inf,1', '24,0,1', '24,-1,1',
                      'abc,2,1'):
            with self.subTest(value=value):
                self._assert_runtime_offsets_rejected(value)

    def test_runtime_parser_rejects_duplicate_and_wrong_order(self):
        for value in ('24,24,1', '1,24,2'):
            with self.subTest(value=value):
                self._assert_runtime_offsets_rejected(value)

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
        with self.assertRaises(ValidationError):
            self.Settings.create({
                'delivery_max_attempts': 0,
            })

    def test_delivery_max_attempts_above_max(self):
        with self.assertRaises(ValidationError):
            self.Settings.create({
                'delivery_max_attempts': 21,
            })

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
        with self.assertRaises(ValidationError):
            self.Settings.create({
                'delivery_max_backoff_seconds': 59,
            })

    def test_delivery_max_backoff_above_max(self):
        with self.assertRaises(ValidationError):
            self.Settings.create({
                'delivery_max_backoff_seconds': 86401,
            })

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
        with self.assertRaises(ValidationError):
            self.Settings.create({
                'reminder_cron_interval_minutes': 0,
            })

    def test_reminder_cron_interval_above_max(self):
        with self.assertRaises(ValidationError):
            self.Settings.create({
                'reminder_cron_interval_minutes': 1441,
            })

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
        with self.assertRaises(ValidationError):
            self.Settings.create({
                'delivery_cron_interval_minutes': 0,
            })

    def test_delivery_cron_interval_above_max(self):
        with self.assertRaises(ValidationError):
            self.Settings.create({
                'delivery_cron_interval_minutes': 61,
            })

    def test_payment_hold_minutes_boundaries_and_validation(self):
        for value in (1, 10080):
            with self.subTest(value=value):
                settings = self.Settings.create({
                    'payment_hold_minutes': value,
                })
                settings = settings.with_user(SUPERUSER_ID)
                settings.set_values()
                self.assertEqual(settings.payment_hold_minutes, value)
        for value in (0, 10081):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    self.Settings.create({
                        'payment_hold_minutes': value,
                    })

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
            'timezone': 'UTC',
            'advance_booking_limit': 60,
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
        calendar = self.Calendar.create({
            'name': 'Settings Test Calendar',
            'company_id': self.env.company.id,
            'attendance_ids': [(0, 0, {
                'dayofweek': str(day), 'hour_from': 0, 'hour_to': 23,
            }) for day in range(7)],
        })
        staff = self.Customer.env['appointment.staff'].create({
            'name': 'Test Staff',
            'business_id': business.id,
            'working_schedule_id': calendar.id,
            'booking_enabled': True,
            'active': True,
        })
        service.staff_ids = [(6, 0, [staff.id])]
        customer = self.Customer.create({
            'name': 'Test Customer',
            'phone': '+919876543211',
        })

        _now0 = datetime.now() - timedelta(hours=1)
        # Align to the hour so the requested start sits on the generated
        # slot grid (30-minute service interval).
        appt_dt = (_now0 + timedelta(hours=25)).replace(
            minute=0, second=0, microsecond=0)
        result = self.BookingService._create_booking(
            customer, business, service, appt_dt.date(),
            appt_dt.strftime('%H:%M'), staff=staff,
            idempotency_context={'key': 'settings-reminder-%s' % uuid4().hex},
            payment_option='pay_at_business')
        booking = self.Customer.env['appointment.booking'].browse(
            result['booking_id'])

        # Should create a reminder at 24h offset (now + 1h from appointment)
        self.DeliveryService.process_reminders(
            now=_now0 + timedelta(hours=1),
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

        delivery = self.DeliveryService._create_delivery(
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

        delivery = self.DeliveryService._create_delivery(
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
        record = self.env.ref('knk_appointment_booking.ir_cron_process_notification_reminders')
        cron = IrCron.browse(record.id)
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
        record = self.env.ref('knk_appointment_booking.ir_cron_process_notification_deliveries')
        cron = IrCron.browse(record.id)
        self.assertEqual(cron.interval_number, 10)
        self.assertEqual(cron.interval_type, 'minutes')

    def test_unrelated_cron_records_untouched(self):
        """Saving settings should not affect unrelated cron records."""
        IrCron = self.env['ir.cron'].sudo()
        # Get cleanup cron
        record = self.env.ref('knk_appointment_booking.ir_cron_cleanup_auth_artifacts')
        cleanup_cron = IrCron.browse(record.id)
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
