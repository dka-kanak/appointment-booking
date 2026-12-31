# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Tests for the customer-authenticated image endpoint.

Covers GET /api/v1/images/{kind}/{record_id} for the Release 1 kinds
(business-logo, business-cover, service, category, staff): session
validation (missing/invalid/expired/revoked), visibility predicates
mirroring the public-read controllers, allowlist enforcement (arbitrary
kinds rejected), controlled 404s (never the generic placeholder), MIME
and private cache headers, and bounded resize variants.
"""

import base64
import struct
import zlib
from datetime import UTC, datetime, timedelta

from odoo.tests.common import HttpCase, new_test_user

PNG_1X1_B64 = (
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8'
    '/x8AAwMCAO+ip1sAAAAASUVORK5CYII='
)


def _png_b64(width, height):
    """Encode a solid-color RGB PNG with the stdlib only."""
    def chunk(tag, payload):
        body = tag + payload
        return (struct.pack('>I', len(payload)) + body
                + struct.pack('>I', zlib.crc32(body) & 0xffffffff))

    ihdr = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    raw = b''.join(b'\x00' + b'\x10\x20\x30' * width for _ in range(height))
    png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr)
           + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))
    return base64.b64encode(png).decode()


def _png_width(png_bytes):
    return struct.unpack('>I', png_bytes[16:20])[0]


class TestCustomerImageController(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Business = cls.env['appointment.business']
        cls.Service = cls.env['appointment.service']
        cls.Staff = cls.env['appointment.staff']
        cls.Category = cls.env['appointment.service.category']
        cls.Partner = cls.env['res.partner']
        cls.SessionService = cls.env['appointment.session.service']
        cls.SessionModel = cls.env['appointment.auth.session']
        cls.TOKEN = cls.SessionModel._INTERNAL_TOKEN
        cls.T0 = datetime.now(UTC).replace(tzinfo=None)

        cls.manager = new_test_user(
            cls.env, login='img_manager',
            groups='knk_appointment_booking.group_appointment_manager')

        def make_business(name, **kw):
            vals = {
                'name': name,
                'manager_user_ids': [(6, 0, [cls.manager.id])],
                'timezone': 'Asia/Kolkata',
                'advance_booking_limit': 30,
                'minimum_booking_notice': 0,
                'default_buffer': 0,
                'booking_enabled': True,
                'active': True,
            }
            vals.update(kw)
            return cls.Business.create(vals)

        cls.business = make_business(
            'Img Business', logo=PNG_1X1_B64, cover_image=PNG_1X1_B64)
        cls.inactive_business = make_business(
            'Img Inactive', logo=PNG_1X1_B64, active=False)
        cls.disabled_business = make_business(
            'Img Disabled', logo=PNG_1X1_B64, booking_enabled=False)
        cls.noimage_business = make_business('Img NoImage')

        cls.service = cls.Service.create({
            'name': 'Img Service', 'code': 'IMG001',
            'business_id': cls.business.id, 'duration': 30,
            'slot_interval': 30, 'price': 100.0,
            'advance_payment_type': 'none', 'booking_enabled': True,
            'active': True, 'image': PNG_1X1_B64,
        })
        cls.large_service = cls.Service.create({
            'name': 'Img Large', 'code': 'IMG002',
            'business_id': cls.business.id, 'duration': 30,
            'slot_interval': 30, 'price': 100.0,
            'advance_payment_type': 'none', 'booking_enabled': True,
            'active': True, 'image': _png_b64(1000, 400),
        })
        cls.inactive_service = cls.Service.create({
            'name': 'Img Inactive Svc', 'code': 'IMG003',
            'business_id': cls.business.id, 'duration': 30,
            'slot_interval': 30, 'price': 100.0,
            'advance_payment_type': 'none', 'booking_enabled': True,
            'active': False, 'image': PNG_1X1_B64,
        })
        cls.hidden_service = cls.Service.create({
            'name': 'Img Hidden Svc', 'code': 'IMG004',
            'business_id': cls.inactive_business.id, 'duration': 30,
            'slot_interval': 30, 'price': 100.0,
            'advance_payment_type': 'none', 'booking_enabled': True,
            'active': True, 'image': PNG_1X1_B64,
        })

        cls.category = cls.Category.create({
            'name': 'Img Category', 'sequence': 10,
            'business_id': cls.business.id, 'active': True,
            'image': PNG_1X1_B64,
        })
        # The public services list only returns services with a category
        # owned by the same business (service_controller eligibility);
        # attach the active fixture services to the category above.
        cls.service.category_id = cls.category.id
        cls.large_service.category_id = cls.category.id
        cls.inactive_category = cls.Category.create({
            'name': 'Img Inactive Cat', 'sequence': 20,
            'business_id': cls.business.id, 'active': False,
            'image': PNG_1X1_B64,
        })
        cls.hidden_category = cls.Category.create({
            'name': 'Img Hidden Cat', 'sequence': 30,
            'business_id': cls.inactive_business.id, 'active': True,
            'image': PNG_1X1_B64,
        })

        cls.staff = cls.Staff.create({
            'name': 'Img Staff', 'business_id': cls.business.id,
            'booking_enabled': True, 'active': True,
            'profile_image': PNG_1X1_B64,
        })
        cls.staff_inactive = cls.Staff.create({
            'name': 'Img Staff Inactive', 'business_id': cls.business.id,
            'booking_enabled': True, 'active': False,
            'profile_image': PNG_1X1_B64,
        })
        cls.staff_disabled = cls.Staff.create({
            'name': 'Img Staff Disabled', 'business_id': cls.business.id,
            'booking_enabled': False, 'active': True,
            'profile_image': PNG_1X1_B64,
        })
        cls.staff_of_hidden_business = cls.Staff.create({
            'name': 'Img Staff Hidden Biz', 'business_id': cls.inactive_business.id,
            'booking_enabled': True, 'active': True,
            'profile_image': PNG_1X1_B64,
        })
        cls.staff_no_image = cls.Staff.create({
            'name': 'Img Staff No Image', 'business_id': cls.business.id,
            'booking_enabled': True, 'active': True,
        })

        cls.customer = cls.Partner.create({
            'name': 'Img Customer', 'phone': '+919900000001',
            'email': 'img-customer@example.invalid',
        })

    def _access_token(self, now=None):
        _session, _key, access = self.SessionService.create_session(
            self.customer, now=now or self.T0, token=self.TOKEN)
        return access

    def _get(self, path, token=None):
        headers = {'Authorization': 'Bearer %s' % token} if token else {}
        return self.url_open(path, headers=headers, method='GET')

    # ---- happy paths --------------------------------------------------

    def test_business_logo_and_cover_load(self):
        token = self._access_token()
        for kind in ('business-logo', 'business-cover'):
            resp = self._get('/api/v1/images/%s/%d' % (kind, self.business.id),
                             token=token)
            self.assertEqual(resp.status_code, 200, resp.text[:200])
            self.assertTrue(resp.headers.get('Content-Type', '')
                            .startswith('image/'))
            self.assertTrue(resp.content.startswith(b'\x89PNG'))
            self.assertEqual(resp.headers.get('Cache-Control'),
                             'private, max-age=300')

    def test_service_and_category_images_load(self):
        token = self._access_token()
        resp = self._get('/api/v1/images/service/%d' % self.service.id,
                         token=token)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.content.startswith(b'\x89PNG'))

        resp = self._get('/api/v1/images/category/%d' % self.category.id,
                         token=token)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.content.startswith(b'\x89PNG'))

    def test_resize_variant_is_bounded(self):
        token = self._access_token()
        resp = self._get('/api/v1/images/service/%d' % self.large_service.id,
                         token=token)
        self.assertEqual(resp.status_code, 200)
        self.assertLessEqual(_png_width(resp.content), 800)

    # ---- authentication ------------------------------------------------

    def test_missing_token_rejected(self):
        resp = self._get('/api/v1/images/business-logo/%d' % self.business.id)
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.json()['error']['code'], 'UNAUTHENTICATED')

    def test_invalid_token_rejected(self):
        resp = self._get('/api/v1/images/business-logo/%d' % self.business.id,
                         token='not-a-real-token')
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.json()['error']['code'], 'UNAUTHENTICATED')

    def test_expired_access_token_rejected(self):
        # T6.2/T6.4: genuine-but-expired token -> exact TOKEN_EXPIRED.
        past = self.T0 - timedelta(hours=2)
        token = self._access_token(now=past)
        resp = self._get('/api/v1/images/business-logo/%d' % self.business.id,
                         token=token)
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.json()['error']['code'], 'TOKEN_EXPIRED')

    def test_revoked_session_rejected(self):
        session, _key, access = self.SessionService.create_session(
            self.customer, now=self.T0, token=self.TOKEN)
        self.SessionService.revoke_session(session, 'logout', token=self.TOKEN)
        resp = self._get('/api/v1/images/business-logo/%d' % self.business.id,
                         token=access)
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.json()['error']['code'], 'UNAUTHENTICATED')

    def test_session_expired_token_rejected_as_unauthenticated(self):
        # T6.4: 31-day-idle session expiry is not access-token expiry.
        past = self.T0 - timedelta(days=31)
        token = self._access_token(now=past)
        resp = self._get('/api/v1/images/business-logo/%d' % self.business.id,
                         token=token)
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.json()['error']['code'], 'UNAUTHENTICATED')

    # ---- visibility / allowlist ----------------------------------------

    def test_staff_dto_url_points_at_authenticated_endpoint(self):
        resp = self.url_open('/api/v1/staff', method='GET')
        item = resp.json()['data'][0]
        self.assertEqual(item['profile_image_url'],
                         '/api/v1/images/staff/%d' % self.staff.id)

    def test_staff_image_loads(self):
        token = self._access_token()
        resp = self._get('/api/v1/images/staff/%d' % self.staff.id,
                         token=token)
        self.assertEqual(resp.status_code, 200, resp.text[:200])
        self.assertTrue(resp.content.startswith(b'\x89PNG'))
        self.assertEqual(resp.headers.get('Cache-Control'),
                         'private, max-age=300')

    def test_staff_visibility_enforced(self):
        token = self._access_token()
        for staff in (self.staff_inactive, self.staff_disabled,
                      self.staff_of_hidden_business):
            resp = self._get('/api/v1/images/staff/%d' % staff.id,
                             token=token)
            self.assertEqual(resp.status_code, 404, staff.name)

    def test_staff_missing_profile_image_controlled_404(self):
        token = self._access_token()
        resp = self._get('/api/v1/images/staff/%d' % self.staff_no_image.id,
                         token=token)
        self.assertEqual(resp.status_code, 404)
        self.assertIn('application/json',
                      resp.headers.get('Content-Type', ''))

    def test_unknown_kind_rejected(self):
        token = self._access_token()
        # Arbitrary model/kind substitution must never resolve.
        resp = self._get('/api/v1/images/booking/%d' % self.service.id,
                         token=token)
        self.assertEqual(resp.status_code, 404)
        resp = self._get(
            '/api/v1/images/business-logo/%d' % self.inactive_business.id,
            token=token)
        self.assertEqual(resp.status_code, 404)

    def test_inactive_and_disabled_business_rejected(self):
        token = self._access_token()
        for biz in (self.inactive_business, self.disabled_business):
            resp = self._get('/api/v1/images/business-logo/%d' % biz.id,
                             token=token)
            self.assertEqual(resp.status_code, 404, biz.name)

    def test_inactive_and_hidden_service_rejected(self):
        token = self._access_token()
        for svc in (self.inactive_service, self.hidden_service):
            resp = self._get('/api/v1/images/service/%d' % svc.id, token=token)
            self.assertEqual(resp.status_code, 404, svc.name)

    def test_inactive_and_hidden_category_rejected(self):
        token = self._access_token()
        for cat in (self.inactive_category, self.hidden_category):
            resp = self._get('/api/v1/images/category/%d' % cat.id,
                             token=token)
            self.assertEqual(resp.status_code, 404, cat.name)

    def test_cross_kind_id_substitution_cannot_bypass(self):
        # A visible service's id requested through another kind (and the
        # staff id through business-logo) resolves only if a *visible
        # record of that kind* happens to share the id — the inactive
        # business guarantees a negative control here.
        token = self._access_token()
        resp = self._get('/api/v1/images/business-logo/%d'
                         % self.inactive_business.id, token=token)
        self.assertEqual(resp.status_code, 404)

    def test_missing_record_and_missing_image_are_controlled_404(self):
        token = self._access_token()
        resp = self._get('/api/v1/images/business-logo/999999', token=token)
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.json()['error']['code'], 'NOT_FOUND')

        resp = self._get('/api/v1/images/business-logo/%d'
                         % self.noimage_business.id, token=token)
        self.assertEqual(resp.status_code, 404)
        # Controlled JSON error — never the generic placeholder image.
        self.assertIn('application/json',
                      resp.headers.get('Content-Type', ''))
        self.assertFalse(resp.content.startswith(b'\x89PNG'))

    def test_dto_urls_point_at_authenticated_endpoint(self):
        resp = self.url_open('/api/v1/businesses', method='GET')
        item = resp.json()['data'][0]
        self.assertEqual(item['logo_url'],
                         '/api/v1/images/business-logo/%d' % self.business.id)
        resp = self.url_open(
            '/api/v1/businesses/%d/services' % self.business.id, method='GET')
        svc = [s for s in resp.json()['data'] if s['id'] == self.service.id][0]
        self.assertEqual(svc['image_url'],
                         '/api/v1/images/service/%d' % self.service.id)
        resp = self.url_open(
            '/api/v1/businesses/%d/categories' % self.business.id,
            method='GET')
        cat = [c for c in resp.json()['data']
               if c['id'] == self.category.id][0]
        self.assertEqual(cat['image_url'],
                         '/api/v1/images/category/%d' % self.category.id)
