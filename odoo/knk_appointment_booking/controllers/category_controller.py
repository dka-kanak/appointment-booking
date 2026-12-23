# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Public read controllers for service categories (WP2-E-2 Group B).

Endpoints:

* GET /api/v1/businesses/{business_id}/categories  (Group B1 — categories)

Controllers are thin: they query ``appointment.service.category`` (read
only, through ``sudo`` since public users hold no ACL on it), filter to
documented public fields, and wrap results in the approved
``{data, meta}`` / ``{error: {code, message, details, request_id}}``
envelopes.

Business-wise isolation: categories are always scoped to the requested
business; categories belonging to unrelated businesses are never
returned.
"""

from odoo import http
from odoo.http import request

from .api_base import (APIError, error_response, generate_request_id,
                       success_response)
from .api_base import log_unexpected_exception


def _category_item(category):
    """Return the documented public DTO for a service category.

    Only ``id``, ``name``, ``display_sequence`` are exposed.  ``image_url``
    is null in v1 (WP1 decision).
    """
    return {
        'id': category.id,
        'name': category.name,
        'display_sequence': category.sequence or 10,
        'image_url': ('/web/image/appointment.service.category/%s/image' % category.id) if category.image else None,
    }


class CategoryController(http.Controller):
    """Public service-category read endpoints."""

    # ------------------------------------------------------------------
    # Group B1 — GET /api/v1/businesses/{business_id}/categories
    # ------------------------------------------------------------------

    @http.route('/api/v1/businesses/<int:business_id>/categories',
                type='http', auth='public', methods=['GET'], csrf=False,
                save_session=False)
    def business_categories(self, business_id, **kwargs):
        request_id = generate_request_id()
        try:
            from .api_base import reject_unsupported_params
            reject_unsupported_params(kwargs, {})
            Business = request.env['appointment.business'].sudo()
            business = Business.browse(business_id)
            if not business.exists() or not business.active:
                raise APIError('NOT_FOUND', 'Business not found.',
                               http_status=404)

            Category = request.env['appointment.service.category'].sudo()
            categories = Category.search(
                [('business_id', '=', business.id), ('active', '=', True)],
                order='sequence, name, id',
            )
            items = [_category_item(c) for c in categories]
            return success_response(
                items, request_id, status=200,
                pagination={'limit': len(items), 'offset': 0,
                            'total': len(items)})
        except APIError as exc:
            return error_response(exc.code, exc.message, request_id,
                                  status=exc.http_status,
                                  details=exc.details)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return error_response('INTERNAL_ERROR',
                                  'An unexpected error occurred.',
                                  request_id, status=500)
