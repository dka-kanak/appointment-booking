# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Authenticated booking lifecycle controllers (WP2-E-3).

Endpoints:

* POST /api/v1/bookings           (D1 — create booking)
* GET  /api/v1/bookings           (D2 — list customer bookings)
* GET  /api/v1/bookings/{id}      (D3 — booking detail)
* POST /api/v1/bookings/{id}/cancel  (D4 — cancel booking)
* POST /api/v1/bookings/{id}/reschedule  (D5 — reschedule booking)

Controllers are thin: they resolve the authenticated customer from the
bearer access token, validate input, delegate to the existing booking
service, and wrap results in the approved ``{data, meta}`` /
``{error: {code, message, details, request_id}}`` envelopes.

No customer ID is ever accepted from the client.  No payment provider
calls are made.
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from odoo import http, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.http import request

from ..services.booking_service import BookingServiceError
from .api_base import (APIError, error_response, generate_request_id,
                       map_service_error, paginate_params,
                       parse_json_body, reject_unsupported_params,
                       require_access_token, success_response)
from .api_base import log_unexpected_exception

# Access token lifetime: frozen at 30 minutes (1800 seconds)
ACCESS_TOKEN_TTL_SECONDS = 1800

# Documented booking status groups for the list endpoint
STATUS_GROUP_UPCOMING = (
    'confirmed', 'pending_confirmation', 'pending_payment')

# Customer action eligibility by booking status (PRD §7.1/§7.2, D2/D3)
CANCELLABLE_STATUSES = ('confirmed', 'pending_confirmation', 'pending_payment')
RESCHEDULABLE_STATUSES = ('confirmed', 'pending_confirmation')

# Allowed booking create body fields
BOOKING_CREATE_FIELDS = {
    'business_id', 'service_id', 'staff_id', 'appointment_date',
    'start_time', 'customer_notes', 'answers', 'payment_option',
}

# Allowed booking cancel body fields
BOOKING_CANCEL_FIELDS = {'reason'}

# Allowed booking reschedule body fields
BOOKING_RESCHEDULE_FIELDS = {
    'appointment_date', 'start_time', 'staff_id',
}

# Allowed booking list query params
BOOKING_LIST_PARAMS = {'status_group', 'status', 'limit', 'offset'}

# Booking source for mobile-API-created bookings: server-derived constant
# (PRD §4.7 enum; never client-supplied — the create allow-list excludes it).
# Phase 1 mobile client is Android; iOS derivation is future scope.
BOOKING_SOURCE_API = 'android'


def _reject_unknown_body_fields(body, allowed):
    """Reject request body fields outside the endpoint's allow-list."""
    unknown = sorted(set(body) - set(allowed))
    if unknown:
        raise APIError(
            'VALIDATION_ERROR',
            'Unknown field(s): %s.' % ', '.join(unknown),
            http_status=422,
            details={'fields': {name: 'Unknown field.' for name in unknown}},
        )


def _utc_z(dt):
    """Format a naive UTC datetime as an ISO-8601 string with Z suffix."""
    if not dt:
        return None
    if isinstance(dt, str):
        dt = fields.Datetime.to_datetime(dt)
    return dt.strftime('%Y-%m-%dT%H:%M:%SZ')


def _decimal_str(value):
    """Format a monetary value as a decimal string with two places."""
    if value is None:
        return '0.00'
    return f'{float(value):.2f}'


def _currency_code(currency_id):
    """Return the ISO currency code for a currency record id."""
    if not currency_id:
        return ''
    Currency = request.env['res.currency'].sudo().browse(int(currency_id))
    if not Currency.exists():
        return ''
    return getattr(Currency, 'code', None) or Currency.name or ''


def _local_time_str(dt, tz_name):
    """Format a naive UTC datetime as HH:MM in the given IANA timezone."""
    if not dt:
        return None
    if isinstance(dt, str):
        dt = fields.Datetime.to_datetime(dt)
    dt_utc = dt.replace(tzinfo=UTC)
    try:
        tz = ZoneInfo(tz_name or 'UTC')
    except Exception:
        tz = ZoneInfo('UTC')
    return dt_utc.astimezone(tz).strftime('%H:%M')


def _booking_dto_from_record(booking, include_answers=False,
                            include_reschedule_lineage=False):
    """Transform a booking record into the public Booking DTO (§5.10).

    Money values are decimal strings; currency is an ISO code; datetimes
    use UTC Z formatting; local date/times use the business timezone.
    Never exposes internal notes, internal transaction IDs, or another
    customer's data. ``include_answers`` and ``include_reschedule_lineage``
    add detail-only fields (custom answers and the Task 5 previous-slot
    snapshots); they never alter the frozen §5.10 key set in list/create
    responses.
    """
    status = booking.booking_status
    hold_expires_at = booking.hold_expires_at
    now_naive = fields.Datetime.to_datetime(fields.Datetime.now())
    hold_active = (
        status == 'pending_payment'
        and hold_expires_at is not None
        and hold_expires_at > now_naive
    )
    tz_name = booking.booking_timezone or 'UTC'
    dto = {
        'booking_id': booking.id,
        'booking_number': booking.name,
        'business_id': booking.business_id.id,
        'business_name': booking.business_id.name,
        'service_id': booking.service_id.id,
        'service_name': booking.service_name,
        'staff_id': booking.staff_id.id,
        'staff_name': booking.staff_name,
        'status': status,
        'payment_option': booking.payment_option or None,
        'payment_status': booking.payment_status,
        # D-T0-11 narrow freeze: no-intent/Pay-at-Business values are
        # null/false. Intent-backed resolution is deferred to the
        # separately authorized future online-payment release (E7-B);
        # values here must not be read as intent-derived.
        'payment_reference': None,
        'reconciliation_required': False,
        'total_amount': _decimal_str(booking.total_amount),
        'currency': _currency_code(booking.currency_id.id),
        'date': fields.Date.to_string(booking.appointment_date),
        'start_time': _local_time_str(booking.start_datetime, tz_name),
        'end_time': _local_time_str(booking.end_datetime, tz_name),
        'timezone': tz_name,
        'start_datetime_utc': _utc_z(booking.start_datetime),
        'end_datetime_utc': _utc_z(booking.end_datetime),
        'hold_active': hold_active,
        'hold_expires_at': _utc_z(hold_expires_at),
        'cancellation_eligible': status in CANCELLABLE_STATUSES,
        'reschedule_eligible': status in RESCHEDULABLE_STATUSES,
        'cancellation_reason': booking.cancellation_reason or None,
        'rescheduled_from_id': None,
        'created_at': _utc_z(booking.create_date),
        'updated_at': _utc_z(booking.write_date),
    }
    if include_answers:
        dto['answers'] = [
            {'question_id': answer.question_id.id,
             'value': answer.get_typed_value()}
            for answer in booking.answer_ids
        ]
    if include_reschedule_lineage:
        dto['previous_start_datetime'] = _utc_z(booking.previous_start_datetime)
        dto['previous_end_datetime'] = _utc_z(booking.previous_end_datetime)
    return dto


def _booking_dto_from_result(result):
    """Transform a service-layer ``_booking_result`` dict into the public
    Booking DTO (§5.10). Same field set as ``_booking_dto_from_record``;
    the frozen §5.10 key set is unchanged (no detail-only keys here).
    """
    status = result['status']
    hold_expires_at = result.get('hold_expires_at')
    hold_expires_dt = (
        fields.Datetime.to_datetime(hold_expires_at)
        if isinstance(hold_expires_at, str) else hold_expires_at)
    now_naive = fields.Datetime.to_datetime(fields.Datetime.now())
    hold_active = (
        status == 'pending_payment'
        and hold_expires_dt is not None
        and hold_expires_dt > now_naive
    )
    tz_name = result.get('timezone') or 'UTC'
    return {
        'booking_id': result['booking_id'],
        'booking_number': result['booking_number'],
        'business_id': result['business_id'],
        'business_name': result.get('business_name'),
        'service_id': result['service_id'],
        'service_name': result['service_name'],
        'staff_id': result['staff_id'],
        'staff_name': result['staff_name'],
        'status': status,
        'payment_option': result.get('payment_option') or None,
        'payment_status': result['payment_status'],
        # D-T0-11 narrow freeze: no-intent/Pay-at-Business values are
        # null/false. Intent-backed resolution is deferred to the
        # separately authorized future online-payment release (E7-B);
        # values here must not be read as intent-derived.
        'payment_reference': None,
        'reconciliation_required': False,
        'total_amount': _decimal_str(result['total_amount']),
        'currency': _currency_code(result['currency_id']),
        'date': result['appointment_date'],
        'start_time': _local_time_str(result['start_datetime'], tz_name),
        'end_time': _local_time_str(result['end_datetime'], tz_name),
        'timezone': tz_name,
        'start_datetime_utc': _utc_z(result['start_datetime']),
        'end_datetime_utc': _utc_z(result['end_datetime']),
        'hold_active': hold_active,
        'hold_expires_at': _utc_z(hold_expires_at),
        'cancellation_eligible': status in CANCELLABLE_STATUSES,
        'reschedule_eligible': status in RESCHEDULABLE_STATUSES,
        'cancellation_reason': result.get('cancellation_reason') or None,
        'rescheduled_from_id': None,
        'created_at': _utc_z(result.get('create_date')),
        'updated_at': _utc_z(result.get('write_date')),
    }


def _resolve_business_service(business_id, service_id, request_id):
    """Fetch and validate business and service records for booking creation.

    Returns ``(business, service)`` recordset pair.  Raises ``APIError``
    when either is missing, inactive, booking-disabled, or mismatched.
    """
    Business = request.env['appointment.business'].sudo()
    Service = request.env['appointment.service'].sudo()

    business = Business.browse(int(business_id))
    if not business.exists() or not business.active or not business.booking_enabled:
        raise APIError('BUSINESS_NOT_AVAILABLE', 'The business is not available.',
                       http_status=404)

    service = Service.browse(int(service_id))
    if (not service.exists() or not service.active
            or not service.booking_enabled
            or service.business_id.id != business.id):
        raise APIError('SERVICE_NOT_AVAILABLE', 'The service is not available.',
                       http_status=404)

    return business, service


def _validate_staff_id(staff_id):
    """Validate an optional JSON staff id (positive integer or null)."""
    if staff_id is None:
        return None
    if (isinstance(staff_id, bool) or not isinstance(staff_id, int)
            or staff_id <= 0):
        raise APIError(
            'VALIDATION_ERROR',
            'Invalid staff_id.',
            http_status=422,
            details={'fields': {'staff_id': 'Must be a positive integer.'}},
        )
    return staff_id


def _resolve_staff(staff_id, business, service, request_id):
    """Fetch and validate an optional staff member for booking creation."""
    staff_id = _validate_staff_id(staff_id)
    if staff_id is None:
        return None
    Staff = request.env['appointment.staff'].sudo()
    staff = Staff.browse(staff_id)
    if (not staff.exists() or not staff.active
            or not staff.booking_enabled
            or staff.business_id.id != business.id
            or staff not in service.staff_ids):
        raise APIError('SERVICE_NOT_AVAILABLE',
                       'The selected staff member is not available.',
                       http_status=404)
    return staff


class BookingController(http.Controller):
    """Authenticated booking lifecycle endpoints."""

    # ------------------------------------------------------------------
    # D1 — POST /api/v1/bookings (create booking)
    # ------------------------------------------------------------------

    @http.route('/api/v1/bookings', type='http', auth='public',
                methods=['POST'], csrf=False, save_session=False)
    def create_booking(self, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, {})
            body = parse_json_body()
            _reject_unknown_body_fields(body, BOOKING_CREATE_FIELDS)

            # Resolve authenticated customer from bearer token
            session = require_access_token(request_id)
            customer = session.customer_id

            # Validate and coerce business / service
            business_id = body.get('business_id')
            service_id = body.get('service_id')
            if not isinstance(business_id, int) or not business_id:
                raise APIError('VALIDATION_ERROR',
                               'A valid business_id is required.',
                               http_status=422)
            if not isinstance(service_id, int) or not service_id:
                raise APIError('VALIDATION_ERROR',
                               'A valid service_id is required.',
                               http_status=422)
            business, service = _resolve_business_service(
                business_id, service_id, request_id)

            # Validate date/time
            appointment_date = body.get('appointment_date')
            start_time = body.get('start_time')
            if not isinstance(appointment_date, str) or not appointment_date.strip():
                raise APIError('VALIDATION_ERROR',
                               'appointment_date is required.',
                               http_status=422)
            if not isinstance(start_time, str) or not start_time.strip():
                raise APIError('VALIDATION_ERROR',
                               'start_time is required.',
                               http_status=422)
            try:
                fields.Date.to_date(appointment_date.strip())
                datetime.strptime(start_time.strip(), '%H:%M')
            except (ValueError, TypeError):
                raise APIError('VALIDATION_ERROR',
                               'appointment_date and start_time must be a '
                               'valid date (YYYY-MM-DD) and time (HH:MM).',
                               http_status=422)

            # Optional staff
            staff_id = body.get('staff_id')
            staff = _resolve_staff(staff_id, business, service, request_id)

            # Optional customer notes
            customer_notes = body.get('customer_notes', '')
            if customer_notes is None:
                customer_notes = ''
            if not isinstance(customer_notes, str):
                raise APIError('VALIDATION_ERROR',
                               'customer_notes must be a string.',
                               http_status=422)

            # Answers: canonical [{question_id, value}] list form only
            # (generic typed `value` per question type; dict form rejected).
            # The field is optional: an absent key normalizes to an empty
            # list, while an explicit null or any other non-list value is
            # rejected by the isinstance check below (422).
            if 'answers' not in body:
                answers_input = []
            else:
                answers_input = body['answers']
            if isinstance(answers_input, list):
                answers = {}
                seen_question_ids = set()
                for item in answers_input:
                    if (not isinstance(item, dict)
                            or 'question_id' not in item
                            or 'value' not in item):
                        raise APIError(
                            'VALIDATION_ERROR',
                            'Each answer must have question_id and value.',
                            http_status=422)
                    # Duplicate question_id entries are rejected before the
                    # answers are keyed into a dict (which would otherwise
                    # silently collapse them); the client must submit at most
                    # one answer per question.
                    key = str(item['question_id'])
                    if key in seen_question_ids:
                        raise APIError(
                            'VALIDATION_ERROR',
                            'Each question may be answered only once.',
                            http_status=422,
                            details={'fields': {'answers': 'Duplicate '
                                      'question_id %s.' % item['question_id']}})
                    seen_question_ids.add(key)
                    answers[key] = item['value']
            else:
                raise APIError('VALIDATION_ERROR',
                               'answers must be an array of '
                               '{question_id, value} objects.',
                               http_status=422,
                               details={'fields': {'answers': 'Must be an '
                                          'array of {question_id, value}.'}})

            # Idempotency-Key header is required on POST /bookings
            # (API_SPEC §1.10); validate before reaching the service.
            idempotency_key = request.httprequest.headers.get(
                'Idempotency-Key', '').strip() or None
            if not idempotency_key or len(idempotency_key) > 255 \
                    or '\x00' in idempotency_key:
                raise APIError(
                    'VALIDATION_ERROR',
                    'Idempotency-Key header is required.',
                    http_status=422)

            BookingService = request.env['appointment.booking.service'].sudo()
            try:
                result = BookingService._create_booking(
                    customer, business, service,
                    appointment_date.strip(), start_time.strip(),
                    staff=staff, booking_source=BOOKING_SOURCE_API,
                    customer_notes=customer_notes,
                    idempotency_context={'key': idempotency_key},
                    answers=answers,
                    payment_option=body.get('payment_option'),
                )
            except BookingServiceError as exc:
                if exc.code in ('IDEMPOTENCY_CONFLICT',
                                'IDEMPOTENCY_IN_PROGRESS',
                                'SLOT_UNAVAILABLE',
                                'BOOKING_CONFLICT'):
                    status = 409
                elif exc.code in ('BOOKING_NOT_FOUND',
                                  'BUSINESS_NOT_AVAILABLE',
                                  'SERVICE_NOT_AVAILABLE'):
                    status = 404
                elif exc.code == 'BOOKING_ACCESS_DENIED':
                    status = 403
                elif exc.code in ('VALIDATION_ERROR', 'PAYMENT_REQUIRED',
                                  'PAYMENT_OPTION_NOT_AVAILABLE'):
                    status = 422
                else:
                    status = 400
                return error_response(exc.code, exc.message, request_id,
                                      status=status)

            status_code = 200 if result.get('replayed') else 201
            return success_response(_booking_dto_from_result(result),
                                    request_id, status=status_code)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)

    # ------------------------------------------------------------------
    # D2 — GET /api/v1/bookings (list customer bookings)
    # ------------------------------------------------------------------

    @http.route('/api/v1/bookings', type='http', auth='public',
                methods=['GET'], csrf=False, save_session=False)
    def list_bookings(self, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, BOOKING_LIST_PARAMS)
            session = require_access_token(request_id)
            customer = session.customer_id

            limit, offset = paginate_params(
                kwargs.get('limit'), kwargs.get('offset'))
            status_group = kwargs.get('status_group')
            status = kwargs.get('status')

            Booking = request.env['appointment.booking'].sudo()
            domain = [('customer_id', '=', customer.id)]

            if status:
                domain = domain + [('booking_status', '=', status)]
            if status_group:
                now_str = fields.Datetime.to_string(fields.Datetime.now())
                if status_group == 'upcoming':
                    domain = domain + [
                        ('booking_status', 'in', STATUS_GROUP_UPCOMING),
                        ('start_datetime', '>=', now_str),
                    ]
                elif status_group == 'past':
                    domain = domain + [('start_datetime', '<', now_str)]
                else:
                    raise APIError(
                        'VALIDATION_ERROR',
                        'Unsupported status_group: %s' % status_group,
                        http_status=422)

            bookings = Booking.search(domain,
                                      order='start_datetime desc, id desc',
                                      limit=limit, offset=offset)
            total = Booking.search_count(domain)

            return success_response(
                [_booking_dto_from_record(b) for b in bookings],
                request_id, status=200,
                pagination={'limit': limit, 'offset': offset, 'total': total})
        except APIError as exc:
            return map_service_error(exc, request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)

    # ------------------------------------------------------------------
    # D3 — GET /api/v1/bookings/{id} (booking detail)
    # ------------------------------------------------------------------

    @http.route('/api/v1/bookings/<int:booking_id>', type='http',
                auth='public', methods=['GET'], csrf=False,
                save_session=False)
    def booking_detail(self, booking_id, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, {})
            session = require_access_token(request_id)
            customer = session.customer_id

            BookingService = request.env['appointment.booking.service'].sudo()
            booking = BookingService._get_owned_booking(customer, booking_id)

            return success_response(
                _booking_dto_from_record(booking, include_answers=True,
                                         include_reschedule_lineage=True),
                request_id, status=200)
        except BookingServiceError as exc:
            if exc.code == 'BOOKING_NOT_FOUND':
                return error_response(exc.code, exc.message, request_id,
                                      status=404)
            if exc.code == 'BOOKING_ACCESS_DENIED':
                return error_response(exc.code, exc.message, request_id,
                                      status=403)
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)

    # ------------------------------------------------------------------
    # D4 — POST /api/v1/bookings/{id}/cancel (cancel booking)
    # ------------------------------------------------------------------

    @http.route('/api/v1/bookings/<int:booking_id>/cancel', type='http',
                auth='public', methods=['POST'], csrf=False,
                save_session=False)
    def cancel_booking(self, booking_id, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, {})
            body = parse_json_body()
            _reject_unknown_body_fields(body, BOOKING_CANCEL_FIELDS)

            session = require_access_token(request_id)
            customer = session.customer_id

            reason = body.get('reason', '')
            if not isinstance(reason, str) or not reason.strip():
                raise APIError('VALIDATION_ERROR',
                               'A cancellation reason is required.',
                               http_status=422)

            BookingService = request.env['appointment.booking.service'].sudo()
            try:
                result = BookingService._cancel_booking(
                    customer, booking_id, reason.strip(),
                    actor_kind='customer')
            except BookingServiceError as exc:
                code = exc.code
                if exc.code in ('CANCELLATION_NOT_ALLOWED',
                                'INVALID_BOOKING_STATUS',
                                'CANCELLATION_REASON_REQUIRED'):
                    code = 'VALIDATION_ERROR'
                    status = 422
                elif exc.code in ('BOOKING_NOT_FOUND',
                                  'BUSINESS_NOT_AVAILABLE',
                                  'SERVICE_NOT_AVAILABLE'):
                    status = 404
                elif exc.code == 'BOOKING_ACCESS_DENIED':
                    status = 403
                elif exc.code in ('CANCELLATION_DEADLINE_PASSED',
                                  'VALIDATION_ERROR'):
                    status = 422
                else:
                    status = 400
                return error_response(code, exc.message, request_id,
                                      status=status)

            return success_response(_booking_dto_from_result(result),
                                    request_id, status=200)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)

    # ------------------------------------------------------------------
    # D5 — POST /api/v1/bookings/{id}/reschedule (reschedule booking)
    # ------------------------------------------------------------------

    @http.route('/api/v1/bookings/<int:booking_id>/reschedule', type='http',
                auth='public', methods=['POST'], csrf=False,
                save_session=False)
    def reschedule_booking(self, booking_id, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, {})
            body = parse_json_body()
            _reject_unknown_body_fields(body, BOOKING_RESCHEDULE_FIELDS)

            session = require_access_token(request_id)
            customer = session.customer_id

            appointment_date = body.get('appointment_date')
            start_time = body.get('start_time')
            if not isinstance(appointment_date, str) or not appointment_date.strip():
                raise APIError('VALIDATION_ERROR',
                               'appointment_date is required.',
                               http_status=422)
            if not isinstance(start_time, str) or not start_time.strip():
                raise APIError('VALIDATION_ERROR',
                               'start_time is required.',
                               http_status=422)
            try:
                fields.Date.to_date(appointment_date.strip())
                datetime.strptime(start_time.strip(), '%H:%M')
            except (ValueError, TypeError):
                raise APIError('VALIDATION_ERROR',
                               'appointment_date and start_time must be a '
                               'valid date (YYYY-MM-DD) and time (HH:MM).',
                               http_status=422)

            staff_id = _validate_staff_id(body.get('staff_id'))

            BookingService = request.env['appointment.booking.service'].sudo()
            Booking = request.env['appointment.booking'].sudo()
            Staff = request.env['appointment.staff'].sudo()

            # Resolve ownership first (raises APIError 404 if not found/owned)
            booking = BookingService._get_owned_booking(customer, booking_id)

            staff_rec = None
            if staff_id is not None:
                business = booking.business_id
                service = booking.service_id
                staff_rec = Staff.browse(staff_id)
                if (not staff_rec.exists() or not staff_rec.active
                        or not staff_rec.booking_enabled
                        or staff_rec.business_id.id != business.id
                        or staff_rec not in service.staff_ids):
                    raise APIError('SERVICE_NOT_AVAILABLE',
                                   'The selected staff member is not available.',
                                   http_status=404)

            try:
                result = BookingService._reschedule_booking(
                    customer, booking_id,
                    appointment_date.strip(), start_time.strip(),
                    staff=staff_rec, actor_kind='customer')
            except BookingServiceError as exc:
                code = exc.code
                if exc.code in ('SLOT_UNAVAILABLE', 'BOOKING_CONFLICT'):
                    status = 409
                elif exc.code in ('BOOKING_NOT_FOUND',
                                  'BUSINESS_NOT_AVAILABLE',
                                  'SERVICE_NOT_AVAILABLE'):
                    status = 404
                elif exc.code == 'BOOKING_ACCESS_DENIED':
                    status = 403
                elif exc.code in ('RESCHEDULE_NOT_ALLOWED',
                                  'VALIDATION_ERROR',
                                  'INVALID_BOOKING_STATUS'):
                    if exc.code == 'INVALID_BOOKING_STATUS':
                        code = 'VALIDATION_ERROR'
                    status = 422
                else:
                    status = 400
                return error_response(code, exc.message, request_id,
                                      status=status)

            return success_response(_booking_dto_from_result(result),
                                    request_id, status=200)
        except BookingServiceError as exc:
            if exc.code == 'BOOKING_NOT_FOUND':
                return error_response(exc.code, exc.message, request_id,
                                      status=404)
            if exc.code == 'BOOKING_ACCESS_DENIED':
                return error_response(exc.code, exc.message, request_id,
                                      status=403)
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)
