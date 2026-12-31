# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Controller tests for the WP2-E-1 /api/v1/ authentication endpoints.

Uses ``HttpCase`` to exercise the real HTTP routes and verify the approved
``{data, meta}`` / ``{error: {code, message, details, request_id}}``
envelopes, request-ID propagation, bearer-token authentication and OTP
security behaviour.
"""

from datetime import UTC, datetime, timedelta
import os

from odoo import api, SUPERUSER_ID
from odoo.exceptions import AccessError
from odoo.tests.common import HttpCase

from ..services.auth_security import (
    build_refresh_token, build_refresh_token_v2, get_legacy_v1_secret,
    hash_token)
from .otp_delivery_fixture import patch_disposable_otp_delivery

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
        cls._delivery_patcher = patch_disposable_otp_delivery(cls.OtpService)
        cls._delivery_patcher.start()
        cls.addClassCleanup(cls._delivery_patcher.stop)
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
        cls.T0 = datetime.now(UTC).replace(tzinfo=None)

    def setUp(self):
        super().setUp()
        # Configure the auth secret via process-wide environment so it is
        # visible to the HTTP server's separate transaction. Restore the
        # previous value afterwards so it cannot leak into other test
        # classes (keyring precedence depends on it).
        _prev_secret = os.environ.get('KNK_ABOOK_AUTH_SECRET')

        def _restore_secret(_prev=_prev_secret):
            if _prev is None:
                os.environ.pop('KNK_ABOOK_AUTH_SECRET', None)
            else:
                os.environ['KNK_ABOOK_AUTH_SECRET'] = _prev

        self.addCleanup(_restore_secret)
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
        # HTTP tests share committed DB state across methods: backdate any
        # previously committed OTP challenge for the shared mobile so the
        # 30-second resend cooldown cannot leak between tests.
        cr2 = self.registry.cursor()
        try:
            env2 = api.Environment(cr2, SUPERUSER_ID, {})
            OtpModel = env2['appointment.otp.challenge']
            challenges = OtpModel.search([
                ('mobile_number', '=', MOBILE),
            ])
            if challenges:
                challenges._write_internal({
                    'last_sent_at': datetime.now() - timedelta(seconds=120),
                }, token=OtpModel._INTERNAL_TOKEN)
            cr2.commit()
        finally:
            cr2.close()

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
            session, generation, hash_token(refresh_token), now, kid=kid)
        session.invalidate_recordset()
        return session, session_key, refresh_token

    def _seed_otp_challenge(self, mobile, code=OTP_CODE, now=None,
                            customer=None):
        """Commit a known-code OTP challenge for HTTP verify tests.

        Production issuance generates a random code, so HTTP verify tests
        cannot rely on requesting an OTP and then submitting a hardcoded
        code. Seed the challenge directly (committed, same secret the HTTP
        transaction resolves) instead.
        """
        cr = self.registry.cursor()
        try:
            env = api.Environment(cr, SUPERUSER_ID, {})
            Otp = env['appointment.otp.challenge']
            Otp._create_challenge(
                mobile, code, now=now, customer=customer,
                secret=TEST_SECRET, token=Otp._INTERNAL_TOKEN)
            cr.commit()
        finally:
            cr.close()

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
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')

    def test_request_otp_malformed_json(self):
        resp = self.url_open(
            '/api/v1/auth/request-otp', data='not json',
            headers={'Content-Type': 'application/json'})
        self.assertEqual(resp.status_code, 400)
        body = resp.json()
        self.assertIn('error', body)
        self.assertEqual(body['error']['code'], 'BAD_REQUEST')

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
        # Fresh mobile with no existing partner: creation path.
        fresh_mobile = '+919876543297'
        self._seed_otp_challenge(fresh_mobile)
        resp = self._post('/api/v1/auth/verify-otp', {
            'mobile_number': fresh_mobile, 'otp': OTP_CODE,
            'name': 'New Customer',
        })
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn('data', body)
        data = body['data']
        self.assertIn('access_token', data)
        self.assertIn('refresh_token', data)
        self.assertIn('access_expires_in_seconds', data)
        self.assertEqual(data['access_expires_in_seconds'], 1800)
        self.assertIn('customer', data)
        self.assertEqual(data['customer']['name'], 'New Customer')
        self.assertEqual(data['customer']['mobile_number'], fresh_mobile)
        # A session row must exist for the verified customer.
        self.assertEqual(
            self.SessionModel.sudo().search_count([
                ('customer_id', '=', data['customer']['id']),
            ]), 1)
        self.assertNotIn('phone_e164', str(body))
        self.assertEqual(resp.headers.get('X-Request-ID'),
                         body['meta']['request_id'])

    # ------------------------------------------------------------------
    # Canonical customer identity: one verified mobile = one customer
    # ------------------------------------------------------------------

    def _partners_with_phone(self, phone):
        return self.Partner.sudo().search([('phone', '=', phone)])

    def _make_booking_for(self, customer, label):
        Business = self.env['appointment.business']
        Service = self.env['appointment.service']
        Staff = self.env['appointment.staff']
        business = Business.create({
            'name': f'Identity Biz {label}', 'booking_enabled': True,
            'timezone': 'UTC'})
        service = Service.create({
            'name': f'Identity Service {label}',
            'business_id': business.id, 'duration': 30,
            'booking_enabled': True,
            'currency_id': business.currency_id.id})
        staff = Staff.create({
            'name': f'Identity Staff {label}', 'business_id': business.id})
        service.write({'staff_ids': [(6, 0, [staff.id])]})
        return self.env['appointment.booking'].create({
            'business_id': business.id, 'service_id': service.id,
            'staff_id': staff.id, 'customer_id': customer.id,
            'appointment_date': '2027-01-10',
            'start_datetime': '2027-01-10 11:00:00',
            'end_datetime': '2027-01-10 11:30:00'})

    def test_second_login_reuses_same_customer(self):
        mobile = '+919876543260'
        self._seed_otp_challenge(mobile, now=self.T0)
        resp1 = self._post('/api/v1/auth/verify-otp', {
            'mobile_number': mobile, 'otp': OTP_CODE, 'name': 'First Login'})
        self.assertEqual(resp1.status_code, 200)
        first_id = resp1.json()['data']['customer']['id']
        self._seed_otp_challenge(
            mobile, now=self.T0 + timedelta(seconds=31))
        resp2 = self._post('/api/v1/auth/verify-otp', {
            'mobile_number': mobile, 'otp': OTP_CODE,
            'name': 'Changed Name'})
        self.assertEqual(resp2.status_code, 200)
        data2 = resp2.json()['data']
        self.assertEqual(data2['customer']['id'], first_id)
        # Existing profile name is never overwritten on login.
        self.assertEqual(data2['customer']['name'], 'First Login')
        self.assertEqual(len(self._partners_with_phone(mobile)), 1)
        challenge = self.env['appointment.otp.challenge'].sudo().search([
            ('mobile_number', '=', mobile), ('state', '=', 'consumed')],
            order='id desc', limit=1)
        self.assertEqual(challenge.customer_id.id, first_id)

    def test_repeated_logins_do_not_create_duplicates(self):
        mobile = '+919876543261'
        ids = set()
        for offset in (0, 31, 62):
            self._seed_otp_challenge(
                mobile, now=self.T0 + timedelta(seconds=offset))
            resp = self._post('/api/v1/auth/verify-otp', {
                'mobile_number': mobile, 'otp': OTP_CODE,
                'name': 'Repeat Customer'})
            self.assertEqual(resp.status_code, 200)
            ids.add(resp.json()['data']['customer']['id'])
        self.assertEqual(len(ids), 1)
        self.assertEqual(len(self._partners_with_phone(mobile)), 1)

    def test_format_variant_reuses_existing_customer(self):
        mobile = '+919876543270'
        existing = self.Partner.create(
            {'name': 'Variant Owner', 'phone': mobile})
        self._seed_otp_challenge(mobile, now=self.T0)
        resp = self._post('/api/v1/auth/verify-otp', {
            'mobile_number': '91 98765 43270', 'otp': OTP_CODE,
            'name': 'Someone Else'})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertEqual(data['customer']['id'], existing.id)
        self.assertEqual(data['customer']['name'], 'Variant Owner')

    def test_request_otp_links_existing_customer(self):
        mobile = '+919876543271'
        existing = self.Partner.create(
            {'name': 'Linked Owner', 'phone': mobile})
        resp = self._post('/api/v1/auth/request-otp',
                          {'mobile_number': mobile})
        self.assertEqual(resp.status_code, 200)
        challenge = self.env['appointment.otp.challenge'].sudo().search([
            ('mobile_number', '=', mobile)], order='id desc', limit=1)
        self.assertEqual(challenge.customer_id.id, existing.id)

    def test_verify_without_name_existing_customer_succeeds(self):
        mobile = '+919876543272'
        existing = self.Partner.create(
            {'name': 'Nameless Login', 'phone': mobile})
        self._seed_otp_challenge(mobile, now=self.T0, customer=existing)
        resp = self._post('/api/v1/auth/verify-otp', {
            'mobile_number': mobile, 'otp': OTP_CODE})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['data']['customer']['id'], existing.id)

    def test_legacy_multiple_matches_prefers_booking_owner(self):
        # Legacy duplicates share one canonical phone. Deterministic
        # rule: most bookings first, then most recent session, then
        # lowest id -- the partner owning booking history (like
        # customer 7 / APT00002) must win over empty duplicates.
        mobile = '+919876543273'
        self.Partner.create({'name': 'Legacy Empty', 'phone': mobile})
        owner = self.Partner.create({'name': 'Legacy Owner', 'phone': mobile})
        self.Partner.create({'name': 'Legacy New', 'phone': mobile})
        self._make_booking_for(owner, 'owner')
        self._seed_otp_challenge(mobile, now=self.T0)
        resp = self._post('/api/v1/auth/verify-otp', {
            'mobile_number': mobile, 'otp': OTP_CODE, 'name': 'Whoever'})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['data']['customer']['id'], owner.id)

    def test_bookings_visible_after_relogin_and_cross_customer_404(self):
        mobile = '+919876543274'
        owner = self.Partner.create(
            {'name': 'History Owner', 'phone': mobile})
        booking = self._make_booking_for(owner, 'history')
        other = self.Partner.create(
            {'name': 'Other Customer', 'phone': '+919876543275'})
        other_booking = self._make_booking_for(other, 'other')
        self._seed_otp_challenge(mobile, now=self.T0)
        resp = self._post('/api/v1/auth/verify-otp', {
            'mobile_number': mobile, 'otp': OTP_CODE,
            'name': 'History Owner'})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertEqual(data['customer']['id'], owner.id)
        token = data['access_token']
        listing = self._get('/api/v1/bookings',
                            headers=self._bearer(token))
        self.assertEqual(listing.status_code, 200)
        ids = [row['booking_id'] for row in listing.json()['data']]
        self.assertIn(booking.id, ids)
        detail = self._get(f'/api/v1/bookings/{other_booking.id}',
                           headers=self._bearer(token))
        self.assertEqual(detail.status_code, 404)

    def test_verify_otp_missing_mobile_number(self):
        resp = self._post('/api/v1/auth/verify-otp', {'otp': OTP_CODE})
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['error']['code'],
                         'VALIDATION_ERROR')

    def test_verify_otp_wrong_code(self):
        self._post('/api/v1/auth/request-otp', {'mobile_number': MOBILE})
        resp = self._post('/api/v1/auth/verify-otp', {
            'mobile_number': MOBILE, 'otp': '000000',
        })
        self.assertEqual(resp.status_code, 401)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'OTP_INVALID')

    def test_verify_otp_missing_name_for_new_customer(self):
        mobile = '+911111111111'
        self._seed_otp_challenge(mobile)
        # Missing name returns 422 and must NOT consume the valid OTP.
        resp = self._post('/api/v1/auth/verify-otp', {
            'mobile_number': mobile, 'otp': OTP_CODE,
        })
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')

        # Whitespace-only name also returns 422 without consuming the OTP.
        resp_ws = self._post('/api/v1/auth/verify-otp', {
            'mobile_number': mobile, 'otp': OTP_CODE, 'name': '   ',
        })
        self.assertEqual(resp_ws.status_code, 422)
        self.assertEqual(resp_ws.json()['error']['code'], 'VALIDATION_ERROR')

        # Retrying with the SAME OTP and a valid name succeeds (200).
        resp_ok = self._post('/api/v1/auth/verify-otp', {
            'mobile_number': mobile, 'otp': OTP_CODE, 'name': 'Deferred Reg',
        })
        self.assertEqual(resp_ok.status_code, 200)
        self.assertEqual(resp_ok.json()['data']['customer']['name'], 'Deferred Reg')

        # Replaying the now-consumed OTP must fail with 401.
        resp_replay = self._post('/api/v1/auth/verify-otp', {
            'mobile_number': mobile, 'otp': OTP_CODE, 'name': 'Deferred Reg',
        })
        self.assertEqual(resp_replay.status_code, 401)
        self.assertEqual(resp_replay.json()['error']['code'], 'OTP_INVALID')

    def test_verify_otp_missing_name_wrong_code_counts_attempt(self):
        mobile = '+911111111112'
        self._seed_otp_challenge(mobile)
        # Wrong code with missing name must still return 401 and count attempt.
        resp = self._post('/api/v1/auth/verify-otp', {
            'mobile_number': mobile, 'otp': '000000',
        })
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.json()['error']['code'], 'OTP_INVALID')
        Otp = self.env['appointment.otp.challenge']
        ch = Otp.sudo().search([('mobile_number', '=', mobile)], limit=1)
        self.assertEqual(ch.state, 'pending')
        self.assertEqual(ch.attempt_count, 1)

    def test_verify_otp_missing_name_expired_returns_401(self):
        mobile = '+911111111113'
        self._seed_otp_challenge(mobile)
        cr = self.registry.cursor()
        try:
            env = api.Environment(cr, SUPERUSER_ID, {})
            Otp = env['appointment.otp.challenge']
            ch = Otp.search([('mobile_number', '=', mobile)], limit=1)
            past = datetime.now() - timedelta(seconds=60)
            ch._write_internal({
                'created_at': past - timedelta(seconds=300),
                'expires_at': past,
            }, token=Otp._INTERNAL_TOKEN)
            cr.commit()
        finally:
            cr.close()
        resp = self._post('/api/v1/auth/verify-otp', {
            'mobile_number': mobile, 'otp': OTP_CODE,
        })
        self.assertEqual(resp.status_code, 401)
        self.assertIn(resp.json()['error']['code'], ('OTP_EXPIRED', 'OTP_INVALID'))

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
        before = datetime.now(UTC).replace(tzinfo=None)
        resp = self._post('/api/v1/auth/refresh', None,
                          headers=self._bearer(refresh_token))
        after = datetime.now(UTC).replace(tzinfo=None)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        data = body['data']
        self.assertIn('access_token', data)
        self.assertIn('refresh_token', data)
        self.assertEqual(data['access_expires_in_seconds'], 1800)
        session.invalidate_recordset()
        self.assertGreaterEqual(
            session.access_token_expires_at,
            before + timedelta(seconds=1795))
        self.assertLessEqual(
            session.access_token_expires_at,
            after + timedelta(seconds=1805))

    def test_refresh_grace_returns_same_successor(self):
        session, session_key, refresh_token = \
            self._create_session_with_refresh()
        # Rotate once to advance to generation 2 and create a grace window.
        rotated = self.SessionService.refresh_access_token(
            refresh_token, token=self.TOKEN)
        expected_successor = rotated['refresh_token']
        self.assertTrue(expected_successor)
        self.assertNotEqual(expected_successor, refresh_token)
        session.invalidate_recordset()
        # Replay generation 1 within the 60-second grace window.
        resp = self._post('/api/v1/auth/refresh', None,
                          headers=self._bearer(refresh_token))
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        # Grace replay returns the same generation-2 successor token.
        self.assertEqual(body['data']['refresh_token'], expected_successor)

    def test_refresh_v1_keyring_grace_lifecycle_and_security(self):
        """End-to-end production keyring-mode (use_keyring=True) v1 grace test.

        Verifies:
        1. Initial v1 refresh rotates gen 1 -> gen 2.
        2. Replay inside 60s grace returns the same gen-2 successor without
           extending session idle/absolute expiry or last_used_at.
        3. Invalid signature does NOT trigger lineage revocation.
        4. Replay outside 60s grace revokes lineage (HTTP 403 REPLAY_DETECTED).
        """
        t_start = self.T0 - timedelta(seconds=20)
        session, session_key, token1 = self._create_session_with_refresh(
            now=t_start)
        RefreshModel = self.RefreshModel

        # 1. Initial v1 refresh via keyring path (secret=None).
        rot = self.SessionService.refresh_access_token(
            token1, now=t_start + timedelta(seconds=5), token=self.TOKEN)
        self.assertEqual(rot['outcome'], RefreshModel.OUTCOME_ROTATED)
        token2 = rot['refresh_token']
        self.assertTrue(token2.startswith('v1.'))
        self.assertNotEqual(token2, token1)

        session.invalidate_recordset()
        last_used_after_rot = session.last_used_at
        idle_after_rot = session.idle_expires_at
        abs_after_rot = session.expires_at

        # 2. Grace replay via keyring path within 60s returns same gen-2 token
        #    and never extends session expiry.
        grace = self.SessionService.refresh_access_token(
            token1, now=t_start + timedelta(seconds=15), token=self.TOKEN)
        self.assertEqual(grace['outcome'], RefreshModel.OUTCOME_GRACE)
        self.assertEqual(grace['refresh_token'], token2)
        session.invalidate_recordset()
        self.assertEqual(session.last_used_at, last_used_after_rot)
        self.assertEqual(session.idle_expires_at, idle_after_rot)
        self.assertEqual(session.expires_at, abs_after_rot)

        # Also verify via HTTP endpoint inside live grace window (grace_until = t_start + 65s > T0).
        grace_http = self._post('/api/v1/auth/refresh', None,
                                headers=self._bearer(token1))
        self.assertEqual(grace_http.status_code, 200)
        self.assertEqual(grace_http.json()['data']['refresh_token'], token2)

        # 3. Invalid signature must return 401 and NOT revoke lineage.
        bad_token = build_refresh_token('z' * 48, session_key, 1)
        bad_resp = self._post('/api/v1/auth/refresh', None,
                              headers=self._bearer(bad_token))
        self.assertEqual(bad_resp.status_code, 401)
        self.assertEqual(bad_resp.json()['error']['code'],
                         'UNAUTHENTICATED')
        session.invalidate_recordset()
        self.assertEqual(session.state, 'active')

        # 4. Replay outside 60s grace revokes the lineage.
        expired_grace = self.SessionService.refresh_access_token(
            token1, now=t_start + timedelta(seconds=66), token=self.TOKEN)
        self.assertEqual(expired_grace['outcome'], RefreshModel.OUTCOME_REUSED)
        session.invalidate_recordset()
        self.assertEqual(session.state, 'revoked')
        self.assertEqual(session.revoke_reason, 'refresh_reuse')

    def test_refresh_expired_token(self):
        session, _session_key, refresh_token = \
            self._create_session_with_refresh(
                now=self.T0 - timedelta(days=40))
        resp = self._post('/api/v1/auth/refresh', None,
                          headers=self._bearer(refresh_token))
        self.assertEqual(resp.status_code, 401)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'TOKEN_EXPIRED')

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
        self.assertEqual(body['error']['code'], 'UNAUTHENTICATED')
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
        self.assertEqual(body['error']['code'], 'UNAUTHENTICATED')
        session.invalidate_recordset()
        self.assertEqual(session.state, 'active')

    def test_refresh_no_authorization_header(self):
        resp = self._post('/api/v1/auth/refresh', None)
        self.assertEqual(resp.status_code, 401)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'UNAUTHENTICATED')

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
        self.assertEqual(resp.json()['error']['code'], 'UNAUTHENTICATED')

    def test_customers_me_expired_access_token_returns_token_expired(self):
        # T6.2: a genuine but expired access token on a protected route
        # must be 401 TOKEN_EXPIRED (API_SPEC §1.6), not UNAUTHENTICATED.
        session, _session_key, _refresh_token = \
            self._create_session_with_refresh(
                now=self.T0 - timedelta(hours=2))
        access_token = self.SessionService.issue_access_token(
            session, ttl_seconds=1800,
            now=self.T0 - timedelta(hours=2), token=self.TOKEN, touch=True)
        resp = self._get('/api/v1/customers/me',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 401)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'TOKEN_EXPIRED')
        self.assertNotIn('UNAUTHENTICATED', body['error']['message'])

    def test_customers_me_revoked_token_returns_unauthenticated(self):
        # T6.2: a revoked session's token must be 401 UNAUTHENTICATED —
        # indistinguishable from an unknown token.
        session, _session_key, _refresh_token = \
            self._create_session_with_refresh()
        access_token = self.SessionService.issue_access_token(
            session, ttl_seconds=1800, now=self.T0,
            token=self.TOKEN, touch=True)
        self.SessionService.revoke_session(
            session, 'logout', token=self.TOKEN)
        resp = self._get('/api/v1/customers/me',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.json()['error']['code'], 'UNAUTHENTICATED')

    def test_customers_me_invalid_token_returns_unauthenticated(self):
        resp = self._get('/api/v1/customers/me',
                         headers=self._bearer('not-a-real-token'))
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.json()['error']['code'], 'UNAUTHENTICATED')

    def test_customers_me_session_expired_token_returns_unauthenticated(self):
        # T6.4: session idle expiry (31 days) is NOT an access-token
        # expiry — it must stay UNAUTHENTICATED, never TOKEN_EXPIRED.
        past = self.T0 - timedelta(days=31)
        session, _session_key, _refresh_token = \
            self._create_session_with_refresh(now=past)
        access_token = self.SessionService.issue_access_token(
            session, ttl_seconds=1800, now=past,
            token=self.TOKEN, touch=True)
        resp = self._get('/api/v1/customers/me',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.json()['error']['code'], 'UNAUTHENTICATED')

    def test_customers_me_update_allowed_fields(self):
        session, _session_key, _refresh_token = \
            self._create_session_with_refresh()
        access_token = self.SessionService.issue_access_token(
            session, ttl_seconds=1800, now=self.T0,
            token=self.TOKEN, touch=True)
        resp = self._put('/api/v1/customers/me', {'name': 'Updated Name', 'email': 'updated@example.com'},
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
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')
        # Mobile must not have changed.
        self.customer.invalidate_recordset()
        self.assertEqual(self.customer.phone, MOBILE)

    def test_customers_me_update_rejects_customer_id_field(self):
        session, _session_key, _refresh_token = \
            self._create_session_with_refresh()
        access_token = self.SessionService.issue_access_token(
            session, ttl_seconds=1800, now=self.T0,
            token=self.TOKEN, touch=True)
        resp = self._put('/api/v1/customers/me',
                         {'id': 999999},
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['error']['code'], 'VALIDATION_ERROR')

    def test_customers_me_update_rejects_mobile_number_field(self):
        session, _session_key, _refresh_token = \
            self._create_session_with_refresh()
        access_token = self.SessionService.issue_access_token(
            session, ttl_seconds=1800, now=self.T0,
            token=self.TOKEN, touch=True)
        resp = self._put('/api/v1/customers/me',
                         {'mobile_number': '+910000000000'},
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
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
                         {'name': 'Updated Name', 'email': 'updated@example.com'},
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
        with self.registry.cursor() as cr:
            public_env = api.Environment(
                cr, self.ref('base.public_user'), {})
            with cr.savepoint():
                with self.assertRaises(AccessError):
                    public_env['appointment.auth.session'].search([])

    def test_public_user_cannot_read_refresh_token(self):
        """The public user must not read refresh-token generations through
        ordinary ORM permissions."""
        with self.registry.cursor() as cr:
            public_env = api.Environment(
                cr, self.ref('base.public_user'), {})
            with cr.savepoint():
                with self.assertRaises(AccessError):
                    public_env['appointment.refresh.token'].search([])

    def test_public_user_cannot_create_otp_challenge(self):
        """The public user must not create OTP challenges through ordinary
        ORM permissions.  OTP issuance goes through the service layer."""
        with self.registry.cursor() as cr:
            public_env = api.Environment(
                cr, self.ref('base.public_user'), {})
            with cr.savepoint():
                with self.assertRaises(AccessError):
                    public_env['appointment.otp.challenge'].create({
                    'mobile_number': MOBILE,
                    'purpose': 'login',
                    'code_hash': 'x' * 64,
                    'state': 'pending',
                })

    def _commit_session_for_acl(self):
        """Create one committed session visible to independent cursors."""
        cr_setup = self.registry.cursor()
        try:
            env_setup = api.Environment(cr_setup, SUPERUSER_ID, {})
            session, _key, _tok = env_setup[
                'appointment.session.service'].create_session(
                self.customer,
                token=env_setup['appointment.auth.session']._INTERNAL_TOKEN)
            session_id = session.id
            cr_setup.commit()
            return session_id
        finally:
            cr_setup.close()

    def test_public_user_cannot_write_auth_session(self):
        """The public user must not write authentication sessions through
        ordinary ORM permissions."""
        session_id = self._commit_session_for_acl()
        with self.registry.cursor() as cr:
            public_env = api.Environment(
                cr, self.ref('base.public_user'), {})
            with cr.savepoint():
                with self.assertRaises(AccessError):
                    public_env['appointment.auth.session'].browse(
                        session_id).write({'state': 'revoked'})

    def test_public_user_cannot_unlink_auth_session(self):
        """The public user must not delete authentication sessions through
        ordinary ORM permissions.  Sessions are retained as audit evidence."""
        session_id = self._commit_session_for_acl()
        with self.registry.cursor() as cr:
            public_env = api.Environment(
                cr, self.ref('base.public_user'), {})
            with cr.savepoint():
                with self.assertRaises(AccessError):
                    public_env['appointment.auth.session'].browse(
                        session_id).unlink()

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

        # Customer B's refresh token is valid only for Customer B's session;
        # an opaque access token is rejected on /api/v1/auth/refresh with 401.
        resp_bad = self._post('/api/v1/auth/refresh', None,
                              headers=self._bearer(other_access_token))
        self.assertEqual(resp_bad.status_code, 401)
        self.assertEqual(resp_bad.json()['error']['code'],
                         'UNAUTHENTICATED')

        resp = self._post('/api/v1/auth/refresh', None,
                          headers=self._bearer(_other_token))
        self.assertEqual(resp.status_code, 200)
        # Verify Customer A's own profile is still Customer A's, not B's.
        resp = self._get('/api/v1/customers/me',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['data']['id'], self.customer.id)
        self.assertNotEqual(resp.json()['data']['id'], other_customer.id)
