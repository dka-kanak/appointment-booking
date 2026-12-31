# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Public read controllers for staff (WP2-E-2 Group D).

Endpoints:

* GET /api/v1/staff                              (Group D1 — staff listing)
* GET /api/v1/staff/{id}                         (Group D2 — staff detail)

Controllers are thin: they query the ``appointment.staff`` model (read
only, through ``sudo`` since public users hold no ACL on it), filter to
documented public fields, and wrap results in the approved
``{data, meta}`` / ``{error: {code, message, details, request_id}}``
envelopes.

Business-wise isolation: staff are always scoped to the requested
business (when ``business_id`` is given); staff belonging to unrelated
businesses are never returned.  Private staff information (contact phone,
email, linked Odoo user/resource, working schedule) is never exposed.
"""

from odoo import http
from odoo.http import request

from .api_base import (APIError, error_response, generate_request_id,
                       paginate_params, reject_unsupported_params,
                       success_response)
from .api_base import log_unexpected_exception


def _staff_item(staff):
    """Return the documented public DTO for a staff member.

    PRD §4.6 / API_SPEC §4.6: { id, name, profile_image_url,
    specialization, experience_years, booking_enabled }.
    Private contact fields (phone, email) and internal links
    (user_id, resource_id, working_schedule_id) are never returned.
    """
    return {
        'id': staff.id,
        'name': staff.name,
        'profile_image_url': ('/api/v1/images/staff/%s' % staff.id) if staff.profile_image else None,
        'description': staff.description or None,
        'specialization': staff.specialization or None,
        'experience_years': staff.experience_years,
        'booking_enabled': bool(staff.booking_enabled),
    }


class StaffController(http.Controller):
    """Public staff read endpoints."""

    # ------------------------------------------------------------------
    # Group D1 — GET /api/v1/staff (listing)
    # ------------------------------------------------------------------

    @http.route('/api/v1/staff', type='http', auth='public',
                methods=['GET'], csrf=False, save_session=False)
    def staff_list(self, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(
                kwargs,
                {'business_id', 'search', 'limit', 'offset', 'sort',
                 'order'},
            )
            limit, offset = paginate_params(
                kwargs.get('limit'), kwargs.get('offset'))
            sort = kwargs.get('sort') or 'name'
            order = kwargs.get('order') or 'asc'
            if sort not in ('name', 'id'):
                raise APIError('VALIDATION_ERROR',
                               'Unsupported sort field: %s' % sort,
                               http_status=422)
            if order not in ('asc', 'desc'):
                raise APIError('VALIDATION_ERROR',
                               'Unsupported sort order: %s' % order,
                               http_status=422)

            Staff = request.env['appointment.staff'].sudo()
            domain = [('active', '=', True), ('booking_enabled', '=', True)]
            if kwargs.get('business_id'):
                domain.append(('business_id', '=', int(kwargs['business_id'])))
            if kwargs.get('search'):
                domain.append(('name', 'ilike', kwargs['search']))

            order_str = '%s %s' % (sort, order)
            staff = Staff.search(domain, order=order_str,
                                 limit=limit, offset=offset)
            total = Staff.search_count(domain)

            return success_response(
                [_staff_item(s) for s in staff],
                request_id, status=200,
                pagination={'limit': limit, 'offset': offset, 'total': total})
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
    # Group D2 — GET /api/v1/staff/{id} (detail)
    # ------------------------------------------------------------------

    @http.route('/api/v1/staff/<int:staff_id>', type='http',
                auth='public', methods=['GET'], csrf=False,
                save_session=False)
    def staff_detail(self, staff_id, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, {})
            Staff = request.env['appointment.staff'].sudo()
            staff = Staff.browse(staff_id)
            if not staff.exists() or not staff.active \
                    or not staff.booking_enabled:
                raise APIError('NOT_FOUND', 'Staff not found.',
                               http_status=404)
            return success_response(_staff_item(staff), request_id,
                                    status=200)
        except APIError as exc:
            return error_response(exc.code, exc.message, request_id,
                                  status=exc.http_status,
                                  details=exc.details)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return error_response('INTERNAL_ERROR',
                                  'An unexpected error occurred.',
                                  request_id, status=500)
