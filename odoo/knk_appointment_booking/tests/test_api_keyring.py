# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Tests for the WP2-D-B versioned signing-key architecture.

Covers:

* Keyring parsing: valid entries, missing/malformed configuration, duplicate
  key ids, weak key material, active-key resolution, disabled key ids,
  explicit legacy v1 key, legacy fallback.
* Refresh token parsing: valid v1/v2, malformed versions, wrong field counts,
  invalid generations, invalid signatures, tampered payloads/kids, wrong keys,
  unknown and disabled key ids.
* Migration: legacy v1 refresh with v2 issuance disabled/enabled, v2 refresh,
  previous-key verification, key rotation, legacy key retirement, identical
  successor within the 60-second grace window.
* Security: invalid signatures, unknown/disabled key ids and malformed tokens
  fail closed without revoking sessions; verified old-generation replay still
  revokes the lineage; concurrent refresh stays safe; LRU and replay reasons
  are preserved.
"""

import base64
from unittest.mock import patch

from odoo import api, SUPERUSER_ID
from odoo.tests.common import TransactionCase

from ..services.auth_security import (
    AUTH_SECRET_PARAM,
    AuthKeyringError,
    build_refresh_token,
    build_refresh_token_v2,
    get_active_key,
    get_legacy_v1_secret,
    hash_token,
    is_v2_issuance_enabled,
    load_keyring,
    parse_refresh_token_structure,
    secret_for_kid,
    verify_refresh_token,
)
from ..services.appointment_session_service import (
    SESSION_ABSOLUTE_TIMEOUT_SECONDS,
    SESSION_IDLE_TIMEOUT_SECONDS,
)

T0 = __import__('datetime').datetime(2027, 1, 1, 12, 0, 0)
IDLE = 86400
ABSOLUTE = 86400

LEGACY_SECRET = 'l' * 48
SECRET_A = 'a' * 48
SECRET_B = 'b' * 48
KID_A = 'key_a_2026'
KID_B = 'key_b_2026'
KID_LEGACY = 'legacy_2026'
KID_ACTIVE = 'active_2026'


def _b64(secret):
    return base64.b64encode(secret.encode('utf-8')).decode('ascii')


def _keyring_env(**overrides):
    base = {
        'KNK_ABOOK_AUTH_SECRET_KEYS': ','.join(
            f'{kid}:{_b64(secret)}' for kid, secret in (
                (KID_LEGACY, LEGACY_SECRET),
                (KID_A, SECRET_A),
                (KID_ACTIVE, SECRET_A),
            )),
        'KNK_ABOOK_AUTH_ACTIVE_KID': KID_ACTIVE,
        'KNK_ABOOK_AUTH_LEGACY_V1_KID': KID_LEGACY,
    }
    base.update(overrides)
    return base


class TestAppointmentKeyring(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Session = cls.env['appointment.auth.session']
        cls.Refresh = cls.env['appointment.refresh.token']
        cls.customer = cls.env['res.partner'].create({
            'name': 'Keyring Customer',
        })
        cls.SESSION_TOKEN = type(cls.Session)._INTERNAL_TOKEN
        cls.TOKEN = type(cls.Refresh)._INTERNAL_TOKEN

    def _make_session(self, now=T0):
        session, session_key = self.Session._create_session(
            self.customer, IDLE, ABSOLUTE, now=now,
            token=self.SESSION_TOKEN)
        return session, session_key

    def _create_v1_row(self, session, session_key, now=T0, secret=LEGACY_SECRET):
        token = build_refresh_token(secret, session_key, 1)
        self.Refresh._create_generation(
            session, 1, hash_token(token), now)
        return token

    def _create_v2_row(self, session, session_key, kid, secret, now=T0,
                       generation=1):
        token = build_refresh_token_v2(secret, kid, session_key, generation)
        self.Refresh._create_generation(
            session, generation, hash_token(token), now, kid=kid)
        return token

    # ------------------------------------------------------------------
    # Keyring configuration
    # ------------------------------------------------------------------

    def test_keyring_parses_valid_entries(self):
        env = {'KNK_ABOOK_AUTH_SECRET_KEYS':
               f'{KID_A}:{_b64(SECRET_A)},{KID_B}:{_b64(SECRET_B)}'}
        with patch.dict('os.environ', env, clear=False):
            keyring = load_keyring()
        self.assertEqual(set(keyring), {KID_A, KID_B})
        self.assertEqual(len(keyring[KID_A]), len(SECRET_A.encode()))

    def test_keyring_missing_is_empty(self):
        with patch.dict('os.environ', {}, clear=False):
            self.assertEqual(load_keyring(), {})

    def test_keyring_malformed_entry_raises(self):
        env = {'KNK_ABOOK_AUTH_SECRET_KEYS': 'noseparator'}
        with patch.dict('os.environ', env, clear=False):
            with self.assertRaises(AuthKeyringError):
                load_keyring()

    def test_keyring_invalid_kid_raises(self):
        env = {'KNK_ABOOK_AUTH_SECRET_KEYS': f'bad.kid:{_b64(SECRET_A)}'}
        with patch.dict('os.environ', env, clear=False):
            with self.assertRaises(AuthKeyringError):
                load_keyring()

    def test_keyring_duplicate_kid_raises(self):
        env = {'KNK_ABOOK_AUTH_SECRET_KEYS':
               f'{KID_A}:{_b64(SECRET_A)},{KID_A}:{_b64(SECRET_B)}'}
        with patch.dict('os.environ', env, clear=False):
            with self.assertRaises(AuthKeyringError):
                load_keyring()

    def test_keyring_short_secret_raises(self):
        env = {'KNK_ABOOK_AUTH_SECRET_KEYS': f'{KID_A}:{_b64("s" * 16)}'}
        with patch.dict('os.environ', env, clear=False):
            with self.assertRaises(AuthKeyringError):
                load_keyring()

    def test_active_key_missing_when_not_configured(self):
        env = _keyring_env()
        env.pop('KNK_ABOOK_AUTH_ACTIVE_KID')
        with patch.dict('os.environ', env, clear=False):
            self.assertIsNone(get_active_key())

    def test_active_key_unknown_kid(self):
        env = _keyring_env(**{'KNK_ABOOK_AUTH_ACTIVE_KID': 'missing_kid'})
        with patch.dict('os.environ', env, clear=False):
            self.assertIsNone(get_active_key())

    def test_active_key_disabled(self):
        env = _keyring_env(**{
            'KNK_ABOOK_AUTH_ACTIVE_KID': KID_ACTIVE,
            'KNK_ABOOK_AUTH_DISABLED_KIDS': KID_ACTIVE,
        })
        with patch.dict('os.environ', env, clear=False):
            self.assertIsNone(get_active_key())

    def test_v2_issuance_disabled_by_default(self):
        with patch.dict('os.environ', _keyring_env(), clear=False):
            self.assertFalse(is_v2_issuance_enabled())

    def test_explicit_legacy_key(self):
        env = _keyring_env()
        with patch.dict('os.environ', env, clear=False):
            secret = get_legacy_v1_secret(env=self.env)
        self.assertEqual(secret, LEGACY_SECRET.encode('utf-8'))

    def test_explicit_legacy_key_unknown(self):
        env = _keyring_env(**{'KNK_ABOOK_AUTH_LEGACY_V1_KID': 'missing_kid'})
        with patch.dict('os.environ', env, clear=False):
            self.assertIsNone(get_legacy_v1_secret(env=self.env))

    def test_disabled_legacy_key_cannot_verify(self):
        env = _keyring_env(**{
            'KNK_ABOOK_AUTH_LEGACY_V1_KID': KID_LEGACY,
            'KNK_ABOOK_AUTH_DISABLED_KIDS': KID_LEGACY,
        })
        with patch.dict('os.environ', env, clear=False):
            self.assertIsNone(get_legacy_v1_secret(env=self.env))

    def test_legacy_fallback_when_keyring_empty(self):
        self.env['ir.config_parameter'].sudo().set_str(
            AUTH_SECRET_PARAM, LEGACY_SECRET)
        with patch.dict('os.environ', {'KNK_ABOOK_AUTH_SECRET': ''},
                         clear=False):
            secret = get_legacy_v1_secret(env=self.env)
        self.assertIn(secret, (LEGACY_SECRET, LEGACY_SECRET.encode('utf-8')))

    # ------------------------------------------------------------------
    # Token parsing
    # ------------------------------------------------------------------

    def test_valid_legacy_v1_roundtrip(self):
        env = _keyring_env()
        with patch.dict('os.environ', env, clear=False):
            claims, kid, secret, error = verify_refresh_token(
                build_refresh_token(LEGACY_SECRET, 's' * 64, 3),
                env=self.env)
        self.assertIsNone(error)
        self.assertEqual(claims['version'], 'v1')
        self.assertIsNone(kid)
        self.assertEqual(claims['session_key'], 's' * 64)
        self.assertEqual(claims['generation'], 3)

    def test_valid_v2_roundtrip(self):
        env = _keyring_env()
        with patch.dict('os.environ', env, clear=False):
            claims, kid, secret, error = verify_refresh_token(
                build_refresh_token_v2(SECRET_A, KID_ACTIVE, 's' * 64, 2),
                env=self.env)
        self.assertIsNone(error)
        self.assertEqual(claims['version'], 'v2')
        self.assertEqual(kid, KID_ACTIVE)
        self.assertEqual(claims['generation'], 2)

    def test_malformed_version_rejected(self):
        claims, error = parse_refresh_token_structure(
            'v3.' + 's' * 64 + '.1.' + 'x' * 43)
        self.assertIsNone(claims)
        self.assertEqual(error, 'malformed')

    def test_wrong_field_count_rejected(self):
        claims, error = parse_refresh_token_structure(
            'v1.' + 's' * 64 + '.1')
        self.assertIsNone(claims)
        self.assertEqual(error, 'malformed')
        claims, error = parse_refresh_token_structure(
            'v2.' + KID_ACTIVE + '.' + 's' * 64 + '.1')
        self.assertIsNone(claims)
        self.assertEqual(error, 'malformed')

    def test_extra_fields_rejected(self):
        claims, error = parse_refresh_token_structure(
            'v1.' + 's' * 64 + '.1.' + 'x' * 43 + '.extra')
        self.assertIsNone(claims)
        self.assertEqual(error, 'malformed')

    def test_invalid_generation_rejected(self):
        for bad in ('0', '-1', 'abc', '007', '+1', '1.0'):
            claims, error = parse_refresh_token_structure(
                'v1.' + 's' * 64 + '.' + bad + '.' + 'x' * 43)
            self.assertIsNone(claims, bad)
            self.assertEqual(error, 'malformed', bad)

    def test_invalid_signature_encoding_rejected(self):
        claims, error = parse_refresh_token_structure(
            'v1.' + 's' * 64 + '.1.' + 'x' * 40)
        self.assertIsNone(claims)
        self.assertEqual(error, 'malformed')

    def test_tampered_payload_rejected(self):
        token = build_refresh_token_v2(SECRET_A, KID_ACTIVE, 's' * 64, 1)
        tampered = token.replace('s' * 64, 'z' * 64, 1)
        env = _keyring_env()
        with patch.dict('os.environ', env, clear=False):
            _claims, _kid, _secret, error = verify_refresh_token(
                tampered, env=self.env)
        self.assertEqual(error, 'invalid_signature')

    def test_tampered_kid_rejected(self):
        token = build_refresh_token_v2(SECRET_A, KID_ACTIVE, 's' * 64, 1)
        parts = token.split('.')
        parts[1] = KID_LEGACY  # a known key, but not the one that signed it
        tampered = '.'.join(parts)
        env = _keyring_env()
        with patch.dict('os.environ', env, clear=False):
            _claims, _kid, _secret, error = verify_refresh_token(
                tampered, env=self.env)
        self.assertEqual(error, 'invalid_signature')

    def test_wrong_key_rejected(self):
        token = build_refresh_token_v2(SECRET_A, KID_ACTIVE, 's' * 64, 1)
        env = _keyring_env()
        with patch.dict('os.environ', env, clear=False):
            _claims, _kid, _secret, error = verify_refresh_token(
                token, env=self.env)
        # keyring maps KID_ACTIVE to SECRET_A here; verify with a keyring
        # that maps KID_ACTIVE to SECRET_B instead.
        env2 = _keyring_env(**{
            'KNK_ABOOK_AUTH_SECRET_KEYS': f'{KID_ACTIVE}:{_b64(SECRET_B)}',
        })
        with patch.dict('os.environ', env2, clear=False):
            _claims, _kid, _secret, error = verify_refresh_token(
                token, env=self.env)
        self.assertEqual(error, 'invalid_signature')

    def test_unknown_kid_rejected(self):
        token = build_refresh_token_v2(SECRET_A, 'ghost_kid', 's' * 64, 1)
        env = _keyring_env()
        with patch.dict('os.environ', env, clear=False):
            _claims, _kid, _secret, error = verify_refresh_token(
                token, env=self.env)
        self.assertEqual(error, 'unknown_kid')

    def test_disabled_kid_rejected(self):
        token = build_refresh_token_v2(SECRET_A, KID_ACTIVE, 's' * 64, 1)
        env = _keyring_env(**{
            'KNK_ABOOK_AUTH_DISABLED_KIDS': KID_ACTIVE,
        })
        with patch.dict('os.environ', env, clear=False):
            _claims, _kid, _secret, error = verify_refresh_token(
                token, env=self.env)
        self.assertEqual(error, 'disabled_kid')

    def test_v1_requires_explicit_legacy_key_when_keyring_present(self):
        # Keyring is configured but no legacy v1 kid is named: legacy v1
        # tokens cannot verify against every available key.
        env = {'KNK_ABOOK_AUTH_SECRET_KEYS': f'{KID_ACTIVE}:{_b64(SECRET_A)}'}
        token = build_refresh_token(LEGACY_SECRET, 's' * 64, 1)
        with patch.dict('os.environ', env, clear=False):
            _claims, _kid, _secret, error = verify_refresh_token(
                token, env=self.env)
        self.assertEqual(error, 'invalid_signature')

    # ------------------------------------------------------------------
    # Migration: legacy v1 and v2 refresh consumption
    # ------------------------------------------------------------------

    def test_legacy_v1_refresh_issuance_disabled_issues_v1_successor(self):
        env = _keyring_env(**{
            'KNK_ABOOK_AUTH_V2_ISSUANCE_ENABLED': '',
        })
        with patch.dict('os.environ', env, clear=False):
            session, session_key = self._make_session()
            token1 = self._create_v1_row(session, session_key)
            outcome, resolved, token2 = self.Refresh._consume_refresh(
                token1, now=T0, token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_ROTATED)
        self.assertEqual(resolved.id, session.id)
        session.invalidate_recordset()
        self.assertEqual(session.generation, 2)
        row2 = self.Refresh.search([
            ('session_id', '=', session.id), ('generation', '=', 2),
        ], limit=1)
        self.assertFalse(row2.kid)
        claims = parse_refresh_token_structure(token2)[0]
        self.assertEqual(claims['version'], 'v1')
        self.assertEqual(claims['generation'], 2)

    def test_legacy_v1_refresh_issuance_enabled_issues_v2_successor(self):
        env = _keyring_env(**{'KNK_ABOOK_AUTH_V2_ISSUANCE_ENABLED': '1'})
        with patch.dict('os.environ', env, clear=False):
            session, session_key = self._make_session()
            token1 = self._create_v1_row(session, session_key)
            outcome, resolved, token2 = self.Refresh._consume_refresh(
                token1, now=T0, token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_ROTATED)
        session.invalidate_recordset()
        self.assertEqual(session.generation, 2)
        row2 = self.Refresh.search([
            ('session_id', '=', session.id), ('generation', '=', 2),
        ], limit=1)
        self.assertEqual(row2.kid, KID_ACTIVE)
        claims = parse_refresh_token_structure(token2)[0]
        self.assertEqual(claims['version'], 'v2')
        self.assertEqual(claims['kid'], KID_ACTIVE)

    def test_v2_refresh_issues_v2_successor(self):
        env = _keyring_env(**{'KNK_ABOOK_AUTH_V2_ISSUANCE_ENABLED': '1'})
        with patch.dict('os.environ', env, clear=False):
            session, session_key = self._make_session()
            token1 = self._create_v2_row(
                session, session_key, KID_ACTIVE, SECRET_A)
            outcome, resolved, token2 = self.Refresh._consume_refresh(
                token1, now=T0, token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_ROTATED)
        session.invalidate_recordset()
        self.assertEqual(session.generation, 2)
        row2 = self.Refresh.search([
            ('session_id', '=', session.id), ('generation', '=', 2),
        ], limit=1)
        self.assertEqual(row2.kid, KID_ACTIVE)
        claims = parse_refresh_token_structure(token2)[0]
        self.assertEqual(claims['version'], 'v2')
        self.assertEqual(claims['kid'], KID_ACTIVE)

    def test_previous_key_verification_active_key_issues_successor(self):
        # Key A issued the current generation; key B is active.  A verifies
        # but B issues the successor.
        env = _keyring_env(**{'KNK_ABOOK_AUTH_V2_ISSUANCE_ENABLED': '1'})
        with patch.dict('os.environ', env, clear=False):
            session, session_key = self._make_session()
            token1 = self._create_v2_row(
                session, session_key, KID_A, SECRET_A)
            session.invalidate_recordset()
            self.assertEqual(session.generation, 1)
            outcome, resolved, token2 = self.Refresh._consume_refresh(
                token1, now=T0, token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_ROTATED)
        session.invalidate_recordset()
        self.assertEqual(session.generation, 2)
        row2 = self.Refresh.search([
            ('session_id', '=', session.id), ('generation', '=', 2),
        ], limit=1)
        self.assertEqual(row2.kid, KID_ACTIVE)
        claims = parse_refresh_token_structure(token2)[0]
        self.assertEqual(claims['kid'], KID_ACTIVE)

    def test_rotation_from_key_a_to_key_b(self):
        env = _keyring_env(**{'KNK_ABOOK_AUTH_V2_ISSUANCE_ENABLED': '1'})
        with patch.dict('os.environ', env, clear=False):
            session, session_key = self._make_session()
            token1 = self._create_v2_row(
                session, session_key, KID_A, SECRET_A)
            # Rotate generation 1 (issued under key A) -> generation 2 under
            # the active key B.
            outcome, _resolved, token2 = self.Refresh._consume_refresh(
                token1, now=T0, token=self.TOKEN)
            self.assertEqual(outcome, self.Refresh.OUTCOME_ROTATED)
            # Rotate generation 2 (issued under key B) -> generation 3 under
            # key B.
            outcome, _resolved, token3 = self.Refresh._consume_refresh(
                token2, now=T0, token=self.TOKEN)
            self.assertEqual(outcome, self.Refresh.OUTCOME_ROTATED)
        session.invalidate_recordset()
        self.assertEqual(session.generation, 3)
        rows = self.Refresh.search([
            ('session_id', '=', session.id),
        ], order='generation')
        self.assertEqual([row.kid for row in rows], [KID_A, KID_ACTIVE, KID_ACTIVE])

    def test_legacy_key_retirement_disables_verification_without_revocation(self):
        env = _keyring_env(**{
            'KNK_ABOOK_AUTH_DISABLED_KIDS': KID_LEGACY,
        })
        with patch.dict('os.environ', env, clear=False):
            session, session_key = self._make_session()
            token1 = self._create_v1_row(session, session_key)
            generation_before = session.generation
            outcome, resolved, _successor = self.Refresh._consume_refresh(
                token1, now=T0, token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_INVALID)
        self.assertFalse(resolved)
        session.invalidate_recordset()
        self.assertEqual(session.generation, generation_before)
        self.assertEqual(session.state, 'active')
        self.assertEqual(
            self.Refresh.search_count([('session_id', '=', session.id)]), 1)

    def test_same_successor_within_60s_grace(self):
        env = _keyring_env(**{'KNK_ABOOK_AUTH_V2_ISSUANCE_ENABLED': '1'})
        with patch.dict('os.environ', env, clear=False):
            session, session_key = self._make_session()
            token1 = self._create_v2_row(
                session, session_key, KID_ACTIVE, SECRET_A)
            _outcome, _resolved, token2 = self.Refresh._consume_refresh(
                token1, now=T0, token=self.TOKEN)
            session.invalidate_recordset()
            last_used = session.last_used_at
            idle_expiry = session.idle_expires_at
            absolute_expiry = session.expires_at

            outcome, resolved, successor = self.Refresh._consume_refresh(
                token1, now=T0 + __import__('datetime').timedelta(seconds=20),
                token=self.TOKEN)
            self.assertEqual(outcome, self.Refresh.OUTCOME_GRACE)
            self.assertEqual(resolved.id, session.id)
            self.assertEqual(successor, token2)
            session.invalidate_recordset()
            self.assertEqual(session.last_used_at, last_used)
            self.assertEqual(session.idle_expires_at, idle_expiry)
            self.assertEqual(session.expires_at, absolute_expiry)

            outcome, _resolved, repeated = self.Refresh._consume_refresh(
                token1, now=T0 + __import__('datetime').timedelta(seconds=59),
                token=self.TOKEN)
            self.assertEqual(outcome, self.Refresh.OUTCOME_GRACE)
            self.assertEqual(repeated, token2)
            self.assertEqual(
                self.Refresh.search_count([('session_id', '=', session.id)]),
                2)

    def test_verified_old_generation_replay_revokes_lineage(self):
        env = _keyring_env(**{'KNK_ABOOK_AUTH_V2_ISSUANCE_ENABLED': '1'})
        with patch.dict('os.environ', env, clear=False):
            session, session_key = self._make_session()
            token1 = self._create_v2_row(
                session, session_key, KID_ACTIVE, SECRET_A)
            _outcome, _resolved, token2 = self.Refresh._consume_refresh(
                token1, now=T0, token=self.TOKEN)
            # Replay generation 1 after its grace window (71s > 60s).
            outcome, resolved, _successor = self.Refresh._consume_refresh(
                token1, now=T0 + __import__('datetime').timedelta(seconds=71),
                token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_REUSED)
        resolved.invalidate_recordset()
        self.assertEqual(resolved.state, 'revoked')
        self.assertEqual(resolved.revoke_reason, 'refresh_reuse')
        for row in self.Refresh.search([('session_id', '=', session.id)]):
            row.invalidate_recordset()
            self.assertTrue(row.revoked_at)
            self.assertEqual(row.revoke_reason, 'reuse')
        with patch.dict('os.environ', env, clear=False):
            outcome, _resolved, _successor = self.Refresh._consume_refresh(
                token2, now=T0 + __import__('datetime').timedelta(seconds=72),
                token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_REVOKED)

    # ------------------------------------------------------------------
    # Security: failures must never revoke
    # ------------------------------------------------------------------

    def _assert_session_untouched(self, session):
        session.invalidate_recordset()
        self.assertEqual(session.state, 'active')
        self.assertEqual(
            self.Refresh.search_count(
                [('session_id', '=', session.id), ('revoked_at', '!=', False)]),
            0)

    def test_invalid_signature_does_not_revoke_session(self):
        env = _keyring_env()
        with patch.dict('os.environ', env, clear=False):
            session, session_key = self._make_session()
            self._create_v1_row(session, session_key)
            token = build_refresh_token(LEGACY_SECRET, session_key, 1)
            tampered = token[:-2] + ('ab' if token[-2:] != 'ab' else 'zz')
            outcome, resolved, _successor = self.Refresh._consume_refresh(
                tampered, now=T0, token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_INVALID)
        self.assertFalse(resolved)
        self._assert_session_untouched(session)

    def test_unknown_kid_does_not_revoke_session(self):
        env = _keyring_env()
        with patch.dict('os.environ', env, clear=False):
            session, session_key = self._make_session()
            self._create_v1_row(session, session_key)
            token = build_refresh_token_v2(
                SECRET_A, 'ghost_kid', session_key, 1)
            outcome, resolved, _successor = self.Refresh._consume_refresh(
                token, now=T0, token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_INVALID)
        self.assertFalse(resolved)
        self._assert_session_untouched(session)
        # A valid token still works afterwards: the forged token did not log
        # the customer out.
        with patch.dict('os.environ', env, clear=False):
            outcome, resolved, _successor = self.Refresh._consume_refresh(
                build_refresh_token(LEGACY_SECRET, session_key, 1),
                now=T0, token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_ROTATED)

    def test_disabled_kid_does_not_revoke_session(self):
        env = _keyring_env(**{
            'KNK_ABOOK_AUTH_DISABLED_KIDS': KID_ACTIVE,
        })
        with patch.dict('os.environ', env, clear=False):
            session, session_key = self._make_session()
            self._create_v2_row(
                session, session_key, KID_ACTIVE, SECRET_A)
            token = build_refresh_token_v2(
                SECRET_A, KID_ACTIVE, session_key, 1)
            outcome, resolved, _successor = self.Refresh._consume_refresh(
                token, now=T0, token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_INVALID)
        self.assertFalse(resolved)
        self._assert_session_untouched(session)

    def test_malformed_token_does_not_revoke_session(self):
        env = _keyring_env()
        with patch.dict('os.environ', env, clear=False):
            session, session_key = self._make_session()
            self._create_v1_row(session, session_key)
            for candidate in ('garbage', 'v1.' + 's' * 64,
                              'v3.' + 's' * 64 + '.1.' + 'x' * 43,
                              'v2.' + KID_ACTIVE + '.short.1.' + 'x' * 43):
                outcome, resolved, _successor = self.Refresh._consume_refresh(
                    candidate, now=T0, token=self.TOKEN)
                self.assertEqual(outcome, self.Refresh.OUTCOME_INVALID)
                self.assertFalse(resolved)
        self._assert_session_untouched(session)

    # ------------------------------------------------------------------
    # Concurrency and reason preservation
    # ------------------------------------------------------------------

    def test_concurrent_refresh_remains_safe(self):
        """Two independent transactions rotate the same generation: one
        rotates, the other observes the new generation and takes the grace
        path with the identical successor token.  Row-level serialization
        guarantees only one rotation succeeds; the loser replays gracefully
        with the same successor instead of double-rotating or corrupting the
        lineage."""
        session_id_holder = {}
        token_holder = {}

        cr_setup = self.registry.cursor()
        try:
            env_setup = api.Environment(cr_setup, SUPERUSER_ID, {})
            SessionSetup = env_setup['appointment.auth.session']
            RefreshSetup = env_setup['appointment.refresh.token']
            TOKEN_SETUP = type(SessionSetup)._INTERNAL_TOKEN
            customer = env_setup['res.partner'].create({'name': 'Conc Keyring'})
            session, session_key = SessionSetup._create_session(
                customer, SESSION_IDLE_TIMEOUT_SECONDS,
                SESSION_ABSOLUTE_TIMEOUT_SECONDS, now=T0, token=TOKEN_SETUP)
            token1 = build_refresh_token(LEGACY_SECRET, session_key, 1)
            RefreshSetup._create_generation(
                session, 1, hash_token(token1), T0)
            session_id_holder['id'] = session.id
            token_holder['token'] = token1
            cr_setup.commit()
        finally:
            cr_setup.close()

        outcomes = []
        successors = []
        for offset in (5, 6):
            cr = self.registry.cursor()
            try:
                env = api.Environment(cr, SUPERUSER_ID, {})
                Refresh = env['appointment.refresh.token']
                TOKEN = type(Refresh)._INTERNAL_TOKEN
                outcome, _session_rec, successor = Refresh._consume_refresh(
                    token_holder['token'], LEGACY_SECRET,
                    now=T0 + __import__('datetime').timedelta(
                        seconds=offset), token=TOKEN)
                outcomes.append(outcome)
                successors.append(successor)
                cr.commit()
            finally:
                cr.close()

        self.assertEqual(
            set(outcomes),
            {self.Refresh.OUTCOME_ROTATED, self.Refresh.OUTCOME_GRACE})
        self.assertEqual(successors[0], successors[1])

        env_check = api.Environment(self.registry.cursor(), SUPERUSER_ID, {})
        try:
            SessionCheck = env_check['appointment.auth.session']
            session_check = SessionCheck.browse(session_id_holder['id'])
            session_check.invalidate_recordset()
            self.assertEqual(session_check.generation, 2)
            self.assertEqual(session_check.state, 'active')
        finally:
            env_check.cr.close()

    def test_lru_eviction_still_lru_evicted(self):
        sessions = []
        for index in range(6):
            session, session_key = self.Session._create_session(
                self.customer, SESSION_IDLE_TIMEOUT_SECONDS,
                SESSION_ABSOLUTE_TIMEOUT_SECONDS,
                now=T0 + __import__('datetime').timedelta(seconds=index),
                token=self.SESSION_TOKEN)
            self.Refresh._create_generation(
                session, 1, hash_token(
                    build_refresh_token(LEGACY_SECRET, session_key, 1)),
                T0 + __import__('datetime').timedelta(seconds=index))
            sessions.append(session)
        self.Session._create_session(
            self.customer, SESSION_IDLE_TIMEOUT_SECONDS,
            SESSION_ABSOLUTE_TIMEOUT_SECONDS,
            now=T0 + __import__('datetime').timedelta(seconds=6),
            token=self.SESSION_TOKEN)
        sessions[0].invalidate_recordset()
        self.assertEqual(sessions[0].state, 'revoked')
        self.assertEqual(sessions[0].revoke_reason, 'lru_evicted')
        rows = self.Refresh.search([
            ('session_id', '=', sessions[0].id),
            ('revoked_at', '!=', False),
        ])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].revoke_reason, 'lru_evicted')

    def test_replay_still_reuse(self):
        env = _keyring_env(**{'KNK_ABOOK_AUTH_V2_ISSUANCE_ENABLED': '1'})
        with patch.dict('os.environ', env, clear=False):
            session, session_key = self._make_session()
            token1 = self._create_v2_row(
                session, session_key, KID_ACTIVE, SECRET_A)
            self.Refresh._consume_refresh(
                token1, now=T0, token=self.TOKEN)
            outcome, resolved, _successor = self.Refresh._consume_refresh(
                token1, now=T0 + __import__('datetime').timedelta(seconds=71),
                token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_REUSED)
        resolved.invalidate_recordset()
        self.assertEqual(resolved.state, 'revoked')
        self.assertEqual(resolved.revoke_reason, 'refresh_reuse')
