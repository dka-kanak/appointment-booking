# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Shared API base infrastructure for the /api/v1/ REST controllers.

Provides:

* Consistent success envelope ``{data, meta}``.
* Consistent error envelope ``{error: {code, message, details, request_id}, meta}``.
* Request ID generation and propagation to body, meta and
  ``X-Request-ID`` response header.
* Bearer access-token resolution through ``appointment.session.service``.
* JSON body parsing and strict validation.
* HTTP status mapping for service-layer errors.
* Safe unexpected-exception handling (generic 500, no internals leaked).
* Offset-based pagination parsing helper (default 20, maximum 100).

Controllers must remain thin and delegate business logic to services.
Never log credentials, OTPs, raw access tokens, refresh tokens or signing
secrets.
"""

import logging
import secrets

from odoo import http
from odoo.http import request
from odoo.exceptions import AccessError, ValidationError

from ..services.auth_security import AuthKeyringError, AuthSecurityError

_logger = logging.getLogger(__name__)


class APIError(Exception):
    """Structured API error with a stable code, message and HTTP status."""

    def __init__(self, code, message, http_status=400, details=None,
                 retry_after=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.details = details or {}
        self.retry_after = retry_after


def log_unexpected_exception(exc=None, request_id=None, context=None):
    """Log an unexpected exception with traceback and request ID.

    Safe to call from an ``except`` block: ``logger.exception`` captures the
    active traceback. Exception type/message text is never interpolated into
    the log message by this helper, and callers must never pass tokens,
    secrets, OTPs or credentials as arguments.
    """
    _logger.exception(
        'Unhandled API exception request_id=%s context=%s',
        request_id, context or 'api')


def generate_request_id():
    """Return an opaque, non-secret request identifier."""
    return secrets.token_hex(16)


def success_response(data, request_id, status=200, extra_headers=None,
                     pagination=None):
    """Build a ``{data, meta}`` success response with ``X-Request-ID``.

    List endpoints pass ``pagination={'limit':…, 'offset':…, 'total':…}``
    so ``data`` is the plain array and paging fields live in ``meta``
    (API_SPEC §1.4/§1.7).
    """
    meta = {'request_id': request_id}
    if pagination:
        meta.update(pagination)
    body = {'data': data, 'meta': meta}
    headers = dict(extra_headers or {})
    headers['X-Request-ID'] = request_id
    return request.make_json_response(body, status=status, headers=headers)


def error_response(code, message, request_id, status=400, details=None,
                   retry_after=None, extra_headers=None):
    """Build ``{error: {code, message, details, request_id}, meta}``."""
    body = {'error': {
        'code': code,
        'message': message,
        'details': details or {},
        'request_id': request_id,
    }, 'meta': {'request_id': request_id}}
    headers = dict(extra_headers or {})
    headers['X-Request-ID'] = request_id
    if retry_after:
        headers['Retry-After'] = str(retry_after)
    return request.make_json_response(body, status=status, headers=headers)


def parse_json_body():
    """Parse and return the JSON request body as a dict.

    Raises ``APIError(400, 'BAD_REQUEST')`` when the body is absent,
    malformed or not a JSON object (API_SPEC §1.6).
    """
    try:
        data = request.get_json_data()
    except (ValueError, AttributeError, TypeError):
        raise APIError('BAD_REQUEST', 'Invalid JSON request body.',
                       http_status=400)
    if not isinstance(data, dict):
        raise APIError('BAD_REQUEST', 'Request body must be a JSON object.',
                       http_status=400)
    return data


def _bearer_token_from_header():
    """Return the raw bearer token, or ``None`` when absent/malformed."""
    auth_header = request.httprequest.headers.get('Authorization', '')
    if not auth_header.startswith('Bearer '):
        return None
    token = auth_header[7:].strip()
    return token or None


def resolve_access_token():
    """Resolve the bearer access token from the Authorization header.

    Returns ``(session, token)`` where ``session`` is an
    ``appointment.auth.session`` recordset (possibly empty) and ``token`` is
    the raw bearer string or ``None`` when no Authorization header is present.
    """
    token = _bearer_token_from_header()
    if token is None:
        return request.env['appointment.auth.session'], None
    SessionModel = request.env['appointment.auth.session']
    SessionService = request.env['appointment.session.service'].sudo()
    session = SessionService.authenticate_access_token(
        token, token=SessionModel._INTERNAL_TOKEN)
    return session, token


def resolve_access_token_detailed():
    """Resolve the bearer token with its authentication outcome (T6.2).

    Returns ``(session, token, outcome)`` where ``outcome`` is one of the
    session service ``OUTCOME_*`` constants.  ``'expired'`` is reported
    only when the presented token is a genuine access token whose
    lifetime has elapsed on a still-live session; missing, malformed,
    unknown, revoked and session-expired tokens are all ``'invalid'``,
    so no token/session existence detail leaks beyond the API_SPEC §1.6
    distinction.
    """
    token = _bearer_token_from_header()
    if token is None:
        return request.env['appointment.auth.session'], None, 'invalid'
    SessionModel = request.env['appointment.auth.session']
    SessionService = request.env['appointment.session.service'].sudo()
    session, outcome = SessionService.authenticate_access_token_detailed(
        token, token=SessionModel._INTERNAL_TOKEN)
    return session, token, outcome


def require_access_token(request_id):
    """Resolve and require a valid access token, returning the session record.

    Raises ``APIError(401, 'TOKEN_EXPIRED')`` when the presented access
    token is genuine but expired, and ``APIError(401, 'UNAUTHENTICATED')``
    for missing, malformed, unknown, revoked or session-expired tokens
    (API_SPEC §1.6).  Messages are fixed and reveal nothing further.
    """
    session, _token, outcome = resolve_access_token_detailed()
    if session:
        return session
    if outcome == 'expired':
        raise APIError('TOKEN_EXPIRED', 'Access token expired.',
                       http_status=401)
    raise APIError('UNAUTHENTICATED', 'Missing or invalid access token.',
                   http_status=401)


def resolve_refresh_token(request_id):
    """Resolve the bearer refresh token from the Authorization header.

    Raises ``APIError(401, 'UNAUTHENTICATED')`` when missing or
    malformed (API_SPEC §1.6/§3.3).
    """
    auth_header = request.httprequest.headers.get('Authorization', '')
    if not auth_header.startswith('Bearer '):
        raise APIError('UNAUTHENTICATED',
                       'Missing or invalid refresh token.', http_status=401)
    token = auth_header[7:].strip()
    if not token:
        raise APIError('UNAUTHENTICATED',
                       'Missing or invalid refresh token.', http_status=401)
    return token


def paginate_params(limit=None, offset=None):
    """Parse and validate offset-based pagination parameters.

    Returns ``(limit, offset)`` with default limit 20 and maximum 100.
    Rejects negative, malformed or excessive values.
    """
    try:
        limit = 20 if limit is None else int(limit)
    except (TypeError, ValueError):
        raise APIError('VALIDATION_ERROR', 'Invalid limit parameter.',
                       http_status=422)
    try:
        offset = 0 if offset is None else int(offset)
    except (TypeError, ValueError):
        raise APIError('VALIDATION_ERROR', 'Invalid offset parameter.',
                       http_status=422)
    if limit < 1:
        raise APIError('VALIDATION_ERROR', 'Limit must be positive.',
                       http_status=422)
    if limit > 100:
        raise APIError('VALIDATION_ERROR', 'Limit must not exceed 100.',
                       http_status=422)
    if offset < 0:
        raise APIError('VALIDATION_ERROR', 'Offset must not be negative.',
                       http_status=422)
    return limit, offset


def reject_unsupported_params(params, allowed):
    """Reject request parameters that are not in the allowed set."""
    extra = set(params) - set(allowed)
    if extra:
        raise APIError('VALIDATION_ERROR',
                       'Unsupported parameter(s): %s.'
                       % ', '.join(sorted(extra)),
                       http_status=422)


def map_service_error(exc, request_id):
    """Map a service-layer exception to an API error response."""
    if isinstance(exc, APIError):
        return error_response(exc.code, exc.message, request_id,
                              status=exc.http_status,
                              details=exc.details,
                              retry_after=exc.retry_after)
    if isinstance(exc, (AuthSecurityError, AuthKeyringError)):
        # Missing/weak auth configuration: fail closed as a deployment
        # problem (503), never as customer error. No internals exposed.
        log_unexpected_exception(exc, request_id, 'auth_not_configured')
        return error_response('AUTH_NOT_CONFIGURED',
                              'Authentication is not configured.',
                              request_id, status=503)
    if isinstance(exc, ValidationError):
        # T6.3: stable spec code with a fixed message.  The exception's
        # own text may carry ORM/model internals and is never returned.
        # (Domain service errors below are plain Exception subclasses
        # with their own code/message contract and are unaffected;
        # MarkAsPaidNotAllowed is an internal-only error that defines
        # no public HTTP contract, API_SPEC §1.6.)
        return error_response('VALIDATION_ERROR',
                              'The request is invalid.',
                              request_id, status=422)
    if isinstance(exc, AccessError):
        return error_response(
            'FORBIDDEN',
            'You do not have permission to perform this action.',
            request_id, status=403)
    # Domain service errors (OtpServiceError, BookingServiceError,
    # DeviceServiceError, ...) carry a stable code/message contract.
    code = getattr(exc, 'code', None)
    message = getattr(exc, 'message', None)
    if code and message:
        status = getattr(exc, 'http_status', None) or 400
        return error_response(code, message, request_id, status=status,
                              retry_after=getattr(exc, 'retry_after', None))
    log_unexpected_exception(exc, request_id, 'map_service_error')
    return error_response('INTERNAL_ERROR', 'An unexpected error occurred.',
                          request_id, status=500)
