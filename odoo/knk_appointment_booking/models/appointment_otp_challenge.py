# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Private one-time-password challenges for customer authentication.

Rows are created, verified and deleted only through the explicit internal
helpers used by the authentication service and the cleanup cron.  The model
has no ACL entry, rejects generic ORM create/write/unlink calls and stores
only an HMAC digest of the code, never the plaintext OTP.

Approved authentication policy values (product owner WP2 security policy):

* OTP validity: 300 seconds;
* maximum wrong attempts: 5, locking immediately on the fifth wrong attempt;
* resend cooldown: 30 seconds per mobile number and purpose;
* issuing a new OTP supersedes every earlier pending OTP for the same
  normalized mobile number and purpose;
* issuance is serialized at the database level (PostgreSQL advisory lock on
  mobile+purpose) so concurrent requests cannot bypass cooldown or attempt
  limits;
* single use: a successfully verified OTP cannot be verified again.

The module does not send SMS in this stage; delivery is an integration concern
of a separately approved provider module.  Production OTP delivery remains
disabled until a provider is separately approved.  Resend cooldown and
per-mobile/per-IP request rate limits are enforced by the service layer using
the rate-limit model.
"""

from datetime import timedelta
import hmac

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError


class AppointmentOtpChallenge(models.Model):
    _name = 'appointment.otp.challenge'
    _description = 'Appointment OTP Challenge'
    _order = 'id desc'
    _rec_name = 'mobile_number'

    _INTERNAL_TOKEN = object()

    # Approved authentication parameters (product owner WP2 security policy).
    OTP_VALIDITY_SECONDS = 300
    COOLDOWN_SECONDS = 30
    DEFAULT_MAX_ATTEMPTS = 5
    CLEANUP_BATCH_SIZE = 500
    # Per-mobile rate limit: 5 OTP requests per 10 minutes per mobile number.
    RATE_LIMIT_MOBILE = 5
    RATE_LIMIT_WINDOW_SECONDS = 600

    CHECK_OK = 'ok'
    CHECK_INVALID = 'invalid'
    CHECK_EXPIRED = 'expired'
    CHECK_ATTEMPTS = 'attempts'
    CHECK_CONSUMED = 'consumed'
    CHECK_NAME_REQUIRED = 'name_required'

    _attempt_count_positive = models.Constraint(
        'CHECK(attempt_count >= 0)',
        "The OTP attempt count cannot be negative.",
    )
    _max_attempts_positive = models.Constraint(
        'CHECK(max_attempts > 0)',
        "The OTP maximum attempts must be positive.",
    )
    _expiry_after_creation = models.Constraint(
        'CHECK(expires_at > created_at)',
        "The OTP expiry must be after its creation.",
    )
    # Lookup index for the current pending challenge of a number.  A plain
    # index carries no user-facing violation message.
    _otp_lookup_idx = models.Index(
        '(mobile_number, purpose, state)')

    mobile_number = fields.Char(
        required=True, index=True, copy=False,
        help="Normalized E.164 mobile number supplied by the service after "
             "server-side validation. Never taken from an authenticated "
             "customer identifier.")
    customer_id = fields.Many2one(
        'res.partner', index=True, ondelete='set null', copy=False,
        groups='base.group_system',
        help="Server-side resolved customer reference, if the number already "
             "belongs to a customer. New registrations have no partner until "
             "the OTP is verified.")
    purpose = fields.Selection(
        [('login', 'Login / Registration')],
        required=True, default='login', index=True, copy=False)
    code_hash = fields.Char(
        required=True, size=64, copy=False, groups='base.group_system',
        help="HMAC-SHA256 digest of the code. The plaintext OTP is never "
             "stored or returned.")
    state = fields.Selection(
        [('pending', 'Pending'),
         ('consumed', 'Consumed'),
         ('expired', 'Expired'),
         ('locked', 'Locked'),
         ('superseded', 'Superseded')],
        required=True, default='pending', index=True, copy=False)
    attempt_count = fields.Integer(
        required=True, default=0, copy=False)
    max_attempts = fields.Integer(
        required=True, default=5, copy=False)
    created_at = fields.Datetime(
        required=True, default=fields.Datetime.now, index=True, copy=False)
    expires_at = fields.Datetime(
        required=True, index=True, copy=False)
    last_attempt_at = fields.Datetime(copy=False)
    consumed_at = fields.Datetime(copy=False)
    last_sent_at = fields.Datetime(
        copy=False,
        help="Server-side timestamp of the last OTP issuance for this mobile "
             "number and purpose. Used to enforce the 30-second resend "
             "cooldown. Never taken from client input.")

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(
            _('OTP challenges are managed by the authentication service.'))

    def write(self, vals):
        raise AccessError(
            _('OTP challenges are managed by the authentication service.'))

    def unlink(self):
        raise AccessError(
            _('OTP challenges are managed by the authentication service.'))

    def _check_internal(self, token):
        if token is not self._INTERNAL_TOKEN:
            raise AccessError(
                _('OTP challenges are managed by the authentication service.'))

    def _write_internal(self, values, token=None):
        self._check_internal(token)
        return super().write(values)

    @api.model
    def _resolve_secret(self, secret=None):
        if secret is not None:
            return secret
        from ..services.auth_security import get_auth_secret
        return get_auth_secret(self.env)

    @api.model
    def _advisory_lock_key(self, mobile_number, purpose):
        """Return a signed 64-bit advisory lock key for mobile+purpose.

        ``pg_advisory_xact_lock`` is transaction-scoped: it is automatically
        released at commit or rollback, so it is safe under Odoo's transaction
        retry boundary (a retried transaction re-acquires the lock).  No
        physical row is required, so serialization works even when no pending
        challenge row exists yet for the mobile+purpose combination.
        """
        import hashlib
        digest = hashlib.sha256(
            f'otp.issuance|{mobile_number}|{purpose}'.encode('utf-8')).digest()
        return int.from_bytes(digest[:8], 'big', signed=True)

    @api.model
    def _enforce_cooldown(self, mobile_number, purpose='login', now=None):
        """Reject issuance if the 30-second resend cooldown has not elapsed.

        Called inside the advisory lock so a concurrent request cannot slip
        in between the cooldown check and the challenge creation.  The lookup
        considers the most recent challenge for the mobile+purpose regardless
        of state, so a superseded or locked challenge still starts the
        cooldown clock.
        """
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        latest = self.search([
            ('mobile_number', '=', mobile_number),
            ('purpose', '=', purpose),
        ], order='created_at desc', limit=1)
        if latest and latest.last_sent_at:
            last_sent = fields.Datetime.to_datetime(latest.last_sent_at)
            elapsed = (now - last_sent).total_seconds()
            if elapsed < self.COOLDOWN_SECONDS:
                raise ValidationError(
                    _('Please wait before requesting another OTP.'))

    @api.model
    def _create_challenge(self, mobile_number, code, purpose='login',
                          customer=None, now=None, expires_at=None,
                          max_attempts=None, secret=None, token=None):
        """Create one challenge and supersede older pending challenges.

        Issuance is serialized at the database level with a transaction-scoped
        PostgreSQL advisory lock on (mobile_number, purpose).  This prevents
        concurrent requests from bypassing the resend cooldown or creating
        multiple usable pending challenges for the same combination.

        The caller (the future authentication service) generates the plaintext
        code, passes it here and is responsible for delivering it through the
        approved provider.  Only the digest is persisted.  ``customer`` must be
        resolved server-side from the verified mobile number and never from a
        client-supplied identifier.
        """
        self._check_internal(token)
        if not isinstance(mobile_number, str) or not mobile_number.strip():
            raise ValidationError(_('A mobile number is required.'))
        if not isinstance(code, str) or not code:
            raise ValidationError(_('An OTP code is required.'))
        if customer is not None and (
                getattr(customer, '_name', None) != 'res.partner'
                or len(customer) != 1 or not customer.exists()):
            raise ValidationError(
                _('The customer must be an existing partner record.'))
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        expires_at = fields.Datetime.to_datetime(expires_at) if expires_at \
            else now + timedelta(seconds=self.OTP_VALIDITY_SECONDS)
        if expires_at <= now:
            raise ValidationError(
                _('The OTP expiry must be in the future.'))
        max_attempts = max_attempts or self.DEFAULT_MAX_ATTEMPTS
        if max_attempts < 1:
            raise ValidationError(
                _('The maximum number of OTP attempts must be positive.'))
        mobile_number = mobile_number.strip()

        # Serialize issuance for this mobile+purpose before checking cooldown
        # or creating the challenge.
        lock_key = self._advisory_lock_key(mobile_number, purpose)
        self.env.cr.execute(
            'SELECT pg_advisory_xact_lock(%s)', [lock_key])

        # Enforce the 30-second resend cooldown inside the lock.
        self._enforce_cooldown(mobile_number, purpose=purpose, now=now)

        # Per-mobile rate limit: 5 requests per 10 minutes, enforced inside
        # the advisory lock so it is serialized with cooldown enforcement.
        Rate = self.env['appointment.rate.limit']
        result = Rate._consume(
            'auth.otp.mobile', mobile_number, self.RATE_LIMIT_MOBILE,
            self.RATE_LIMIT_WINDOW_SECONDS, now=now,
            token=Rate._INTERNAL_TOKEN)
        if not result['allowed']:
            raise ValidationError(
                _('Too many OTP requests for this mobile number.'))

        from ..services.auth_security import hash_otp
        secret = self._resolve_secret(secret)
        code_hash = hash_otp(secret, mobile_number, purpose, code)

        # A new challenge invalidates earlier unconsumed challenges for the
        # same number/purpose; the service never has to remember to do this.
        self._invalidate_pending(
            mobile_number, purpose=purpose, now=now, token=token)

        return super().create({
            'mobile_number': mobile_number,
            'customer_id': customer.id if customer else False,
            'purpose': purpose,
            'code_hash': code_hash,
            'state': 'pending',
            'attempt_count': 0,
            'max_attempts': max_attempts,
            'created_at': now,
            'expires_at': expires_at,
            'last_sent_at': now,
        })

    @api.model
    def _invalidate_pending(self, mobile_number, purpose='login', now=None,
                            token=None):
        """Mark every live pending challenge for this number as superseded."""
        self._check_internal(token)
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        pending = self.search([
            ('mobile_number', '=', mobile_number),
            ('purpose', '=', purpose),
            ('state', '=', 'pending'),
            ('expires_at', '>', now),
        ])
        if pending:
            pending._write_internal({'state': 'superseded'}, token=token)
        return len(pending)

    def _check_code(self, code, now=None, secret=None, token=None,
                    require_name_for_new=False):
        """Verify one code and return a stable outcome string.

        The row is locked with ``SELECT ... FOR UPDATE`` before the attempt is
        counted so concurrent submissions cannot exceed the attempt budget.
        This method never raises for a wrong/expired/reused code; the service
        maps the outcome to the frozen API error codes.

        When ``require_name_for_new`` is True and the challenge has no linked
        customer yet, a matching valid code returns ``CHECK_NAME_REQUIRED``
        without consuming the challenge so validation errors never burn a
        valid OTP.  Wrong codes still count against the attempt budget.
        """
        self._check_internal(token)
        self.ensure_one()
        if self.state == 'consumed':
            return self.CHECK_CONSUMED
        if self.state == 'expired':
            return self.CHECK_EXPIRED
        if self.state == 'locked':
            return self.CHECK_ATTEMPTS
        if self.state != 'pending':
            return self.CHECK_INVALID
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())

        self.env.cr.execute(
            'SELECT id FROM appointment_otp_challenge WHERE id = %s '
            'FOR UPDATE', [self.id])
        self.invalidate_recordset()

        if self.state != 'pending':
            return self.CHECK_INVALID
        if self.expires_at <= now:
            self._write_internal(
                {'state': 'expired'}, token=self._INTERNAL_TOKEN)
            return self.CHECK_EXPIRED
        if self.attempt_count >= self.max_attempts:
            self._write_internal(
                {'state': 'locked'}, token=self._INTERNAL_TOKEN)
            return self.CHECK_ATTEMPTS
        if not isinstance(code, str) or not code:
            return self.CHECK_INVALID

        from ..services.auth_security import hash_otp
        secret = self._resolve_secret(secret)
        candidate = hash_otp(
            secret, self.mobile_number, self.purpose, code)
        if hmac.compare_digest(candidate, self.code_hash):
            if require_name_for_new and not self.customer_id:
                return self.CHECK_NAME_REQUIRED
            self._write_internal({
                'state': 'consumed',
                'attempt_count': self.attempt_count + 1,
                'last_attempt_at': now,
                'consumed_at': now,
            }, token=self._INTERNAL_TOKEN)
            return self.CHECK_OK

        # Fifth wrong attempt locks the challenge immediately; no sixth
        # submission is required to trigger the lock.
        new_attempt_count = self.attempt_count + 1
        if new_attempt_count >= self.max_attempts:
            self._write_internal({
                'state': 'locked',
                'attempt_count': new_attempt_count,
                'last_attempt_at': now,
            }, token=self._INTERNAL_TOKEN)
            return self.CHECK_ATTEMPTS
        self._write_internal({
            'attempt_count': new_attempt_count,
            'last_attempt_at': now,
        }, token=self._INTERNAL_TOKEN)
        return self.CHECK_INVALID

    @api.model
    def _cleanup_batch(self, batch_size=None, now=None):
        """Delete one bounded batch of expired challenges.

        A challenge past ``expires_at`` can no longer authenticate anything
        (verification already treats it as expired and single-use/attempt
        state is no longer actionable).  No additional post-expiry retention
        is introduced; live challenges are never touched and repeated calls
        are idempotent.
        """
        batch_size = batch_size or self.CLEANUP_BATCH_SIZE
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        records = self.search(
            [('expires_at', '<=', now)], limit=batch_size, order='id')
        if records:
            super(AppointmentOtpChallenge, records).unlink()
        return len(records)

    @api.model
    def _cron_cleanup_expired(self, now=None):
        """Cron entry point: clean one bounded batch per private API model.

        Each model processes at most ``CLEANUP_BATCH_SIZE`` rows per run.  The
        cron framework commits the job transaction afterwards; no explicit
        commit is issued here so the run stays a single safe transaction and
        is straightforward to test inside a savepoint.  Repeated runs drain
        any backlog and are idempotent.

        ``now`` is optional.  The production cron calls this method without
        arguments, in which case the current Odoo datetime is resolved once
        here and reused for every model, so a single run never mixes clocks.
        Tests pass an explicit timestamp for deterministic behaviour.

        * OTP challenges: expired rows are deleted (ephemeral secrets).
        * Auth sessions: expired active sessions are transitioned to
          ``expired``; rows are preserved as audit evidence because no
          post-expiry retention period has been approved.
        * Rate-limit counters: rows whose window has ended are deleted;
          counters carry no audit value.
        * Refresh-token generations: never deleted by cleanup (replay and
          lineage evidence for live sessions).
        """
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        processed = 0
        for model_name in (
                'appointment.auth.session',
                'appointment.otp.challenge',
                'appointment.rate.limit',
        ):
            processed += self.env[model_name]._cleanup_batch(now=now)
        return processed
