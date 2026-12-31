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

from ..services.appointment_geo import (
    DEFAULT_RADIUS_KM, nearby_in_radius, parse_coordinate, parse_radius)
from .api_base import (APIError, error_response, generate_request_id,
                       paginate_params, reject_unsupported_params,
                       success_response)
from .api_base import log_unexpected_exception


def _format_hour(value):
    """Format a resource attendance hour float as HH:MM."""
    try:
        hours = float(value)
    except (TypeError, ValueError):
        return None
    total_minutes = int(round(hours * 60))
    if total_minutes < 0:
        return None
    if total_minutes > 24 * 60:
        return None
    return '%02d:%02d' % divmod(total_minutes, 60)


def _business_hours(business):
    """Derive the customer-facing opening/closing display hours (HH:MM).

    The overall daily envelope across the business's ``working_schedule_id``
    attendance lines: earliest ``hour_from`` is opening, latest ``hour_to``
    is closing. Breaks (gaps between same-day attendance lines) do not
    alter the envelope; day-varying schedules are represented by this
    overall envelope, not a per-day timetable (the per-day timetable is
    served by ``GET /businesses/{id}/availability``).

    Fail closed to an explicit ``None`` pair when the schedule is unset,
    flexible/undefined (no attendance lines), or time-variable (variable
    calendars do not describe a recurring weekly envelope) — matching the
    availability engine's ``_resolve_calendar`` semantics. These values are
    exposed in the Business Detail DTO only (owner correction); the Business
    List DTO key set is unchanged.
    """
    calendar = business.working_schedule_id
    if not calendar:
        return None, None
    if calendar.calendar_type != 'fixed':
        return None, None
    lines = calendar.attendance_ids
    if not lines:
        return None, None
    openings = [att.hour_from for att in lines
                if att.hour_from is not None and att.hour_from >= 0]
    closings = [att.hour_to for att in lines
                if att.hour_to is not None and att.hour_to > 0]
    if not openings or not closings:
        return None, None
    opening = _format_hour(min(openings))
    closing = _format_hour(max(closings))
    if opening is None or closing is None:
        return None, None
    return opening, closing


def _business_list_item(business, distance_km=None):
    """Return the documented public DTO for a business in list responses.

    Only documented fields are exposed.  Logo/cover URLs are null in v1
    (WP1 decision).  Internal fields (company_id, manager assignments,
    partner reference, policies, buffers, etc.) are deliberately omitted.
    ``distance_km`` is included only when a GPS nearby query computed it
    (rounded to 2 decimals); otherwise the key is omitted.
    """
    item = {
        'id': business.id,
        'name': business.name,
        'logo_url': ('/api/v1/images/business-logo/%s' % business.id) if business.logo else None,
        'cover_image_url': ('/api/v1/images/business-cover/%s' % business.id) if business.cover_image else None,
        'category': None,
        'city': business.city or None,
        'timezone': business.timezone or 'UTC',
        'currency': business.currency_id.name or None,
    }
    # T5.2: opening_hours/closing_hours are exposed in the Business Detail
    # DTO only (owner correction) — the list DTO key set stays unchanged.
    if distance_km is not None:
        item['distance_km'] = round(distance_km, 2)
    return item


def _business_detail(business):
    """Return the documented public DTO for a business detail response.

    Exposes the PRD §4.2 customer-facing field set.  Internal notes,
    credentials, record-rule/company internals, and other customers'
    data are never returned.
    """
    opening_hours, closing_hours = _business_hours(business)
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
        'opening_hours': opening_hours,
        'closing_hours': closing_hours,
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
                {'search', 'category', 'city', 'latitude', 'longitude',
                 'radius_km', 'limit', 'offset', 'sort', 'order'},
            )
            limit, offset = paginate_params(
                kwargs.get('limit'), kwargs.get('offset'))
            # API_SPECIFICATION §4.1.1: with latitude+longitude and no explicit
            # sort, the default is distance asc. Without coordinates the default
            # stays name (§4.1). Resolved after the coordinate block below.
            sort = kwargs.get('sort') or None
            order = kwargs.get('order') or 'asc'
            if sort is not None and sort not in ('name', 'id', 'distance'):
                raise APIError('VALIDATION_ERROR',
                               'Unsupported sort field: %s' % sort,
                               http_status=422)
            if order not in ('asc', 'desc'):
                raise APIError('VALIDATION_ERROR',
                               'Unsupported sort order: %s' % order,
                               http_status=422)

            # --- Nearby GPS query (Stage Category-UI-B, Batch 4) --------
            # latitude + longitude together enable distance filtering and
            # nearest-first ordering. radius_km is only valid with them.
            try:
                lat = parse_coordinate(kwargs.get('latitude'), 'latitude')
                lng = parse_coordinate(kwargs.get('longitude'), 'longitude')
                radius_km = parse_radius(kwargs.get('radius_km'))
            except ValueError:
                # T6.3: fixed client-safe message; never echo str(exc).
                raise APIError('VALIDATION_ERROR',
                               'Invalid location parameter.',
                               http_status=422)
            if (lat is None) != (lng is None):
                raise APIError(
                    'VALIDATION_ERROR',
                    'latitude and longitude must be provided together.',
                    http_status=422)
            has_coords = lat is not None and lng is not None
            if kwargs.get('radius_km') not in (None, '') and not has_coords:
                raise APIError(
                    'VALIDATION_ERROR',
                    'radius_km requires latitude and longitude.',
                    http_status=422)
            if sort is None:
                sort = 'distance' if has_coords else 'name'
            if not has_coords and sort == 'distance':
                # API_SPECIFICATION §4.1.1: distance sort needs coordinates.
                raise APIError('VALIDATION_ERROR',
                 'sort=distance requires latitude and longitude.',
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
            if kwargs.get('city'):
                city = kwargs['city'].strip()
                if city:
                    # Manual-location filter: exact (case-insensitive)
                    # city match against the eligible business's city.
                    domain.append(('city', '=ilike', city))

            if has_coords:
                # GPS nearby: only eligible businesses with a verified,
                # valid coordinate point are candidates. Distance is
                # computed in Python (see services/appointment_geo.py).
                candidates = Business.search(domain).filtered(
                    lambda b: b._has_verified_coordinates())
                cand_dicts = [{
                    'id': b.id,
                    'latitude': b.latitude,
                    'longitude': b.longitude,
                    'business': b,
                } for b in candidates]
                ranked = nearby_in_radius((lat, lng), cand_dicts, radius_km)
                if sort == 'name':
                    ranked.sort(key=lambda pair: (
                        (pair[1]['business'].name or '').lower(),
                        round(pair[0], 9), pair[1]['id']))
                    if order == 'desc':
                        ranked.reverse()
                elif sort == 'id':
                    ranked.sort(key=lambda pair: pair[1]['id'])
                    if order == 'desc':
                        ranked.reverse()
                elif order == 'desc':
                    # distance desc (ties stay by id ascending)
                    ranked.sort(key=lambda pair: (-round(pair[0], 9), pair[1]['id']))
                total = len(ranked)
                page = ranked[offset:offset + limit]
                items = [_business_list_item(pair[1]['business'], pair[0])
                         for pair in page]
                return success_response(
                    items, request_id, status=200,
                    pagination={'limit': limit, 'offset': offset,
                                'total': total})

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

    # ------------------------------------------------------------------
    # Group A3 — GET /api/v1/locations (supported manual city list)
    # ------------------------------------------------------------------

    @http.route('/api/v1/locations', type='http', auth='public',
                methods=['GET'], csrf=False, save_session=False)
    def locations_list(self, **kwargs):
        """Distinct cities derived from eligible businesses.

        Eligible = active + booking-enabled business with a non-blank
        ``city``. Cities are deduplicated case-insensitively (trim +
        lowercase) and returned with a count of eligible businesses in each.
        Optional ``search`` does a case-insensitive substring match on the
        normalized city. Sorted by name ascending. Paginated (§1.7).
        """
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs,
                                      {'search', 'limit', 'offset'})
            limit, offset = paginate_params(
                kwargs.get('limit'), kwargs.get('offset'))
            Business = request.env['appointment.business'].sudo()
            businesses = Business.search([
                ('active', '=', True),
                ('booking_enabled', '=', True),
            ])
            grouped = {}
            for b in businesses:
                raw = (b.city or '').strip()
                if not raw:
                    continue
                key = raw.lower()
                entry = grouped.setdefault(key, {'name': raw, 'business_count': 0})
                if raw < entry['name']:
                    entry['name'] = raw
                entry['business_count'] += 1
            search = (kwargs.get('search') or '').strip().lower()
            items = []
            for key, entry in grouped.items():
                if search and search not in key:
                    continue
                items.append({
                    'key': key,
                    'name': entry['name'],
                    'business_count': entry['business_count'],
                })
            items.sort(key=lambda i: (i['key'], i['name']))
            total = len(items)
            page = items[offset:offset + limit]
            return success_response(
                page, request_id, status=200,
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
