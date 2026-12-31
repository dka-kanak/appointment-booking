# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Private customer authentication sessions for the mobile API.

A session is the server-side authority for one authenticated customer on one
device.  The customer is always an Odoo ``res.partner`` resolved on the
server; no ``res.users`` account is created for customers and no client
supplied identifier is accepted as identity.

Security properties:

* only hashes of authentication material are persisted: the random session
  key exists solely inside the signed refresh token, its SHA-256 digest is
  stored here, and the access token is stored hashed;
* the model has no ACL entry, generic create/write/unlink calls raise
  ``AccessError`` and every helper is underscore-private, so it is not
  reachable through RPC;
* the frozen six-session LRU policy is enforced here: creating a seventh
  active session revokes the least recently used one for that customer;
* expired sessions are transitioned to ``expired`` by the cleanup cron but the
  rows are preserved as audit evidence, because no post-expiry retention
  period has been approved.

Session lifetimes are **policy inputs supplied by the authentication service**
(``idle_timeout_seconds`` / ``absolute_timeout_seconds``).  The model only
stores the resulting ``idle_expires_at`` / ``expires_at`` timestamps, so WP1
does not introduce an unapproved lifetime or retention value.
"""

from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError


class AppointmentAuthSession(models.Model):
    _name = 'appointment.auth.session'
    _description = 'Appointment Customer Auth Session'
    _order = 'last_used_at desc, id desc'
    _rec_name = None

    _INTERNAL_TOKEN = object()

    # Frozen authentication parameter: at most six active sessions per
    # customer, least recently used revoked first.
    MAX_ACTIVE_SESSIONS = 6
    CLEANUP_BATCH_SIZE = 500
    # Activity timestamp write throttle: at most once per 5 minutes
    # (300 seconds) per session.
    ACTIVITY_THROTTLE_SECONDS = 300

    _session_key_hash_uniq = models.UniqueIndex(
        '(session_key_hash)',
        "The session key digest must be unique.",
    )
    _access_token_hash_uniq = models.UniqueIndex(
        '(access_token_hash)',
        "The access token digest must be unique.",
    )
    _generation_positive = models.Constraint(
        'CHECK(generation >= 1)',
        "The session token generation must be positive.",
    )
    _timeouts_positive = models.Constraint(
        'CHECK(idle_timeout_seconds > 0 AND absolute_timeout_seconds > 0)',
        "The session timeouts must be positive.",
    )
    _expiry_ordering = models.Constraint(
        'CHECK(expires_at > created_at AND idle_expires_at <= expires_at)',
        "The session idle expiry must not exceed its absolute expiry.",
    )

    customer_id = fields.Many2one(
        'res.partner', required=True, index=True, ondelete='restrict',
        copy=False, groups='base.group_system',
        help="Server-side resolved customer identity. Never supplied by the "
             "client and never backed by a customer res.users account.")
    session_key_hash = fields.Char(
        required=True, size=64, copy=False, groups='base.group_system',
        help="SHA-256 digest of the random session key embedded in signed "
             "refresh tokens. The key itself is never persisted.")
    access_token_hash = fields.Char(
        size=64, copy=False, groups='base.group_system',
        help="SHA-256 digest of the current opaque access token.")
    access_token_expires_at = fields.Datetime(copy=False)
    generation = fields.Integer(
        required=True, default=1, copy=False,
        help="Current refresh-token generation for this session.")
    state = fields.Selection(
        [('active', 'Active'),
         ('revoked', 'Revoked'),
         ('expired', 'Expired')],
        required=True, default='active', index=True, copy=False)
    idle_timeout_seconds = fields.Integer(
        required=True, copy=False,
        help="Idle timeout policy supplied by the authentication service.")
    absolute_timeout_seconds = fields.Integer(
        required=True, copy=False,
        help="Absolute timeout policy supplied by the authentication service.")
    device_id = fields.Char(
        copy=False,
        help="Client device identifier used for display/telemetry only. It is "
             "never used as authentication identity.")
    device_label = fields.Char(copy=False)
    platform = fields.Char(copy=False)
    ip_hash = fields.Char(
        size=64, copy=False, groups='base.group_system',
        help="Digest of the source IP address, telemetry only.")
    created_at = fields.Datetime(
        required=True, default=fields.Datetime.now, index=True, copy=False)
    last_used_at = fields.Datetime(required=True, copy=False)
    idle_expires_at = fields.Datetime(required=True, index=True, copy=False)
    expires_at = fields.Datetime(required=True, index=True, copy=False)
    revoked_at = fields.Datetime(copy=False)
    revoke_reason = fields.Selection(
        [('logout', 'Logout'),
         ('logout_all', 'Logout All Devices'),
         ('lru_evicted', 'Session Limit Reached'),
         ('refresh_reuse', 'Refresh Token Reuse'),
         ('expired', 'Expired')],
        copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(
            _('Authentication sessions are managed by the authentication '
              'service.'))

    def write(self, vals):
        raise AccessError(
            _('Authentication sessions are managed by the authentication '
              'service.'))

    def unlink(self):
        raise AccessError(
            _('Authentication sessions are retained as audit evidence.'))

    def _check_internal(self, token):
        if token is not self._INTERNAL_TOKEN:
            raise AccessError(
                _('Authentication sessions are managed by the authentication '
                  'service.'))

    def _write_internal(self, values, token=None):
        self._check_internal(token)
        return super().write(values)

    def _is_expired(self, now):
        return self.expires_at <= now or self.idle_expires_at <= now

    @api.model
    def _create_session(self, customer, idle_timeout_seconds,
                        absolute_timeout_seconds, now=None, device_id=None,
                        device_label=None, platform=None, ip_hash=None,
                        session_key=None, token=None):
        """Create one active session and return ``(session, session_key)``.

        The returned session key is the only copy of the material and must be
        placed in the client's refresh token; only its digest is stored.
        ``idle_timeout_seconds`` and ``absolute_timeout_seconds`` are supplied
        by the caller so no lifetime policy is hard-coded in this layer.
        ``customer`` must be resolved server-side from the verified
        authentication identity; a client-supplied partner id is never
        accepted as identity.
        """
        self._check_internal(token)
        if getattr(customer, '_name', None) != 'res.partner' \
                or len(customer) != 1 or not customer.exists():
            raise ValidationError(
                _('The customer must be an existing partner record.'))
        if idle_timeout_seconds <= 0 or absolute_timeout_seconds <= 0:
            raise ValidationError(_('The session timeouts must be positive.'))
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())

        from ..services.auth_security import (
            generate_session_key, hash_token)
        session_key = session_key or generate_session_key()
        if not isinstance(session_key, str) or len(session_key) != 64:
            raise ValidationError(_('The session key is invalid.'))

        expires_at = now + timedelta(seconds=absolute_timeout_seconds)
        idle_expires_at = min(
            now + timedelta(seconds=idle_timeout_seconds), expires_at)
        session = super().create({
            'customer_id': customer.id,
            'session_key_hash': hash_token(session_key),
            'generation': 1,
            'state': 'active',
            'idle_timeout_seconds': idle_timeout_seconds,
            'absolute_timeout_seconds': absolute_timeout_seconds,
            'device_id': device_id or False,
            'device_label': device_label or False,
            'platform': platform or False,
            'ip_hash': ip_hash or False,
            'created_at': now,
            'last_used_at': now,
            'idle_expires_at': idle_expires_at,
            'expires_at': expires_at,
        })
        # Enforce the frozen six-session LRU policy atomically with creation.
        session._enforce_session_limit(now=now, token=token)
        return session, session_key

    def _enforce_session_limit(self, now=None, token=None):
        """Revoke least recently used sessions above the six-session limit."""
        self._check_internal(token)
        self.ensure_one()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())

        # Serialize concurrent logins for the same customer so two requests
        # cannot both observe five sessions and leave seven active.
        self.env.cr.execute(
            'SELECT id FROM res_partner WHERE id = %s FOR UPDATE',
            [self.customer_id.id])
        self.invalidate_recordset()

        # Expired-but-still-active rows must not occupy one of the six slots
        # or be preferred over a usable session by the LRU ordering.  They are
        # transitioned to ``expired`` (the row is retained for audit) before
        # the live set is counted.
        stale = self.search([
            ('customer_id', '=', self.customer_id.id),
            ('state', '=', 'active'),
            '|',
            ('expires_at', '<=', now),
            ('idle_expires_at', '<=', now),
        ])
        if stale:
            stale._write_internal({
                'state': 'expired',
                'revoked_at': now,
                'revoke_reason': 'expired',
                'access_token_hash': False,
                'access_token_expires_at': False,
            }, token=token)

        active = self.search([
            ('customer_id', '=', self.customer_id.id),
            ('state', '=', 'active'),
        ], order='last_used_at asc, id asc')
        excess_count = len(active) - self.MAX_ACTIVE_SESSIONS
        if excess_count <= 0:
            return 0
        excess = active[:excess_count]
        excess._write_internal({
            'state': 'revoked',
            'revoked_at': now,
            'revoke_reason': 'lru_evicted',
            'access_token_hash': False,
            'access_token_expires_at': False,
        }, token=token)

        # Revoke refresh-token generations for evicted sessions so no active
        # refresh token can revive an LRU-evicted session.  Session rows and
        # refresh-token lineage rows are preserved as audit evidence.
        Refresh = self.env['appointment.refresh.token']
        for session in excess:
            rows = Refresh.search([
                ('session_id', '=', session.id),
                ('revoked_at', '=', False),
            ])
            if rows:
                rows._write_internal({
                    'revoked_at': now,
                    'revoke_reason': 'lru_evicted',
                }, token=Refresh._INTERNAL_TOKEN)

        return len(excess)

    def _revoke(self, reason, now=None, token=None):
        """Revoke the session and invalidate its current access token."""
        self._check_internal(token)
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        active = self.filtered(lambda record: record.state == 'active')
        if active:
            active._write_internal({
                'state': 'revoked',
                'revoked_at': now,
                'revoke_reason': reason,
                'access_token_hash': False,
                'access_token_expires_at': False,
            }, token=token)
        return len(active)

    @api.model
    def _revoke_all(self, customer, reason, now=None, token=None):
        """Revoke every active session of one customer (logout-all)."""
        self._check_internal(token)
        sessions = self.search([
            ('customer_id', '=', customer.id),
            ('state', '=', 'active'),
        ])
        if sessions:
            sessions._revoke(reason, now=now, token=token)
        return len(sessions)

    def _mark_used(self, now=None, token=None):
        """Slide the idle expiry of a usable session, subject to the
        activity write throttle (at most once per 300 seconds).

        Returns ``False`` when the session is no longer usable.  Grace-window
        refresh replays must not call this helper, which is why the refresh
        model only advances the sliding window on a real rotation.

        The activity write is performed with a single atomic UPDATE whose
        WHERE clause includes the throttle condition.  This guarantees that
        two independent transactions authenticating the same session within
        the throttle interval cannot both perform redundant writes: only the
        first transaction to commit updates the row; the second observes the
        refreshed ``last_used_at`` and skips the write.
        """
        self._check_internal(token)
        self.ensure_one()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        if self.state != 'active':
            return False
        if self._is_expired(now):
            self._write_internal({
                'state': 'expired',
                'revoked_at': now,
                'revoke_reason': 'expired',
                'access_token_hash': False,
                'access_token_expires_at': False,
            }, token=token)
            return False

        # Fast path: activity is already current within the throttle window.
        if self.last_used_at:
            last_used = fields.Datetime.to_datetime(self.last_used_at)
            if (now - last_used).total_seconds() < self.ACTIVITY_THROTTLE_SECONDS:
                return True

        idle_expires_at = min(
            now + timedelta(seconds=self.idle_timeout_seconds),
            self.expires_at)

            # Atomic UPDATE with throttle condition: only write if the session
            # is still active, not expired, and the previous activity timestamp
            # is older than the throttle interval.  Under READ COMMITTED, a
            # concurrent transaction that already updated the row will cause
            # this WHERE clause to match zero rows.
        self.env.cr.execute(
            """
            UPDATE appointment_auth_session
            SET last_used_at = %s, idle_expires_at = %s,
                write_date = %s, write_uid = %s
            WHERE id = %s
              AND state = 'active'
              AND (last_used_at IS NULL
                   OR last_used_at <= %s - interval '300 seconds')
              AND expires_at > %s
              AND idle_expires_at > %s
            """,
            [now, idle_expires_at, now, self.env.uid or 1, self.id,
             now, now, now])
        self.invalidate_recordset()
        return self.env.cr.rowcount > 0

    def _advance_generation(self, generation, now=None, token=None):
        """Move the session to the next refresh generation and slide idle."""
        self._check_internal(token)
        self.ensure_one()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        if self.state != 'active' or self._is_expired(now):
            raise ValidationError(_('The session is no longer active.'))
        if generation != self.generation + 1:
            raise ValidationError(
                _('The refresh generation must advance by exactly one.'))
        idle_expires_at = min(
            now + timedelta(seconds=self.idle_timeout_seconds),
            self.expires_at)
        self._write_internal({
            'generation': generation,
            'last_used_at': now,
            'idle_expires_at': idle_expires_at,
        }, token=token)
        return True

    def _issue_access_token(self, ttl_seconds, now=None, token=None,
                            touch=True):
        """Generate, store hashed and return a new opaque access token.

        ``touch=False`` keeps ``last_used_at`` / ``idle_expires_at``
        unchanged.  The refresh grace path must use it, because the frozen
        rule forbids a grace-window replay from extending idle or absolute
        expiry.
        """
        self._check_internal(token)
        self.ensure_one()
        if ttl_seconds <= 0:
            raise ValidationError(
                _('The access token lifetime must be positive.'))
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        if self.state != 'active' or self._is_expired(now):
            raise ValidationError(_('The session is no longer active.'))

        from ..services.auth_security import (
            generate_opaque_token, hash_token)
        access_token = generate_opaque_token()
        values = {
            'access_token_hash': hash_token(access_token),
            'access_token_expires_at': now + timedelta(seconds=ttl_seconds),
        }
        if touch:
            # Activity write throttle: only slide last_used_at / idle_expiry
            # if the previous activity timestamp is older than the throttle
            # interval.  This mirrors _mark_used and prevents redundant writes
            # when access tokens are re-issued within the throttle window.
            if not self.last_used_at or \
                    (now - fields.Datetime.to_datetime(self.last_used_at)
                     ).total_seconds() >= self.ACTIVITY_THROTTLE_SECONDS:
                values.update({
                    'last_used_at': now,
                    'idle_expires_at': min(
                        now + timedelta(seconds=self.idle_timeout_seconds),
                        self.expires_at),
                })
        self._write_internal(values, token=token)
        return access_token

    @api.model
    def _authenticate_access_token(self, access_token, now=None, token=None):
        """Return the live session for an access token, or an empty recordset.

        A successful call is session activity, so the sliding idle expiry is
        updated.  The raw token is hashed before the indexed lookup and is
        never written to the database or logs.

        This legacy contract is preserved exactly; callers that must
        distinguish an expired access token from an invalid/revoked one
        use ``_authenticate_access_token_detailed``.
        """
        session, _outcome = self._authenticate_access_token_detailed(
            access_token, now=now, token=token)
        return session

    @api.model
    def _authenticate_access_token_detailed(self, access_token, now=None,
                                              token=None):
        """Authenticate an access token, returning ``(session, outcome)``.

        ``outcome`` is one of:

        * ``'authenticated'`` — the token is live; ``session`` is the
          session recordset and the call counts as session activity.
        * ``'expired'`` — the token's hash matches a still-active,
          non-expired session, but the access token itself has expired
          (``access_token_expires_at`` missing or in the past).  Only a
          holder of the genuine token can reach this outcome, so mapping
          it to ``401 TOKEN_EXPIRED`` (API_SPEC §1.6) leaks nothing about
          token/session existence to anyone else.
        * ``'invalid'`` — everything else: malformed, unknown, revoked,
          LRU-evicted or session-expired tokens.  Revocation and session
          expiry clear the stored hash, so such tokens are
          indistinguishable from unknown ones and map to
          ``401 UNAUTHENTICATED`` with no existence oracle.

        Failed outcomes perform no state mutation, exactly as the legacy
        ``_authenticate_access_token`` behaved.
        """
        self._check_internal(token)
        from ..services.auth_security import hash_token
        if not isinstance(access_token, str) or not access_token:
            return self.browse(), 'invalid'
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        session = self.search([
            ('access_token_hash', '=', hash_token(access_token)),
        ], limit=1)
        if not session:
            return self.browse(), 'invalid'
        if session.state != 'active' or session._is_expired(now):
            return self.browse(), 'invalid'
        if not session.access_token_expires_at \
                or session.access_token_expires_at <= now:
            return self.browse(), 'expired'
        if not session._mark_used(now=now, token=token):
            return self.browse(), 'invalid'
        return session, 'authenticated'

    @api.model
    def _cleanup_batch(self, batch_size=None, now=None):
        """Expire one bounded batch of unusable sessions.

        Rows are preserved: no post-expiry retention has been approved, so
        deleting them would destroy authentication audit evidence.  The
        operation is idempotent (only ``active`` rows are selected) and never
        touches a live session.
        """
        batch_size = batch_size or self.CLEANUP_BATCH_SIZE
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        sessions = self.search([
            ('state', '=', 'active'),
            '|',
            ('expires_at', '<=', now),
            ('idle_expires_at', '<=', now),
        ], limit=batch_size, order='id')
        if sessions:
            sessions._write_internal({
                'state': 'expired',
                'revoked_at': now,
                'revoke_reason': 'expired',
                'access_token_hash': False,
                'access_token_expires_at': False,
            }, token=self._INTERNAL_TOKEN)
        return len(sessions)
