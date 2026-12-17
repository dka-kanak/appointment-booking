# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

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
