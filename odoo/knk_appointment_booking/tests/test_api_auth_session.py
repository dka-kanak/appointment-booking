# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Focused tests for the private customer auth session model."""

from datetime import datetime, timedelta

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase


T0 = datetime(2027, 1, 1, 12, 0, 0)
IDLE = 3600
ABSOLUTE = 86400


class TestAppointmentAuthSession(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Session = cls.env['appointment.auth.session']
        cls.customer = cls.env['res.partner'].create({
            'name': 'Session Customer',
        })
        cls.other_customer = cls.env['res.partner'].create({
            'name': 'Other Session Customer',
        })
        cls.TOKEN = type(cls.Session)._INTERNAL_TOKEN

    def _create(self, customer=None, now=T0, idle=IDLE, absolute=ABSOLUTE,
                **kwargs):
        return self.Session._create_session(
            customer or self.customer, idle, absolute, now=now,
            token=self.TOKEN, **kwargs)

    def test_create_stores_only_material_digests(self):
        session, session_key = self._create()
        self.assertEqual(len(session_key), 64)
        self.assertEqual(len(session.session_key_hash), 64)
        self.assertNotEqual(session.session_key_hash, session_key)
        self.assertEqual(session.state, 'active')
        self.assertEqual(session.generation, 1)
        self.assertEqual(session.created_at, T0)
        self.assertEqual(session.last_used_at, T0)
        self.assertEqual(session.idle_expires_at, T0 + timedelta(seconds=IDLE))
        self.assertEqual(session.expires_at, T0 + timedelta(seconds=ABSOLUTE))
        self.assertFalse(session.access_token_hash)

    def test_idle_expiry_is_capped_by_absolute_expiry(self):
        session, _key = self._create(idle=100, absolute=50)
        self.assertEqual(session.idle_expires_at, session.expires_at)
        self.assertEqual(session.expires_at, T0 + timedelta(seconds=50))

    def test_access_token_lifecycle(self):
        session, _key = self._create()
        access_token = session._issue_access_token(
            1800, now=T0 + timedelta(seconds=1), token=self.TOKEN)
        session.invalidate_recordset()
        self.assertEqual(len(session.access_token_hash), 64)
        self.assertNotEqual(session.access_token_hash, access_token)
        self.assertEqual(
            session.access_token_expires_at, T0 + timedelta(seconds=1801))

        found = self.Session._authenticate_access_token(
            access_token, now=T0 + timedelta(seconds=2), token=self.TOKEN)
        self.assertEqual(found.id, session.id)
        # Frozen 5-minute activity throttle: no write within 300 seconds.
        self.assertEqual(found.last_used_at, T0)
        found.invalidate_recordset()
        found = self.Session._authenticate_access_token(
            access_token, now=T0 + timedelta(seconds=301), token=self.TOKEN)
        self.assertEqual(found.last_used_at, T0 + timedelta(seconds=301))

        self.assertFalse(self.Session._authenticate_access_token(
            'not-a-token', now=T0 + timedelta(seconds=3), token=self.TOKEN))
        self.assertFalse(self.Session._authenticate_access_token(
            access_token, now=T0 + timedelta(seconds=1802), token=self.TOKEN))

    def test_access_token_issuance_can_avoid_sliding_activity(self):
        session, _key = self._create()
        access_token = session._issue_access_token(
            600, now=T0 + timedelta(seconds=30), token=self.TOKEN,
            touch=False)
        session.invalidate_recordset()
        self.assertTrue(access_token)
        self.assertEqual(session.last_used_at, T0)
        self.assertEqual(session.idle_expires_at, T0 + timedelta(seconds=IDLE))
        self.assertEqual(
            session.access_token_expires_at, T0 + timedelta(seconds=630))

    def test_revoke_and_logout_all_are_idempotent(self):
        session, _key = self._create()
        access_token = session._issue_access_token(
            1800, now=T0 + timedelta(seconds=1), token=self.TOKEN)
        self.assertEqual(
            session._revoke(
                'logout', now=T0 + timedelta(seconds=2), token=self.TOKEN),
            1)
        session.invalidate_recordset()
        self.assertEqual(session.state, 'revoked')
        self.assertEqual(session.revoke_reason, 'logout')
        self.assertFalse(self.Session._authenticate_access_token(
            access_token, now=T0 + timedelta(seconds=3), token=self.TOKEN))
        self.assertEqual(
            session._revoke(
                'logout', now=T0 + timedelta(seconds=4), token=self.TOKEN),
            0)

        second, _key = self._create()
        other, _key = self._create(customer=self.other_customer)
        self.assertEqual(
            self.Session._revoke_all(
                self.customer, 'logout_all', now=T0 + timedelta(seconds=5),
                token=self.TOKEN),
            1)
        second.invalidate_recordset()
        other.invalidate_recordset()
        self.assertEqual(second.state, 'revoked')
        self.assertEqual(second.revoke_reason, 'logout_all')
        self.assertEqual(other.state, 'active')
        self.assertEqual(
            self.Session._revoke_all(
                self.customer, 'logout_all', now=T0 + timedelta(seconds=6),
                token=self.TOKEN),
            0)

    def test_six_session_lru_policy_revokes_oldest(self):
        sessions = []
        for index in range(7):
            session, _key = self._create(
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
        for session in sessions[1:]:
            session.invalidate_recordset()
            self.assertEqual(session.state, 'active')

        eighth, _key = self._create(now=T0 + timedelta(seconds=7))
        active = self.Session.search([
            ('customer_id', '=', self.customer.id),
            ('state', '=', 'active'),
        ])
        self.assertEqual(len(active), 6)
        sessions[1].invalidate_recordset()
        self.assertEqual(sessions[1].revoke_reason, 'lru_evicted')
        self.assertEqual(eighth.state, 'active')

        # Another customer's sessions are never part of this LRU set.
        other, _key = self._create(customer=self.other_customer)
        self.assertEqual(other.state, 'active')

    def test_expired_sessions_do_not_consume_lru_slots(self):
        live = []
        for index in range(5):
            session, _key = self._create(now=T0 + timedelta(seconds=index))
            live.append(session)
        stale, _key = self._create(
            now=T0 + timedelta(seconds=5), idle=1, absolute=1)
        newest, _key = self._create(now=T0 + timedelta(seconds=10))

        stale.invalidate_recordset()
        self.assertEqual(stale.state, 'expired')
        for session in live:
            session.invalidate_recordset()
            self.assertEqual(session.state, 'active')
        newest.invalidate_recordset()
        self.assertEqual(newest.state, 'active')
        active = self.Session.search([
            ('customer_id', '=', self.customer.id),
            ('state', '=', 'active'),
        ])
        self.assertEqual(len(active), 6)

    def test_cleanup_expires_sessions_but_preserves_audit_rows(self):
        live, _key = self._create(now=T0)
        expired_by_idle, _key = self._create(
            now=T0 + timedelta(seconds=1), idle=60, absolute=3600)
        expired_by_absolute, _key = self._create(
            now=T0 + timedelta(seconds=1), idle=3600, absolute=60)
        cleanup_now = T0 + timedelta(seconds=61)
        self.assertEqual(
            self.Session._cleanup_batch(batch_size=1, now=cleanup_now), 1)
        self.assertEqual(
            self.Session._cleanup_batch(batch_size=10, now=cleanup_now), 1)
        self.assertEqual(
            self.Session._cleanup_batch(batch_size=10, now=cleanup_now), 0)
        expired_by_idle.invalidate_recordset()
        expired_by_absolute.invalidate_recordset()
        live.invalidate_recordset()
        self.assertEqual(expired_by_idle.state, 'expired')
        self.assertEqual(expired_by_absolute.state, 'expired')
        self.assertEqual(expired_by_idle.revoke_reason, 'expired')
        self.assertTrue(expired_by_idle.exists())
        self.assertTrue(expired_by_absolute.exists())
        self.assertEqual(live.state, 'active')

    def test_generic_orm_mutation_and_wrong_token_are_rejected(self):
        with self.assertRaises(AccessError):
            self.Session.create({})
        with self.assertRaises(AccessError):
            self.Session.browse().write({'state': 'revoked'})
        with self.assertRaises(AccessError):
            self.Session.browse().unlink()
        with self.assertRaises(AccessError):
            self.Session._create_session(self.customer, IDLE, ABSOLUTE)
        session, _key = self._create()
        with self.assertRaises(AccessError):
            session._mark_used(now=T0, token=None)
        with self.assertRaises(ValidationError):
            self._create(idle=0)
        with self.assertRaises(ValidationError):
            self._create(session_key='short')

    def test_private_model_is_not_reachable_through_acl(self):
        admin = self.env.ref('base.user_admin')
        with self.assertRaises(AccessError):
            self.Session.with_user(admin).search([])
