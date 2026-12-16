# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Public read controllers for availability (WP2-E-2 Group E).

Endpoints:

* GET /api/v1/availability/dates      (Group E1 — available dates in range)
* GET /api/v1/availability/slots      (Group E2 — available slots for a date)
* POST /api/v1/availability/validate  (Group E3 — validate a selected slot)

Controllers are thin: they delegate to the stateless
``appointment.availability`` model (which performs all schedule, buffer,
leave, horizon and notice calculations) and wrap results in the approved
``{data, meta}`` / ``{error: {code, message, details, request_id}}``
envelopes.

Availability validation is a read-only query — it never creates a booking
or reserves a slot (PRD §5.3).
"""

from datetime import date, datetime, time

from odoo import http
from odoo.http import request

from .api_base import (APIError, error_response, generate_request_id,
                       parse_json_body, reject_unsupported_params,
                       success_response)
from .api_base import log_unexpected_exception


def _parse_date(value):
    """Parse a ``YYYY-MM-DD`` string into a ``datetime.date``.

    Raises ``APIError(422, 'VALIDATION_ERROR')`` on malformed input.
    """
    if not isinstance(value, str):
        raise APIError('VALIDATION_ERROR', 'Date must be a string.',
                       http_status=422)
    try:
        return datetime.strptime(value, '%Y-%m-%d').date()
    except ValueError:
        raise APIError('VALIDATION_ERROR',
                       'Invalid date format. Expected YYYY-MM-DD.',
                       http_status=422)


def _parse_time(value):
    """Parse a ``HH:MM`` string into a ``datetime.time``.

    Raises ``APIError(422, 'VALIDATION_ERROR')`` on malformed input.
    """
    if not isinstance(value, str):
        raise APIError('VALIDATION_ERROR', 'Time must be a string.',
                       http_status=422)
    try:
        parts = value.split(':')
        if len(parts) < 2:
            raise ValueError
        return time(int(parts[0]), int(parts[1]),
                    int(parts[2]) if len(parts) > 2 else 0)
    except (ValueError, IndexError):
        raise APIError('VALIDATION_ERROR',
                       'Invalid time format. Expected HH:MM.',
                       http_status=422)


def _slot_label(slot):
    """Convert an availability slot to the public response format.

    The availability engine already returns ``local_start``/``local_end``
    as business-local ``HH:MM`` strings; they are reused directly.
    """
    return {
        'start': slot['local_start'],
        'end': slot['local_end'],
        'available': True,
    }


def _require_business(business_id, request_id):
    """Fetch and validate an active, booking-enabled business."""
    Business = request.env['appointment.business'].sudo()
    business = Business.browse(int(business_id))
    if not business.exists() or not business.active \
            or not business.booking_enabled:
        raise APIError('NOT_FOUND', 'Business not found.',
                       http_status=404)
    return business


def _require_service(service_id, business, request_id):
    """Fetch and validate an active, booking-enabled service in the business."""
    Service = request.env['appointment.service'].sudo()
    service = Service.browse(int(service_id))
    if (not service.exists() or not service.active
            or not service.booking_enabled
            or service.business_id.id != business.id):
        raise APIError('NOT_FOUND', 'Service not found.',
                       http_status=404)
    return service


def _optional_staff(staff_id, business, service, request_id):
    """Fetch and validate an optional staff member assigned to the service."""
    if not staff_id:
        return None
    Staff = request.env['appointment.staff'].sudo()
    staff = Staff.browse(int(staff_id))
    if (not staff.exists() or not staff.active
            or not staff.booking_enabled
            or staff.business_id.id != business.id
            or staff not in service.staff_ids):
        raise APIError('NOT_FOUND', 'Staff not found.',
                       http_status=404)
    return staff


class AvailabilityController(http.Controller):
    """Public availability read endpoints."""

    # ------------------------------------------------------------------
    # Group E1 — GET /api/v1/availability/dates
    # ------------------------------------------------------------------

    @http.route('/api/v1/availability/dates', type='http', auth='public',
                methods=['GET'], csrf=False, save_session=False)
    def availability_dates(self, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(
                kwargs,
                {'business_id', 'service_id', 'staff_id', 'from', 'to'},
            )
            if not kwargs.get('business_id'):
                raise APIError('VALIDATION_ERROR',
                               'business_id is required.',
                               http_status=422)
            if not kwargs.get('service_id'):
                raise APIError('VALIDATION_ERROR',
                               'service_id is required.',
                               http_status=422)

            business = _require_business(kwargs['business_id'], request_id)
            service = _require_service(kwargs['service_id'], business,
                                       request_id)
            staff = _optional_staff(kwargs.get('staff_id'), business, service,
                                    request_id)

            from_date = _parse_date(kwargs['from']) if kwargs.get('from') \
                else None
            to_date = _parse_date(kwargs['to']) if kwargs.get('to') else None

            Availability = request.env['appointment.availability'].sudo()
            result = Availability.get_available_dates(
                business, service, from_date=from_date, to_date=to_date,
                staff=staff)

            return success_response({
                'timezone': business.timezone or 'UTC',
                'dates': result,
            }, request_id, status=200)
        except APIError as exc:
            return error_response(exc.code, exc.message, request_id,
                                  status=exc.http_status,
                                  details=exc.details)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return error_response('INTERNAL_ERROR',
                                  'An unexpected error occurred.',
                                  request_id, status=500)

    # ------------------------------------------------------------------
    # Group E2 — GET /api/v1/availability/slots
    # ------------------------------------------------------------------

    @http.route('/api/v1/availability/slots', type='http', auth='public',
                methods=['GET'], csrf=False, save_session=False)
    def availability_slots(self, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(
                kwargs,
                {'business_id', 'service_id', 'staff_id', 'date'},
            )
            if not kwargs.get('business_id'):
                raise APIError('VALIDATION_ERROR',
                               'business_id is required.',
                               http_status=422)
            if not kwargs.get('service_id'):
                raise APIError('VALIDATION_ERROR',
                               'service_id is required.',
                               http_status=422)
            if not kwargs.get('date'):
                raise APIError('VALIDATION_ERROR',
                               'date is required.',
                               http_status=422)

            business = _require_business(kwargs['business_id'], request_id)
            service = _require_service(kwargs['service_id'], business,
                                       request_id)
            staff = _optional_staff(kwargs.get('staff_id'), business, service,
                                    request_id)
            local_date = _parse_date(kwargs['date'])

            Availability = request.env['appointment.availability'].sudo()
            slots = Availability.get_available_slots(
                business, service, local_date, staff=staff)

            return success_response({
                'timezone': business.timezone or 'UTC',
                'date': kwargs['date'],
                'slots': [_slot_label(s) for s in slots],
            }, request_id, status=200)
        except APIError as exc:
            return error_response(exc.code, exc.message, request_id,
                                  status=exc.http_status,
                                  details=exc.details)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return error_response('INTERNAL_ERROR',
                                  'An unexpected error occurred.',
                                  request_id, status=500)

    # ------------------------------------------------------------------
    # Group E3 — POST /api/v1/availability/validate
    # ------------------------------------------------------------------

    @http.route('/api/v1/availability/validate', type='http', auth='public',
                methods=['POST'], csrf=False, save_session=False)
    def availability_validate(self, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(
                kwargs,
                {'business_id', 'service_id', 'staff_id', 'date',
                 'start_time'},
            )
            body = parse_json_body()
            allowed = {'business_id', 'service_id', 'staff_id', 'date',
                       'start_time'}
            extra = set(body) - allowed
            if extra:
                raise APIError('VALIDATION_ERROR',
                               'Unsupported field(s): %s.'
                               % ', '.join(sorted(extra)),
                               http_status=422)
            if not body.get('business_id'):
                raise APIError('VALIDATION_ERROR',
                               'business_id is required.',
                               http_status=422)
            if not body.get('service_id'):
                raise APIError('VALIDATION_ERROR',
                               'service_id is required.',
                               http_status=422)
            if not body.get('date'):
                raise APIError('VALIDATION_ERROR',
                               'date is required.',
                               http_status=422)
            if not body.get('start_time'):
                raise APIError('VALIDATION_ERROR',
                               'start_time is required.',
                               http_status=422)

            business = _require_business(str(body['business_id']), request_id)
            service = _require_service(str(body['service_id']), business,
                                       request_id)
            staff = _optional_staff(body.get('staff_id'), business, service,
                                    request_id)
            local_date = _parse_date(body['date'])
            start_time = _parse_time(body['start_time'])

            Availability = request.env['appointment.availability'].sudo()
            result = Availability.validate_slot(
                business, service, local_date, start_time, staff=staff)

            return success_response({
                'available': bool(result.get('available')),
                'reason': result.get('reason') or None,
                'timezone': result.get('timezone') or business.timezone
                or 'UTC',
            }, request_id, status=200)
        except APIError as exc:
            return error_response(exc.code, exc.message, request_id,
                                  status=exc.http_status,
                                  details=exc.details)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return error_response('INTERNAL_ERROR',
                                  'An unexpected error occurred.',
                                  request_id, status=500)
