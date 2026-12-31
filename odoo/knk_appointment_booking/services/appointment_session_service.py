# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Customer authentication session service layer.

Orchestrates the private ``appointment.auth.session`` model with the
approved WP2-C session lifetime policies:

* Session idle expiry: 30 days (2592000 seconds);
* Session absolute expiry: 90 days (7776000 seconds);
* Activity timestamp write throttle: at most once per 5 minutes
  (300 seconds);
* Maximum active sessions per customer: 6, LRU eviction.

This service is the canonical entry point for session lifecycle operations.
Authentication controllers delegate to it; callers must not invoke the
underlying model's private methods directly with arbitrary timeout values,
because the service alone supplies the approved defaults.

Security properties:

* customer identity is always an Odoo ``res.partner`` resolved server-side;
  no client-supplied identifier is accepted;
* only hashes of tokens are persisted; plaintext session keys and access
  tokens exist only at issuance time;
* the model has no ACL entry and blocks generic ORM mutation; every helper
  is underscore-private and internal-token guarded;
* session rows are preserved as audit evidence; they are never deleted by
  cleanup;
* refresh-token lineage rows are preserved as replay/lineage evidence.
"""

from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError

from ..services.auth_security import hash_token

# Approved WP2-C session lifetime policy values (product owner security
# policy).  These are centrally defined here so no caller can bypass them
# by supplying different timeout values to the underlying model methods.
ACCESS_TOKEN_TTL_SECONDS = 1800              # 30 minutes
SESSION_IDLE_TIMEOUT_SECONDS = 2592000       # 30 days
SESSION_ABSOLUTE_TIMEOUT_SECONDS = 7776000   # 90 days
SESSION_ACTIVITY_THROTTLE_SECONDS = 300      # 5 minutes
SESSION_MAX_ACTIVE_SESSIONS = 6


class SessionServiceError(Exception):
    """Stable domain error for session operations."""

    def __init__(self, code, message, http_status=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


class AppointmentSessionService(models.AbstractModel):
    _name = 'appointment.session.service'
    _description = 'Appointment Session Service'

    @api.model
    def _session_model(self):
        return self.env['appointment.auth.session']

    @api.model
    def _refresh_model(self):
        return self.env['appointment.refresh.token']

    # ------------------------------------------------------------------
    # Session creation
    # ------------------------------------------------------------------

    @api.model
    def create_session(self, customer, now=None, device_id=None,
                       device_label=None, platform=None, ip_hash=None,
                       session_key=None, token=None):
        """Create one active session with the approved lifetime defaults.

        Returns ``(session, session_key, access_token)``.  The session key
        is the only copy of the plaintext material and must be embedded in
        the client's refresh token; only its digest is stored.  The access
        token is the only copy of the plaintext access token; only its
        digest is stored.

        ``customer`` must be resolved server-side from the verified
        authentication identity.  A client-supplied partner id is never
        accepted as identity.
        """
        Session = self._session_model()
        TOKEN = Session._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())

        session, session_key = Session._create_session(
            customer,
            idle_timeout_seconds=SESSION_IDLE_TIMEOUT_SECONDS,
            absolute_timeout_seconds=SESSION_ABSOLUTE_TIMEOUT_SECONDS,
            now=now, device_id=device_id, device_label=device_label,
            platform=platform, ip_hash=ip_hash,
            session_key=session_key, token=TOKEN)

        access_token = session._issue_access_token(
            ACCESS_TOKEN_TTL_SECONDS, now=now, token=TOKEN, touch=True)

        return session, session_key, access_token

    # ------------------------------------------------------------------
    # Access token issuance and authentication
    # ------------------------------------------------------------------

    @api.model
    def issue_access_token(self, session, ttl_seconds=None, now=None,
                           touch=True, token=None):
        """Issue a new opaque access token for a session.

        ``ttl_seconds`` defaults to ``ACCESS_TOKEN_TTL_SECONDS`` (1800s /
        30 minutes), distinct from the 30-day session idle window.
        ``touch=False`` leaves ``last_used_at`` and ``idle_expires_at``
        unchanged (used by refresh-grace replays).
        """
        Session = self._session_model()
        TOKEN = Session._INTERNAL_TOKEN
        session.ensure_one()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        ttl_seconds = ttl_seconds or ACCESS_TOKEN_TTL_SECONDS
        return session._issue_access_token(
            ttl_seconds, now=now, token=TOKEN, touch=touch)

    # Outcomes of authenticate_access_token_detailed (T6.2).  'expired'
    # is reported only when the presented token's hash matches a live
    # session whose access token has expired; unknown, revoked and
    # session-expired tokens are all 'invalid' and indistinguishable.
    OUTCOME_AUTHENTICATED = 'authenticated'
    OUTCOME_EXPIRED = 'expired'
    OUTCOME_INVALID = 'invalid'

    @api.model
    def authenticate_access_token(self, access_token, now=None, token=None):
        """Return the live session for an access token, or an empty recordset.

        A successful call is session activity: the sliding idle expiry is
        updated subject to the activity write throttle.  Invalid tokens
        return an empty recordset without any state mutation.

        This legacy contract is preserved exactly; HTTP callers that must
        distinguish ``401 TOKEN_EXPIRED`` from ``401 UNAUTHENTICATED``
        (API_SPEC §1.6) use ``authenticate_access_token_detailed``.
        """
        session, _outcome = self.authenticate_access_token_detailed(
            access_token, now=now, token=token)
        return session

    @api.model
    def authenticate_access_token_detailed(self, access_token, now=None,
                                             token=None):
        """Authenticate an access token, returning ``(session, outcome)``.

        ``outcome`` is one of the ``OUTCOME_*`` constants on this class.
        A successful call is session activity (sliding idle expiry,
        throttled); failed outcomes mutate no state.  The raw token is
        never logged or persisted by this layer.
        """
        Session = self._session_model()
        TOKEN = Session._INTERNAL_TOKEN
        if not isinstance(access_token, str) or not access_token:
            return self.env['appointment.auth.session'], self.OUTCOME_INVALID
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        session, outcome = Session._authenticate_access_token_detailed(
            access_token, now=now, token=TOKEN)
        return session, outcome

    # ------------------------------------------------------------------
    # Activity update (throttled)
    # ------------------------------------------------------------------

    @api.model
    def mark_activity(self, session, now=None, token=None):
        """Record session activity subject to the 5-minute write throttle.

        Returns ``True`` when the session is usable and activity was
          recorded (or already current within the throttle window);
        returns ``False`` when the session is not usable.
        """
        Session = self._session_model()
        TOKEN = Session._INTERNAL_TOKEN
        session.ensure_one()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        return session._mark_used(now=now, token=TOKEN)

    # ------------------------------------------------------------------
    # Revocation
    # ------------------------------------------------------------------

    @api.model
    def revoke_session(self, session, reason, now=None, token=None):
        """Revoke one session and invalidate its access token.

        Idempotent: revoking an already-revoked session is a no-op.
        """
        TOKEN = type(session)._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        return session._revoke(reason, now=now, token=TOKEN)

    @api.model
    def revoke_all_sessions(self, customer, reason, now=None, token=None):
        """Revoke every active session of one customer (logout-all)."""
        Session = self._session_model()
        TOKEN = Session._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        return Session._revoke_all(customer, reason, now=now, token=TOKEN)

    @api.model
    def logout_session(self, session, now=None, token=None):
        """Logout one session (revoke with reason ``logout``)."""
        return self.revoke_session(session, 'logout', now=now, token=token)

    @api.model
    def logout_all_sessions(self, customer, now=None, token=None):
        """Logout all sessions of one customer (revoke-all with reason ``logout_all``)."""
        return self.revoke_all_sessions(customer, 'logout_all', now=now, token=token)

    # ------------------------------------------------------------------
    # Refresh token rotation
    # ------------------------------------------------------------------

    @api.model
    def refresh_access_token(self, refresh_token, now=None, token=None):
        """Validate and rotate one refresh token.

        Delegates to ``appointment.refresh.token._consume_refresh`` (keyring
        based: no signing secret is passed here) and, on a successful rotation
        or grace replay, issues the paired opaque access token.  Returns a
        dictionary with keys ``outcome``, ``session``, ``access_token`` and
        ``refresh_token``.  ``outcome`` is one of the refresh-token model's
        ``OUTCOME_*`` constants.

        Invalid, unknown, disabled or malformed presentations return an
        ``OUTCOME_INVALID`` outcome with no tokens and never revoke the
        session.  Only a cryptographically verified old-generation replay
        that meets the approved refresh policy revokes the session lineage.
        Grace replays never slide the session idle or absolute expiry.
        """
        Session = self._session_model()
        Refresh = self._refresh_model()
        TOKEN = Session._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        outcome, session, successor = Refresh._consume_refresh(
            refresh_token, now=now, token=Refresh._INTERNAL_TOKEN)
        if outcome in (Refresh.OUTCOME_ROTATED, Refresh.OUTCOME_GRACE):
            access_token = session._issue_access_token(
                ACCESS_TOKEN_TTL_SECONDS, now=now, token=TOKEN,
                touch=(outcome == Refresh.OUTCOME_ROTATED))
            return {
                'outcome': outcome,
                'session': session,
                'access_token': access_token,
                'refresh_token': successor,
            }
        return {
            'outcome': outcome,
            'session': session,
            'access_token': None,
            'refresh_token': None,
        }
