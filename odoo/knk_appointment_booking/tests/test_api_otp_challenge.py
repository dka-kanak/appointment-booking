# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Focused tests for the private OTP challenge model."""

from datetime import datetime, timedelta

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase


T0 = datetime(2027, 1, 1, 12, 0, 0)
SECRET = 'o' * 48
MOBILE = '+919876543210'


class TestAppointmentOtpChallenge(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Otp = cls.env['appointment.otp.challenge']
        cls.customer = cls.env['res.partner'].create({
            'name': 'OTP Customer',
        })
        cls.TOKEN = type(cls.Otp)._INTERNAL_TOKEN

    def _create(self, mobile=MOBILE, code='123456', now=T0, **kwargs):
        return self.Otp._create_challenge(
            mobile, code, now=now, secret=SECRET, token=self.TOKEN, **kwargs)

    def test_create_hashes_code_and_supersedes_previous_challenge(self):
        first = self._create(now=T0)
        self.assertEqual(first.state, 'pending')
        self.assertEqual(len(first.code_hash), 64)
        self.assertNotEqual(first.code_hash, '123456')
        self.assertNotIn('123456', first.code_hash)
        self.assertEqual(first.attempt_count, 0)
        self.assertEqual(first.max_attempts, 5)
        self.assertEqual(first.expires_at, T0 + timedelta(seconds=300))

        second = self._create(now=T0 + timedelta(seconds=1))
        first.invalidate_recordset()
        self.assertEqual(first.state, 'superseded')
        self.assertEqual(second.state, 'pending')
        self.assertEqual(
            first._check_code('123456', now=T0 + timedelta(seconds=2),
                              secret=SECRET, token=self.TOKEN),
            self.Otp.CHECK_INVALID)

    def test_wrong_codes_consume_attempts_and_sixth_is_rejected(self):
        challenge = self._create(now=T0)
        for attempt in range(5):
            self.assertEqual(
                challenge._check_code(
                    '000000', now=T0 + timedelta(seconds=attempt),
                    secret=SECRET, token=self.TOKEN),
                self.Otp.CHECK_INVALID)
        challenge.invalidate_recordset()
        self.assertEqual(challenge.attempt_count, 5)
        self.assertEqual(challenge.state, 'pending')

        self.assertEqual(
            challenge._check_code(
                '000000', now=T0 + timedelta(seconds=6),
                secret=SECRET, token=self.TOKEN),
            self.Otp.CHECK_ATTEMPTS)
        challenge.invalidate_recordset()
        self.assertEqual(challenge.state, 'locked')
        # Even the correct code can no longer resurrect a locked challenge.
        self.assertEqual(
            challenge._check_code(
                '123456', now=T0 + timedelta(seconds=7),
                secret=SECRET, token=self.TOKEN),
            self.Otp.CHECK_ATTEMPTS)

    def test_correct_code_is_single_use(self):
        challenge = self._create(now=T0)
        self.assertEqual(
            challenge._check_code(
                '000000', now=T0 + timedelta(seconds=1),
                secret=SECRET, token=self.TOKEN),
            self.Otp.CHECK_INVALID)
        verified_at = T0 + timedelta(seconds=2)
        self.assertEqual(
            challenge._check_code(
                '123456', now=verified_at,
                secret=SECRET, token=self.TOKEN),
            self.Otp.CHECK_OK)
        challenge.invalidate_recordset()
        self.assertEqual(challenge.state, 'consumed')
        self.assertEqual(challenge.consumed_at, verified_at)
        self.assertEqual(
            challenge._check_code(
                '123456', now=T0 + timedelta(seconds=3),
                secret=SECRET, token=self.TOKEN),
            self.Otp.CHECK_CONSUMED)

    def test_expired_code_is_rejected_at_boundary(self):
        challenge = self._create(now=T0)
        expires_at = challenge.expires_at
        self.assertEqual(
            challenge._check_code(
                '123456', now=expires_at,
                secret=SECRET, token=self.TOKEN),
            self.Otp.CHECK_EXPIRED)
        challenge.invalidate_recordset()
        self.assertEqual(challenge.state, 'expired')
        self.assertEqual(
            challenge._check_code(
                '123456', now=expires_at + timedelta(seconds=1),
                secret=SECRET, token=self.TOKEN),
            self.Otp.CHECK_EXPIRED)

    def test_hash_is_bound_to_mobile_and_customer_is_server_resolved(self):
        first = self._create(mobile=MOBILE, customer=self.customer)
        second = self._create(mobile='+919876543211')
        self.assertEqual(first.customer_id, self.customer)
        self.assertFalse(second.customer_id)
        self.assertNotEqual(first.code_hash, second.code_hash)

        with self.assertRaises(ValidationError):
            self._create(customer='not-a-partner')
        with self.assertRaises(ValidationError):
            self._create(customer=self.env['res.partner'].browse(999999))

    def test_generic_orm_mutation_and_wrong_token_are_rejected(self):
        with self.assertRaises(AccessError):
            self.Otp.create({})
        with self.assertRaises(AccessError):
            self.Otp.browse().write({'state': 'consumed'})
        with self.assertRaises(AccessError):
            self.Otp.browse().unlink()
        with self.assertRaises(AccessError):
            self.Otp._create_challenge(
                MOBILE, '123456', now=T0, secret=SECRET)
        with self.assertRaises(AccessError):
            self.Otp._invalidate_pending(MOBILE, now=T0)
        challenge = self._create(now=T0)
        with self.assertRaises(AccessError):
            challenge._check_code('123456', now=T0, secret=SECRET)
        with self.assertRaises(AccessError):
            challenge._write_internal({'state': 'locked'})

    def test_expired_challenge_is_deleted_in_bounded_idempotent_batches(self):
        expired = [
            self._create(
                mobile=f'+91987654320{index}',
                now=T0 - timedelta(minutes=10))
            for index in range(3)
        ]
        live = self._create(
            mobile='+919876543299', now=T0)
        deleted = self.Otp._cleanup_batch(batch_size=2, now=T0)
        self.assertEqual(deleted, 2)
        remaining = self.Otp.search([
            ('id', 'in', [record.id for record in expired]),
        ])
        self.assertEqual(len(remaining), 1)
        self.assertEqual(self.Otp._cleanup_batch(batch_size=2, now=T0), 1)
        self.assertEqual(self.Otp._cleanup_batch(batch_size=2, now=T0), 0)
        self.assertTrue(live.exists())
        self.assertEqual(live.state, 'pending')
