# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Notification controllers for the /api/v1/ REST API.

Endpoints:

* GET /api/v1/notifications            (N1 — list customer notifications)
* GET /api/v1/notifications/{id}       (N2 — notification detail)
* POST /api/v1/notifications/{id}/read (N3 — mark one notification read)
* POST /api/v1/notifications/read-all  (N4 — mark all notifications read)

Controllers are thin: they resolve the authenticated customer from the
bearer access token, validate input, delegate to the notification service,
and wrap results in the approved ``{data, meta}`` / ``{error: {code,
message, details, request_id}}`` envelopes.

No customer ID is ever accepted from the client.  A customer must never
read, update, delete or mark another customer's notification.
"""

from odoo import http
from odoo.http import request

from ..services.appointment_notification_service import (
    AppointmentNotificationService)
from .api_base import (APIError, error_response, generate_request_id,
                       map_service_error, paginate_params,
                       parse_json_body, reject_unsupported_params,
                       require_access_token, success_response)
from .api_base import log_unexpected_exception

# Notification list: default limit 20, maximum 100, offset-based.
NOTIFICATION_LIST_PARAMS = {'unread_only', 'limit', 'offset'}

# Notification types exposed in the DTO (PRD §8.1 / API_SPEC §6).
NOTIFICATION_TYPE_DISPLAY = {
    'booking_created': 'Booking Created',
    'booking_confirmed': 'Booking Confirmed',
    'booking_rejected': 'Booking Rejected',
    'reminder': 'Reminder',
    'rescheduled': 'Rescheduled',
    'cancelled': 'Cancelled',
    'payment_successful': 'Payment Successful',
    'payment_failed': 'Payment Failed',
    'completed': 'Completed',
    'refund_failed': 'Refund Failed',
}


def _notification_dto(notification):
    """Return the documented public DTO for a notification.

    Never returns internal ORM fields or provider metadata.
    """
    return {
        'id': notification.id,
        'notification_type': notification.notification_type,
        'type_display': NOTIFICATION_TYPE_DISPLAY.get(
            notification.notification_type, notification.notification_type),
        'title': notification.title,
        'body': notification.body,
        'is_read': notification.is_read,
        'scheduled_datetime': _utc_z(notification.scheduled_datetime),
        'created_at': _utc_z(notification.created_at),
        'booking_id': notification.booking_id.id
        if notification.booking_id else None,
    }


def _utc_z(dt):
    """Format a datetime as an ISO-8601 string with Z suffix."""
    if not dt:
        return None
    if isinstance(dt, str):
        return dt
    return dt.strftime('%Y-%m-%dT%H:%M:%SZ')


class NotificationController(http.Controller):
    """Notification list/detail/read endpoints."""

    # ------------------------------------------------------------------
    # N1 — GET /api/v1/notifications (list customer notifications)
    # ------------------------------------------------------------------

    @http.route('/api/v1/notifications', type='http', auth='public',
                methods=['GET'], csrf=False, save_session=False)
    def list_notifications(self, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, NOTIFICATION_LIST_PARAMS)
            session = require_access_token(request_id)
            customer = session.customer_id

            unread_only = kwargs.get('unread_only') in ('1', 'true', 'yes',
                                                        'on', 'true')
            limit, offset = paginate_params(
                kwargs.get('limit'), kwargs.get('offset'))

            NotificationService = request.env[
                'appointment.notification.service'].sudo()
            notifications, total = NotificationService.list_notifications(
                customer, unread_only=unread_only, limit=limit,
                offset=offset, token=session._INTERNAL_TOKEN)

            return success_response({
                'items': [_notification_dto(n) for n in notifications],
                'total': total,
                'limit': limit,
                'offset': offset,
            }, request_id, status=200)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)

    # ------------------------------------------------------------------
    # N2 — GET /api/v1/notifications/{id} (notification detail)
    # ------------------------------------------------------------------

    @http.route('/api/v1/notifications/<int:notification_id>', type='http',
                auth='public', methods=['GET'], csrf=False,
                save_session=False)
    def notification_detail(self, notification_id, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, {})
            session = require_access_token(request_id)
            customer = session.customer_id

            NotificationService = request.env[
                'appointment.notification.service'].sudo()
            notification = NotificationService.get_notification(
                customer, notification_id, token=session._INTERNAL_TOKEN)
            if not notification:
                raise APIError('NOTIFICATION_NOT_FOUND',
                               'Notification not found.',
                               http_status=404)

            return success_response(_notification_dto(notification),
                                    request_id, status=200)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)

    # ------------------------------------------------------------------
    # N3 — POST /api/v1/notifications/{id}/read (mark one read)
    # ------------------------------------------------------------------

    @http.route('/api/v1/notifications/<int:notification_id>/read',
                type='http', auth='public', methods=['POST'], csrf=False,
                save_session=False)
    def mark_read(self, notification_id, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, {})
            session = require_access_token(request_id)
            customer = session.customer_id

            NotificationService = request.env[
                'appointment.notification.service'].sudo()
            notification = NotificationService.mark_read(
                customer, notification_id,
                token=session._INTERNAL_TOKEN)
            if not notification:
                raise APIError('NOTIFICATION_NOT_FOUND',
                               'Notification not found.',
                               http_status=404)

            return success_response(_notification_dto(notification),
                                    request_id, status=200)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)

    # ------------------------------------------------------------------
    # N4 — POST /api/v1/notifications/read-all (mark all read)
    # ------------------------------------------------------------------

    @http.route('/api/v1/notifications/read-all', type='http',
                auth='public', methods=['POST'], csrf=False,
                save_session=False)
    def mark_all_read(self, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, {})
            session = require_access_token(request_id)
            customer = session.customer_id

            NotificationService = request.env[
                'appointment.notification.service'].sudo()
            updated_count = NotificationService.mark_all_read(
                customer, token=session._INTERNAL_TOKEN)

            return success_response({
                'updated_count': updated_count,
            }, request_id, status=200)
        except APIError as exc:
            return map_service_error(exc, request_id)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return map_service_error(
                APIError('INTERNAL_ERROR', 'An unexpected error occurred.',
                         http_status=500), request_id)
