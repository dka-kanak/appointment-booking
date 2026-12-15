# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Focused tests for refresh-token generations, grace replay and lineage."""

from datetime import datetime, timedelta

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase

from ..services.auth_security import (
    build_refresh_token,
    generate_session_key,
    parse_refresh_token,
)


T0 = datetime(2027, 1, 1, 12, 0, 0)
SECRET = 'r' * 48
IDLE = 86400
ABSOLUTE = 86400


class TestAppointmentRefreshToken(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Session = cls.env['appointment.auth.session']
        cls.Refresh = cls.env['appointment.refresh.token']
        cls.customer = cls.env['res.partner'].create({
            'name': 'Refresh Customer',
        })
        cls.SESSION_TOKEN = type(cls.Session)._INTERNAL_TOKEN
        cls.TOKEN = type(cls.Refresh)._INTERNAL_TOKEN

    def _start(self, now=T0, idle=IDLE, absolute=ABSOLUTE, customer=None):
        session, session_key = self.Session._create_session(
            customer or self.customer, idle, absolute, now=now,
            token=self.SESSION_TOKEN)
        refresh_token = self.Refresh._issue_initial(
            session, session_key, SECRET, now=now, token=self.TOKEN)
        return session, session_key, refresh_token

    def _row(self, session, generation):
        return self.Refresh.search([
            ('session_id', '=', session.id),
            ('generation', '=', generation),
        ], limit=1)

    def test_initial_generation_and_current_rotation(self):
        session, session_key, token1 = self._start()
        claims = parse_refresh_token(SECRET, token1)
        self.assertEqual(claims['generation'], 1)
        self.assertEqual(claims['session_key'], session_key)
        self.assertEqual(len(self._row(session, 1)), 1)

        outcome, resolved, token2 = self.Refresh._consume_refresh(
            token1, SECRET, now=T0 + timedelta(seconds=10), token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_ROTATED)
        self.assertEqual(resolved.id, session.id)
        self.assertTrue(token2)
        self.assertNotEqual(token1, token2)
        self.assertEqual(parse_refresh_token(SECRET, token2)['generation'], 2)

        session.invalidate_recordset()
        self.assertEqual(session.generation, 2)
        row1 = self._row(session, 1)
        row2 = self._row(session, 2)
        self.assertEqual(
            row1.grace_until, T0 + timedelta(seconds=70))
        self.assertFalse(row1.revoked_at)
        self.assertEqual(row2.generation, 2)
        self.assertEqual(
            self.Refresh.search_count([('session_id', '=', session.id)]), 2)

    def test_grace_replay_returns_same_successor_without_extension(self):
        session, _key, token1 = self._start()
        _outcome, _resolved, token2 = self.Refresh._consume_refresh(
            token1, SECRET, now=T0 + timedelta(seconds=10), token=self.TOKEN)
        session.invalidate_recordset()
        last_used = session.last_used_at
        idle_expiry = session.idle_expires_at
        absolute_expiry = session.expires_at

        outcome, resolved, successor = self.Refresh._consume_refresh(
            token1, SECRET, now=T0 + timedelta(seconds=20), token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_GRACE)
        self.assertEqual(resolved.id, session.id)
        self.assertEqual(successor, token2)
        session.invalidate_recordset()
        self.assertEqual(session.generation, 2)
        self.assertEqual(session.last_used_at, last_used)
        self.assertEqual(session.idle_expires_at, idle_expiry)
        self.assertEqual(session.expires_at, absolute_expiry)

        outcome, _resolved, repeated = self.Refresh._consume_refresh(
            token1, SECRET, now=T0 + timedelta(seconds=69), token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_GRACE)
        self.assertEqual(repeated, token2)
        session.invalidate_recordset()
        self.assertEqual(session.last_used_at, last_used)
        self.assertEqual(session.idle_expires_at, idle_expiry)
        self.assertEqual(
            self.Refresh.search_count([('session_id', '=', session.id)]), 2)

    def test_previous_generation_after_grace_revokes_lineage(self):
        session, _key, token1 = self._start()
        _outcome, _resolved, token2 = self.Refresh._consume_refresh(
            token1, SECRET, now=T0 + timedelta(seconds=10), token=self.TOKEN)

        outcome, resolved, successor = self.Refresh._consume_refresh(
            token1, SECRET, now=T0 + timedelta(seconds=71), token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_REUSED)
        self.assertIsNone(successor)
        resolved.invalidate_recordset()
        self.assertEqual(resolved.state, 'revoked')
        self.assertEqual(resolved.revoke_reason, 'refresh_reuse')
        for generation in (1, 2):
            row = self._row(session, generation)
            row.invalidate_recordset()
            self.assertTrue(row.revoked_at)
            self.assertEqual(row.revoke_reason, 'reuse')

        outcome, _resolved, successor = self.Refresh._consume_refresh(
            token2, SECRET, now=T0 + timedelta(seconds=72), token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_REVOKED)
        self.assertIsNone(successor)

    def test_current_minus_two_reuse_revokes_lineage(self):
        session, _key, token1 = self._start()
        _outcome, _resolved, token2 = self.Refresh._consume_refresh(
            token1, SECRET, now=T0 + timedelta(seconds=1), token=self.TOKEN)
        _outcome, _resolved, _token3 = self.Refresh._consume_refresh(
            token2, SECRET, now=T0 + timedelta(seconds=2), token=self.TOKEN)
        session.invalidate_recordset()
        self.assertEqual(session.generation, 3)

        # Generation 1 is current - 2, so even though its grace window would
        # still be open it is a lineage anomaly.
        outcome, resolved, successor = self.Refresh._consume_refresh(
            token1, SECRET, now=T0 + timedelta(seconds=3), token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_REUSED)
        self.assertIsNone(successor)
        resolved.invalidate_recordset()
        self.assertEqual(resolved.state, 'revoked')
        self.assertEqual(resolved.revoke_reason, 'refresh_reuse')

    def test_expired_session_and_revoked_session_outcomes(self):
        session, _key, token = self._start(idle=30, absolute=30)
        outcome, _resolved, successor = self.Refresh._consume_refresh(
            token, SECRET, now=T0 + timedelta(seconds=31), token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_EXPIRED)
        self.assertIsNone(successor)

        session, _key, token = self._start()
        session._revoke(
            'logout', now=T0 + timedelta(seconds=1),
            token=self.SESSION_TOKEN)
        outcome, _resolved, successor = self.Refresh._consume_refresh(
            token, SECRET, now=T0 + timedelta(seconds=2), token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_REVOKED)
        self.assertIsNone(successor)

    def test_invalid_tokens_never_rotate(self):
        session, _key, token = self._start()
        for candidate, secret in (
                (token + 'x', SECRET),
                (token, 'x' * 48),
                (build_refresh_token(
                    SECRET, generate_session_key(), 1), SECRET),
                ('garbage', SECRET),
        ):
            outcome, resolved, successor = self.Refresh._consume_refresh(
                candidate, secret, now=T0 + timedelta(seconds=5),
                token=self.TOKEN)
            self.assertEqual(outcome, self.Refresh.OUTCOME_INVALID)
            self.assertFalse(resolved)
            self.assertIsNone(successor)
        session.invalidate_recordset()
        self.assertEqual(session.generation, 1)
        self.assertEqual(session.state, 'active')

    def test_tokens_are_bound_to_their_session(self):
        session_a, _key_a, token_a = self._start()
        session_b, _key_b, token_b = self._start()
        outcome, resolved, _successor = self.Refresh._consume_refresh(
            token_a, SECRET, now=T0 + timedelta(seconds=1), token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_ROTATED)
        self.assertEqual(resolved.id, session_a.id)
        session_b.invalidate_recordset()
        self.assertEqual(session_b.generation, 1)
        outcome, _resolved, _successor = self.Refresh._consume_refresh(
            token_b, SECRET, now=T0 + timedelta(seconds=2), token=self.TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_ROTATED)

    def test_generic_orm_mutation_and_wrong_token_are_rejected(self):
        with self.assertRaises(AccessError):
            self.Refresh.create({})
        with self.assertRaises(AccessError):
            self.Refresh.browse().write({'revoked_at': T0})
        with self.assertRaises(AccessError):
            self.Refresh.browse().unlink()
        session, session_key, token = self._start()
        with self.assertRaises(AccessError):
            self.Refresh._consume_refresh(token, SECRET)
        with self.assertRaises(AccessError):
            self.Refresh._issue_initial(session, session_key, SECRET)
        with self.assertRaises(ValidationError):
            self.Refresh._issue_initial(
                session, generate_session_key(), SECRET, token=self.TOKEN)
        with self.assertRaises(ValidationError):
            self.Refresh._issue_initial(
                session, session_key, SECRET, token=self.TOKEN)

    def test_private_model_is_not_reachable_through_acl(self):
        admin = self.env.ref('base.user_admin')
        with self.assertRaises(AccessError):
            self.Refresh.with_user(admin).search([])
