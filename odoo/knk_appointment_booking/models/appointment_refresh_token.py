# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Private refresh-token generations and their replay/lineage rules.

Only the SHA-256 digest of a refresh token is stored.  Tokens are deterministic
for a ``(session_key, generation)`` pair, which is what makes the frozen
previous-generation grace window possible without persisting plaintext: the
server re-derives the very same successor token from the key carried by the
presented signed token and the session's current generation.

Frozen rotation rules enforced here:

* only the current generation rotates;
* the immediately previous generation is replayable for 60 seconds after it
  was superseded, and repeated replay returns the same successor token;
* grace replay never rotates, never issues a different token and never extends
  the session idle or absolute expiry;
* reusing ``current - 2`` or older, or the previous generation after its grace
  window, revokes the whole session lineage;
* ``device_id`` / IP are telemetry only and play no part in validation.

Rows are never deleted by the cleanup cron: they are replay/lineage evidence
for the lifetime of the session and are removed only by the database cascade
if an administrative data-retention decision eventually deletes the session.
"""

from datetime import timedelta
import hmac

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError


class AppointmentRefreshToken(models.Model):
    _name = 'appointment.refresh.token'
    _description = 'Appointment Refresh Token Generation'
    _order = 'session_id, generation desc'
    _rec_name = None

    _INTERNAL_TOKEN = object()

    # Frozen authentication parameter: previous-generation replay grace.
    GRACE_SECONDS = 60

    OUTCOME_ROTATED = 'rotated'
    OUTCOME_GRACE = 'grace'
    OUTCOME_REUSED = 'reused'
    OUTCOME_EXPIRED = 'expired'
    OUTCOME_REVOKED = 'revoked'
    OUTCOME_INVALID = 'invalid'

    _session_generation_uniq = models.UniqueIndex(
        '(session_id, generation)',
        "A session can have only one token per generation.",
    )
    _token_hash_uniq = models.UniqueIndex(
        '(token_hash)',
        "The refresh token digest must be unique.",
    )
    _generation_positive = models.Constraint(
        'CHECK(generation >= 1)',
        "The refresh token generation must be positive.",
    )
    _grace_ordering = models.Constraint(
        'CHECK(grace_until IS NULL OR grace_until >= issued_at)',
        "The grace window cannot end before the token was issued.",
    )

    session_id = fields.Many2one(
        'appointment.auth.session', required=True, index=True,
        ondelete='restrict', copy=False, groups='base.group_system')
    generation = fields.Integer(
        required=True, copy=False,
        help="Monotonic generation number inside the session lineage.")
    token_hash = fields.Char(
        required=True, size=64, copy=False, groups='base.group_system',
        help="SHA-256 digest of the opaque refresh token.")
    issued_at = fields.Datetime(
        required=True, default=fields.Datetime.now, index=True, copy=False)
    grace_until = fields.Datetime(
        copy=False,
        help="End of the replayable grace window, set when this generation is "
             "superseded by its successor.")
    revoked_at = fields.Datetime(copy=False)
    revoke_reason = fields.Selection(
        [('reuse', 'Refresh Token Reuse'),
         ('lru_evicted', 'Session Limit Reached')], copy=False)
    kid = fields.Char(
        copy=False, groups='base.group_system',
        help="Signing key identifier (kid) that issued this refresh-token "
             "generation. Null for legacy v1 tokens issued under the legacy "
             "secret. Never exposed to clients.")

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(
            _('Refresh tokens are managed by the authentication service.'))

    def write(self, vals):
        raise AccessError(
            _('Refresh tokens are managed by the authentication service.'))

    def unlink(self):
        raise AccessError(
            _('Refresh token generations are retained for replay protection.'))

    def _check_internal(self, token):
        if token is not self._INTERNAL_TOKEN:
            raise AccessError(
                _('Refresh tokens are managed by the authentication '
                  'service.'))

    def _write_internal(self, values, token=None):
        self._check_internal(token)
        return super().write(values)

    @api.model
    def _issue_initial(self, session, session_key, secret, now=None,
                       token=None):
        """Create generation 1 for a freshly-created session.

        ``session_key`` is the raw key returned by
        ``appointment.auth.session._create_session``; it is only used to build
        the signed token and is never persisted.
        """
        self._check_internal(token)
        from ..services.auth_security import (
            build_refresh_token, hash_token)
        session.ensure_one()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        if session.state != 'active' or session._is_expired(now):
            raise ValidationError(_('The session is no longer active.'))
        if not hmac.compare_digest(
                hash_token(session_key), session.session_key_hash):
            raise ValidationError(_('The session key is invalid.'))
        generation = session.generation
        if self.search_count([
                ('session_id', '=', session.id),
                ('generation', '=', generation)]):
            raise ValidationError(
                _('This session generation already has a refresh token.'))
        refresh_token = build_refresh_token(
            secret, session_key, generation)
        self._create_generation(
            session, generation, hash_token(refresh_token), now)
        return refresh_token

    @api.model
    def _create_generation(self, session, generation, token_hash, issued_at,
                           kid=None):
        values = {
            'session_id': session.id,
            'generation': generation,
            'token_hash': token_hash,
            'issued_at': issued_at,
        }
        if kid is not None:
            values['kid'] = kid
        return super().create(values)

    @api.model
    def _consume_refresh(self, refresh_token, secret=None, now=None, token=None):
        """Validate and rotate one refresh token in a single atomic step.

        ``secret`` is kept for the legacy single-secret path.  When omitted the
        token is verified against the configured versioned keyring: legacy v1
        tokens verify only with the explicitly configured legacy key and v2
        tokens verify only with the key named by their kid.  Verification
        never tries more than one key.

        Returns ``(outcome, session, successor_token)``.  ``outcome`` is one
        of the ``OUTCOME_*`` constants.

        Revocation safety: malformed tokens, unknown kids, disabled kids and
        invalid signatures fail closed as ``OUTCOME_INVALID`` *before* any
        session lookup, so they never touch the session or its lineage.  Only
        a cryptographically verified token that meets the approved replay
        criteria (current-minus-two or older, or previous generation outside
        its grace window) may revoke the session/refresh lineage.
        """
        self._check_internal(token)
        from ..services.auth_security import (hash_token, verify_refresh_token)
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())

        use_keyring = secret is None
        kid_used = None
        if use_keyring:
            claims, _kid_used, secret_used, error = verify_refresh_token(
                refresh_token, env=self.env)
            if error:
                empty = self.env['appointment.auth.session']
                return self.OUTCOME_INVALID, empty, None
            kid_used = _kid_used
        else:
            from ..services.auth_security import parse_refresh_token
            claims = parse_refresh_token(secret, refresh_token)
            if not claims:
                empty = self.env['appointment.auth.session']
                return self.OUTCOME_INVALID, empty, None
            secret_used = secret

        session_model = self.env['appointment.auth.session']
        session = session_model.search([
            ('session_key_hash', '=', hash_token(claims['session_key'])),
        ], limit=1)
        if not session:
            return self.OUTCOME_INVALID, session_model, None

        # Serialize rotation and reuse handling for this session.  Two
        # concurrent requests presenting the current generation must not both
        # rotate; the loser observes the new generation and takes the grace
        # path, returning the same successor token.
        self.env.cr.execute(
            'SELECT id FROM appointment_auth_session WHERE id = %s '
            'FOR UPDATE', [session.id])
        session.invalidate_recordset()

        if session.state == 'revoked':
            return self.OUTCOME_REVOKED, session, None
        if session.state != 'active' or session._is_expired(now):
            return self.OUTCOME_EXPIRED, session, None

        generation = claims['generation']
        row = self.search([
            ('session_id', '=', session.id),
            ('generation', '=', generation),
        ], limit=1)
        if not row:
            # A correctly signed token without its generation row is a
            # lineage anomaly, never a valid refresh.
            self._revoke_lineage(session, now, token=token)
            return self.OUTCOME_REUSED, session, None
        if row.revoked_at:
            return self.OUTCOME_REVOKED, session, None
        if not hmac.compare_digest(
                hash_token(refresh_token), row.token_hash):
            self._revoke_lineage(session, now, token=token)
            return self.OUTCOME_REUSED, session, None

        if generation == session.generation:
            if row.grace_until:
                # The session is at this generation but the row was already
                # superseded: the lineage was manipulated.  Fail closed.
                self._revoke_lineage(session, now, token=token)
                return self.OUTCOME_REUSED, session, None
            successor_token, new_kid = self._build_successor_token(
                secret_used, claims, session.generation + 1,
                kid_used, use_keyring)
            self._create_generation(
                session, session.generation + 1,
                hash_token(successor_token), now, kid=new_kid)
            row._write_internal({
                'grace_until': now + timedelta(seconds=self.GRACE_SECONDS),
            }, token=token)
            session._advance_generation(
                session.generation + 1, now=now,
                token=session._INTERNAL_TOKEN)
            return self.OUTCOME_ROTATED, session, successor_token

        if generation == session.generation - 1 \
                and row.grace_until and now <= row.grace_until:
            # Frozen grace replay: no rotation, no session write, so neither
            # the idle nor the absolute expiry is extended.  The successor is
            # rebuilt from the current generation's own row so the identical
            # token is returned even after a key rotation.
            successor_row = self.search([
                ('session_id', '=', session.id),
                ('generation', '=', session.generation),
            ], limit=1)
            if not successor_row or successor_row.revoked_at:
                self._revoke_lineage(session, now, token=token)
                return self.OUTCOME_REUSED, session, None
            successor_token = self._rebuild_generation_token(
                successor_row, claims['session_key'], secret_used, kid_used,
                use_keyring)
            if successor_token is None:
                # The issuance key for the current generation was retired or
                # disabled (for example by emergency key disable).  The session
                # stays active but cannot be rotated without reauthentication.
                return self.OUTCOME_INVALID, session, None
            return self.OUTCOME_GRACE, session, successor_token

        # current - 2 or older, or the previous generation outside its grace
        # window: token theft/reuse, revoke the whole lineage.
        self._revoke_lineage(session, now, token=token)
        return self.OUTCOME_REUSED, session, None

    def _build_successor_token(self, secret_used, claims, generation,
                               kid_used, use_keyring):
        """Build the successor refresh token for one generation.

        When v2 issuance is enabled and an active key exists, the successor is
        issued under the active key only (a previous verification key never
        issues new tokens).  Otherwise the successor is issued under the key
        that verified the presented token, in the same format, which preserves
        safe legacy behavior when v2 issuance is disabled.
        """
        from ..services.auth_security import (
            build_refresh_token, build_refresh_token_v2, get_active_key,
            is_v2_issuance_enabled)
        if use_keyring and is_v2_issuance_enabled():
            active = get_active_key()
            if active is not None:
                active_kid, active_secret = active
                return (
                    build_refresh_token_v2(
                        active_secret, active_kid,
                        claims['session_key'], generation), active_kid)
        if kid_used is None:
            return build_refresh_token(
                secret_used, claims['session_key'], generation), None
        return build_refresh_token_v2(
            secret_used, kid_used, claims['session_key'], generation), kid_used

    def _rebuild_generation_token(self, row, session_key, secret_used,
                                  kid_used, use_keyring):
        """Rebuild the token stored for one generation row.

        Used for grace-window replay: the successor is recomputed from the
        row's own kid so replay returns the identical token issued at
        rotation, even after a key rotation.  Returns ``None`` when the row's
        issuance key is no longer available (retired or disabled), in which
        case the session stays active but requires reauthentication.
        """
        from ..services.auth_security import (
            AuthKeyringError, AuthSecurityError, build_refresh_token,
            build_refresh_token_v2, secret_for_kid)
        if not use_keyring:
            return build_refresh_token(
                secret_used, session_key, row.generation)
        try:
            secret = secret_for_kid(row.kid, env=self.env)
        except (AuthKeyringError, AuthSecurityError):
            return None
        if secret is None:
            return None
        if row.kid is None:
            return build_refresh_token(secret, session_key, row.generation)
        return build_refresh_token_v2(
            secret, row.kid, session_key, row.generation)

    def _revoke_lineage(self, session, now, token=None):
        """Revoke every generation and the session that owns them."""
        self._check_internal(token)
        rows = self.search([
            ('session_id', '=', session.id),
            ('revoked_at', '=', False),
        ])
        if rows:
            rows._write_internal({
                'revoked_at': now,
                'revoke_reason': 'reuse',
            }, token=token)
        session._revoke(
            'refresh_reuse', now=now, token=session._INTERNAL_TOKEN)
        return len(rows)
