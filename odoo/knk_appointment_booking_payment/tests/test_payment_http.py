"""HttpCase tests for payment endpoints (Phase H5.6 pattern, synthetic only).

NOT executed in the implementing phase (requires separate approval).
With the default (transport-less) adapter, initiation must fail closed as
202 outcome_unknown and verification must never mark paid without a
verified provider outcome. No network is contacted by the default adapter.
"""

from datetime import datetime, timedelta
from uuid import uuid4

from unittest.mock import patch

from odoo import fields
from odoo.tests.common import HttpCase, new_test_user

from ..models.payment_intent import _amount_minor
from ..services.provider_adapter import (
    MockRazorpayAdapter,
    ProviderPayment,
    checkout_signature,
)


class TestPaymentHttp(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.SessionService = cls.env["appointment.session.service"]
        cls.SessionModel = cls.env["appointment.auth.session"]
        cls.TOKEN = cls.SessionModel._INTERNAL_TOKEN
        cls.T0 = datetime.now() - timedelta(hours=1)
        cls.manager = new_test_user(
            cls.env, login="h56http_manager",
            groups="knk_appointment_booking.group_appointment_manager")
        cls.customer = cls.env["res.partner"].create({"name": "H56 Http Customer"})
        cls.calendar = cls.env["resource.calendar"].create({
            "name": "H56 Http Calendar", "company_id": cls.env.company.id,
            "attendance_ids": [(0, 0, {
                "dayofweek": str(i),
                "hour_from": 0, "hour_to": 23,
            }) for i in range(5)],
        })
        cls.business = cls.env["appointment.business"].create({
            "name": "H56 Http Business",
            "manager_user_ids": [(6, 0, [cls.manager.id])],
            "timezone": "UTC",
            "payment_online_enabled": True,
        })
        cls.staff = cls.env["appointment.staff"].create({
            "name": "H56 Http Staff", "business_id": cls.business.id,
            "working_schedule_id": cls.calendar.id,
        })
        cls.service = cls.env["appointment.service"].create({
            "name": "H56 Http Service", "business_id": cls.business.id,
            "duration": 30, "price": 499.0,
        })
        cls.service.staff_ids = [(6, 0, [cls.staff.id])]
        # Active verified credential (synthetic) via the private services.
        env = cls.env(user=cls.manager)
        provider = env["payment.provider"]._provision_appointment_provider(
            env["appointment.business"].browse(cls.business.id), environment="test")
        from ..services.provider_adapter import MockRazorpayAdapter

        credential = env["appointment.razorpay.credential"]._create_pending(
            env["appointment.business"].browse(cls.business.id),
            env["payment.provider"].browse(provider.id),
            "test", "mock_key_id", "mock_key_secret", "mock_webhook_secret")
        credential.verify_with_adapter(MockRazorpayAdapter())
        from datetime import timezone

        credential._activate_verified_candidate(
            expected_active_id=None, now=datetime.now(timezone.utc))
        cls.credential = credential
        cls.provider = provider
        # Webhook route for M4 HTTP route tests: provision once at class
        # level (token is only returned on creation) and enable it.
        route_result = env["appointment.razorpay.webhook.route"]._provision_route(
            env["appointment.business"].browse(cls.business.id),
            env["payment.provider"].browse(provider.id), "test")
        cls.webhook_token = route_result.token
        cls.webhook_route = env["appointment.razorpay.webhook.route"].sudo().browse(
            route_result.route_id)
        cls.webhook_route._set_enabled(True)

    def _access_token(self):
        _session, _key, token = self.SessionService.create_session(
            self.customer, now=self.T0, token=self.TOKEN)
        return token

    def _make_pending_booking(self, customer=None):
        start_dt = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0) \
            + timedelta(days=1)
        booking = self.env["appointment.booking"].create({
            "business_id": self.business.id,
            "service_id": self.service.id,
            "staff_id": self.staff.id,
            "customer_id": (customer or self.customer).id,
            "start_datetime": start_dt,
            "end_datetime": start_dt + timedelta(minutes=30),
            "booking_timezone": "UTC",
            "appointment_date": start_dt.date(),
            "buffer_before_snapshot": 0,
            "buffer_after_snapshot": 0,
        })
        hold = datetime.now() + timedelta(minutes=10)
        self.env.cr.execute(
            "UPDATE appointment_booking SET booking_status='pending_payment', "
            "hold_expires_at=%s, payment_status='pending', payment_option='online' "
            "WHERE id=%s", [fields.Datetime.to_string(hold), booking.id])
        booking.invalidate_recordset()
        return booking

    def test_initiate_requires_auth_and_strict_body(self):
        booking = self._make_pending_booking()
        headers = {"Idempotency-Key": "http-init-1"}
        resp = self.url_open("/api/v1/payments/initiate", json={"booking_id": booking.id},
                             headers=headers, method="POST")
        self.assertEqual(resp.status_code, 401)
        invalid = self.url_open(
            "/api/v1/payments/initiate", json={"booking_id": booking.id},
            headers={"Authorization": "Bearer invalid-token", **headers},
            method="POST")
        self.assertEqual(invalid.status_code, 401)
        token = self._access_token()
        auth = {"Authorization": f"Bearer {token}", **headers}
        resp = self.url_open(
            "/api/v1/payments/initiate",
            json={"booking_id": booking.id, "amount": "1.00"},
            headers=auth, method="POST")
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()["error"]["code"], "VALIDATION_ERROR")

    def test_initiate_default_adapter_fails_closed_unknown(self):
        booking = self._make_pending_booking()
        token = self._access_token()
        resp = self.url_open(
            "/api/v1/payments/initiate", json={"booking_id": booking.id},
            headers={"Authorization": f"Bearer {token}",
                     "Idempotency-Key": f"http-{uuid4().hex}"},
            method="POST")
        # No transport configured (pre-E7-B): durable intent exists but the
        # outcome is ambiguous — never a provider order, never paid.
        self.assertEqual(resp.status_code, 202)
        intent = self.env["appointment.razorpay.payment.intent"].sudo().search([
            ("booking_id", "=", booking.id)])
        self.assertEqual(len(intent), 1)
        self.assertEqual(intent.state, "outcome_unknown")
        booking.invalidate_recordset()
        self.assertNotEqual(booking.payment_status, "paid")

    def test_initiate_replay_unknown_returns_202(self):
        booking = self._make_pending_booking()
        token = self._access_token()
        headers = {"Authorization": f"Bearer {token}",
                   "Idempotency-Key": "http-replay-key"}
        first = self.url_open("/api/v1/payments/initiate",
                              json={"booking_id": booking.id},
                              headers=headers, method="POST")
        self.assertEqual(first.status_code, 202)
        self.assertEqual(first.json()["data"]["intent_state"], "outcome_unknown")
        second = self.url_open("/api/v1/payments/initiate",
                               json={"booking_id": booking.id},
                               headers=headers, method="POST")
        self.assertEqual(second.status_code, 202)  # non-terminal replay, not 200
        self.assertEqual(second.json()["data"]["payment_reference"],
                         first.json()["data"]["payment_reference"])

    def test_status_other_customer_404_no_leak(self):
        booking = self._make_pending_booking()
        token = self._access_token()
        resp = self.url_open(
            "/api/v1/payments/initiate", json={"booking_id": booking.id},
            headers={"Authorization": f"Bearer {token}",
                     "Idempotency-Key": "http-other-customer"},
            method="POST")
        self.assertEqual(resp.status_code, 202)
        reference = resp.json()["data"]["payment_reference"]
        other = self.env["res.partner"].create({"name": "H56 Other Customer"})
        _s, _k, other_token = self.SessionService.create_session(
            other, now=self.T0, token=self.TOKEN)
        resp2 = self.url_open(
            f"/api/v1/payments/{reference}",
            headers={"Authorization": f"Bearer {other_token}"})
        self.assertEqual(resp2.status_code, 404)

    def test_customer_cannot_pay_or_read_other_customers_booking(self):
        customer_b = self.env["res.partner"].create({"name": "H56 Customer B"})
        booking_b = self._make_pending_booking(customer=customer_b)
        _session, _key, token_b = self.SessionService.create_session(
            customer_b, now=self.T0, token=self.TOKEN)
        b_response = self.url_open(
            "/api/v1/payments/initiate", json={"booking_id": booking_b.id},
            headers={"Authorization": f"Bearer {token_b}",
                     "Idempotency-Key": "customer-b-own-booking"},
            method="POST")
        self.assertEqual(b_response.status_code, 202)
        payment_reference = b_response.json()["data"]["payment_reference"]

        token_a = self._access_token()
        a_payment = self.url_open(
            "/api/v1/payments/initiate", json={"booking_id": booking_b.id},
            headers={"Authorization": f"Bearer {token_a}",
                     "Idempotency-Key": "customer-a-other-booking"},
            method="POST")
        self.assertEqual(a_payment.status_code, 404)
        self.assertEqual(a_payment.json()["error"]["code"], "BOOKING_NOT_FOUND")
        missing = self.url_open(
            "/api/v1/payments/initiate", json={"booking_id": 999999999},
            headers={"Authorization": f"Bearer {token_a}",
                     "Idempotency-Key": "customer-a-missing-booking"},
            method="POST")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["error"]["code"], "BOOKING_NOT_FOUND")

        a_read = self.url_open(
            f"/api/v1/payments/{payment_reference}",
            headers={"Authorization": f"Bearer {token_a}"})
        self.assertEqual(a_read.status_code, 404)

    def test_status_unknown_reference_404_no_leak(self):
        token = self._access_token()
        resp = self.url_open(
            "/api/v1/payments/PAY_DOES_NOT_EXIST",
            headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(resp.status_code, 404)

    # ---------------------------------------------------------- verify (M3-C)
    _VERIFY_TARGET = (
        "odoo.addons.knk_appointment_booking_payment.models.payment_intent"
        ".get_default_adapter")

    def _make_bound_intent(self, payment_id="pay_http_1", status="captured"):
        """Create a provider_order_bound intent via the service + mock."""
        booking = self._make_pending_booking()
        adapter = MockRazorpayAdapter(payments={payment_id: ProviderPayment(
            payment_id, "order_placeholder",
            _amount_minor(booking.total_amount, booking.currency_id),
            booking.currency_id.name, status)})
        intent, token = self.env["appointment.razorpay.payment.intent"].initiate_for_booking(
            booking, self.customer, f"verify-setup-{payment_id}", adapter=adapter)
        self.assertEqual(token, "created")
        # Point the mock payment at the real bound order.
        adapter.payments[payment_id] = ProviderPayment(
            payment_id, intent.provider_order_id,
            _amount_minor(intent.amount, intent.currency_id),
            intent.currency_id.name, status)
        signature = checkout_signature(
            intent.provider_order_id, payment_id, "mock_key_secret")
        body = {
            "payment_reference": intent.payment_reference,
            "provider_order_id": intent.provider_order_id,
            "provider_payment_id": payment_id,
            "signature": signature,
        }
        return booking, intent, adapter, body

    def _verify_headers(self, key="http-verify-key"):
        return {"Authorization": f"Bearer {self._access_token()}",
                "Idempotency-Key": key}

    def test_verify_requires_auth_and_strict_body(self):
        _booking, _intent, _adapter, body = self._make_bound_intent()
        headers = {"Idempotency-Key": "http-verify-auth"}
        resp = self.url_open("/api/v1/payments/verify", json=body,
                             headers=headers, method="POST")
        self.assertEqual(resp.status_code, 401)
        invalid = self.url_open(
            "/api/v1/payments/verify", json=body,
            headers={"Authorization": "Bearer invalid-token", **headers},
            method="POST")
        self.assertEqual(invalid.status_code, 401)
        auth = self._verify_headers("http-verify-auth")
        missing_key = self.url_open(
            "/api/v1/payments/verify", json=body,
            headers={"Authorization": auth["Authorization"]}, method="POST")
        self.assertEqual(missing_key.status_code, 422)
        extra = self.url_open(
            "/api/v1/payments/verify", json={**body, "amount": "1.00"},
            headers=auth, method="POST")
        self.assertEqual(extra.status_code, 422)
        self.assertEqual(extra.json()["error"]["code"], "VALIDATION_ERROR")
        incomplete = {k: v for k, v in body.items() if k != "signature"}
        resp2 = self.url_open("/api/v1/payments/verify", json=incomplete,
                              headers=auth, method="POST")
        self.assertEqual(resp2.status_code, 422)
        self.assertEqual(resp2.json()["error"]["code"], "VALIDATION_ERROR")

    def test_verify_success_paid_and_replay(self):
        booking, intent, adapter, body = self._make_bound_intent()
        headers = self._verify_headers("http-verify-success")
        with patch(self._VERIFY_TARGET, return_value=adapter):
            resp = self.url_open("/api/v1/payments/verify", json=body,
                                 headers=headers, method="POST")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["data"]["payment_reference"],
                         intent.payment_reference)
        self.assertEqual(resp.json()["data"]["payment_status"], "paid")
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_status, "paid")
        self.assertIn(booking.booking_status, {"confirmed", "pending_confirmation"})
        with patch(self._VERIFY_TARGET, return_value=adapter):
            replay = self.url_open("/api/v1/payments/verify", json=body,
                                   headers=headers, method="POST")
        self.assertEqual(replay.status_code, 200)  # idempotent replay
        self.assertEqual(replay.json()["data"]["payment_status"], "paid")
        self.assertEqual(
            self.env["appointment.razorpay.payment.intent"].sudo().search_count([
                ("booking_id", "=", booking.id)]), 1)

    def test_verify_tampered_signature_never_paid(self):
        booking, intent, adapter, body = self._make_bound_intent()
        body = {**body, "signature": "tampered-signature-value"}
        with patch(self._VERIFY_TARGET, return_value=adapter):
            resp = self.url_open("/api/v1/payments/verify", json=body,
                                 headers=self._verify_headers("http-verify-tamper"),
                                 method="POST")
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()["error"]["code"], "PAYMENT_NOT_VERIFIABLE")
        booking.invalidate_recordset()
        self.assertNotEqual(booking.payment_status, "paid")

    def test_verify_binding_mismatch_conflict(self):
        booking, intent, adapter, body = self._make_bound_intent()
        wrong_order = "order_other_999"
        body = {**body, "provider_order_id": wrong_order,
                "signature": checkout_signature(
                    wrong_order, body["provider_payment_id"], "mock_key_secret")}
        with patch(self._VERIFY_TARGET, return_value=adapter):
            resp = self.url_open("/api/v1/payments/verify", json=body,
                                 headers=self._verify_headers("http-verify-binding"),
                                 method="POST")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.json()["error"]["code"], "PAYMENT_BINDING_CONFLICT")
        booking.invalidate_recordset()
        self.assertNotEqual(booking.payment_status, "paid")

    def test_verify_other_customer_and_unknown_reference_404(self):
        _booking, intent, adapter, body = self._make_bound_intent()
        other = self.env["res.partner"].create({"name": "H56 Verify Other"})
        _s, _k, other_token = self.SessionService.create_session(
            other, now=self.T0, token=self.TOKEN)
        with patch(self._VERIFY_TARGET, return_value=adapter):
            resp = self.url_open(
                "/api/v1/payments/verify", json=body,
                headers={"Authorization": f"Bearer {other_token}",
                         "Idempotency-Key": "http-verify-other"}, method="POST")
        self.assertEqual(resp.status_code, 404)
        unknown = {**body, "payment_reference": "PAY_DOES_NOT_EXIST"}
        resp2 = self.url_open("/api/v1/payments/verify", json=unknown,
                              headers=self._verify_headers("http-verify-unknown"),
                              method="POST")
        self.assertEqual(resp2.status_code, 404)

    def test_verify_default_adapter_outcome_unknown_202(self):
        booking, intent, _adapter, body = self._make_bound_intent()
        # No patch: transport-less default adapter must fail closed (202).
        resp = self.url_open("/api/v1/payments/verify", json=body,
                             headers=self._verify_headers("http-verify-unknown-outcome"),
                             method="POST")
        self.assertEqual(resp.status_code, 202)
        self.assertEqual(resp.json()["data"]["intent_state"], "outcome_unknown")
        booking.invalidate_recordset()
        self.assertNotEqual(booking.payment_status, "paid")

    def test_verify_late_success_reconciles_without_confirming(self):
        booking, intent, adapter, body = self._make_bound_intent()
        self.env.cr.execute(
            "UPDATE appointment_booking SET hold_expires_at = %s WHERE id = %s",
            [fields.Datetime.to_string(datetime.now() - timedelta(minutes=5)),
             booking.id])
        booking.invalidate_recordset()
        with patch(self._VERIFY_TARGET, return_value=adapter):
            resp = self.url_open("/api/v1/payments/verify", json=body,
                                 headers=self._verify_headers("http-verify-late"),
                                 method="POST")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["data"]["payment_status"], "paid")
        self.assertTrue(resp.json()["data"]["reconciliation_required"])
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_status, "paid")
        self.assertEqual(booking.booking_status, "pending_payment")  # never auto-confirmed

    def test_verify_pending_provider_status_not_verifiable(self):
        # M4: provider reports "pending" -> unverifiable (422), never paid,
        # never recorded failed from unverifiable evidence (API_SPEC §7.4).
        booking, intent, adapter, body = self._make_bound_intent(status="pending")
        with patch(self._VERIFY_TARGET, return_value=adapter):
            resp = self.url_open("/api/v1/payments/verify", json=body,
                                 headers=self._verify_headers("http-verify-pending"),
                                 method="POST")
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()["error"]["code"], "PAYMENT_NOT_VERIFIABLE")
        booking.invalidate_recordset()
        self.assertNotEqual(booking.payment_status, "paid")
        intent.invalidate_recordset()
        self.assertNotEqual(intent.payment_status, "failed")

    # ------------------------------------------------ webhook HTTP route (M4)
    def _webhook_body_and_signature(self, intent, payment_id="pay_wh_1"):
        import hashlib
        import hmac as _hmac
        import json as _json
        payload = {"event": "payment.captured", "payload": {"payment": {"entity": {
            "id": payment_id, "order_id": intent.provider_order_id,
            "amount": _amount_minor(intent.amount, intent.currency_id),
            "currency": intent.currency_id.name, "status": "captured"}}}}
        body = _json.dumps(payload).encode()
        signature = _hmac.new(
            b"mock_webhook_secret", body, hashlib.sha256).hexdigest()
        return body, signature

    def _post_webhook(self, body, signature):
        return self.url_open(
            f"/payments/webhook/appointment_razorpay/{self.webhook_token}",
            data=body,
            headers={"X-Razorpay-Signature": signature,
                     "Content-Type": "application/json"},
            method="POST")

    def test_webhook_http_valid_signature_async_then_processed(self):
        booking, intent, _adapter, _body = self._make_bound_intent()
        body, signature = self._webhook_body_and_signature(intent)
        resp = self._post_webhook(body, signature)
        self.assertEqual(resp.status_code, 200)  # durable receipt accepted
        event = self.env["appointment.razorpay.webhook.event"].sudo().search([
            ("business_id", "=", self.business.id)], order="id desc", limit=1)
        # Asynchronous: accepted at ack time, not yet processed.
        self.assertEqual(event.state, "accepted")
        booking.invalidate_recordset()
        self.assertNotEqual(booking.payment_status, "paid")
        self.env["appointment.razorpay.webhook.event"].run_webhook_worker_once(
            owner="test-worker")
        event.invalidate_recordset()
        self.assertEqual(event.state, "processed")
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_status, "paid")
        # Duplicate delivery over HTTP: same durable event, no-op.
        resp2 = self._post_webhook(body, signature)
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(
            self.env["appointment.razorpay.webhook.event"].sudo().search_count([
                ("business_id", "=", self.business.id)]), 1)

    def test_webhook_http_invalid_signature_400_no_retention(self):
        _booking, intent, _adapter, _body = self._make_bound_intent()
        body, _signature = self._webhook_body_and_signature(intent)
        before = self.env["appointment.razorpay.webhook.event"].sudo().search_count([
            ("business_id", "=", self.business.id)])
        resp = self._post_webhook(body, "invalid-signature-value")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(
            self.env["appointment.razorpay.webhook.event"].sudo().search_count([
                ("business_id", "=", self.business.id)]), before)
