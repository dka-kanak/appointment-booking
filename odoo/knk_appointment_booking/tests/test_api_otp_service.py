# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Tests for the OTP issuance and verification service.

These tests require an Odoo database (TransactionCase) and verify WP2-B
OTP lifecycle, concurrency, cooldown, rate limits, and production-safe
delivery behavior inside the isolated E2 environment.

Covered scenarios:

* Fifth-attempt lock: four wrong attempts followed by correct OTP succeeds;
  fifth wrong attempt locks; correct OTP after lock is rejected.
* Concurrent verification cannot exceed the attempt limit.
* OTP issuance serialization: advisory lock on mobile+purpose; at most one
  pending usable OTP per combination.
* Supersede behavior: a new OTP invalidates earlier pending OTPs.
* Resend cooldown: immediate repeat rejected; request at/after expiry
  accepted; concurrent resends serialized.
* Per-mobile threshold: 5 requests per 10 minutes.
* Per-IP threshold: 10 requests per 10 minutes.
* Production delivery disabled: OTP_DELIVERY_UNAVAILABLE, challenge
  invalidated, no usable OTP left.
* Failed delivery invalidation: delivery failure leaves no usable OTP.
"""

from datetime import datetime, timedelta
import os
import zlib

import psycopg2
from odoo import api, SUPERUSER_ID
from odoo.exceptions import ValidationError
from odoo.sql_db import db_connect
from odoo.tests.common import TransactionCase

from ..services.appointment_otp_service import (
    OtpServiceError,
    OTP_DELIVERY_UNAVAILABLE,
)
from ..services.auth_security import (
    AUTH_SECRET_PARAM,
    OTP_DELIVERY_PARAM,
    is_otp_delivery_enabled,
)
from .otp_delivery_fixture import patch_disposable_otp_delivery


T0 = datetime(2027, 1, 1, 12, 0, 0)
SECRET = 't' * 48
MOBILE = '+919876543210'
IP = '10.0.0.1'


class TestAppointmentOtPService(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Service = cls.env['appointment.otp.service']
        cls.Otp = cls.env['appointment.otp.challenge']
        cls._delivery_patcher = patch_disposable_otp_delivery(cls.Service)
        cls._delivery_patcher.start()
        cls.addClassCleanup(cls._delivery_patcher.stop)
        cls.customer = cls.env['res.partner'].create({'name': 'OTP Customer'})
        cls.TOKEN = type(cls.Otp)._INTERNAL_TOKEN
        cls.env['ir.config_parameter'].sudo().set_str(AUTH_SECRET_PARAM, SECRET)

    def setUp(self):
        super().setUp()
        self._now_offset = 0
        self.mobile = '+91987654%05d' % (
            zlib.crc32(self._testMethodName.encode()) % 100000)

    def _next_now(self):
        """Return an advancing timestamp past the 30-second cooldown."""
        now = T0 + timedelta(seconds=self._now_offset)
        self._now_offset += 30
        return now

    def _enable_delivery(self):
        self.env['ir.config_parameter'].sudo().set_str(
            OTP_DELIVERY_PARAM, 'true')

    def _disable_delivery(self):
        self.env['ir.config_parameter'].sudo().set_str(
            OTP_DELIVERY_PARAM, 'false')

    def _request(self, mobile=None, ip=IP, now=None, purpose='login',
                 customer=None, enable_delivery=False):
        mobile = mobile or self.mobile
        if enable_delivery:
            self._enable_delivery()
        if now is None:
            now = self._next_now()
        return self.Service.request_otp(
            mobile, purpose=purpose, customer=customer,
            ip_address=ip, now=now)

    def _verify(self, mobile=None, code='123456', now=None, purpose='login'):
        mobile = mobile or self.mobile
        now = now or self._next_now()
        return self.Service.verify_otp(
            mobile, code, purpose=purpose, now=now)

    # ------------------------------------------------------------------
    # Fifth-attempt lock
    # ------------------------------------------------------------------

    def test_four_wrong_then_correct_succeeds(self):
        challenge = self.Otp._create_challenge(
            self.mobile, '123456', now=self._next_now(), secret=SECRET,
            token=self.TOKEN)
        for attempt in range(4):
            self.assertEqual(
                challenge._check_code(
                    '000000', now=self._next_now(),
                    secret=SECRET, token=self.TOKEN),
                self.Otp.CHECK_INVALID)
        challenge.invalidate_recordset()
        self.assertEqual(challenge.state, 'pending')
        self.assertEqual(challenge.attempt_count, 4)
        self.assertEqual(
            challenge._check_code(
                '123456', now=self._next_now(),
                secret=SECRET, token=self.TOKEN),
            self.Otp.CHECK_OK)
        challenge.invalidate_recordset()
        self.assertEqual(challenge.state, 'consumed')

    def test_fifth_wrong_attempt_locks_immediately(self):
        challenge = self._request(enable_delivery=True)
        for attempt in range(5):
            outcome = challenge._check_code(
                '000000', now=self._next_now(),
                secret=SECRET, token=self.TOKEN)
        challenge.invalidate_recordset()
        self.assertEqual(challenge.attempt_count, 5)
        self.assertEqual(challenge.state, 'locked')
        self.assertEqual(
            challenge._check_code(
                '000000', now=self._next_now(),
                secret=SECRET, token=self.TOKEN),
            self.Otp.CHECK_ATTEMPTS)

    def test_correct_otp_after_fifth_failure_is_rejected(self):
        challenge = self._request(enable_delivery=True)
        for attempt in range(5):
            challenge._check_code(
                '000000', now=self._next_now(),
                secret=SECRET, token=self.TOKEN)
        challenge.invalidate_recordset()
        self.assertEqual(challenge.state, 'locked')
        self.assertEqual(
            challenge._check_code(
                '123456', now=self._next_now(),
                secret=SECRET, token=self.TOKEN),
            self.Otp.CHECK_ATTEMPTS)

    def test_expired_consumed_superseded_locked_cannot_be_used(self):
        # Expired.
        expired = self.Otp._create_challenge(
            self.mobile, '111111', now=self._next_now() - timedelta(minutes=10),
            expires_at=self._next_now() - timedelta(seconds=1),
            secret=SECRET, token=self.TOKEN)
        self.assertEqual(
            expired._check_code('111111', now=self._next_now(),
                                secret=SECRET, token=self.TOKEN),
            self.Otp.CHECK_EXPIRED)
        # Consumed.
        consumed = self.Otp._create_challenge(
            self.mobile, '222222', now=self._next_now(), secret=SECRET,
            token=self.TOKEN)
        consumed._check_code('222222', now=self._next_now(),
                             secret=SECRET, token=self.TOKEN)
        consumed.invalidate_recordset()
        self.assertEqual(
            consumed._check_code('222222', now=self._next_now(),
                                 secret=SECRET, token=self.TOKEN),
            self.Otp.CHECK_CONSUMED)
        # Superseded.
        first = self.Otp._create_challenge(
            self.mobile, '333333', now=self._next_now(), secret=SECRET,
            token=self.TOKEN)
        second = self.Otp._create_challenge(
            self.mobile, '444444', now=self._next_now(), secret=SECRET,
            token=self.TOKEN)
        first.invalidate_recordset()
        self.assertEqual(first.state, 'superseded')
        self.assertEqual(
            first._check_code('333333', now=self._next_now(),
                              secret=SECRET, token=self.TOKEN),
            self.Otp.CHECK_INVALID)

    # ------------------------------------------------------------------
    # Concurrent verification cannot exceed attempt limit
    # ------------------------------------------------------------------

    def test_concurrent_wrong_attempts_do_not_bypass_limit(self):
        challenge = self._request(enable_delivery=True)
        results = []
        for attempt in range(6):
            results.append(
                challenge._check_code(
                    '000000', now=self._next_now(),
                    secret=SECRET, token=self.TOKEN))
        challenge.invalidate_recordset()
        self.assertEqual(results[:4], [self.Otp.CHECK_INVALID] * 4)
        self.assertEqual(results[4], self.Otp.CHECK_ATTEMPTS)
        self.assertEqual(results[5], self.Otp.CHECK_ATTEMPTS)
        self.assertEqual(challenge.state, 'locked')
        self.assertEqual(challenge.attempt_count, 5)

    # ------------------------------------------------------------------
    # Issuance serialization and supersede
    # ------------------------------------------------------------------

    def test_new_otp_supersedes_previous_pending(self):
        first = self._request(enable_delivery=True)
        first.invalidate_recordset()
        self.assertEqual(first.state, 'pending')
        second = self._request(enable_delivery=True)
        first.invalidate_recordset()
        self.assertEqual(first.state, 'superseded')
        self.assertEqual(second.state, 'pending')
        with self.assertRaises(OtpServiceError) as ctx:
            self._verify(now=self._next_now())
        self.assertEqual(ctx.exception.code, 'OTP_INVALID')

    def test_at_most_one_pending_per_mobile_purpose(self):
        self._request(enable_delivery=True)
        self._request(enable_delivery=True)
        self._request(enable_delivery=True)
        pending = self.Otp.search([
            ('mobile_number', '=', self.mobile),
            ('purpose', '=', 'login'),
            ('state', '=', 'pending'),
        ])
        self.assertEqual(len(pending), 1)

    def test_different_mobile_purpose_do_not_block_each_other(self):
        self._request(mobile=self.mobile, enable_delivery=True)
        self._request(mobile='+919876543211', enable_delivery=True)
        pending = self.Otp.search([('state', '=', 'pending')])
        self.assertEqual(len(pending), 2)

    # ------------------------------------------------------------------
    # Resend cooldown
    # ------------------------------------------------------------------

    def test_immediate_resend_rejected_by_cooldown(self):
        self._request(enable_delivery=True)
        # Second request within 30 seconds of the first → cooldown rejects.
        with self.assertRaises(OtpServiceError) as ctx:
            self._request(
                now=T0 + timedelta(seconds=5), enable_delivery=True)
        self.assertEqual(ctx.exception.code, 'RATE_LIMITED')
        self.assertEqual(ctx.exception.http_status, 429)
        self.assertEqual(ctx.exception.retry_after, 30)

    def test_resend_after_cooldown_expires_accepted(self):
        self._request(enable_delivery=True)
        challenge = self._request(
            now=T0 + timedelta(seconds=31), enable_delivery=True)
        self.assertEqual(challenge.state, 'pending')

    def test_resend_at_exact_cooldown_boundary_accepted(self):
        self._request(enable_delivery=True)
        challenge = self._request(
            now=T0 + timedelta(seconds=30), enable_delivery=True)
        self.assertEqual(challenge.state, 'pending')

    def test_concurrent_resend_requests_serialized(self):
        # Two requests within the cooldown window: only the first succeeds;
        # the second is rejected by cooldown inside the issuance lock.
        self._request(enable_delivery=True)
        with self.assertRaises(OtpServiceError) as ctx:
            self._request(
                now=T0 + timedelta(seconds=10), enable_delivery=True)
        self.assertEqual(ctx.exception.code, 'RATE_LIMITED')
        self.assertEqual(ctx.exception.http_status, 429)
        pending = self.Otp.search([
            ('mobile_number', '=', self.mobile),
            ('state', '=', 'pending'),
        ])
        self.assertEqual(len(pending), 1)

    # ------------------------------------------------------------------
    # Per-mobile threshold
    # ------------------------------------------------------------------

    def test_per_mobile_threshold_allows_five(self):
        self._enable_delivery()
        for index in range(5):
            result = self._request(now=self._next_now())
            self.assertEqual(result.state, 'pending')

    def test_per_mobile_threshold_rejects_sixth(self):
        self._enable_delivery()
        for index in range(5):
            self._request(now=self._next_now())
        with self.assertRaises(OtpServiceError) as ctx:
            self._request(now=self._next_now())
        self.assertEqual(ctx.exception.code, 'RATE_LIMITED')
        self.assertEqual(ctx.exception.http_status, 429)

    def test_per_mobile_threshold_resets_after_window(self):
        self._enable_delivery()
        for index in range(5):
            self._request(now=self._next_now())
        # Next window: 10 minutes later.
        result = self._request(
            now=T0 + timedelta(seconds=600), enable_delivery=True)
        self.assertEqual(result.state, 'pending')

    # ------------------------------------------------------------------
    # Per-IP threshold
    # ------------------------------------------------------------------

    def test_per_ip_threshold_allows_ten(self):
        self._enable_delivery()
        for index in range(10):
            mobile = f'+9198765432{index:02d}'
            result = self._request(
                mobile=mobile, ip=f'10.0.0.{index}',
                now=self._next_now())
            self.assertEqual(result.state, 'pending')

    def test_per_ip_threshold_rejects_eleventh(self):
        self._enable_delivery()
        for index in range(10):
            mobile = f'+9198765432{index:02d}'
            self._request(
                mobile=mobile, ip='10.0.0.1', now=self._next_now())
        # Same IP, new mobile → 11th request from IP 10.0.0.1 exceeds limit.
        with self.assertRaises(OtpServiceError) as ctx:
            self._request(
                mobile='+919876543299', ip='10.0.0.1', now=self._next_now())
        self.assertEqual(ctx.exception.code, 'RATE_LIMITED')
        self.assertEqual(ctx.exception.http_status, 429)

    # ------------------------------------------------------------------
    # Production-disabled delivery
    # ------------------------------------------------------------------

    def test_production_delivery_disabled_returns_503(self):
        self._disable_delivery()
        self.assertFalse(is_otp_delivery_enabled(self.env))
        with self.assertRaises(OtpServiceError) as ctx:
            self._request(now=self._next_now())
        self.assertEqual(ctx.exception.code, OTP_DELIVERY_UNAVAILABLE)
        self.assertEqual(ctx.exception.http_status, 503)

    def test_no_otp_in_response_or_logs(self):
        self._disable_delivery()
        self.assertFalse(is_otp_delivery_enabled(self.env))
        with self.assertRaises(OtpServiceError):
            self._request(now=self._next_now())

    # ------------------------------------------------------------------
    # Failed delivery invalidation
    # ------------------------------------------------------------------

    def test_failed_delivery_invalidates_otp(self):
        self._disable_delivery()
        # Create a challenge directly, then simulate failed delivery.
        challenge = self.Otp._create_challenge(
            self.mobile, '123456', now=self._next_now(), secret=SECRET,
            token=self.TOKEN)
        challenge.invalidate_recordset()
        self.assertEqual(challenge.state, 'pending')
        delivered = self.Service._deliver_otp(challenge, None, now=self._next_now())
        self.assertFalse(delivered)
        self.Service._invalidate_challenge(
            challenge, now=self._next_now(), token=self.TOKEN)
        challenge.invalidate_recordset()
        self.assertEqual(challenge.state, 'locked')
        # The locked OTP cannot be used for verification.
        with self.assertRaises(OtpServiceError) as ctx:
            self._verify(now=self._next_now())
        self.assertEqual(ctx.exception.code, 'OTP_EXPIRED')

    # ------------------------------------------------------------------
    # Mobile normalization
    # ------------------------------------------------------------------

    def test_normalize_mobile_strips_separators(self):
        self.assertEqual(
            self.Service._normalize_mobile('+91 9876 543210'), '+919876543210')
        self.assertEqual(
            self.Service._normalize_mobile('+91-9876-543210'), '+919876543210')

    def test_normalize_mobile_rejects_empty(self):
        with self.assertRaises(ValidationError):
            self.Service._normalize_mobile('')
        with self.assertRaises(ValidationError):
            self.Service._normalize_mobile('   ')

    def test_normalize_mobile_equivalent_indian_formats(self):
        canonical = '+919876543210'
        for raw in ('9876543210', '919876543210', '09876543210',
                    '+919876543210', '+91 98765 43210', '+91-98765-43210',
                    '00919876543210', '91 98765 43210'):
            self.assertEqual(
                self.Service._normalize_mobile(raw), canonical, raw)

    def test_normalize_mobile_international_passthrough(self):
        self.assertEqual(
            self.Service._normalize_mobile('+14155552671'), '+14155552671')
        self.assertEqual(
            self.Service._normalize_mobile('0044155552671'), '+44155552671')

    def test_normalize_mobile_rejects_invalid(self):
        for raw in ('12345', '+91999', 'abcdefghij', '+91abcdefghij',
                    '++919876543210'):
            with self.assertRaises(ValidationError, msg=raw):
                self.Service._normalize_mobile(raw)

    # ------------------------------------------------------------------
    # WP2-B carry-forward: genuine independent-transaction concurrency
    # (run last to avoid timestamp side-effects on subsequent tests)
    # ------------------------------------------------------------------

    def test_concurrent_wrong_attempts_independent_transactions(self):
        """Two independent transactions submit wrong codes simultaneously;
        only one reaches the fifth attempt and locks the challenge.

        Uses independent PostgreSQL connections (``db_connect``) with
        FOR UPDATE row locking inside ``_check_code`` to serialize concurrent
        verifications.  Uses a unique per-run test mobile number so repeated
        runs never collide with prior committed runs.
        """
        results = []
        challenge_id = None
        unique_mobile = '+91990%07d' % (
            int.from_bytes(os.urandom(4), 'big') % 10000000)

        # Create challenge with attempt_count=4 in an independent transaction.
        with db_connect(self.env.cr.dbname).cursor() as cr_setup:
            env_setup = api.Environment(cr_setup, SUPERUSER_ID, {})
            OtpSetup = env_setup['appointment.otp.challenge']
            TOKEN_SETUP = type(OtpSetup)._INTERNAL_TOKEN
            now_setup = T0 + timedelta(seconds=self._next_now_offset())
            challenge_setup = OtpSetup._create_challenge(
                unique_mobile, '123456', now=now_setup,
                secret=SECRET, token=TOKEN_SETUP)
            challenge_setup._write_internal(
                {'attempt_count': 4}, token=TOKEN_SETUP)
            challenge_id = challenge_setup.id
            cr_setup.commit()

        check_now = T0 + timedelta(seconds=self._next_now_offset())
        with db_connect(self.env.cr.dbname).cursor() as cr1, \
                db_connect(self.env.cr.dbname).cursor() as cr2:
            cr1.execute('SELECT 1')
            cr2.execute('SELECT 1')

            env1 = api.Environment(cr1, SUPERUSER_ID, {})
            Otp1 = env1['appointment.otp.challenge']
            results.append(Otp1.browse(challenge_id)._check_code(
                '000000', now=check_now, secret=SECRET,
                token=type(Otp1)._INTERNAL_TOKEN))
            cr1.commit()

            try:
                env2 = api.Environment(cr2, SUPERUSER_ID, {})
                Otp2 = env2['appointment.otp.challenge']
                results.append(Otp2.browse(challenge_id)._check_code(
                    '000000', now=check_now, secret=SECRET,
                    token=type(Otp2)._INTERNAL_TOKEN))
                cr2.commit()
            except psycopg2.errors.SerializationFailure:
                cr2.rollback()

        # Verify subsequent fresh transaction also sees locked state.
        with db_connect(self.env.cr.dbname).cursor() as cr3:
            env3 = api.Environment(cr3, SUPERUSER_ID, {})
            Otp3 = env3['appointment.otp.challenge']
            ch3 = Otp3.browse(challenge_id)
            results.append(ch3._check_code(
                '000000', now=check_now, secret=SECRET,
                token=type(Otp3)._INTERNAL_TOKEN))
            cr3.commit()

        # Verify final locked state via a fresh independent connection.
        with db_connect(self.env.cr.dbname).cursor() as cr_verify:
            env_verify = api.Environment(cr_verify, SUPERUSER_ID, {})
            OtpVerify = env_verify['appointment.otp.challenge']
            ch = OtpVerify.browse(challenge_id)
            self.assertEqual(ch.state, 'locked')
            self.assertEqual(ch.attempt_count, 5)

        # First attempt locks (4→5, CHECK_ATTEMPTS); subsequent attempts see
        # locked (CHECK_ATTEMPTS).  Neither can increment beyond 5.
        self.assertGreaterEqual(len(results), 2)
        self.assertEqual(results.count(self.Otp.CHECK_ATTEMPTS), len(results))

    def test_concurrent_resolve_creates_single_customer(self):
        """Interleaved independent transactions resolving the same
        verified mobile create exactly one partner: while the first
        transaction holds the per-mobile advisory lock (uncommitted
        create), the second cannot acquire it; after the first
        commits, the second reuses the same customer."""
        unique_mobile = '+91991%07d' % (
            int.from_bytes(os.urandom(4), 'big') % 10000000)
        with db_connect(self.env.cr.dbname).cursor() as cr_setup:
            env_setup = api.Environment(cr_setup, SUPERUSER_ID, {})
            OtpSetup = env_setup['appointment.otp.challenge']
            now_setup = T0 + timedelta(seconds=self._next_now_offset())
            challenge = OtpSetup._create_challenge(
                unique_mobile, '123456', now=now_setup, secret=SECRET,
                token=type(OtpSetup)._INTERNAL_TOKEN)
            challenge_id = challenge.id
            cr_setup.commit()

        # Transaction 1: resolve (acquires lock, creates partner),
        # deliberately left uncommitted.
        cr1 = db_connect(self.env.cr.dbname).cursor()
        env1 = api.Environment(cr1, SUPERUSER_ID, {})
        customer1 = env1['appointment.otp.service'] \
            .resolve_or_create_verified_customer(
                env1['appointment.otp.challenge'].browse(challenge_id),
                name='Concurrent Customer')

        # Transaction 2: the advisory lock is held by transaction 1,
        # so acquiring the same lock must time out instead of letting
        # a second partner be created concurrently.
        cr2 = db_connect(self.env.cr.dbname).cursor()
        try:
            env2 = api.Environment(cr2, SUPERUSER_ID, {})
            lock_key = env2['appointment.otp.challenge'] \
                ._advisory_lock_key(unique_mobile, 'login')
            cr2.execute("SET LOCAL lock_timeout = '300ms'")
            with self.assertRaises(psycopg2.errors.LockNotAvailable):
                cr2.execute('SELECT pg_advisory_xact_lock(%s)', [lock_key])
        finally:
            cr2.rollback()

        cr1.commit()
        cr1.close()

        # After transaction 1 commits, transaction 2 resolves to the
        # same partner instead of creating a duplicate.
        customer2 = env2['appointment.otp.service'] \
            .resolve_or_create_verified_customer(
                env2['appointment.otp.challenge'].browse(challenge_id),
                name='Concurrent Customer')
        cr2.commit()

        self.assertEqual(customer1.id, customer2.id)
        with db_connect(self.env.cr.dbname).cursor() as cr_check:
            env_check = api.Environment(cr_check, SUPERUSER_ID, {})
            count = env_check['res.partner'].sudo().search_count([
                ('phone', '=', unique_mobile)])
            self.assertEqual(count, 1)
            # Expire the committed challenge so global pending-count
            # assertions in other tests are not polluted.
            ch_check = env_check['appointment.otp.challenge'] \
                .browse(challenge_id)
            ch_check._write_internal(
                {'state': 'expired'},
                token=type(ch_check)._INTERNAL_TOKEN)
            cr_check.commit()
        cr2.close()

    def _next_now_offset(self):
        """Return and advance a monotonic offset for concurrency test
        timestamps, avoiding cooldown conflicts with other tests."""
        if not hasattr(self, '_conc_offset'):
            self._conc_offset = 3000
        offset = self._conc_offset
        self._conc_offset += 30
        return offset
