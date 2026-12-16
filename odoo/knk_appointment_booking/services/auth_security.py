# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Server-side authentication material helpers for the customer API.

This module implements no delivery provider, no HTTP endpoint, no customer
identity resolution and no token service. It only provides the primitives
shared by the private OTP/session/refresh-token models and the later service
layer:

* resolve the deployment authentication secret (environment first, then
  ``ir.config_parameter``, fail closed when neither is usable);
* hash one-time codes with an HMAC so a database dump cannot be used to
  brute-force a six digit code offline;
* hash opaque access tokens;
* build and verify deterministic, signed refresh tokens with a versioned
  signing keyring: legacy v1 tokens ``v1.{session_key}.{generation}.{sig}``
  and versioned v2 tokens ``v2.{kid}.{session_key}.{generation}.{sig}``.

The refresh token is opaque to the client but deterministic for a
``(session_key, generation)`` pair.  That property is what allows the frozen
60 second previous-generation grace window to replay the *same* successor
token without persisting any plaintext token: the server can recompute the
successor from the session key and its generation.  Only the token hash is
stored in the database.

Secrets and plaintext tokens must never be logged by callers.
"""

import base64
import binascii
import hashlib
import hmac
import os
import re
import secrets

from odoo import _
from odoo.exceptions import UserError

AUTH_SECRET_ENV = 'KNK_ABOOK_AUTH_SECRET'
AUTH_SECRET_PARAM = 'knk_appointment_booking.auth_secret'
MIN_SECRET_LENGTH = 32
REFRESH_TOKEN_VERSION = 'v1'
REFRESH_TOKEN_VERSION_V1 = 'v1'
REFRESH_TOKEN_VERSION_V2 = 'v2'

# OTP delivery control.  Production OTP delivery is disabled until an SMS
# provider is separately selected and approved.  Mock/dev delivery requires
# both an explicit configuration parameter and an isolated test-database name
# guard, so delivery can never be accidentally enabled on production or a
# shared database.
OTP_DELIVERY_PARAM = 'knk_appointment_booking.otp_delivery_enabled'
OTP_DELIVERY_SAFE_DB_PREFIX = 'abook20_e2'
OTP_DELIVERY_UNAVAILABLE = 'OTP_DELIVERY_UNAVAILABLE'

# Versioned signing-key configuration.  Keyring key material is supplied
# exclusively through environment variables; nothing is persisted to
# ir.config_parameter.  The existing legacy secret fallback remains available
# only for the legacy v1 verification path (when the keyring is entirely
# empty, i.e. a legacy-only deployment).
SECRET_KEYS_ENV = 'KNK_ABOOK_AUTH_SECRET_KEYS'
ACTIVE_KID_ENV = 'KNK_ABOOK_AUTH_ACTIVE_KID'
LEGACY_V1_KID_ENV = 'KNK_ABOOK_AUTH_LEGACY_V1_KID'
DISABLED_KIDS_ENV = 'KNK_ABOOK_AUTH_DISABLED_KIDS'
V2_ISSUANCE_ENV = 'KNK_ABOOK_AUTH_V2_ISSUANCE_ENABLED'

# A kid is a stable, non-secret key identifier.  It may not contain '.' or
# ',' because those are used as token and keyring field separators.
KID_RE = re.compile(r'^[A-Za-z0-9_-]{3,64}$')
# A signature is the unpadded base64url encoding of a 32-byte SHA-256 digest.
SIGNATURE_RE = re.compile(r'^[A-Za-z0-9_-]{43}$')

_TRUE_VALUES = {'1', 'true', 'yes', 'on'}


class AuthSecurityError(UserError):
    """Authentication material is missing, too weak, or malformed."""


class AuthKeyringError(Exception):
    """The signing-keyring configuration is missing, malformed, or unsafe."""


class TokenError:
    """Internal classification of refresh-token verification failures.

    These values never leave the server: clients only learn that a refresh
    token was refused, never why.  Only a cryptographically verified token
    that meets the approved replay criteria may trigger replay revocation;
    malformed tokens, unknown or disabled key ids and invalid signatures
    never do.
    """

    MALFORMED = 'malformed'
    UNKNOWN_KID = 'unknown_kid'
    DISABLED_KID = 'disabled_kid'
    INVALID_SIGNATURE = 'invalid_signature'


def _clean_secret(value):
    return value.strip() if isinstance(value, str) else ''


def get_auth_secret(env):
    """Return the deployment authentication secret or fail closed.

    Precedence is frozen: ``KNK_ABOOK_AUTH_SECRET`` first, then the
    ``ir.config_parameter`` value, then an error.  A configured but too short
    secret is treated as missing so a deployment cannot silently run with a
    guessable HMAC key.  The value is never logged and never included in the
    exception message.
    """
    secret = _clean_secret(os.environ.get(AUTH_SECRET_ENV))
    if not secret:
        secret = _clean_secret(
            env['ir.config_parameter'].sudo().get_str(AUTH_SECRET_PARAM))
    if not secret or len(secret) < MIN_SECRET_LENGTH:
        raise AuthSecurityError(_('Authentication is not configured.'))
    return secret


def is_otp_delivery_enabled(env):
    """Return True only when OTP delivery is explicitly enabled on an isolated
    test database.

    Fails closed in every other case: production (no config parameter), a
    misconfigured value, or any database whose name does not start with the
    isolated test-database prefix.  This guarantees OTP delivery can never be
    accidentally enabled on production or a shared database.
    """
    enabled = env['ir.config_parameter'].sudo().get_str(OTP_DELIVERY_PARAM)
    if enabled not in ('1', 'true', 'yes', 'on'):
        return False
    db_name = env.cr.dbname
    if not db_name or not db_name.startswith(OTP_DELIVERY_SAFE_DB_PREFIX):
        return False
    return True


def hash_otp(secret, mobile_number, purpose, code):
    """Return the HMAC-SHA256 digest of an OTP challenge.

    The mobile number, purpose and code are domain separated with the
    ``otp|`` label so the same code for a different purpose or number
    produces a different digest, and so the OTP construction cannot collide
    with the refresh-token construction (which signs
    ``v1.{session_key}.{generation}`` / ``v2.{kid}.{session_key}.{generation}``
    under the same deployment secret).  The same deployment secret may
    therefore safely be used for both protocols.
    """
    if not isinstance(secret, str) or not secret:
        raise AuthSecurityError(_('Authentication is not configured.'))
    material = f'otp|{mobile_number}|{purpose}|{code}'.encode('utf-8')
    return hmac.new(
        secret.encode('utf-8'), material, hashlib.sha256).hexdigest()


def hash_token(token):
    """Return the SHA-256 digest of a high-entropy opaque token."""
    if not isinstance(token, str) or not token:
        raise AuthSecurityError(_('Authentication token is invalid.'))
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def generate_otp_code():
    """Return a six digit decimal OTP code (leading zeros preserved)."""
    return f'{secrets.randbelow(1000000):06d}'


def generate_session_key():
    """Return a 256-bit random session key used in signed refresh tokens."""
    return secrets.token_hex(32)


def generate_opaque_token():
    """Return a high-entropy opaque token for the access-token channel."""
    return secrets.token_urlsafe(48)


def _secret_bytes(secret):
    if isinstance(secret, str):
        return secret.encode('utf-8')
    return secret


def build_refresh_token(secret, session_key, generation):
    """Build the deterministic signed refresh token for one generation.

    Legacy v1 format: ``v1.{session_key}.{generation}.{signature}`` where the
    signature is HMAC-SHA256 over ``v1.{session_key}.{generation}``.
    """
    if not isinstance(secret, (str, bytes)) \
            or (isinstance(secret, str) and not secret):
        raise AuthSecurityError(_('Authentication is not configured.'))
    if not isinstance(session_key, str) or len(session_key) != 64:
        raise AuthSecurityError(_('Authentication token is invalid.'))
    generation = int(generation)
    if generation < 1:
        raise ValueError('The refresh token generation must be positive.')
    payload = f'{REFRESH_TOKEN_VERSION}.{session_key}.{generation}'
    digest = hmac.new(
        _secret_bytes(secret), payload.encode('ascii'),
        hashlib.sha256).digest()
    signature = base64.urlsafe_b64encode(digest).rstrip(b'=').decode('ascii')
    return f'{payload}.{signature}'


def build_refresh_token_v2(secret, kid, session_key, generation):
    """Build the deterministic signed v2 refresh token with an explicit kid.

    Format: ``v2.{kid}.{session_key}.{generation}.{signature}`` where the
    signature is HMAC-SHA256 over the complete versioned payload
    ``v2.{kid}.{session_key}.{generation}``, so the key identifier is
    cryptographically bound to the token and token-format confusion is
    impossible.
    """
    if not isinstance(secret, (str, bytes)) \
            or (isinstance(secret, str) and not secret):
        raise AuthSecurityError(_('Authentication is not configured.'))
    if not KID_RE.match(kid or ''):
        raise AuthSecurityError(_('The signing key id is invalid.'))
    if not isinstance(session_key, str) or len(session_key) != 64:
        raise AuthSecurityError(_('Authentication token is invalid.'))
    generation = int(generation)
    if generation < 1:
        raise ValueError('The refresh token generation must be positive.')
    payload = f'{REFRESH_TOKEN_VERSION_V2}.{kid}.{session_key}.{generation}'
    digest = hmac.new(
        _secret_bytes(secret), payload.encode('ascii'),
        hashlib.sha256).digest()
    signature = base64.urlsafe_b64encode(digest).rstrip(b'=').decode('ascii')
    return f'{payload}.{signature}'


def parse_refresh_token(secret, token):
    """Verify a refresh token and return its claims, or ``None``.

    Legacy single-secret verifier for v1 tokens.  Verification rebuilds the
    expected token and compares it in constant time; no exception detail is
    returned to the caller.
    """
    if not isinstance(secret, str) or not secret \
            or not isinstance(token, str):
        return None
    parts = token.split('.')
    if len(parts) != 4 or parts[0] != REFRESH_TOKEN_VERSION:
        return None
    session_key, raw_generation = parts[1], parts[2]
    if len(session_key) != 64:
        return None
    try:
        generation = int(raw_generation)
    except (TypeError, ValueError):
        return None
    if generation < 1:
        return None
    expected = build_refresh_token(secret, session_key, generation)
    if not hmac.compare_digest(expected, token):
        return None
    return {'session_key': session_key, 'generation': generation}


def _clean_list(value):
    if not value:
        return []
    return [item.strip() for item in str(value).split(',') if item.strip()]


def _decode_key_material(value):
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise AuthKeyringError(
            'Signing key material is not valid base64.')


def load_keyring():
    """Parse ``KNK_ABOOK_AUTH_SECRET_KEYS`` into ``{kid: secret_bytes}``.

    Format: comma-separated ``kid:base64secret`` entries.  Returns an empty
    dictionary when the variable is unset or empty (legacy-only mode: legacy
    v1 tokens still verify through the existing legacy fallback).  Raises
    ``AuthKeyringError`` on any malformed entry so a deployment never silently
    runs with a weak, ambiguous or duplicated key.
    """
    raw = os.environ.get(SECRET_KEYS_ENV)
    if not raw or not raw.strip():
        return {}
    keyring = {}
    for entry in raw.split(','):
        entry = entry.strip()
        if not entry:
            continue
        if ':' not in entry:
            raise AuthKeyringError(
                'Malformed keyring entry: expected kid:base64secret.')
        kid, secret_b64 = entry.split(':', 1)
        kid = kid.strip()
        secret_b64 = secret_b64.strip()
        if not KID_RE.match(kid):
            raise AuthKeyringError('Invalid signing key id.')
        if kid in keyring:
            raise AuthKeyringError('Duplicate signing key id.')
        secret = _decode_key_material(secret_b64)
        if len(secret) < MIN_SECRET_LENGTH:
            raise AuthKeyringError('Signing key material is too weak.')
        keyring[kid] = secret
    return keyring


def get_disabled_kids():
    """Return the set of disabled key ids from ``KNK_ABOOK_AUTH_DISABLED_KIDS``."""
    return set(_clean_list(os.environ.get(DISABLED_KIDS_ENV)))


def get_active_key(keyring=None):
    """Return ``(kid, secret)`` for new v2 token issuance, or ``None``.

    The active key must be explicitly configured, present in the keyring and
    not disabled.  Any misconfiguration fails closed: no key is active and no
    v2 token can be issued.
    """
    if keyring is None:
        keyring = load_keyring()
    kid = os.environ.get(ACTIVE_KID_ENV, '').strip()
    if not kid:
        return None
    secret = keyring.get(kid)
    if secret is None:
        return None
    if kid in get_disabled_kids():
        return None
    return kid, secret


def is_v2_issuance_enabled():
    """Return True only when v2 token issuance is explicitly switched on.

    Defaults to False.  It must not be enabled in the E2 environment or in
    production as part of this stage.
    """
    return os.environ.get(V2_ISSUANCE_ENV, '').strip().lower() in _TRUE_VALUES


def get_legacy_v1_secret(env=None, keyring=None):
    """Return the secret used exclusively to verify legacy v1 tokens.

    Precedence is frozen:

    1. the explicitly configured ``KNK_ABOOK_AUTH_LEGACY_V1_KID`` key from
       the keyring;
    2. only when the keyring is entirely empty, the existing legacy fallback
       (``KNK_ABOOK_AUTH_SECRET`` or ``ir.config_parameter``) so currently
       deployed legacy sessions keep verifying.

    Returns ``None`` when no legacy verification key is configured.  The
    value is never logged.
    """
    if keyring is None:
        keyring = load_keyring()
    kid = os.environ.get(LEGACY_V1_KID_ENV, '').strip()
    if kid:
        secret = keyring.get(kid)
        if secret is None:
            return None
        if kid in get_disabled_kids():
            return None
        return secret
    if not keyring and env is not None:
        return get_auth_secret(env)
    return None


def secret_for_kid(kid, env=None, keyring=None):
    """Return the key material for one kid, or ``None`` when unavailable.

    ``kid`` unset (``None``, Odoo Char ``False``, or ``''``) resolves the
    legacy v1 secret.  Disabled or unknown non-empty kids resolve to ``None``
    so verification fails closed.
    """
    if keyring is None:
        keyring = load_keyring()
    if kid is None or kid is False or kid == '':
        return get_legacy_v1_secret(env=env, keyring=keyring)
    if kid in get_disabled_kids():
        return None
    return keyring.get(kid)


def parse_refresh_token_structure(token):
    """Strictly parse a refresh token's structure without verifying a secret.

    Returns ``(claims, error)``.  Exactly one of them is not None.  On success
    claims contains ``version`` ('v1' or 'v2'), ``kid`` (None for v1),
    ``session_key`` and ``generation``.
    """
    if not isinstance(token, str):
        return None, TokenError.MALFORMED
    parts = token.split('.')
    version = parts[0] if parts else ''
    if version == REFRESH_TOKEN_VERSION_V1:
        if len(parts) != 4:
            return None, TokenError.MALFORMED
        session_key, raw_generation = parts[1], parts[2]
        if len(session_key) != 64:
            return None, TokenError.MALFORMED
        try:
            generation = int(raw_generation)
        except (TypeError, ValueError):
            return None, TokenError.MALFORMED
        if generation < 1 or str(generation) != raw_generation:
            return None, TokenError.MALFORMED
        if not SIGNATURE_RE.match(parts[3]):
            return None, TokenError.MALFORMED
        return {
            'version': REFRESH_TOKEN_VERSION_V1,
            'kid': None,
            'session_key': session_key,
            'generation': generation,
        }, None
    if version == REFRESH_TOKEN_VERSION_V2:
        if len(parts) != 5:
            return None, TokenError.MALFORMED
        kid = parts[1]
        if not KID_RE.match(kid):
            return None, TokenError.MALFORMED
        session_key, raw_generation = parts[2], parts[3]
        if len(session_key) != 64:
            return None, TokenError.MALFORMED
        try:
            generation = int(raw_generation)
        except (TypeError, ValueError):
            return None, TokenError.MALFORMED
        if generation < 1 or str(generation) != raw_generation:
            return None, TokenError.MALFORMED
        if not SIGNATURE_RE.match(parts[4]):
            return None, TokenError.MALFORMED
        return {
            'version': REFRESH_TOKEN_VERSION_V2,
            'kid': kid,
            'session_key': session_key,
            'generation': generation,
        }, None
    return None, TokenError.MALFORMED


def _expected_token(claims, secret):
    if claims['version'] == REFRESH_TOKEN_VERSION_V1:
        return build_refresh_token(secret, claims['session_key'],
                                   claims['generation'])
    return build_refresh_token_v2(
        secret, claims['kid'], claims['session_key'], claims['generation'])


def verify_refresh_token(token, env=None):
    """Verify a refresh token against the configured keyring.

    Returns ``(claims, kid, secret, error)``.  On success ``error`` is None,
    ``kid`` is the key id that verified the token (None for legacy v1) and
    ``secret`` is the verified key material, never logged or returned to a
    client.  On failure the first three are None and ``error`` is an internal
    ``TokenError`` classification.

    Verification never tries more than one key: legacy v1 tokens verify only
    with the explicitly configured legacy key, and v2 tokens verify only with
    the key named by their kid.  Malformed tokens, unknown kids, disabled
    kids and invalid signatures all fail closed.  None of these failures
    touches the session or its refresh lineage, so a forged token can never
    force logout or revoke a customer session.
    """
    try:
        keyring = load_keyring()
    except AuthKeyringError:
        keyring = {}
    try:
        keyring = load_keyring()
    except AuthKeyringError:
        keyring = {}
    claims, error = parse_refresh_token_structure(token)
    if error:
        return None, None, None, error
    try:
        if claims['version'] == REFRESH_TOKEN_VERSION_V1:
            secret = get_legacy_v1_secret(env=env, keyring=keyring)
            if secret is None:
                return None, None, None, TokenError.INVALID_SIGNATURE
            kid = None
        else:
            kid = claims['kid']
            if kid in get_disabled_kids():
                return None, None, None, TokenError.DISABLED_KID
            secret = keyring.get(kid)
            if secret is None:
                return None, None, None, TokenError.UNKNOWN_KID
    except (AuthKeyringError, AuthSecurityError):
        return None, None, None, TokenError.INVALID_SIGNATURE
    expected = _expected_token(claims, secret)
    if not hmac.compare_digest(expected, token):
        return None, None, None, TokenError.INVALID_SIGNATURE
    return claims, kid, secret, None
