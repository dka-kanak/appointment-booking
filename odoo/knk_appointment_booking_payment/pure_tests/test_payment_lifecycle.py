"""Pure tests for the provider adapter and payment lifecycle policies.

No Odoo bootstrap, no database, no network: the HTTP adapter is exercised
only in its fail-closed no-transport mode and with an injected fake
transport. HTTPS to Razorpay is never attempted in tests.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services"))

from payment_lifecycle import (  # noqa: E402
    classify_verification,
    decide_initiate,
    initiate_http_status,
    new_intent_payment_available,
    replay_token_for_state,
    request_fingerprint,
    success_disposition,
    reconciliation_eligible,
    webhook_ack_decision,
    webhook_claim_eligible,
    webhook_dedup_key,
    webhook_retry_delay_seconds,
)
from provider_adapter import (  # noqa: E402
    HttpRazorpayAdapter,
    MockRazorpayAdapter,
    ProviderPayment,
    ProviderRejected,
    ProviderTimeout,
    ProviderUnavailable,
    checkout_signature,
    verify_checkout_signature,
    verify_webhook_signature,
)

SECRET = "mock-secret-value"


class TestSignatures(unittest.TestCase):
    def test_checkout_signature_roundtrip_and_tamper(self):
        sig = checkout_signature("order_1", "pay_1", SECRET)
        self.assertTrue(verify_checkout_signature("order_1", "pay_1", sig, SECRET))
        self.assertFalse(verify_checkout_signature("order_1", "pay_2", sig, SECRET))
        self.assertFalse(verify_checkout_signature("order_1", "pay_1", sig, "wrong"))
        self.assertFalse(verify_checkout_signature("order_1", "pay_1", "", SECRET))
        self.assertFalse(verify_checkout_signature("", "pay_1", sig, SECRET))

    def test_webhook_signature_raw_body(self):
        body = b'{"event":"payment.captured"}'
        sig = verify_webhook_signature(body, "", SECRET)
        self.assertFalse(sig)
        import hashlib
        import hmac as _hmac

        good = _hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
        self.assertTrue(verify_webhook_signature(body, good, SECRET))
        self.assertFalse(verify_webhook_signature(body + b" ", good, SECRET))
        self.assertFalse(verify_webhook_signature(body, good, "other-secret"))


class TestMockAdapter(unittest.TestCase):
    def test_credentials_and_order_lifecycle(self):
        adapter = MockRazorpayAdapter()
        self.assertTrue(adapter.verify_credentials("mock_key_id", "mock_key_secret"))
        with self.assertRaises(ProviderRejected):
            adapter.verify_credentials("mock_key_id", "wrong")
        order = adapter.create_order(
            amount_minor=49900, currency="INR", receipt="PAY1",
            key_id="mock_key_id", key_secret="mock_key_secret")
        self.assertEqual(order.amount_minor, 49900)
        again = adapter.create_order(
            amount_minor=49900, currency="INR", receipt="PAY1",
            key_id="mock_key_id", key_secret="mock_key_secret")
        self.assertEqual(order.order_id, again.order_id)  # receipt-idempotent

    def test_timeout_and_fetch(self):
        adapter = MockRazorpayAdapter(timeout_on_create=True)
        with self.assertRaises(ProviderTimeout):
            adapter.create_order(amount_minor=1, currency="INR", receipt="PAY2",
                                 key_id="mock_key_id", key_secret="mock_key_secret")
        adapter2 = MockRazorpayAdapter(payments={
            "pay_9": ProviderPayment("pay_9", "order_mock_PAY3", 100, "INR", "captured")})
        got = adapter2.fetch_payment("pay_9", key_id="mock_key_id",
                                     key_secret="mock_key_secret")
        self.assertEqual(got.status, "captured")
        with self.assertRaises(ProviderRejected):
            adapter2.fetch_payment("pay_missing", key_id="mock_key_id",
                                   key_secret="mock_key_secret")


class TestHttpAdapterFailClosed(unittest.TestCase):
    def test_no_transport_never_touches_network(self):
        adapter = HttpRazorpayAdapter(transport=None)
        with self.assertRaises(ProviderUnavailable):
            adapter.verify_credentials("kid", "secret")
        with self.assertRaises(ProviderUnavailable):
            adapter.create_order(amount_minor=1, currency="INR", receipt="R",
                                 key_id="kid", key_secret="secret")

    def test_injected_fake_transport(self):
        seen = {}

        def transport(method, url, headers, body, timeout):
            seen["url"] = url
            return 200, {"id": "order_fake_1", "amount": 500, "currency": "INR",
                         "status": "created"}

        adapter = HttpRazorpayAdapter(transport=transport)
        order = adapter.create_order(amount_minor=500, currency="INR", receipt="PAY9",
                                     key_id="kid", key_secret="secret")
        self.assertEqual(order.order_id, "order_fake_1")
        self.assertTrue(seen["url"].endswith("/orders"))


class TestProviderErrorRedaction(unittest.TestCase):
    """Provider failures must never carry secrets/canaries in messages or chains."""

    CANARY = "CANARY-SECRET-DO-NOT-LEAK-12345"
    SECRET = "topsecret-value"

    def _assert_sanitized(self, exc):
        text = f"{exc!s} {exc!r}"
        self.assertNotIn(self.CANARY, text)
        self.assertNotIn(self.SECRET, text)
        self.assertNotIn("Authorization", text)
        self.assertIsNone(exc.__cause__)
        # When raised while handling a transport exception, the original
        # (possibly secret-bearing) exception must be context-suppressed.
        if exc.__context__ is not None:
            self.assertTrue(exc.__suppress_context__)

    def _adapter(self, transport):
        return HttpRazorpayAdapter(transport=transport)

    def test_transport_exception_with_secret_is_sanitized(self):
        def transport(method, url, headers, body, timeout):
            raise RuntimeError(f"boom {self.CANARY} {self.SECRET} {headers}")

        with self.assertRaises(ProviderUnavailable) as caught:
            self._adapter(transport).create_order(
                amount_minor=1, currency="INR", receipt="R",
                key_id="kid", key_secret=self.SECRET)
        self._assert_sanitized(caught.exception)

    def test_transport_timeout_with_secret_is_sanitized(self):
        def transport(method, url, headers, body, timeout):
            raise TimeoutError(f"slow {self.CANARY}")

        with self.assertRaises(ProviderTimeout) as caught:
            self._adapter(transport).verify_credentials("kid", self.SECRET)
        self._assert_sanitized(caught.exception)

    def test_error_status_bodies_are_not_surfaced(self):
        for status, expected in ((401, ProviderRejected), (403, ProviderRejected),
                                 (400, ProviderRejected), (503, ProviderTimeout)):
            def transport(method, url, headers, body, timeout, _s=status):
                return _s, {"error": self.CANARY, "detail": self.SECRET}

            with self.subTest(status=status):
                with self.assertRaises(expected) as caught:
                    self._adapter(transport).verify_credentials("kid", self.SECRET)
                self._assert_sanitized(caught.exception)

    def test_mock_rejection_message_is_sanitized(self):
        adapter = MockRazorpayAdapter()
        with self.assertRaises(ProviderRejected) as caught:
            adapter.verify_credentials("kid", self.SECRET)
        self._assert_sanitized(caught.exception)

    def test_urllib_transport_failure_is_not_chained(self):
        import urllib.error
        from unittest.mock import patch
        import provider_adapter

        def boom(req, timeout=None):
            raise urllib.error.URLError(f"dial failed {self.CANARY}")

        with patch.object(provider_adapter.urllib.request, "urlopen", boom):
            with self.assertRaises(TimeoutError) as caught:
                provider_adapter.urllib_transport(
                    "GET", "https://example.invalid/v1/orders",
                    {"Authorization": "Basic abc"}, None, 1)
        self._assert_sanitized(caught.exception)


class TestNewIntentPaymentGate(unittest.TestCase):
    def test_enabled_business_may_create_new_intent(self):
        self.assertTrue(new_intent_payment_available(True))

    def test_disabled_or_non_boolean_never_creates_new_intent(self):
        for value in (False, None, 0, 1, "true", ""):
            with self.subTest(value=value):
                self.assertFalse(new_intent_payment_available(value))


class TestWebhookWorkerPolicy(unittest.TestCase):
    """M4 Batch 1 pure policies: bounded backoff and claim eligibility."""

    def test_retry_delay_doubles_and_is_capped(self):
        self.assertEqual(webhook_retry_delay_seconds(1), 60)
        self.assertEqual(webhook_retry_delay_seconds(2), 120)
        self.assertEqual(webhook_retry_delay_seconds(3), 240)
        self.assertEqual(webhook_retry_delay_seconds(50), 3600)

    def test_claim_eligible_states(self):
        from datetime import datetime, timedelta
        now = datetime(2026, 12, 23, 12, 0, 0)
        past = now - timedelta(seconds=1)
        future = now + timedelta(seconds=60)
        self.assertTrue(webhook_claim_eligible("accepted", None, None, now))
        self.assertTrue(webhook_claim_eligible("accepted", None, past, now))
        self.assertFalse(webhook_claim_eligible("accepted", None, future, now))
        self.assertTrue(webhook_claim_eligible("processing", past, None, now))
        self.assertFalse(webhook_claim_eligible("processing", future, None, now))
        self.assertFalse(webhook_claim_eligible("processing", None, None, now))
        for terminal in ("processed", "quarantined", "conflict"):
            self.assertFalse(webhook_claim_eligible(terminal, past, past, now))


class TestReconciliationEligibility(unittest.TestCase):
    """M5 pure disposition-eligibility matrix (service re-checks under lock)."""

    def test_record_payment_received_requires_paid_not_cancelled(self):
        self.assertTrue(reconciliation_eligible(
            "record_payment_received", payment_status="paid",
            booking_status="pending_payment", has_intent=True))
        self.assertFalse(reconciliation_eligible(
            "record_payment_received", payment_status="paid",
            booking_status="cancelled", has_intent=True))
        self.assertFalse(reconciliation_eligible(
            "record_payment_received", payment_status="pending",
            booking_status="pending_payment", has_intent=True))

    def test_keep_cancelled_requires_cancelled_and_paid(self):
        self.assertTrue(reconciliation_eligible(
            "keep_booking_cancelled_payment_received", payment_status="paid",
            booking_status="cancelled", has_intent=True))
        self.assertFalse(reconciliation_eligible(
            "keep_booking_cancelled_payment_received", payment_status="paid",
            booking_status="pending_payment", has_intent=True))

    def test_quarantine_requires_event_or_binding_conflict(self):
        self.assertTrue(reconciliation_eligible(
            "quarantine_unbound_payment", has_event=True, event_state="quarantined"))
        self.assertTrue(reconciliation_eligible(
            "quarantine_unbound_payment", has_intent=True, failure_code="binding_conflict"))
        self.assertFalse(reconciliation_eligible(
            "quarantine_unbound_payment", has_event=True, event_state="accepted"))
        self.assertFalse(reconciliation_eligible(
            "quarantine_unbound_payment", has_intent=True, failure_code="provider_rejected"))

    def test_open_dispositions_accept_any_case_unknown_rejected(self):
        for disposition in ("retain_unresolved", "escalate_admin", "mark_unresolvable"):
            self.assertTrue(reconciliation_eligible(disposition, has_intent=True))
            self.assertTrue(reconciliation_eligible(disposition, has_event=True))
            self.assertFalse(reconciliation_eligible(disposition))
        self.assertFalse(reconciliation_eligible(
            "invented_disposition", has_intent=True))


class TestLifecycleDecisions(unittest.TestCase):
    def test_decide_initiate_matrix(self):
        self.assertEqual(decide_initiate(existing_state=None, same_key=False,
                                         same_fingerprint=False), "create")
        self.assertEqual(decide_initiate(existing_state="provider_order_bound",
                                         same_key=True, same_fingerprint=True), "replay")
        self.assertEqual(decide_initiate(existing_state="provider_order_bound",
                                         same_key=True, same_fingerprint=False),
                         "idempotency_conflict")
        self.assertEqual(decide_initiate(existing_state="provider_order_bound",
                                         same_key=False, same_fingerprint=True),
                         "payment_in_progress")
        self.assertEqual(decide_initiate(existing_state="outcome_unknown",
                                         same_key=False, same_fingerprint=True),
                         "reconciliation_required")
        self.assertEqual(decide_initiate(existing_state="outcome_unknown",
                                         same_key=True, same_fingerprint=True), "replay")

    def test_classify_verification_matrix(self):
        base = dict(signature_ok=True, fetched_status="captured", amount_match=True,
                    currency_match=True, order_match=True, payment_bound_elsewhere=False,
                    already_bound_payment_id=False, presented_payment_id="pay_1")
        self.assertEqual(classify_verification(**base), "success")
        self.assertEqual(classify_verification(
            **{**base, "fetched_status": "failed"}), "failed")
        self.assertEqual(classify_verification(
            **{**base, "amount_match": False}), "binding_conflict")
        self.assertEqual(classify_verification(
            **{**base, "currency_match": False}), "binding_conflict")
        self.assertEqual(classify_verification(
            **{**base, "order_match": False}), "binding_conflict")
        self.assertEqual(classify_verification(
            **{**base, "payment_bound_elsewhere": True}), "binding_conflict")
        self.assertEqual(classify_verification(
            **{**base, "already_bound_payment_id": "pay_other"}), "binding_conflict")
        self.assertEqual(classify_verification(
            **{**base, "signature_ok": False}), "not_verifiable")
        self.assertEqual(classify_verification(
            **{**base, "signature_ok": False, "payment_bound_elsewhere": True}),
            "not_verifiable")
        self.assertEqual(classify_verification(
            **{**base, "fetched_status": None}), "not_verifiable")
        self.assertEqual(classify_verification(
            **{**base, "fetched_status": "authorized"}), "success")
        self.assertEqual(classify_verification(
            **{**base, "fetched_status": "pending"}), "not_verifiable")

    def test_success_disposition(self):
        self.assertEqual(success_disposition(booking_status="pending_payment",
                                             hold_active=True), "confirm")
        self.assertEqual(success_disposition(booking_status="pending_payment",
                                             hold_active=False), "reconcile_late")
        self.assertEqual(success_disposition(booking_status="cancelled",
                                             hold_active=True), "reconcile_cancelled")
        self.assertEqual(success_disposition(booking_status="confirmed",
                                             hold_active=True), "reconcile_late")

    def test_webhook_dedup_and_ack(self):
        body = b'{"a":1}'
        k1 = webhook_dedup_key(business_id=1, environment="test",
                               event_id="evt_1", raw_body=body)
        k2 = webhook_dedup_key(business_id=1, environment="test",
                               event_id="evt_1", raw_body=b'{"a":2}')
        k3 = webhook_dedup_key(business_id=2, environment="test",
                               event_id="evt_1", raw_body=body)
        self.assertEqual(k1, k2)  # same provider event identity -> same key
        self.assertNotEqual(k1, k3)  # business isolation
        self.assertEqual(webhook_ack_decision(signature_ok=False, route_known=True,
                                              already_seen=False, storage_ok=True,
                                              matched=True, conflict=False), "reject_400")
        self.assertEqual(webhook_ack_decision(signature_ok=True, route_known=True,
                                              already_seen=True, storage_ok=False,
                                              matched=True, conflict=False), "ack_duplicate")
        self.assertEqual(webhook_ack_decision(signature_ok=True, route_known=True,
                                              already_seen=False, storage_ok=False,
                                              matched=True, conflict=False), "reject_503")
        self.assertEqual(webhook_ack_decision(signature_ok=True, route_known=True,
                                              already_seen=False, storage_ok=True,
                                              matched=False, conflict=False), "ack_quarantine")
        self.assertEqual(webhook_ack_decision(signature_ok=True, route_known=True,
                                              already_seen=False, storage_ok=True,
                                              matched=True, conflict=True), "ack_conflict")

    def test_initiate_http_status_mapping(self):
        # §7.1: 201 only on newly bound order; 202 for every non-terminal
        # replay state; 200 for bound replay and terminal known-failed.
        self.assertEqual(initiate_http_status(token="created",
                                              state="provider_order_bound"), 201)
        for state in ("intent_persisted", "dispatch_not_started",
                      "provider_request_in_progress", "outcome_unknown"):
            self.assertEqual(initiate_http_status(token="replay", state=state), 202)
            self.assertEqual(initiate_http_status(token="outcome_unknown",
                                                  state=state), 202)
        self.assertEqual(initiate_http_status(token="replay",
                                              state="provider_order_bound"), 200)
        self.assertEqual(initiate_http_status(token="known_failed",
                                              state="known_failed_no_order"), 200)
        self.assertEqual(initiate_http_status(token="replay",
                                              state="known_failed_no_order"), 200)
        # Pure decision layer: terminal known-failed same-key is a replay,
        # never a fresh create (creation requires a new key, handled by the
        # customer-scoped lookup in the ORM service).
        self.assertEqual(decide_initiate(existing_state="known_failed_no_order",
                                         same_key=True, same_fingerprint=True), "replay")
        self.assertEqual(decide_initiate(existing_state="known_failed_no_order",
                                         same_key=True, same_fingerprint=False),
                         "idempotency_conflict")

    def test_replay_token_for_state(self):
        self.assertEqual(replay_token_for_state("known_failed_no_order"), "known_failed")
        self.assertEqual(replay_token_for_state("outcome_unknown"), "outcome_unknown")
        self.assertEqual(replay_token_for_state("provider_order_bound"), "replay")
        self.assertEqual(replay_token_for_state("intent_persisted"), "replay")

    def test_recovery_replay_dto_matches_frozen_shape(self):
        source = (Path(__file__).resolve().parents[1] / "models"
                  / "payment_intent.py").read_text()
        self.assertIn('"booking_number": values["booking_number"] or False', source)
        self.assertIn('"intent_state": values["state"]', source)
        self.assertIn('"hold_active": bool(hold and hold > now)', source)
        self.assertIn('"provider_order_id": values["provider_order_id"] or None', source)
        self.assertNotIn("provider_payment_id", source[source.index("def _payment_intent_dto"):source.index("def _amount_minor")])

    def test_customer_key_unique_index_and_race_recovery_wired(self):
        source = (Path(__file__).resolve().parents[1] / "models"
                  / "payment_intent.py").read_text()
        self.assertIn("(customer_id, initiate_key) WHERE initiate_key IS NOT NULL", source)
        self.assertIn("UniqueViolation", source)
        self.assertIn("with self.env.cr.savepoint():", source)
        self.assertIn("SET TRANSACTION ISOLATION LEVEL READ COMMITTED", source)
        self.assertIn('self.env.registry.cursor()', source)
        self.assertIn('WHERE i.customer_id = %s AND i.initiate_key = %s', source)
        self.assertIn('winner["fingerprint"] != fingerprint', source)
        self.assertIn('winner["booking_id"] != booking.id', source)
        self.assertIn("self._c1r1_after_lookup(customer.id, idempotency_key, booking.id)", source)
        self.assertIn("self._c1r1_recovery_observed(", source)
        self.assertNotIn("except Exception:\n            return None", source)

    def test_fingerprint_stable_and_sensitive(self):
        a = request_fingerprint({"booking_id": 25})
        self.assertEqual(a, request_fingerprint({"booking_id": 25}))
        self.assertNotEqual(a, request_fingerprint({"booking_id": 26}))


if __name__ == "__main__":
    unittest.main()
