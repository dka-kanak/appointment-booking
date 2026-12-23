"""Provider webhook endpoint (frozen API_SPEC §7.5).

Raw-body signature verification happens before any payload trust. Invalid
signature / unknown route -> 400 with no raw-body retention. Valid events
are durably persisted (accept/quarantine/conflict) before HTTP 200; storage
failure -> 503. Exact provider header/algorithm details are E7-B-verified;
this implementation uses Razorpay's documented X-Razorpay-Signature
HMAC-SHA256 over the exact raw bytes via the pure adapter helper, and fails
closed for every unverifiable case. No customer authentication involved.
"""

import json
import logging

from odoo import http
from odoo.http import request

from ..models.payment_intent import PaymentDomainError
from ..services.provider_adapter import verify_webhook_signature
from ..services.routing import digest_route_token

_logger = logging.getLogger(__name__)
MAX_BODY = 64 * 1024
SIGNATURE_HEADER = "X-Razorpay-Signature"


def _response(status):
    return request.make_json_response({"status": status}, status=status)


class AppointmentWebhookController(http.Controller):
    @http.route("/payments/webhook/appointment_razorpay/<route_token>",
                type="http", auth="public", methods=["POST"], csrf=False)
    def webhook(self, route_token, **kwargs):
        raw_body = request.httprequest.get_data(cache=True) or b""
        if len(raw_body) > MAX_BODY:
            _logger.warning("webhook rejected: oversize body")
            return _response(400)
        Route = request.env["appointment.razorpay.webhook.route"].sudo()
        route = Route.search([
            ("token_digest", "=", digest_route_token(route_token)),
            ("enabled", "=", True),
        ], limit=1)
        if not route:
            _logger.warning("webhook rejected: unknown route")
            return _response(400)
        signature = request.httprequest.headers.get(SIGNATURE_HEADER, "")
        Credential = request.env["appointment.razorpay.credential"].sudo()
        candidates = Credential.search([
            ("business_id", "=", route.business_id.id),
            ("provider_id", "=", route.provider_id.id),
            ("environment", "=", route.environment),
            ("state", "in", ["active", "overlap"]),
        ], order="id desc")
        matched_credential = None
        for credential in candidates:
            _kid, _ksecret, webhook_secret = credential._decrypt_secrets()
            if verify_webhook_signature(raw_body, signature, webhook_secret):
                matched_credential = credential
                break
        if not matched_credential:
            _logger.warning("webhook rejected: invalid signature")
            return _response(400)
        try:
            payload = json.loads(raw_body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("payload is not an object")
        except (ValueError, UnicodeDecodeError):
            payload = {}
        try:
            _event, _decision = request.env[
                "appointment.razorpay.webhook.event"].accept_verified(
                route=route, credential=matched_credential,
                raw_body=raw_body, payload=payload)
        except PaymentDomainError as exc:
            if exc.code == "BAD_REQUEST":
                return _response(400)
            return _response(503)
        except Exception:
            _logger.warning("webhook durable acceptance failed")
            return _response(503)
        return _response(200)
