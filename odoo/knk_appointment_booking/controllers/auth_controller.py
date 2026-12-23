# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Authentication and customer-profile controllers for the /api/v1/ REST API.

Endpoints:

* POST /auth/request-otp        (A1)
* POST /auth/verify-otp         (A2)
* POST /auth/refresh            (A3)
* POST /auth/logout             (A4)
* POST /auth/logout-all         (A5)
* GET  /customers/me            (A6)
* PUT/PATCH /customers/me       (A7)

Controllers are thin: they parse input, resolve the authenticated customer
exclusively from the verified server-side session, delegate to existing
service/model methods and wrap results in the approved
``{data, meta}`` / ``{error: {code, message, details, request_id}}``
envelopes.

No customer ID is ever accepted from the client.  No OTP, raw token or
signing secret is ever returned or logged.
"""

from odoo import http, fields
from odoo.exceptions import ValidationError
from odoo.http import request

from ..services.auth_security import (
    build_refresh_token, build_refresh_token_v2, get_active_key,
    get_legacy_v1_secret, hash_token, is_v2_issuance_enabled)
from ..services.appointment_otp_service import OtpServiceError
from ..services.auth_security import AuthKeyringError, AuthSecurityError
from .api_base import (APIError, error_response, generate_request_id,
                       map_service_error, parse_json_body,
                       require_access_token, resolve_refresh_token,
                       success_response)
from .api_base import log_unexpected_exception

# Access token lifetime: frozen at 30 minutes (1800 seconds), distinct from
# the 30-day session idle timeout.  Overridden explicitly on every issuance so
# the service-layer default cannot silently extend it.
ACCESS_TOKEN_TTL_SECONDS = 1800

# Customer profile fields that may be updated through PUT/PATCH /customers/me.
# Identity, authentication, phone verification and security fields are
# intentionally excluded.
UPDATABLE_PROFILE_FIELDS = {'name', 'email'}


class AuthController(http.Controller):
    """Authentication and customer-profile endpoints."""

    # ------------------------------------------------------------------
    # A1 — POST /api/v1/auth/request-otp
    # ------------------------------------------------------------------

    @http.route('/api/v1/auth/request-otp', type='http', auth='public',
                methods=['POST'], csrf=False, save_session=False)
    def request_otp(self, **kwargs):
        request_id = generate_request_id()
        try:
            body = parse_json_body()
            _extra = set(body) - {'mobile_number'}
            if _extra:
                raise APIError('VALIDATION_ERROR',
                               'Unknown field(s): %s.'
                               % ', '.join(sorted(_extra)),
                               http_status=422,
                               details={'fields': {n: 'Unknown field.'
                                                   for n in sorted(_extra)}})
            mobile_number = body.get('mobile_number')
            if not isinstance(mobile_number, str) or not mobile_number.strip():
                raise APIError('VALIDATION_ERROR',
                               'A mobile number is required.',
                               http_status=422)
            ip_address = request.httprequest.remote_addr
            OtpService = request.env['appointment.otp.service'].sudo()
            try:
                OtpService.request_otp(
                    mobile_number, purpose='login', customer=None,
                    ip_address=ip_address)
            except OtpServiceError as exc:
                return map_service_error(exc, request_id)
            except (AuthSecurityError, AuthKeyringError) as exc:
                return map_service_error(exc, request_id)
            return success_response(
                {'expires_in_seconds': 300}, request_id, status=200)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)

    # ------------------------------------------------------------------
    # A2 — POST /api/v1/auth/verify-otp
    # ------------------------------------------------------------------

    @http.route('/api/v1/auth/verify-otp', type='http', auth='public',
                methods=['POST'], csrf=False, save_session=False)
    def verify_otp(self, **kwargs):
        request_id = generate_request_id()
        try:
            body = parse_json_body()
            _extra = set(body) - {'mobile_number', 'otp', 'name'}
            if _extra:
                raise APIError('VALIDATION_ERROR',
                               'Unknown field(s): %s.'
                               % ', '.join(sorted(_extra)),
                               http_status=422,
                               details={'fields': {n: 'Unknown field.'
                                                   for n in sorted(_extra)}})
            mobile_number = body.get('mobile_number')
            code = body.get('otp')
            name = body.get('name')
            if not isinstance(mobile_number, str) or not mobile_number.strip():
                raise APIError('VALIDATION_ERROR',
                               'A mobile number is required.',
                               http_status=422)
            if not isinstance(code, str) or not code:
                raise APIError('VALIDATION_ERROR', 'An OTP code is required.',
                               http_status=422)
            OtpService = request.env['appointment.otp.service'].sudo()
            try:
                challenge = OtpService.verify_otp(
                    mobile_number, code, purpose='login')
            except OtpServiceError as exc:
                return map_service_error(exc, request_id)
            except (AuthSecurityError, AuthKeyringError) as exc:
                return map_service_error(exc, request_id)

            # Resolve the customer server-side from the verified challenge.
            # A client-supplied customer ID is never accepted as identity.
            customer = challenge.customer_id
            if not customer:
                # New registration: a name is required to create the partner.
                if not isinstance(name, str) or not name.strip():
                    raise APIError('VALIDATION_ERROR',
                                   'A name is required for registration.',
                                   http_status=422)
                customer = request.env['res.partner'].sudo().create({
                    'name': name.strip(),
                    'phone': challenge.mobile_number,
                })

            # Narrow elevation: only the trusted session-creation calls
            # below run as sudo; identity still comes from the verified
            # OTP challenge above, never from request data.
            SessionService = request.env['appointment.session.service'].sudo()
            SessionModel = request.env['appointment.auth.session']
            TOKEN = SessionModel._INTERNAL_TOKEN
            now = fields.Datetime.now()
            session, session_key, _access_token = SessionService.create_session(
                customer, now=now, token=TOKEN)
            # Issue the access token with the frozen 30-minute TTL (distinct
            # from the 30-day session idle timeout).
            access_token = SessionService.issue_access_token(
                session, ttl_seconds=ACCESS_TOKEN_TTL_SECONDS, now=now,
                token=TOKEN, touch=True)

            # Build the initial refresh-token generation row (generation 1).
            Refresh = request.env['appointment.refresh.token'].sudo()
            if is_v2_issuance_enabled():
                active = get_active_key()
                if active is not None:
                    active_kid, active_secret = active
                    refresh_token = build_refresh_token_v2(
                        active_secret, active_kid, session_key, 1)
                    kid = active_kid
                else:
                    secret = get_legacy_v1_secret(env=request.env)
                    refresh_token = build_refresh_token(
                        secret, session_key, 1)
                    kid = None
            else:
                secret = get_legacy_v1_secret(env=request.env)
                refresh_token = build_refresh_token(
                    secret, session_key, 1)
                kid = None
            Refresh._create_generation(
                session, 1, hash_token(refresh_token), now, kid=kid)

            return success_response({
                'access_token': access_token,
                'refresh_token': refresh_token,
                'token_type': 'Bearer',
                'access_expires_in_seconds': ACCESS_TOKEN_TTL_SECONDS,
                'refresh_expires_in_seconds': 2592000,
                'customer': {
                    'id': customer.id,
                    'name': customer.name,
                    'mobile_number': customer.phone or None,
                    'email': customer.email or None,
                },
            }, request_id, status=200)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)

    # ------------------------------------------------------------------
    # A3 — POST /api/v1/auth/refresh
    # ------------------------------------------------------------------

    @http.route('/api/v1/auth/refresh', type='http', auth='public',
                methods=['POST'], csrf=False, save_session=False)
    def refresh(self, **kwargs):
        request_id = generate_request_id()
        try:
            if request.httprequest.content_length:
                _body = parse_json_body()
                if _body:
                    raise APIError('VALIDATION_ERROR',
                                   'Unknown field(s): %s.'
                                   % ', '.join(sorted(_body)),
                                   http_status=422,
                                   details={'fields': {n: 'Unknown field.'
                                                       for n in sorted(_body)}})
            refresh_token = resolve_refresh_token(request_id)
            SessionService = request.env['appointment.session.service'].sudo()
            RefreshModel = SessionService._refresh_model()
            TOKEN = SessionService._session_model()._INTERNAL_TOKEN
            result = SessionService.refresh_access_token(
                refresh_token, token=TOKEN)
            outcome = result['outcome']
            if outcome in (RefreshModel.OUTCOME_ROTATED,
                           RefreshModel.OUTCOME_GRACE):
                return success_response({
                    'access_token': result['access_token'],
                    'refresh_token': result['refresh_token'],
                    'token_type': 'Bearer',
                    'access_expires_in_seconds': ACCESS_TOKEN_TTL_SECONDS,
                    'refresh_expires_in_seconds': 2592000,
                }, request_id, status=200)
            if outcome == RefreshModel.OUTCOME_INVALID:
                raise APIError('UNAUTHENTICATED',
                               'Invalid or malformed refresh token.',
                               http_status=401)
            if outcome == RefreshModel.OUTCOME_EXPIRED:
                raise APIError('TOKEN_EXPIRED',
                               'The refresh token has expired.',
                               http_status=401)
            if outcome == RefreshModel.OUTCOME_REVOKED:
                raise APIError('FORBIDDEN',
                               'The refresh token has been revoked.',
                               http_status=403)
            if outcome == RefreshModel.OUTCOME_REUSED:
                raise APIError('FORBIDDEN',
                               'Refresh token replay detected. Session '
                               'lineage revoked.',
                               http_status=403)
            raise APIError('INTERNAL_ERROR',
                           'Unexpected refresh outcome.',
                           http_status=500)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)

    # ------------------------------------------------------------------
    # A4 — POST /api/v1/auth/logout
    # ------------------------------------------------------------------

    @http.route('/api/v1/auth/logout', type='http', auth='public',
                methods=['POST'], csrf=False, save_session=False)
    def logout(self, **kwargs):
        request_id = generate_request_id()
        try:
            session = require_access_token(request_id)
            SessionService = request.env['appointment.session.service'].sudo()
            TOKEN = session._INTERNAL_TOKEN
            SessionService.revoke_session(session, 'logout', token=TOKEN)
            return success_response({}, request_id, status=200)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)

    # ------------------------------------------------------------------
    # A5 — POST /api/v1/auth/logout-all
    # ------------------------------------------------------------------

    @http.route('/api/v1/auth/logout-all', type='http', auth='public',
                methods=['POST'], csrf=False, save_session=False)
    def logout_all(self, **kwargs):
        request_id = generate_request_id()
        try:
            session = require_access_token(request_id)
            customer = session.customer_id
            SessionService = request.env['appointment.session.service'].sudo()
            TOKEN = session._INTERNAL_TOKEN
            SessionService.revoke_all_sessions(customer, 'logout_all',
                                               token=TOKEN)
            return success_response({}, request_id, status=200)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)

    # ------------------------------------------------------------------
    # A6 — GET /api/v1/customers/me
    # ------------------------------------------------------------------

    @http.route('/api/v1/customers/me', type='http', auth='public',
                methods=['GET'], csrf=False, save_session=False)
    def customers_me(self, **kwargs):
        request_id = generate_request_id()
        try:
            session = require_access_token(request_id)
            customer = session.customer_id
            return success_response({
                'id': customer.id,
                'name': customer.name,
                'mobile_number': customer.phone or None,
                'email': customer.email or None,
            }, request_id, status=200)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)

    # ------------------------------------------------------------------
    # A7 — PUT/PATCH /api/v1/customers/me
    # ------------------------------------------------------------------

    @http.route('/api/v1/customers/me', type='http', auth='public',
                methods=['PUT', 'PATCH'], csrf=False, save_session=False)
    def customers_me_update(self, **kwargs):
        request_id = generate_request_id()
        try:
            session = require_access_token(request_id)
            customer = session.customer_id
            body = parse_json_body()
            extra_fields = set(body) - UPDATABLE_PROFILE_FIELDS
            if extra_fields:
                raise APIError(
                    'VALIDATION_ERROR',
                    'Unsupported field(s): %s.'
                    % ', '.join(sorted(extra_fields)),
                    http_status=422,
                    details={'fields': {n: 'Unknown field.'
                                        for n in sorted(extra_fields)}})
            # PUT = full replacement (API_SPEC §3.7): both updatable fields
            # must be present every time; email:null explicitly clears.
            # PATCH = partial update: omitted fields unchanged.
            if request.httprequest.method == 'PUT':
                missing = UPDATABLE_PROFILE_FIELDS - set(body)
                if missing:
                    raise APIError(
                        'VALIDATION_ERROR',
                        'PUT requires all updatable fields: %s.'
                        % ', '.join(sorted(missing)),
                        http_status=422,
                        details={'fields': {n: 'Required for PUT.'
                                            for n in sorted(missing)}})
            updates = {}
            for field in UPDATABLE_PROFILE_FIELDS:
                if field in body:
                    value = body[field]
                    if field == 'name':
                        if not isinstance(value, str) or not value.strip():
                            raise APIError('VALIDATION_ERROR',
                                           'Name must be a non-empty string.',
                                           http_status=422)
                        updates['name'] = value.strip()
                    elif field == 'email':
                        if value is not None and value != '':
                            if not isinstance(value, str) or '@' not in value:
                                raise APIError('VALIDATION_ERROR',
                                               'A valid email is required.',
                                               http_status=422)
                            updates['email'] = value.strip()
                        else:
                            updates['email'] = False
            if not updates:
                raise APIError('VALIDATION_ERROR',
                               'No updatable fields provided.',
                               http_status=422)
            # Narrowly scoped sudo: the authenticated customer updates only
            # their own partner record.  Customers are not Odoo users and the
            # public user cannot write res.partner.
            customer.sudo().write(updates)
            customer.invalidate_recordset()
            return success_response({
                'id': customer.id,
                'name': customer.name,
                'mobile_number': customer.phone or None,
                'email': customer.email or None,
            }, request_id, status=200)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)
