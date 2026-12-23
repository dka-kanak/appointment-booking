"""Razorpay provider adapter boundary (mocked in tests; no network by default).

The real HTTP adapter requires an explicitly injected transport. Without
one it fails closed (ProviderUnavailable) instead of contacting Razorpay:
real Test Mode traffic is the separately authorized E7-B gate and must
never happen implicitly. Secrets cross this boundary only as call arguments
inside the trusted service layer; they are never logged or repr'd here.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import urllib.error
import urllib.request
from dataclasses import dataclass


class ProviderError(Exception):
    """Base sanitized provider failure (never carries secret material)."""


class ProviderTimeout(ProviderError):
    """Ambiguous: the provider may or may not have processed the request."""


class ProviderUnavailable(ProviderError):
    """No authorized transport is configured (fail closed, e.g. pre-E7-B)."""


class ProviderRejected(ProviderError):
    """The provider authoritatively rejected the request/credentials."""


@dataclass(frozen=True, slots=True)
class ProviderOrder:
    order_id: str
    amount_minor: int
    currency: str
    status: str = "created"


@dataclass(frozen=True, slots=True)
class ProviderPayment:
    payment_id: str
    order_id: str
    amount_minor: int
    currency: str
    status: str  # captured | authorized | failed | pending


def _hmac_hex(key: str, message: str) -> str:
    return hmac.new(key.encode(), message.encode(), hashlib.sha256).hexdigest()


def verify_checkout_signature(order_id, payment_id, signature, key_secret) -> bool:
    """Razorpay checkout signature: HMAC_SHA256(order_id|payment_id, key_secret)."""
    if not order_id or not payment_id or not signature or not key_secret:
        return False
    expected = _hmac_hex(key_secret, f"{order_id}|{payment_id}")
    return hmac.compare_digest(expected, str(signature).lower())


def verify_webhook_signature(raw_body: bytes, signature, webhook_secret) -> bool:
    """Razorpay webhook signature: HMAC_SHA256(raw body, webhook secret)."""
    if not raw_body or not signature or not webhook_secret:
        return False
    expected = hmac.new(webhook_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, str(signature).lower())


def checkout_signature(order_id, payment_id, key_secret) -> str:
    return _hmac_hex(key_secret, f"{order_id}|{payment_id}")


class RazorpayAdapter:
    """Interface. Implementations must never log secrets."""

    def verify_credentials(self, key_id, key_secret) -> bool:
        raise NotImplementedError

    def create_order(self, *, amount_minor, currency, receipt, key_id, key_secret) -> ProviderOrder:
        raise NotImplementedError

    def fetch_payment(self, payment_id, *, key_id, key_secret) -> ProviderPayment:
        raise NotImplementedError


class HttpRazorpayAdapter(RazorpayAdapter):
    """Real Razorpay API over an injectable transport.

    transport(method, url, headers, body_bytes, timeout) -> (status, body)
    must be supplied explicitly (E7-B); the default transport=None fails
    closed with ProviderUnavailable and performs no network access.
    """

    BASE_URL = "https://api.razorpay.com/v1"

    def __init__(self, transport=None, timeout=10):
        self._transport = transport
        self._timeout = timeout

    def _request(self, method, path, key_id, key_secret, payload=None):
        if self._transport is None:
            raise ProviderUnavailable("provider transport is not configured")
        import base64

        token = base64.b64encode(f"{key_id}:{key_secret}".encode()).decode()
        headers = {"Authorization": f"Basic {token}",
                   "Content-Type": "application/json"}
        body = json.dumps(payload).encode() if payload is not None else None
        try:
            status, data = self._transport(method, self.BASE_URL + path,
                                           headers, body, self._timeout)
        except TimeoutError as exc:
            raise ProviderTimeout("provider request timed out") from None
        except Exception:
            raise ProviderUnavailable("provider request failed") from None
        if status in (401, 403):
            raise ProviderRejected("provider rejected credentials")
        if status >= 500:
            raise ProviderTimeout("provider returned a server error")  # ambiguous
        if status >= 400:
            raise ProviderRejected("provider rejected the request")
        return data or {}

    def verify_credentials(self, key_id, key_secret) -> bool:
        # Lightweight authoritative check: fetch account-level orders list is
        # not a documented credential probe; use payment fetch refusal-free
        # path via orders list with count=1 (read-only).
        self._request("GET", "/orders?count=1", key_id, key_secret)
        return True

    def create_order(self, *, amount_minor, currency, receipt, key_id, key_secret):
        data = self._request("POST", "/orders", key_id, key_secret, {
            "amount": int(amount_minor), "currency": currency,
            "receipt": receipt, "payment_capture": 1,  # full automatic capture only
        })
        return ProviderOrder(order_id=str(data.get("id") or ""),
                             amount_minor=int(data.get("amount") or amount_minor),
                             currency=str(data.get("currency") or currency),
                             status=str(data.get("status") or "created"))

    def fetch_payment(self, payment_id, *, key_id, key_secret):
        data = self._request("GET", f"/payments/{payment_id}", key_id, key_secret)
        return ProviderPayment(
            payment_id=str(data.get("id") or payment_id),
            order_id=str(data.get("order_id") or ""),
            amount_minor=int(data.get("amount") or 0),
            currency=str(data.get("currency") or ""),
            status=str(data.get("status") or "pending"))


def urllib_transport(method, url, headers, body, timeout):
    """Default real transport (only used when explicitly injected)."""
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode() or "{}")
        except Exception:
            return exc.code, {}
    except TimeoutError:
        raise
    except Exception:  # URLError etc: ambiguous for order creation; never chain transport errors (may embed request data)
        raise TimeoutError("transport timeout") from None


class MockRazorpayAdapter(RazorpayAdapter):
    """Deterministic in-memory fake for tests. Never performs network I/O.

    Behaviors are configured per test: known payments by id, credential
    acceptance, and fault injection (timeout_order / timeout_fetch).
    """

    def __init__(self, *, valid_key_id="mock_key_id", valid_key_secret="mock_key_secret",
                 payments=None, reject_credentials=False,
                 timeout_on_create=False, timeout_on_fetch=False,
                 fail_on_create=False):
        self.valid_key_id = valid_key_id
        self.valid_key_secret = valid_key_secret
        self.payments = dict(payments or {})  # payment_id -> ProviderPayment
        self.reject_credentials = reject_credentials
        self.timeout_on_create = timeout_on_create
        self.timeout_on_fetch = timeout_on_fetch
        self.fail_on_create = fail_on_create
        self.orders = {}  # receipt -> ProviderOrder
        self.create_order_calls = 0

    def _check(self, key_id, key_secret):
        if self.reject_credentials or (key_id, key_secret) != (self.valid_key_id, self.valid_key_secret):
            raise ProviderRejected("mock provider rejected credentials")

    def verify_credentials(self, key_id, key_secret) -> bool:
        self._check(key_id, key_secret)
        return True

    def create_order(self, *, amount_minor, currency, receipt, key_id, key_secret):
        self._check(key_id, key_secret)
        self.create_order_calls += 1
        if self.timeout_on_create:
            raise ProviderTimeout("mock order-create timeout (ambiguous)")
        if receipt in self.orders:
            return self.orders[receipt]
        if self.fail_on_create:
            raise ProviderRejected("mock order creation rejected")
        order = ProviderOrder(order_id=f"order_mock_{receipt}",
                              amount_minor=int(amount_minor), currency=currency)
        self.orders[receipt] = order
        return order

    def fetch_payment(self, payment_id, *, key_id, key_secret):
        self._check(key_id, key_secret)
        if self.timeout_on_fetch:
            raise ProviderTimeout("mock fetch timeout (ambiguous)")
        payment = self.payments.get(payment_id)
        if payment is None:
            raise ProviderRejected("mock payment not found")
        return payment


def get_default_adapter():
    """Fail-closed default: HTTP adapter with no transport configured."""
    return HttpRazorpayAdapter(transport=None)
