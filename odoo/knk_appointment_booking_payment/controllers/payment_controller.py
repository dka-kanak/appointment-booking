"""Customer payment endpoints (frozen API_SPEC §7.1/§7.2/§7.4).

Thin controllers: strict allow-listed bodies, authenticated customer from
the bearer token, all decisions delegated to the durable intent service.
Secrets never appear in requests accepted here, responses, or logs.
"""

from odoo import http
from odoo.http import request

from odoo.addons.knk_appointment_booking.controllers.api_base import (
    APIError,
    error_response,
    generate_request_id,
    parse_json_body,
    require_access_token,
    success_response,
)

from ..models.payment_intent import PaymentDomainError
from ..services.payment_lifecycle import initiate_http_status

INITIATE_FIELDS = {"booking_id"}
VERIFY_FIELDS = {"payment_reference", "provider_order_id", "provider_payment_id", "signature"}


def _reject_unknown(body, allowed):
    unknown = set(body) - allowed
    if unknown:
        raise APIError("VALIDATION_ERROR", "Request contains unsupported fields.",
                       http_status=422)


def _idempotency_key():
    key = request.httprequest.headers.get("Idempotency-Key")
    if not key or not str(key).strip():
        raise APIError("VALIDATION_ERROR", "Idempotency-Key header is required.",
                       http_status=422)
    return str(key).strip()


def _domain_error(exc, request_id):
    return error_response(exc.code, exc.message, request_id,
                          status=exc.http_status, retry_after=exc.retry_after)


class AppointmentPaymentController(http.Controller):
    @http.route("/api/v1/payments/initiate", type="http", auth="public",
                methods=["POST"], csrf=False)
    def initiate(self, **kwargs):
        request_id = generate_request_id()
        try:
            session = require_access_token(request_id)
            customer = session.customer_id
            body = parse_json_body()
            _reject_unknown(body, INITIATE_FIELDS)
            booking_id = body.get("booking_id")
            if not isinstance(booking_id, int) or isinstance(booking_id, bool) or not booking_id:
                raise APIError("VALIDATION_ERROR", "A valid booking_id is required.",
                               http_status=422)
            intent, token = request.env[
                "appointment.razorpay.payment.intent"].initiate_for_booking(
                booking_id, customer, _idempotency_key())
            status = initiate_http_status(token=token, state=intent.state)
            return success_response(intent.to_payment_dto(), request_id, status=status)
        except PaymentDomainError as exc:
            return _domain_error(exc, request_id)
        except APIError as exc:
            return error_response(exc.code, exc.message, request_id,
                                  status=exc.http_status, retry_after=exc.retry_after)

    @http.route("/api/v1/payments/<payment_reference>", type="http", auth="public",
                methods=["GET"], csrf=False)
    def status(self, payment_reference, **kwargs):
        request_id = generate_request_id()
        try:
            session = require_access_token(request_id)
            customer = session.customer_id
            intent = request.env["appointment.razorpay.payment.intent"].sudo().search(
                [("payment_reference", "=", payment_reference)], limit=1)
            if not intent or intent.booking_id.customer_id != customer:
                return error_response("NOT_FOUND", "Payment not found.", request_id, status=404)
            return success_response(intent.to_payment_dto(), request_id, status=200)
        except APIError as exc:
            return error_response(exc.code, exc.message, request_id,
                                  status=exc.http_status, retry_after=exc.retry_after)

    @http.route("/api/v1/payments/verify", type="http", auth="public",
                methods=["POST"], csrf=False)
    def verify(self, **kwargs):
        request_id = generate_request_id()
        try:
            session = require_access_token(request_id)
            customer = session.customer_id
            body = parse_json_body()
            _reject_unknown(body, VERIFY_FIELDS)
            for field in ("payment_reference", "provider_order_id",
                          "provider_payment_id", "signature"):
                if not isinstance(body.get(field), str) or not body[field]:
                    raise APIError("VALIDATION_ERROR", f"A valid {field} is required.",
                                   http_status=422)
            intent, token = request.env[
                "appointment.razorpay.payment.intent"].verify_for_customer(
                body["payment_reference"], customer,
                body["provider_order_id"], body["provider_payment_id"],
                body["signature"], _idempotency_key())
            status = 202 if token == "outcome_unknown" else 200
            return success_response(intent.to_payment_dto(), request_id, status=status)
        except PaymentDomainError as exc:
            return _domain_error(exc, request_id)
        except APIError as exc:
            return error_response(exc.code, exc.message, request_id,
                                  status=exc.http_status, retry_after=exc.retry_after)
