# Part of Odoo. See LICENSE file for full copyright and licensing details.

from contextlib import contextmanager
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from odoo import SUPERUSER_ID, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.models import get_public_method
from odoo.tests.common import TransactionCase, new_test_user

from ..services.booking_service import BookingServiceError


class TestAppointmentBookingService(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Business = cls.env['appointment.business']
        cls.Service = cls.env['appointment.service']
        cls.Staff = cls.env['appointment.staff']
        cls.Question = cls.env['appointment.question']
        cls.Answer = cls.env['appointment.answer']
        cls.Booking = cls.env['appointment.booking']
        cls.Partner = cls.env['res.partner']
        cls.ServiceLayer = cls.env['appointment.booking.service']
        cls.manager = new_test_user(
            cls.env, login='booking_service_manager',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.other_manager = new_test_user(
            cls.env, login='booking_service_other_manager',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.customer = cls.Partner.create({'name': 'Service Customer'})
        cls.other_customer = cls.Partner.create({'name': 'Other Customer'})
        cls.business = cls.Business.create({
            'name': 'Service Business',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'booking_enabled': True,
            'timezone': 'UTC',
        })
        cls.other_business = cls.Business.create({
            'name': 'Other Service Business',
            'manager_user_ids': [(6, 0, [cls.other_manager.id])],
            'booking_enabled': True,
            'timezone': 'UTC',
        })
        cls.service = cls.Service.create({
            'name': 'Service', 'business_id': cls.business.id,
            'duration': 30, 'booking_enabled': True,
            'currency_id': cls.business.currency_id.id,
        })
        cls.other_service = cls.Service.create({
            'name': 'Other Service', 'business_id': cls.other_business.id,
            'duration': 30, 'booking_enabled': True,
            'currency_id': cls.other_business.currency_id.id,
        })
        cls.staff = cls.Staff.create({
            'name': 'Service Staff', 'business_id': cls.business.id,
        })
        cls.other_staff = cls.Staff.create({
            'name': 'Other Staff', 'business_id': cls.other_business.id,
        })
        cls.service.write({'staff_ids': [(6, 0, [cls.staff.id])]})
        cls.other_service.write({'staff_ids': [(6, 0, [cls.other_staff.id])]})
        cls.booking = cls.Booking.create({
            'business_id': cls.business.id,
            'service_id': cls.service.id,
            'staff_id': cls.staff.id,
            'customer_id': cls.customer.id,
            'appointment_date': date(2027, 1, 10),
            'start_datetime': '2027-01-10 10:00:00',
            'end_datetime': '2027-01-10 10:30:00',
        })

    def test_customer_identity_requires_server_side_partner_record(self):
        with self.assertRaises(BookingServiceError) as error:
            self.ServiceLayer._resolve_customer(self.customer.id)
        self.assertEqual(error.exception.code, 'BOOKING_ACCESS_DENIED')

    def test_service_operations_are_private_orm_methods(self):
        for method in ('_create_booking', '_reschedule_booking', '_cancel_booking',
                       '_get_owned_booking', '_get_owned_answer'):
            with self.assertRaises(AccessError):
                get_public_method(self.ServiceLayer, method)

    def test_create_delegates_to_atomic_reservation(self):
        with patch.object(type(self.Booking), '_reserve_atomic',
                          return_value=self.booking) as reserve:
            result = self.ServiceLayer._create_booking(
                self.customer, self.business, self.service,
                date(2027, 1, 10), '11:00', staff=self.staff,
                idempotency_context='service-create-key')
        self.assertEqual(result['booking_id'], self.booking.id)
        reserve.assert_called_once()
        args, kwargs = reserve.call_args
        self.assertEqual(args[:3], (self.business, self.service, self.customer))
        self.assertEqual(kwargs['staff'], self.staff)

    def test_create_result_marks_replayed_flag(self):
        with patch.object(type(self.Booking), '_reserve_atomic',
                          return_value=self.booking):
            first = self.ServiceLayer._create_booking(
                self.customer, self.business, self.service,
                date(2027, 1, 10), '11:00', staff=self.staff,
                idempotency_context='replayed-flag-key')
            replay = self.ServiceLayer._create_booking(
                self.customer, self.business, self.service,
                date(2027, 1, 10), '11:00', staff=self.staff,
                idempotency_context='replayed-flag-key')
        self.assertIs(first['replayed'], False)
        self.assertIs(replay['replayed'], True)
        self.assertEqual(first['booking_id'], replay['booking_id'])

    def test_create_rejects_cross_business_service(self):
        with self.assertRaises(BookingServiceError) as error:
            self.ServiceLayer._create_booking(
                self.customer, self.business, self.other_service,
                date(2027, 1, 10), '11:00')
        self.assertEqual(error.exception.code, 'SERVICE_NOT_AVAILABLE')

    def test_create_maps_atomic_slot_conflict(self):
        with patch.object(type(self.Booking), '_reserve_atomic',
                          side_effect=ValidationError('slot no longer available')):
            with self.assertRaises(BookingServiceError) as error:
                self.ServiceLayer._create_booking(
                    self.customer, self.business, self.service,
                    date(2027, 1, 10), '11:00',
                    idempotency_context='service-conflict-key')
        self.assertEqual(error.exception.code, 'SLOT_UNAVAILABLE')
        self.assertNotIn('SQL', error.exception.message)

    def test_reschedule_delegates_after_ownership_and_status_checks(self):
        self.env.cr.execute(
            "UPDATE appointment_booking SET booking_status = 'confirmed' WHERE id = %s",
            [self.booking.id])
        self.booking.invalidate_recordset(['booking_status'])
        with patch.object(type(self.Booking), '_reschedule_atomic',
                          return_value=self.booking) as reschedule:
            result = self.ServiceLayer._reschedule_booking(
                self.customer, self.booking, date(2027, 1, 11), '11:00')
        self.assertEqual(result['booking_id'], self.booking.id)
        reschedule.assert_called_once()

    def test_reschedule_maps_atomic_failure_to_domain_error(self):
        self.env.cr.execute(
            "UPDATE appointment_booking SET booking_status = 'confirmed' WHERE id = %s",
            [self.booking.id])
        self.booking.invalidate_recordset(['booking_status'])
        with patch.object(type(self.Booking), '_reschedule_atomic',
                          side_effect=ValidationError('slot no longer available')):
            with self.assertRaises(BookingServiceError) as error:
                self.ServiceLayer._reschedule_booking(
                    self.customer, self.booking, date(2027, 1, 11), '11:00')
        self.assertEqual(error.exception.code, 'SLOT_UNAVAILABLE')

    def test_cross_customer_booking_is_hidden_as_not_found(self):
        with self.assertRaises(BookingServiceError) as error:
            self.ServiceLayer._get_owned_booking(
                self.other_customer, self.booking)
        self.assertEqual(error.exception.code, 'BOOKING_NOT_FOUND')

    def test_customer_answer_access_is_checked_through_booking_owner(self):
        question = self.Question.create({
            'name': 'Service question', 'business_id': self.business.id,
            'question_type': 'text',
            'service_ids': [(6, 0, [self.service.id])],
        })
        answer = self.Answer.create({
            'booking_id': self.booking.id,
            'question_id': question.id,
            'answer_value': 'Answer value',
        })
        answer_result = self.ServiceLayer._get_owned_answer(self.customer, answer)
        self.assertEqual(answer_result['answer_id'], answer.id)
        self.assertNotIn('internal_notes', answer_result)
        with self.assertRaises(BookingServiceError) as error:
            self.ServiceLayer._get_owned_answer(self.other_customer, answer)
        self.assertEqual(error.exception.code, 'BOOKING_NOT_FOUND')

    def test_reschedule_and_cancel_status_matrices_fail_closed(self):
        resched_expected = {
            'confirmed': 'customer', 'pending_confirmation': 'customer',
            'pending_payment': None,
            'draft': 'internal', 'checked_in': None, 'in_progress': None,
            'completed': None, 'cancelled': None, 'rejected': None,
            'no_show': None, 'future_unknown': None,
        }
        cancel_expected = {
            'pending_confirmation': 'customer', 'confirmed': 'customer',
            'pending_payment': 'customer',
            'draft': 'internal', 'checked_in': None, 'in_progress': None,
            'completed': None, 'cancelled': 'repeat', 'rejected': None,
            'no_show': None, 'future_unknown': None,
        }
        for status, expected in resched_expected.items():
            actor = 'internal' if status == 'draft' else 'customer'
            record = SimpleNamespace(booking_status=status)
            if expected is None:
                with self.assertRaises(BookingServiceError, msg=status):
                    self.ServiceLayer._validate_reschedule_status(record, actor)
            else:
                self.assertEqual(
                    self.ServiceLayer._validate_reschedule_status(record, actor),
                    None)
        for status, expected in cancel_expected.items():
            actor = 'internal' if status == 'draft' else 'customer'
            record = SimpleNamespace(booking_status=status)
            if expected is None:
                with self.assertRaises(BookingServiceError, msg=status):
                    self.ServiceLayer._validate_cancel_status(record, actor)
            else:
                self.assertEqual(
                    self.ServiceLayer._validate_cancel_status(record, actor),
                    expected)

    def test_customer_cancellation_requires_reason_and_replay_is_idempotent(self):
        self.env.cr.execute(
            "UPDATE appointment_booking SET booking_status = 'confirmed' WHERE id = %s",
            [self.booking.id])
        self.booking.invalidate_recordset(['booking_status'])
        with self.assertRaises(BookingServiceError) as error:
            self.ServiceLayer._cancel_booking(
                self.customer, self.booking, '   ')
        self.assertEqual(error.exception.code, 'CANCELLATION_REASON_REQUIRED')
        result = self.ServiceLayer._cancel_booking(
            self.customer, self.booking, 'Schedule conflict')
        self.assertEqual(result['status'], 'cancelled')
        self.assertEqual(result['cancellation_reason'], 'Schedule conflict')
        self.assertTrue(self.booking.message_ids.filtered(
            lambda message: 'Schedule conflict' in (message.body or '')))
        repeat = self.ServiceLayer._cancel_booking(self.customer, self.booking, '')
        self.assertEqual(repeat['booking_id'], result['booking_id'])
        self.assertNotIn('internal_notes', result)
        cancellation_notes = self.booking.message_ids.filtered(
            lambda message: 'Appointment cancelled' in (message.body or ''))
        self.assertEqual(len(cancellation_notes), 1)

    def test_pending_cancellation_releases_hold_without_changing_payment(self):
        self.env.cr.execute(
            "UPDATE appointment_booking SET booking_status = 'pending_confirmation', "
            "hold_expires_at = '2027-01-01 00:00:00' WHERE id = %s",
            [self.booking.id])
        self.booking.invalidate_recordset(['booking_status', 'hold_expires_at'])
        before_payment = self.booking.payment_status
        result = self.ServiceLayer._cancel_booking(
            self.customer, self.booking, 'Plans changed')
        self.assertEqual(result['status'], 'cancelled')
        self.assertFalse(self.booking.hold_expires_at)
        self.assertEqual(self.booking.payment_status, before_payment)

    def test_pending_payment_cancellation_clears_hold_and_preserves_payment(self):
        for hold in ('2027-01-01 00:00:00', '2026-01-01 00:00:00'):
            self.env.cr.execute(
                "UPDATE appointment_booking SET booking_status = 'pending_payment', "
                "payment_status = 'pending', payment_option = 'online', "
                "hold_expires_at = %s, cancellation_reason = NULL WHERE id = %s",
                [hold, self.booking.id])
            self.booking.invalidate_recordset()
            result = self.ServiceLayer._cancel_booking(
                self.customer, self.booking, 'Plans changed')
            self.assertEqual(result['status'], 'cancelled')
            self.assertFalse(self.booking.hold_expires_at)
            self.assertEqual(self.booking.payment_status, 'pending')
            self.assertEqual(self.booking.payment_option, 'online')
            self.booking.invalidate_recordset()
            self.assertEqual(self.booking.booking_status, 'cancelled')

    def test_pending_payment_cancel_repeat_is_idempotent(self):
        self.env.cr.execute(
            "UPDATE appointment_booking SET booking_status = 'pending_payment', "
            "payment_status = 'pending', payment_option = 'online', "
            "hold_expires_at = '2027-01-01 00:00:00' WHERE id = %s",
            [self.booking.id])
        self.booking.invalidate_recordset()
        first = self.ServiceLayer._cancel_booking(
            self.customer, self.booking, 'Schedule conflict')
        second = self.ServiceLayer._cancel_booking(
            self.customer, self.booking, '')
        self.assertEqual(second['booking_id'], first['booking_id'])
        self.assertEqual(second['status'], 'cancelled')
        self.assertEqual(second['cancellation_reason'], 'Schedule conflict')
        self.assertEqual(self.booking.payment_status, 'pending')

    def test_reschedule_pending_payment_is_rejected(self):
        self.env.cr.execute(
            "UPDATE appointment_booking SET booking_status = 'pending_payment' "
            "WHERE id = %s", [self.booking.id])
        self.booking.invalidate_recordset()
        with self.assertRaises(BookingServiceError) as error:
            self.ServiceLayer._reschedule_booking(
                self.customer, self.booking, date(2027, 1, 11), '11:00')
        self.assertEqual(error.exception.code, 'RESCHEDULE_NOT_ALLOWED')

    def test_cancellation_uses_the_staff_serialization_lock(self):
        self.env.cr.execute(
            "UPDATE appointment_booking SET booking_status = 'confirmed' WHERE id = %s",
            [self.booking.id])
        self.booking.invalidate_recordset(['booking_status'])
        Availability = self.env['appointment.availability']
        with patch.object(type(Availability), '_lock_staff_rows',
                          autospec=True) as lock_staff:
            result = self.ServiceLayer._cancel_booking(
                self.customer, self.booking, 'Schedule conflict')
        self.assertEqual(result['status'], 'cancelled')
        lock_staff.assert_called_once()
        self.assertEqual(lock_staff.call_args.args[-1], [self.staff.id])

    def test_cancellation_audit_failure_rolls_back_status_and_reason(self):
        self.env.cr.execute(
            "UPDATE appointment_booking SET booking_status = 'confirmed' WHERE id = %s",
            [self.booking.id])
        self.booking.invalidate_recordset(['booking_status'])
        with self.assertRaises(RuntimeError):
            with self.env.cr.savepoint():
                with patch.object(type(self.booking), 'message_post',
                                  side_effect=RuntimeError('audit unavailable')):
                    self.ServiceLayer._cancel_booking(
                        self.customer, self.booking, 'Schedule conflict')
        self.booking.invalidate_recordset()
        self.assertEqual(self.booking.booking_status, 'confirmed')
        self.assertFalse(self.booking.cancellation_reason)

    def test_generic_users_and_admin_cannot_change_lifecycle_status(self):
        with self.assertRaises(AccessError):
            self.booking.with_user(self.env.ref('base.user_admin')).write(
                {'booking_status': 'cancelled'})
        with self.assertRaises(AccessError):
            self.booking.with_user(self.manager).write(
                {'booking_status': 'confirmed'})
        with self.assertRaises(AccessError):
            self.booking._write_internal({'booking_status': 'cancelled'})

    def test_unrelated_metadata_and_admin_payment_updates_remain_available(self):
        self.booking.with_user(self.manager).write(
            {'customer_notes': 'Please call'})
        self.assertEqual(self.booking.customer_notes, 'Please call')
        # Admin cannot change payment_status through generic write either
        # (PRD §9.3).
        with self.assertRaises(AccessError):
            self.booking.with_user(self.env.ref('base.user_admin')).write(
                {'payment_status': 'pending'})
        self.assertEqual(self.booking.payment_status, 'unpaid')


class TestBookingPaymentOptionCreation(TransactionCase):
    """Focused WP2-E-5-G-1e-1 booking-create payment option tests."""

    _OMITTED = object()

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Business = cls.env['appointment.business']
        cls.Service = cls.env['appointment.service']
        cls.Staff = cls.env['appointment.staff']
        cls.Booking = cls.env['appointment.booking']
        cls.Request = cls.env['appointment.idempotency.request']
        cls.Customer = cls.env['res.partner']
        cls.ServiceLayer = cls.env['appointment.booking.service']
        cls.calendar = cls.env['resource.calendar'].create({
            'name': 'Payment Option Calendar',
            'company_id': cls.env.company.id,
            'attendance_ids': [
                (0, 0, {'dayofweek': str(day), 'hour_from': 9, 'hour_to': 18})
                for day in range(7)
            ],
        })
        cls.business = cls.Business.create({
            'name': 'Payment Option Business',
            'timezone': 'UTC',
            'confirmation_mode': 'manual',
            'advance_booking_limit': 30,
            'minimum_booking_notice': 0,
            'default_buffer': 0,
            'booking_enabled': True,
            'active': True,
        })
        cls.staff = cls.Staff.create({
            'name': 'Payment Option Staff',
            'business_id': cls.business.id,
            'working_schedule_id': cls.calendar.id,
            'booking_enabled': True,
            'active': True,
        })
        cls.paid_service = cls.Service.create({
            'name': 'Paid Service',
            'business_id': cls.business.id,
            'duration': 30,
            'slot_interval': 30,
            'buffer_before': 0,
            'buffer_after': 0,
            'price': 250.0,
            'booking_enabled': True,
            'active': True,
        })
        cls.free_service = cls.Service.create({
            'name': 'Free Service',
            'business_id': cls.business.id,
            'duration': 30,
            'slot_interval': 30,
            'buffer_before': 0,
            'buffer_after': 0,
            'price': 0.0,
            'booking_enabled': True,
            'active': True,
        })
        cls.paid_service.write({'staff_ids': [(6, 0, [cls.staff.id])]})
        cls.free_service.write({'staff_ids': [(6, 0, [cls.staff.id])]})
        cls.customer = cls.Customer.create({'name': 'Payment Option Customer'})
        cls.test_date = date.today() + timedelta(days=7)

    def setUp(self):
        super().setUp()
        self.env['ir.config_parameter'].sudo().set_str(
            'knk_appointment_booking.payment_hold_minutes', False)

    def _create(self, key, payment_option=_OMITTED, service=None,
                start_time='10:00', **kwargs):
        call_kwargs = {
            'staff': self.staff,
            'booking_source': 'website',
            'idempotency_context': {'key': key},
            **kwargs,
        }
        if payment_option is not self._OMITTED:
            call_kwargs['payment_option'] = payment_option
        return self.ServiceLayer._create_booking(
            self.customer, self.business, service or self.paid_service,
            self.test_date, start_time, **call_kwargs)

    def _customer_booking_count(self):
        return self.Booking.search_count([
            ('customer_id', '=', self.customer.id),
        ])

    @contextmanager
    def _online_ready(self):
        """Simulate approved Razorpay configuration + Test Mode verification.

        The core module has no approved Razorpay configuration or Test Mode
        verification mechanism yet, so these predicates fail closed. Tests
        patch both seams to exercise the all-requirements-met path.
        """
        business_cls = type(self.env['appointment.business'])
        with patch.object(
                business_cls, '_is_razorpay_configured',
                return_value=True), patch.object(
                business_cls, '_is_razorpay_test_mode_verified',
                return_value=True):
            yield

    def test_positive_payable_requires_valid_payment_option(self):
        cases = [
            ('omitted', self._OMITTED),
            ('null', None),
            ('invalid-string', 'cash'),
            ('empty-string', ''),
            ('non-string', 123),
        ]
        for label, value in cases:
            with self.subTest(case=label):
                key = 'invalid-payment-%s' % label
                with self.assertRaises(BookingServiceError) as error:
                    if value is self._OMITTED:
                        self._create(key)
                    else:
                        self._create(key, payment_option=value)
                self.assertEqual(error.exception.code, 'VALIDATION_ERROR')
        self.assertEqual(self._customer_booking_count(), 0)
        self.assertFalse(self.Request.search([
            ('key', 'like', 'invalid-payment-%'),
        ]))

    def test_zero_payable_allows_omitted_or_null_and_stores_null(self):
        omitted = self._create(
            'free-omitted', service=self.free_service, start_time='10:00')
        explicit_null = self._create(
            'free-null', payment_option=None, service=self.free_service,
            start_time='11:00')
        for result, key in ((omitted, 'free-omitted'),
                            (explicit_null, 'free-null')):
            booking = self.Booking.browse(result['booking_id'])
            self.assertEqual(booking.booking_status, 'pending_confirmation')
            self.assertFalse(booking.payment_option)
            self.assertEqual(booking.payment_status, 'unpaid')
            self.assertFalse(booking.hold_expires_at)
            self.assertIsNone(result['payment_option'])
            self.assertEqual(result['payment_status'], 'unpaid')
            self.assertEqual(result['status'], 'pending_confirmation')
            self.assertIsNone(result['hold_expires_at'])
            self.assertEqual(self.Request.search_count([
                ('key', '=', key), ('state', '=', 'completed'),
            ]), 1)
        with self.assertRaises(BookingServiceError) as error:
            self._create(
                'free-with-option', payment_option='online',
                service=self.free_service, start_time='12:00')
        self.assertEqual(error.exception.code, 'VALIDATION_ERROR')
        self.assertEqual(self._customer_booking_count(), 2)

    def test_pay_at_business_preserves_confirmation_lifecycle_without_hold(self):
        pending = self._create(
            'pay-at-business-manual', payment_option='pay_at_business',
            start_time='10:00')
        pending_booking = self.Booking.browse(pending['booking_id'])
        self.assertEqual(pending_booking.booking_status, 'pending_confirmation')
        self.assertEqual(pending_booking.payment_option, 'pay_at_business')
        self.assertEqual(pending_booking.payment_status, 'unpaid')
        self.assertFalse(pending_booking.hold_expires_at)
        self.assertIsNone(pending['hold_expires_at'])

        self.business.write({'confirmation_mode': 'auto'})
        confirmed = self._create(
            'pay-at-business-auto', payment_option='pay_at_business',
            start_time='11:00')
        confirmed_booking = self.Booking.browse(confirmed['booking_id'])
        self.assertEqual(confirmed_booking.booking_status, 'confirmed')
        self.assertEqual(confirmed_booking.payment_option, 'pay_at_business')
        self.assertEqual(confirmed_booking.payment_status, 'unpaid')
        self.assertFalse(confirmed_booking.hold_expires_at)
        self.assertIsNone(confirmed['hold_expires_at'])

    def test_online_creates_pending_payment_hold_and_blocks_until_expiry(self):
        self.business.write({'payment_online_enabled': True})
        before = fields.Datetime.to_datetime(fields.Datetime.now())
        with self._online_ready():
            result = self._create(
                'online-default-hold', payment_option='online')
        after = fields.Datetime.to_datetime(fields.Datetime.now())
        booking = self.Booking.browse(result['booking_id'])
        self.assertEqual(booking.booking_status, 'pending_payment')
        self.assertEqual(booking.payment_option, 'online')
        self.assertEqual(booking.payment_status, 'unpaid')
        self.assertTrue(booking.hold_expires_at)
        self.assertEqual(result['status'], 'pending_payment')
        self.assertEqual(result['payment_option'], 'online')
        self.assertEqual(result['payment_status'], 'unpaid')
        self.assertTrue(result['hold_expires_at'])
        self.assertGreaterEqual(
            booking.hold_expires_at, before + timedelta(minutes=10))
        self.assertLessEqual(
            booking.hold_expires_at, after + timedelta(minutes=10))

        Availability = self.env['appointment.availability']
        active = Availability.validate_slot(
            self.business, self.paid_service, self.test_date, '10:00',
            staff=self.staff, now=before)
        self.assertFalse(active['available'])
        expired = Availability.validate_slot(
            self.business, self.paid_service, self.test_date, '10:00',
            staff=self.staff,
            now=booking.hold_expires_at + timedelta(minutes=1))
        self.assertTrue(expired['available'])
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'pending_payment')
        self.assertEqual(booking.payment_option, 'online')
        self.assertEqual(booking.payment_status, 'unpaid')

    def test_online_hold_uses_configured_payment_hold_minutes(self):
        self.env['ir.config_parameter'].sudo().set_str(
            'knk_appointment_booking.payment_hold_minutes', '25')
        self.business.write({'payment_online_enabled': True})
        before = fields.Datetime.to_datetime(fields.Datetime.now())
        with self._online_ready():
            result = self._create(
                'online-configured-hold', payment_option='online')
        after = fields.Datetime.to_datetime(fields.Datetime.now())
        booking = self.Booking.browse(result['booking_id'])
        self.assertEqual(booking.payment_option, 'online')
        self.assertEqual(booking.booking_status, 'pending_payment')
        self.assertGreaterEqual(
            booking.hold_expires_at, before + timedelta(minutes=25))
        self.assertLessEqual(
            booking.hold_expires_at, after + timedelta(minutes=25))

    def test_idempotency_replays_option_and_rejects_changed_option(self):
        self.business.write({'payment_online_enabled': True})
        with self._online_ready():
            first = self._create(
                'online-idempotency-option', payment_option='online',
                start_time='10:00')
            replay = self._create(
                'online-idempotency-option', payment_option='online',
                start_time='10:00')
        self.assertEqual(first['booking_id'], replay['booking_id'])
        self.assertIs(first['replayed'], False)
        self.assertIs(replay['replayed'], True)
        booking = self.Booking.browse(first['booking_id'])
        original_hold = booking.hold_expires_at
        self.assertEqual(self._customer_booking_count(), 1)
        with self.assertRaises(BookingServiceError) as error:
            self._create(
                'online-idempotency-option',
                payment_option='pay_at_business', start_time='10:00')
        self.assertEqual(error.exception.code, 'IDEMPOTENCY_CONFLICT')
        self.assertEqual(self._customer_booking_count(), 1)
        self.assertEqual(self.Request.search_count([
            ('key', '=', 'online-idempotency-option'),
        ]), 1)
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'pending_payment')
        self.assertEqual(booking.hold_expires_at, original_hold)

    def test_idempotency_replays_after_pay_at_business_disabled(self):
        first = self._create(
            'disabled-pay-at-business-replay',
            payment_option='pay_at_business', start_time='10:00')
        booking = self.Booking.browse(first['booking_id'])
        notification = self.env['appointment.notification'].search([
            ('event_key', '=', 'booking_created|%d' % booking.id),
        ])
        self.assertEqual(len(notification), 1)
        delivery_count = self.env['appointment.notification.delivery'].search_count([
            ('notification_id', '=', notification.id),
        ])
        self.assertEqual(delivery_count, 2)

        # Disable the selected option and leave the only other flag on without
        # its fail-closed prerequisites, so no option is currently available.
        self.business.write({
            'payment_pay_at_business_enabled': False,
            'payment_online_enabled': True,
        })
        self.assertEqual(
            self.business._get_available_payment_option_codes(
                service=self.paid_service),
            set())

        replay = self._create(
            'disabled-pay-at-business-replay',
            payment_option='pay_at_business', start_time='10:00')
        self.assertIs(replay['replayed'], True)
        self.assertEqual(replay['booking_id'], first['booking_id'])
        self.assertEqual(replay['status'], 'pending_confirmation')
        self.assertEqual(replay['payment_option'], 'pay_at_business')
        self.assertEqual(replay['payment_status'], 'unpaid')
        self.assertEqual(self._customer_booking_count(), 1)
        self.assertEqual(self.Request.search_count([
            ('key', '=', 'disabled-pay-at-business-replay'),
            ('state', '=', 'completed'),
        ]), 1)
        self.assertEqual(self.env['appointment.notification'].search_count([
            ('event_key', '=', 'booking_created|%d' % booking.id),
        ]), 1)
        self.assertEqual(self.env['appointment.notification.delivery'].search_count([
            ('notification_id', '=', notification.id),
        ]), delivery_count)

        for changed in (
                {'customer_notes': 'Changed note'},
                {'payment_option': 'online'},
                {'start_time': '11:00'}):
            with self.subTest(changed=changed), self.assertRaises(
                    BookingServiceError) as error:
                self._create(
                    'disabled-pay-at-business-replay',
                    **{'payment_option': 'pay_at_business', **changed})
            self.assertEqual(error.exception.code, 'IDEMPOTENCY_CONFLICT')
        self.assertEqual(self._customer_booking_count(), 1)

        # A brand-new key still enforces current availability and is not
        # consumed by the rejected request.
        with self.assertRaises(BookingServiceError) as error:
            self._create(
                'new-key-pay-at-business-disabled',
                payment_option='pay_at_business', start_time='12:00')
        self.assertEqual(error.exception.code, 'PAYMENT_REQUIRED')
        self.assertFalse(self.Request.search([
            ('key', '=', 'new-key-pay-at-business-disabled'),
        ]))

    def test_idempotency_replays_after_online_disabled_without_new_outbox(self):
        self.business.write({'payment_online_enabled': True})
        with self._online_ready():
            first = self._create(
                'disabled-online-replay', payment_option='online',
                start_time='10:00')
        booking = self.Booking.browse(first['booking_id'])
        original_hold = booking.hold_expires_at
        notification = self.env['appointment.notification'].search([
            ('event_key', '=', 'booking_created|%d' % booking.id),
        ])
        self.assertEqual(len(notification), 1)
        delivery_count = self.env['appointment.notification.delivery'].search_count([
            ('notification_id', '=', notification.id),
        ])
        self.assertEqual(delivery_count, 2)

        self.business.write({'payment_online_enabled': False})
        self.assertEqual(
            self.business._get_available_payment_option_codes(
                service=self.paid_service),
            {'pay_at_business'})

        replay = self._create(
            'disabled-online-replay', payment_option='online',
            start_time='10:00')
        self.assertIs(replay['replayed'], True)
        self.assertEqual(replay['booking_id'], first['booking_id'])
        self.assertEqual(replay['status'], 'pending_payment')
        self.assertEqual(replay['payment_option'], 'online')
        self.assertEqual(replay['payment_status'], 'unpaid')
        self.assertEqual(replay['hold_expires_at'], first['hold_expires_at'])
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'pending_payment')
        self.assertEqual(booking.hold_expires_at, original_hold)
        self.assertEqual(booking.payment_status, 'unpaid')
        self.assertEqual(self.env['appointment.notification'].search_count([
            ('event_key', '=', 'booking_created|%d' % booking.id),
        ]), 1)
        self.assertEqual(self.env['appointment.notification.delivery'].search_count([
            ('notification_id', '=', notification.id),
        ]), delivery_count)
        self.assertEqual(self._customer_booking_count(), 1)

        for changed in (
                {'payment_option': 'pay_at_business'},
                {'start_time': '11:00'}):
            with self.subTest(changed=changed), self.assertRaises(
                    BookingServiceError) as error:
                self._create(
                    'disabled-online-replay',
                    **{'payment_option': 'online', **changed})
            self.assertEqual(error.exception.code, 'IDEMPOTENCY_CONFLICT')

        with self.assertRaises(BookingServiceError) as error:
            self._create(
                'new-key-online-disabled', payment_option='online',
                start_time='12:00')
        self.assertEqual(error.exception.code, 'PAYMENT_OPTION_NOT_AVAILABLE')
        self.assertFalse(self.Request.search([
            ('key', '=', 'new-key-online-disabled'),
        ]))

    def test_expired_key_validation_failure_preserves_claim(self):
        self.business.write({
            'payment_pay_at_business_enabled': False,
            'payment_online_enabled': False,
        })
        now = fields.Datetime.to_datetime(fields.Datetime.now())
        values = self.Request._claim_values(
            self.customer, 'booking_create', 'expired-validation-failure',
            'a' * 64, now - timedelta(hours=30))
        values['expires_at'] = now - timedelta(hours=6)
        existing = self.Request.with_user(SUPERUSER_ID)._create_claim(
            values, token=self.Request._INTERNAL_TOKEN)
        before = (
            existing.state, existing.request_fingerprint,
            existing.created_at, existing.expires_at, existing.booking_id.id)

        with self.assertRaises(BookingServiceError) as error:
            self._create(
                'expired-validation-failure',
                payment_option='pay_at_business')
        self.assertEqual(error.exception.code, 'PAYMENT_REQUIRED')
        existing.invalidate_recordset()
        self.assertEqual(
            (existing.state, existing.request_fingerprint,
             existing.created_at, existing.expires_at,
             existing.booking_id.id),
            before)
        self.assertEqual(self._customer_booking_count(), 0)

        self.business.write({'payment_pay_at_business_enabled': True})
        result = self._create(
            'expired-validation-failure',
            payment_option='pay_at_business')
        existing.invalidate_recordset()
        self.assertEqual(existing.state, 'completed')
        self.assertEqual(existing.booking_id.id, result['booking_id'])
        self.assertNotEqual(existing.request_fingerprint, 'a' * 64)
        self.assertEqual(self._customer_booking_count(), 1)

    def test_sequential_release_and_rebooking_after_hold_expiry(self):
        self.business.write({'payment_online_enabled': True})
        with self._online_ready():
            first = self._create(
                'online-active-hold-owner', payment_option='online',
                start_time='10:00')
        original = self.Booking.browse(first['booking_id'])
        self.assertEqual(original.booking_status, 'pending_payment')
        self.assertEqual(original.payment_option, 'online')
        self.assertEqual(original.payment_status, 'unpaid')
        original_hold = original.hold_expires_at
        self.assertTrue(original_hold)
        original_notification = self.env['appointment.notification'].search([
            ('event_key', '=', 'booking_created|%d' % original.id),
        ])
        self.assertEqual(len(original_notification), 1)
        original_audit = self.env['mail.message'].search_count([
            ('model', '=', 'appointment.booking'),
            ('res_id', '=', original.id),
        ])
        other_customer = self.Customer.create({
            'name': 'Releasing Hold Customer',
        })
        Availability = self.env['appointment.availability']

        before_boundary = original_hold.replace(tzinfo=None) - timedelta(
            seconds=1)
        at_boundary = original_hold.replace(tzinfo=None)
        after_boundary = original_hold.replace(tzinfo=None) + timedelta(
            seconds=1)
        self.assertFalse(Availability.validate_slot(
            self.business, self.paid_service, self.test_date, '10:00',
            staff=self.staff, now=before_boundary)['available'])
        self.assertTrue(Availability.validate_slot(
            self.business, self.paid_service, self.test_date, '10:00',
            staff=self.staff, now=at_boundary)['available'])
        self.assertTrue(Availability.validate_slot(
            self.business, self.paid_service, self.test_date, '10:00',
            staff=self.staff, now=after_boundary)['available'])

        with self.assertRaises(BookingServiceError) as error:
            self.ServiceLayer._create_booking(
                other_customer, self.business, self.paid_service,
                self.test_date, '10:00', staff=self.staff,
                idempotency_context={'key': 'rebook-after-expiry'},
                payment_option='pay_at_business')
        self.assertEqual(error.exception.code, 'SLOT_UNAVAILABLE')
        self.assertFalse(self.Request.search([
            ('key', '=', 'rebook-after-expiry'),
        ]))

        # Deterministically simulate the configured hold expiry by moving the
        # persisted expiry into the past; no sleep and no status rewrite.
        past_hold = fields.Datetime.to_datetime(fields.Datetime.now()) - timedelta(
            minutes=1)
        self.env.cr.execute(
            "UPDATE appointment_booking SET hold_expires_at = %s WHERE id = %s",
            [fields.Datetime.to_string(past_hold), original.id])
        original.invalidate_recordset(['hold_expires_at'])
        self.assertEqual(original.hold_expires_at, past_hold)

        rebook = self.ServiceLayer._create_booking(
            other_customer, self.business, self.paid_service,
            self.test_date, '10:00', staff=self.staff,
            idempotency_context={'key': 'rebook-after-expiry'},
            payment_option='pay_at_business')
        self.assertNotEqual(rebook['booking_id'], original.id)
        self.assertEqual(rebook['payment_option'], 'pay_at_business')
        self.assertEqual(
            self.Booking.browse(rebook['booking_id']).booking_status,
            'pending_confirmation')
        self.assertEqual(self.Request.search_count([
            ('key', '=', 'rebook-after-expiry'), ('state', '=', 'completed'),
        ]), 1)

        original.invalidate_recordset()
        self.assertEqual(original.booking_status, 'pending_payment')
        self.assertEqual(original.payment_option, 'online')
        self.assertEqual(original.payment_status, 'unpaid')
        self.assertEqual(original.hold_expires_at, past_hold)
        self.assertFalse(Availability._status_blocks(
            original.booking_status, original.hold_expires_at,
            fields.Datetime.to_datetime(fields.Datetime.now())))
        self.assertEqual(self.env['appointment.notification'].search_count([
            ('event_key', '=', 'booking_created|%d' % original.id),
        ]), 1)
        self.assertEqual(self.env['mail.message'].search_count([
            ('model', '=', 'appointment.booking'),
            ('res_id', '=', original.id),
        ]), original_audit)

    def test_failed_delivery_rolls_back_booking_hold_claim_and_notification(self):
        DeliveryService = self.env['appointment.notification.delivery.service']
        Notification = self.env['appointment.notification']
        Delivery = self.env['appointment.notification.delivery']
        self.business.write({'payment_online_enabled': True})
        before_booking = Notification.search_count([
            ('customer_id', '=', self.customer.id),
        ])
        with self._online_ready():
            with patch.object(
                    type(DeliveryService), '_create_delivery',
                    side_effect=RuntimeError('outbox write failed')):
                with self.assertRaises(RuntimeError):
                    self._create(
                        'notification-outbox-rollback',
                        payment_option='online', start_time='10:00')
        self.assertEqual(self._customer_booking_count(), 0)
        self.assertFalse(self.Request.search([
            ('key', '=', 'notification-outbox-rollback'),
        ]))
        self.assertEqual(Notification.search_count([
            ('customer_id', '=', self.customer.id),
        ]), before_booking)
        self.assertEqual(Delivery.search_count([
            ('notification_id.customer_id', '=', self.customer.id),
        ]), 0)
        Availability = self.env['appointment.availability']
        self.assertTrue(Availability.validate_slot(
            self.business, self.paid_service, self.test_date, '10:00',
            staff=self.staff, now=fields.Datetime.now())['available'])

        with self._online_ready():
            retried = self._create(
                'notification-outbox-rollback',
                payment_option='online', start_time='10:00')
        booking = self.Booking.browse(retried['booking_id'])
        notification = Notification.search([
            ('event_key', '=', 'booking_created|%d' % booking.id),
        ])
        self.assertEqual(len(notification), 1)
        self.assertEqual(Delivery.search_count([
            ('notification_id', '=', notification.id),
        ]), 2)

    def test_cancellation_active_and_expired_outbox_and_slot_release(self):
        self.business.write({'payment_online_enabled': True})
        Notification = self.env['appointment.notification']
        Delivery = self.env['appointment.notification.delivery']
        Message = self.env['mail.message']
        cases = (
            ('cancel-active-online', '10:00', False),
            ('cancel-expired-online', '11:00', True),
        )
        for key, start_time, make_expired in cases:
            with self.subTest(key=key):
                with self._online_ready():
                    created = self._create(
                        key, payment_option='online', start_time=start_time)
                booking = self.Booking.browse(created['booking_id'])
                if make_expired:
                    past_hold = fields.Datetime.to_datetime(
                        fields.Datetime.now()) - timedelta(minutes=1)
                    self.env.cr.execute(
                        "UPDATE appointment_booking SET hold_expires_at = %s "
                        "WHERE id = %s",
                        [fields.Datetime.to_string(past_hold), booking.id])
                    booking.invalidate_recordset(['hold_expires_at'])
                payment_before = (
                    booking.payment_status, booking.payment_option)
                result = self.ServiceLayer._cancel_booking(
                    self.customer, booking, 'Plans changed')
                self.assertEqual(result['status'], 'cancelled')
                self.assertEqual(result['cancellation_reason'], 'Plans changed')
                booking.invalidate_recordset()
                self.assertEqual(booking.booking_status, 'cancelled')
                self.assertFalse(booking.hold_expires_at)
                self.assertEqual(
                    (booking.payment_status, booking.payment_option),
                    payment_before)
                cancelled = Notification.search([
                    ('event_key', '=', 'cancelled|%d' % booking.id),
                ])
                self.assertEqual(len(cancelled), 1)
                self.assertEqual(cancelled.notification_type, 'cancelled')
                self.assertEqual(Delivery.search_count([
                    ('notification_id', '=', cancelled.id),
                ]), 2)
                self.assertFalse(Notification.search([
                    ('booking_id', '=', booking.id),
                    ('notification_type', 'in', [
                        'payment_successful', 'refund_successful',
                        'refund_failed']),
                ]))
                audit_messages = Message.search([
                    ('model', '=', 'appointment.booking'),
                    ('res_id', '=', booking.id),
                    ('body', 'ilike', 'Appointment cancelled'),
                ])
                self.assertEqual(len(audit_messages), 1)
                self.assertIn('Plans changed', audit_messages.body)

                repeat = self.ServiceLayer._cancel_booking(
                    self.customer, booking, '')
                self.assertEqual(repeat['status'], 'cancelled')
                self.assertEqual(
                    repeat['cancellation_reason'], 'Plans changed')
                self.assertEqual(Message.search_count([
                    ('model', '=', 'appointment.booking'),
                    ('res_id', '=', booking.id),
                    ('body', 'ilike', 'Appointment cancelled'),
                ]), 1)
                self.assertEqual(Notification.search_count([
                    ('event_key', '=', 'cancelled|%d' % booking.id),
                ]), 1)
                self.assertEqual(Delivery.search_count([
                    ('notification_id', '=', cancelled.id),
                ]), 2)
                self.assertEqual(
                    (booking.payment_status, booking.payment_option),
                    payment_before)

        # The cancelled slot is released for another customer.
        other_customer = self.Customer.create({
            'name': 'Cancelled Slot Customer',
        })
        rebook = self.ServiceLayer._create_booking(
            other_customer, self.business, self.paid_service,
            self.test_date, '10:00', staff=self.staff,
            idempotency_context={'key': 'rebook-cancelled-slot'},
            payment_option='pay_at_business')
        self.assertEqual(
            self.Booking.browse(rebook['booking_id']).booking_status,
            'pending_confirmation')

    def test_reschedule_pending_payment_active_and_expired_changes_nothing(self):
        self.business.write({'payment_online_enabled': True})
        Notification = self.env['appointment.notification']
        Message = self.env['mail.message']
        now = fields.Datetime.to_datetime(fields.Datetime.now())
        cases = (
            ('reschedule-active-pending', '10:00', now + timedelta(minutes=10)),
            ('reschedule-expired-pending', '11:00', now - timedelta(minutes=10)),
        )
        for key, start_time, hold in cases:
            with self.subTest(key=key):
                with self._online_ready():
                    created = self._create(
                        key, payment_option='online', start_time=start_time)
                booking = self.Booking.browse(created['booking_id'])
                self.env.cr.execute(
                    "UPDATE appointment_booking SET hold_expires_at = %s "
                    "WHERE id = %s",
                    [fields.Datetime.to_string(hold), booking.id])
                booking.invalidate_recordset()
                before = (
                    booking.booking_status, booking.staff_id.id,
                    booking.appointment_date, booking.start_datetime,
                    booking.end_datetime, booking.hold_expires_at,
                    booking.payment_option, booking.payment_status,
                    booking.write_date)
                notification_count = Notification.search_count([
                    ('booking_id', '=', booking.id),
                ])
                message_count = Message.search_count([
                    ('model', '=', 'appointment.booking'),
                    ('res_id', '=', booking.id),
                ])
                with self.assertRaises(BookingServiceError) as error:
                    self.ServiceLayer._reschedule_booking(
                        self.customer, booking,
                        self.test_date + timedelta(days=1), '10:00')
                self.assertEqual(
                    error.exception.code, 'RESCHEDULE_NOT_ALLOWED')
                booking.invalidate_recordset()
                self.assertEqual(
                    (booking.booking_status, booking.staff_id.id,
                     booking.appointment_date, booking.start_datetime,
                     booking.end_datetime, booking.hold_expires_at,
                     booking.payment_option, booking.payment_status,
                     booking.write_date),
                    before)
                self.assertEqual(Notification.search_count([
                    ('booking_id', '=', booking.id),
                ]), notification_count)
                self.assertFalse(Notification.search([
                    ('booking_id', '=', booking.id),
                    ('notification_type', '=', 'rescheduled'),
                ]))
                self.assertEqual(Message.search_count([
                    ('model', '=', 'appointment.booking'),
                    ('res_id', '=', booking.id),
                ]), message_count)
                self.assertFalse(Message.search([
                    ('model', '=', 'appointment.booking'),
                    ('res_id', '=', booking.id),
                    ('body', 'ilike', 'rescheduled'),
                ]))

    def test_business_payment_config_and_idempotency_are_isolated(self):
        other_business = self.Business.create({
            'name': 'Isolated Business',
            'timezone': 'UTC',
            'confirmation_mode': 'manual',
            'advance_booking_limit': 30,
            'minimum_booking_notice': 0,
            'default_buffer': 0,
            'booking_enabled': True,
            'active': True,
            'payment_online_enabled': False,
        })
        other_staff = self.Staff.create({
            'name': 'Isolated Staff',
            'business_id': other_business.id,
            'working_schedule_id': self.calendar.id,
            'booking_enabled': True,
            'active': True,
        })
        other_service = self.Service.create({
            'name': 'Isolated Service',
            'business_id': other_business.id,
            'duration': 30,
            'slot_interval': 30,
            'buffer_before': 0,
            'buffer_after': 0,
            'price': 100.0,
            'booking_enabled': True,
            'active': True,
        })
        other_service.write({'staff_ids': [(6, 0, [other_staff.id])]})
        self.business.write({'payment_online_enabled': True})
        first = self._create(
            'isolated-business-key', payment_option='pay_at_business',
            start_time='10:00')

        with self._online_ready():
            self.assertTrue(
                self.business._get_effective_payment_options(
                    service=self.paid_service)[0]['available'])
            other_options = other_business._get_effective_payment_options(
                service=other_service)
            self.assertFalse(other_options[0]['available'])
            self.assertTrue(other_options[1]['available'])
            with self.assertRaises(BookingServiceError) as error:
                self.ServiceLayer._create_booking(
                    self.customer, other_business, other_service,
                    self.test_date, '10:00', staff=other_staff,
                    idempotency_context={'key': 'isolated-online-key'},
                    payment_option='online')
            self.assertEqual(
                error.exception.code, 'PAYMENT_OPTION_NOT_AVAILABLE')

        with self.assertRaises(BookingServiceError) as error:
            self.ServiceLayer._create_booking(
                self.customer, other_business, other_service,
                self.test_date, '10:00', staff=other_staff,
                idempotency_context={'key': 'isolated-business-key'},
                payment_option='pay_at_business')
        self.assertEqual(error.exception.code, 'IDEMPOTENCY_CONFLICT')
        self.assertFalse(self.Booking.search([
            ('business_id', '=', other_business.id),
        ]))
        with self.assertRaises(BookingServiceError) as error:
            self.ServiceLayer._create_booking(
                self.customer, self.business, other_service,
                self.test_date, '10:00', staff=other_staff,
                idempotency_context={'key': 'cross-service-bypass'},
                payment_option='pay_at_business')
        self.assertEqual(error.exception.code, 'SERVICE_NOT_AVAILABLE')

        other_result = self.ServiceLayer._create_booking(
            self.customer, other_business, other_service,
            self.test_date, '10:00', staff=other_staff,
            idempotency_context={'key': 'isolated-pay-at-business'},
            payment_option='pay_at_business')
        self.assertEqual(other_result['business_id'], other_business.id)
        self.assertEqual(other_result['service_id'], other_service.id)
        self.assertEqual(
            self.Booking.browse(first['booking_id']).business_id.id,
            self.business.id)
        self.assertEqual(self.Booking.search_count([
            ('business_id', '=', other_business.id),
        ]), 1)

    def test_failed_online_booking_rolls_back_hold_and_idempotency_claim(self):
        DeliveryService = self.env['appointment.notification.delivery.service']
        self.business.write({'payment_online_enabled': True})
        before = fields.Datetime.to_datetime(fields.Datetime.now())
        with self._online_ready():
            with patch.object(
                    type(DeliveryService), 'notify_booking_created',
                    side_effect=RuntimeError('notification unavailable')):
                with self.assertRaises(RuntimeError):
                    self._create('online-rollback', payment_option='online')
        self.assertEqual(self._customer_booking_count(), 0)
        self.assertFalse(self.Request.search([
            ('key', '=', 'online-rollback'),
        ]))
        Availability = self.env['appointment.availability']
        available = Availability.validate_slot(
            self.business, self.paid_service, self.test_date, '10:00',
            staff=self.staff, now=before)
        self.assertTrue(available['available'])

        with self._online_ready():
            retried = self._create(
                'online-rollback', payment_option='online')
        booking = self.Booking.browse(retried['booking_id'])
        self.assertEqual(booking.booking_status, 'pending_payment')
        self.assertEqual(booking.payment_option, 'online')
        self.assertTrue(booking.hold_expires_at)

    def test_online_booking_keeps_cancel_and_reschedule_policy(self):
        self.business.write({'payment_online_enabled': True})
        with self._online_ready():
            created = self._create(
                'online-cancel-policy', payment_option='online')
        booking = self.Booking.browse(created['booking_id'])
        with self.assertRaises(BookingServiceError) as error:
            self.ServiceLayer._reschedule_booking(
                self.customer, booking,
                self.test_date + timedelta(days=1), '10:00')
        self.assertEqual(error.exception.code, 'RESCHEDULE_NOT_ALLOWED')
        result = self.ServiceLayer._cancel_booking(
            self.customer, booking, 'Plans changed')
        self.assertEqual(result['status'], 'cancelled')
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'cancelled')
        self.assertEqual(booking.payment_option, 'online')
        self.assertEqual(booking.payment_status, 'unpaid')
        self.assertFalse(booking.hold_expires_at)

    # ------------------------------------------------------------------
    # WP2-E-5-G-1e-2 — effective payment option availability
    # ------------------------------------------------------------------

    def test_effective_payment_options_default_pay_at_business_only(self):
        expected = [
            {'code': 'online', 'label': 'Pay online', 'available': False},
            {'code': 'pay_at_business', 'label': 'Pay at business',
             'available': True},
        ]
        options = self.business._get_effective_payment_options()
        self.assertEqual(options, expected)
        for item in options:
            self.assertEqual(set(item), {'code', 'label', 'available'})
        self.assertEqual(
            self.business._get_effective_payment_options(
                service=self.paid_service),
            expected)
        self.assertEqual(
            self.business._get_available_payment_option_codes(
                service=self.paid_service),
            {'pay_at_business'})

    def test_online_unavailable_without_razorpay_configuration(self):
        self.business.write({'payment_online_enabled': True})
        business_cls = type(self.env['appointment.business'])
        with patch.object(
                business_cls, '_is_razorpay_configured',
                return_value=False), patch.object(
                business_cls, '_is_razorpay_test_mode_verified',
                return_value=True):
            options = self.business._get_effective_payment_options(
                service=self.paid_service)
            self.assertFalse(options[0]['available'])
            self.assertTrue(options[1]['available'])
            with self.assertRaises(BookingServiceError) as error:
                self._create(
                    'online-no-config', payment_option='online')
            self.assertEqual(
                error.exception.code, 'PAYMENT_OPTION_NOT_AVAILABLE')
        self.assertEqual(self._customer_booking_count(), 0)
        self.assertFalse(self.Request.search([
            ('key', '=', 'online-no-config'),
        ]))
        # Pay at Business remains available.
        result = self._create(
            'pay-at-business-no-config', payment_option='pay_at_business')
        self.assertEqual(result['payment_option'], 'pay_at_business')

    def test_online_unavailable_with_incomplete_test_mode_verification(self):
        self.business.write({'payment_online_enabled': True})
        business_cls = type(self.env['appointment.business'])
        with patch.object(
                business_cls, '_is_razorpay_configured',
                return_value=True), patch.object(
                business_cls, '_is_razorpay_test_mode_verified',
                return_value=False):
            options = self.business._get_effective_payment_options(
                service=self.paid_service)
            self.assertFalse(options[0]['available'])
            self.assertTrue(options[1]['available'])
            with self.assertRaises(BookingServiceError) as error:
                self._create(
                    'online-test-mode-incomplete', payment_option='online')
            self.assertEqual(
                error.exception.code, 'PAYMENT_OPTION_NOT_AVAILABLE')
        self.assertEqual(self._customer_booking_count(), 0)
        self.assertFalse(self.Request.search([
            ('key', '=', 'online-test-mode-incomplete'),
        ]))

    def test_online_available_only_when_all_requirements_met(self):
        business_cls = type(self.env['appointment.business'])
        # Flag off: configuration and Test Mode alone are not enough.
        with patch.object(
                business_cls, '_is_razorpay_configured',
                return_value=True), patch.object(
                business_cls, '_is_razorpay_test_mode_verified',
                return_value=True):
            options = self.business._get_effective_payment_options()
            self.assertFalse(options[0]['available'])
            with self.assertRaises(BookingServiceError) as error:
                self._create(
                    'online-flag-off', payment_option='online')
            self.assertEqual(
                error.exception.code, 'PAYMENT_OPTION_NOT_AVAILABLE')
        # All requirements met: Online Payment becomes available.
        self.business.write({'payment_online_enabled': True})
        with self._online_ready():
            options = self.business._get_effective_payment_options(
                service=self.paid_service)
            self.assertEqual(options[0], {
                'code': 'online', 'label': 'Pay online',
                'available': True})
            self.assertEqual(
                self.business._get_available_payment_option_codes(
                    service=self.paid_service),
                {'online', 'pay_at_business'})
            result = self._create(
                'online-all-requirements', payment_option='online')
        booking = self.Booking.browse(result['booking_id'])
        self.assertEqual(booking.booking_status, 'pending_payment')
        self.assertEqual(booking.payment_option, 'online')
        self.assertTrue(booking.hold_expires_at)

    def test_disabled_pay_at_business_rejected(self):
        self.business.write({
            'payment_pay_at_business_enabled': False,
            'payment_online_enabled': True,
        })
        with self._online_ready():
            options = self.business._get_effective_payment_options(
                service=self.paid_service)
            self.assertFalse(options[1]['available'])
            self.assertTrue(options[0]['available'])
            with self.assertRaises(BookingServiceError) as error:
                self._create(
                    'pay-at-business-disabled',
                    payment_option='pay_at_business')
            self.assertEqual(
                error.exception.code, 'PAYMENT_OPTION_NOT_AVAILABLE')
            result = self._create(
                'online-when-pay-at-business-disabled',
                payment_option='online')
        self.assertEqual(result['payment_option'], 'online')
        self.assertEqual(self.Request.search_count([
            ('key', '=', 'pay-at-business-disabled'),
        ]), 0)

    def test_no_available_options_returns_payment_required(self):
        self.business.write({
            'payment_pay_at_business_enabled': False,
            'payment_online_enabled': False,
        })
        self.assertEqual(
            self.business._get_available_payment_option_codes(
                service=self.paid_service),
            set())
        for label, value in (
                ('pay-at-business', 'pay_at_business'),
                ('online', 'online'),
                ('null', None),
                ('omitted', self._OMITTED)):
            with self.subTest(case=label):
                with self.assertRaises(BookingServiceError) as error:
                    if value is self._OMITTED:
                        self._create('no-options-%s' % label)
                    else:
                        self._create(
                            'no-options-%s' % label, payment_option=value)
                self.assertEqual(
                    error.exception.code, 'PAYMENT_REQUIRED')
        self.assertEqual(self._customer_booking_count(), 0)
        self.assertFalse(self.Request.search([
            ('key', 'like', 'no-options-%'),
        ]))
        # Zero-payable booking still proceeds without an option.
        free = self._create(
            'no-options-free', service=self.free_service)
        self.assertIsNone(free['payment_option'])
        self.assertEqual(free['payment_status'], 'unpaid')

    def test_unavailable_selected_option_returns_option_not_available(self):
        with self.assertRaises(BookingServiceError) as error:
            self._create('online-unavailable', payment_option='online')
        self.assertEqual(
            error.exception.code, 'PAYMENT_OPTION_NOT_AVAILABLE')
        self.assertEqual(self._customer_booking_count(), 0)
        self.assertFalse(self.Request.search([
            ('key', '=', 'online-unavailable'),
        ]))
        result = self._create(
            'pay-at-business-available',
            payment_option='pay_at_business')
        self.assertEqual(result['payment_option'], 'pay_at_business')

    def test_service_level_restriction_is_respected_server_side(self):
        self.business.write({'payment_online_enabled': True})
        service_cls = type(self.env['appointment.service'])
        with self._online_ready(), patch.object(
                service_cls, '_get_allowed_payment_option_codes',
                return_value={'online'}):
            options = self.business._get_effective_payment_options(
                service=self.paid_service)
            self.assertTrue(options[0]['available'])
            self.assertFalse(options[1]['available'])
            with self.assertRaises(BookingServiceError) as error:
                self._create(
                    'service-restricted-pay-at-business',
                    payment_option='pay_at_business')
            self.assertEqual(
                error.exception.code, 'PAYMENT_OPTION_NOT_AVAILABLE')
            result = self._create(
                'service-restricted-online', payment_option='online')
        self.assertEqual(result['payment_option'], 'online')

    def test_reserve_atomic_fails_closed_for_unavailable_option(self):
        self.business.write({'payment_online_enabled': True})
        with self._online_ready(), patch.object(
                type(self.env['appointment.business']),
                '_is_razorpay_test_mode_verified', return_value=False):
            with self.assertRaises(ValidationError):
                self.Booking._reserve_atomic(
                    self.business, self.paid_service, self.customer,
                    self.test_date, '10:00', staff=self.staff,
                    payment_option='online')
        self.assertEqual(self._customer_booking_count(), 0)
