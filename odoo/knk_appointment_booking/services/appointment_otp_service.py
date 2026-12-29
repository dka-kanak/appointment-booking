# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""OTP issuance and verification service for customer authentication.

Orchestrates the private ``appointment.otp.challenge`` model, the
``appointment.rate.limit`` counter and the delivery guard.  This is the only
entry point for OTP request/verify operations; controllers delegate to it.

Security properties:

* mobile numbers are normalized server-side before any lookup or lock key is
  computed; client-supplied identifiers are never used as customer identity;
* issuance for a given (mobile, purpose) is serialized with a
  transaction-scoped PostgreSQL advisory lock in the challenge model;
* per-mobile and per-IP rate limits use the existing atomic rate-limit model;
* the 30-second resend cooldown is enforced server-side inside the issuance
  lock;
* production OTP delivery is disabled by default and fails closed; enabling
  mock delivery requires an explicit configuration parameter and an isolated
  test-database name guard;
* a failed delivery invalidates the newly issued OTP so it can never be used;
* the plaintext OTP is never returned, logged or persisted.
"""

import re
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

from ..services.auth_security import (
    generate_otp_code,
    hash_otp,
    is_otp_delivery_enabled,
    OTP_DELIVERY_UNAVAILABLE,
)


class OtpServiceError(Exception):
    """Stable domain error for OTP operations, independent of HTTP status."""

    def __init__(self, code, message, http_status=None, retry_after=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.retry_after = retry_after


class AppointmentOtPService(models.AbstractModel):
    _name = 'appointment.otp.service'
    _description = 'Appointment OTP Service'

    # Approved thresholds (product owner WP2 security policy).
    RATE_LIMIT_MOBILE = 5       # requests per mobile per 10 minutes
    RATE_LIMIT_IP = 10          # requests per IP per 10 minutes
    RATE_LIMIT_WINDOW = 600     # 10 minutes in seconds

    _OTP_MOBILE_BUCKET = 'auth.otp.mobile'
    _OTP_IP_BUCKET = 'auth.otp.ip'

    @api.model
    def _normalize_mobile(self, mobile_number):
        """Normalize a mobile number to its canonical E.164 identity.

        One shared normalization for OTP issuance, verification and
        customer identity resolution, so equivalent formats resolve to
        the same verified identity:

        * separators (spaces, dashes, dots, parentheses) are removed;
        * a leading ``00`` international prefix becomes ``+``;
        * Indian national forms -- 10 digits, ``91`` + 10 digits, or
          trunk ``0`` + 10 digits -- canonicalize to ``+91`` + 10 digits
          (a ``91`` country code is India by definition, so 12-digit
          ``91...`` input is treated the same with or without ``+``);
        * any other international number must carry an explicit ``+``
          (or ``00``) prefix with 10-15 digits and is kept as-is.

        No country code is invented for other-country numbers and no
        Indian series restriction is enforced (structural validity
        only, so test numbers such as ``+911111111111`` stay valid).
        Raises ``ValidationError`` for empty or invalid input.
        """
        if not isinstance(mobile_number, str):
            raise ValidationError(_('A mobile number is required.'))
        stripped = mobile_number.strip()
        if not stripped:
            raise ValidationError(_('A mobile number is required.'))
        cleaned = re.sub(r'[\s\-\.\(\)]', '', stripped)
        if cleaned.startswith('00'):
            cleaned = '+' + cleaned[2:]
        has_plus = cleaned.startswith('+')
        digits = cleaned[1:] if has_plus else cleaned
        if not digits or not digits.isdigit():
            raise ValidationError(_('A valid mobile number is required.'))
        if not has_plus:
            if len(digits) == 10:
                return '+91' + digits
            if len(digits) == 11 and digits.startswith('0'):
                return '+91' + digits[1:]
            if len(digits) == 12 and digits.startswith('91'):
                return '+91' + digits[2:]
            raise ValidationError(_('A valid mobile number is required.'))
        # Explicit '+' international form.
        if len(digits) == 12 and digits.startswith('91'):
            return '+91' + digits[2:]
        if 10 <= len(digits) <= 15 and not digits.startswith('0'):
            return '+' + digits
        raise ValidationError(_('A valid mobile number is required.'))

    @api.model
    def resolve_existing_customer(self, mobile_number):
        """Return the canonical existing customer for a verified mobile.

        Read-only lookup (never creates): active partners whose stored
        ``phone`` canonicalizes to the same identity.  Legacy matches
        (same canonical phone on several partners, from before this
        resolution existed) are ranked deterministically -- most
        bookings first, then most recent session, then lowest id --
        so the partner owning booking history wins over an empty
        duplicate.  Archived partners are ignored.  Returns an empty
        recordset when no active customer matches.
        """
        canonical = self._normalize_mobile(mobile_number)
        core = canonical[1:]
        Partner = self.env['res.partner'].sudo()
        Booking = self.env['appointment.booking'].sudo()
        Session = self.env['appointment.auth.session'].sudo()
        candidates = Partner.search([
            ('active', '=', True),
            ('phone_sanitized', 'ilike', '%' + core[-10:]),
        ])
        matched = Partner.browse()
        for partner in candidates:
            if not partner.phone:
                continue
            try:
                if self._normalize_mobile(partner.phone) == canonical:
                    matched |= partner
            except ValidationError:
                continue
        if not matched:
            return matched

        def _rank(partner):
            booking_count = Booking.search_count([
                ('customer_id', '=', partner.id)])
            latest_session = Session.search(
                [('customer_id', '=', partner.id)],
                order='create_date desc', limit=1)
            latest_ts = (latest_session.create_date.timestamp()
                         if latest_session else 0)
            return (-booking_count, -latest_ts, partner.id)

        return sorted(matched, key=_rank)[0]

    @api.model
    def resolve_or_create_verified_customer(self, challenge, name=None):
        """Resolve (locked) or create the canonical customer.

        Called only after a successful OTP verification.  A
        transaction-scoped PostgreSQL advisory lock on the canonical
        mobile (same key family as OTP issuance) serializes concurrent
        verifications, so two simultaneous logins for one mobile can
        never create two partners.  An existing customer is reused
        unchanged (its name is never overwritten); a new partner is
        created only when no active customer matches, and then a name
        is required.  The consumed challenge is linked to the resolved
        customer for audit.
        """
        Otp = self.env['appointment.otp.challenge']
        canonical = self._normalize_mobile(challenge.mobile_number)
        self.env.cr.execute(
            'SELECT pg_advisory_xact_lock(%s)',
            [Otp._advisory_lock_key(canonical, challenge.purpose or 'login')])
        customer = challenge.customer_id
        if not customer:
            customer = self.resolve_existing_customer(canonical)
        if not customer:
            if not isinstance(name, str) or not name.strip():
                raise ValidationError(
                    _('A name is required for registration.'))
            customer = self.env['res.partner'].sudo().create({
                'name': name.strip(),
                'phone': canonical,
            })
        if not challenge.customer_id:
            challenge._write_internal(
                {'customer_id': customer.id}, token=Otp._INTERNAL_TOKEN)
        return customer

    @api.model
    def _consume_rate_limit(self, bucket, key, limit, now=None):
        """Consume one rate-limit unit and raise when the limit is exceeded.

        Uses the existing atomic rate-limit model.  The counter is incremented
        even when the limit is exceeded so abusive traffic remains visible.
        """
        Rate = self.env['appointment.rate.limit']
        result = Rate._consume(
            bucket, key, limit, self.RATE_LIMIT_WINDOW,
            now=now, token=Rate._INTERNAL_TOKEN)
        if not result['allowed']:
            raise OtpServiceError(
                'RATE_LIMITED',
                _('Too many requests. Please try again later.'),
                http_status=429,
                retry_after=result['retry_after'],
            )
        return result

    @api.model
    def _is_delivery_enabled(self):
        """Return True only when OTP delivery is explicitly enabled on an
        isolated test database.  Fails closed in production and on any
        non-isolated database."""
        from ..services.auth_security import is_otp_delivery_enabled
        return is_otp_delivery_enabled(self.env)

    @api.model
    def _deliver_otp(self, challenge, code, now=None):
        """Attempt to deliver the OTP to the customer.

        Returns ``True`` when delivery succeeded, ``False`` when delivery is
        unavailable or failed.  No real SMS provider is called; this is a
        delivery adapter seam.  Production delivery is disabled unless
        explicitly enabled on an isolated test database, in which case mock
        delivery succeeds (no external network call).
        """
        if not self._is_delivery_enabled():
            return False
        # Development / isolated-test mock delivery: no external provider call.
        # The plaintext code is never logged or returned.
        return True

    @api.model
    def _invalidate_challenge(self, challenge, now=None, token=None):
        """Mark a challenge as locked so it can never be used for verification.

        Sets ``expires_at`` to the present so the cleanup cron removes it on
        the next run.
        """
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        created_at = fields.Datetime.to_datetime(challenge.created_at) \
            if challenge.created_at else now
        # expires_at must stay > created_at (DB constraint) yet be already
        # due for cleanup: use now when it is strictly after creation.
        expires_at = now if now > created_at else \
            created_at + timedelta(seconds=1)
        challenge._write_internal({
            'state': 'locked',
            'expires_at': expires_at,
        }, token=token)

    @api.model
    def request_otp(self, mobile_number, purpose='login', customer=None,
                    ip_address=None, now=None):
        """Request an OTP for the given mobile number and purpose.

        Applies per-IP and per-mobile rate limits, enforces the resend
        cooldown, serializes issuance, creates the challenge and attempts
        delivery.  Returns the challenge record.  The plaintext OTP is never
        returned.
        """
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        mobile_number = self._normalize_mobile(mobile_number)
        if customer is None:
            # Best-effort linkage for the new-customer name gate only;
            # the authoritative resolution happens locked at verify time.
            customer = self.resolve_existing_customer(mobile_number) or None

        # Per-IP rate limit (independent of the per-mobile lock).
        if ip_address:
            self._consume_rate_limit(
                self._OTP_IP_BUCKET, ip_address, self.RATE_LIMIT_IP,
                now=now)

        # The challenge model serializes issuance per (mobile, purpose) with
        # an advisory lock and enforces the cooldown and per-mobile rate
        # limit inside that lock.
        Otp = self.env['appointment.otp.challenge']
        TOKEN = Otp._INTERNAL_TOKEN
        try:
            challenge = Otp._create_challenge(
                mobile_number, generate_otp_code(), purpose=purpose,
                customer=customer, now=now, token=TOKEN)
        except ValidationError as exc:
            # Convert model-level validation errors (cooldown, per-mobile
            # rate limit) to service-level errors with consistent codes.
            if 'Too many OTP requests' in str(exc):
                raise OtpServiceError(
                    'RATE_LIMITED',
                    _('Too many requests. Please try again later.'),
                    http_status=429,
                ) from exc
            if 'Please wait before requesting another OTP' in str(exc):
                raise OtpServiceError(
                    'RATE_LIMITED',
                    _('Please wait before requesting another OTP.'),
                    http_status=429, retry_after=Otp.COOLDOWN_SECONDS,
                ) from exc
            raise

        # Attempt delivery; never leave a usable OTP when delivery fails.
        delivered = self._deliver_otp(challenge, None, now=now)
        if not delivered:
            self._invalidate_challenge(challenge, now=now, token=TOKEN)
            raise OtpServiceError(
                OTP_DELIVERY_UNAVAILABLE,
                _('OTP delivery is unavailable. Please try again later.'),
                http_status=503,
            )

        return challenge

    @api.model
    def verify_otp(self, mobile_number, code, purpose='login', now=None,
                   require_name_for_new=False):
        """Verify an OTP code for the given mobile number and purpose.

        Returns the challenge record on success.  Raises ``OtpServiceError``
        with an appropriate code for invalid, expired, consumed or locked
        challenges.  When ``require_name_for_new`` is True and a valid code
        matches a challenge with no linked customer, raises a 422
        ``VALIDATION_ERROR`` without consuming the challenge.  The plaintext
        OTP is never logged.
        """
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        mobile_number = self._normalize_mobile(mobile_number)

        Otp = self.env['appointment.otp.challenge']
        TOKEN = Otp._INTERNAL_TOKEN

        challenge = Otp.search([
            ('mobile_number', '=', mobile_number),
            ('purpose', '=', purpose),
            ('state', '=', 'pending'),
            ('expires_at', '>', now),
        ], order='created_at desc', limit=1)

        if not challenge:
            # No usable pending challenge: distinguish expired vs missing for
            # audit but return the same client-facing outcome.
            expired = Otp.search([
                ('mobile_number', '=', mobile_number),
                ('purpose', '=', purpose),
                ('expires_at', '<=', now),
            ], order='created_at desc', limit=1)
            if expired:
                raise OtpServiceError(
                    'OTP_EXPIRED', _('The OTP has expired.'), http_status=401)
            raise OtpServiceError(
                'OTP_INVALID', _('The OTP is invalid.'), http_status=401)

        outcome = challenge._check_code(
            code, now=now, token=TOKEN,
            require_name_for_new=require_name_for_new)
        if outcome == Otp.CHECK_OK:
            return challenge
        if outcome == Otp.CHECK_NAME_REQUIRED:
            raise OtpServiceError(
                'VALIDATION_ERROR',
                _('A name is required for registration.'),
                http_status=422)
        if outcome == Otp.CHECK_EXPIRED:
            raise OtpServiceError(
                'OTP_EXPIRED', _('The OTP has expired.'), http_status=401)
        if outcome == Otp.CHECK_ATTEMPTS:
            raise OtpServiceError(
                'OTP_ATTEMPTS_EXCEEDED',
                _('Too many wrong attempts. Please request a new OTP.'),
                http_status=401)
        if outcome == Otp.CHECK_CONSUMED:
            raise OtpServiceError(
                'OTP_INVALID', _('The OTP has already been used.'), http_status=401)
        # CHECK_INVALID and any other outcome.
        raise OtpServiceError(
            'OTP_INVALID', _('The OTP is invalid.'), http_status=401)
