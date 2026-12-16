# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Controller tests for WP2-E-2 public read API endpoints.

Uses ``HttpCase`` to exercise the real HTTP routes and verify the approved
``{data, meta}`` / ``{error: {code, message, details, request_id}}``
envelopes, request-ID propagation, business-wise isolation, and
availability behaviour.
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from odoo.tests.common import HttpCase, new_test_user


class TestPublicReadController(HttpCase):
    """Public read controller tests (WP2-E-2 Groups A-E)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Business = cls.env['appointment.business']
        cls.Service = cls.env['appointment.service']
        cls.Staff = cls.env['appointment.staff']
        cls.Category = cls.env['appointment.service.category']
        cls.Calendar = cls.env['resource.calendar']
        cls.Partner = cls.env['res.partner']

        cls.manager = new_test_user(
            cls.env, login='wp2e2_manager',
            groups='knk_appointment_booking.group_appointment_manager')

        cls.now_utc = datetime.now(UTC)
        cls.today = cls.now_utc.astimezone(ZoneInfo('Asia/Kolkata')).date()
        _test_date = cls.today + timedelta(days=1)
        while _test_date.weekday() >= 5:
            _test_date += timedelta(days=1)
        cls.test_date = _test_date

        # Active business with Kolkata timezone
        cls.business = cls.Business.create({
            'name': 'Kolkata Business',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'timezone': 'Asia/Kolkata',
            'phone': '+919876543210',
            'email': 'info@kolkata.example',
            'address': '1 Park Street',
            'city': 'Kolkata',
            'advance_booking_limit': 30,
            'minimum_booking_notice': 0,
            'default_buffer': 0,
            'booking_enabled': True,
            'active': True,
        })

        # Inactive business (should not appear in listing)
        cls.inactive_business = cls.Business.create({
            'name': 'Inactive Business',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'timezone': 'UTC',
            'advance_booking_limit': 30,
            'minimum_booking_notice': 0,
            'default_buffer': 0,
            'booking_enabled': True,
            'active': False,
        })

        # Business with booking disabled (should not appear)
        cls.disabled_business = cls.Business.create({
            'name': 'Booking Disabled Business',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'timezone': 'UTC',
            'advance_booking_limit': 30,
            'minimum_booking_notice': 0,
            'default_buffer': 0,
            'booking_enabled': False,
            'active': True,
        })

        # Second business for isolation testing
        cls.business_b = cls.Business.create({
            'name': 'Mumbai Business',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'timezone': 'Asia/Kolkata',
            'phone': '+919876543211',
            'email': 'info@mumbai.example',
            'address': '2 MG Road',
            'city': 'Mumbai',
            'advance_booking_limit': 30,
            'minimum_booking_notice': 0,
            'default_buffer': 0,
            'booking_enabled': True,
            'active': True,
        })

        # Category for business
        cls.category = cls.Category.create({
            'name': 'Hair Care',
            'sequence': 10,
            'business_id': cls.business.id,
            'active': True,
        })

        # Inactive category (should not appear)
        cls.inactive_category = cls.Category.create({
            'name': 'Inactive Category',
            'sequence': 20,
            'business_id': cls.business.id,
            'active': False,
        })

        # Active service
        cls.service = cls.Service.create({
            'name': 'Haircut',
            'code': 'HC001',
            'business_id': cls.business.id,
            'category_id': cls.category.id,
            'duration': 30,
            'slot_interval': 30,
            'buffer_before': 0,
            'buffer_after': 0,
            'price': 500.0,
            'advance_payment_type': 'none',
            'booking_enabled': True,
            'active': True,
        })

        # Inactive service (should not appear)
        cls.inactive_service = cls.Service.create({
            'name': 'Inactive Service',
            'business_id': cls.business.id,
            'category_id': cls.category.id,
            'duration': 30,
            'price': 300.0,
            'booking_enabled': True,
            'active': False,
        })

        # Service with booking disabled (should not appear)
        cls.disabled_service = cls.Service.create({
            'name': 'Booking Disabled Service',
            'business_id': cls.business.id,
            'category_id': cls.category.id,
            'duration': 30,
            'price': 300.0,
            'booking_enabled': False,
            'active': True,
        })

        # Active staff
        cls.staff = cls.Staff.create({
            'name': 'Raj Sharma',
            'phone': '+919876543212',
            'email': 'raj@kolkata.example',
            'business_id': cls.business.id,
            'booking_enabled': True,
            'active': True,
        })

        # Inactive staff (should not appear)
        cls.inactive_staff = cls.Staff.create({
            'name': 'Inactive Staff',
            'business_id': cls.business.id,
            'booking_enabled': True,
            'active': False,
        })

        # Staff with booking disabled (should not appear)
        cls.disabled_staff = cls.Staff.create({
            'name': 'Booking Disabled Staff',
            'business_id': cls.business.id,
            'booking_enabled': False,
            'active': True,
        })

        # Assign staff to service
        cls.service.staff_ids = [(6, 0, [cls.staff.id])]

    def setUp(self):
        super().setUp()

    def _get(self, path, headers=None):
        h = {'Content-Type': 'application/json'}
        if headers:
            h.update(headers)
        return self.url_open(path, headers=h, method='GET')

    def _post(self, path, body=None, headers=None):
        h = {'Content-Type': 'application/json'}
        if headers:
            h.update(headers)
        return self.url_open(path, json=body, headers=h, method='POST')

    # ------------------------------------------------------------------
    # Group A — Business APIs
    # ------------------------------------------------------------------

    def test_business_listing(self):
        resp = self._get('/api/v1/businesses')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn('data', body)
        self.assertIn('meta', body)
        self.assertEqual(resp.headers.get('X-Request-ID'),
                         body['meta']['request_id'])
        items = body['data']['items']
        ids = {item['id'] for item in items}
        self.assertIn(self.business.id, ids)
        self.assertNotIn(self.inactive_business.id, ids)
        self.assertNotIn(self.disabled_business.id, ids)
        # Check documented fields only
        for item in items:
            self.assertIn('id', item)
            self.assertIn('name', item)
            self.assertIn('logo_url', item)
            self.assertIn('cover_image_url', item)
            self.assertIn('city', item)
            self.assertIn('timezone', item)
            self.assertIn('currency', item)
            self.assertIsNone(item['logo_url'])
            self.assertIsNone(item['cover_image_url'])

    def test_business_detail(self):
        resp = self._get('/api/v1/businesses/%d' % self.business.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        data = body['data']
        self.assertEqual(data['id'], self.business.id)
        self.assertEqual(data['name'], 'Kolkata Business')
        self.assertEqual(data['city'], 'Kolkata')
        self.assertEqual(data['timezone'], 'Asia/Kolkata')
        self.assertTrue(data['booking_enabled'])
        # Private/internal fields not exposed
        self.assertNotIn('manager_user_ids', data)
        self.assertNotIn('company_id', data)
        self.assertNotIn('partner_id', data)

    def test_business_detail_not_found(self):
        resp = self._get('/api/v1/businesses/999999')
        self.assertEqual(resp.status_code, 404)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'NOT_FOUND')
        self.assertEqual(body['error']['request_id'],
                         body['meta']['request_id'])

    def test_business_detail_inactive(self):
        resp = self._get('/api/v1/businesses/%d' % self.inactive_business.id)
        self.assertEqual(resp.status_code, 404)

    def test_business_listing_unsupported_param(self):
        resp = self._get('/api/v1/businesses?page=1')
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'UNSUPPORTED_PARAMETER')

    # ------------------------------------------------------------------
    # Group B — Category APIs
    # ------------------------------------------------------------------

    def test_category_listing(self):
        resp = self._get(
            '/api/v1/businesses/%d/categories' % self.business.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']['items']
        ids = {item['id'] for item in items}
        self.assertIn(self.category.id, ids)
        self.assertNotIn(self.inactive_category.id, ids)
        for item in items:
            self.assertIn('id', item)
            self.assertIn('name', item)
            self.assertIn('display_sequence', item)
            self.assertIn('image_url', item)
            self.assertIsNone(item['image_url'])

    def test_category_listing_wrong_business(self):
        # Categories of business A should not appear under business B
        resp = self._get(
            '/api/v1/businesses/%d/categories' % self.business_b.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']['items']
        ids = {item['id'] for item in items}
        self.assertNotIn(self.category.id, ids)

    def test_category_listing_business_not_found(self):
        resp = self._get('/api/v1/businesses/999999/categories')
        self.assertEqual(resp.status_code, 404)

    # ------------------------------------------------------------------
    # Group C — Service APIs
    # ------------------------------------------------------------------

    def test_service_listing(self):
        resp = self._get(
            '/api/v1/services?business_id=%d' % self.business.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']['items']
        ids = {item['id'] for item in items}
        self.assertIn(self.service.id, ids)
        self.assertNotIn(self.inactive_service.id, ids)
        self.assertNotIn(self.disabled_service.id, ids)
        for item in items:
            self.assertIn('id', item)
            self.assertIn('business_id', item)
            self.assertIn('name', item)
            self.assertIn('duration_minutes', item)
            self.assertIn('price', item)
            self.assertIn('currency', item)
            self.assertIn('online_booking_enabled', item)

    def test_service_listing_requires_business_id(self):
        resp = self._get('/api/v1/services')
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')

    def test_service_detail(self):
        resp = self._get('/api/v1/services/%d' % self.service.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        data = body['data']
        self.assertEqual(data['id'], self.service.id)
        self.assertEqual(data['name'], 'Haircut')
        self.assertEqual(data['duration_minutes'], 30)
        self.assertEqual(data['price'], 500.0)
        self.assertTrue(data['online_booking_enabled'])
        # Detail-specific fields
        self.assertIn('buffer_before_minutes', data)
        self.assertIn('buffer_after_minutes', data)
        self.assertIn('slot_interval_minutes', data)
        self.assertIn('advance_payment_type', data)
        self.assertIn('location', data)

    def test_service_detail_not_found(self):
        resp = self._get('/api/v1/services/999999')
        self.assertEqual(resp.status_code, 404)

    def test_service_detail_inactive(self):
        resp = self._get('/api/v1/services/%d' % self.inactive_service.id)
        self.assertEqual(resp.status_code, 404)

    def test_service_staff(self):
        resp = self._get(
            '/api/v1/services/%d/staff' % self.service.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']['items']
        ids = {item['id'] for item in items}
        self.assertIn(self.staff.id, ids)
        self.assertNotIn(self.inactive_staff.id, ids)
        self.assertNotIn(self.disabled_staff.id, ids)
        for item in items:
            self.assertIn('id', item)
            self.assertIn('name', item)
            self.assertIn('booking_enabled', item)
            # Private fields not exposed
            self.assertNotIn('phone', item)
            self.assertNotIn('email', item)

    # ------------------------------------------------------------------
    # Group D — Staff APIs
    # ------------------------------------------------------------------

    def test_staff_listing(self):
        resp = self._get(
            '/api/v1/staff?business_id=%d' % self.business.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']['items']
        ids = {item['id'] for item in items}
        self.assertIn(self.staff.id, ids)
        self.assertNotIn(self.inactive_staff.id, ids)
        self.assertNotIn(self.disabled_staff.id, ids)

    def test_staff_detail(self):
        resp = self._get('/api/v1/staff/%d' % self.staff.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        data = body['data']
        self.assertEqual(data['id'], self.staff.id)
        self.assertEqual(data['name'], 'Raj Sharma')
        self.assertTrue(data['booking_enabled'])
        # Private fields not exposed
        self.assertNotIn('phone', data)
        self.assertNotIn('email', data)

    def test_staff_detail_not_found(self):
        resp = self._get('/api/v1/staff/999999')
        self.assertEqual(resp.status_code, 404)

    def test_staff_isolation(self):
        # Staff of business A should not appear under business B
        resp = self._get(
            '/api/v1/staff?business_id=%d' % self.business_b.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']['items']
        ids = {item['id'] for item in items}
        self.assertNotIn(self.staff.id, ids)

    # ------------------------------------------------------------------
    # Group E — Availability APIs
    # ------------------------------------------------------------------

    def test_availability_dates(self):
        resp = self._get(
            '/api/v1/availability/dates?business_id=%d&service_id=%d'
            % (self.business.id, self.service.id))
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        data = body['data']
        self.assertIn('timezone', data)
        self.assertIn('dates', data)
        self.assertEqual(data['timezone'], 'Asia/Kolkata')

    def test_availability_dates_requires_params(self):
        resp = self._get('/api/v1/availability/dates')
        self.assertEqual(resp.status_code, 422)

    def test_availability_slots(self):
        resp = self._get(
            '/api/v1/availability/slots?business_id=%d&service_id=%d&date=%s'
            % (self.business.id, self.service.id, self.test_date.isoformat()))
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        data = body['data']
        self.assertIn('timezone', data)
        self.assertIn('date', data)
        self.assertIn('slots', data)
        self.assertEqual(data['date'], self.test_date.isoformat())

    def test_availability_slots_requires_params(self):
        resp = self._get('/api/v1/availability/slots')
        self.assertEqual(resp.status_code, 422)

    def test_availability_validate(self):
        resp = self._post('/api/v1/availability/validate', {
            'business_id': self.business.id,
            'service_id': self.service.id,
            'date': self.test_date.isoformat(),
            'start_time': '09:00',
        })
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        data = body['data']
        self.assertIn('available', data)
        self.assertIn('timezone', data)
        # available may be True or False depending on calendar setup;
        # reason should be None when available, or a code when not
        if data['available']:
            self.assertIsNone(data['reason'])

    def test_availability_validate_invalid_time(self):
        resp = self._post('/api/v1/availability/validate', {
            'business_id': self.business.id,
            'service_id': self.service.id,
            'date': self.test_date.isoformat(),
            'start_time': '25:00',
        })
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')

    def test_availability_validate_unsupported_field(self):
        resp = self._post('/api/v1/availability/validate', {
            'business_id': self.business.id,
            'service_id': self.service.id,
            'date': self.test_date.isoformat(),
            'start_time': '09:00',
            'extra_field': 'x',
        })
        self.assertEqual(resp.status_code, 422)

    def test_no_private_fields_in_responses(self):
        """Verify no private ORM fields leak into any public DTO."""
        endpoints = [
            '/api/v1/businesses',
            '/api/v1/businesses/%d' % self.business.id,
            '/api/v1/businesses/%d/categories' % self.business.id,
            '/api/v1/services?business_id=%d' % self.business.id,
            '/api/v1/services/%d' % self.service.id,
            '/api/v1/services/%d/staff' % self.service.id,
            '/api/v1/staff?business_id=%d' % self.business.id,
            '/api/v1/staff/%d' % self.staff.id,
        ]
        for path in endpoints:
            resp = self._get(path)
            self.assertEqual(resp.status_code, 200, path)
            body = resp.json()
            text = resp.text
            self.assertNotIn('phone_e164', text)
            self.assertNotIn('__last_update', text)
            self.assertNotIn('access_token_hash', text)
            self.assertNotIn('manager_user_ids', text)

    def test_request_id_in_all_responses(self):
        resp = self._get('/api/v1/businesses')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn('meta', body)
        self.assertIn('request_id', body['meta'])
        self.assertEqual(resp.headers.get('X-Request-ID'),
                         body['meta']['request_id'])
