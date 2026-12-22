"""Authenticated, CSRF-protected credential submission with generic output."""

import logging
import re

from werkzeug.exceptions import BadRequest

from odoo import http
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request

from ..services.submission_safety import (
    safe_submission_log, safe_submission_message, valid_form_request,
)


_logger = logging.getLogger(__name__)
_ROUTE = "/appointment/payment/config/<int:business_id>/credentials"
_FORM_FIELDS = {"environment", "key_id", "key_secret", "webhook_secret"}
_MAX_BODY = 16 * 1024
_MAX_VALUE = 4096
_SAFE_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate",
    "Pragma": "no-cache",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}



class AppointmentCredentialSubmission(http.Controller):
    def _authorized_business(self, business_id):
        business = request.env["appointment.business"].browse(business_id).exists()
        if not business:
            raise AccessError("unavailable")
        business.ensure_one()
        request.env["payment.provider"]._check_provisioning_actor(business)
        if not business.active:
            raise AccessError("unavailable")
        return business

    def _response(self, body, status=200):
        response = request.make_response(body, headers=list(_SAFE_HEADERS.items()), status=status)
        response.headers["Content-Type"] = "text/html; charset=utf-8"
        return response

    @http.route(_ROUTE, type="http", auth="user", methods=["GET"], csrf=True)
    def credential_form(self, business_id, **_params):
        try:
            business = self._authorized_business(business_id)
        except (AccessError, UserError, ValidationError):
            return self._response(safe_submission_message("failed"), 404)
        response = request.render(
            "knk_appointment_booking_payment.credential_submission_form",
            {"business": business, "environment_options": [("test", "Test"), ("live", "Live")]},
        )
        for key, value in _SAFE_HEADERS.items():
            response.headers[key] = value
        return response

    @http.route(
        _ROUTE, type="http", auth="user", methods=["POST"], csrf=True,
        max_content_length=_MAX_BODY,
    )
    def submit_credentials(self, business_id, **_params):
        code = "invalid"
        try:
            business = self._authorized_business(business_id)
            if not valid_form_request(
                request.httprequest.mimetype,
                request.httprequest.content_length,
                max_body=_MAX_BODY,
            ):
                raise ValidationError("invalid")
            form = request.httprequest.form
            if request.httprequest.args or request.httprequest.files:
                raise ValidationError("invalid")
            keys = set(form.keys())
            if keys != _FORM_FIELDS | {"csrf_token"}:
                raise ValidationError("invalid")
            values = {}
            for name in _FORM_FIELDS | {"csrf_token"}:
                items = form.getlist(name)
                if len(items) != 1:
                    raise ValidationError("invalid")
                values[name] = items[0]
            if values["environment"] not in {"test", "live"}:
                raise ValidationError("invalid")
            for name in ("key_id", "key_secret", "webhook_secret"):
                value = values[name]
                if not isinstance(value, str) or not value or len(value) > _MAX_VALUE:
                    raise ValidationError("invalid")
                if re.search(r"[\x00-\x1f\x7f]", value):
                    raise ValidationError("invalid")
            provider = request.env["payment.provider"]._provision_appointment_provider(
                business, environment=values["environment"]
            )
            request.env["appointment.razorpay.credential"]._create_pending(
                business, provider, values["environment"], values["key_id"],
                values["key_secret"], values["webhook_secret"],
            )
            code = "saved"
        except (AccessError, UserError, ValidationError, BadRequest):
            code = "invalid"
        except Exception:
            # Suppress exception interpolation and traceback capture at this boundary.
            code = "failed"
        _logger.info(safe_submission_log(int(business_id), code))
        response = request.redirect(
            f"/appointment/payment/config/{int(business_id)}/credentials?result={code}",
            code=303,
        )
        for key, value in _SAFE_HEADERS.items():
            response.headers[key] = value
        return response
