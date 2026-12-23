# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Controller tests for WP2-E-4 device endpoints.

Uses ``HttpCase`` to exercise the real HTTP routes and verify the approved
``{data, meta}`` / ``{error: {code, message, details, request_id}}``
envelopes, request-ID propagation, bearer-token authentication, ownership
isolation, and device token security behaviour.
"""

from datetime import datetime
import os

from odoo.tests.common import HttpCase

from ..services.appointment_session_service import (
    SESSION_IDLE_TIMEOUT_SECONDS, SESSION_ABSOLUTE_TIMEOUT_SECONDS)

T0 = datetime(2026, 12, 15, 10, 0, 0)
MOBILE = '+919876543210'
DEVICE_TOKEN = 'aaaa' * 32  # 128-char fake push token
DEVICE_TOKEN_2 = 'bbbb' * 32
TEST_ENCRYPTION_SECRET = 's' * 32  # exactly 32 bytes (AES-256-GCM)


class TestDeviceController(HttpCase):
    """Device registration and management controller tests (WP2-E-4 Group A)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Configure the device token encryption key for tests.
        os.environ['KNK_ABOOK_DEVICE_TOKEN_SECRET'] = TEST_ENCRYPTION_SECRET
        cls.SessionService = cls.env['appointment.session.service']
        cls.DeviceService = cls.env['appointment.device.service']
        cls.SessionModel = cls.env['appointment.auth.session']
        cls.DeviceModel = cls.env['appointment.device']
        cls.Partner = cls.env['res.partner']
        cls.TOKEN = cls.SessionModel._INTERNAL_TOKEN
        cls.customer = cls.Partner.create({
            'name': 'Device Test Customer',
            'phone': MOBILE,
        })
        cls.customer_b = cls.Partner.create({
            'name': 'Device Test Customer B',
            'phone': '+919876543211',
        })
        cls.T0 = datetime(2026, 12, 15, 10, 0, 0)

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
        return self.url_open(path, json=body, headers=h, method='POST')

    def _put(self, path, body=None, headers=None):
        h = {'Content-Type': 'application/json'}
        if headers:
            h.update(headers)
        return self.url_open(path, json=body, headers=h, method='PUT')

    def _delete(self, path, headers=None):
        h = {'Content-Type': 'application/json'}
        if headers:
            h.update(headers)
        return self.url_open(path, headers=h, method='DELETE')

    def _make_device_payload(self, **overrides):
        payload = {
            'platform': 'ios',
            'device_token': DEVICE_TOKEN,
        }
        payload.update(overrides)
        return payload

    # ------------------------------------------------------------------
    # D1 — POST /api/v1/devices (register device)
    # ------------------------------------------------------------------

    def test_register_device_success(self):
        _session, access_token = self._create_access_token()
        resp = self._post('/api/v1/devices', self._make_device_payload(),
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        body = resp.json()
        self.assertIn('data', body)
        self.assertIn('meta', body)
        self.assertEqual(resp.headers.get('X-Request-ID'),
                         body['meta']['request_id'])
        data = body['data']
        self.assertEqual(data['device_id'], self.DeviceModel.search([
            ('customer_id', '=', self.customer.id),
        ], limit=1).id)
        self.assertEqual(data['platform'], 'ios')
        self.assertTrue(data['registered'])
        # No token, hash or ciphertext in response.
        self.assertNotIn('device_token', str(body))
        self.assertNotIn('device_token_hash', str(body))
        self.assertNotIn('encrypted_device_token', str(body))

    def test_register_device_android_accepted(self):
        """Android is the first-release platform and must be accepted."""
        _session, access_token = self._create_access_token()
        resp = self._post('/api/v1/devices',
                          self._make_device_payload(platform='android'),
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        body = resp.json()
        self.assertEqual(body['data']['platform'], 'android')
        self.assertTrue(body['data']['registered'])
        self.assertNotIn('device_token', str(body))

    def test_register_device_unsupported_and_missing_platform_rejected(self):
        _session, access_token = self._create_access_token()
        for payload in (self._make_device_payload(platform='windows'),
                        self._make_device_payload(platform=''),
                        {'device_token': DEVICE_TOKEN}):
            with self.subTest(payload=payload):
                resp = self._post('/api/v1/devices', payload,
                                  headers=self._bearer(access_token))
                self.assertEqual(resp.status_code, 422)
                self.assertEqual(resp.json()['error']['code'],
                                 'DEVICE_PLATFORM_UNSUPPORTED')

    def test_register_device_missing_token(self):
        _session, access_token = self._create_access_token()
        resp = self._post('/api/v1/devices',
                          self._make_device_payload(device_token=''),
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'DEVICE_TOKEN_INVALID')

    def test_register_device_missing_auth(self):
        resp = self._post('/api/v1/devices', self._make_device_payload())
        self.assertEqual(resp.status_code, 401)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'INVALID_ACCESS_TOKEN')

    def test_register_device_duplicate_same_customer_reuses(self):
        _session, access_token = self._create_access_token()
        resp1 = self._post('/api/v1/devices', self._make_device_payload(),
                           headers=self._bearer(access_token))
        self.assertEqual(resp1.status_code, 201)
        device_id = resp1.json()['data']['device_id']

        resp2 = self._post('/api/v1/devices', self._make_device_payload(),
                           headers=self._bearer(access_token))
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.json()['data']['device_id'], device_id)
        self.assertFalse(resp2.json()['data']['registered'])

        # No duplicate device rows.
        from ..models.appointment_device import hash_device_token
        token_hash = hash_device_token(DEVICE_TOKEN)
        count = self.DeviceModel.search_count([
            ('device_token_hash', '=', token_hash),
        ])
        self.assertEqual(count, 1)

    def test_register_device_token_owned_by_another_customer(self):
        # Customer A registers the token.
        _session_a, access_token_a = self._create_access_token()
        resp_a = self._post('/api/v1/devices', self._make_device_payload(),
                            headers=self._bearer(access_token_a))
        self.assertEqual(resp_a.status_code, 201)

        # Customer B tries to register the same token.
        _session_b, access_token_b = self._create_access_token(
            customer=self.customer_b)
        resp_b = self._post('/api/v1/devices', self._make_device_payload(),
                            headers=self._bearer(access_token_b))
        self.assertEqual(resp_b.status_code, 409)

    def test_register_device_no_encryption_key_fails_closed(self):
        # Remove the encryption key.
        os.environ.pop('KNK_ABOOK_DEVICE_TOKEN_SECRET', None)
        try:
            _session, access_token = self._create_access_token()
            resp = self._post('/api/v1/devices', self._make_device_payload(),
                              headers=self._bearer(access_token))
            self.assertEqual(resp.status_code, 500)
        finally:
            # Restore the key for other tests.
            os.environ['KNK_ABOOK_DEVICE_TOKEN_SECRET'] = TEST_ENCRYPTION_SECRET

    def test_device_dto_no_secret_fields(self):
        _session, access_token = self._create_access_token()
        resp = self._post('/api/v1/devices', self._make_device_payload(),
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 201)
        text = resp.text
        self.assertNotIn('device_token', text)
        self.assertNotIn('device_token_hash', text)
        self.assertNotIn('encrypted_device_token', text)

    # ------------------------------------------------------------------
    # D2 — PUT/PATCH /api/v1/devices/{id}
    # ------------------------------------------------------------------

    def test_update_device_metadata(self):
        _session, access_token = self._create_access_token()
        create_resp = self._post('/api/v1/devices', self._make_device_payload(),
                                 headers=self._bearer(access_token))
        self.assertEqual(create_resp.status_code, 201)
        device_id = create_resp.json()['data']['device_id']

        resp = self._put(f'/api/v1/devices/{device_id}',
                         {'device_name': 'My iPhone'},
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertEqual(data['device_name'], 'My iPhone')
        self.assertEqual(data['id'], device_id)

    def test_update_device_invalid_platform(self):
        _session, access_token = self._create_access_token()
        create_resp = self._post('/api/v1/devices', self._make_device_payload(),
                                 headers=self._bearer(access_token))
        self.assertEqual(create_resp.status_code, 201)
        device_id = create_resp.json()['data']['device_id']

        # android is a valid platform value (first-release): update succeeds.
        resp = self._put(f'/api/v1/devices/{device_id}',
                         {'platform': 'android'},
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['data']['platform'], 'android')

        # Back to iOS also succeeds (both values are supported platforms).
        resp = self._put(f'/api/v1/devices/{device_id}',
                         {'platform': 'ios'},
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['data']['platform'], 'ios')

        resp = self._put(f'/api/v1/devices/{device_id}',
                         {'platform': 'windows'},
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'],
                         'DEVICE_PLATFORM_UNSUPPORTED')

    def test_device_internal_write_requires_device_token(self):
        """Generic/internal writes without the device sentinel stay blocked."""
        from odoo.exceptions import AccessError
        _session, access_token = self._create_access_token()
        create_resp = self._post('/api/v1/devices', self._make_device_payload(),
                                 headers=self._bearer(access_token))
        self.assertEqual(create_resp.status_code, 201)
        device = self.DeviceModel.browse(create_resp.json()['data']['device_id'])
        with self.assertRaises(AccessError):
            device.write({'platform': 'android'})
        with self.assertRaises(AccessError):
            device._write_internal({'platform': 'android'})
        with self.assertRaises(AccessError):
            # Another model's sentinel is not the device model's token.
            device._write_internal(
                {'platform': 'android'}, token=_session._INTERNAL_TOKEN)

    def test_update_device_cross_customer_404(self):
        _session_a, access_token_a = self._create_access_token()
        _session_b, access_token_b = self._create_access_token(
            customer=self.customer_b)

        create_resp = self._post('/api/v1/devices', self._make_device_payload(),
                                 headers=self._bearer(access_token_a))
        self.assertEqual(create_resp.status_code, 201)
        device_id = create_resp.json()['data']['device_id']

        resp = self._put(f'/api/v1/devices/{device_id}',
                         {'device_name': 'Hacked'},
                         headers=self._bearer(access_token_b))
        self.assertEqual(resp.status_code, 404)

    def test_update_device_missing_auth(self):
        resp = self._put('/api/v1/devices/1', {'device_name': 'x'})
        self.assertEqual(resp.status_code, 401)

    # ------------------------------------------------------------------
    # D3 — DELETE /api/v1/devices/{id}
    # ------------------------------------------------------------------

    def test_deregister_device_soft_deactivates(self):
        _session, access_token = self._create_access_token()
        create_resp = self._post('/api/v1/devices', self._make_device_payload(),
                                 headers=self._bearer(access_token))
        self.assertEqual(create_resp.status_code, 201)
        device_id = create_resp.json()['data']['device_id']

        resp = self._delete(f'/api/v1/devices/{device_id}',
                            headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)

        device = self.DeviceModel.browse(device_id)
        device.invalidate_recordset()
        self.assertFalse(device.active)
        self.assertIsNotNone(device.revoked_at)
        self.assertEqual(device.revoke_reason, 'logout')

    def test_deregister_device_cross_customer_404(self):
        _session_a, access_token_a = self._create_access_token()
        _session_b, access_token_b = self._create_access_token(
            customer=self.customer_b)

        create_resp = self._post('/api/v1/devices', self._make_device_payload(),
                                 headers=self._bearer(access_token_a))
        self.assertEqual(create_resp.status_code, 201)
        device_id = create_resp.json()['data']['device_id']

        resp = self._delete(f'/api/v1/devices/{device_id}',
                            headers=self._bearer(access_token_b))
        self.assertEqual(resp.status_code, 404)

    def test_logout_does_not_delete_device(self):
        # Device registration is independent of session identity.
        _session, access_token = self._create_access_token()
        self._post('/api/v1/devices', self._make_device_payload(),
                   headers=self._bearer(access_token))

        # Logout (revoke session) should not affect the device.
        resp = self._post('/api/v1/auth/logout', None,
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)

        device_count = self.DeviceModel.search_count([
            ('customer_id', '=', self.customer.id),
        ])
        self.assertEqual(device_count, 1)

    def test_logout_all_does_not_delete_device(self):
        _session, access_token = self._create_access_token()
        self._post('/api/v1/devices', self._make_device_payload(),
                   headers=self._bearer(access_token))

        resp = self._post('/api/v1/auth/logout-all', None,
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)

        device_count = self.DeviceModel.search_count([
            ('customer_id', '=', self.customer.id),
        ])
        self.assertEqual(device_count, 1)
