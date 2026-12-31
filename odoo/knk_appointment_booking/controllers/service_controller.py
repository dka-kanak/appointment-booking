# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Public read controllers for services (WP2-E-2 Group C).

Endpoints:

* GET /api/v1/services                                (Group C1 — service listing)
* GET /api/v1/businesses/{id}/services                (Group C2 — services for a business)
* GET /api/v1/services/{id}                           (Group C3 — service detail)
* GET /api/v1/services/{id}/staff                     (Group C6 — eligible staff)
* GET /api/v1/services/{id}/questions                 (Release 1 — service booking questions)

Controllers are thin: they query the ``appointment.service`` and
``appointment.staff`` models (read only, through ``sudo`` since public
users hold no ACL on them), filter to documented public fields, and wrap
results in the approved ``{data, meta}`` / ``{error: {code, message,
details, request_id}}`` envelopes.

Business-wise isolation: services are always scoped to the requested
business; services belonging to unrelated businesses are never returned.
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from odoo import http
from odoo.http import request

from .api_base import (APIError, error_response, generate_request_id,
                       paginate_params, reject_unsupported_params,
                       success_response)
from .api_base import log_unexpected_exception

_MONEY_QUANTUM = Decimal('0.01')


def _money_str(value):
    """Format a monetary value as a decimal string with two fraction digits."""
    if value is None:
        value = 0
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        amount = Decimal('0')
    return format(amount.quantize(_MONEY_QUANTUM, rounding=ROUND_HALF_UP), 'f')


def _service_item(service, include_business_name=False):
    """Return the documented public DTO for a service in list responses.

    Fields per PRD §4.3 / API_SPEC §4.4.  ``price`` is a decimal string with
    two fraction digits and currency is an ISO code.  ``image_url`` is null
    in v1.  ``business_name`` is additive (cross-business discovery) and
    only included when requested.
    """
    item = {
        'id': service.id,
        'business_id': service.business_id.id,
        'name': service.name,
        'code': service.code or None,
        'category_id': service.category_id.id if service.category_id else None,
        'description': service.description or None,
        'image_url': ('/api/v1/images/service/%s' % service.id) if service.image else None,
        'duration_minutes': service.duration or 0,
        'price': _money_str(service.price),
        'currency': service.currency_id.name or None,
        'online_booking_enabled': bool(service.booking_enabled),
    }
    if include_business_name:
        item['business_name'] = service.business_id.name or None
    return item


def _service_detail(service):
    """Return the documented public DTO for a service detail response.

    PRD §4.3 fields plus §4.5 additions: buffer_before_minutes,
    buffer_after_minutes, slot_interval_minutes,
    booking_instructions, cancellation_policy, location.
    """
    item = _service_item(service)
    item.update({
        'buffer_before_minutes': service.buffer_before or 0,
        'buffer_after_minutes': service.buffer_after or 0,
        'slot_interval_minutes': service.slot_interval or 0,
        'booking_instructions': service.business_id.booking_instructions or None,
        'cancellation_policy': service.business_id.cancellation_policy or None,
        'location': service.location or None,
        'payment_options': service.business_id._get_effective_payment_options(
            service=service),
    })
    return item


def _staff_item_for_service(staff):
    """Return the documented public DTO for staff eligible for a service.

    PRD §4.6 / API_SPEC §4.6: { id, name, profile_image_url,
    specialization, experience_years, booking_enabled }.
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


def _question_item(question):
    """Return the documented public DTO for a service booking question.

    Exposes only safe customer-facing fields required to render the booking
    form and submit ``answers`` to ``POST /api/v1/bookings``.
    """
    selection_options = (
        question._get_selection_options()
        if question.question_type == 'dropdown'
        else []
    )
    return {
        'id': question.id,
        'name': question.name,
        'question_type': question.question_type,
        'is_required': bool(question.is_required),
        'selection_options': selection_options,
        'sequence': question.sequence,
    }


class ServiceController(http.Controller):
    """Public service read endpoints."""

    # ------------------------------------------------------------------
    # Group C1 — GET /api/v1/services (listing)
    # ------------------------------------------------------------------

    @http.route('/api/v1/services', type='http', auth='public',
                methods=['GET'], csrf=False, save_session=False)
    def services_list(self, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(
                kwargs,
                {'business_id', 'category_id', 'category', 'search',
                 'staff_id', 'limit', 'offset', 'sort', 'order'},
            )

            # Normalize and validate filter parameters
            category_raw = kwargs.get('category')
            category_name = category_raw.strip() if category_raw else None
            category_id_raw = kwargs.get('category_id')
            business_id_raw = kwargs.get('business_id')

            # Conflicting filters: category name + category ID together
            if category_name and category_id_raw:
                raise APIError('VALIDATION_ERROR',
                               'category and category_id cannot be used together.',
                               http_status=422)

            # category_id requires business_id (business-scoped context)
            if category_id_raw and not business_id_raw:
                raise APIError('VALIDATION_ERROR',
                               'business_id is required when category_id is specified.',
                               http_status=422)

            # Cross-business discovery requires a valid category name
            if not business_id_raw and not category_name:
                raise APIError('VALIDATION_ERROR',
                               'business_id is required.',
                               http_status=422)

            limit, offset = paginate_params(
                kwargs.get('limit'), kwargs.get('offset'))
            sort = kwargs.get('sort') or 'name'
            order = kwargs.get('order') or 'asc'
            if sort not in ('name', 'id', 'code', 'duration', 'price'):
                raise APIError('VALIDATION_ERROR',
                               'Unsupported sort field: %s' % sort,
                               http_status=422)
            if order not in ('asc', 'desc'):
                raise APIError('VALIDATION_ERROR',
                               'Unsupported sort order: %s' % order,
                               http_status=422)

            Service = request.env['appointment.service'].sudo()
            Category = request.env['appointment.service.category'].sudo()
            Business = request.env['appointment.business'].sudo()

            # Base domain: active, booking-enabled services
            domain = [('active', '=', True), ('booking_enabled', '=', True)]

            # Business scoping
            if business_id_raw:
                domain.append(('business_id', '=', int(business_id_raw)))
            else:
                # Cross-business: restrict to eligible businesses
                active_biz_ids = Business.search([
                    ('active', '=', True),
                    ('booking_enabled', '=', True),
                ]).mapped('id')
                domain.append(('business_id', 'in', list(active_biz_ids)))

            # Category ID filter (business-scoped, exact ID match)
            category_id_val = None
            if category_id_raw:
                category_id_val = int(category_id_raw)
                domain.append(('category_id', '=', category_id_val))

            # Category name filter (exact normalized match)
            category_name_val = None
            if category_name:
                category_name_val = category_name.lower()
                all_active_cats = Category.search([('active', '=', True)])
                matching_cat_ids = [c.id for c in all_active_cats
                                    if c.name.strip().lower() == category_name_val]
                domain.append(('category_id', 'in', matching_cat_ids))

            # Search filter (substring match on service name)
            if kwargs.get('search'):
                domain.append(('name', 'ilike', kwargs['search']))

            # Staff filter (services assignable to a staff member)
            if kwargs.get('staff_id'):
                domain.append(('staff_ids', 'in', [int(kwargs['staff_id'])]))

            order_str = '%s %s' % (sort, order)
            services = Service.search(domain, order=order_str)

            # Python-level ownership and category filtering
            # Ownership: service.business_id == category.business_id
            def _service_eligible(svc):
                if not svc.category_id:
                    return False
                # Ownership rule
                if (svc.business_id.id
                        != svc.category_id.business_id.id):
                    return False
                if category_id_val is not None:
                    return svc.category_id.id == category_id_val
                if category_name_val is not None:
                    return svc.category_id.name.strip().lower() == category_name_val
                return True

            filtered = services.filtered(_service_eligible)
            total = len(filtered)
            page = filtered[offset:offset + limit]

            include_business_name = not business_id_raw

            return success_response(
                [_service_item(s, include_business_name=include_business_name)
                 for s in page],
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
    # Group C2 — GET /api/v1/businesses/{id}/services
    # ------------------------------------------------------------------

    @http.route('/api/v1/businesses/<int:business_id>/services', type='http',
                auth='public', methods=['GET'], csrf=False,
                save_session=False)
    def business_services(self, business_id, **kwargs):
        kwargs['business_id'] = business_id
        return self.services_list(**kwargs)

    # ------------------------------------------------------------------
    # Group C3 — GET /api/v1/services/{id} (detail)
    # ------------------------------------------------------------------

    @http.route('/api/v1/services/<int:service_id>', type='http',
                auth='public', methods=['GET'], csrf=False,
                save_session=False)
    def services_detail(self, service_id, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, {})
            Service = request.env['appointment.service'].sudo()
            service = Service.browse(service_id)
            if not service.exists() or not service.active \
                    or not service.booking_enabled:
                raise APIError('NOT_FOUND', 'Service not found.',
                               http_status=404)
            return success_response(_service_detail(service), request_id,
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

    # ------------------------------------------------------------------
    # Group C6 — GET /api/v1/services/{id}/staff (eligible staff)
    # ------------------------------------------------------------------

    @http.route('/api/v1/services/<int:service_id>/staff', type='http',
                auth='public', methods=['GET'], csrf=False,
                save_session=False)
    def services_staff(self, service_id, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, {})
            Service = request.env['appointment.service'].sudo()
            service = Service.browse(service_id)
            if not service.exists() or not service.active \
                    or not service.booking_enabled:
                raise APIError('NOT_FOUND', 'Service not found.',
                               http_status=404)

            eligible = service.staff_ids.filtered(
                lambda member: member.active
                and member.booking_enabled
                and member.business_id == service.business_id)
            items = [_staff_item_for_service(s) for s in eligible]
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

    # ------------------------------------------------------------------
    # Release 1 — GET /api/v1/services/{id}/questions (booking questions)
    # ------------------------------------------------------------------

    @http.route('/api/v1/services/<int:service_id>/questions', type='http',
                auth='public', methods=['GET'], csrf=False,
                save_session=False)
    def services_questions(self, service_id, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, {})
            Service = request.env['appointment.service'].sudo()
            service = Service.browse(service_id)
            if (not service.exists()
                    or not service.active
                    or not service.booking_enabled
                    or not service.business_id
                    or not service.business_id.exists()
                    or not service.business_id.active
                    or not service.business_id.booking_enabled):
                raise APIError('NOT_FOUND', 'Service not found.',
                               http_status=404)

            questions = service.question_ids.filtered(
                lambda q: q.active
                and q.business_id == service.business_id
                and q.company_id == service.business_id.company_id
            ).sorted(key=lambda q: (q.sequence, q.name or '', q.id))
            items = [_question_item(q) for q in questions]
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
