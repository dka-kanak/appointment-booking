# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Error-contract tests for ``map_service_error`` (Task 6, T6.3).

Verifies the API_SPEC §1.6 mapping applied by the shared controller
error mapper:

* ``ValidationError`` -> ``422 VALIDATION_ERROR`` (fixed message)
* ``AccessError`` -> ``403 FORBIDDEN`` (fixed message)
* unexpected exceptions -> ``500 INTERNAL_ERROR`` (fixed message)
* domain service errors with a code/message contract pass through
  unchanged

Internal exception text (``str(exc)``) must never appear in any client
response body.  The HTTP ``request`` proxy used by ``error_response``
is replaced with a capturing fake so the mapping can be unit-tested
without a live HTTP request context; envelope shape assertions mirror
``error_response``'s real output.
"""

from unittest.mock import patch

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase

from ..controllers import api_base
from ..models.appointment_booking import MarkAsPaidNotAllowed
from ..services.auth_security import AuthSecurityError
from ..services.booking_service import BookingServiceError

SECRET_TEXT = 'INTERNAL-DETAIL-must-never-leak'


class _FakeResponse:
    def __init__(self, body, status, headers):
        self.body = body
        self.status_code = status
        self.headers = headers


class _FakeRequest:
    """Captures make_json_response calls instead of using a real request."""

    def make_json_response(self, body, status=200, headers=None):
        return _FakeResponse(body, status, headers or {})


class TestApiErrorContract(TransactionCase):
    def _map(self, exc):
        with patch.object(api_base, 'request', _FakeRequest()):
            return api_base.map_service_error(exc, 'test-request-id')

    def _assert_envelope(self, resp, status, code):
        self.assertEqual(resp.status_code, status)
        self.assertEqual(resp.body['error']['code'], code)
        self.assertEqual(resp.body['error']['request_id'],
                         'test-request-id')
        self.assertEqual(resp.body['meta']['request_id'],
                         'test-request-id')
        self.assertEqual(resp.headers.get('X-Request-ID'),
                         'test-request-id')
        self.assertNotIn(SECRET_TEXT, str(resp.body))

    def test_validation_error_maps_to_422(self):
        resp = self._map(ValidationError(SECRET_TEXT))
        self._assert_envelope(resp, 422, 'VALIDATION_ERROR')
        self.assertEqual(resp.body['error']['message'],
                         'The request is invalid.')

    def test_access_error_maps_to_403(self):
        resp = self._map(AccessError(SECRET_TEXT))
        self._assert_envelope(resp, 403, 'FORBIDDEN')
        self.assertEqual(
            resp.body['error']['message'],
            'You do not have permission to perform this action.')

    def test_unexpected_exception_maps_to_generic_500(self):
        resp = self._map(RuntimeError(SECRET_TEXT))
        self._assert_envelope(resp, 500, 'INTERNAL_ERROR')
        self.assertEqual(resp.body['error']['message'],
                         'An unexpected error occurred.')

    def test_domain_service_error_contract_preserved(self):
        resp = self._map(BookingServiceError(
            'SLOT_UNAVAILABLE', 'The requested slot is no longer available.'))
        self._assert_envelope(resp, 400, 'SLOT_UNAVAILABLE')
        self.assertEqual(resp.body['error']['message'],
                         'The requested slot is no longer available.')

    def test_api_error_passthrough_preserved(self):
        resp = self._map(api_base.APIError(
            'TOKEN_EXPIRED', 'Access token expired.', http_status=401))
        self._assert_envelope(resp, 401, 'TOKEN_EXPIRED')

    def test_mark_as_paid_not_allowed_maps_to_422_without_leak(self):
        # MarkAsPaidNotAllowed carries a class-level code but is an
        # internal-only error (API_SPEC §1.6): it must surface as the
        # stable 422 VALIDATION_ERROR, never with its code/text exposed.
        resp = self._map(MarkAsPaidNotAllowed(SECRET_TEXT))
        self._assert_envelope(resp, 422, 'VALIDATION_ERROR')
        self.assertNotIn('MARK_AS_PAID_NOT_ALLOWED', str(resp.body))
        self.assertEqual(resp.body['error']['message'],
                         'The request is invalid.')

    def test_auth_not_configured_maps_to_503_without_leak(self):
        resp = self._map(AuthSecurityError(SECRET_TEXT))
        self._assert_envelope(resp, 503, 'AUTH_NOT_CONFIGURED')
        self.assertEqual(resp.body['error']['message'],
                         'Authentication is not configured.')
