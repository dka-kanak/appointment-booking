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
from odoo.addons.knk_appointment_booking.controllers.booking_controller import (
    _booking_dto_from_record,
    _booking_dto_from_result,
)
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
        cls.T0 = datetime.now(UTC).replace(tzinfo=None)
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

    def _create_access_token(self, customer=None, now=None):
        """Create a session and return the access token."""
        customer = customer or self.customer
        session, _session_key, access_token = self.SessionService.create_session(
            customer, now=now or self.T0, token=self.TOKEN)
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
                                 payment_option=None, customer=None,
                                 start_datetime=None):
        start_dt = start_datetime or (
            datetime.combine(
                self.TEST_DATE, datetime.min.time()) + timedelta(hours=10))
        booking = self.Booking.create({
            'business_id': self.business.id,
            'service_id': self.service.id,
            'staff_id': self.staff.id,
            'customer_id': (customer or self.customer).id,
            'start_datetime': start_dt,
            'end_datetime': start_dt + timedelta(minutes=30),
            'booking_timezone': 'Asia/Kolkata',
            'appointment_date': start_dt.date(),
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
            'payment_option': 'pay_at_business',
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
        self.assertEqual(data['payment_option'], 'pay_at_business')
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

    def test_create_booking_valid_staff_id_int_and_null(self):
        _session, access_token = self._create_access_token()
        resp = self._post(
            '/api/v1/bookings',
            self._make_booking_payload(staff_id=self.staff.id),
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()['data']['staff_id'], self.staff.id)

        resp = self._post(
            '/api/v1/bookings',
            self._make_booking_payload(
                staff_id=None, start_time='11:00'),
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        data = resp.json()['data']
        self.assertEqual(data['staff_id'], self.staff.id)
        self.assertEqual(data['date'], self.TEST_DATE.isoformat())

    def test_create_booking_invalid_staff_id_types_rejected(self):
        _session, access_token = self._create_access_token()
        cases = [
            ('non_numeric_string', 'not-a-staff-id'),
            ('numeric_string', str(self.staff.id)),
            ('bool_true', True),
            ('bool_false', False),
            ('float', float(self.staff.id)),
            ('zero', 0),
            ('negative', -1),
            ('list', [self.staff.id]),
            ('dict', {'id': self.staff.id}),
        ]
        for label, value in cases:
            with self.subTest(case=label):
                resp = self._post(
                    '/api/v1/bookings',
                    self._make_booking_payload(staff_id=value),
                    headers=self._bearer(access_token))
                self.assertEqual(resp.status_code, 422)
                body = resp.json()
                self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')
                self.assertEqual(
                    body['error']['request_id'], body['meta']['request_id'])
                self.assertEqual(
                    resp.headers.get('X-Request-ID'),
                    body['meta']['request_id'])
                self.assertIn(
                    'staff_id', body['error']['details'].get('fields', {}))
        self.assertEqual(self.Booking.search_count([
            ('customer_id', '=', self.customer.id),
        ]), 0)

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
        self.assertEqual(body['error']['code'], 'UNAUTHENTICATED')

    def test_create_booking_expired_access_token(self):
        # T6.4 cross-controller: genuine-but-expired token on the booking
        # protected route -> exact 401 TOKEN_EXPIRED (not UNAUTHENTICATED).
        _session, access_token = self._create_access_token(
            now=self.T0 - timedelta(hours=2))
        resp = self._post('/api/v1/bookings', self._make_booking_payload(),
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.json()['error']['code'], 'TOKEN_EXPIRED')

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
        items = body['data']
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
        items_b = resp_b.json()['data']
        self.assertEqual(len(items_b), 0)

    def test_list_bookings_pagination_defaults(self):
        _session, access_token = self._create_access_token()
        resp = self._get('/api/v1/bookings', headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        # Pagination metadata lives in meta, not data (API_SPEC §1.7).
        self.assertEqual(body['meta']['limit'], 20)
        self.assertEqual(body['meta']['offset'], 0)

    def test_list_bookings_invalid_page_params(self):
        _session, access_token = self._create_access_token()
        resp = self._get('/api/v1/bookings?page=1', headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')

    def test_list_bookings_max_limit(self):
        _session, access_token = self._create_access_token()
        resp = self._get('/api/v1/bookings?limit=101',
                         headers=self._bearer(access_token))
        # Out-of-range limit is a validation error (API_SPEC §1.7).
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')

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
        items = resp.json()['data']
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
        created = create_resp.json()['data']
        booking_id = created['booking_id']

        # Reschedule to a different time on the same day
        reschedule_resp = self._post(
            f'/api/v1/bookings/{booking_id}/reschedule',
            {'appointment_date': self.TEST_DATE.isoformat(),
             'start_time': '14:00'},
            headers=self._bearer(access_token))
        self.assertEqual(reschedule_resp.status_code, 200)
        data = reschedule_resp.json()['data']
        self.assertEqual(data['start_datetime_utc'], '%sT08:30:00Z' % self.TEST_DATE.isoformat())

        # Task 5.5 (Option 2A): detail-only DTO exposes the previous-slot
        # snapshot; list/create DTOs keep the frozen §5.10 key set.
        self.assertNotIn('previous_start_datetime', created)
        self.assertNotIn('previous_end_datetime', created)
        self.assertNotIn('previous_start_datetime', data)
        self.assertEqual(data['rescheduled_from_id'], None)
        detail_resp = self._get(
            f'/api/v1/bookings/{booking_id}',
            headers=self._bearer(access_token))
        self.assertEqual(detail_resp.status_code, 200)
        detail = detail_resp.json()['data']
        self.assertEqual(detail['rescheduled_from_id'], None)
        self.assertEqual(detail['previous_start_datetime'],
                         created['start_datetime_utc'])
        self.assertEqual(detail['previous_end_datetime'],
                         created['end_datetime_utc'])
        self.assertEqual(detail['start_datetime_utc'],
                         '%sT08:30:00Z' % self.TEST_DATE.isoformat())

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

    def test_reschedule_staff_id_validation_and_contract_consistency(self):
        _session, access_token = self._create_access_token()
        create_resp = self._post(
            '/api/v1/bookings', self._make_booking_payload(),
            headers=self._bearer(access_token))
        self.assertEqual(create_resp.status_code, 201)
        booking_id = create_resp.json()['data']['booking_id']
        booking = self.Booking.browse(booking_id)
        original_start = booking.start_datetime
        cases = [
            ('non_numeric_string', 'not-a-staff-id'),
            ('numeric_string', str(self.staff.id)),
            ('bool_true', True),
            ('bool_false', False),
            ('float', float(self.staff.id)),
            ('zero', 0),
            ('negative', -1),
            ('list', [self.staff.id]),
            ('dict', {'id': self.staff.id}),
        ]
        for label, value in cases:
            with self.subTest(case=label):
                resp = self._post(
                    f'/api/v1/bookings/{booking_id}/reschedule',
                    {'appointment_date': self.TEST_DATE.isoformat(),
                     'start_time': '14:00',
                     'staff_id': value},
                    headers=self._bearer(access_token))
                self.assertEqual(resp.status_code, 422)
                body = resp.json()
                self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')
                self.assertEqual(
                    body['error']['request_id'], body['meta']['request_id'])
                self.assertEqual(
                    resp.headers.get('X-Request-ID'),
                    body['meta']['request_id'])
                self.assertIn(
                    'staff_id', body['error']['details'].get('fields', {}))
                booking.invalidate_recordset()
                self.assertEqual(booking.start_datetime, original_start)
                self.assertEqual(booking.staff_id, self.staff)
        # null is accepted and keeps the existing staff per contract.
        resp = self._post(
            f'/api/v1/bookings/{booking_id}/reschedule',
            {'appointment_date': self.TEST_DATE.isoformat(),
             'start_time': '14:00',
             'staff_id': None},
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['data']['staff_id'], self.staff.id)
        # A valid integer staff id is accepted consistently.
        resp = self._post(
            f'/api/v1/bookings/{booking_id}/reschedule',
            {'appointment_date': self.TEST_DATE.isoformat(),
             'start_time': '15:00',
             'staff_id': self.staff.id},
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['data']['staff_id'], self.staff.id)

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
            ('BOOKING_ACCESS_DENIED', 403, 'BOOKING_ACCESS_DENIED'),
            ('BUSINESS_NOT_AVAILABLE', 404, 'BUSINESS_NOT_AVAILABLE'),
            ('SERVICE_NOT_AVAILABLE', 404, 'SERVICE_NOT_AVAILABLE'),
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
            body = resp.json()
            self.assertEqual(body['error']['code'], expected_code)
            self.assertEqual(
                body['error']['request_id'], body['meta']['request_id'])
            self.assertEqual(
                resp.headers.get('X-Request-ID'), body['meta']['request_id'])

    def test_reschedule_service_error_mappings(self):
        cases = [
            ('VALIDATION_ERROR', 422, 'VALIDATION_ERROR'),
            ('INVALID_BOOKING_STATUS', 422, 'VALIDATION_ERROR'),
            ('BOOKING_CONFLICT', 409, 'BOOKING_CONFLICT'),
            ('SLOT_UNAVAILABLE', 409, 'SLOT_UNAVAILABLE'),
            ('RESCHEDULE_NOT_ALLOWED', 422, 'RESCHEDULE_NOT_ALLOWED'),
            ('BOOKING_ACCESS_DENIED', 403, 'BOOKING_ACCESS_DENIED'),
            ('BUSINESS_NOT_AVAILABLE', 404, 'BUSINESS_NOT_AVAILABLE'),
            ('SERVICE_NOT_AVAILABLE', 404, 'SERVICE_NOT_AVAILABLE'),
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
            body = resp.json()
            self.assertEqual(body['error']['code'], expected_code)
            self.assertEqual(
                body['error']['request_id'], body['meta']['request_id'])
            self.assertEqual(
                resp.headers.get('X-Request-ID'), body['meta']['request_id'])

    def test_create_service_error_mappings(self):
        cases = [
            ('BOOKING_ACCESS_DENIED', 403, 'BOOKING_ACCESS_DENIED'),
            ('BUSINESS_NOT_AVAILABLE', 404, 'BUSINESS_NOT_AVAILABLE'),
            ('SERVICE_NOT_AVAILABLE', 404, 'SERVICE_NOT_AVAILABLE'),
            ('VALIDATION_ERROR', 422, 'VALIDATION_ERROR'),
            ('PAYMENT_REQUIRED', 422, 'PAYMENT_REQUIRED'),
            ('PAYMENT_OPTION_NOT_AVAILABLE', 422,
             'PAYMENT_OPTION_NOT_AVAILABLE'),
            ('BOOKING_NOT_FOUND', 404, 'BOOKING_NOT_FOUND'),
        ]
        _session, access_token = self._create_access_token()
        for code, expected_status, expected_code in cases:
            with self.subTest(code=code), patch.object(
                    type(self.BookingService), '_create_booking',
                    side_effect=BookingServiceError(code, 'Error.')):
                resp = self._post(
                    '/api/v1/bookings', self._make_booking_payload(),
                    headers=self._bearer(access_token))
            self.assertEqual(resp.status_code, expected_status)
            body = resp.json()
            self.assertEqual(body['error']['code'], expected_code)
            self.assertEqual(
                body['error']['request_id'], body['meta']['request_id'])
            self.assertEqual(
                resp.headers.get('X-Request-ID'), body['meta']['request_id'])

    def test_booking_detail_and_reschedule_access_denied_403(self):
        _session, access_token = self._create_access_token()
        with patch.object(
                type(self.BookingService), '_get_owned_booking',
                side_effect=BookingServiceError(
                    'BOOKING_ACCESS_DENIED', 'Denied.')):
            detail = self._get(
                '/api/v1/bookings/1', headers=self._bearer(access_token))
            reschedule = self._post(
                '/api/v1/bookings/1/reschedule',
                {'appointment_date': self.TEST_DATE.isoformat(),
                 'start_time': '11:00'},
                headers=self._bearer(access_token))
        for resp in (detail, reschedule):
            self.assertEqual(resp.status_code, 403)
            body = resp.json()
            self.assertEqual(body['error']['code'], 'BOOKING_ACCESS_DENIED')
            self.assertEqual(
                body['error']['request_id'], body['meta']['request_id'])
            self.assertEqual(
                resp.headers.get('X-Request-ID'), body['meta']['request_id'])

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

    def test_cancel_pending_payment_outbox_single_event_and_no_payment_side_effect(self):
        Notification = self.env['appointment.notification']
        Delivery = self.env['appointment.notification.delivery']
        Message = self.env['mail.message']
        for label, hold in (
                ('active', datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=10)),
                ('expired', datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=10))):
            with self.subTest(hold=label):
                booking = self._create_booking_in_state(
                    'pending_payment', hold_expires_at=hold,
                    payment_status='pending', payment_option='online')
                _session, access_token = self._create_access_token()
                first = self._post(
                    f'/api/v1/bookings/{booking.id}/cancel',
                    {'reason': 'Plans changed'},
                    headers=self._bearer(access_token))
                self.assertEqual(first.status_code, 200)
                repeat = self._post(
                    f'/api/v1/bookings/{booking.id}/cancel',
                    {'reason': 'Ignored repeat reason'},
                    headers=self._bearer(access_token))
                self.assertEqual(repeat.status_code, 200)
                data = repeat.json()['data']
                self.assertEqual(data['status'], 'cancelled')
                self.assertEqual(data['cancellation_reason'], 'Plans changed')
                self.assertEqual(data['hold_expires_at'], None)
                self.assertFalse(data['hold_active'])
                self.assertEqual(data['payment_status'], 'pending')
                self.assertEqual(data['payment_option'], 'online')
                notifications = Notification.search([
                    ('event_key', '=', 'cancelled|%d' % booking.id),
                ])
                self.assertEqual(len(notifications), 1)
                self.assertEqual(notifications.notification_type, 'cancelled')
                self.assertEqual(Delivery.search_count([
                    ('notification_id', '=', notifications.id),
                ]), 2)
                self.assertFalse(Notification.search([
                    ('booking_id', '=', booking.id),
                    ('notification_type', 'in', [
                        'payment_successful', 'refund_successful',
                        'refund_failed']),
                ]))
                messages = Message.search([
                    ('model', '=', 'appointment.booking'),
                    ('res_id', '=', booking.id),
                    ('body', 'ilike', 'Appointment cancelled'),
                ])
                self.assertEqual(len(messages), 1)
                self.assertIn('Plans changed', messages.body)
                self.assertNotIn('Ignored repeat reason', messages.body)
                booking.invalidate_recordset()
                self.assertEqual(booking.booking_status, 'cancelled')
                self.assertFalse(booking.hold_expires_at)
                self.assertEqual(booking.payment_status, 'pending')
                self.assertEqual(booking.payment_option, 'online')

    def test_reschedule_pending_payment_active_and_expired_rejected_no_side_effects(self):
        Notification = self.env['appointment.notification']
        Delivery = self.env['appointment.notification.delivery']
        Message = self.env['mail.message']
        for label, hold in (
                ('active', datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=10)),
                ('expired', datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=10))):
            with self.subTest(hold=label):
                booking = self._create_booking_in_state(
                    'pending_payment', hold_expires_at=hold,
                    payment_status='pending', payment_option='online')
                before = (
                    booking.booking_status, booking.staff_id.id,
                    booking.appointment_date, booking.start_datetime,
                    booking.end_datetime, booking.hold_expires_at,
                    booking.payment_option, booking.payment_status,
                    booking.write_date)
                _session, access_token = self._create_access_token()
                resp = self._post(
                    f'/api/v1/bookings/{booking.id}/reschedule',
                    {'appointment_date': self.TEST_DATE.isoformat(),
                     'start_time': '11:00'},
                    headers=self._bearer(access_token))
                self.assertEqual(resp.status_code, 422)
                self.assertEqual(
                    resp.json()['error']['code'], 'RESCHEDULE_NOT_ALLOWED')
                booking.invalidate_recordset()
                self.assertEqual(
                    (booking.booking_status, booking.staff_id.id,
                     booking.appointment_date, booking.start_datetime,
                     booking.end_datetime, booking.hold_expires_at,
                     booking.payment_option, booking.payment_status,
                     booking.write_date),
                    before)
                self.assertFalse(Notification.search([
                    ('booking_id', '=', booking.id),
                    ('notification_type', '=', 'rescheduled'),
                ]))
                self.assertEqual(Delivery.search_count([
                    ('notification_id.booking_id', '=', booking.id),
                    ('notification_id.notification_type', '=', 'rescheduled'),
                ]), 0)
                self.assertFalse(Message.search([
                    ('model', '=', 'appointment.booking'),
                    ('res_id', '=', booking.id),
                    ('body', 'ilike', 'rescheduled'),
                ]))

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
            paid_confirmed_by_id=self.manager.id,
            paid_confirmed_at='2027-01-01 00:00:00',
            hold_expires_at='2027-01-01 00:00:00',
            hold_active=True,
            payment_reference='ref',
            status='completed')
        resp = self._post('/api/v1/bookings', payload,
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        error = resp.json()['error']
        self.assertEqual(error['code'], 'VALIDATION_ERROR')
        self.assertEqual(
            set(error['details']['fields']),
            {'unknown_field', 'customer_id', 'price',
             'payment_status', 'paid_confirmed_by_id',
             'paid_confirmed_at', 'hold_expires_at', 'hold_active',
             'payment_reference', 'status'})

    def test_create_booking_payment_option_validation(self):
        _session, access_token = self._create_access_token()
        missing = self._make_booking_payload()
        missing.pop('payment_option')
        missing_resp = self._post(
            '/api/v1/bookings', missing, headers=self._bearer(access_token))
        self.assertEqual(missing_resp.status_code, 422)
        self.assertEqual(
            missing_resp.json()['error']['code'], 'VALIDATION_ERROR')
        invalid_resp = self._post(
            '/api/v1/bookings',
            self._make_booking_payload(payment_option='cash'),
            headers=self._bearer(access_token))
        self.assertEqual(invalid_resp.status_code, 422)
        self.assertEqual(
            invalid_resp.json()['error']['code'], 'VALIDATION_ERROR')
        self.assertEqual(self.Booking.search_count([
            ('customer_id', '=', self.customer.id),
        ]), 0)

    def test_create_booking_online_returns_pending_payment_with_hold(self):
        _session, access_token = self._create_access_token()
        self.business.write({'payment_online_enabled': True})
        with patch.object(
                type(self.Business), '_is_razorpay_configured',
                return_value=True), patch.object(
                type(self.Business), '_is_razorpay_test_mode_verified',
                return_value=True):
            resp = self._post(
                '/api/v1/bookings',
                self._make_booking_payload(payment_option='online'),
                headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        data = resp.json()['data']
        self.assertEqual(data['status'], 'pending_payment')
        self.assertEqual(data['payment_option'], 'online')
        self.assertEqual(data['payment_status'], 'unpaid')
        self.assertEqual(data['payment_reference'], None)
        self.assertTrue(data['hold_active'])
        self.assertTrue(data['hold_expires_at'].endswith('Z'))
        self.assertTrue(data['cancellation_eligible'])
        self.assertFalse(data['reschedule_eligible'])
        booking = self.Booking.browse(data['booking_id'])
        self.assertEqual(booking.booking_status, 'pending_payment')
        self.assertEqual(booking.payment_option, 'online')
        self.assertEqual(booking.payment_status, 'unpaid')
        self.assertTrue(booking.hold_expires_at)
        # Detail and list reuse the same DTO derivation.
        detail = self._get(
            f"/api/v1/bookings/{data['booking_id']}",
            headers=self._bearer(access_token)).json()['data']
        self.assertEqual(detail['payment_option'], 'online')
        self.assertTrue(detail['hold_active'])
        self.assertEqual(detail['hold_expires_at'], data['hold_expires_at'])
        listed = self._get(
            '/api/v1/bookings', headers=self._bearer(access_token)).json()
        self.assertEqual(len(listed['data']), 1)
        self.assertEqual(listed['data'][0]['payment_option'], 'online')
        self.assertTrue(listed['data'][0]['hold_active'])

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
        items = resp.json()['data']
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
        self.assertEqual(data['payment_option'], 'pay_at_business')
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

    # ------------------------------------------------------------------
    # WP2-E-5-G-1e-2 — availability enforcement, DTOs, upcoming visibility
    # ------------------------------------------------------------------

    def test_create_booking_no_available_option_returns_payment_required(self):
        self.business.write({
            'payment_pay_at_business_enabled': False,
            'payment_online_enabled': False,
        })
        _session, access_token = self._create_access_token()
        headers = dict(self._bearer(access_token))
        headers['Idempotency-Key'] = 'g1e2-no-options'
        resp = self._post(
            '/api/v1/bookings',
            self._make_booking_payload(payment_option='pay_at_business'),
            headers=headers)
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'PAYMENT_REQUIRED')
        self.assertEqual(
            body['error']['request_id'], body['meta']['request_id'])
        self.assertEqual(
            resp.headers.get('X-Request-ID'), body['meta']['request_id'])
        self.assertEqual(self.Booking.search_count([
            ('customer_id', '=', self.customer.id),
        ]), 0)
        self.assertEqual(self.env['appointment.idempotency.request'].search_count([
            ('key', '=', 'g1e2-no-options'),
        ]), 0)

    def test_create_booking_unavailable_option_returns_option_not_available(self):
        _session, access_token = self._create_access_token()
        headers = dict(self._bearer(access_token))
        headers['Idempotency-Key'] = 'g1e2-unavailable-online'
        resp = self._post(
            '/api/v1/bookings',
            self._make_booking_payload(payment_option='online'),
            headers=headers)
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(
            body['error']['code'], 'PAYMENT_OPTION_NOT_AVAILABLE')
        self.assertEqual(
            body['error']['request_id'], body['meta']['request_id'])
        self.assertEqual(self.Booking.search_count([
            ('customer_id', '=', self.customer.id),
        ]), 0)
        # Validation occurs before idempotency claim, so the key was not
        # consumed by the rejected request.
        self.assertEqual(self.env['appointment.idempotency.request'].search_count([
            ('key', '=', 'g1e2-unavailable-online'),
        ]), 0)
        retry = self._post(
            '/api/v1/bookings',
            self._make_booking_payload(payment_option='pay_at_business'),
            headers=headers)
        self.assertEqual(retry.status_code, 201)

    def test_create_booking_replays_after_selected_option_disabled(self):
        Notification = self.env['appointment.notification']
        Delivery = self.env['appointment.notification.delivery']
        _session, access_token = self._create_access_token()
        headers = dict(self._bearer(access_token))
        headers['Idempotency-Key'] = 'g1e3-disabled-option-replay'
        payload = self._make_booking_payload(
            payment_option='pay_at_business')
        first = self._post('/api/v1/bookings', payload, headers=headers)
        self.assertEqual(first.status_code, 201)
        first_data = first.json()['data']
        booking_id = first_data['booking_id']
        notifications = Notification.search([
            ('event_key', '=', 'booking_created|%d' % booking_id),
        ])
        self.assertEqual(len(notifications), 1)
        self.assertEqual(Delivery.search_count([
            ('notification_id', '=', notifications.id),
        ]), 2)

        self.business.write({
            'payment_pay_at_business_enabled': False,
            'payment_online_enabled': False,
        })
        replay = self._post('/api/v1/bookings', payload, headers=headers)
        self.assertEqual(replay.status_code, 200)
        replay_data = replay.json()['data']
        self.assertEqual(replay_data['booking_id'], booking_id)
        self.assertEqual(replay_data['status'], first_data['status'])
        self.assertEqual(
            replay_data['payment_option'], 'pay_at_business')
        self.assertEqual(
            replay_data['payment_status'], first_data['payment_status'])
        self.assertEqual(
            replay_data['hold_active'], first_data['hold_active'])
        self.assertEqual(
            replay_data['hold_expires_at'], first_data['hold_expires_at'])
        self.assertEqual(Notification.search_count([
            ('event_key', '=', 'booking_created|%d' % booking_id),
        ]), 1)
        self.assertEqual(Delivery.search_count([
            ('notification_id', '=', notifications.id),
        ]), 2)
        self.assertEqual(self.Booking.search_count([
            ('customer_id', '=', self.customer.id),
        ]), 1)

        changed = self._post(
            '/api/v1/bookings',
            self._make_booking_payload(
                payment_option='pay_at_business',
                customer_notes='Changed request'),
            headers=headers)
        self.assertEqual(changed.status_code, 409)
        self.assertEqual(
            changed.json()['error']['code'], 'IDEMPOTENCY_CONFLICT')
        self.assertEqual(self.Booking.search_count([
            ('customer_id', '=', self.customer.id),
        ]), 1)

        new_headers = dict(self._bearer(access_token))
        new_headers['Idempotency-Key'] = 'g1e3-new-key-disabled-option'
        rejected = self._post(
            '/api/v1/bookings', payload, headers=new_headers)
        self.assertEqual(rejected.status_code, 422)
        self.assertEqual(
            rejected.json()['error']['code'], 'PAYMENT_REQUIRED')
        self.assertEqual(self.env['appointment.idempotency.request'].search_count([
            ('key', '=', 'g1e3-new-key-disabled-option'),
        ]), 0)
        self.assertEqual(self.Booking.search_count([
            ('customer_id', '=', self.customer.id),
        ]), 1)

    def test_create_booking_client_cannot_bypass_server_availability(self):
        _session, access_token = self._create_access_token()
        payload = self._make_booking_payload(
            payment_option='online',
            payment_online_enabled=True,
            payment_pay_at_business_enabled=False,
            payment_options=[{'code': 'online', 'available': True}],
            payment_available=True,
            payment_status='paid',
        )
        resp = self._post(
            '/api/v1/bookings', payload, headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        error = resp.json()['error']
        self.assertEqual(error['code'], 'VALIDATION_ERROR')
        self.assertEqual(set(error['details']['fields']), {
            'payment_online_enabled', 'payment_pay_at_business_enabled',
            'payment_options', 'payment_available', 'payment_status',
        })
        self.assertEqual(self.Booking.search_count([
            ('customer_id', '=', self.customer.id),
        ]), 0)
        # Even without unknown fields, online remains unavailable by default.
        resp = self._post(
            '/api/v1/bookings',
            self._make_booking_payload(payment_option='online'),
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(
            resp.json()['error']['code'], 'PAYMENT_OPTION_NOT_AVAILABLE')

    def test_dto_expired_hold_inactive_preserves_pending_payment_status(self):
        expired = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=1)
        booking = self._create_booking_in_state(
            'pending_payment', hold_expires_at=expired,
            payment_status='pending', payment_option='online')
        _session, access_token = self._create_access_token()
        resp = self._get(
            f'/api/v1/bookings/{booking.id}',
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertEqual(data['status'], 'pending_payment')
        self.assertEqual(data['payment_option'], 'online')
        self.assertEqual(data['payment_status'], 'pending')
        self.assertFalse(data['hold_active'])
        self.assertTrue(data['hold_expires_at'].endswith('Z'))
        self.assertTrue(data['cancellation_eligible'])
        self.assertFalse(data['reschedule_eligible'])
        listed = self._get(
            '/api/v1/bookings', headers=self._bearer(access_token)).json()
        item = listed['data'][0]
        self.assertEqual(item['status'], 'pending_payment')
        self.assertFalse(item['hold_active'])
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'pending_payment')

    def test_dto_hold_active_exact_expiry_boundary_and_repeated_reads(self):
        boundary = datetime(2030, 1, 1, 10, 0, 0)
        booking = self._create_booking_in_state(
            'pending_payment', hold_expires_at=boundary,
            payment_status='pending', payment_option='online')
        result = self.BookingService._booking_result(booking)
        cases = (
            ('before', boundary - timedelta(seconds=1), True),
            ('equal', boundary, False),
            ('after', boundary + timedelta(seconds=1), False),
        )
        currency_patch = patch(
            'odoo.addons.knk_appointment_booking.controllers.'
            'booking_controller._currency_code', return_value='USD')
        for label, now_value, expected in cases:
            with self.subTest(case=label), patch.object(
                    fields.Datetime, 'now', return_value=now_value), \
                    currency_patch:
                for _repeat in range(2):
                    record_data = _booking_dto_from_record(booking)
                    result_data = _booking_dto_from_result(result)
                    for data in (record_data, result_data):
                        self.assertEqual(data['hold_active'], expected)
                        self.assertEqual(data['status'], 'pending_payment')
                        self.assertEqual(
                            data['hold_expires_at'], '2030-01-01T10:00:00Z')
                        self.assertEqual(data['payment_option'], 'online')
                        self.assertEqual(data['payment_status'], 'pending')
                booking.invalidate_recordset()
                self.assertEqual(booking.booking_status, 'pending_payment')
                self.assertEqual(booking.hold_expires_at, boundary)
                self.assertEqual(booking.payment_status, 'pending')

    def test_dto_pay_at_business_no_hold(self):
        _session, access_token = self._create_access_token()
        resp = self._post(
            '/api/v1/bookings', self._make_booking_payload(),
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        data = resp.json()['data']
        self.assertEqual(data['status'], 'pending_confirmation')
        self.assertEqual(data['payment_option'], 'pay_at_business')
        self.assertEqual(data['payment_status'], 'unpaid')
        self.assertFalse(data['hold_active'])
        self.assertIsNone(data['hold_expires_at'])
        self.assertIsNone(data['payment_reference'])

    def test_dto_zero_payable_null_payment_option_no_hold(self):
        free_service = self.Service.create({
            'name': 'Free Consultation',
            'code': 'FREE001',
            'business_id': self.business.id,
            'duration': 30,
            'slot_interval': 30,
            'buffer_before': 0,
            'buffer_after': 0,
            'price': 0.0,
            'booking_enabled': True,
            'active': True,
            'staff_ids': [(6, 0, [self.staff.id])],
        })
        _session, access_token = self._create_access_token()
        payload = {
            'business_id': self.business.id,
            'service_id': free_service.id,
            'appointment_date': self.TEST_DATE.isoformat(),
            'start_time': self.TEST_START,
        }
        resp = self._post(
            '/api/v1/bookings', payload, headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        data = resp.json()['data']
        self.assertEqual(data['status'], 'pending_confirmation')
        self.assertIsNone(data['payment_option'])
        self.assertEqual(data['payment_status'], 'unpaid')
        self.assertFalse(data['hold_active'])
        self.assertIsNone(data['hold_expires_at'])
        self.assertIsNone(data['payment_reference'])
        self.assertEqual(data['total_amount'], '0.00')
        detail = self._get(
            f"/api/v1/bookings/{data['booking_id']}",
            headers=self._bearer(access_token)).json()['data']
        self.assertIsNone(detail['payment_option'])
        self.assertFalse(detail['hold_active'])
        self.assertIsNone(detail['hold_expires_at'])

    def test_dto_no_replayed_or_private_payment_fields(self):
        _session, access_token = self._create_access_token()
        headers = dict(self._bearer(access_token))
        headers['Idempotency-Key'] = 'g1e2-dto-whitelist'
        payload = self._make_booking_payload()
        first = self._post('/api/v1/bookings', payload, headers=headers)
        replay = self._post('/api/v1/bookings', payload, headers=headers)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(replay.status_code, 200)
        booking_id = first.json()['data']['booking_id']
        detail = self._get(
            f'/api/v1/bookings/{booking_id}', headers=self._bearer(access_token))
        listed = self._get(
            '/api/v1/bookings', headers=self._bearer(access_token))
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
        payloads = [
            first.json()['data'], replay.json()['data'],
            listed.json()['data'][0],
        ]
        # Detail additionally carries custom answers (API_SPEC §5.7) and
        # the Task 5 previous-slot snapshot (detail-only; Option 2A).
        self.assertEqual(set(detail.json()['data'].keys()),
                         expected_keys | {
                             'answers',
                             'previous_start_datetime',
                             'previous_end_datetime',
                         })
        self.assertIsNone(detail.json()['data']['previous_start_datetime'])
        self.assertIsNone(detail.json()['data']['previous_end_datetime'])
        forbidden = {
            'replayed', 'paid_confirmed_by_id', 'paid_confirmed_at',
            'provider_order_id', 'provider_payment_id', 'razorpay_key_id',
            'razorpay_key_secret', 'razorpay_webhook_secret',
            'merchant_account_id', 'payment_attempts', 'customer_id',
        }
        for data in payloads:
            self.assertEqual(set(data.keys()), expected_keys)
            self.assertFalse(forbidden.intersection(data.keys()))
        for response in (first, replay, detail, listed):
            self.assertNotIn('replayed', response.text)
            self.assertNotIn('razorpay', response.text.lower())
            self.assertNotIn('paid_confirmed_by', response.text)

    # ------------------------------------------------------------------
    # WP2-E-5-G-1e-2 — status_group=upcoming visibility
    # ------------------------------------------------------------------

    def test_upcoming_lists_confirmed(self):
        booking = self._create_booking_in_state('confirmed')
        _session, access_token = self._create_access_token()
        resp = self._get(
            '/api/v1/bookings?status_group=upcoming',
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        items = resp.json()['data']
        self.assertEqual([item['booking_id'] for item in items], [booking.id])
        self.assertEqual(items[0]['status'], 'confirmed')
        self.assertFalse(items[0]['hold_active'])

    def test_upcoming_lists_pending_confirmation(self):
        booking = self._create_booking_in_state('pending_confirmation')
        _session, access_token = self._create_access_token()
        resp = self._get(
            '/api/v1/bookings?status_group=upcoming',
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        items = resp.json()['data']
        self.assertEqual([item['booking_id'] for item in items], [booking.id])
        self.assertEqual(items[0]['status'], 'pending_confirmation')
        self.assertFalse(items[0]['hold_active'])

    def test_upcoming_lists_pending_payment_with_active_hold(self):
        hold = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=10)
        booking = self._create_booking_in_state(
            'pending_payment', hold_expires_at=hold,
            payment_status='pending', payment_option='online')
        _session, access_token = self._create_access_token()
        resp = self._get(
            '/api/v1/bookings?status_group=upcoming',
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        items = resp.json()['data']
        self.assertEqual([item['booking_id'] for item in items], [booking.id])
        self.assertEqual(items[0]['status'], 'pending_payment')
        self.assertTrue(items[0]['hold_active'])
        self.assertTrue(items[0]['cancellation_eligible'])
        self.assertFalse(items[0]['reschedule_eligible'])

    def test_upcoming_lists_pending_payment_with_expired_hold(self):
        hold = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=10)
        booking = self._create_booking_in_state(
            'pending_payment', hold_expires_at=hold,
            payment_status='pending', payment_option='online')
        _session, access_token = self._create_access_token()
        resp = self._get(
            '/api/v1/bookings?status_group=upcoming',
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        items = resp.json()['data']
        self.assertEqual([item['booking_id'] for item in items], [booking.id])
        self.assertEqual(items[0]['status'], 'pending_payment')
        self.assertFalse(items[0]['hold_active'])
        self.assertTrue(items[0]['hold_expires_at'].endswith('Z'))
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'pending_payment')

    def test_upcoming_excludes_past_pending_payment_even_if_hold_expired(self):
        now_naive = datetime.now(UTC).replace(tzinfo=None)
        local_yesterday = (
            datetime.now(UTC).astimezone(ZoneInfo('Asia/Kolkata')).date()
            - timedelta(days=1))
        start_dt = datetime.combine(local_yesterday, datetime.min.time()) \
            + timedelta(hours=10)
        booking = self._create_booking_in_state(
            'pending_payment',
            hold_expires_at=now_naive - timedelta(hours=1),
            payment_status='pending', payment_option='online',
            start_datetime=start_dt)
        _session, access_token = self._create_access_token()
        resp = self._get(
            '/api/v1/bookings?status_group=upcoming',
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['data'], [])
        past = self._get(
            '/api/v1/bookings?status_group=past',
            headers=self._bearer(access_token))
        self.assertEqual(past.status_code, 200)
        past_items = past.json()['data']
        self.assertEqual([item['booking_id'] for item in past_items],
                         [booking.id])
        self.assertEqual(past_items[0]['status'], 'pending_payment')
        self.assertFalse(past_items[0]['hold_active'])
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'pending_payment')

    def test_upcoming_ownership_isolation(self):
        own = self._create_booking_in_state('confirmed')
        hold = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=10)
        other = self._create_booking_in_state(
            'pending_payment', hold_expires_at=hold,
            payment_status='pending', payment_option='online',
            customer=self.customer_b)
        _session_a, token_a = self._create_access_token()
        _session_b, token_b = self._create_access_token(
            customer=self.customer_b)
        resp_a = self._get(
            '/api/v1/bookings?status_group=upcoming',
            headers=self._bearer(token_a))
        resp_b = self._get(
            '/api/v1/bookings?status_group=upcoming',
            headers=self._bearer(token_b))
        self.assertEqual(resp_a.status_code, 200)
        self.assertEqual(resp_b.status_code, 200)
        ids_a = [item['booking_id'] for item in resp_a.json()['data']]
        ids_b = [item['booking_id'] for item in resp_b.json()['data']]
        self.assertEqual(ids_a, [own.id])
        self.assertEqual(ids_b, [other.id])
        self.assertNotIn(other.id, ids_a)
        self.assertNotIn(own.id, ids_b)

    # ------------------------------------------------------------------
    # WP2-E-5-G-1e — status_group=past contract
    # ------------------------------------------------------------------

    def test_past_and_upcoming_use_documented_date_boundary(self):
        boundary = datetime(2030, 1, 1, 10, 0, 0)
        past_newest = self._create_booking_in_state(
            'confirmed', start_datetime=boundary - timedelta(seconds=1))
        past_completed = self._create_booking_in_state(
            'completed', start_datetime=boundary - timedelta(hours=1))
        past_cancelled = self._create_booking_in_state(
            'cancelled', start_datetime=boundary - timedelta(days=1))
        at_boundary = self._create_booking_in_state(
            'confirmed', start_datetime=boundary)
        future_confirmed = self._create_booking_in_state(
            'confirmed', start_datetime=boundary + timedelta(seconds=1))
        future_cancelled = self._create_booking_in_state(
            'cancelled', start_datetime=boundary + timedelta(hours=1))
        _session, _session_key, access_token = (
            self.SessionService.create_session(
                self.customer, now=boundary, token=self.TOKEN))
        with patch.object(fields.Datetime, 'now', return_value=boundary):
            past_resp = self._get(
                '/api/v1/bookings?status_group=past',
                headers=self._bearer(access_token))
            upcoming_resp = self._get(
                '/api/v1/bookings?status_group=upcoming',
                headers=self._bearer(access_token))
        self.assertEqual(past_resp.status_code, 200)
        self.assertEqual(upcoming_resp.status_code, 200)
        past_ids = [
            item['booking_id']
            for item in past_resp.json()['data']]
        upcoming_ids = [
            item['booking_id']
            for item in upcoming_resp.json()['data']]
        self.assertEqual(
            past_ids,
            [past_newest.id, past_completed.id, past_cancelled.id])
        self.assertEqual(
            upcoming_ids, [future_confirmed.id, at_boundary.id])
        self.assertNotIn(at_boundary.id, past_ids)
        self.assertNotIn(past_newest.id, upcoming_ids)
        # Future terminal/cancelled bookings are neither upcoming nor past.
        self.assertNotIn(future_cancelled.id, upcoming_ids)
        self.assertNotIn(future_cancelled.id, past_ids)

    def test_past_pagination_status_filter_and_ownership_isolation(self):
        base = datetime(2029, 6, 1, 10, 0, 0)
        oldest = self._create_booking_in_state(
            'confirmed', start_datetime=base - timedelta(days=3))
        middle = self._create_booking_in_state(
            'completed', start_datetime=base - timedelta(days=2))
        newest = self._create_booking_in_state(
            'cancelled', start_datetime=base - timedelta(days=1))
        other = self._create_booking_in_state(
            'completed', customer=self.customer_b,
            start_datetime=base - timedelta(hours=1))
        _session_a, _key_a, token_a = self.SessionService.create_session(
            self.customer, now=base, token=self.TOKEN)
        _session_b, _key_b, token_b = self.SessionService.create_session(
            self.customer_b, now=base, token=self.TOKEN)
        with patch.object(fields.Datetime, 'now', return_value=base):
            page = self._get(
                '/api/v1/bookings?status_group=past&limit=2&offset=1',
                headers=self._bearer(token_a))
            filtered = self._get(
                '/api/v1/bookings?status_group=past&status=completed',
                headers=self._bearer(token_a))
            isolated = self._get(
                '/api/v1/bookings?status_group=past',
                headers=self._bearer(token_b))
            invalid = self._get(
                '/api/v1/bookings?status_group=invalid',
                headers=self._bearer(token_a))
        self.assertEqual(page.status_code, 200)
        page_data = page.json()['data']
        self.assertEqual(page.json()['meta']['total'], 3)
        self.assertEqual(page.json()['meta']['limit'], 2)
        self.assertEqual(page.json()['meta']['offset'], 1)
        self.assertEqual(
            [item['booking_id'] for item in page_data],
            [middle.id, oldest.id])
        self.assertNotIn(newest.id,
                         [item['booking_id'] for item in page_data])
        self.assertEqual(filtered.status_code, 200)
        filtered_data = filtered.json()['data']
        self.assertEqual(filtered.json()['meta']['total'], 1)
        self.assertEqual(
            [item['booking_id'] for item in filtered_data],
            [middle.id])
        self.assertEqual(isolated.status_code, 200)
        isolated_data = isolated.json()['data']
        self.assertEqual(isolated.json()['meta']['total'], 1)
        self.assertEqual(
            [item['booking_id'] for item in isolated_data],
            [other.id])
        self.assertNotIn(other.id,
                         [item['booking_id'] for item in page_data])
        self.assertEqual(invalid.status_code, 422)
        invalid_body = invalid.json()
        self.assertEqual(invalid_body['error']['code'], 'VALIDATION_ERROR')
        self.assertEqual(
            invalid_body['error']['request_id'],
            invalid_body['meta']['request_id'])

    def test_upcoming_shortcut_route_not_exposed(self):
        _session, access_token = self._create_access_token()
        resp = self._get(
            '/api/v1/bookings/upcoming',
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 404)

    # ------------------------------------------------------------------
    # Public questions endpoint -> booking submission round-trip tests
    # ------------------------------------------------------------------

    def _make_question_service(self):
        """Create a fresh bookable service on the shared business/staff."""
        seq = getattr(type(self), '_question_service_seq', 0) + 1
        type(self)._question_service_seq = seq
        service = self.Service.create({
            'name': 'Question Service %d' % seq,
            'code': 'QS%03d' % seq,
            'business_id': self.business.id,
            'duration': 30,
            'slot_interval': 30,
            'buffer_before': 0,
            'buffer_after': 0,
            'price': 500.0,
            'advance_payment_type': 'none',
            'booking_enabled': True,
            'active': True,
        })
        service.staff_ids = [(6, 0, [self.staff.id])]
        return service

    def _create_question(self, service, **vals):
        question_vals = {
            'business_id': self.business.id,
            'service_ids': [(6, 0, [service.id])],
            'active': True,
        }
        question_vals.update(vals)
        return self.env['appointment.question'].create(question_vals)

    def _fetch_questions(self, service):
        resp = self._get('/api/v1/services/%d/questions' % service.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(
            resp.headers.get('X-Request-ID'), body['meta']['request_id'])
        return body['data']

    def _submit_booking(self, service, answers, access_token,
                        idempotency_key=None, start_time=None):
        payload = self._make_booking_payload(
            service_id=service.id, answers=answers,
            start_time=start_time or self.TEST_START)
        headers = {'Content-Type': 'application/json',
                   **self._bearer(access_token)}
        if idempotency_key is not None:
            headers['Idempotency-Key'] = idempotency_key
        return self._post('/api/v1/bookings', payload, headers=headers)

    def _answer_for(self, question_dto, value):
        return {'question_id': question_dto['id'], 'value': value}

    def _booking_detail_answers(self, booking_id, access_token):
        resp = self._get('/api/v1/bookings/%d' % booking_id,
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        return resp.json()['data']['answers']

    def test_round_trip_all_question_types_persist_typed_values(self):
        _session, access_token = self._create_access_token()
        service = self._make_question_service()
        self._create_question(
            service, name='Allergies', question_type='text',
            is_required=True, sequence=10)
        self._create_question(
            service, name='Notes', question_type='multiline_text',
            is_required=False, sequence=20)
        self._create_question(
            service, name='Preferred Style', question_type='dropdown',
            is_required=True, selection_options='Classic\nModern\n',
            sequence=30)
        self._create_question(
            service, name='First Visit?', question_type='yesno',
            is_required=True, sequence=40)

        questions = self._fetch_questions(service)
        by_name = {q['name']: q for q in questions}
        self.assertEqual(set(by_name), {
            'Allergies', 'Notes', 'Preferred Style', 'First Visit?'})
        self.assertEqual(
            by_name['Preferred Style']['selection_options'],
            ['Classic', 'Modern'])
        self.assertEqual(by_name['Allergies']['question_type'], 'text')
        self.assertEqual(by_name['Notes']['question_type'], 'multiline_text')
        self.assertEqual(by_name['Preferred Style']['question_type'],
                         'dropdown')
        self.assertEqual(by_name['First Visit?']['question_type'], 'yesno')

        # Use the returned ids/options to build the canonical answer list.
        answers = [
            self._answer_for(by_name['Allergies'], 'Peanuts'),
            self._answer_for(by_name['Notes'], 'Line one\nLine two'),
            self._answer_for(by_name['Preferred Style'],
                             by_name['Preferred Style']['selection_options'][1]),
            self._answer_for(by_name['First Visit?'], True),
        ]
        resp = self._submit_booking(service, answers, access_token)
        self.assertEqual(resp.status_code, 201)
        booking_id = resp.json()['data']['booking_id']

        # Detail response exposes the persisted typed answers (§5.7/§5.10).
        detail_answers = {
            item['question_id']: item['value']
            for item in self._booking_detail_answers(booking_id, access_token)
        }
        self.assertEqual(detail_answers, {
            by_name['Allergies']['id']: 'Peanuts',
            by_name['Notes']['id']: 'Line one\nLine two',
            by_name['Preferred Style']['id']: 'Modern',
            by_name['First Visit?']['id']: True,
        })

    def test_yesno_false_is_accepted_and_persisted(self):
        _session, access_token = self._create_access_token()
        service = self._make_question_service()
        q_yesno = self._create_question(
            service, name='First Visit?', question_type='yesno',
            is_required=True, sequence=10)

        questions = self._fetch_questions(service)
        question = next(q for q in questions if q['id'] == q_yesno.id)
        resp = self._submit_booking(
            service, [self._answer_for(question, False)], access_token)
        self.assertEqual(resp.status_code, 201)
        booking_id = resp.json()['data']['booking_id']

        detail_answers = self._booking_detail_answers(booking_id, access_token)
        self.assertEqual(detail_answers,
                         [{'question_id': q_yesno.id, 'value': False}])
        # The persisted model keeps a real boolean False, not '' or None.
        answer = self.env['appointment.answer'].search([
            ('booking_id', '=', booking_id),
            ('question_id', '=', q_yesno.id),
        ])
        self.assertIs(answer.get_typed_value(), False)
        self.assertEqual(answer.answer_text, 'No')

    def test_dropdown_exact_allowed_option_accepted(self):
        _session, access_token = self._create_access_token()
        service = self._make_question_service()
        q_dropdown = self._create_question(
            service, name='Preferred Style', question_type='dropdown',
            is_required=True, selection_options='Classic\nModern\n\nMinimal',
            sequence=10)

        questions = self._fetch_questions(service)
        question = next(q for q in questions if q['id'] == q_dropdown.id)
        self.assertEqual(
            question['selection_options'], ['Classic', 'Modern', 'Minimal'])
        option = question['selection_options'][0]
        resp = self._submit_booking(
            service, [self._answer_for(question, option)], access_token)
        self.assertEqual(resp.status_code, 201)
        booking_id = resp.json()['data']['booking_id']

        self.assertEqual(
            self._booking_detail_answers(booking_id, access_token),
            [{'question_id': q_dropdown.id, 'value': 'Classic'}])

    def test_invalid_dropdown_option_rejected(self):
        _session, access_token = self._create_access_token()
        service = self._make_question_service()
        q_dropdown = self._create_question(
            service, name='Preferred Style', question_type='dropdown',
            is_required=True, selection_options='Classic\nModern',
            sequence=10)

        questions = self._fetch_questions(service)
        question = next(q for q in questions if q['id'] == q_dropdown.id)
        resp = self._submit_booking(
            service, [self._answer_for(question, 'Not An Option')], access_token)
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')
        self.assertEqual(body['error']['request_id'],
                         body['meta']['request_id'])
        # No booking was created by the rejected submission.
        self.assertFalse(self.Booking.search([
            ('service_id', '=', service.id),
        ]))

    def test_invalid_value_type_rejected_without_coercion(self):
        _session, access_token = self._create_access_token()
        service = self._make_question_service()
        q_yesno = self._create_question(
            service, name='First Visit?', question_type='yesno',
            is_required=True, sequence=10)
        q_text = self._create_question(
            service, name='Allergies', question_type='text',
            is_required=True, sequence=20)
        q_dropdown = self._create_question(
            service, name='Preferred Style', question_type='dropdown',
            is_required=True, selection_options='Classic\nModern',
            sequence=30)

        questions = self._fetch_questions(service)
        by_id = {q['id']: q for q in questions}

        # String where a boolean is required (no silent string→boolean).
        resp = self._submit_booking(service, [
            self._answer_for(by_id[q_yesno.id], 'true')], access_token)
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['error']['code'], 'VALIDATION_ERROR')

        # Boolean where a string is required (no silent boolean→string).
        resp = self._submit_booking(service, [
            self._answer_for(by_id[q_text.id], True)], access_token)
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['error']['code'], 'VALIDATION_ERROR')

        # Boolean where a dropdown option string is required.
        resp = self._submit_booking(service, [
            self._answer_for(by_id[q_dropdown.id], True)], access_token)
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['error']['code'], 'VALIDATION_ERROR')

        self.assertFalse(self.Booking.search([
            ('service_id', '=', service.id),
        ]))

    def test_required_answer_missing_rejected(self):
        _session, access_token = self._create_access_token()
        service = self._make_question_service()
        q_required = self._create_question(
            service, name='Allergies', question_type='text',
            is_required=True, sequence=10)
        q_optional = self._create_question(
            service, name='Extra notes', question_type='text',
            is_required=False, sequence=20)

        questions = self._fetch_questions(service)
        by_id = {q['id']: q for q in questions}

        # Omit the required question entirely.
        resp = self._submit_booking(service, [
            self._answer_for(by_id[q_optional.id], 'Optional value')],
            access_token)
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['error']['code'], 'VALIDATION_ERROR')
        self.assertFalse(self.Booking.search([
            ('service_id', '=', service.id),
        ]))

        # Supplying the required answer lets the booking succeed.
        resp = self._submit_booking(service, [
            self._answer_for(by_id[q_required.id], 'Peanuts')], access_token)
        self.assertEqual(resp.status_code, 201)

    def test_duplicate_answer_rejected_with_422(self):
        """A repeated question_id rejects the whole request with 422.

        Duplicate ``question_id`` entries are detected before the controller
        keys the answers array into a dict, so they are never silently
        collapsed (no first/last-value acceptance). No booking or answer is
        persisted, and the standard error envelope is returned.
        """
        _session, access_token = self._create_access_token()
        service = self._make_question_service()
        q_required = self._create_question(
            service, name='Allergies', question_type='text',
            is_required=True, sequence=10)
        q_other = self._create_question(
            service, name='Extra notes', question_type='text',
            is_required=False, sequence=20)

        questions = self._fetch_questions(service)
        by_id = {q['id']: q for q in questions}

        duplicate_cases = {
            # Same value repeated — still a duplicate, still rejected.
            'identical_values': [
                self._answer_for(by_id[q_required.id], 'Same'),
                self._answer_for(by_id[q_required.id], 'Same'),
            ],
            # Different values — the previously silently-collapsed case.
            'different_values': [
                self._answer_for(by_id[q_required.id], 'First'),
                self._answer_for(by_id[q_required.id], 'Second'),
            ],
            # Duplicate among multiple questions is rejected as a whole.
            'mixed_with_unique': [
                self._answer_for(by_id[q_required.id], 'First'),
                self._answer_for(by_id[q_other.id], 'Unique value'),
                self._answer_for(by_id[q_required.id], 'Second'),
            ],
        }
        for case_name, duplicate_answers in duplicate_cases.items():
            with self.subTest(case=case_name):
                resp = self._submit_booking(
                    service, duplicate_answers, access_token)
                self.assertEqual(resp.status_code, 422)
                body = resp.json()
                self.assertIn('error', body)
                self.assertIn('meta', body)
                self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')
                self.assertEqual(body['error']['request_id'],
                                 body['meta']['request_id'])
                self.assertEqual(
                    resp.headers.get('X-Request-ID'),
                    body['meta']['request_id'])
                # No booking and no answer rows were persisted.
                self.assertFalse(self.Booking.search([
                    ('service_id', '=', service.id),
                ]))
                self.assertFalse(self.env['appointment.answer'].search([
                    ('question_id', 'in',
                     [q_required.id, q_other.id]),
                ]))

    def test_unique_question_ids_still_accepted(self):
        """The normal unique-question-id path still creates the booking."""
        _session, access_token = self._create_access_token()
        service = self._make_question_service()
        q_required = self._create_question(
            service, name='Allergies', question_type='text',
            is_required=True, sequence=10)
        q_other = self._create_question(
            service, name='Extra notes', question_type='text',
            is_required=False, sequence=20)

        questions = self._fetch_questions(service)
        by_id = {q['id']: q for q in questions}
        answers = [
            self._answer_for(by_id[q_required.id], 'Peanuts'),
            self._answer_for(by_id[q_other.id], 'No onions'),
        ]
        resp = self._submit_booking(service, answers, access_token)
        self.assertEqual(resp.status_code, 201)
        booking_id = resp.json()['data']['booking_id']
        detail_answers = {
            item['question_id']: item['value']
            for item in self._booking_detail_answers(booking_id, access_token)
        }
        self.assertEqual(detail_answers, {
            q_required.id: 'Peanuts',
            q_other.id: 'No onions',
        })

    def test_question_deactivated_after_fetch_rejects_stale_answer(self):
        _session, access_token = self._create_access_token()
        service = self._make_question_service()
        q_deactivated = self._create_question(
            service, name='Allergies', question_type='text',
            is_required=True, sequence=10)
        q_still_active = self._create_question(
            service, name='Preferred Style', question_type='dropdown',
            is_required=True, selection_options='Classic\nModern',
            sequence=20)

        # Customer fetches the active questions.
        questions = self._fetch_questions(service)
        by_id = {q['id']: q for q in questions}
        self.assertIn(q_deactivated.id, by_id)
        self.assertIn(q_still_active.id, by_id)

        # The question is deactivated before submission.
        q_deactivated.write({'active': False})

        # Answering the now-stale question must be rejected with 422.
        stale_answers = [
            self._answer_for(by_id[q_deactivated.id], 'Peanuts'),
            self._answer_for(by_id[q_still_active.id], 'Classic'),
        ]
        resp = self._submit_booking(service, stale_answers, access_token)
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')
        self.assertEqual(body['error']['request_id'],
                         body['meta']['request_id'])
        self.assertFalse(self.Booking.search([
            ('service_id', '=', service.id),
        ]))

        # Client refetches: the deactivated question is no longer listed and
        # the customer can submit with the remaining active questions.
        refetched = self._fetch_questions(service)
        refetched_ids = {q['id'] for q in refetched}
        self.assertNotIn(q_deactivated.id, refetched_ids)
        self.assertIn(q_still_active.id, refetched_ids)

        refetched_dropdown = next(
            q for q in refetched if q['id'] == q_still_active.id)
        resp = self._submit_booking(
            service, [self._answer_for(refetched_dropdown, 'Modern')],
            access_token)
        self.assertEqual(resp.status_code, 201)

    def test_answers_omitted_or_empty_list_accepted_without_questions(self):
        """Omitted answers and [] both create bookings when no questions."""
        _session, access_token = self._create_access_token()
        service = self._make_question_service()
        # Omitted entirely: the standard payload carries no answers key.
        resp = self._post(
            '/api/v1/bookings',
            self._make_booking_payload(service_id=service.id),
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        # Explicit empty list, on a different slot of the same service.
        resp = self._post(
            '/api/v1/bookings',
            self._make_booking_payload(
                service_id=service.id, answers=[], start_time='11:00'),
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)

    def test_answers_null_and_non_array_rejected_without_booking(self):
        """Explicit null/object/other non-array answers return 422."""
        _session, access_token = self._create_access_token()
        service = self._make_question_service()
        for bad_answers in (None, {}, 'not-an-array'):
            with self.subTest(answers=bad_answers):
                resp = self._post(
                    '/api/v1/bookings',
                    self._make_booking_payload(
                        service_id=service.id, answers=bad_answers),
                    headers=self._bearer(access_token))
                self.assertEqual(resp.status_code, 422)
                self.assertEqual(
                    resp.json()['error']['code'], 'VALIDATION_ERROR')
                self.assertFalse(self.Booking.search([
                    ('service_id', '=', service.id),
                ]))

    def test_answers_omitted_or_empty_with_required_question_rejected(self):
        """Omitted/[] answers with a required question return 422."""
        _session, access_token = self._create_access_token()
        service = self._make_question_service()
        question = self._create_question(
            service, name='Allergies', question_type='text',
            is_required=True, sequence=10)
        # Answers field omitted entirely.
        resp = self._post(
            '/api/v1/bookings',
            self._make_booking_payload(service_id=service.id),
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['error']['code'], 'VALIDATION_ERROR')
        self.assertFalse(self.Booking.search([
            ('service_id', '=', service.id),
        ]))
        # Explicit empty list.
        resp = self._submit_booking(service, [], access_token)
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['error']['code'], 'VALIDATION_ERROR')
        self.assertFalse(self.Booking.search([
            ('service_id', '=', service.id),
        ]))
        # A valid answers list still succeeds (existing behavior).
        resp = self._submit_booking(
            service,
            [{'question_id': question.id, 'value': 'Peanuts'}],
            access_token)
        self.assertEqual(resp.status_code, 201)

    def test_answers_omitted_with_optional_only_questions_accepted(self):
        """Omitted answers succeed when only optional questions exist."""
        _session, access_token = self._create_access_token()
        service = self._make_question_service()
        self._create_question(
            service, name='Extra notes', question_type='text',
            is_required=False, sequence=10)
        resp = self._post(
            '/api/v1/bookings',
            self._make_booking_payload(service_id=service.id),
            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        self.assertTrue(self.Booking.search([
            ('service_id', '=', service.id),
        ]))
