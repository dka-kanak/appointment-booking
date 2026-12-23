# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Device registration controllers for the /api/v1/ REST API.

Endpoints:

* POST /api/v1/devices        (D1 — register device)
* PUT/PATCH /api/v1/devices/{id}  (D2 — update device metadata)
* DELETE /api/v1/devices/{id}     (D3 — deregister device)

Controllers are thin: they resolve the authenticated customer from the
bearer access token, validate input, delegate to the device service, and
wrap results in the approved ``{data, meta}`` / ``{error: {code, message,
details, request_id}}`` envelopes.

No customer ID is ever accepted from the client.  No raw push token, token
hash, ciphertext or encryption metadata is ever returned or logged.
"""

from odoo import http
from odoo.http import request

from ..models.appointment_device import DeviceTokenError

from ..services.appointment_device_service import (
    AppointmentDeviceService, DeviceServiceError)
from .api_base import (APIError, error_response, generate_request_id,
                       map_service_error, parse_json_body,
                       reject_unsupported_params, require_access_token,
                       success_response)
from .api_base import log_unexpected_exception

# Android is the first-release platform (Mobile Rollout Phase 1); iOS is
# accepted for compatibility with the later iOS rollout. Values mirror the
# appointment.device Selection field, which is the canonical allowlist.
ALLOWED_PLATFORMS = {'android', 'ios'}

# Device metadata fields that may be updated through PUT/PATCH /devices/{id}.
UPDATABLE_DEVICE_FIELDS = {'device_name', 'app_version', 'platform'}


def _device_dto(device):
    """Return the documented public DTO for a device.

    Never returns the raw push token, token hash, ciphertext or encryption
    metadata.
    """
    return {
        'id': device.id,
        'platform': device.platform,
        'device_name': device.device_name or None,
        'app_version': device.app_version or None,
        'active': device.active,
        'registered_at': _utc_z(device.registered_at),
        'last_used_at': _utc_z(device.last_used_at),
    }


def _utc_z(dt):
    """Format a datetime as an ISO-8601 string with Z suffix."""
    if not dt:
        return None
    if isinstance(dt, str):
        return dt
    return dt.strftime('%Y-%m-%dT%H:%M:%SZ')


class DeviceController(http.Controller):
    """Device registration and management endpoints."""

    # ------------------------------------------------------------------
    # D1 — POST /api/v1/devices (register device)
    # ------------------------------------------------------------------

    @http.route('/api/v1/devices', type='http', auth='public',
                methods=['POST'], csrf=False, save_session=False)
    def register_device(self, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, {})
            body = parse_json_body()
            _extra = set(body) - {'platform', 'device_token',
                                  'device_name', 'app_version'}
            if _extra:
                raise APIError('VALIDATION_ERROR',
                               'Unknown field(s): %s.'
                               % ', '.join(sorted(_extra)),
                               http_status=422,
                               details={'fields': {n: 'Unknown field.'
                                                   for n in sorted(_extra)}})

            session = require_access_token(request_id)
            customer = session.customer_id

            platform = body.get('platform')
            raw_token = body.get('device_token')
            device_name = body.get('device_name', '')
            app_version = body.get('app_version', '')

            if not isinstance(platform, str) or platform not in ALLOWED_PLATFORMS:
                raise APIError('DEVICE_PLATFORM_UNSUPPORTED',
                               'Unsupported device platform.',
                               http_status=422)
            if not isinstance(raw_token, str) or not raw_token.strip():
                raise APIError('DEVICE_TOKEN_INVALID',
                               'A device token is required.',
                               http_status=422)
            if device_name is not None and not isinstance(device_name, str):
                raise APIError('VALIDATION_ERROR',
                               'device_name must be a string.',
                               http_status=422)
            if app_version is not None and not isinstance(app_version, str):
                raise APIError('VALIDATION_ERROR',
                               'app_version must be a string.',
                               http_status=422)

            DeviceService = request.env['appointment.device.service'].sudo()
            device, created, _raw_token = DeviceService.register_device(
                customer, platform, raw_token.strip(),
                device_name=device_name.strip() if device_name else None,
                app_version=app_version.strip() if app_version else None,
                token=session._INTERNAL_TOKEN)

            return success_response({
                'device_id': device.id,
                'platform': device.platform,
                'registered': created,
            }, request_id, status=201 if created else 200)
        except DeviceServiceError as exc:
            return map_service_error(exc, request_id)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except DeviceTokenError as exc:
            log_unexpected_exception(
                exc, request_id, 'device_token_configuration')
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id, 'device_controller')
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)

    # ------------------------------------------------------------------
    # D2 — PUT/PATCH /api/v1/devices/{id} (update device metadata)
    # ------------------------------------------------------------------

    @http.route('/api/v1/devices/<int:device_id>', type='http',
                auth='public', methods=['PUT', 'PATCH'], csrf=False,
                save_session=False)
    def update_device(self, device_id, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, {})
            body = parse_json_body()

            session = require_access_token(request_id)
            customer = session.customer_id

            DeviceService = request.env['appointment.device.service'].sudo()
            device = DeviceService.resolve_device(customer, device_id,
                                                  token=session._INTERNAL_TOKEN)
            if not device:
                raise APIError('DEVICE_NOT_FOUND',
                               'Device not found.',
                               http_status=404)

            _extra = set(body) - UPDATABLE_DEVICE_FIELDS - {'device_token'}
            if _extra:
                raise APIError('VALIDATION_ERROR',
                               'Unknown field(s): %s.'
                               % ', '.join(sorted(_extra)),
                               http_status=422,
                               details={'fields': {n: 'Unknown field.'
                                                   for n in sorted(_extra)}})
            new_token = body.get('device_token')
            if 'device_token' in body and (
                    not isinstance(new_token, str) or not new_token.strip()):
                raise APIError('VALIDATION_ERROR',
                               'device_token must be a non-empty string.',
                               http_status=422)
            updates = {}
            for field in UPDATABLE_DEVICE_FIELDS:
                if field in body:
                    value = body[field]
                    if field == 'platform':
                        if value not in ALLOWED_PLATFORMS:
                            raise APIError(
                                'DEVICE_PLATFORM_UNSUPPORTED',
                                'Unsupported device platform.',
                                http_status=422)
                        updates['platform'] = value
                    elif field in ('device_name', 'app_version'):
                        if value is not None and not isinstance(value, str):
                            raise APIError(
                                'VALIDATION_ERROR',
                                '%s must be a string.' % field,
                                http_status=422)
                        updates[field] = value or False

            if not updates and 'device_token' not in body:
                raise APIError('VALIDATION_ERROR',
                               'No updatable fields provided.',
                               http_status=422)

            # Platform updates route through the device service, which owns
            # the device model's internal-token sentinel. Never call the
            # model's _write_internal from here with another model's token.
            # One atomic unit: rotation (if requested) and metadata updates
            # commit or roll back together; any failure leaves the old token
            # and device state intact. The savepoint ensures a metadata write
            # failure cannot commit a partially-applied rotation even though
            # this controller converts the failure into an error response.
            with request.env.cr.savepoint():
                if 'device_token' in body:
                    DeviceService.rotate_token(
                        device, new_token.strip(),
                        token=session._INTERNAL_TOKEN)
                if updates:
                    DeviceService.update_device(
                        device, device_name=updates.get('device_name'),
                        app_version=updates.get('app_version'),
                        platform=updates.get('platform'),
                        token=session._INTERNAL_TOKEN)

            device.invalidate_recordset()
            return success_response(_device_dto(device), request_id,
                                    status=200)
        except DeviceServiceError as exc:
            return map_service_error(exc, request_id)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except DeviceTokenError as exc:
            log_unexpected_exception(
                exc, request_id, 'device_token_configuration')
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id, 'device_controller')
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)

    # ------------------------------------------------------------------
    # D3 — DELETE /api/v1/devices/{id} (deregister device)
    # ------------------------------------------------------------------

    @http.route('/api/v1/devices/<int:device_id>', type='http',
                auth='public', methods=['DELETE'], csrf=False,
                save_session=False)
    def deregister_device(self, device_id, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, {})

            session = require_access_token(request_id)
            customer = session.customer_id

            DeviceService = request.env['appointment.device.service'].sudo()
            device = DeviceService.resolve_device(customer, device_id,
                                                  token=session._INTERNAL_TOKEN)
            if not device:
                raise APIError('DEVICE_NOT_FOUND',
                               'Device not found.',
                               http_status=404)

            DeviceService.deregister_device(
                device, reason='logout',
                token=session._INTERNAL_TOKEN)

            return success_response({}, request_id, status=200)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except DeviceTokenError as exc:
            log_unexpected_exception(
                exc, request_id, 'device_token_configuration')
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id, 'device_controller')
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)
