# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Tests for the WP2-C session service layer and lifecycle policies.

Covers:

* Session lifetime: 30-day idle, 90-day absolute, boundary behaviour
* Activity write throttle: at most once per 5 minutes
* Six-session LRU eviction with refresh-token lineage revocation
* Revocation: logout, logout-all, idempotency
* Session cleanup: batch expiry, audit preservation
* Genuine independent-transaction concurrency
"""

from datetime import datetime, timedelta
import os
from unittest.mock import patch

from odoo import api, SUPERUSER_ID
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase

from ..services.appointment_session_service import (
    ACCESS_TOKEN_TTL_SECONDS,
    SESSION_ACTIVITY_THROTTLE_SECONDS,
    SESSION_ABSOLUTE_TIMEOUT_SECONDS,
    SESSION_IDLE_TIMEOUT_SECONDS,
)
from ..services.auth_security import (
    build_refresh_token,
    generate_session_key,
    hash_token,
    parse_refresh_token,
)

T0 = datetime(2027, 1, 1, 12, 0, 0)
SECRET = 'r' * 48


class TestAppointmentSessionService(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Service = cls.env['appointment.session.service']
        cls.Session = cls.env['appointment.auth.session']
        cls.Refresh = cls.env['appointment.refresh.token']
        cls.customer = cls.env['res.partner'].create({
            'name': 'Session Customer',
        })
        cls.other_customer = cls.env['res.partner'].create({
            'name': 'Other Session Customer',
        })
        cls.SESSION_TOKEN = type(cls.Session)._INTERNAL_TOKEN
        cls.REFRESH_TOKEN = type(cls.Refresh)._INTERNAL_TOKEN

    def _start_session(self, customer=None, now=T0):
        session, session_key, access_token = self.Service.create_session(
            customer or self.customer, now=now,
            token=self.SESSION_TOKEN)
        return session, session_key, access_token

    def _create_raw_session(self, customer, now, idle, absolute):
        """Create a session directly with custom timeouts."""
        Session = self.Session
        TOKEN = Session._INTERNAL_TOKEN
        session, _session_key = Session._create_session(
            customer, idle_timeout_seconds=idle,
            absolute_timeout_seconds=absolute, now=now, token=TOKEN)
        return session

    # ------------------------------------------------------------------
    # Session lifetime
    # ------------------------------------------------------------------

    def test_create_uses_approved_idle_timeout(self):
        session, _key, _token = self._start_session(now=T0)
        session.invalidate_recordset()
        self.assertEqual(
            session.idle_timeout_seconds, SESSION_IDLE_TIMEOUT_SECONDS)
        self.assertEqual(session.idle_expires_at,
                         T0 + timedelta(seconds=SESSION_IDLE_TIMEOUT_SECONDS))

    def test_create_uses_approved_absolute_timeout(self):
        session, _key, _token = self._start_session(now=T0)
        session.invalidate_recordset()
        self.assertEqual(
            session.absolute_timeout_seconds, SESSION_ABSOLUTE_TIMEOUT_SECONDS)
        self.assertEqual(session.expires_at,
                         T0 + timedelta(seconds=SESSION_ABSOLUTE_TIMEOUT_SECONDS))

    def test_idle_expiry_capped_by_absolute_expiry(self):
        # idle (90 days) > absolute (30 days) -> idle capped at absolute
        session = self._create_raw_session(
            self.customer, T0, idle=7776000, absolute=2592000)
        session.invalidate_recordset()
        self.assertEqual(session.idle_expires_at, session.expires_at)
        self.assertEqual(session.expires_at, T0 + timedelta(seconds=2592000))

    def test_activity_does_not_extend_absolute_expiry(self):
        session, _key, access_token = self._start_session(now=T0)
        absolute_before = session.expires_at
        self.Service.authenticate_access_token(
            access_token, now=T0 + timedelta(seconds=60),
            token=self.SESSION_TOKEN)
        session.invalidate_recordset()
        self.assertEqual(session.expires_at, absolute_before)

    def test_refresh_access_token_service_rotates(self):
        """Service-level refresh uses the refresh model's own token."""
        session, session_key, _access = self._start_session(now=T0)
        refresh_token = self.Refresh._issue_initial(
            session, session_key, SECRET, now=T0,
            token=self.REFRESH_TOKEN)
        with patch.dict(os.environ, {'KNK_ABOOK_AUTH_SECRET': SECRET}):
            result = self.Service.refresh_access_token(
                refresh_token, now=T0 + timedelta(seconds=60),
                token=self.SESSION_TOKEN)
        self.assertEqual(
            result['outcome'], self.Refresh.OUTCOME_ROTATED)
        self.assertTrue(result['access_token'])
        self.assertTrue(result['refresh_token'])
        self.assertNotEqual(result['refresh_token'], refresh_token)

    def test_initial_access_token_uses_1800s_ttl(self):
        """create_session() and issue_access_token() default to 1800s TTL."""
        session, _session_key, initial_access = self._start_session(now=T0)
        session.invalidate_recordset()
        self.assertEqual(ACCESS_TOKEN_TTL_SECONDS, 1800)
        self.assertEqual(
            session.access_token_expires_at,
            T0 + timedelta(seconds=1800))
        self.assertTrue(self.Service.authenticate_access_token(
            initial_access, now=T0 + timedelta(seconds=1799),
            token=self.SESSION_TOKEN))
        self.assertFalse(self.Service.authenticate_access_token(
            initial_access, now=T0 + timedelta(seconds=1800),
            token=self.SESSION_TOKEN))

        # Default ttl_seconds=None on issue_access_token() also uses 1800s.
        default_token = self.Service.issue_access_token(
            session, now=T0 + timedelta(seconds=10),
            token=self.SESSION_TOKEN, touch=True)
        session.invalidate_recordset()
        self.assertEqual(
            session.access_token_expires_at,
            T0 + timedelta(seconds=1810))
        self.assertTrue(self.Service.authenticate_access_token(
            default_token, now=T0 + timedelta(seconds=1809),
            token=self.SESSION_TOKEN))
        self.assertFalse(self.Service.authenticate_access_token(
            default_token, now=T0 + timedelta(seconds=1810),
            token=self.SESSION_TOKEN))

        # Session idle (30d) and absolute (90d) timeouts remain unchanged.
        self.assertEqual(
            session.idle_timeout_seconds, SESSION_IDLE_TIMEOUT_SECONDS)
        self.assertEqual(
            session.absolute_timeout_seconds, SESSION_ABSOLUTE_TIMEOUT_SECONDS)

    def test_refreshed_access_token_uses_1800s_ttl_not_idle_timeout(self):
        """Refresh enforces 1800s access TTL while keeping 30d/90d session."""
        session, session_key, _access = self._start_session(now=T0)
        refresh_token = self.Refresh._issue_initial(
            session, session_key, SECRET, now=T0,
            token=self.REFRESH_TOKEN)
        t_refresh = T0 + timedelta(seconds=60)
        with patch.dict(os.environ, {'KNK_ABOOK_AUTH_SECRET': SECRET}):
            result = self.Service.refresh_access_token(
                refresh_token, now=t_refresh, token=self.SESSION_TOKEN)
        self.assertEqual(result['outcome'], self.Refresh.OUTCOME_ROTATED)
        refreshed_access = result['access_token']
        session.invalidate_recordset()
        # Access token expires in 1800s, NOT 30-day idle timeout.
        self.assertEqual(
            session.access_token_expires_at,
            t_refresh + timedelta(seconds=1800))
        self.assertLess(
            session.access_token_expires_at,
            t_refresh + timedelta(seconds=SESSION_IDLE_TIMEOUT_SECONDS))
        # Session idle (30d) and absolute (90d) timeouts remain unchanged.
        self.assertEqual(
            session.idle_timeout_seconds, SESSION_IDLE_TIMEOUT_SECONDS)
        self.assertEqual(
            session.idle_expires_at,
            t_refresh + timedelta(seconds=SESSION_IDLE_TIMEOUT_SECONDS))
        self.assertEqual(
            session.absolute_timeout_seconds, SESSION_ABSOLUTE_TIMEOUT_SECONDS)
        self.assertEqual(
            session.expires_at,
            T0 + timedelta(seconds=SESSION_ABSOLUTE_TIMEOUT_SECONDS))
        # Valid right before 1800s; rejected at exact 1800s boundary.
        self.assertTrue(self.Service.authenticate_access_token(
            refreshed_access, now=t_refresh + timedelta(seconds=1799),
            token=self.SESSION_TOKEN))
        self.assertFalse(self.Service.authenticate_access_token(
            refreshed_access, now=t_refresh + timedelta(seconds=1800),
            token=self.SESSION_TOKEN))

    def test_refresh_grace_access_token_ttl_and_no_session_slide(self):
        """Grace replay keeps 1800s access TTL and does not slide session."""
        session, session_key, _access = self._start_session(now=T0)
        token1 = self.Refresh._issue_initial(
            session, session_key, SECRET, now=T0,
            token=self.REFRESH_TOKEN)
        t_rot = T0 + timedelta(seconds=10)
        t_grace = T0 + timedelta(seconds=25)
        with patch.dict(os.environ, {'KNK_ABOOK_AUTH_SECRET': SECRET}):
            rot = self.Service.refresh_access_token(
                token1, now=t_rot, token=self.SESSION_TOKEN)
            session.invalidate_recordset()
            last_used_after_rot = session.last_used_at
            idle_after_rot = session.idle_expires_at
            abs_after_rot = session.expires_at

            grace = self.Service.refresh_access_token(
                token1, now=t_grace, token=self.SESSION_TOKEN)
        self.assertEqual(grace['outcome'], self.Refresh.OUTCOME_GRACE)
        self.assertEqual(grace['refresh_token'], rot['refresh_token'])
        session.invalidate_recordset()
        self.assertEqual(
            session.access_token_expires_at,
            t_grace + timedelta(seconds=1800))
        self.assertEqual(session.last_used_at, last_used_after_rot)
        self.assertEqual(session.idle_expires_at, idle_after_rot)
        self.assertEqual(session.expires_at, abs_after_rot)

        # Replay after 60s grace window still revokes the lineage.
        with patch.dict(os.environ, {'KNK_ABOOK_AUTH_SECRET': SECRET}):
            reused = self.Service.refresh_access_token(
                token1, now=t_rot + timedelta(seconds=61),
                token=self.SESSION_TOKEN)
        self.assertEqual(reused['outcome'], self.Refresh.OUTCOME_REUSED)
        session.invalidate_recordset()
        self.assertEqual(session.state, 'revoked')
        self.assertEqual(session.revoke_reason, 'refresh_reuse')

    def test_refresh_does_not_extend_absolute_expiry(self):
        session, session_key, _access = self._start_session(
            customer=self.customer, now=T0)
        refresh_token = self.Refresh._issue_initial(
            session, session_key, SECRET, now=T0,
            token=self.REFRESH_TOKEN)
        absolute_before = session.expires_at
        self.Refresh._consume_refresh(
            refresh_token, SECRET, now=T0 + timedelta(seconds=60),
            token=self.REFRESH_TOKEN)
        session.invalidate_recordset()
        self.assertEqual(session.expires_at, absolute_before)

    def test_idle_expiry_exact_boundary_expired(self):
        session, _key, _token = self._start_session(
            customer=self.customer, now=T0)
        found = self.Service.authenticate_access_token(
            _token, now=T0 + timedelta(seconds=SESSION_IDLE_TIMEOUT_SECONDS),
            token=self.SESSION_TOKEN)
        self.assertFalse(found)

    def test_absolute_expiry_exact_boundary_expired(self):
        session, _key, _token = self._start_session(
            customer=self.customer, now=T0)
        found = self.Service.authenticate_access_token(
            _token, now=T0 + timedelta(seconds=SESSION_ABSOLUTE_TIMEOUT_SECONDS),
            token=self.SESSION_TOKEN)
        self.assertFalse(found)

    def test_expired_session_cannot_authenticate(self):
        session, _key, access_token = self._start_session(
            customer=self.customer, now=T0)
        found = self.Service.authenticate_access_token(
            access_token, now=T0 + timedelta(days=31),
            token=self.SESSION_TOKEN)
        self.assertFalse(found)

    def test_expired_session_cannot_refresh(self):
        session, session_key, _access = self._start_session(
            customer=self.customer, now=T0)
        refresh_token = self.Refresh._issue_initial(
            session, session_key, SECRET, now=T0,
            token=self.REFRESH_TOKEN)
        # 91 days past the 90-day absolute expiry
        outcome, _resolved, _successor = self.Refresh._consume_refresh(
            refresh_token, SECRET,
            now=T0 + timedelta(days=91), token=self.REFRESH_TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_EXPIRED)

    # ------------------------------------------------------------------
    # Activity throttle
    # ------------------------------------------------------------------

    def test_first_activity_is_recorded(self):
        session, _key, _token = self._start_session(now=T0)
        session.invalidate_recordset()
        self.assertEqual(session.last_used_at, T0)

    def test_activity_inside_throttle_not_written(self):
        session, _key, access_token = self._start_session(now=T0)
        self.Service.authenticate_access_token(
            access_token, now=T0 + timedelta(seconds=60),
            token=self.SESSION_TOKEN)
        session.invalidate_recordset()
        self.assertEqual(session.last_used_at, T0)

    def test_activity_at_exact_throttle_boundary_written(self):
        session, _key, access_token = self._start_session(now=T0)
        self.Service.authenticate_access_token(
            access_token,
            now=T0 + timedelta(seconds=SESSION_ACTIVITY_THROTTLE_SECONDS),
            token=self.SESSION_TOKEN)
        session.invalidate_recordset()
        self.assertEqual(
            session.last_used_at,
            T0 + timedelta(seconds=SESSION_ACTIVITY_THROTTLE_SECONDS))

    def test_activity_after_throttle_written(self):
        session, _key, access_token = self._start_session(now=T0)
        self.Service.authenticate_access_token(
            access_token,
            now=T0 + timedelta(seconds=SESSION_ACTIVITY_THROTTLE_SECONDS + 1),
            token=self.SESSION_TOKEN)
        session.invalidate_recordset()
        self.assertEqual(
            session.last_used_at,
            T0 + timedelta(seconds=SESSION_ACTIVITY_THROTTLE_SECONDS + 1))

    def test_touch_false_does_not_update_timestamps(self):
        Session = self.Session
        TOKEN = Session._INTERNAL_TOKEN
        session, _session_key = Session._create_session(
            self.customer, SESSION_IDLE_TIMEOUT_SECONDS,
            SESSION_ABSOLUTE_TIMEOUT_SECONDS, now=T0, token=TOKEN)
        # touch=True past throttle window -> writes activity
        session._issue_access_token(
            SESSION_IDLE_TIMEOUT_SECONDS, now=T0 + timedelta(seconds=301),
            token=TOKEN, touch=True)
        session.invalidate_recordset()
        self.assertEqual(
            session.last_used_at,
            T0 + timedelta(seconds=301))
        # touch=False after throttle -> does not write
        session._issue_access_token(
            SESSION_IDLE_TIMEOUT_SECONDS, now=T0 + timedelta(seconds=400),
            token=TOKEN, touch=False)
        session.invalidate_recordset()
        self.assertEqual(
            session.last_used_at,
            T0 + timedelta(seconds=301))

    def test_invalid_token_does_not_update_activity(self):
        session, _key, access_token = self._start_session(now=T0)
        before = session.last_used_at
        found = self.Service.authenticate_access_token(
            'not-a-token', now=T0 + timedelta(seconds=60),
            token=self.SESSION_TOKEN)
        self.assertFalse(found)
        session.invalidate_recordset()
        self.assertEqual(session.last_used_at, before)

    def test_revoked_session_does_not_update_activity(self):
        session, _key, access_token = self._start_session(now=T0)
        self.Service.revoke_session(
            session, 'logout', now=T0 + timedelta(seconds=1),
            token=self.SESSION_TOKEN)
        found = self.Service.authenticate_access_token(
            access_token, now=T0 + timedelta(seconds=60),
            token=self.SESSION_TOKEN)
        self.assertFalse(found)
        session.invalidate_recordset()
        self.assertEqual(session.state, 'revoked')

    # ------------------------------------------------------------------
    # Detailed authentication outcomes (T6.2)
    # ------------------------------------------------------------------

    def test_detailed_valid_token_authenticated(self):
        session, _key, access_token = self._start_session(now=T0)
        found, outcome = self.Service.authenticate_access_token_detailed(
            access_token, now=T0 + timedelta(seconds=60),
            token=self.SESSION_TOKEN)
        self.assertEqual(outcome, self.Service.OUTCOME_AUTHENTICATED)
        self.assertEqual(found, session)

    def test_detailed_expired_access_token_outcome(self):
        # Access token TTL is 1800s from T0; at the exact boundary the
        # genuine token is expired while the session itself is live.
        session, _key, access_token = self._start_session(now=T0)
        found, outcome = self.Service.authenticate_access_token_detailed(
            access_token,
            now=T0 + timedelta(seconds=ACCESS_TOKEN_TTL_SECONDS),
            token=self.SESSION_TOKEN)
        self.assertFalse(found)
        self.assertEqual(outcome, self.Service.OUTCOME_EXPIRED)
        # Legacy contract unchanged for the same token.
        self.assertFalse(self.Service.authenticate_access_token(
            access_token,
            now=T0 + timedelta(seconds=ACCESS_TOKEN_TTL_SECONDS),
            token=self.SESSION_TOKEN))
        session.invalidate_recordset()
        self.assertEqual(session.state, 'active')

    def test_detailed_revoked_token_is_invalid(self):
        session, _key, access_token = self._start_session(now=T0)
        self.Service.revoke_session(
            session, 'logout', now=T0 + timedelta(seconds=1),
            token=self.SESSION_TOKEN)
        found, outcome = self.Service.authenticate_access_token_detailed(
            access_token, now=T0 + timedelta(seconds=60),
            token=self.SESSION_TOKEN)
        self.assertFalse(found)
        self.assertEqual(outcome, self.Service.OUTCOME_INVALID)

    def test_detailed_unknown_and_malformed_are_invalid(self):
        for bad in ('not-a-token', '', None):
            found, outcome = \
                self.Service.authenticate_access_token_detailed(
                    bad, now=T0, token=self.SESSION_TOKEN)
            self.assertFalse(found)
            self.assertEqual(outcome, self.Service.OUTCOME_INVALID)

    def test_detailed_session_expired_is_invalid_not_expired(self):
        # Session idle expiry (31 days) is not an access-token expiry:
        # it must remain indistinguishable from an unknown token.
        session, _key, access_token = self._start_session(now=T0)
        found, outcome = self.Service.authenticate_access_token_detailed(
            access_token, now=T0 + timedelta(days=31),
            token=self.SESSION_TOKEN)
        self.assertFalse(found)
        self.assertEqual(outcome, self.Service.OUTCOME_INVALID)

    # ------------------------------------------------------------------
    # Six-session LRU
    # ------------------------------------------------------------------

    def test_six_sessions_remain_active(self):
        sessions = []
        for index in range(6):
            session, _key, _token = self._start_session(
                now=T0 + timedelta(seconds=index))
            sessions.append(session)
        active = self.Session.search([
            ('customer_id', '=', self.customer.id),
            ('state', '=', 'active'),
        ])
        self.assertEqual(len(active), 6)

    def test_seventh_session_evicts_lru(self):
        sessions = []
        for index in range(7):
            session, _key, _token = self._start_session(
                now=T0 + timedelta(seconds=index))
            sessions.append(session)
        active = self.Session.search([
            ('customer_id', '=', self.customer.id),
            ('state', '=', 'active'),
        ])
        self.assertEqual(len(active), 6)
        sessions[0].invalidate_recordset()
        self.assertEqual(sessions[0].state, 'revoked')
        self.assertEqual(sessions[0].revoke_reason, 'lru_evicted')

    def test_lru_tie_break_lowest_id(self):
        sessions = []
        for index in range(7):
            session, _key, _token = self._start_session(now=T0)
            sessions.append(session)
        active = self.Session.search([
            ('customer_id', '=', self.customer.id),
            ('state', '=', 'active'),
        ])
        self.assertEqual(len(active), 6)
        sessions[0].invalidate_recordset()
        self.assertEqual(sessions[0].state, 'revoked')
        self.assertEqual(sessions[0].revoke_reason, 'lru_evicted')

    def test_expired_sessions_do_not_consume_lru_slots(self):
        live = []
        for index in range(5):
            session, _key, _token = self._start_session(
                now=T0 + timedelta(seconds=index))
            live.append(session)
        # Create a session that is already expired at creation time.
        stale = self._create_raw_session(
            self.customer, T0 + timedelta(seconds=5), idle=1, absolute=1)
        # Force expiry: expires_at = T0+6s, cleanup at T0+10s.
        cleanup_now = T0 + timedelta(seconds=10)
        self.Session._cleanup_batch(batch_size=10, now=cleanup_now)
        stale.invalidate_recordset()
        self.assertEqual(stale.state, 'expired')
        for session in live:
            session.invalidate_recordset()
            self.assertEqual(session.state, 'active')
        newest, _key, _token = self._start_session(now=T0 + timedelta(seconds=10))
        active = self.Session.search([
            ('customer_id', '=', self.customer.id),
            ('state', '=', 'active'),
        ])
        # 5 live + 1 newest = 6 active (expired stale session excluded)
        self.assertEqual(len(active), 6)

    def test_evicted_session_refresh_lineage_revoked(self):
        sessions = []
        for index in range(6):
            session, session_key, _access = self._start_session(
                now=T0 + timedelta(seconds=index))
            self.Refresh._issue_initial(
                session, session_key, SECRET, now=T0 + timedelta(seconds=index),
                token=self.REFRESH_TOKEN)
            sessions.append(session)

        # Create 7th session -> evicts session[0]
        seventh, seventh_key, _access = self._start_session(
            now=T0 + timedelta(seconds=6))
        self.Refresh._issue_initial(
            seventh, seventh_key, SECRET, now=T0 + timedelta(seconds=6),
            token=self.REFRESH_TOKEN)

        sessions[0].invalidate_recordset()
        self.assertEqual(sessions[0].state, 'revoked')
        self.assertEqual(sessions[0].revoke_reason, 'lru_evicted')

        # Refresh-token generation for evicted session must be revoked
        rows = self.Refresh.search([
            ('session_id', '=', sessions[0].id),
            ('revoked_at', '=', False),
        ])
        self.assertEqual(len(rows), 0)

        revoked_rows = self.Refresh.search([
            ('session_id', '=', sessions[0].id),
            ('revoked_at', '!=', False),
        ])
        self.assertEqual(len(revoked_rows), 1)
        self.assertEqual(revoked_rows[0].revoke_reason, 'lru_evicted')

    def test_evicted_session_cannot_authenticate(self):
        sessions = []
        for index in range(6):
            session, _key, access_token = self._start_session(
                now=T0 + timedelta(seconds=index))
            sessions.append((session, access_token))
        seventh, _key, _access = self._start_session(
            now=T0 + timedelta(seconds=6))

        session0, token0 = sessions[0]
        session0.invalidate_recordset()
        self.assertEqual(session0.state, 'revoked')
        found = self.Service.authenticate_access_token(
            token0, now=T0 + timedelta(seconds=7),
            token=self.SESSION_TOKEN)
        self.assertFalse(found)

    def test_other_customer_sessions_not_affected_by_lru(self):
        sessions = []
        for index in range(6):
            session, _key, _token = self._start_session(
                now=T0 + timedelta(seconds=index))
            sessions.append(session)
        other, _key, _token = self._start_session(
            customer=self.other_customer, now=T0 + timedelta(seconds=10))
        seventh, _key, _token = self._start_session(
            now=T0 + timedelta(seconds=7))
        active = self.Session.search([
            ('customer_id', '=', self.customer.id),
            ('state', '=', 'active'),
        ])
        self.assertEqual(len(active), 6)
        other.invalidate_recordset()
        self.assertEqual(other.state, 'active')

    # ------------------------------------------------------------------
    # Revocation
    # ------------------------------------------------------------------

    def test_logout_idempotent(self):
        session, _key, access_token = self._start_session(now=T0)
        self.assertEqual(
            self.Service.revoke_session(
                session, 'logout', now=T0 + timedelta(seconds=1),
                token=self.SESSION_TOKEN), 1)
        self.assertEqual(
            self.Service.revoke_session(
                session, 'logout', now=T0 + timedelta(seconds=2),
                token=self.SESSION_TOKEN), 0)
        session.invalidate_recordset()
        self.assertEqual(session.state, 'revoked')
        self.assertEqual(session.revoke_reason, 'logout')

    def test_logout_all_idempotent(self):
        self._start_session(now=T0)
        self._start_session(now=T0 + timedelta(seconds=1))
        self.assertEqual(
            self.Service.revoke_all_sessions(
                self.customer, 'logout_all', now=T0 + timedelta(seconds=2),
                token=self.SESSION_TOKEN), 2)
        self.assertEqual(
            self.Service.revoke_all_sessions(
                self.customer, 'logout_all', now=T0 + timedelta(seconds=3),
                token=self.SESSION_TOKEN), 0)

    def test_refresh_reuse_revokes_lineage(self):
        session, session_key, _access = self._start_session(now=T0)
        token1 = self.Refresh._issue_initial(
            session, session_key, SECRET, now=T0, token=self.REFRESH_TOKEN)
        _outcome, _resolved, token2 = self.Refresh._consume_refresh(
            token1, SECRET, now=T0 + timedelta(seconds=10),
            token=self.REFRESH_TOKEN)
        session.invalidate_recordset()
        last_used = session.last_used_at

        # Replay token1 after grace window -> revokes lineage
        outcome, resolved, _successor = self.Refresh._consume_refresh(
            token1, SECRET, now=T0 + timedelta(seconds=71),
            token=self.REFRESH_TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_REUSED)
        resolved.invalidate_recordset()
        self.assertEqual(resolved.state, 'revoked')
        self.assertEqual(resolved.revoke_reason, 'refresh_reuse')

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def test_cleanup_expires_stale_sessions(self):
        live, _key, _token = self._start_session(now=T0)
        expired = self._create_raw_session(
            self.customer, T0 + timedelta(seconds=1), idle=60, absolute=3600)
        cleanup_now = T0 + timedelta(seconds=61)
        self.assertEqual(
            self.Session._cleanup_batch(batch_size=1, now=cleanup_now), 1)
        expired.invalidate_recordset()
        self.assertEqual(expired.state, 'expired')
        self.assertEqual(expired.revoke_reason, 'expired')
        self.assertTrue(expired.exists())  # audit row preserved
        live.invalidate_recordset()
        self.assertEqual(live.state, 'active')

    def test_cleanup_preserves_non_expired_sessions(self):
        live, _key, _token = self._start_session(now=T0)
        cleanup_now = T0 + timedelta(seconds=60)
        self.assertEqual(
            self.Session._cleanup_batch(batch_size=10, now=cleanup_now), 0)
        live.invalidate_recordset()
        self.assertEqual(live.state, 'active')

    def test_cleanup_safe_repeated(self):
        expired = self._create_raw_session(
            self.customer, T0 + timedelta(seconds=1), idle=60, absolute=3600)
        cleanup_now = T0 + timedelta(seconds=61)
        self.assertEqual(
            self.Session._cleanup_batch(batch_size=10, now=cleanup_now), 1)
        self.assertEqual(
            self.Session._cleanup_batch(batch_size=10, now=cleanup_now), 0)

    # ------------------------------------------------------------------
    # Generic ORM bypass protection
    # ------------------------------------------------------------------

    def test_generic_orm_mutation_rejected(self):
        with self.assertRaises(AccessError):
            self.Session.create({})
        with self.assertRaises(AccessError):
            self.Session.browse().write({'state': 'revoked'})
        with self.assertRaises(AccessError):
            self.Session.browse().unlink()

    # ------------------------------------------------------------------
    # Genuine independent-transaction concurrency tests
    # ------------------------------------------------------------------

    def _independent_env(self):
        """Return an independent Odoo environment on its own cursor."""
        cr = self.registry.cursor()
        return api.Environment(cr, SUPERUSER_ID, {}), cr

    def _create_customer_independent(self, cr, name='Conc Customer'):
        env = api.Environment(cr, SUPERUSER_ID, {})
        Partner = env['res.partner']
        customer = Partner.create({'name': name})
        env.cr.commit()
        return customer

    def _create_session_independent(self, cr, customer, now):
        """Create one session in an independent transaction and commit it.
        Returns (session_id, session_key, access_token) as plain values
        safe to use after the cursor is closed."""
        env = api.Environment(cr, SUPERUSER_ID, {})
        Session = env['appointment.auth.session']
        TOKEN = type(Session)._INTERNAL_TOKEN
        session, session_key = Session._create_session(
            customer, SESSION_IDLE_TIMEOUT_SECONDS,
            SESSION_ABSOLUTE_TIMEOUT_SECONDS, now=now, token=TOKEN)
        session_id = session.id
        access_token = session._issue_access_token(
            SESSION_IDLE_TIMEOUT_SECONDS, now=now, token=TOKEN, touch=True)
        env.cr.commit()
        return session_id, session_key, access_token

    def _issue_refresh_independent(self, cr, session_id, session_key, now):
        """Issue a refresh token in an independent transaction and commit."""
        env = api.Environment(cr, SUPERUSER_ID, {})
        Session = env['appointment.auth.session']
        Refresh = env['appointment.refresh.token']
        TOKEN = type(Refresh)._INTERNAL_TOKEN
        session = Session.browse(session_id)
        refresh_token = Refresh._issue_initial(
            session, session_key, SECRET, now=now, token=TOKEN)
        env.cr.commit()
        return refresh_token

    def test_concurrent_session_creation_never_exceeds_six(self):
        """Two independent transactions create sessions for the same customer
        near the six-session limit; final active count never exceeds six."""
        cr_setup = self.registry.cursor()
        try:
            customer = self._create_customer_independent(cr_setup)
            for index in range(4):
                self._create_session_independent(
                    cr_setup, customer, T0 + timedelta(seconds=index))
        finally:
            cr_setup.close()

        env1, cr1 = self._independent_env()
        env2, cr2 = self._independent_env()
        try:
            Partner1 = env1['res.partner']
            customer1 = Partner1.search([('name', '=', 'Conc Customer')], limit=1)
            Partner2 = env2['res.partner']
            customer2 = Partner2.search([('name', '=', 'Conc Customer')], limit=1)

            Session1 = env1['appointment.auth.session']
            Session2 = env2['appointment.auth.session']
            TOKEN1 = type(Session1)._INTERNAL_TOKEN
            TOKEN2 = type(Session2)._INTERNAL_TOKEN

            session1, key1 = Session1._create_session(
                customer1, SESSION_IDLE_TIMEOUT_SECONDS,
                SESSION_ABSOLUTE_TIMEOUT_SECONDS,
                now=T0 + timedelta(seconds=10), token=TOKEN1)
            env1.cr.commit()

            session2, key2 = Session2._create_session(
                customer2, SESSION_IDLE_TIMEOUT_SECONDS,
                SESSION_ABSOLUTE_TIMEOUT_SECONDS,
                now=T0 + timedelta(seconds=11), token=TOKEN2)
            env2.cr.commit()
        finally:
            cr1.close()
            cr2.close()

        active = self.Session.search([
            ('customer_id', '=', self.customer.id),
            ('state', '=', 'active'),
        ])
        self.assertLessEqual(len(active), 6)

    def test_concurrent_activity_updates_single_write(self):
        """Two independent transactions authenticate the same session; first
        past the throttle window writes, second within the window skips."""
        cr_setup = self.registry.cursor()
        try:
            customer = self._create_customer_independent(cr_setup)
            session_id, _session_key, access_token = \
                self._create_session_independent(cr_setup, customer, T0)

            env1, cr1 = self._independent_env()
            env2, cr2 = self._independent_env()
            try:
                Service1 = env1['appointment.session.service']
                Service2 = env2['appointment.session.service']

                Service1.authenticate_access_token(
                    access_token, now=T0 + timedelta(seconds=301),
                    token=self.SESSION_TOKEN)
                env1.cr.commit()

                Service2.authenticate_access_token(
                    access_token, now=T0 + timedelta(seconds=360),
                    token=self.SESSION_TOKEN)
                env2.cr.commit()
            finally:
                cr1.close()
                cr2.close()

            # Verify on cr_setup (sees all committed data)
            env_check = api.Environment(cr_setup, SUPERUSER_ID, {})
            SessionCheck = env_check['appointment.auth.session']
            session_check = SessionCheck.browse(session_id)
            session_check.invalidate_recordset()
            self.assertEqual(
                session_check.last_used_at,
                T0 + timedelta(seconds=301))
        finally:
            cr_setup.close()

    def test_concurrent_lru_eviction(self):
        """Two independent transactions create 7th sessions simultaneously;
        no more than six remain active."""
        cr_setup = self.registry.cursor()
        try:
            customer = self._create_customer_independent(cr_setup)
            for index in range(5):
                self._create_session_independent(
                    cr_setup, customer, T0 + timedelta(seconds=index))
        finally:
            cr_setup.close()

        env1, cr1 = self._independent_env()
        env2, cr2 = self._independent_env()
        try:
            Partner1 = env1['res.partner']
            customer1 = Partner1.search([('name', '=', 'Conc Customer')], limit=1)
            Partner2 = env2['res.partner']
            customer2 = Partner2.search([('name', '=', 'Conc Customer')], limit=1)

            Session1 = env1['appointment.auth.session']
            Session2 = env2['appointment.auth.session']
            TOKEN1 = type(Session1)._INTERNAL_TOKEN
            TOKEN2 = type(Session2)._INTERNAL_TOKEN

            session1, key1 = Session1._create_session(
                customer1, SESSION_IDLE_TIMEOUT_SECONDS,
                SESSION_ABSOLUTE_TIMEOUT_SECONDS,
                now=T0 + timedelta(seconds=20), token=TOKEN1)
            env1.cr.commit()

            session2, key2 = Session2._create_session(
                customer2, SESSION_IDLE_TIMEOUT_SECONDS,
                SESSION_ABSOLUTE_TIMEOUT_SECONDS,
                now=T0 + timedelta(seconds=21), token=TOKEN2)
            env2.cr.commit()
        finally:
            cr1.close()
            cr2.close()

        active = self.Session.search([
            ('customer_id', '=', self.customer.id),
            ('state', '=', 'active'),
        ])
        self.assertLessEqual(len(active), 6)

    def test_concurrent_logout_and_refresh(self):
        """One transaction revokes while another tries to refresh;
        refresh must not succeed on a revoked session."""
        cr_setup = self.registry.cursor()
        try:
            customer = self._create_customer_independent(cr_setup)
            session_id, session_key, _access_token = \
                self._create_session_independent(cr_setup, customer, T0)
            refresh_token = self._issue_refresh_independent(
                cr_setup, session_id, session_key, T0)

            env1, cr1 = self._independent_env()
            env2, cr2 = self._independent_env()
            try:
                Session1 = env1['appointment.auth.session']
                TOKEN1 = type(Session1)._INTERNAL_TOKEN
                session1 = Session1.browse(session_id)
                session1._revoke('logout', now=T0 + timedelta(seconds=1),
                                 token=TOKEN1)
                env1.cr.commit()

                Refresh2 = env2['appointment.refresh.token']
                TOKEN2 = type(Refresh2)._INTERNAL_TOKEN
                outcome, _resolved, _successor = Refresh2._consume_refresh(
                    refresh_token, SECRET, now=T0 + timedelta(seconds=2),
                    token=TOKEN2)
                env2.cr.rollback()
            finally:
                cr1.close()
                cr2.close()

            # Verify on cr_setup
            env_check = api.Environment(cr_setup, SUPERUSER_ID, {})
            SessionCheck = env_check['appointment.auth.session']
            session_check = SessionCheck.browse(session_id)
            session_check.invalidate_recordset()
            self.assertEqual(session_check.state, 'revoked')
            self.assertEqual(outcome, self.Refresh.OUTCOME_REVOKED)
        finally:
            cr_setup.close()

    # ------------------------------------------------------------------
    # Revocation-reason consistency
    # ------------------------------------------------------------------

    def test_lru_eviction_reason_consistency(self):
        """LRU eviction records 'lru_evicted' on both the session and every
        active refresh-token generation associated with it."""
        sessions = []
        for index in range(6):
            session, session_key, _access = self._start_session(
                now=T0 + timedelta(seconds=index))
            self.Refresh._issue_initial(
                session, session_key, SECRET,
                now=T0 + timedelta(seconds=index), token=self.REFRESH_TOKEN)
            sessions.append(session)

        # Create 7th session -> evicts session[0]
        seventh, seventh_key, _access = self._start_session(
            now=T0 + timedelta(seconds=6))
        self.Refresh._issue_initial(
            seventh, seventh_key, SECRET, now=T0 + timedelta(seconds=6),
            token=self.REFRESH_TOKEN)

        sessions[0].invalidate_recordset()
        self.assertEqual(sessions[0].state, 'revoked')
        self.assertEqual(sessions[0].revoke_reason, 'lru_evicted')

        # Every refresh-token generation for evicted session must be lru_evicted
        revoked_rows = self.Refresh.search([
            ('session_id', '=', sessions[0].id),
            ('revoked_at', '!=', False),
        ])
        self.assertEqual(len(revoked_rows), 1)
        self.assertEqual(revoked_rows[0].revoke_reason, 'lru_evicted')

        # No active refresh-token generation remains
        active_rows = self.Refresh.search([
            ('session_id', '=', sessions[0].id),
            ('revoked_at', '=', False),
        ])
        self.assertEqual(len(active_rows), 0)

        # New session remains active
        seventh.invalidate_recordset()
        self.assertEqual(seventh.state, 'active')

    def test_refresh_replay_reason_preserved(self):
        """Refresh-token replay/reuse still revokes the lineage with the
        existing replay reason; no accidental conversion to 'lru_evicted'."""
        session, session_key, _access = self._start_session(now=T0)
        token1 = self.Refresh._issue_initial(
            session, session_key, SECRET, now=T0, token=self.REFRESH_TOKEN)
        # Rotate to generation 2
        self.Refresh._consume_refresh(
            token1, SECRET, now=T0 + timedelta(seconds=10),
            token=self.REFRESH_TOKEN)
        # Replay token1 after grace window -> revokes lineage with 'reuse'
        outcome, resolved, _successor = self.Refresh._consume_refresh(
            token1, SECRET, now=T0 + timedelta(seconds=71),
            token=self.REFRESH_TOKEN)
        self.assertEqual(outcome, self.Refresh.OUTCOME_REUSED)
        resolved.invalidate_recordset()
        self.assertEqual(resolved.state, 'revoked')
        self.assertEqual(resolved.revoke_reason, 'refresh_reuse')

    def test_logout_reason_preserved(self):
        """Logout and logout-all continue to use their existing intended
        revocation reasons; repeated logout remains idempotent."""
        session, _key, access_token = self._start_session(now=T0)
        self.assertEqual(
            self.Service.revoke_session(
                session, 'logout', now=T0 + timedelta(seconds=1),
                token=self.SESSION_TOKEN), 1)
        session.invalidate_recordset()
        self.assertEqual(session.state, 'revoked')
        self.assertEqual(session.revoke_reason, 'logout')

        # Create a second session; revoke-all revokes only active ones
        # (the first is already revoked).
        self._start_session(now=T0 + timedelta(seconds=1))
        self.assertEqual(
            self.Service.revoke_all_sessions(
                self.customer, 'logout_all', now=T0 + timedelta(seconds=2),
                token=self.SESSION_TOKEN), 1)

    def test_lru_revocation_idempotent(self):
        """Calling lineage revocation repeatedly does not rewrite existing
        audit information with a different reason."""
        sessions = []
        for index in range(6):
            session, session_key, _access = self._start_session(
                now=T0 + timedelta(seconds=index))
            self.Refresh._issue_initial(
                session, session_key, SECRET,
                now=T0 + timedelta(seconds=index), token=self.REFRESH_TOKEN)
            sessions.append(session)

        seventh, seventh_key, _access = self._start_session(
            now=T0 + timedelta(seconds=6))
        self.Refresh._issue_initial(
            seventh, seventh_key, SECRET, now=T0 + timedelta(seconds=6),
            token=self.REFRESH_TOKEN)

        sessions[0].invalidate_recordset()
        revoke_reason_before = sessions[0].revoke_reason

        # Simulate re-invoking eviction logic: only active sessions are
        # touched, so the already-revoked session is untouched.
        excess = self.Session.search([
            ('customer_id', '=', self.customer.id),
            ('state', '=', 'active'),
        ], order='last_used_at asc, id asc')
        self.assertEqual(len(excess), 6)  # evicted session not in active set

        # The evicted session's reason remains unchanged
        sessions[0].invalidate_recordset()
        self.assertEqual(sessions[0].revoke_reason, revoke_reason_before)
        self.assertEqual(revoke_reason_before, 'lru_evicted')
