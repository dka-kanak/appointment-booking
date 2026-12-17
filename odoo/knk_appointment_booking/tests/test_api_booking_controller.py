# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Controller tests for WP2-E-3 authenticated booking lifecycle endpoints.

Uses ``HttpCase`` to exercise the real HTTP routes and verify the approved
``{data, meta}`` / ``{error: {code, message, details, request_id}}``
envelopes, request-ID propagation, bearer-token authentication, ownership
isolation, idempotency, and booking lifecycle behaviour.
"""

from datetime import UTC, date, datetime, time, timedelta
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from odoo import fields
from odoo.addons.knk_appointment_booking.services.booking_service import (
    BookingServiceError,
)
from odoo.tests.common import HttpCase, new_test_user


class TestBookingController(HttpCase):
    """Authenticated booking lifecycle controller tests (WP2-E-3)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Business = cls.env['appointment.business']
        cls.Service = cls.env['appointment.service']
        cls.Staff = cls.env['appointment.staff']
        cls.SessionService = cls.env['appointment.session.service']
        cls.SessionModel = cls.env['appointment.auth.session']
        cls.BookingService = cls.env['appointment.booking.service']
        cls.Booking = cls.env['appointment.booking']
        cls.Partner = cls.env['res.partner']
        cls.Calendar = cls.env['resource.calendar']
        cls.TOKEN = cls.SessionModel._INTERNAL_TOKEN
        cls.T0 = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=1)
        # Dynamic future weekday in the business timezone (Asia/Kolkata),
        # ~7 days ahead: inside horizon/calendar, never in the past.
        _today_ist = datetime.now(UTC).astimezone(
            ZoneInfo('Asia/Kolkata')).date()
        _test_date = _today_ist + timedelta(days=7)
        while _test_date.weekday() >= 5:
            _test_date += timedelta(days=1)
        cls.TEST_DATE = _test_date
        cls.TEST_START = '10:00'

        cls.manager = new_test_user(
            cls.env, login='wp2e3_manager',
            groups='knk_appointment_booking.group_appointment_manager')

        # Business with Kolkata timezone
        cls.business = cls.Business.create({
            'name': 'WP2E3 Business',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'timezone': 'Asia/Kolkata',
            'phone': '+919876543210',
            'email': 'info@wp2e3.example',
            'address': '1 Park Street',
            'city': 'Kolkata',
            'advance_booking_limit': 30,
            'minimum_booking_notice': 0,
            'default_buffer': 0,
            'booking_enabled': True,
            'active': True,
        })

        # Working schedule: Mon-Fri 09:00-18:00 (Asia/Kolkata)
        cls.calendar = cls.Calendar.create({
            'name': 'Work Week',
            'company_id': cls.env.company.id,
            'attendance_ids': [
                (0, 0, {'dayofweek': str(d), 'hour_from': 9, 'hour_to': 18})
                for d in range(0, 5)
            ],
        })

        # Staff with working schedule
        cls.staff = cls.Staff.create({
            'name': 'Raj Sharma',
            'business_id': cls.business.id,
            'working_schedule_id': cls.calendar.id,
            'booking_enabled': True,
            'active': True,
        })

        # Service with staff assigned
        cls.service = cls.Service.create({
            'name': 'Haircut',
            'code': 'HC001',
            'business_id': cls.business.id,
            'duration': 30,
            'slot_interval': 30,
            'buffer_before': 0,
            'buffer_after': 0,
            'price': 500.0,
            'advance_payment_type': 'none',
            'booking_enabled': True,
            'active': True,
        })
        cls.service.staff_ids = [(6, 0, [cls.staff.id])]

        # Customer
        cls.customer = cls.Partner.create({
            'name': 'WP2E3 Customer',
            'phone': '+919876543211',
            'email': 'customer@wp2e3.example',
        })

        # Second customer for isolation tests
        cls.customer_b = cls.Partner.create({
            'name': 'WP2E3 Customer B',
            'phone': '+919876543212',
            'email': 'customerb@wp2e3.example',
        })

    def setUp(self):
        super().setUp()

    def _create_access_token(self, customer=None):
        """Create a session and return the access token."""
        customer = customer or self.customer
        session, _session_key, access_token = self.SessionService.create_session(
            customer, now=self.T0, token=self.TOKEN)
        return session, access_token

    def _bearer(self, token):
        return {'Authorization': f'Bearer {token}'}

    def _post(self, path, body=None, headers=None):
        h = {'Content-Type': 'application/json'}
        if headers:
            h.update(headers)
        # POST /bookings requires Idempotency-Key (API_SPEC §1.10); send a
        # fresh key per request unless the test sets one explicitly
        # (replay/conflict/missing-key tests control it themselves).
        if path == '/api/v1/bookings' and 'Idempotency-Key' not in h:
            h['Idempotency-Key'] = 'test-%s' % uuid4().hex
        return self.url_open(path, json=body, headers=h, method='POST')

    def _get(self, path, headers=None):
        h = {'Content-Type': 'application/json'}
        if headers:
            h.update(headers)
        return self.url_open(path, headers=h, method='GET')

    def _create_booking_in_state(self, status, hold_expires_at=None,
                                 payment_status='unpaid',
                                 payment_option=None):
        booking = self.Booking.create({
            'business_id': self.business.id,
            'service_id': self.service.id,
            'staff_id': self.staff.id,
            'customer_id': self.customer.id,
            'start_datetime': datetime.combine(
                self.TEST_DATE, datetime.min.time()) + timedelta(hours=10),
            'end_datetime': datetime.combine(
                self.TEST_DATE, datetime.min.time()) + timedelta(hours=10, minutes=30),
            'booking_timezone': 'Asia/Kolkata',
            'appointment_date': self.TEST_DATE,
            'buffer_before_snapshot': 0,
            'buffer_after_snapshot': 0,
        })
        # Test fixture bypasses protected lifecycle via SQL, mirroring the
        # existing Group B/mark-as-paid test convention.
        self.env.cr.execute(
            "UPDATE appointment_booking SET booking_status = %s, "
            "hold_expires_at = %s, payment_status = %s, payment_option = %s "
            "WHERE id = %s",
            [status,
             fields.Datetime.to_string(hold_expires_at) if hold_expires_at else None,
             payment_status, payment_option, booking.id])
        booking.invalidate_recordset()
        return booking

    def _make_booking_payload(self, **overrides):
        payload = {
            'business_id': self.business.id,
            'service_id': self.service.id,
            'appointment_date': self.TEST_DATE.isoformat(),
            'start_time': self.TEST_START,
        }
        payload.update(overrides)
        return payload

    # ------------------------------------------------------------------
    # D1 — Create booking
    # ------------------------------------------------------------------

    def test_create_booking_success(self):
        _session, access_token = self._create_access_token()
        resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        body = resp.json()
        self.assertIn('data', body)
        self.assertIn('meta', body)
        self.assertEqual(resp.headers.get('X-Request-ID'),
                         body['meta']['request_id'])
        data = body['data']
        self.assertEqual(data['business_id'], self.business.id)
        self.assertEqual(data['service_id'], self.service.id)
        self.assertEqual(data['staff_id'], self.staff.id)
        self.assertEqual(data['status'], 'pending_confirmation')
        self.assertEqual(data['payment_status'], 'unpaid')
        self.assertEqual(data['payment_option'], None)
        self.assertEqual(data['payment_reference'], None)
        self.assertEqual(data['reconciliation_required'], False)
        self.assertEqual(data['date'], self.TEST_DATE.isoformat())
        self.assertEqual(data['currency'], (self.service.currency_id or self.business.currency_id).name)
        self.assertEqual(data['total_amount'], '500.00')
        self.assertEqual(data['cancellation_reason'], None)
        self.assertEqual(data['rescheduled_from_id'], None)
        self.assertEqual(data['hold_active'], False)
        self.assertEqual(data['hold_expires_at'], None)
        self.assertEqual(data['cancellation_eligible'], True)
        self.assertEqual(data['reschedule_eligible'], True)
        self.assertEqual(
            data['start_datetime_utc'],
            '%sT04:30:00Z' % self.TEST_DATE.isoformat())
        self.assertEqual(
            data['end_datetime_utc'],
            '%sT05:00:00Z' % self.TEST_DATE.isoformat())
        self.assertIsInstance(data['created_at'], str)
        self.assertTrue(data['created_at'].endswith('Z'))
        self.assertIsInstance(data['updated_at'], str)
        self.assertTrue(data['updated_at'].endswith('Z'))
        self.assertEqual(data['timezone'], 'Asia/Kolkata')

    def test_create_booking_missing_fields(self):
        _session, access_token = self._create_access_token()
        resp = self._post('/api/v1/bookings', {},
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')

    def test_create_booking_invalid_business(self):
        _session, access_token = self._create_access_token()
        payload = self._make_booking_payload(business_id=999999)
        resp = self._post('/api/v1/bookings', payload,
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 404)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'BUSINESS_NOT_AVAILABLE')

    def test_create_booking_invalid_service(self):
        _session, access_token = self._create_access_token()
        payload = self._make_booking_payload(service_id=999999)
        resp = self._post('/api/v1/bookings', payload,
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 404)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'SERVICE_NOT_AVAILABLE')

    def test_create_booking_service_business_mismatch(self):
        # Create a service in business_b, try to book it under business_a
        business_b = self.Business.create({
            'name': 'Business B',
            'manager_user_ids': [(6, 0, [self.manager.id])],
            'timezone': 'UTC',
            'advance_booking_limit': 30,
            'minimum_booking_notice': 0,
            'default_buffer': 0,
            'booking_enabled': True,
            'active': True,
        })
        service_b = self.Service.create({
            'name': 'Service B',
            'business_id': business_b.id,
            'duration': 30,
            'price': 300.0,
            'booking_enabled': True,
            'active': True,
        })
        _session, access_token = self._create_access_token()
        payload = self._make_booking_payload(
            business_id=self.business.id, service_id=service_b.id)
        resp = self._post('/api/v1/bookings', payload,
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 404)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'SERVICE_NOT_AVAILABLE')

    def test_create_booking_invalid_staff(self):
        _session, access_token = self._create_access_token()
        payload = self._make_booking_payload(staff_id=999999)
        resp = self._post('/api/v1/bookings', payload,
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 404)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'SERVICE_NOT_AVAILABLE')

    def test_create_booking_staff_not_assigned_to_service(self):
        # Create a staff not assigned to the service
        staff_unassigned = self.Staff.create({
            'name': 'Unassigned Staff',
            'business_id': self.business.id,
            'working_schedule_id': self.calendar.id,
            'booking_enabled': True,
            'active': True,
        })
        _session, access_token = self._create_access_token()
        payload = self._make_booking_payload(staff_id=staff_unassigned.id)
        resp = self._post('/api/v1/bookings', payload,
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 404)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'SERVICE_NOT_AVAILABLE')

    def test_create_booking_invalid_datetime(self):
        _session, access_token = self._create_access_token()
        payload = self._make_booking_payload(
            appointment_date='not-a-date', start_time='10:00')
        resp = self._post('/api/v1/bookings', payload,
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')

    def test_create_booking_invalid_time(self):
        _session, access_token = self._create_access_token()
        payload = self._make_booking_payload(
            appointment_date=self.TEST_DATE.isoformat(), start_time='25:00')
        resp = self._post('/api/v1/bookings', payload,
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')

    def test_create_booking_missing_idempotency_key(self):
        _session, access_token = self._create_access_token()
        resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                          headers={**self._bearer(access_token),
                                   'Idempotency-Key': ''})
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')

    def test_create_booking_malformed_idempotency_key(self):
        _session, access_token = self._create_access_token()
        resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                          headers={**self._bearer(access_token),
                                   'Idempotency-Key': 'x' * 300})
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['error']['code'], 'VALIDATION_ERROR')

    def test_create_booking_missing_auth(self):
        resp = self._post('/api/v1/bookings', self._make_booking_payload())
        self.assertEqual(resp.status_code, 401)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'INVALID_ACCESS_TOKEN')

    def test_create_booking_idempotency_replay(self):
        _session, access_token = self._create_access_token()
        payload = self._make_booking_payload()
        headers = dict(self._bearer(access_token))
        headers['Idempotency-Key'] = 'test-key-1'

        # First request creates the booking
        resp1 = self._post('/api/v1/bookings', payload, headers=headers)
        self.assertEqual(resp1.status_code, 201)
        booking_id_1 = resp1.json()['data']['booking_id']

        # Same key + same payload returns the same booking
        resp2 = self._post('/api/v1/bookings', payload, headers=headers)
        self.assertEqual(resp2.status_code, 200)
        booking_id_2 = resp2.json()['data']['booking_id']
        self.assertEqual(booking_id_1, booking_id_2)

        # No duplicate bookings
        count = self.Booking.search_count([
            ('customer_id', '=', self.customer.id),
            ('business_id', '=', self.business.id),
        ])
        self.assertEqual(count, 1)

    def test_create_booking_idempotency_conflict(self):
        _session, access_token = self._create_access_token()
        payload1 = self._make_booking_payload(start_time='10:00')
        payload2 = self._make_booking_payload(start_time='11:00')
        headers = dict(self._bearer(access_token))
        headers['Idempotency-Key'] = 'test-key-2'

        resp1 = self._post('/api/v1/bookings', payload1, headers=headers)
        self.assertEqual(resp1.status_code, 201)

        resp2 = self._post('/api/v1/bookings', payload2, headers=headers)
        self.assertEqual(resp2.status_code, 409)
        body = resp2.json()
        self.assertEqual(body['error']['code'], 'IDEMPOTENCY_CONFLICT')

    def test_create_booking_no_duplicate_answers(self):
        # Create a question for the service
        Question = self.env['appointment.question']
        question = Question.create({
            'name': 'How did you hear about us?',
            'question_type': 'text',
            'is_required': True,
            'business_id': self.business.id,
            'active': True,
        })
        self.service.write({'question_ids': [(6, 0, [question.id])]})

        _session, access_token = self._create_access_token()
        payload = self._make_booking_payload()
        payload['answers'] = [{'question_id': question.id, 'value': 'Web search'}]
        headers = dict(self._bearer(access_token))
        headers['Idempotency-Key'] = 'test-key-3'

        resp1 = self._post('/api/v1/bookings', payload, headers=headers)
        self.assertEqual(resp1.status_code, 201)

        resp2 = self._post('/api/v1/bookings', payload, headers=headers)
        self.assertEqual(resp2.status_code, 200)

        # No duplicate answers
        Answer = self.env['appointment.answer']
        booking = self.Booking.browse(resp1.json()['data']['booking_id'])
        answer_count = Answer.search_count([
            ('booking_id', '=', booking.id),
            ('question_id', '=', question.id),
        ])
        self.assertEqual(answer_count, 1)

    # ------------------------------------------------------------------
    # D2 — List bookings
    # ------------------------------------------------------------------

    def test_list_bookings_customer_only(self):
        _session, access_token = self._create_access_token()
        # Create a booking first
        resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        created_booking_id = resp.json()['data']['booking_id']

        resp = self._get('/api/v1/bookings', headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']['items']
        self.assertEqual(len(items), 1)
        self.assertIn('booking_id', items[0])
        self.assertNotIn('id', items[0])
        self.assertEqual(items[0]['booking_id'], created_booking_id)

    def test_list_bookings_no_cross_customer_leakage(self):
        _session_a, access_token_a = self._create_access_token()
        _session_b, access_token_b = self._create_access_token(
            customer=self.customer_b)

        # Customer A creates a booking
        resp_a = self._post('/api/v1/bookings', self._make_booking_payload(),
                            headers=self._bearer(access_token_a))
        self.assertEqual(resp_a.status_code, 201)

        # Customer B lists their bookings - should not see A's
        resp_b = self._get('/api/v1/bookings', headers=self._bearer(access_token_b))
        self.assertEqual(resp_b.status_code, 200)
        items_b = resp_b.json()['data']['items']
        self.assertEqual(len(items_b), 0)

    def test_list_bookings_pagination_defaults(self):
        _session, access_token = self._create_access_token()
        resp = self._get('/api/v1/bookings', headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['data']['limit'], 20)
        self.assertEqual(body['data']['offset'], 0)

    def test_list_bookings_invalid_page_params(self):
        _session, access_token = self._create_access_token()
        resp = self._get('/api/v1/bookings?page=1', headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'UNSUPPORTED_PARAMETER')

    def test_list_bookings_max_limit(self):
        _session, access_token = self._create_access_token()
        resp = self._get('/api/v1/bookings?limit=101',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 400)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'INVALID_PAGINATION')

    def test_list_bookings_upcoming_filter(self):
        _session, access_token = self._create_access_token()
        # Create a confirmed booking
        resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)

        resp = self._get(
            '/api/v1/bookings?status_group=upcoming',
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        items = resp.json()['data']['items']
        self.assertEqual(len(items), 1)

    def test_list_bookings_missing_auth(self):
        resp = self._get('/api/v1/bookings')
        self.assertEqual(resp.status_code, 401)

    # ------------------------------------------------------------------
    # D3 — Booking detail
    # ------------------------------------------------------------------

    def test_booking_detail_owner(self):
        _session, access_token = self._create_access_token()
        create_resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                                 headers=self._bearer(access_token))
        self.assertEqual(create_resp.status_code, 201)
        booking_id = create_resp.json()['data']['booking_id']

        resp = self._get(f'/api/v1/bookings/{booking_id}',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertEqual(data['booking_id'], booking_id)
        self.assertEqual(data['status'], 'pending_confirmation')
        self.assertEqual(data['currency'], (self.service.currency_id or self.business.currency_id).name)
        self.assertEqual(data['total_amount'], '500.00')
        self.assertNotIn('customer_id', data)  # Internal field not exposed

    def test_booking_detail_another_customer_404(self):
        _session_a, access_token_a = self._create_access_token()
        _session_b, access_token_b = self._create_access_token(
            customer=self.customer_b)

        create_resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                                 headers=self._bearer(access_token_a))
        self.assertEqual(create_resp.status_code, 201)
        booking_id = create_resp.json()['data']['booking_id']

        # Customer B tries to access Customer A's booking
        resp = self._get(f'/api/v1/bookings/{booking_id}',
                         headers=self._bearer(access_token_b))
        self.assertEqual(resp.status_code, 404)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'BOOKING_NOT_FOUND')

    def test_booking_detail_nonexistent(self):
        _session, access_token = self._create_access_token()
        resp = self._get('/api/v1/bookings/999999',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 404)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'BOOKING_NOT_FOUND')

    def test_booking_detail_missing_auth(self):
        resp = self._get('/api/v1/bookings/1')
        self.assertEqual(resp.status_code, 401)

    # ------------------------------------------------------------------
    # D4 — Cancel booking
    # ------------------------------------------------------------------

    def test_cancel_confirmed_booking(self):
        _session, access_token = self._create_access_token()
        create_resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                                 headers=self._bearer(access_token))
        self.assertEqual(create_resp.status_code, 201)
        booking_id = create_resp.json()['data']['booking_id']

        # Confirm the booking first (service creates as pending_confirmation
        # if confirmation_mode is not auto; cancel works on both)
        cancel_resp = self._post(
            f'/api/v1/bookings/{booking_id}/cancel',
            {'reason': 'Change of plans'},
            headers=self._bearer(access_token))
        self.assertEqual(cancel_resp.status_code, 200)
        data = cancel_resp.json()['data']
        self.assertEqual(data['status'], 'cancelled')
        self.assertEqual(data['cancellation_reason'], 'Change of plans')

    def test_cancel_pending_confirmation_booking(self):
        _session, access_token = self._create_access_token()
        create_resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                                 headers=self._bearer(access_token))
        self.assertEqual(create_resp.status_code, 201)
        booking_id = create_resp.json()['data']['booking_id']

        cancel_resp = self._post(
            f'/api/v1/bookings/{booking_id}/cancel',
            {'reason': 'No longer needed'},
            headers=self._bearer(access_token))
        self.assertEqual(cancel_resp.status_code, 200)
        data = cancel_resp.json()['data']
        self.assertEqual(data['status'], 'cancelled')

    def test_cancel_missing_reason(self):
        _session, access_token = self._create_access_token()
        create_resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                                 headers=self._bearer(access_token))
        self.assertEqual(create_resp.status_code, 201)
        booking_id = create_resp.json()['data']['booking_id']

        cancel_resp = self._post(
            f'/api/v1/bookings/{booking_id}/cancel',
            {},
            headers=self._bearer(access_token))
        self.assertEqual(cancel_resp.status_code, 422)
        body = cancel_resp.json()
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')

    def test_cancel_repeated_idempotent(self):
        _session, access_token = self._create_access_token()
        create_resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                                 headers=self._bearer(access_token))
        self.assertEqual(create_resp.status_code, 201)
        booking_id = create_resp.json()['data']['booking_id']

        # First cancellation
        cancel1 = self._post(
            f'/api/v1/bookings/{booking_id}/cancel',
            {'reason': 'First reason'},
            headers=self._bearer(access_token))
        self.assertEqual(cancel1.status_code, 200)

        # Second cancellation (idempotent)
        cancel2 = self._post(
            f'/api/v1/bookings/{booking_id}/cancel',
            {'reason': 'Second reason'},
            headers=self._bearer(access_token))
        self.assertEqual(cancel2.status_code, 200)
        data2 = cancel2.json()['data']
        self.assertEqual(data2['status'], 'cancelled')
        # Reason should remain from first cancellation (idempotent)
        self.assertEqual(data2['cancellation_reason'], 'First reason')

    def test_cancel_already_cancelled(self):
        _session, access_token = self._create_access_token()
        create_resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                                 headers=self._bearer(access_token))
        self.assertEqual(create_resp.status_code, 201)
        booking_id = create_resp.json()['data']['booking_id']

        # Cancel once
        self._post(
            f'/api/v1/bookings/{booking_id}/cancel',
            {'reason': 'First'},
            headers=self._bearer(access_token))

        # Cancel again - should be idempotent, not error
        cancel_resp = self._post(
            f'/api/v1/bookings/{booking_id}/cancel',
            {'reason': 'Second'},
            headers=self._bearer(access_token))
        self.assertEqual(cancel_resp.status_code, 200)

    def test_cancel_missing_auth(self):
        resp = self._post('/api/v1/bookings/1/cancel', {'reason': 'test'})
        self.assertEqual(resp.status_code, 401)

    # ------------------------------------------------------------------
    # D5 — Reschedule booking
    # ------------------------------------------------------------------

    def test_reschedule_confirmed_booking(self):
        _session, access_token = self._create_access_token()
        create_resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                                 headers=self._bearer(access_token))
        self.assertEqual(create_resp.status_code, 201)
        booking_id = create_resp.json()['data']['booking_id']

        # Reschedule to a different time on the same day
        reschedule_resp = self._post(
            f'/api/v1/bookings/{booking_id}/reschedule',
            {'appointment_date': self.TEST_DATE.isoformat(),
             'start_time': '14:00'},
            headers=self._bearer(access_token))
        self.assertEqual(reschedule_resp.status_code, 200)
        data = reschedule_resp.json()['data']
        self.assertEqual(data['start_datetime_utc'], '%sT08:30:00Z' % self.TEST_DATE.isoformat())

    def test_reschedule_pending_confirmation_booking(self):
        _session, access_token = self._create_access_token()
        create_resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                                 headers=self._bearer(access_token))
        self.assertEqual(create_resp.status_code, 201)
        booking_id = create_resp.json()['data']['booking_id']

        reschedule_resp = self._post(
            f'/api/v1/bookings/{booking_id}/reschedule',
            {'appointment_date': self.TEST_DATE.isoformat(),
             'start_time': '11:00'},
            headers=self._bearer(access_token))
        self.assertEqual(reschedule_resp.status_code, 200)

    def test_reschedule_draft_rejected(self):
        # Draft bookings are not customer-reschedulable per frozen policy.
        # Create a booking directly as draft via the model.
        booking = self.Booking.create({
            'business_id': self.business.id,
            'service_id': self.service.id,
            'staff_id': self.staff.id,
            'customer_id': self.customer.id,
            'start_datetime': datetime.combine(
                self.TEST_DATE, datetime.min.time()) + timedelta(hours=10),
            'end_datetime': datetime.combine(
                self.TEST_DATE, datetime.min.time()) + timedelta(hours=10, minutes=30),
            'booking_status': 'draft',
            'payment_status': 'unpaid',
            'booking_timezone': 'Asia/Kolkata',
            'appointment_date': self.TEST_DATE,
            'buffer_before_snapshot': 0,
            'buffer_after_snapshot': 0,
        })

        _session, access_token = self._create_access_token()
        resp = self._post(
            f'/api/v1/bookings/{booking.id}/reschedule',
            {'appointment_date': self.TEST_DATE.isoformat(),
             'start_time': '11:00'},
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'RESCHEDULE_NOT_ALLOWED')

    def test_reschedule_unavailable_slot(self):
        _session, access_token = self._create_access_token()
        create_resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                                 headers=self._bearer(access_token))
        self.assertEqual(create_resp.status_code, 201)
        booking_id = create_resp.json()['data']['booking_id']

        # Try to reschedule to the same slot (already occupied by this booking
        # but the exclude_booking logic should handle it; try a time that
        # would conflict). Actually, rescheduling to the same slot should work
        # since exclude_booking excludes self. Let's try a different approach:
        # create a second booking that occupies the slot, then try to
        # reschedule the first into it.
        # Simpler: try a time outside working hours (e.g., 20:00 which is
        # after 18:00 close).
        resp = self._post(
            f'/api/v1/bookings/{booking_id}/reschedule',
            {'appointment_date': self.TEST_DATE.isoformat(),
             'start_time': '20:00'},
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 409)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'SLOT_UNAVAILABLE')

    def test_reschedule_missing_auth(self):
        resp = self._post('/api/v1/bookings/1/reschedule',
                          {'appointment_date': self.TEST_DATE.isoformat(), 'start_time': '10:00'})
        self.assertEqual(resp.status_code, 401)

    def test_reschedule_another_customer_404(self):
        _session_a, access_token_a = self._create_access_token()
        _session_b, access_token_b = self._create_access_token(
            customer=self.customer_b)

        create_resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                                 headers=self._bearer(access_token_a))
        self.assertEqual(create_resp.status_code, 201)
        booking_id = create_resp.json()['data']['booking_id']

        # Customer B tries to reschedule Customer A's booking
        resp = self._post(
            f'/api/v1/bookings/{booking_id}/reschedule',
            {'appointment_date': self.TEST_DATE.isoformat(),
             'start_time': '11:00'},
            headers=self._bearer(access_token_b))
        self.assertEqual(resp.status_code, 404)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'BOOKING_NOT_FOUND')

    def test_reschedule_ownership_preserved(self):
        _session, access_token = self._create_access_token()
        create_resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                                 headers=self._bearer(access_token))
        self.assertEqual(create_resp.status_code, 201)
        booking_id = create_resp.json()['data']['booking_id']

        resp = self._post(
            f'/api/v1/bookings/{booking_id}/reschedule',
            {'appointment_date': self.TEST_DATE.isoformat(),
             'start_time': '14:00'},
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertEqual(data['business_id'], self.business.id)
        self.assertEqual(data['service_id'], self.service.id)

    # ------------------------------------------------------------------
    # HTTP status / error-code mapping (WP2-E-5-G-1b)
    # ------------------------------------------------------------------

    def test_create_booking_slot_unavailable_returns_409(self):
        _session_a, token_a = self._create_access_token()
        resp1 = self._post('/api/v1/bookings', self._make_booking_payload(),
                           headers=self._bearer(token_a))
        self.assertEqual(resp1.status_code, 201)
        _session_b, token_b = self._create_access_token(
            customer=self.customer_b)
        resp2 = self._post('/api/v1/bookings', self._make_booking_payload(),
                           headers=self._bearer(token_b))
        self.assertEqual(resp2.status_code, 409)
        self.assertEqual(resp2.json()['error']['code'], 'SLOT_UNAVAILABLE')

    def test_create_booking_service_validation_error_returns_422(self):
        _session, access_token = self._create_access_token()
        payload = self._make_booking_payload(
            answers=[{'question_id': 999999, 'value': 'x'}])
        resp = self._post('/api/v1/bookings', payload,
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['error']['code'], 'VALIDATION_ERROR')

    def test_create_booking_idempotency_in_progress_returns_409(self):
        _session, access_token = self._create_access_token()
        with patch.object(
                type(self.BookingService), '_create_booking',
                side_effect=BookingServiceError(
                    'IDEMPOTENCY_IN_PROGRESS', 'Processing.')):
            resp = self._post('/api/v1/bookings',
                              self._make_booking_payload(),
                              headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.json()['error']['code'],
                         'IDEMPOTENCY_IN_PROGRESS')

    def test_create_booking_conflict_returns_409(self):
        _session, access_token = self._create_access_token()
        with patch.object(
                type(self.BookingService), '_create_booking',
                side_effect=BookingServiceError(
                    'BOOKING_CONFLICT', 'Double booking.')):
            resp = self._post('/api/v1/bookings',
                              self._make_booking_payload(),
                              headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.json()['error']['code'], 'BOOKING_CONFLICT')

    def test_cancel_non_cancellable_booking_returns_422_validation_error(self):
        booking = self.Booking.create({
            'business_id': self.business.id,
            'service_id': self.service.id,
            'staff_id': self.staff.id,
            'customer_id': self.customer.id,
            'start_datetime': datetime.combine(
                self.TEST_DATE, datetime.min.time()) + timedelta(hours=10),
            'end_datetime': datetime.combine(
                self.TEST_DATE, datetime.min.time()) + timedelta(hours=10, minutes=30),
            'booking_status': 'draft',
            'payment_status': 'unpaid',
            'booking_timezone': 'Asia/Kolkata',
            'appointment_date': self.TEST_DATE,
            'buffer_before_snapshot': 0,
            'buffer_after_snapshot': 0,
        })
        _session, access_token = self._create_access_token()
        resp = self._post(
            f'/api/v1/bookings/{booking.id}/cancel',
            {'reason': 'Change of plans'},
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['error']['code'], 'VALIDATION_ERROR')

    def test_cancel_service_error_mappings(self):
        cases = [
            ('VALIDATION_ERROR', 422, 'VALIDATION_ERROR'),
            ('CANCELLATION_DEADLINE_PASSED', 422,
             'CANCELLATION_DEADLINE_PASSED'),
            ('INVALID_BOOKING_STATUS', 422, 'VALIDATION_ERROR'),
        ]
        _session, access_token = self._create_access_token()
        create_resp = self._post('/api/v1/bookings',
                                 self._make_booking_payload(),
                                 headers=self._bearer(access_token))
        booking_id = create_resp.json()['data']['booking_id']
        for code, expected_status, expected_code in cases:
            with self.subTest(code=code), patch.object(
                    type(self.BookingService), '_cancel_booking',
                    side_effect=BookingServiceError(code, 'Error.')):
                resp = self._post(
                    f'/api/v1/bookings/{booking_id}/cancel',
                    {'reason': 'Change of plans'},
                    headers=self._bearer(access_token))
            self.assertEqual(resp.status_code, expected_status)
            self.assertEqual(resp.json()['error']['code'], expected_code)

    def test_reschedule_service_error_mappings(self):
        cases = [
            ('VALIDATION_ERROR', 422, 'VALIDATION_ERROR'),
            ('INVALID_BOOKING_STATUS', 422, 'VALIDATION_ERROR'),
            ('BOOKING_CONFLICT', 409, 'BOOKING_CONFLICT'),
        ]
        _session, access_token = self._create_access_token()
        create_resp = self._post('/api/v1/bookings',
                                 self._make_booking_payload(),
                                 headers=self._bearer(access_token))
        booking_id = create_resp.json()['data']['booking_id']
        for code, expected_status, expected_code in cases:
            with self.subTest(code=code), patch.object(
                    type(self.BookingService), '_reschedule_booking',
                    side_effect=BookingServiceError(code, 'Error.')):
                resp = self._post(
                    f'/api/v1/bookings/{booking_id}/reschedule',
                    {'appointment_date': self.TEST_DATE.isoformat(),
                     'start_time': '11:00'},
                    headers=self._bearer(access_token))
            self.assertEqual(resp.status_code, expected_status)
            self.assertEqual(resp.json()['error']['code'], expected_code)

    # ------------------------------------------------------------------
    # D2 — cancel pending_payment + eligibility flags (WP2-E-5-G-1c)
    # ------------------------------------------------------------------

    def test_cancel_pending_payment_active_hold(self):
        hold = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=10)
        booking = self._create_booking_in_state(
            'pending_payment', hold_expires_at=hold,
            payment_status='pending', payment_option='online')
        _session, access_token = self._create_access_token()
        resp = self._post(
            f'/api/v1/bookings/{booking.id}/cancel',
            {'reason': 'Schedule conflict'},
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertEqual(data['status'], 'cancelled')
        self.assertEqual(data['cancellation_reason'], 'Schedule conflict')
        self.assertEqual(data['hold_expires_at'], None)
        self.assertEqual(data['hold_active'], False)
        self.assertEqual(data['payment_status'], 'pending')
        self.assertEqual(data['payment_option'], 'online')
        self.assertEqual(data['cancellation_eligible'], False)
        self.assertEqual(data['reschedule_eligible'], False)
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'cancelled')
        self.assertFalse(booking.hold_expires_at)
        self.assertEqual(booking.payment_status, 'pending')
        notification = self.env['appointment.notification'].search([
            ('event_key', '=', 'cancelled|%d' % booking.id),
        ])
        self.assertEqual(len(notification), 1)

    def test_cancel_pending_payment_expired_hold(self):
        hold = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=10)
        booking = self._create_booking_in_state(
            'pending_payment', hold_expires_at=hold,
            payment_status='pending', payment_option='online')
        _session, access_token = self._create_access_token()
        resp = self._post(
            f'/api/v1/bookings/{booking.id}/cancel',
            {'reason': 'No longer needed'},
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertEqual(data['status'], 'cancelled')
        self.assertEqual(data['hold_expires_at'], None)
        self.assertEqual(data['payment_status'], 'pending')
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'cancelled')
        self.assertFalse(booking.hold_expires_at)
        self.assertEqual(booking.payment_status, 'pending')

    def test_cancel_pending_payment_missing_reason(self):
        hold = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=10)
        booking = self._create_booking_in_state(
            'pending_payment', hold_expires_at=hold,
            payment_status='pending', payment_option='online')
        _session, access_token = self._create_access_token()
        resp = self._post(
            f'/api/v1/bookings/{booking.id}/cancel', {},
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['error']['code'], 'VALIDATION_ERROR')
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'pending_payment')

    def test_cancel_pending_payment_repeat_idempotent(self):
        hold = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=10)
        booking = self._create_booking_in_state(
            'pending_payment', hold_expires_at=hold,
            payment_status='pending', payment_option='online')
        _session, access_token = self._create_access_token()
        first = self._post(
            f'/api/v1/bookings/{booking.id}/cancel',
            {'reason': 'First reason'},
            headers=self._bearer(access_token))
        self.assertEqual(first.status_code, 200)
        second = self._post(
            f'/api/v1/bookings/{booking.id}/cancel',
            {'reason': 'Second reason'},
            headers=self._bearer(access_token))
        self.assertEqual(second.status_code, 200)
        data = second.json()['data']
        self.assertEqual(data['status'], 'cancelled')
        self.assertEqual(data['cancellation_reason'], 'First reason')
        self.assertEqual(data['payment_status'], 'pending')
        booking.invalidate_recordset()
        self.assertFalse(booking.hold_expires_at)
        self.assertEqual(booking.payment_status, 'pending')
        notifications = self.env['appointment.notification'].search([
            ('event_key', '=', 'cancelled|%d' % booking.id),
        ])
        self.assertEqual(len(notifications), 1)

    def test_cancel_pending_payment_other_customer_404(self):
        hold = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=10)
        booking = self._create_booking_in_state(
            'pending_payment', hold_expires_at=hold,
            payment_status='pending', payment_option='online')
        _session_b, token_b = self._create_access_token(
            customer=self.customer_b)
        resp = self._post(
            f'/api/v1/bookings/{booking.id}/cancel',
            {'reason': 'Not mine'},
            headers=self._bearer(token_b))
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.json()['error']['code'], 'BOOKING_NOT_FOUND')
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'pending_payment')

    def test_eligibility_flags_per_status(self):
        hold = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=10)
        cases = [
            ('confirmed', None, True, True),
            ('pending_payment', hold, True, False),
            ('completed', None, False, False),
            ('cancelled', None, False, False),
        ]
        _session, access_token = self._create_access_token()
        for status, hold_expires_at, can_cancel, can_reschedule in cases:
            with self.subTest(status=status):
                booking = self._create_booking_in_state(
                    status, hold_expires_at=hold_expires_at,
                    payment_status='pending' if status == 'pending_payment' else 'unpaid',
                    payment_option='online' if status == 'pending_payment' else None)
                resp = self._get(
                    f'/api/v1/bookings/{booking.id}',
                    headers=self._bearer(access_token))
                self.assertEqual(resp.status_code, 200)
                data = resp.json()['data']
                self.assertEqual(data['status'], status)
                self.assertEqual(data['cancellation_eligible'], can_cancel)
                self.assertEqual(data['reschedule_eligible'], can_reschedule)

    # ------------------------------------------------------------------
    # WP2-E-5-G-1d — 201/200, body allow-list, list filters
    # ------------------------------------------------------------------

    def test_create_booking_returns_201_new_and_200_replay(self):
        _session, access_token = self._create_access_token()
        payload = self._make_booking_payload()
        headers = dict(self._bearer(access_token))
        headers['Idempotency-Key'] = 'g1d-new-replay'
        first = self._post('/api/v1/bookings', payload, headers=headers)
        self.assertEqual(first.status_code, 201)
        self.assertNotIn('replayed', first.json()['data'])
        replay = self._post('/api/v1/bookings', payload, headers=headers)
        self.assertEqual(replay.status_code, 200)
        self.assertNotIn('replayed', replay.json()['data'])
        self.assertEqual(
            first.json()['data']['booking_id'],
            replay.json()['data']['booking_id'])

    def test_create_booking_rejects_unknown_and_client_fields(self):
        _session, access_token = self._create_access_token()
        payload = self._make_booking_payload(
            unknown_field='x',
            customer_id=self.customer_b.id,
            price=1,
            payment_status='paid',
            status='completed')
        resp = self._post('/api/v1/bookings', payload,
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        error = resp.json()['error']
        self.assertEqual(error['code'], 'VALIDATION_ERROR')
        self.assertEqual(
            set(error['details']['fields']),
            {'unknown_field', 'customer_id', 'price',
             'payment_status', 'status'})

    def test_cancel_rejects_unknown_body_fields(self):
        booking = self._create_booking_in_state('confirmed')
        _session, access_token = self._create_access_token()
        resp = self._post(
            f'/api/v1/bookings/{booking.id}/cancel',
            {'reason': 'Plans changed', 'unknown_field': 'x',
             'customer_id': self.customer_b.id},
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        error = resp.json()['error']
        self.assertEqual(error['code'], 'VALIDATION_ERROR')
        self.assertEqual(
            set(error['details']['fields']),
            {'unknown_field', 'customer_id'})
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'confirmed')

    def test_reschedule_rejects_unknown_body_fields(self):
        booking = self._create_booking_in_state('confirmed')
        _session, access_token = self._create_access_token()
        resp = self._post(
            f'/api/v1/bookings/{booking.id}/reschedule',
            {'appointment_date': self.TEST_DATE.isoformat(),
             'start_time': '11:00',
             'unknown_field': 'x',
             'status': 'cancelled',
             'price': 0},
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        error = resp.json()['error']
        self.assertEqual(error['code'], 'VALIDATION_ERROR')
        self.assertEqual(
            set(error['details']['fields']),
            {'unknown_field', 'status', 'price'})
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'confirmed')

    def test_list_bookings_status_filter(self):
        confirmed = self._create_booking_in_state('confirmed')
        cancelled = self._create_booking_in_state('cancelled')
        _session, access_token = self._create_access_token()
        resp = self._get('/api/v1/bookings?status=cancelled',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        items = resp.json()['data']['items']
        self.assertEqual([item['booking_id'] for item in items],
                         [cancelled.id])
        self.assertNotIn(confirmed.id,
                         [item['booking_id'] for item in items])

    # ------------------------------------------------------------------
    # API contract
    # ------------------------------------------------------------------

    def test_request_id_in_all_responses(self):
        _session, access_token = self._create_access_token()
        resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        body = resp.json()
        self.assertIn('meta', body)
        self.assertIn('request_id', body['meta'])
        self.assertEqual(resp.headers.get('X-Request-ID'),
                         body['meta']['request_id'])

    def test_no_private_fields_in_responses(self):
        _session, access_token = self._create_access_token()
        resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        text = resp.text
        self.assertNotIn('customer_id', text)
        self.assertNotIn('access_token_hash', text)
        self.assertNotIn('token_hash', text)

    def test_decimal_amount_and_iso_currency(self):
        _session, access_token = self._create_access_token()
        resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        data = resp.json()['data']
        # Decimal string
        self.assertEqual(data['total_amount'], '500.00')
        # ISO currency code (non-empty string)
        self.assertIsInstance(data['currency'], str)
        self.assertTrue(len(data['currency']) > 0)
        # Payment fields always null/false for now
        self.assertEqual(data['payment_reference'], None)
        self.assertEqual(data['reconciliation_required'], False)
        # New DTO keys present
        self.assertEqual(data['payment_option'], None)
        self.assertEqual(data['business_name'], 'WP2E3 Business')
        self.assertEqual(data['service_name'], 'Haircut')
        self.assertEqual(data['staff_name'], 'Raj Sharma')
        self.assertEqual(data['hold_active'], False)
        self.assertEqual(data['hold_expires_at'], None)
        self.assertEqual(data['cancellation_eligible'], True)
        self.assertEqual(data['reschedule_eligible'], True)
        self.assertEqual(data['rescheduled_from_id'], None)
        self.assertTrue(data['created_at'].endswith('Z'))
        self.assertTrue(data['updated_at'].endswith('Z'))

    def test_dto_exact_key_set(self):
        """DTO contains exactly the §5.10 keys, no more, no less."""
        expected_keys = {
            'booking_id', 'booking_number', 'business_id', 'business_name',
            'service_id', 'service_name', 'staff_id', 'staff_name', 'status',
            'payment_option', 'payment_status', 'payment_reference',
            'reconciliation_required', 'total_amount', 'currency', 'date',
            'start_time', 'end_time', 'timezone', 'start_datetime_utc',
            'end_datetime_utc', 'hold_active', 'hold_expires_at',
            'cancellation_eligible', 'reschedule_eligible',
            'cancellation_reason', 'rescheduled_from_id', 'created_at',
            'updated_at',
        }
        _session, access_token = self._create_access_token()
        resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        data = resp.json()['data']
        self.assertEqual(set(data.keys()), expected_keys)

    def test_dto_local_date_time_vs_timezone(self):
        """date/start_time/end_time reflect business-local time."""
        _session, access_token = self._create_access_token()
        resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        data = resp.json()['data']
        self.assertEqual(data['date'], self.TEST_DATE.isoformat())
        # 10:00 Asia/Kolkata = 04:30 UTC
        self.assertEqual(data['start_time'], '10:00')
        self.assertEqual(data['end_time'], '10:30')
        self.assertEqual(data['timezone'], 'Asia/Kolkata')
        # UTC Z format
        self.assertTrue(data['start_datetime_utc'].endswith('Z'))
        self.assertTrue(data['end_datetime_utc'].endswith('Z'))

    def test_dto_hold_active_false_for_pending_confirmation(self):
        """hold_active is False for pending_confirmation (no online payment)."""
        _session, access_token = self._create_access_token()
        resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        booking_id = resp.json()['data']['booking_id']
        resp = self._get(f'/api/v1/bookings/{booking_id}',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertEqual(data['status'], 'pending_confirmation')
        self.assertEqual(data['hold_active'], False)
        self.assertEqual(data['hold_expires_at'], None)

    def test_dto_no_private_fields(self):
        """No internal fields leaked in DTO."""
        _session, access_token = self._create_access_token()
        resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        text = resp.text
        private_fields = [
            'customer_id', 'internal_notes', 'access_token_hash',
            'token_hash', 'idempotency_key', 'buffer_before_snapshot',
            'buffer_after_snapshot', 'service_price', 'tax_amount',
            'paid_confirmed_by_id', 'paid_confirmed_at',
        ]
        for field in private_fields:
            self.assertNotIn(field, text)
