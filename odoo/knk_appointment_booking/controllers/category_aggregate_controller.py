# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Public read controller for aggregate service categories (WP2-E-2 Group B).

Endpoints:

* GET /api/v1/categories  (Group B2 — aggregate categories)

Returns distinct active service categories across eligible businesses,
deduplicated by normalized name (strip + lowercase). Each entry includes
a stable key (normalized name), a deterministic display name, and a
distinct business count. image_url is null in v1 (WP1 decision).

Eligibility: category active, business active + booking-enabled, and at
least one active + booking-enabled service belonging to the same business
and category (service.business_id == category.business_id).
"""

from odoo import http
from odoo.http import request

from .api_base import (APIError, error_response, generate_request_id,
                       paginate_params, success_response)
from .api_base import log_unexpected_exception


def _normalize_name(name):
    """Return the normalized category key: strip + lowercase."""
    return (name or '').strip().lower()


def _category_aggregate_item(category_records):
    """Build a single aggregate category DTO from a group of records sharing
    the same normalized name.

    Display name = lexicographically smallest original name; ties broken
    by smallest category ID.
    business_count = distinct business IDs across the group.
    """
    sorted_records = sorted(category_records, key=lambda c: (c.name or '', c.id))
    display_name = sorted_records[0].name or ''
    business_ids = {c.business_id.id for c in category_records if c.business_id}
    return {
        'key': _normalize_name(display_name),
        'name': display_name,
        'business_count': len(business_ids),
        'image_url': None,
    }


class CategoryAggregateController(http.Controller):
    """Aggregate service-category read endpoint."""

    @http.route('/api/v1/categories', type='http', auth='public',
                methods=['GET'], csrf=False, save_session=False)
    def categories_list(self, **kwargs):
        request_id = generate_request_id()
        try:
            from .api_base import reject_unsupported_params
            reject_unsupported_params(
                kwargs, {'limit', 'offset', 'sort', 'order'})
            limit, offset = paginate_params(
                kwargs.get('limit'), kwargs.get('offset'))
            sort = kwargs.get('sort') or 'key'
            order = kwargs.get('order') or 'asc'
            if sort not in ('key', 'name', 'business_count'):
                raise APIError('VALIDATION_ERROR',
                               'Unsupported sort field: %s' % sort,
                               http_status=422)
            if order not in ('asc', 'desc'):
                raise APIError('VALIDATION_ERROR',
                               'Unsupported sort order: %s' % order,
                               http_status=422)

            Category = request.env['appointment.service.category'].sudo()
            Service = request.env['appointment.service'].sudo()
            Business = request.env['appointment.business'].sudo()

            # Eligible businesses: active and booking-enabled
            eligible_businesses = Business.search([
                ('active', '=', True),
                ('booking_enabled', '=', True),
            ])
            eligible_business_ids = set(eligible_businesses.mapped('id'))

            # Eligible categories: active, under eligible business
            eligible_categories = Category.search([
                ('active', '=', True),
                ('business_id', 'in', list(eligible_business_ids)),
            ])

            # Eligible services: active, booking-enabled, under eligible business
            eligible_services = Service.search([
                ('active', '=', True),
                ('booking_enabled', '=', True),
                ('business_id', 'in', list(eligible_business_ids)),
            ])

            # Ownership: service.business_id == category.business_id
            # Only categories with at least one eligible owned service qualify
            valid_category_ids = set()
            for svc in eligible_services:
                cat = svc.category_id
                if (cat and cat.active
                        and cat.business_id
                        and cat.business_id.id == svc.business_id.id
                        and cat.id not in valid_category_ids):
                    valid_category_ids.add(cat.id)

            # Build aggregate groups by normalized name
            groups = {}
            for cat in Category.browse(list(valid_category_ids)):
                key = _normalize_name(cat.name)
                groups.setdefault(key, []).append(cat)

            items = [_category_aggregate_item(recs) for recs in groups.values()]

            # Deterministic ordering
            reverse = (order == 'desc')
            if sort == 'key':
                items.sort(key=lambda i: (i['key'], i['name']), reverse=reverse)
            elif sort == 'name':
                items.sort(key=lambda i: (i['name'], i['key']), reverse=reverse)
            elif sort == 'business_count':
                items.sort(key=lambda i: (i['business_count'], i['key'], i['name']),
                           reverse=reverse)

            total = len(items)
            page = items[offset:offset + limit]

            return success_response(
                page, request_id, status=200,
                pagination={'limit': limit, 'offset': offset, 'total': total})
        except APIError as exc:
            return error_response(exc.code, exc.message, request_id,
                                  status=exc.http_status,
                                  details=exc.details)
        except Exception as exc:
            log_unexpected_exception(exc, request_id)
            return error_response('INTERNAL_ERROR',
                                  'An unexpected error occurred.',
                                  request_id, status=500)
