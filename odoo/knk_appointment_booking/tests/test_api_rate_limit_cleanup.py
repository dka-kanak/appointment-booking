# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Focused tests for rate-limit counters and the cleanup cron primitives."""

from datetime import datetime, timedelta
from unittest.mock import patch

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase


T0 = datetime(2027, 1, 1, 12, 0, 0)
SECRET = 'c' * 48


class TestAppointmentRateLimit(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Rate = cls.env['appointment.rate.limit']
        cls.TOKEN = type(cls.Rate)._INTERNAL_TOKEN

    def _consume(self, key='+919876543210', bucket='auth.otp.mobile',
                 limit=5, window_seconds=600, now=T0, **kwargs):
        return self.Rate._consume(
            bucket, key, limit, window_seconds, now=now,
            token=self.TOKEN, **kwargs)

    def test_consume_counts_atomically_and_enforces_the_limit(self):
        results = [self._consume() for _index in range(6)]
        self.assertEqual(
            [result['counter'] for result in results], [1, 2, 3, 4, 5, 6])
        self.assertEqual(
            [result['allowed'] for result in results],
            [True, True, True, True, True, False])
        self.assertEqual(results[0]['remaining'], 4)
        self.assertEqual(results[5]['remaining'], 0)
        self.assertEqual(results[0]['retry_after'], 600)
        self.assertEqual(results[0]['window_start'], T0)
        self.assertEqual(
            results[0]['expires_at'], T0 + timedelta(seconds=600))

        row = self.Rate.search([
            ('bucket', '=', 'auth.otp.mobile'),
            ('key', '=', '+919876543210'),
        ])
        self.assertEqual(len(row), 1)
        self.assertEqual(row.counter, 6)

    def test_window_start_is_epoch_aligned(self):
        result = self._consume(now=T0 + timedelta(seconds=123))
        self.assertEqual(result['window_start'], T0)
        result = self._consume(
            now=T0 + timedelta(seconds=600))
        self.assertEqual(
            result['window_start'], T0 + timedelta(seconds=600))

    def test_buckets_keys_and_business_scopes_are_isolated(self):
        first = self._consume()
        second = self._consume(key='+919876543211')
        other_bucket = self._consume(bucket='auth.otp.ip')
        next_window = self._consume(now=T0 + timedelta(seconds=600))
        self.assertTrue(first['allowed'])
        self.assertEqual(first['counter'], 1)
        self.assertEqual(second['counter'], 1)
        self.assertEqual(other_bucket['counter'], 1)
        self.assertEqual(next_window['counter'], 1)

        business_one = self._consume(
            bucket='booking.create.customer', key='1:+919876543210')
        business_two = self._consume(
            bucket='booking.create.customer', key='2:+919876543210')
        self.assertEqual(business_one['counter'], 1)
        self.assertEqual(business_two['counter'], 1)

    def test_cleanup_deletes_only_ended_windows_in_batches(self):
        for index in range(3):
            self._consume(
                key=f'expired-{index}', window_seconds=60,
                now=T0 - timedelta(seconds=120))
        live = self._consume(key='live', window_seconds=600, now=T0)
        self.assertEqual(live['counter'], 1)

        self.assertEqual(
            self.Rate._cleanup_batch(batch_size=2, now=T0), 2)
        self.assertEqual(
            self.Rate._cleanup_batch(batch_size=2, now=T0), 1)
        self.assertEqual(
            self.Rate._cleanup_batch(batch_size=2, now=T0), 0)
        self.assertEqual(self.Rate.search_count([('key', '=', 'live')]), 1)
        self.assertEqual(
            self.Rate.search_count([('key', 'like', 'expired-%')]), 0)

    def test_cleanup_is_idempotent(self):
        self._consume(
            key='expired', window_seconds=60,
            now=T0 - timedelta(seconds=120))
        self.assertEqual(self.Rate._cleanup_batch(now=T0), 1)
        self.assertEqual(self.Rate._cleanup_batch(now=T0), 0)

    def test_validation_and_internal_guard(self):
        for bucket, key, limit, window_seconds in (
                ('', 'key', 5, 60),
                ('bucket', '', 5, 60),
                ('bucket', 'key', -1, 60),
                ('bucket', 'key', 5, 0),
        ):
            with self.assertRaises(ValidationError):
                self.Rate._consume(
                    bucket, key, limit, window_seconds, now=T0,
                    token=self.TOKEN)
        with self.assertRaises(AccessError):
            self.Rate._consume(
                'bucket', 'key', 5, 60, now=T0, token=None)
        with self.assertRaises(AccessError):
            self.Rate.create({})
        with self.assertRaises(AccessError):
            self.Rate.browse().write({'counter': 0})
        with self.assertRaises(AccessError):
            self.Rate.browse().unlink()

    def test_private_model_is_not_reachable_through_acl(self):
        admin = self.env.ref('base.user_admin')
        with self.assertRaises(AccessError):
            self.Rate.with_user(admin).search([])


class TestApiCleanupCron(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Otp = cls.env['appointment.otp.challenge']
        cls.Session = cls.env['appointment.auth.session']
        cls.Refresh = cls.env['appointment.refresh.token']
        cls.Rate = cls.env['appointment.rate.limit']
        cls.customer = cls.env['res.partner'].create({
            'name': 'Cleanup Customer',
        })
        cls.SESSION_TOKEN = type(cls.Session)._INTERNAL_TOKEN
        cls.OTP_TOKEN = type(cls.Otp)._INTERNAL_TOKEN
        cls.RATE_TOKEN = type(cls.Rate)._INTERNAL_TOKEN
        cls.REFRESH_TOKEN = type(cls.Refresh)._INTERNAL_TOKEN

    def test_cron_is_bounded_and_idempotent(self):
        expired_otps = [
            self.Otp._create_challenge(
                f'+91987654330{index}', '123456',
                now=T0 - timedelta(minutes=10), secret=SECRET,
                token=self.OTP_TOKEN)
            for index in range(3)
        ]
        expired_sessions = []
        for _index in range(2):
            session, _key = self.Session._create_session(
                self.customer, 60, 3600,
                now=T0 - timedelta(minutes=10),
                token=self.SESSION_TOKEN)
            expired_sessions.append(session)
        expired_rates = [
            self.Rate._consume(
                'auth.otp.ip', f'10.0.0.{index}', 5, 60,
                now=T0 - timedelta(minutes=2), token=self.RATE_TOKEN)
            for index in range(3)
        ]
        self.assertTrue(all(
            result['counter'] == 1 for result in expired_rates))

        with patch.object(
                type(self.Otp), 'CLEANUP_BATCH_SIZE', 2), \
                patch.object(
                    type(self.Session), 'CLEANUP_BATCH_SIZE', 2), \
                patch.object(
                    type(self.Rate), 'CLEANUP_BATCH_SIZE', 2):
            self.assertEqual(self.Otp._cron_cleanup_expired(now=T0), 6)
            self.assertEqual(self.Otp._cron_cleanup_expired(now=T0), 2)
            self.assertEqual(self.Otp._cron_cleanup_expired(now=T0), 0)

        self.assertFalse(self.Otp.search([
            ('id', 'in', [record.id for record in expired_otps]),
        ]))

        # Sessions are expired but preserved as audit evidence.
        for session in expired_sessions:
            session.invalidate_recordset()
            self.assertEqual(session.state, 'expired')
            self.assertTrue(session.exists())

        # Expired counters are deleted.
        for index in range(3):
            self.assertEqual(
                self.Rate.search_count([('key', '=', f'10.0.0.{index}')]), 0)

        # Live artifacts created after the backlog is drained are untouched by
        # subsequent runs, including the refresh generation row.
        live_otp = self.Otp._create_challenge(
            '+919876543399', '123456', now=T0, secret=SECRET,
            token=self.OTP_TOKEN)
        live_session, live_key = self.Session._create_session(
            self.customer, 3600, 86400, now=T0,
            token=self.SESSION_TOKEN)
        refresh_token = self.Refresh._issue_initial(
            live_session, live_key, SECRET, now=T0,
            token=self.REFRESH_TOKEN)
        self.assertTrue(refresh_token)
        live_rate = self.Rate._consume(
            'auth.otp.ip', '10.0.0.99', 5, 600, now=T0,
            token=self.RATE_TOKEN)
        self.assertTrue(live_rate['allowed'])

        self.assertEqual(self.Otp._cron_cleanup_expired(now=T0), 0)
        self.assertTrue(live_otp.exists())
        self.assertEqual(live_otp.state, 'pending')
        live_session.invalidate_recordset()
        self.assertEqual(live_session.state, 'active')
        self.assertTrue(self.Refresh.search_count([
            ('session_id', '=', live_session.id),
        ]))
        self.assertEqual(
            self.Rate.search_count([('key', '=', '10.0.0.99')]), 1)

    def test_cron_never_deletes_refresh_replay_data(self):
        session, session_key = self.Session._create_session(
            self.customer, 3600, 86400, now=T0,
            token=self.SESSION_TOKEN)
        self.Refresh._issue_initial(
            session, session_key, SECRET, now=T0,
            token=self.REFRESH_TOKEN)
        self.assertEqual(self.Otp._cron_cleanup_expired(now=T0), 0)
        self.assertEqual(
            self.Refresh.search_count([('session_id', '=', session.id)]), 1)
