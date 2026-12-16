# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Tests for WP2-F: authentication lineage and audit-history preservation.

Covers:

* Customer deletion is blocked while authentication sessions reference the
  customer (SQL-level ``ondelete='restrict'`` on ``session.customer_id``).
* Session deletion is blocked while refresh-token lineage references the
  session (``ondelete='restrict'`` on ``refresh_token.session_id``).
* Revoked sessions remain auditable (row preserved with reason).
* LRU eviction and refresh replay continue to work with the new FK policies.
* Concurrency: customer deletion competing with refresh/session activity
  cannot destroy authentication audit evidence.
"""

from datetime import datetime, timedelta

from odoo import api, SUPERUSER_ID
from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase

from ..services.appointment_session_service import (
    SESSION_ABSOLUTE_TIMEOUT_SECONDS,
    SESSION_IDLE_TIMEOUT_SECONDS,
)
from ..services.auth_security import build_refresh_token, generate_session_key

T0 = datetime(2027, 1, 1, 12, 0, 0)
IDLE = SESSION_IDLE_TIMEOUT_SECONDS
ABSOLUTE = SESSION_ABSOLUTE_TIMEOUT_SECONDS
SECRET = 'r' * 48


class TestAppointmentAuthLineage(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Session = cls.env['appointment.auth.session']
        cls.Refresh = cls.env['appointment.refresh.token']
        cls.customer = cls.env['res.partner'].create({
            'name': 'Lineage Customer',
        })
        cls.SESSION_TOKEN = type(cls.Session)._INTERNAL_TOKEN
        cls.REFRESH_TOKEN = type(cls.Refresh)._INTERNAL_TOKEN

    def _start_session_with_lineage(self, now=T0):
        session, session_key = self.Session._create_session(
            self.customer, IDLE, ABSOLUTE, now=now,
            token=self.SESSION_TOKEN)
        refresh_token = self.Refresh._issue_initial(
            session, session_key, SECRET, now=now, token=self.REFRESH_TOKEN)
        return session, session_key, refresh_token

    # ------------------------------------------------------------------
    # A. Customer deletion protection
    # ------------------------------------------------------------------

    def test_customer_deletion_blocked_while_sessions_exist(self):
        session, _key, _token = self._start_session_with_lineage()
        session.invalidate_recordset()
        self.assertEqual(session.state, 'active')
        session_id = session.id
        with self.assertRaises(Exception):
            self.customer.unlink()
        # The session row must still exist and be untouched.
        session.invalidate_recordset()
        self.assertTrue(session.exists())
        self.assertEqual(session.id, session_id)
        self.assertEqual(session.state, 'active')
        self.assertFalse(session.revoked_at)

    def test_customer_without_sessions_can_be_deleted(self):
        other = self.env['res.partner'].create({
            'name': 'No Session Customer',
        })
        # No sessions reference this customer: deletion proceeds.
        other.unlink()
        self.assertFalse(other.exists())

    # ------------------------------------------------------------------
    # B. Session deletion protection
    # ------------------------------------------------------------------

    def test_session_unlink_always_blocked(self):
        session, _key, _token = self._start_session_with_lineage()
        session.invalidate_recordset()
        session_id = session.id
        with self.assertRaises(Exception):
            session.unlink()
        session.invalidate_recordset()
        self.assertTrue(session.exists())
        self.assertEqual(session.id, session_id)

    def test_session_deletion_blocked_when_refresh_lineage_exists(self):
        session, _key, token = self._start_session_with_lineage()
        session.invalidate_recordset()
        self.Refresh._consume_refresh(
            token, SECRET, now=T0 + timedelta(seconds=10),
            token=self.REFRESH_TOKEN)
        session.invalidate_recordset()
        # ORM unlink is guarded; DB restrict blocks session deletion while
        # refresh lineage references it.
        with self.assertRaises(Exception):
            session.unlink()
        session.invalidate_recordset()
        self.assertTrue(session.exists())
        self.assertEqual(session.state, 'active')
        self.assertEqual(
            self.Refresh.search_count([('session_id', '=', session.id)]), 2)

    # ------------------------------------------------------------------
    # C. Lifecycle regression with new FK policies
    # ------------------------------------------------------------------

    def test_session_creation_still_works(self):
        session, session_key = self.Session._create_session(
            self.customer, IDLE, ABSOLUTE, now=T0, token=self.SESSION_TOKEN)
        self.assertEqual(session.state, 'active')
        self.assertEqual(session.generation, 1)
        self.assertEqual(len(session_key), 64)

    def test_lru_eviction_still_lru_evicted(self):
        sessions = []
        for index in range(6):
            session, _key = self.Session._create_session(
                self.customer, IDLE, ABSOLUTE,
                now=T0 + timedelta(seconds=index), token=self.SESSION_TOKEN)
            sessions.append(session)
        self.Session._create_session(
            self.customer, IDLE, ABSOLUTE,
            now=T0 + timedelta(seconds=6), token=self.SESSION_TOKEN)
        sessions[0].invalidate_recordset()
        self.assertEqual(sessions[0].state, 'revoked')
        self.assertEqual(sessions[0].revoke_reason, 'lru_evicted')
        # Refresh lineage rows for evicted sessions are revoked with the same
        # reason WHEN they exist (sessions here were created without refresh
        # tokens, so this is a session-only LRU eviction).

    def test_refresh_replay_still_reuse(self):
        session, session_key, token1 = self._start_session_with_lineage()
        self.Refresh._consume_refresh(
            token1, SECRET, now=T0 + timedelta(seconds=10),
            token=self.REFRESH_TOKEN)
        session.invalidate_recordset()
        self.assertEqual(session.generation, 2)
        outcome, resolved, _successor = self.Refresh._consume_refresh(
            token1, SECRET, now=T0 + timedelta(seconds=71),
            token=self.REFRESH_TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_REUSED)
        resolved.invalidate_recordset()
        self.assertEqual(resolved.state, 'revoked')
        self.assertEqual(resolved.revoke_reason, 'refresh_reuse')

    def test_grace_replay_does_not_extend_expiry(self):
        session, _key, token1 = self._start_session_with_lineage()
        _outcome, _resolved, token2 = self.Refresh._consume_refresh(
            token1, SECRET, now=T0 + timedelta(seconds=10),
            token=self.REFRESH_TOKEN)
        session.invalidate_recordset()
        last_used = session.last_used_at
        idle_expiry = session.idle_expires_at
        absolute_expiry = session.expires_at
        outcome, _resolved, successor = self.Refresh._consume_refresh(
            token1, SECRET, now=T0 + timedelta(seconds=20),
            token=self.REFRESH_TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_GRACE)
        self.assertEqual(successor, token2)
        session.invalidate_recordset()
        self.assertEqual(session.last_used_at, last_used)
        self.assertEqual(session.idle_expires_at, idle_expiry)
        self.assertEqual(session.expires_at, absolute_expiry)

    def test_invalid_signature_does_not_trigger_replay_revocation(self):
        session, session_key, _token = self._start_session_with_lineage()
        generation_before = session.generation
        # Tampered token: valid structure, wrong signature.
        tampered = build_refresh_token(SECRET, session_key, 1)
        tampered = tampered[:-2] + ('zz' if tampered[-2:] != 'zz' else 'ab')
        outcome, resolved, _successor = self.Refresh._consume_refresh(
            tampered, SECRET, now=T0, token=self.REFRESH_TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_INVALID)
        self.assertFalse(resolved)
        session.invalidate_recordset()
        self.assertEqual(session.generation, generation_before)
        self.assertEqual(session.state, 'active')

    # ------------------------------------------------------------------
    # D. Concurrency: customer deletion competing with refresh/session
    # ------------------------------------------------------------------

    def test_concurrent_customer_delete_and_refresh_preserves_lineage(self):
        """Two independent transactions: one rotates a refresh token, the
        other attempts customer deletion.  FK restrict blocks the deletion;
        the refresh lineage survives intact."""
        session_id_holder = {}
        customer_id_holder = {}
        token_holder = {}

        cr_setup = self.registry.cursor()
        try:
            env_setup = api.Environment(cr_setup, SUPERUSER_ID, {})
            SessionSetup = env_setup['appointment.auth.session']
            RefreshSetup = env_setup['appointment.refresh.token']
            TOKEN_SETUP = type(SessionSetup)._INTERNAL_TOKEN
            customer = env_setup['res.partner'].create({'name': 'Conc Lineage'})
            session, session_key = SessionSetup._create_session(
                customer, IDLE, ABSOLUTE, now=T0, token=TOKEN_SETUP)
            token1 = RefreshSetup._issue_initial(
                session, session_key, SECRET, now=T0,
                token=type(RefreshSetup)._INTERNAL_TOKEN)
            session_id_holder['id'] = session.id
            customer_id_holder['id'] = customer.id
            token_holder['token'] = token1
            cr_setup.commit()
        finally:
            cr_setup.close()

        # Transaction B: rotate the refresh token (valid activity).
        cr_b = self.registry.cursor()
        try:
            env_b = api.Environment(cr_b, SUPERUSER_ID, {})
            RefreshB = env_b['appointment.refresh.token']
            TOKEN_B = type(RefreshB)._INTERNAL_TOKEN
            outcome, _session_b, successor = RefreshB._consume_refresh(
                token_holder['token'], SECRET,
                now=T0 + timedelta(seconds=5), token=TOKEN_B)
            self.assertEqual(outcome, RefreshB.OUTCOME_ROTATED)
            cr_b.commit()
        finally:
            cr_b.close()

        # Transaction C: attempt customer deletion -> blocked by FK restrict.
        cr_c = self.registry.cursor()
        try:
            env_c = api.Environment(cr_c, SUPERUSER_ID, {})
            PartnerC = env_c['res.partner']
            customer_c = PartnerC.browse(customer_id_holder['id'])
            with self.assertRaises(Exception):
                customer_c.unlink()
            cr_c.rollback()
        finally:
            cr_c.close()

        # Verify lineage survived intact in a fresh cursor.
        cr_check = self.registry.cursor()
        env_check = api.Environment(cr_check, SUPERUSER_ID, {})
        try:
            SessionCheck = env_check['appointment.auth.session']
            session_check = SessionCheck.browse(session_id_holder['id'])
            session_check.invalidate_recordset()
            self.assertTrue(session_check.exists())
            self.assertEqual(session_check.state, 'active')
            self.assertEqual(session_check.generation, 2)
            RefreshCheck = env_check['appointment.refresh.token']
            rows = RefreshCheck.search([
                ('session_id', '=', session_check.id),
            ], order='generation')
            self.assertEqual(len(rows), 2)
            self.assertFalse(rows[0].revoked_at)
            self.assertEqual(rows[0].revoke_reason, False)
        finally:
            env_check.cr.close()
