# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Controller tests for WP2-E-2 public read API endpoints.

Uses ``HttpCase`` to exercise the real HTTP routes and verify the approved
``{data, meta}`` / ``{error: {code, message, details, request_id}}``
envelopes, request-ID propagation, business-wise isolation, and
availability behaviour.
"""

from datetime import UTC, date, datetime, time, timedelta
from unittest.mock import patch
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

        # Second category for business (for dedup/normalization tests)
        cls.category_dental = cls.Category.create({
            'name': 'Dental Services',
            'sequence': 20,
            'business_id': cls.business.id,
            'active': True,
        })

        # Same-named category on business_b (for cross-business dedup test)
        cls.category_b_hair = cls.Category.create({
            'name': 'Hair Care',
            'sequence': 10,
            'business_id': cls.business_b.id,
            'active': True,
        })

        # Whitespace variant category on business_b (for normalization test)
        cls.category_b_hair_ws = cls.Category.create({
            'name': '  Hair Care  ',
            'sequence': 15,
            'business_id': cls.business_b.id,
            'active': True,
        })

        # Service on business_b linked to its "Hair Care" category
        cls.service_b_hair = cls.Service.create({
            'name': 'Mumbai Haircut',
            'code': 'MHC001',
            'business_id': cls.business_b.id,
            'category_id': cls.category_b_hair.id,
            'duration': 30,
            'slot_interval': 30,
            'buffer_before': 0,
            'buffer_after': 0,
            'price': 600.0,
            'advance_payment_type': 'none',
            'booking_enabled': True,
            'active': True,
        })

        # Dental service for business (for "dental services" category)
        cls.service_dental = cls.Service.create({
            'name': 'Dental Checkup',
            'code': 'DENT001',
            'business_id': cls.business.id,
            'category_id': cls.category_dental.id,
            'duration': 45,
            'slot_interval': 45,
            'buffer_before': 0,
            'buffer_after': 0,
            'price': 800.0,
            'advance_payment_type': 'none',
            'booking_enabled': True,
            'active': True,
        })

        # Inactive category on business_b
        cls.inactive_category_b = cls.Category.create({
            'name': 'Inactive Category B',
            'sequence': 30,
            'business_id': cls.business_b.id,
            'active': False,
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

        # Task 5.1/5.2: staff fields and business working schedule
        cls.staff.write({
            'specialization': 'Hair Stylist',
            'experience_years': 6,
        })
        cls.business_hours_calendar = cls.Calendar.create({
            'name': 'T5 Business Hours',
            'company_id': cls.business.company_id.id,
            'attendance_ids': [
                (0, 0, {'dayofweek': str(day),
                        'hour_from': 9.5, 'hour_to': 18.0})
                for day in range(5)
            ] + [
                (0, 0, {'dayofweek': '5',
                        'hour_from': 10.0, 'hour_to': 14.0}),
            ],
        })
        cls.business.write({
            'working_schedule_id': cls.business_hours_calendar.id,
        })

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
        items = body['data']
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

    def test_business_detail_payment_options_default(self):
        resp = self._get('/api/v1/businesses/%d' % self.business.id)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertEqual(data['payment_options'], [
            {'code': 'online', 'label': 'Pay online', 'available': False},
            {'code': 'pay_at_business', 'label': 'Pay at business',
             'available': True},
        ])
        for item in data['payment_options']:
            self.assertEqual(set(item), {'code', 'label', 'available'})
        self.assertNotIn('payment_online_enabled', data)
        self.assertNotIn('payment_pay_at_business_enabled', data)
        text = resp.text.lower()
        for forbidden in ('razorpay', 'secret', 'merchant', 'webhook'):
            self.assertNotIn(forbidden, text)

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
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')

    # ------------------------------------------------------------------
    # Group B — Category APIs
    # ------------------------------------------------------------------

    def test_category_listing(self):
        resp = self._get(
            '/api/v1/businesses/%d/categories' % self.business.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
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
        items = body['data']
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
        items = body['data']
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
            self.assertIsInstance(item['price'], str)
            self.assertRegex(item['price'], r'^\d+\.\d{2}$')

    def test_service_price_is_decimal_string_whole_fractional_zero(self):
        cases = [
            ('PRICE_WHOLE', 500.0, '500.00'),
            ('PRICE_FRACTIONAL', 499.5, '499.50'),
            ('PRICE_CENTS', 123.45, '123.45'),
            ('PRICE_ZERO', 0.0, '0.00'),
        ]
        for code, price, expected in cases:
            with self.subTest(code=code):
                service = self.Service.create({
                    'name': 'Price %s' % code,
                    'code': code,
                    'business_id': self.business.id,
                    'category_id': self.category.id,
                    'duration': 30,
                    'price': price,
                    'booking_enabled': True,
                    'active': True,
                })
                detail = self._get('/api/v1/services/%d' % service.id)
                self.assertEqual(detail.status_code, 200)
                data = detail.json()['data']
                self.assertEqual(data['price'], expected)
                self.assertEqual(data['currency'], service.currency_id.name)
        listed = self._get(
            '/api/v1/services?business_id=%d&limit=100' % self.business.id)
        self.assertEqual(listed.status_code, 200)
        by_code = {item['code']: item for item in listed.json()['data']}
        for code, _price, expected in cases:
            self.assertEqual(by_code[code]['price'], expected)

    def test_service_listing_requires_business_id(self):
        resp = self._get('/api/v1/services')
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')

    # ------------------------------------------------------------------
    # Group B2 — Aggregate Categories (NEW)
    # ------------------------------------------------------------------

    def test_aggregate_categories_listing(self):
        resp = self._get('/api/v1/categories')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
        keys = {item['key'] for item in items}
        self.assertIn('hair care', keys)
        self.assertIn('dental services', keys)
        for item in items:
            self.assertIn('key', item)
            self.assertIn('name', item)
            self.assertIn('business_count', item)
            self.assertIn('image_url', item)
            self.assertIsNone(item['image_url'])

    def test_aggregate_categories_dedup_across_businesses(self):
        resp = self._get('/api/v1/categories')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
        hair_items = [i for i in items if i['key'] == 'hair care']
        self.assertEqual(len(hair_items), 1)
        hair_item = hair_items[0]
        self.assertEqual(hair_item['business_count'], 2)

    def test_aggregate_categories_deterministic_display_name(self):
        resp = self._get('/api/v1/categories')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
        hair_items = [i for i in items if i['key'] == 'hair care']
        self.assertEqual(len(hair_items), 1)
        self.assertEqual(hair_items[0]['name'], 'Hair Care')

    def test_aggregate_categories_excludes_inactive_category(self):
        resp = self._get('/api/v1/categories')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
        keys = {item['key'] for item in items}
        self.assertNotIn('inactive category', keys)
        self.assertNotIn('inactive category b', keys)

    def test_aggregate_categories_ownership_constraint_enforced(self):
        # The ORM constraint prevents service-category ownership mismatch
        from odoo.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            self.Service.create({
                'name': 'Mismatch Attempt',
                'code': 'MIS002',
                'business_id': self.business.id,
                'category_id': self.category_b_hair.id,  # belongs to business_b
                'duration': 30,
                'price': 100.0,
                'booking_enabled': True,
                'active': True,
            })

    def test_aggregate_categories_ownership_mismatch_excluded(self):
        # Since ownership is enforced at the ORM level, all categories in the
        # aggregate list come from owned services. Verify business_count is
        # correct for cross-business categories.
        resp = self._get('/api/v1/categories')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
        hair_items = [i for i in items if i['key'] == 'hair care']
        self.assertEqual(len(hair_items), 1)
        # business_count=2 (business + business_b via their own owned services)
        self.assertEqual(hair_items[0]['business_count'], 2)

    def test_aggregate_categories_business_count_distinct(self):
        resp = self._get('/api/v1/categories')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
        for item in items:
            if item['key'] == 'hair care':
                self.assertEqual(item['business_count'], 2)
            elif item['key'] == 'dental services':
                self.assertEqual(item['business_count'], 1)

    def test_aggregate_categories_pagination(self):
        resp = self._get('/api/v1/categories?limit=1&offset=0')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(len(body['data']), 1)
        self.assertEqual(body['meta']['limit'], 1)
        self.assertEqual(body['meta']['offset'], 0)
        self.assertGreaterEqual(body['meta']['total'], 2)

    def test_aggregate_categories_empty_state(self):
        resp = self._get('/api/v1/categories?limit=100')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIsInstance(body['data'], list)
        self.assertIn('total', body['meta'])

    # ------------------------------------------------------------------
    # Group C1 Extended — Service Category Name Filtering (NEW)
    # ------------------------------------------------------------------

    def test_services_category_name_cross_business(self):
        resp = self._get('/api/v1/services?category=Hair Care')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
        service_names = {item['name'] for item in items}
        self.assertIn('Haircut', service_names)
        self.assertIn('Mumbai Haircut', service_names)
        for item in items:
            self.assertIn('business_name', item)
            self.assertIn('business_id', item)

    def test_services_category_name_case_insensitive(self):
        resp = self._get('/api/v1/services?category=hair%20care')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
        service_names = {item['name'] for item in items}
        self.assertIn('Haircut', service_names)
        self.assertIn('Mumbai Haircut', service_names)

    def test_services_category_name_whitespace(self):
        resp = self._get('/api/v1/services?category=%20%20Hair%20Care%20%20')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
        service_names = {item['name'] for item in items}
        self.assertIn('Haircut', service_names)
        self.assertIn('Mumbai Haircut', service_names)

    def test_services_category_name_ownership_enforced(self):
        # ORM constraint prevents mismatched ownership, so all services
        # returned for a category name already satisfy ownership.
        resp = self._get('/api/v1/services?category=Hair Care')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
        service_names = {item['name'] for item in items}
        self.assertIn('Haircut', service_names)
        self.assertIn('Mumbai Haircut', service_names)

    def test_services_category_name_requires_business_id_or_category(self):
        resp = self._get('/api/v1/services')
        self.assertEqual(resp.status_code, 422)

    def test_services_category_id_without_business_id_422(self):
        resp = self._get('/api/v1/services?category_id=%d' % self.category.id)
        self.assertEqual(resp.status_code, 422)

    def test_services_category_and_category_id_conflict_422(self):
        resp = self._get(
            '/api/v1/services?category=Hair Care&category_id=%d'
            % self.category.id)
        self.assertEqual(resp.status_code, 422)

    def test_services_whitespace_only_category_with_business_id(self):
        resp = self._get(
            '/api/v1/services?business_id=%d&category=%s'
            % (self.business.id, '  '))
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
        self.assertIn(self.service.id, {item['id'] for item in items})

    def test_services_whitespace_only_category_without_business_id_422(self):
        resp = self._get('/api/v1/services?category=%20%20')
        self.assertEqual(resp.status_code, 422)

    def test_services_category_plus_search(self):
        resp = self._get(
            '/api/v1/services?business_id=%d&category=Hair Care&search=Haircut'
            % self.business.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['name'], 'Haircut')

    def test_services_business_scoped_category_filter(self):
        resp = self._get(
            '/api/v1/services?business_id=%d&category=Hair Care'
            % self.business.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
        service_names = {item['name'] for item in items}
        self.assertIn('Haircut', service_names)
        for item in items:
            self.assertNotIn('business_name', item)

    def test_services_category_id_behavior_unchanged(self):
        resp = self._get(
            '/api/v1/services?business_id=%d&category_id=%d'
            % (self.business.id, self.category.id))
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
        self.assertIn(self.service.id, {item['id'] for item in items})

    def test_business_listing_category_discovery(self):
        resp = self._get('/api/v1/businesses?category=Hair Care')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
        biz_ids = {item['id'] for item in items}
        self.assertIn(self.business.id, biz_ids)
        self.assertIn(self.business_b.id, biz_ids)

    def test_business_listing_category_no_match(self):
        resp = self._get('/api/v1/businesses?category=NonExistent')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(len(body['data']), 0)

    def test_business_listing_category_whitespace_treated_as_absent(self):
        resp = self._get('/api/v1/businesses?category=%20%20')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertGreaterEqual(len(body['data']), 2)

    def test_per_business_category_endpoint_unchanged(self):
        resp = self._get(
            '/api/v1/businesses/%d/categories' % self.business.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
        ids = {item['id'] for item in items}
        self.assertIn(self.category.id, ids)
        self.assertNotIn(self.inactive_category.id, ids)

    def test_service_detail(self):
        resp = self._get('/api/v1/services/%d' % self.service.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        data = body['data']
        self.assertEqual(data['id'], self.service.id)
        self.assertEqual(data['name'], 'Haircut')
        self.assertEqual(data['duration_minutes'], 30)
        self.assertEqual(data['price'], '500.00')
        self.assertEqual(data['currency'], self.service.currency_id.name)
        self.assertTrue(data['online_booking_enabled'])
        # Detail-specific fields
        self.assertIn('buffer_before_minutes', data)
        self.assertIn('buffer_after_minutes', data)
        self.assertIn('slot_interval_minutes', data)
        # Legacy advance field is storage-only; never in the public DTO.
        self.assertNotIn('advance_payment_type', data)
        self.assertIn('location', data)

    def test_service_detail_payment_options_default(self):
        resp = self._get('/api/v1/services/%d' % self.service.id)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertEqual(data['payment_options'], [
            {'code': 'online', 'label': 'Pay online', 'available': False},
            {'code': 'pay_at_business', 'label': 'Pay at business',
             'available': True},
        ])
        self.assertNotIn('payment_required', data)
        for item in data['payment_options']:
            self.assertEqual(set(item), {'code', 'label', 'available'})
        text = resp.text.lower()
        for forbidden in ('razorpay', 'secret', 'merchant', 'webhook'):
            self.assertNotIn(forbidden, text)

    def test_payment_options_reflect_configuration_and_test_mode_gate(self):
        self.business.write({'payment_online_enabled': True})
        # Enablement flag alone is insufficient without configuration and
        # Test Mode verification.
        resp = self._get('/api/v1/businesses/%d' % self.business.id)
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.json()['data']['payment_options'][0]['available'])
        business_cls = type(self.Business)
        with patch.object(
                business_cls, '_is_razorpay_configured',
                return_value=True), patch.object(
                business_cls, '_is_razorpay_test_mode_verified',
                return_value=True):
            resp = self._get('/api/v1/businesses/%d' % self.business.id)
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(
                resp.json()['data']['payment_options'][0]['available'])
            service_resp = self._get('/api/v1/services/%d' % self.service.id)
            self.assertEqual(service_resp.status_code, 200)
            self.assertTrue(
                service_resp.json()['data']['payment_options'][0]['available'])
            # Service-level restrictions are applied server-side.
            service_cls = type(self.Service)
            with patch.object(
                    service_cls, '_get_allowed_payment_option_codes',
                    return_value={'online'}):
                service_resp = self._get(
                    '/api/v1/services/%d' % self.service.id)
                self.assertEqual(service_resp.status_code, 200)
                options = service_resp.json()['data']['payment_options']
                self.assertTrue(options[0]['available'])
                self.assertFalse(options[1]['available'])
        self.business.write({
            'payment_pay_at_business_enabled': False,
            'payment_online_enabled': False,
        })
        resp = self._get('/api/v1/businesses/%d' % self.business.id)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            [item['available']
             for item in resp.json()['data']['payment_options']],
            [False, False])

    def test_payment_options_are_isolated_per_business(self):
        self.business.write({'payment_online_enabled': True})
        business_cls = type(self.Business)
        with patch.object(
                business_cls, '_is_razorpay_configured',
                return_value=True), patch.object(
                business_cls, '_is_razorpay_test_mode_verified',
                return_value=True):
            resp_a = self._get('/api/v1/businesses/%d' % self.business.id)
            resp_b = self._get('/api/v1/businesses/%d' % self.business_b.id)
        self.assertEqual(resp_a.status_code, 200)
        self.assertEqual(resp_b.status_code, 200)
        options_a = resp_a.json()['data']['payment_options']
        options_b = resp_b.json()['data']['payment_options']
        self.assertTrue(options_a[0]['available'])
        self.assertFalse(options_b[0]['available'])
        self.assertTrue(options_b[1]['available'])
        for forbidden in ('razorpay', 'secret', 'merchant', 'webhook',
                          'payment_online_enabled',
                          'payment_pay_at_business_enabled'):
            self.assertNotIn(forbidden, resp_b.text.lower())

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
        items = body['data']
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
        items = body['data']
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

    # ------------------------------------------------------------------
    # Task 5 — T5.1 staff fields / T5.2 business hours DTO population
    # ------------------------------------------------------------------

    def test_staff_detail_populates_specialization_and_experience(self):
        resp = self._get('/api/v1/staff/%d' % self.staff.id)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertEqual(data['specialization'], 'Hair Stylist')
        self.assertEqual(data['experience_years'], 6)
        expected_keys = {
            'id', 'name', 'profile_image_url', 'description',
            'specialization', 'experience_years', 'booking_enabled',
        }
        self.assertEqual(set(data.keys()), expected_keys)

    def test_staff_unset_fields_are_explicit_null(self):
        unset_staff = self.Staff.create({
            'name': 'Unset Fields Staff',
            'business_id': self.business.id,
            'booking_enabled': True,
            'active': True,
        })
        resp = self._get('/api/v1/staff/%d' % unset_staff.id)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertEqual(data['specialization'], None)
        self.assertEqual(data['experience_years'], 0)

    def test_service_staff_populates_specialization_and_experience(self):
        resp = self._get(
            '/api/v1/services/%d/staff' % self.service.id)
        self.assertEqual(resp.status_code, 200)
        items = {item['id']: item for item in resp.json()['data']}
        self.assertIn(self.staff.id, items)
        item = items[self.staff.id]
        self.assertEqual(item['specialization'], 'Hair Stylist')
        self.assertEqual(item['experience_years'], 6)
        expected_keys = {
            'id', 'name', 'profile_image_url', 'description',
            'specialization', 'experience_years', 'booking_enabled',
        }
        self.assertEqual(set(item.keys()), expected_keys)

    def test_business_detail_opening_closing_hours(self):
        resp = self._get('/api/v1/businesses/%d' % self.business.id)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        # Earliest hour_from (9.5) -> 09:30; latest hour_to (18.0) -> 18:00
        # over the five weekdays + the Saturday line (10:00-14:00).
        self.assertEqual(data['opening_hours'], '09:30')
        self.assertEqual(data['closing_hours'], '18:00')

    def test_business_hours_null_when_schedule_unset(self):
        b = self.Business.create({
            'name': 'No Schedule Business',
            'manager_user_ids': [(6, 0, [self.manager.id])],
            'timezone': 'UTC',
            'booking_enabled': True,
            'active': True,
        })
        resp = self._get('/api/v1/businesses/%d' % b.id)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertIn('opening_hours', data)
        self.assertIn('closing_hours', data)
        self.assertIsNone(data['opening_hours'])
        self.assertIsNone(data['closing_hours'])
        # list item does NOT carry the hour keys (detail-only, owner correction)
        listing = self._get('/api/v1/businesses?search=No%20Schedule')
        self.assertEqual(listing.status_code, 200)
        item = [i for i in listing.json()['data'] if i['id'] == b.id][0]
        self.assertNotIn('opening_hours', item)
        self.assertNotIn('closing_hours', item)

    def test_business_list_dto_key_set_unchanged(self):
        """T5.2 correction: the business list item key set is unchanged."""
        resp = self._get('/api/v1/businesses')
        self.assertEqual(resp.status_code, 200)
        items = resp.json()['data']
        self.assertTrue(items)
        expected = {
            'id', 'name', 'logo_url', 'cover_image_url', 'category',
            'city', 'timezone', 'currency',
        }
        for item in items:
            self.assertEqual(set(item.keys()) - {'distance_km'}, expected)

    def test_business_hours_null_for_flexible_schedule(self):
        flex = self.Calendar.create({
            'name': 'T5 Flexible Hours',
            'calendar_type': 'undefined',
            'company_id': self.business.company_id.id,
        })
        b = self.Business.create({
            'name': 'Flexible Schedule Business',
            'manager_user_ids': [(6, 0, [self.manager.id])],
            'timezone': 'UTC',
            'booking_enabled': True,
            'active': True,
            'working_schedule_id': flex.id,
        })
        resp = self._get('/api/v1/businesses/%d' % b.id)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertIsNone(data['opening_hours'])
        self.assertIsNone(data['closing_hours'])

    def test_business_hours_null_for_variable_schedule(self):
        variable = self.Calendar.create({
            'name': 'T5 Variable Hours',
            'calendar_type': 'variable',
            'company_id': self.business.company_id.id,
        })
        b = self.Business.create({
            'name': 'Variable Schedule Business',
            'manager_user_ids': [(6, 0, [self.manager.id])],
            'timezone': 'UTC',
            'booking_enabled': True,
            'active': True,
            'working_schedule_id': variable.id,
        })
        resp = self._get('/api/v1/businesses/%d' % b.id)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertIsNone(data['opening_hours'])
        self.assertIsNone(data['closing_hours'])

    def test_staff_isolation(self):
        # Staff of business A should not appear under business B
        resp = self._get(
            '/api/v1/staff?business_id=%d' % self.business_b.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        items = body['data']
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


class TestServiceQuestionsController(HttpCase):
    """Tests for GET /api/v1/services/{id}/questions (Release 1)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Business = cls.env['appointment.business']
        cls.Service = cls.env['appointment.service']
        cls.Question = cls.env['appointment.question']
        cls.manager = new_test_user(
            cls.env, login='q_api_manager',
            groups='knk_appointment_booking.group_appointment_manager')

        cls.business_a = cls.Business.create({
            'name': 'Questions Business A',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'timezone': 'Asia/Kolkata',
            'booking_enabled': True,
            'active': True,
        })
        cls.business_b = cls.Business.create({
            'name': 'Questions Business B',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'timezone': 'Asia/Kolkata',
            'booking_enabled': True,
            'active': True,
        })
        cls.inactive_business = cls.Business.create({
            'name': 'Inactive Questions Business',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'timezone': 'UTC',
            'booking_enabled': True,
            'active': False,
        })
        cls.disabled_business = cls.Business.create({
            'name': 'Disabled Questions Business',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'timezone': 'UTC',
            'booking_enabled': False,
            'active': True,
        })

        cls.service_empty = cls.Service.create({
            'name': 'No Questions Service',
            'business_id': cls.business_a.id,
            'duration': 30,
            'price': 200.0,
            'booking_enabled': True,
            'active': True,
        })
        cls.service_a = cls.Service.create({
            'name': 'Consultation',
            'business_id': cls.business_a.id,
            'duration': 30,
            'price': 500.0,
            'booking_enabled': True,
            'active': True,
        })
        cls.service_other = cls.Service.create({
            'name': 'Other Service A',
            'business_id': cls.business_a.id,
            'duration': 30,
            'price': 300.0,
            'booking_enabled': True,
            'active': True,
        })
        cls.service_inactive = cls.Service.create({
            'name': 'Inactive Consultation',
            'business_id': cls.business_a.id,
            'duration': 30,
            'price': 500.0,
            'booking_enabled': True,
            'active': False,
        })
        cls.service_non_bookable = cls.Service.create({
            'name': 'Non-Bookable Consultation',
            'business_id': cls.business_a.id,
            'duration': 30,
            'price': 500.0,
            'booking_enabled': False,
            'active': True,
        })
        cls.service_in_inactive_biz = cls.Service.create({
            'name': 'Service In Inactive Biz',
            'business_id': cls.inactive_business.id,
            'duration': 30,
            'price': 500.0,
            'booking_enabled': True,
            'active': True,
        })
        cls.service_in_disabled_biz = cls.Service.create({
            'name': 'Service In Disabled Biz',
            'business_id': cls.disabled_business.id,
            'duration': 30,
            'price': 500.0,
            'booking_enabled': True,
            'active': True,
        })
        cls.service_b = cls.Service.create({
            'name': 'Service B',
            'business_id': cls.business_b.id,
            'duration': 30,
            'price': 400.0,
            'booking_enabled': True,
            'active': True,
        })

        # Active questions intentionally created out of sequence order.
        cls.q_dropdown = cls.Question.create({
            'name': 'Preferred Style',
            'question_type': 'dropdown',
            'is_required': True,
            'selection_options': 'Classic\n  Modern  \n\nMinimal',
            'sequence': 30,
            'active': True,
            'business_id': cls.business_a.id,
            'service_ids': [(6, 0, [cls.service_a.id])],
        })
        cls.q_text_req = cls.Question.create({
            'name': 'Allergies',
            'question_type': 'text',
            'is_required': True,
            'selection_options': 'Ignored on text',
            'sequence': 10,
            'active': True,
            'business_id': cls.business_a.id,
            'service_ids': [(6, 0, [cls.service_a.id])],
        })
        cls.q_yesno_opt = cls.Question.create({
            'name': 'First Visit?',
            'question_type': 'yesno',
            'is_required': False,
            'sequence': 20,
            'active': True,
            'business_id': cls.business_a.id,
            'service_ids': [(6, 0, [cls.service_a.id])],
        })
        cls.q_inactive = cls.Question.create({
            'name': 'Retired Question',
            'question_type': 'text',
            'is_required': True,
            'sequence': 5,
            'active': False,
            'business_id': cls.business_a.id,
            'service_ids': [(6, 0, [cls.service_a.id])],
        })
        cls.q_other_service = cls.Question.create({
            'name': 'Other Service Question',
            'question_type': 'text',
            'is_required': False,
            'sequence': 1,
            'active': True,
            'business_id': cls.business_a.id,
            'service_ids': [(6, 0, [cls.service_other.id])],
        })
        cls.q_biz_b = cls.Question.create({
            'name': 'Business B Question',
            'question_type': 'text',
            'is_required': True,
            'sequence': 1,
            'active': True,
            'business_id': cls.business_b.id,
            'service_ids': [(6, 0, [cls.service_b.id])],
        })

    def _get(self, path):
        return self.url_open(path, method='GET')

    def test_valid_service_with_no_questions(self):
        resp = self._get('/api/v1/services/%d/questions' % self.service_empty.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['data'], [])
        self.assertEqual(body['meta']['total'], 0)
        self.assertEqual(body['meta']['limit'], 0)
        self.assertEqual(body['meta']['offset'], 0)
        self.assertIn('request_id', body['meta'])
        self.assertEqual(resp.headers.get('X-Request-ID'),
                         body['meta']['request_id'])

    def test_active_questions_ordering_options_and_safe_fields(self):
        resp = self._get('/api/v1/services/%d/questions' % self.service_a.id)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        data = body['data']
        self.assertEqual(body['meta']['total'], 3)
        self.assertEqual([item['id'] for item in data], [
            self.q_text_req.id,
            self.q_yesno_opt.id,
            self.q_dropdown.id,
        ])
        expected_keys = {
            'id', 'name', 'question_type', 'is_required',
            'selection_options', 'sequence',
        }
        for item in data:
            self.assertEqual(set(item.keys()), expected_keys)
        # Required text question ignores selection_options.
        self.assertEqual(data[0], {
            'id': self.q_text_req.id,
            'name': 'Allergies',
            'question_type': 'text',
            'is_required': True,
            'selection_options': [],
            'sequence': 10,
        })
        # Optional yes/no question.
        self.assertFalse(data[1]['is_required'])
        self.assertEqual(data[1]['question_type'], 'yesno')
        self.assertEqual(data[1]['selection_options'], [])
        # Dropdown options trimmed with blank lines dropped.
        self.assertEqual(data[2]['question_type'], 'dropdown')
        self.assertTrue(data[2]['is_required'])
        self.assertEqual(
            data[2]['selection_options'], ['Classic', 'Modern', 'Minimal'])
        # Inactive, other-service, and cross-business questions excluded.
        names = [item['name'] for item in data]
        self.assertNotIn('Retired Question', names)
        self.assertNotIn('Other Service Question', names)
        self.assertNotIn('Business B Question', names)
        # No private/internal fields leaked.
        for forbidden in ('business_id', 'company_id', 'service_ids',
                          'active', '__last_update'):
            self.assertNotIn(forbidden, resp.text)

    def test_cross_business_question_link_isolated(self):
        # Even if a bad link were forced directly in the join table, the
        # endpoint filters strictly by service.business_id and company_id.
        # Runs inside the HttpCase TestCursor so it sees setUpClass rows and
        # rolls back automatically after the test.
        self.env.cr.execute(
            'INSERT INTO knk_question_service_rel (question_id, service_id) '
            'VALUES (%s, %s)',
            (self.q_biz_b.id, self.service_a.id))
        self.service_a.invalidate_recordset(['question_ids'])
        resp = self._get('/api/v1/services/%d/questions' % self.service_a.id)
        self.assertEqual(resp.status_code, 200)
        ids = [item['id'] for item in resp.json()['data']]
        self.assertNotIn(self.q_biz_b.id, ids)

    def test_inactive_non_bookable_and_unavailable_business_rejected(self):
        for service in (
            self.service_inactive,
            self.service_non_bookable,
            self.service_in_inactive_biz,
            self.service_in_disabled_biz,
        ):
            resp = self._get('/api/v1/services/%d/questions' % service.id)
            self.assertEqual(resp.status_code, 404, service.name)
            body = resp.json()
            self.assertEqual(body['error']['code'], 'NOT_FOUND')
            self.assertNotIn(service.business_id.name, resp.text)

    def test_invalid_service_ids_and_unsupported_query_params(self):
        for path in (
            '/api/v1/services/0/questions',
            '/api/v1/services/999999/questions',
        ):
            resp = self._get(path)
            self.assertEqual(resp.status_code, 404, path)
            self.assertEqual(resp.json()['error']['code'], 'NOT_FOUND')
        resp_alpha = self._get('/api/v1/services/not-an-id/questions')
        self.assertEqual(resp_alpha.status_code, 404)
        resp_extra = self._get(
            '/api/v1/services/%d/questions?foo=bar' % self.service_a.id)
        self.assertEqual(resp_extra.status_code, 422)
        self.assertEqual(resp_extra.json()['error']['code'], 'VALIDATION_ERROR')

    def test_no_public_orm_access_introduced(self):
        from odoo.exceptions import AccessError
        public_user = self.env.ref('base.public_user')
        with self.assertRaises(AccessError):
            self.Question.with_user(public_user).search([])
        with self.assertRaises(AccessError):
            self.Service.with_user(public_user).search([])
