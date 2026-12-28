# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Public read controllers for businesses (WP2-E-2 Group A).

Endpoints:

* GET /api/v1/businesses          (Group A1 — business listing)
* GET /api/v1/businesses/{id}     (Group A2 — business detail)

Controllers are thin: they query the ``appointment.business`` model (read
only, through ``sudo`` since public users hold no ACL on it), filter to
documented public fields, and wrap results in the approved
``{data, meta}`` / ``{error: {code, message, details, request_id}}``
envelopes.

Business-wise isolation: every query is scoped to active, booking-enabled
businesses; cross-business data is never returned.
"""

from odoo import http
from odoo.http import request

from .api_base import (APIError, error_response, generate_request_id,
                       paginate_params, reject_unsupported_params,
                       success_response)
from .api_base import log_unexpected_exception


def _business_list_item(business):
    """Return the documented public DTO for a business in list responses.

    Only documented fields are exposed.  Logo/cover URLs are null in v1
    (WP1 decision).  Internal fields (company_id, manager assignments,
    partner reference, policies, buffers, etc.) are deliberately omitted.
    """
    return {
        'id': business.id,
        'name': business.name,
        'logo_url': ('/api/v1/images/business-logo/%s' % business.id) if business.logo else None,
        'cover_image_url': ('/api/v1/images/business-cover/%s' % business.id) if business.cover_image else None,
        'category': None,
        'city': business.city or None,
        'timezone': business.timezone or 'UTC',
        'currency': business.currency_id.name or None,
    }


def _business_detail(business):
    """Return the documented public DTO for a business detail response.

    Exposes the PRD §4.2 customer-facing field set.  Internal notes,
    credentials, record-rule/company internals, and other customers'
    data are never returned.
    """
    return {
        'id': business.id,
        'name': business.name,
        'logo_url': ('/api/v1/images/business-logo/%s' % business.id) if business.logo else None,
        'cover_image_url': ('/api/v1/images/business-cover/%s' % business.id) if business.cover_image else None,
        'category': None,
        'city': business.city or None,
        'timezone': business.timezone or 'UTC',
        'currency': business.currency_id.name or None,
        'description': business.description or None,
        'phone': business.phone or None,
        'whatsapp_number': business.whatsapp_number or None,
        'email': business.email or None,
        'address': business.address or None,
        'state': business.state_id.name or None,
        'country': business.country_id.name or None,
        'google_maps_url': business.google_maps_url or None,
        'opening_hours': None,
        'closing_hours': None,
        'booking_enabled': bool(business.booking_enabled),
        'advance_booking_limit': business.advance_booking_limit or 0,
        'minimum_booking_notice_minutes': business.minimum_booking_notice or 0,
        'default_buffer_minutes': business.default_buffer or 0,
        'confirmation_mode': business.confirmation_mode or 'manual',
        'booking_instructions': business.booking_instructions or None,
        'cancellation_policy': business.cancellation_policy or None,
        'rescheduling_policy': business.reschedule_policy or None,
        'terms_and_conditions': business.terms_and_conditions or None,
        'privacy_policy': business.privacy_policy or None,
        'payment_options': business._get_effective_payment_options(),
    }


class BusinessController(http.Controller):
    """Public business read endpoints."""

    # ------------------------------------------------------------------
    # Group A1 — GET /api/v1/businesses (listing)
    # ------------------------------------------------------------------

    @http.route('/api/v1/businesses', type='http', auth='public',
                methods=['GET'], csrf=False, save_session=False)
    def businesses_list(self, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(
                kwargs,
                {'search', 'category', 'limit', 'offset', 'sort', 'order'},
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

            Business = request.env['appointment.business'].sudo()
            domain = [('active', '=', True), ('booking_enabled', '=', True)]
            if kwargs.get('search'):
                domain.append(('name', 'ilike', kwargs['search']))
            if kwargs.get('category'):
                category_name = kwargs['category'].strip().lower()
                if category_name:
                    # Businesses having at least one eligible service in
                    # the requested normalized category.
                    # Exact normalized matching only (no substring/ilike).
                    # Ownership: service.business_id == category.business_id.
                    Category = request.env['appointment.service.category'].sudo()
                    Service = request.env['appointment.service'].sudo()
                    matching_cats = Category.search(
                        [('active', '=', True)]).filtered(
                        lambda c: c.name.strip().lower() == category_name)
                    if matching_cats:
                        matching_services = Service.search([
                            ('active', '=', True),
                            ('booking_enabled', '=', True),
                            ('category_id', 'in', matching_cats.ids),
                        ]).filtered(
                        lambda s: s.category_id.business_id.id
                                  == s.business_id.id)
                        valid_biz_ids = list(
                            set(matching_services.mapped('business_id.id')))
                        domain.append(('id', 'in', valid_biz_ids))
                    else:
                        domain.append(('id', 'in', []))

            order_str = '%s %s' % (sort, order)
            businesses = Business.search(domain, order=order_str,
                                         limit=limit, offset=offset)
            total = Business.search_count(domain)

            return success_response(
                [_business_list_item(b) for b in businesses],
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
    # Group A2 — GET /api/v1/businesses/{id} (detail)
    # ------------------------------------------------------------------

    @http.route('/api/v1/businesses/<int:business_id>', type='http',
                auth='public', methods=['GET'], csrf=False,
                save_session=False)
    def businesses_detail(self, business_id, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, {})
            Business = request.env['appointment.business'].sudo()
            business = Business.browse(business_id)
            if not business.exists() or not business.active \
                    or not business.booking_enabled:
                raise APIError('NOT_FOUND', 'Business not found.',
                               http_status=404)
            return success_response(_business_detail(business), request_id,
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
