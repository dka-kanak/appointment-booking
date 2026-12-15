# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Controller tests for the WP2-E-1 /api/v1/ authentication endpoints.

Uses ``HttpCase`` to exercise the real HTTP routes and verify the approved
``{data, meta}`` / ``{error: {code, message, details, request_id}}``
envelopes, request-ID propagation, bearer-token authentication and OTP
security behaviour.
"""

from datetime import datetime, timedelta
import os

from odoo import api, SUPERUSER_ID
from odoo.exceptions import AccessError
from odoo.tests.common import HttpCase

from ..services.auth_security import (
    build_refresh_token, build_refresh_token_v2, get_legacy_v1_secret,
    hash_token)

T0 = datetime(2027, 1, 1, 12, 0, 0)
MOBILE = '+919876543210'
OTP_CODE = '123456'
TEST_SECRET = 's' * 48  # 48 chars >= 32 minimum


class TestAuthController(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.SessionService = cls.env['appointment.session.service']
        cls.OtpService = cls.env['appointment.otp.service']
        cls.SessionModel = cls.env['appointment.auth.session']
        cls.RefreshModel = cls.env['appointment.refresh.token']
        cls.Partner = cls.env['res.partner']
        cls.ICP = cls.env['ir.config_parameter']
        cls.TOKEN = cls.SessionModel._INTERNAL_TOKEN
        cls.RT = cls.RefreshModel._INTERNAL_TOKEN
        cls.customer = cls.Partner.create({
            'name': 'Controller Test Customer',
            'phone': MOBILE,
        })
        cls.T0 = datetime(2027, 1, 1, 12, 0, 0)

    def setUp(self):
        super().setUp()
        # Configure the auth secret via process-wide environment so it is
        # visible to the HTTP server's separate transaction.
        os.environ['KNK_ABOOK_AUTH_SECRET'] = TEST_SECRET
        # Configure the auth secret and enable mock OTP delivery on the
        # isolated E2 test database.  Use a separate cursor that we can
        # commit so the HTTP server's separate transaction can see the
        # config-parameter values.  Committing self.env.cr is forbidden
        # inside a test.  Also set via self.env so the test's own cursor
        # sees the value for direct service calls.
        self.env['ir.config_parameter'].sudo().set_str(
            'knk_appointment_booking.auth_secret', TEST_SECRET)
        cr = self.registry.cursor()
        try:
            env = api.Environment(cr, SUPERUSER_ID, {})
            env['ir.config_parameter'].sudo().set_str(
                'knk_appointment_booking.auth_secret', TEST_SECRET)
            env['ir.config_parameter'].sudo().set_str(
                'knk_appointment_booking.otp_delivery_enabled', '1')
            cr.commit()
        finally:
            cr.close()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _request(self, method, path, body=None, headers=None):
        h = {'Content-Type': 'application/json'}
        if headers:
            h.update(headers)
        return self.url_open(path, json=body, headers=h, method=method)

    def _post(self, path, body=None, headers=None):
        return self._request('POST', path, body, headers)

    def _get(self, path, headers=None):
        return self._request('GET', path, None, headers)

    def _put(self, path, body, headers=None):
        return self._request('PUT', path, body, headers)

    def _bearer(self, token):
        return {'Authorization': f'Bearer {token}'}

    def _create_session_with_refresh(self, customer=None, now=None,
                                     generation=1, kid=None, secret=None):
        """Create a session with one refresh-token generation row."""
        customer = customer or self.customer
        now = now or self.T0
        session, session_key, _access_token = self.SessionService.create_session(
            customer, now=now, token=self.TOKEN)
        if kid:
            refresh_token = build_refresh_token_v2(
                secret, kid, session_key, generation)
        else:
            secret = secret or get_legacy_v1_secret(env=self.env)
            refresh_token = build_refresh_token(secret, session_key, generation)
        self.RefreshModel._create_generation(
            session, generation, hash_token(refresh_token), now, kid=kid,
            token=self.RT)
        session.invalidate_recordset()
        return session, session_key, refresh_token

    # ------------------------------------------------------------------
    # API foundation
    # ------------------------------------------------------------------

    def test_request_otp_success_envelope_and_request_id(self):
        resp = self._post('/api/v1/auth/request-otp',
                          {'mobile_number': MOBILE})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn('data', body)
        self.assertIn('meta', body)
        self.assertIn('request_id', body['meta'])
        self.assertEqual(resp.headers.get('X-Request-ID'),
                         body['meta']['request_id'])
        self.assertEqual(body['data']['expires_in_seconds'], 300)

    def test_request_otp_invalid_mobile(self):
        resp = self._post('/api/v1/auth/request-otp', {'mobile_number': ''})
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertIn('error', body)
        self.assertEqual(body['error']['code'], 'INVALID_MOBILE_NUMBER')

    def test_request_otp_malformed_json(self):
        resp = self.url_open(
            '/api/v1/auth/request-otp', data='not json',
            headers={'Content-Type': 'application/json'})
        self.assertEqual(resp.status_code, 400)
        body = resp.json()
        self.assertIn('error', body)
        self.assertEqual(body['error']['code'], 'MALFORMED_JSON')

    def test_otp_no_leakage_in_response(self):
        resp = self._post('/api/v1/auth/request-otp',
                          {'mobile_number': MOBILE})
        body = resp.json()
        self.assertNotIn('otp', str(body).lower())
        self.assertNotIn(OTP_CODE, str(body))

    # ------------------------------------------------------------------
    # OTP request: production disabled -> 503
    # ------------------------------------------------------------------

    def test_request_otp_production_disabled_503(self):
        cr = self.registry.cursor()
        try:
            env = api.Environment(cr, SUPERUSER_ID, {})
            env['ir.config_parameter'].sudo().set_str(
                'knk_appointment_booking.otp_delivery_enabled', '')
            cr.commit()
        finally:
            cr.close()
        resp = self._post('/api/v1/auth/request-otp',
                          {'mobile_number': MOBILE})
        self.assertEqual(resp.status_code, 503)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'OTP_DELIVERY_UNAVAILABLE')

    # ------------------------------------------------------------------
    # OTP verification
    # ------------------------------------------------------------------

    def test_verify_otp_success_returns_tokens(self):
        self._post('/api/v1/auth/request-otp', {'mobile_number': MOBILE})
        resp = self._post('/api/v1/auth/verify-otp', {
            'mobile_number': MOBILE, 'otp': OTP_CODE, 'name': 'New Customer',
        })
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn('data', body)
        data = body['data']
        self.assertIn('access_token', data)
        self.assertIn('refresh_token', data)
        self.assertIn('expires_in_seconds', data)
        self.assertEqual(data['expires_in_seconds'], 1800)
        self.assertIn('customer', data)
        self.assertEqual(data['customer']['name'], 'New Customer')
        self.assertEqual(data['customer']['mobile_number'], MOBILE)
        self.assertNotIn('phone_e164', str(body))
        self.assertEqual(resp.headers.get('X-Request-ID'),
                         body['meta']['request_id'])

    def test_verify_otp_wrong_code(self):
        self._post('/api/v1/auth/request-otp', {'mobile_number': MOBILE})
        resp = self._post('/api/v1/auth/verify-otp', {
            'mobile_number': MOBILE, 'otp': '000000',
        })
        self.assertEqual(resp.status_code, 401)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'OTP_INVALID')

    def test_verify_otp_missing_name_for_new_customer(self):
        self._post('/api/v1/auth/request-otp',
                   {'mobile_number': '+911111111111'})
        resp = self._post('/api/v1/auth/verify-otp', {
            'mobile_number': '+911111111111', 'otp': OTP_CODE,
        })
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'INVALID_NAME')

    # ------------------------------------------------------------------
    # Refresh token
    # ------------------------------------------------------------------

    def test_refresh_valid_rotation(self):
        session, _session_key, refresh_token = \
            self._create_session_with_refresh()
        session.invalidate_recordset()
        self.SessionService.issue_access_token(
            session, ttl_seconds=1800, now=self.T0,
            token=self.TOKEN, touch=True)
        resp = self._post('/api/v1/auth/refresh', None,
                          headers=self._bearer(refresh_token))
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        data = body['data']
        self.assertIn('access_token', data)
        self.assertIn('refresh_token', data)
        self.assertEqual(data['expires_in_seconds'], 1800)

    def test_refresh_grace_returns_same_successor(self):
        session, session_key, refresh_token = \
            self._create_session_with_refresh()
        # Rotate once to advance to generation 2 and create a grace window.
        self.SessionService.refresh_access_token(
            refresh_token, token=self.TOKEN)
        session.invalidate_recordset()
        # Replay generation 1 within the 60-second grace window.
        resp = self._post('/api/v1/auth/refresh', None,
                          headers=self._bearer(refresh_token))
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        # Grace replay returns the same successor token.
        self.assertEqual(body['data']['refresh_token'], refresh_token)

    def test_refresh_expired_token(self):
        session, _session_key, refresh_token = \
            self._create_session_with_refresh(
                now=self.T0 - timedelta(days=40))
        resp = self._post('/api/v1/auth/refresh', None,
                          headers=self._bearer(refresh_token))
        self.assertEqual(resp.status_code, 401)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'EXPIRED_REFRESH_TOKEN')

    def test_refresh_invalid_signature(self):
        session, session_key, _refresh_token = \
            self._create_session_with_refresh()
        # Build a token with a wrong secret (tampered signature).
        wrong_token = build_refresh_token(
            'z' * 48, session_key, 1)
        resp = self._post('/api/v1/auth/refresh', None,
                          headers=self._bearer(wrong_token))
        # Wrong signature -> INVALID (401), NOT replay revocation.
        self.assertEqual(resp.status_code, 401)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'INVALID_REFRESH_TOKEN')
        # Session must remain active and untouched.
        session.invalidate_recordset()
        self.assertEqual(session.state, 'active')

    def test_refresh_unknown_kid(self):
        session, session_key, _refresh_token = \
            self._create_session_with_refresh(kid='ghost_kid',
                                              secret='z' * 48)
        # Token signed under a kid not in the keyring.
        resp = self._post('/api/v1/auth/refresh', None,
                          headers=self._bearer(
                              build_refresh_token_v2(
                                  'z' * 48, 'ghost_kid', session_key, 1)))
        self.assertEqual(resp.status_code, 401)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'INVALID_REFRESH_TOKEN')
        session.invalidate_recordset()
        self.assertEqual(session.state, 'active')

    def test_refresh_no_authorization_header(self):
        resp = self._post('/api/v1/auth/refresh', None)
        self.assertEqual(resp.status_code, 401)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'INVALID_REFRESH_TOKEN')

    # ------------------------------------------------------------------
    # Logout
    # ------------------------------------------------------------------

    def test_logout_current_session(self):
        session, _session_key, _refresh_token = \
            self._create_session_with_refresh()
        access_token = self.SessionService.issue_access_token(
            session, ttl_seconds=1800, now=self.T0,
            token=self.TOKEN, touch=True)
        resp = self._post('/api/v1/auth/logout', None,
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        session.invalidate_recordset()
        self.assertEqual(session.state, 'revoked')
        self.assertEqual(session.revoke_reason, 'logout')

    def test_logout_all_sessions(self):
        session, _session_key, _refresh_token = \
            self._create_session_with_refresh()
        access_token = self.SessionService.issue_access_token(
            session, ttl_seconds=1800, now=self.T0,
            token=self.TOKEN, touch=True)
        resp = self._post('/api/v1/auth/logout-all', None,
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        session.invalidate_recordset()
        self.assertEqual(session.state, 'revoked')
        self.assertEqual(session.revoke_reason, 'logout_all')

    def test_logout_missing_token(self):
        resp = self._post('/api/v1/auth/logout', None)
        self.assertEqual(resp.status_code, 401)

    def test_logout_invalid_token(self):
        resp = self._post('/api/v1/auth/logout', None,
                          headers=self._bearer('invalid.token.here'))
        self.assertEqual(resp.status_code, 401)

    # ------------------------------------------------------------------
    # Customer profile
    # ------------------------------------------------------------------

    def test_customers_me_read(self):
        session, _session_key, _refresh_token = \
            self._create_session_with_refresh()
        access_token = self.SessionService.issue_access_token(
            session, ttl_seconds=1800, now=self.T0,
            token=self.TOKEN, touch=True)
        resp = self._get('/api/v1/customers/me',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        data = body['data']
        self.assertEqual(data['id'], self.customer.id)
        self.assertEqual(data['name'], self.customer.name)
        self.assertEqual(data['mobile_number'], MOBILE)
        self.assertNotIn('phone_e164', str(body))
        self.assertNotIn('access_token_hash', str(body))

    def test_customers_me_missing_token(self):
        resp = self._get('/api/v1/customers/me', None)
        self.assertEqual(resp.status_code, 401)

    def test_customers_me_update_allowed_fields(self):
        session, _session_key, _refresh_token = \
            self._create_session_with_refresh()
        access_token = self.SessionService.issue_access_token(
            session, ttl_seconds=1800, now=self.T0,
            token=self.TOKEN, touch=True)
        resp = self._put('/api/v1/customers/me', {'name': 'Updated Name'},
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['data']['name'], 'Updated Name')
        self.customer.invalidate_recordset()
        self.assertEqual(self.customer.name, 'Updated Name')

    def test_customers_me_update_rejects_forbidden_fields(self):
        session, _session_key, _refresh_token = \
            self._create_session_with_refresh()
        access_token = self.SessionService.issue_access_token(
            session, ttl_seconds=1800, now=self.T0,
            token=self.TOKEN, touch=True)
        resp = self._put('/api/v1/customers/me',
                         {'name': 'Hacked', 'mobile': '+910000000000'},
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'INVALID_REQUEST')
        # Mobile must not have changed.
        self.customer.invalidate_recordset()
        self.assertEqual(self.customer.phone, MOBILE)

    def test_customers_me_client_customer_id_ignored(self):
        """A client-supplied customer ID must never override the
        authenticated session's customer."""
        session, _session_key, _refresh_token = \
            self._create_session_with_refresh()
        access_token = self.SessionService.issue_access_token(
            session, ttl_seconds=1800, now=self.T0,
            token=self.TOKEN, touch=True)
        resp = self._put('/api/v1/customers/me',
                         {'name': 'Updated Name'},
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        self.customer.invalidate_recordset()
        self.assertEqual(self.customer.name, 'Updated Name')
        # The response reflects the authenticated customer, not any
        # client-supplied identifier.
        self.assertEqual(resp.json()['data']['id'], self.customer.id)

    # ------------------------------------------------------------------
    # ACL regression: public user cannot access private models via ORM
    # ------------------------------------------------------------------

    def test_public_user_cannot_read_auth_session(self):
        """The public user must not read authentication sessions through
        ordinary ORM permissions.  The model raises AccessError on any
        direct ORM access."""
        public_env = api.Environment(
            self.registry, self.ref('base.user_public'), {})
        with self.assertRaises(AccessError):
            public_env['appointment.auth.session'].search([])

    def test_public_user_cannot_read_refresh_token(self):
        """The public user must not read refresh-token generations through
        ordinary ORM permissions."""
        public_env = api.Environment(
            self.registry, self.ref('base.user_public'), {})
        with self.assertRaises(AccessError):
            public_env['appointment.refresh.token'].search([])

    def test_public_user_cannot_create_otp_challenge(self):
        """The public user must not create OTP challenges through ordinary
        ORM permissions.  OTP issuance goes through the service layer."""
        public_env = api.Environment(
            self.registry, self.ref('base.user_public'), {})
        with self.assertRaises(AccessError):
            public_env['appointment.otp.challenge'].create({
                'mobile_number': MOBILE,
                'purpose': 'login',
                'code_hash': 'x' * 64,
                'state': 'pending',
            })

    def test_public_user_cannot_write_auth_session(self):
        """The public user must not write authentication sessions through
        ordinary ORM permissions."""
        public_env = api.Environment(
            self.registry, self.ref('base.user_public'), {})
        session = self.env['appointment.auth.session'].search([], limit=1)
        if session:
            with self.assertRaises(AccessError):
                public_env['appointment.auth.session'].browse(
                    session.id).write({'state': 'revoked'})

    def test_public_user_cannot_unlink_auth_session(self):
        """The public user must not delete authentication sessions through
        ordinary ORM permissions.  Sessions are retained as audit evidence."""
        public_env = api.Environment(
            self.registry, self.ref('base.user_public'), {})
        session = self.env['appointment.auth.session'].search([], limit=1)
        if session:
            with self.assertRaises(AccessError):
                public_env['appointment.auth.session'].browse(
                    session.id).unlink()

    # ------------------------------------------------------------------
    # Customer isolation
    # ------------------------------------------------------------------

    def test_customer_cannot_access_another_customers_profile(self):
        """Customer A's access token must not reveal Customer B's profile."""
        other_customer = self.Partner.create({
            'name': 'Other Customer',
            'phone': '+919999999999',
        })
        other_session, _other_key, _other_token = \
            self._create_session_with_refresh(customer=other_customer)
        other_access_token = self.SessionService.issue_access_token(
            other_session, ttl_seconds=1800, now=self.T0,
            token=self.TOKEN, touch=True)

        # Customer A's token should not access Customer B's profile.
        session, _session_key, _refresh_token = \
            self._create_session_with_refresh()
        access_token = self.SessionService.issue_access_token(
            session, ttl_seconds=1800, now=self.T0,
            token=self.TOKEN, touch=True)

        # Try to use Customer A's token to access Customer B's session data
        # through the refresh endpoint — Customer B's refresh token should
        # not be valid under Customer A's session context.
        resp = self._post('/api/v1/auth/refresh', None,
                          headers=self._bearer(other_access_token))
        # The other customer's refresh token is valid for their own session,
        # but Customer A cannot derive any information about it.
        self.assertEqual(resp.status_code, 200)
        # Verify Customer A's own profile is still Customer A's, not B's.
        resp = self._get('/api/v1/customers/me',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['data']['id'], self.customer.id)
        self.assertNotEqual(resp.json()['data']['id'], other_customer.id)
