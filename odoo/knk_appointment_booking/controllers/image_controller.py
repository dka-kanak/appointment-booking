# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Customer-authenticated image delivery for Release 1.

Endpoint:

* GET /api/v1/images/{kind}/{record_id}

``kind`` is a fixed server-side allowlist — never a client-supplied model
or field name:

===========  ================================  ==========
kind         model / field                     variant
===========  ================================  ==========
business-logo        appointment.business/logo          256px
business-cover       appointment.business/cover_image   1024px
service              appointment.service/image          800px
category             appointment.service.category/image 256px
staff               appointment.staff/profile_image   256px
===========  ================================  ==========

Staff profile photos are served through the same authenticated
endpoint (kind ``staff``), guarded by the same visibility rules as the
public staff read endpoints: active + booking-enabled, and assigned to a
customer-visible business. Authentication reuses the existing customer
Bearer-token validation (`require_access_token`); no public ACLs are
granted and Odoo's generic ``/web/image`` route is never used for these
fields.
Visibility predicates mirror the public-read controllers exactly
(business: active + booking-enabled; service: active + booking-enabled
under a visible business; category: active under a visible business;
staff: active + booking-enabled under a visible business).
Accessing an invisible/missing record or an empty image field returns a
controlled JSON 404 — never Odoo's generic image placeholder.
Responses carry ``Cache-Control: private, max-age=300`` (never public
or immutable), so bytes are never shared-cacheable and revocation takes
effect on the next request.
"""

from odoo import http
from odoo.http import request

from .api_base import (APIError, error_response, generate_request_id,
                       log_unexpected_exception, reject_unsupported_params,
                       require_access_token)

# kind -> (model, image field, fixed max width). Server-side only:
# clients can request a kind and a record id, nothing else.
_IMAGE_KINDS = {
    'business-logo': ('appointment.business', 'logo', 256),
    'business-cover': ('appointment.business', 'cover_image', 1024),
    'service': ('appointment.service', 'image', 800),
    'category': ('appointment.service.category', 'image', 256),
    'staff': ('appointment.staff', 'profile_image', 256),
}


def _not_found():
    return APIError('NOT_FOUND', 'Image not found.', http_status=404)


def _business_visible(business):
    return bool(business.exists() and business.active
                and business.booking_enabled)


class CustomerImageController(http.Controller):
    """Authenticated customer image endpoints (Release 1)."""

    @http.route('/api/v1/images/<string:kind>/<int:record_id>',
                type='http', auth='public', methods=['GET'], csrf=False,
                save_session=False)
    def customer_image(self, kind, record_id, **kwargs):
        request_id = generate_request_id()
        try:
            reject_unsupported_params(kwargs, {})
            spec = _IMAGE_KINDS.get(kind)
            if spec is None:
                raise _not_found()
            # Existing customer session validation, re-run per request:
            # missing/invalid/expired/revoked tokens are all 401 here.
            require_access_token(request_id)

            model_name, field_name, width = spec
            record = request.env[model_name].sudo().browse(record_id)
            if not record.exists():
                raise _not_found()

            if model_name == 'appointment.business':
                if not _business_visible(record):
                    raise _not_found()
            elif model_name == 'appointment.service':
                if not (record.active and record.booking_enabled
                        and _business_visible(record.business_id)):
                    raise _not_found()
            elif model_name == 'appointment.service.category':
                if not (record.active
                        and _business_visible(record.business_id)):
                    raise _not_found()
            elif model_name == 'appointment.staff':
                if not (record.active and record.booking_enabled
                        and _business_visible(record.business_id)):
                    raise _not_found()

            if not record[field_name]:
                # Controlled 404 — never let the generic stream helper
                # fall through to Odoo's placeholder image.
                raise _not_found()

            stream = request.env['ir.binary']._get_image_stream_from(
                record, field_name, width=width)
            if not stream or not stream.size:
                raise _not_found()
            response = stream.get_response()
            response.headers['Cache-Control'] = 'private, max-age=300'
            return response
        except APIError as exc:
            return error_response(exc.code, exc.message, request_id,
                                  status=exc.http_status,
                                  details=exc.details)
        except Exception as exc:  # pragma: no cover - safety net
            log_unexpected_exception(exc, request_id)
            return error_response('INTERNAL_ERROR',
                                  'An unexpected error occurred.',
                                  request_id, status=500)
