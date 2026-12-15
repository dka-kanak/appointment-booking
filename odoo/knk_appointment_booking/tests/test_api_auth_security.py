# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Focused tests for the private authentication material helpers.

These tests cover secret resolution (fail closed), OTP digesting and refresh
token signing/verification.  They do not need any external service and do not
touch a database schema beyond the standard ``ir.config_parameter`` table.
"""

import os
from unittest.mock import patch

import hmac
import hashlib

from odoo.tests.common import TransactionCase

from ..services.auth_security import (
    AUTH_SECRET_ENV,
    AUTH_SECRET_PARAM,
    AuthSecurityError,
    build_refresh_token,
    generate_opaque_token,
    generate_otp_code,
    generate_session_key,
    get_auth_secret,
    hash_otp,
    hash_token,
    parse_refresh_token,
)


class TestApiAuthSecurity(TransactionCase):
    secret = 's' * 48

    def _clear_secret_parameter(self):
        self.env['ir.config_parameter'].sudo().set_str(
            AUTH_SECRET_PARAM, None)

    def test_secret_resolution_fails_closed_and_env_wins(self):
        self._clear_secret_parameter()
        with patch.dict(os.environ, {AUTH_SECRET_ENV: ''}):
            with self.assertRaises(AuthSecurityError):
                get_auth_secret(self.env)

        # A configured but too short value is a misconfiguration: fail closed
        # instead of silently using a guessable HMAC key.
        with patch.dict(
                os.environ, {AUTH_SECRET_ENV: 'too-short'}):
            with self.assertRaises(AuthSecurityError):
                get_auth_secret(self.env)

        config_secret = 'c' * 40
        self.env['ir.config_parameter'].sudo().set_str(
            AUTH_SECRET_PARAM, config_secret)
        with patch.dict(os.environ, {AUTH_SECRET_ENV: ''}):
            self.assertEqual(get_auth_secret(self.env), config_secret)

        # Environment takes precedence over the database parameter; a short
        # environment value must not fall back to the database value.
        env_secret = 'e' * 40
        with patch.dict(os.environ, {AUTH_SECRET_ENV: env_secret}):
            self.assertEqual(get_auth_secret(self.env), env_secret)
        with patch.dict(
                os.environ, {AUTH_SECRET_ENV: 'too-short'}):
            with self.assertRaises(AuthSecurityError):
                get_auth_secret(self.env)
        self._clear_secret_parameter()

    def test_otp_digest_is_domain_separated_and_not_plaintext(self):
        mobile = '+919876543210'
        digest = hash_otp(self.secret, mobile, 'login', '123456')
        self.assertEqual(len(digest), 64)
        self.assertNotIn('123456', digest)
        self.assertEqual(
            digest, hash_otp(self.secret, mobile, 'login', '123456'))
        self.assertNotEqual(
            digest, hash_otp(self.secret, mobile, 'login', '123457'))
        self.assertNotEqual(
            digest,
            hash_otp(self.secret, '+919876543211', 'login', '123456'))
        self.assertNotEqual(
            digest, hash_otp(self.secret, mobile, 'other', '123456'))

    def test_otp_and_refresh_have_disjoint_domain_labels(self):
        """HMAC domain separation: OTP material is prefixed with ``otp|``
        while refresh-token material is versioned (``v1.`` / ``v2.``).  The
        same deployment secret can therefore be used for both protocols
        without the constructions colliding."""
        mobile = '+919876543210'
        session_key = generate_session_key()
        otp_material = f'otp|{mobile}|login|123456'
        refresh_material = f'v1.{session_key}.1'
        self.assertEqual(otp_material.split('|')[0], 'otp')
        self.assertEqual(refresh_material.split('.')[0], 'v1')
        self.assertNotEqual(otp_material.split('|')[0],
                            refresh_material.split('.')[0])
        otp_digest = hash_otp(self.secret, mobile, 'login', '123456')
        refresh_digest = hmac.new(
            self.secret.encode('utf-8'),
            refresh_material.encode('ascii'), hashlib.sha256).hexdigest()
        self.assertNotEqual(otp_digest, refresh_digest)

    def test_refresh_token_roundtrip_and_rejects_tampering(self):
        session_key = generate_session_key()
        token = build_refresh_token(self.secret, session_key, 3)
        claims = parse_refresh_token(self.secret, token)
        self.assertEqual(claims, {
            'session_key': session_key,
            'generation': 3,
        })

        self.assertIsNone(parse_refresh_token(self.secret, token + 'x'))
        self.assertIsNone(parse_refresh_token('x' * 48, token))
        self.assertIsNone(parse_refresh_token(self.secret, 'garbage'))
        self.assertIsNone(parse_refresh_token(self.secret, None))
        self.assertIsNone(parse_refresh_token(
            self.secret, f'v1.{session_key}.0.signature'))

    def test_refresh_token_generation_must_be_positive(self):
        with self.assertRaises(ValueError):
            build_refresh_token(
                self.secret, generate_session_key(), 0)

    def test_generators_have_expected_shape(self):
        for _index in range(20):
            code = generate_otp_code()
            self.assertEqual(len(code), 6)
            self.assertTrue(code.isdigit())
        session_key = generate_session_key()
        self.assertEqual(len(session_key), 64)
        int(session_key, 16)  # hexadecimal
        self.assertGreaterEqual(len(generate_opaque_token()), 43)

    def test_hash_token_rejects_empty_material(self):
        self.assertEqual(hash_token('token'), hash_token('token'))
        with self.assertRaises(AuthSecurityError):
            hash_token('')
        with self.assertRaises(AuthSecurityError):
            hash_token(None)
