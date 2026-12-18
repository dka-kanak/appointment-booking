# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import date, datetime, timedelta
from unittest.mock import patch

from odoo import SUPERUSER_ID, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase

from ..services.booking_service import BookingServiceError


class TestAppointmentBookingIdempotency(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Business = cls.env['appointment.business']
        cls.Service = cls.env['appointment.service']
        cls.Staff = cls.env['appointment.staff']
        cls.Booking = cls.env['appointment.booking']
        cls.Request = cls.env['appointment.idempotency.request']
        cls.ServiceLayer = cls.env['appointment.booking.service']
        cls.customer = cls.env['res.partner'].create({'name': 'Idempotency Customer'})
        cls.other_customer = cls.env['res.partner'].create({'name': 'Other Idempotency Customer'})
        cls.business = cls.Business.create({
            'name': 'Idempotency Business', 'booking_enabled': True,
            'timezone': 'UTC',
        })
        cls.service = cls.Service.create({
            'name': 'Idempotency Service', 'business_id': cls.business.id,
            'duration': 30, 'booking_enabled': True,
            'currency_id': cls.business.currency_id.id,
        })
        cls.staff = cls.Staff.create({
            'name': 'Idempotency Staff', 'business_id': cls.business.id,
        })
        cls.service.write({'staff_ids': [(6, 0, [cls.staff.id])]})

    def _reserve_fixture_booking(self, business, service, customer,
                                 local_date, start_time, **kwargs):
        hour, minute = (int(part) for part in start_time.split(':')[:2])
        start = datetime.combine(local_date, datetime.min.time()).replace(
            hour=hour, minute=minute)
        return self.Booking.create({
            'business_id': business.id,
            'service_id': service.id,
            'staff_id': self.staff.id,
            'customer_id': customer.id,
            'appointment_date': local_date,
            'start_datetime': fields.Datetime.to_string(start),
            'end_datetime': fields.Datetime.to_string(start + timedelta(minutes=30)),
        })

    def _create(self, key, **kwargs):
        return self.ServiceLayer._create_booking(
            self.customer, self.business, self.service,
            date(2027, 1, 10), '11:00', staff=self.staff,
            idempotency_context=key, **kwargs)

    def test_same_key_and_same_request_replays_without_reserving_twice(self):
        with patch.object(type(self.Booking), '_reserve_atomic',
                          side_effect=self._reserve_fixture_booking) as reserve:
            first = self._create('same-request')
            replay = self._create('same-request')
        self.assertEqual(first, replay)
        self.assertEqual(reserve.call_count, 1)
        request = self.Request.search([('key', '=', 'same-request')])
        self.assertEqual(len(request), 1)
        self.assertEqual(request.state, 'completed')
        self.assertEqual(request.booking_id.id, first['booking_id'])
        self.assertNotIn('request_fingerprint', replay)
        self.assertNotIn('key', replay)

    def test_fingerprint_normalizes_local_time_defaults_and_answer_order(self):
        first_question = self.env['appointment.question'].create({
            'name': 'First canonical answer', 'business_id': self.business.id,
            'service_ids': [(6, 0, [self.service.id])], 'question_type': 'text',
        })
        second_question = self.env['appointment.question'].create({
            'name': 'Second canonical answer', 'business_id': self.business.id,
            'service_ids': [(6, 0, [self.service.id])], 'question_type': 'yesno',
        })
        _canonical_a, first_hash = self.ServiceLayer._canonical_booking_request(
            self.customer, self.business, self.service, date(2027, 1, 10),
            '11:00', self.staff, 'website', False,
            {str(first_question.id): 'text', str(second_question.id): False})
        _canonical_b, second_hash = self.ServiceLayer._canonical_booking_request(
            self.customer, self.business, self.service, '2027-01-10',
            '11:00:00', self.staff, 'website', '',
            {second_question.id: False, first_question.id: 'text'})
        self.assertEqual(first_hash, second_hash)

    def test_same_key_with_changed_material_input_is_domain_conflict(self):
        with patch.object(type(self.Booking), '_reserve_atomic',
                          side_effect=self._reserve_fixture_booking) as reserve:
            self._create('different-request', customer_notes='First note')
            with self.assertRaises(BookingServiceError) as error:
                self._create('different-request', customer_notes='Changed note')
        self.assertEqual(error.exception.code, 'IDEMPOTENCY_CONFLICT')
        self.assertEqual(reserve.call_count, 1)

    def test_answer_content_is_fingerprinted_and_persisted_atomically(self):
        question = self.env['appointment.question'].create({
            'name': 'Idempotency answer',
            'business_id': self.business.id,
            'service_ids': [(6, 0, [self.service.id])],
            'question_type': 'text',
            'is_required': True,
        })
        with patch.object(type(self.Booking), '_reserve_atomic',
                          side_effect=self._reserve_fixture_booking) as reserve:
            result = self._create('answer-key', answers={str(question.id): 'initial'})
            replay = self._create('answer-key', answers={question.id: 'initial'})
            with self.assertRaises(BookingServiceError) as error:
                self._create('answer-key', answers={question.id: 'changed'})
        self.assertEqual(result, replay)
        self.assertEqual(error.exception.code, 'IDEMPOTENCY_CONFLICT')
        self.assertEqual(reserve.call_count, 1)
        answer = self.env['appointment.answer'].search([
            ('booking_id', '=', result['booking_id']),
            ('question_id', '=', question.id),
        ])
        self.assertEqual(answer.get_typed_value(), 'initial')

    def test_same_key_is_scoped_to_authenticated_customer(self):
        with patch.object(type(self.Booking), '_reserve_atomic',
                          side_effect=self._reserve_fixture_booking) as reserve:
            first = self._create('customer-scoped')
            second = self.ServiceLayer._create_booking(
                self.other_customer, self.business, self.service,
                date(2027, 1, 10), '11:00', staff=self.staff,
                idempotency_context='customer-scoped')
        self.assertNotEqual(first['booking_id'], second['booking_id'])
        self.assertEqual(reserve.call_count, 2)
        requests = self.Request.search([('key', '=', 'customer-scoped')])
        self.assertEqual(len(requests), 2)
        self.assertEqual(set(requests.mapped('operation')), {'booking_create'})

    def test_retry_after_uncertain_response_replays_completed_booking(self):
        with patch.object(type(self.Booking), '_reserve_atomic',
                          side_effect=self._reserve_fixture_booking) as reserve:
            first_response = self._create('network-timeout')
            # The first result is treated as lost by the caller; same-key retry
            # reconstructs the whitelisted DTO from the stored booking pointer.
            retry_response = self._create('network-timeout')
        self.assertEqual(first_response, retry_response)
        self.assertEqual(reserve.call_count, 1)

    def test_failed_reservation_rolls_back_claim_and_booking(self):
        before = self.Booking.search_count([('customer_id', '=', self.customer.id)])
        with patch.object(type(self.Booking), '_reserve_atomic',
                          side_effect=ValidationError('slot unavailable')):
            with self.assertRaises(BookingServiceError):
                self._create('rolled-back')
        self.assertFalse(self.Request.search([('key', '=', 'rolled-back')]))
        self.assertEqual(
            self.Booking.search_count([('customer_id', '=', self.customer.id)]), before)

    def test_expired_key_reuse_restarts_claim_without_deleting_booking(self):
        now = fields.Datetime.to_datetime(fields.Datetime.now())
        values = self.Request._claim_values(
            self.customer, 'booking_create', 'expired-reuse', '0' * 64,
            now - timedelta(hours=30))
        values['expires_at'] = now - timedelta(hours=6)
        existing = self.Request.with_user(SUPERUSER_ID)._create_claim(
            values, token=self.Request._INTERNAL_TOKEN)
        with patch.object(type(self.Booking), '_reserve_atomic',
                          side_effect=self._reserve_fixture_booking):
            result = self._create('expired-reuse')
        existing.invalidate_recordset()
        self.assertEqual(existing.state, 'completed')
        self.assertEqual(existing.booking_id.id, result['booking_id'])
        self.assertNotEqual(existing.request_fingerprint, '0' * 64)
        self.assertEqual(self.Booking.search_count([
            ('id', '=', result['booking_id']), ('customer_id', '=', self.customer.id),
        ]), 1)

    def test_replay_helper_rejects_foreign_customer_and_service_scope(self):
        with patch.object(type(self.Booking), '_reserve_atomic',
                          side_effect=self._reserve_fixture_booking):
            first = self._create('replay-scope-key')
        booking = self.Booking.browse(first['booking_id'])
        with self.assertRaises(BookingServiceError) as error:
            self.ServiceLayer._replay_completed_booking(
                booking, self.other_customer, self.business, self.service)
        self.assertEqual(error.exception.code, 'BOOKING_NOT_FOUND')
        foreign_service = self.env['appointment.service'].browse(999999999)
        with self.assertRaises(BookingServiceError) as error:
            self.ServiceLayer._replay_completed_booking(
                booking, self.customer, self.business, foreign_service)
        self.assertEqual(error.exception.code, 'BOOKING_NOT_FOUND')

    def test_failed_validation_does_not_consume_key_for_valid_retry(self):
        with self.assertRaises(BookingServiceError) as error:
            self.ServiceLayer._create_booking(
                self.customer, self.business, self.service,
                date(2027, 1, 10), '25:00', staff=self.staff,
                idempotency_context='validation-not-consumed')
        self.assertEqual(error.exception.code, 'VALIDATION_ERROR')
        self.assertFalse(self.Request.search([
            ('key', '=', 'validation-not-consumed'),
        ]))
        with patch.object(type(self.Booking), '_reserve_atomic',
                          side_effect=self._reserve_fixture_booking) as reserve:
            result = self._create('validation-not-consumed')
        self.assertEqual(reserve.call_count, 1)
        self.assertTrue(self.Booking.browse(result['booking_id']).exists())
        request = self.Request.search([
            ('key', '=', 'validation-not-consumed'),
        ])
        self.assertEqual((len(request), request.state), (1, 'completed'))

    def test_same_key_cannot_replay_another_business_booking(self):
        other_business = self.Business.create({
            'name': 'Other Idempotency Business', 'booking_enabled': True,
            'timezone': 'UTC',
        })
        other_service = self.Service.create({
            'name': 'Other Idempotency Service',
            'business_id': other_business.id,
            'duration': 30, 'booking_enabled': True,
        })
        other_staff = self.Staff.create({
            'name': 'Other Idempotency Staff',
            'business_id': other_business.id,
        })
        other_service.write({'staff_ids': [(6, 0, [other_staff.id])]})
        with patch.object(type(self.Booking), '_reserve_atomic',
                          side_effect=self._reserve_fixture_booking) as reserve:
            first = self._create('cross-business-key')
            with self.assertRaises(BookingServiceError) as error:
                self.ServiceLayer._create_booking(
                    self.customer, other_business, other_service,
                    date(2027, 1, 10), '11:00', staff=other_staff,
                    idempotency_context='cross-business-key')
        self.assertEqual(error.exception.code, 'IDEMPOTENCY_CONFLICT')
        self.assertEqual(reserve.call_count, 1)
        self.assertFalse(self.Booking.search([
            ('business_id', '=', other_business.id),
        ]))
        self.assertEqual(self.Booking.browse(first['booking_id']).business_id,
                         self.business)

    def test_idempotency_records_reject_generic_orm_mutation(self):
        with self.assertRaises(AccessError):
            self.Request.create({})
        with self.assertRaises(AccessError):
            self.Request.browse().write({'state': 'completed'})
        with self.assertRaises(AccessError):
            self.Request.browse().unlink()

    def test_replay_does_not_expose_key_fingerprint_or_raw_answer(self):
        question = self.env['appointment.question'].create({
            'name': 'Sensitive response test',
            'business_id': self.business.id,
            'service_ids': [(6, 0, [self.service.id])],
            'question_type': 'text',
        })
        with patch.object(type(self.Booking), '_reserve_atomic',
                          side_effect=self._reserve_fixture_booking):
            result = self._create(
                'private-data-key', answers={question.id: 'private answer'})
        self.assertNotIn('key', result)
        self.assertNotIn('request_fingerprint', result)
        self.assertNotIn('answers', result)
        self.assertNotIn('private answer', repr(result))
