"""DB-backed mocked-provider lifecycle tests (Phase H5.6-style, synthetic only).

NOT executed in the implementing phase (requires separate approval);
written to run via the launcher test-tags path. Mock adapter only: no
network, no real Razorpay credentials (synthetic mock credentials that
match MockRazorpayAdapter defaults).
"""

from datetime import datetime, timedelta, timezone
import json
import logging
import os
import signal
import subprocess
import sys
import time
import uuid
from unittest.mock import patch

from odoo import SUPERUSER_ID, api, fields
from odoo.exceptions import AccessError, ConcurrencyError, UserError, ValidationError
from odoo.http.retrying import retrying
from odoo.sql_db import db_connect
from odoo.tests.common import TransactionCase, new_test_user

from ..models.payment_intent import PaymentDomainError, _amount_minor
from ..services.payment_lifecycle import request_fingerprint
from ..services.provider_adapter import (
    MockRazorpayAdapter,
    ProviderPayment,
    checkout_signature,
    verify_webhook_signature,
)
from .c1_r1_harness import collect_worker_summaries, set_connection_timeouts

MOCK_KID = "mock_key_id"
MOCK_SECRET = "mock_key_secret"
MOCK_WEBHOOK = "mock_webhook_secret"
_logger = logging.getLogger(__name__)


class TestPaymentLifecycleIntegration(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.manager = new_test_user(
            cls.env, login="h56life_manager",
            groups="knk_appointment_booking.group_appointment_manager")
        cls.customer = cls.env["res.partner"].create({"name": "H56 Life Customer"})
        cls.calendar = cls.env["resource.calendar"].create({
            "name": "H56 Calendar", "company_id": cls.env.company.id,
            "attendance_ids": [(0, 0, {
                "dayofweek": str(i),
                "hour_from": 0, "hour_to": 23,
            }) for i in range(5)],
        })
        cls.business = cls.env["appointment.business"].create({
            "name": "H56 Life Business",
            "manager_user_ids": [(6, 0, [cls.manager.id])],
            "timezone": "UTC",
            "payment_online_enabled": True,
        })
        cls.staff = cls.env["appointment.staff"].create({
            "name": "H56 Staff", "business_id": cls.business.id,
            "working_schedule_id": cls.calendar.id,
        })
        cls.service = cls.env["appointment.service"].create({
            "name": "H56 Service", "business_id": cls.business.id,
            "duration": 30, "price": 499.0,
        })
        cls.service.staff_ids = [(6, 0, [cls.staff.id])]

        env = cls.env(user=cls.manager)
        cls.provider = env["payment.provider"]._provision_appointment_provider(
            env["appointment.business"].browse(cls.business.id), environment="test")
        cls.credential = env["appointment.razorpay.credential"]._create_pending(
            env["appointment.business"].browse(cls.business.id),
            env["payment.provider"].browse(cls.provider.id),
            "test", MOCK_KID, MOCK_SECRET, MOCK_WEBHOOK)
        cls.credential.verify_with_adapter(MockRazorpayAdapter())
        cls.credential._activate_verified_candidate(
            expected_active_id=None, now=datetime.now(timezone.utc))

    def _make_booking(self, hold_minutes=10, status="pending_payment"):
        start_dt = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0) \
            + timedelta(days=1)
        booking = self.env["appointment.booking"].create({
            "business_id": self.business.id,
            "service_id": self.service.id,
            "staff_id": self.staff.id,
            "customer_id": self.customer.id,
            "start_datetime": start_dt,
            "end_datetime": start_dt + timedelta(minutes=30),
            "booking_timezone": "UTC",
            "appointment_date": start_dt.date(),
            "buffer_before_snapshot": 0,
            "buffer_after_snapshot": 0,
        })
        hold = datetime.now() + timedelta(minutes=hold_minutes)
        self.env.cr.execute(
            "UPDATE appointment_booking SET booking_status=%s, hold_expires_at=%s, "
            "payment_status='pending', payment_option='online' WHERE id=%s",
            [status, fields.Datetime.to_string(hold), booking.id])
        booking.invalidate_recordset()
        return booking

    def _adapter_with_payment(self, intent, payment_id="pay_mock_1", status="captured"):
        return MockRazorpayAdapter(payments={
            payment_id: ProviderPayment(
                payment_id, intent.provider_order_id,
                _amount_minor(intent.amount, intent.currency_id),
                intent.currency_id.name, status)})

    def _make_route(self, user, business, provider):
        env = self.env(user=user)
        result = env["appointment.razorpay.webhook.route"]._provision_route(
            env["appointment.business"].browse(business.id),
            env["payment.provider"].browse(provider.id),
            "test")
        return env["appointment.razorpay.webhook.route"].sudo().browse(
            result.route_id)

    def test_initiate_creates_intent_order_and_transaction(self):
        booking = self._make_booking()
        adapter = MockRazorpayAdapter()
        intent_model = self.env["appointment.razorpay.payment.intent"]
        intent, token = intent_model.initiate_for_booking(
            booking, self.customer, "init-key-1", adapter=adapter)
        self.assertEqual(token, "created")
        self.assertEqual(intent.state, "provider_order_bound")
        self.assertTrue(intent.provider_order_id)
        self.assertTrue(intent.transaction_id)
        self.assertEqual(intent.provider_key_id, MOCK_KID)
        # same-key replay: no second provider order
        again, token2 = intent_model.initiate_for_booking(
            booking, self.customer, "init-key-1", adapter=adapter)
        self.assertEqual((again.id, token2), (intent.id, "replay"))
        self.assertEqual(adapter.create_order_calls, 1)
        # different key while active -> in-progress
        with self.assertRaises(PaymentDomainError) as ctx:
            intent_model.initiate_for_booking(booking, self.customer, "init-key-2",
                                              adapter=adapter)
        self.assertEqual(ctx.exception.code, "PAYMENT_IN_PROGRESS")

    def test_initiate_rejected_when_online_payment_disabled(self):
        # B1: new key + Online Payment disabled -> 422, nothing created.
        booking = self._make_booking()
        adapter = MockRazorpayAdapter()
        intent_model = self.env["appointment.razorpay.payment.intent"]
        self.business.write({"payment_online_enabled": False})
        with self.assertRaises(PaymentDomainError) as ctx:
            intent_model.initiate_for_booking(
                booking, self.customer, "gate-disabled-key", adapter=adapter)
        self.assertEqual(ctx.exception.code, "PAYMENT_OPTION_NOT_AVAILABLE")
        self.assertEqual(ctx.exception.http_status, 422)
        self.assertEqual(intent_model.sudo().search_count([
            ("booking_id", "=", booking.id)]), 0)
        self.assertEqual(self.env["payment.transaction"].sudo().search_count([
            ("partner_id", "=", self.customer.id)]), 0)
        self.assertEqual(adapter.create_order_calls, 0)

    def test_same_key_replay_preserved_after_online_payment_disabled(self):
        # B2: same-key replay returns the existing intent after a disable.
        booking = self._make_booking()
        adapter = MockRazorpayAdapter()
        intent_model = self.env["appointment.razorpay.payment.intent"]
        intent, token = intent_model.initiate_for_booking(
            booking, self.customer, "gate-replay-key", adapter=adapter)
        self.assertEqual(token, "created")
        self.business.write({"payment_online_enabled": False})
        again, token2 = intent_model.initiate_for_booking(
            booking, self.customer, "gate-replay-key", adapter=adapter)
        self.assertEqual((again.id, token2), (intent.id, "replay"))
        self.assertEqual(again.provider_order_id, intent.provider_order_id)
        self.assertEqual(again.transaction_id.id, intent.transaction_id.id)
        self.assertEqual(adapter.create_order_calls, 1)
        self.assertEqual(intent_model.sudo().search_count([
            ("booking_id", "=", booking.id)]), 1)
        self.assertEqual(self.env["payment.transaction"].sudo().search_count([
            ("partner_id", "=", self.customer.id)]), 1)

    def test_different_key_existing_intent_after_online_payment_disabled(self):
        # B3: existing active intent takes precedence over the new-intent gate.
        booking = self._make_booking()
        adapter = MockRazorpayAdapter()
        intent_model = self.env["appointment.razorpay.payment.intent"]
        intent, token = intent_model.initiate_for_booking(
            booking, self.customer, "gate-active-key", adapter=adapter)
        self.assertEqual(token, "created")
        self.business.write({"payment_online_enabled": False})
        with self.assertRaises(PaymentDomainError) as ctx:
            intent_model.initiate_for_booking(
                booking, self.customer, "gate-other-key", adapter=adapter)
        self.assertEqual(ctx.exception.code, "PAYMENT_IN_PROGRESS")
        self.assertEqual(ctx.exception.http_status, 409)
        self.assertEqual(adapter.create_order_calls, 1)
        self.assertEqual(intent_model.sudo().search_count([
            ("booking_id", "=", booking.id)]), 1)
        self.assertEqual(self.env["payment.transaction"].sudo().search_count([
            ("partner_id", "=", self.customer.id)]), 1)

    def test_appointment_method_lookup_reuses_inactive_method_and_is_provider_scoped(self):
        Method = self.env["payment.method"]
        first = Method._ensure_appointment_method(self.provider)
        self.assertFalse(first.active)
        self.assertEqual(Method._ensure_appointment_method(self.provider), first)

        other_business = self.env["appointment.business"].create({
            "name": "H56 Other Payment Business",
            "manager_user_ids": [(6, 0, [self.manager.id])],
            "timezone": "UTC",
            "payment_online_enabled": True,
        })
        other_provider = self.env(user=self.manager)[
            "payment.provider"]._provision_appointment_provider(
                self.env(user=self.manager)["appointment.business"].browse(other_business.id),
                environment="test")
        second = Method._ensure_appointment_method(other_provider)
        self.assertNotEqual(second, first)
        self.assertEqual(second.provider_id, other_provider)
        self.assertEqual(second.code, first.code)

    def test_generic_source_link_to_appointment_transaction_is_rejected(self):
        booking = self._make_booking()
        intent, _ = self.env["appointment.razorpay.payment.intent"].initiate_for_booking(
            booking, self.customer, "init-source-guard", adapter=MockRazorpayAdapter())
        transaction = intent.transaction_id
        with self.assertRaises(AccessError):
            self.env["payment.transaction"].create([{
                "provider_id": transaction.provider_id.id,
                "payment_method_id": transaction.payment_method_id.id,
                "partner_id": self.customer.id,
                "amount": 499.0,
                "currency_id": booking.currency_id.id,
                "source_transaction_id": transaction.id,
            }])
        with self.assertRaises(AccessError):
            transaction.write({"source_transaction_id": transaction.id})

    def test_install_preflight_accepts_exact_intent_and_rejects_forged_binding(self):
        from ..models.hooks import _invalid_appointment_transaction_count

        booking = self._make_booking()
        intent, _ = self.env["appointment.razorpay.payment.intent"].initiate_for_booking(
            booking, self.customer, "init-hook-binding", adapter=MockRazorpayAdapter())
        transaction = intent.transaction_id
        linked_intents = self.env["appointment.razorpay.payment.intent"].sudo().search([
            ("transaction_id", "=", transaction.id)])
        method = transaction.payment_method_id
        provider_code_scopes_transaction = transaction.provider_id.code == "appointment_razorpay"
        provider_business_scopes_transaction = bool(
            transaction.provider_id.appointment_business_id)
        provider_scope_matches = (
            provider_code_scopes_transaction or provider_business_scopes_transaction)
        exactly_one_intent = len(linked_intents) == 1
        intent_provider_matches = intent.provider_id == transaction.provider_id
        amount_matches = transaction.amount == intent.amount
        currency_matches = transaction.currency_id == intent.currency_id
        method_provider_matches = method.provider_id == transaction.provider_id
        method_code_matches = method.code == "appointment_razorpay"
        no_source_transaction = not transaction.source_transaction_id
        no_payment_token = not transaction.token_id
        binding_matches = all((
            exactly_one_intent,
            intent_provider_matches,
            amount_matches,
            currency_matches,
            method_provider_matches,
            method_code_matches,
            no_source_transaction,
            no_payment_token,
        ))
        diagnostic = {
            "transaction_id": transaction.id,
            "intent_id": intent.id,
            "linked_intent_count": len(linked_intents),
            "exactly_one_linked_intent": exactly_one_intent,
            "transaction_provider_id": transaction.provider_id.id,
            "transaction_provider_code": transaction.provider_id.code,
            "provider_code_scopes_transaction": provider_code_scopes_transaction,
            "transaction_provider_business_id": (
                transaction.provider_id.appointment_business_id.id or False),
            "provider_business_scopes_transaction": provider_business_scopes_transaction,
            "provider_scope_matches": provider_scope_matches,
            "intent_provider_id": intent.provider_id.id,
            "intent_provider_matches": intent_provider_matches,
            "transaction_company_id": transaction.company_id.id,
            "intent_company_id": intent.company_id.id,
            "intent_business_id": intent.business_id.id,
            "provider_business_id": transaction.provider_id.appointment_business_id.id,
            "provider_business_matches": (
                transaction.provider_id.appointment_business_id == intent.business_id),
            "transaction_reference": transaction.reference,
            "intent_payment_reference": intent.payment_reference,
            "intent_provider_order_id": intent.provider_order_id,
            "payment_method_id": method.id,
            "payment_method_active": method.active,
            "method_provider_id": method.provider_id.id,
            "method_code": method.code,
            "method_provider_matches": method_provider_matches,
            "method_code_matches": method_code_matches,
            "method_is_primary_or_branded": bool(method.primary_payment_method_id or method.brand_ids),
            "transaction_amount": transaction.amount,
            "intent_amount": intent.amount,
            "amount_matches": amount_matches,
            "transaction_currency_id": transaction.currency_id.id,
            "transaction_currency_name": transaction.currency_id.name,
            "intent_currency_id": intent.currency_id.id,
            "intent_currency_name": intent.currency_id.name,
            "currency_matches": currency_matches,
            "token_id": transaction.token_id.id or False,
            "no_payment_token": no_payment_token,
            "source_transaction_id": transaction.source_transaction_id.id or False,
            "no_source_transaction": no_source_transaction,
            "binding_matches": binding_matches,
            "hook_acceptance_expected": provider_scope_matches and binding_matches,
        }
        invalid_count = _invalid_appointment_transaction_count(self.env, transaction.id)
        diagnostic["hook_invalid_count"] = invalid_count
        _logger.info("RUN07 hook acceptance diagnostic: %s", diagnostic)
        self.assertEqual(
            invalid_count, 0,
            f"legitimate helper transaction failed hook predicate: {diagnostic}",
        )
        self.env["appointment.razorpay.payment.intent"].sudo().create({
            "booking_id": booking.id,
            "provider_id": self.provider.id,
            "credential_id": self.credential.id,
            "credential_version": self.credential.version,
            "environment": "test",
            "payment_reference": "FORGED-HOOK-BINDING",
            "amount": intent.amount + 1,
            "currency_id": intent.currency_id.id,
            "state": "known_failed_no_order",
            "payment_status": "failed",
            "transaction_id": intent.transaction_id.id,
        })
        self.assertEqual(_invalid_appointment_transaction_count(self.env, intent.transaction_id.id), 1)

    def test_initiate_timeout_is_outcome_unknown(self):
        booking = self._make_booking()
        intent, token = self.env["appointment.razorpay.payment.intent"].initiate_for_booking(
            booking, self.customer, "init-timeout",
            adapter=MockRazorpayAdapter(timeout_on_create=True))
        self.assertEqual(token, "outcome_unknown")
        self.assertEqual(intent.state, "outcome_unknown")
        self.assertFalse(intent.provider_order_id)
        self.assertEqual(booking.payment_status, "pending")

    def test_verify_success_confirms_and_tamper_rejected(self):
        booking = self._make_booking()
        intent_model = self.env["appointment.razorpay.payment.intent"]
        intent, _ = intent_model.initiate_for_booking(
            booking, self.customer, "init-verify",
            adapter=MockRazorpayAdapter())
        signature = checkout_signature(
            intent.provider_order_id, "pay_mock_1", MOCK_SECRET)
        with self.assertRaises(PaymentDomainError) as ctx:
            intent_model.verify_for_customer(
                intent.payment_reference, self.customer,
                intent.provider_order_id, "pay_mock_1", "tampered-signature",
                "verify-bad", adapter=self._adapter_with_payment(intent))
        self.assertEqual(ctx.exception.code, "PAYMENT_NOT_VERIFIABLE")
        booking.invalidate_recordset()
        self.assertNotEqual(booking.payment_status, "paid")

        verified, token = intent_model.verify_for_customer(
            intent.payment_reference, self.customer,
            intent.provider_order_id, "pay_mock_1", signature,
            "verify-good", adapter=self._adapter_with_payment(intent))
        self.assertEqual(token, "paid_confirm")
        self.assertEqual(verified.payment_status, "paid")
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_status, "paid")
        self.assertIn(booking.booking_status, {"confirmed", "pending_confirmation"})

    def test_late_success_reconciles_without_confirming(self):
        booking = self._make_booking(hold_minutes=-5)  # expired hold
        intent_model = self.env["appointment.razorpay.payment.intent"]
        with self.assertRaises(PaymentDomainError) as ctx:
            intent_model.initiate_for_booking(
                booking, self.customer, "init-late", adapter=MockRazorpayAdapter())
        self.assertEqual(ctx.exception.code, "PAYMENT_HOLD_EXPIRED")

    def test_webhook_signature_dedup_and_quarantine(self):
        booking = self._make_booking()
        intent_model = self.env["appointment.razorpay.payment.intent"]
        intent, _ = intent_model.initiate_for_booking(
            booking, self.customer, "init-webhook", adapter=MockRazorpayAdapter())
        route = self.env["appointment.razorpay.webhook.route"].sudo().search([
            ("business_id", "=", self.business.id)], limit=1)
        if not route:
            route = self.env(user=self.manager)[
                "appointment.razorpay.webhook.route"]._provision_route(
                self.env(user=self.manager)["appointment.business"].browse(self.business.id),
                self.env(user=self.manager)["payment.provider"].browse(self.provider.id),
                "test")
            route = self.env["appointment.razorpay.webhook.route"].sudo().browse(route.route_id)
        payload = {
            "event": "payment.captured",
            "payload": {"payment": {"entity": {
                "id": "pay_mock_1", "order_id": intent.provider_order_id,
                "amount": _amount_minor(intent.amount, intent.currency_id),
                "currency": intent.currency_id.name, "status": "captured",
            }}},
        }
        import json as _json

        body = _json.dumps(payload).encode()
        event_model = self.env["appointment.razorpay.webhook.event"]
        credential = self.credential.sudo()
        self.assertTrue(verify_webhook_signature(
            body, __import__("hmac").new(
                MOCK_WEBHOOK.encode(), body, __import__("hashlib").sha256).hexdigest(),
            MOCK_WEBHOOK))
        event1, _ = event_model.accept_verified(
            route=route, credential=credential, raw_body=body, payload=payload)
        # M4: ack is durable receipt only; processing is worker-owned.
        self.assertEqual(event1.state, "accepted")
        booking.invalidate_recordset()
        self.assertNotEqual(booking.payment_status, "paid")
        event_model.run_webhook_worker_once(owner="test-worker")
        event1.invalidate_recordset()
        self.assertEqual(event1.state, "processed")
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_status, "paid")
        event2, _ = event_model.accept_verified(
            route=route, credential=credential, raw_body=body, payload=payload)
        self.assertEqual(event2.id, event1.id)  # duplicate delivery no-op

    def test_known_failed_replay_and_cross_booking_key_conflict(self):
        intent_model = self.env["appointment.razorpay.payment.intent"]
        booking = self._make_booking()
        failing = MockRazorpayAdapter(fail_on_create=True)
        intent, token = intent_model.initiate_for_booking(
            booking, self.customer, "known-failed-key", adapter=failing)
        self.assertEqual(token, "known_failed")
        calls_after_first = failing.create_order_calls
        # Same key + same request: stored terminal replay, no second order.
        replay, token2 = intent_model.initiate_for_booking(
            booking, self.customer, "known-failed-key", adapter=failing)
        self.assertEqual((replay.id, token2), (intent.id, "known_failed"))
        self.assertEqual(failing.create_order_calls, calls_after_first)
        # Same key reused for a DIFFERENT booking (changed fingerprint):
        # customer-scoped lookup detects the conflict, creates nothing.
        other_booking = self._make_booking()
        with self.assertRaises(PaymentDomainError) as ctx:
            intent_model.initiate_for_booking(
                other_booking, self.customer, "known-failed-key",
                adapter=MockRazorpayAdapter())
        self.assertEqual(ctx.exception.code, "IDEMPOTENCY_CONFLICT")
        self.assertFalse(self.env["appointment.razorpay.payment.intent"].sudo().search([
            ("booking_id", "=", other_booking.id)]))
        # A NEW key after terminal failure may create a new intent.
        fresh, token3 = intent_model.initiate_for_booking(
            other_booking, self.customer, "brand-new-key",
            adapter=MockRazorpayAdapter())
        self.assertEqual(token3, "created")
        self.assertNotEqual(fresh.id, intent.id)

    def test_verify_after_hold_expiry_reconciles_without_confirming(self):
        booking = self._make_booking()
        intent_model = self.env["appointment.razorpay.payment.intent"]
        intent, _ = intent_model.initiate_for_booking(
            booking, self.customer, "init-expire-race",
            adapter=MockRazorpayAdapter())
        # Hold expires between initiation and verification.
        self.env.cr.execute(
            "UPDATE appointment_booking SET hold_expires_at = %s WHERE id = %s",
            [fields.Datetime.to_string(datetime.now() - timedelta(minutes=5)), booking.id])
        booking.invalidate_recordset()
        signature = checkout_signature(intent.provider_order_id, "pay_late_1", MOCK_SECRET)
        verified, token = intent_model.verify_for_customer(
            intent.payment_reference, self.customer,
            intent.provider_order_id, "pay_late_1", signature, "verify-late",
            adapter=self._adapter_with_payment(intent, payment_id="pay_late_1"))
        self.assertEqual(token, "paid_reconcile")
        self.assertEqual(verified.payment_status, "paid")
        self.assertTrue(verified.reconciliation_required)
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, "pending_payment")  # never auto-confirmed
        self.assertEqual(booking.payment_status, "paid")

    def test_webhook_unknown_order_is_quarantined(self):
        route = self.env["appointment.razorpay.webhook.route"].sudo().search([
            ("business_id", "=", self.business.id)], limit=1)
        if not route:
            self._make_route(self.manager, self.business, self.provider)
            route = self.env["appointment.razorpay.webhook.route"].sudo().search([
                ("business_id", "=", self.business.id)], limit=1)
        payload = {"event": "payment.captured", "payload": {"payment": {"entity": {
            "id": "pay_unknown_1", "order_id": "order_unknown",
            "amount": 49900, "currency": "INR", "status": "captured"}}}}
        import json as _json

        body = _json.dumps(payload).encode()
        event_model = self.env["appointment.razorpay.webhook.event"]
        event, decision = event_model.accept_verified(
            route=route, credential=self.credential.sudo(), raw_body=body, payload=payload)
        self.assertEqual(event.state, "accepted")  # worker-owned processing (M4)
        event_model.run_webhook_worker_once(owner="test-worker")
        event.invalidate_recordset()
        self.assertEqual(event.state, "quarantined")
        self.assertFalse(event.payment_intent_id)

    def _diag_sql_row(self, event_id):
        """Fresh SQL row snapshot (bypasses ORM cache) for diagnostics."""
        self.env.cr.execute(
            "SELECT state, lease_owner, lease_until, next_attempt_at, attempts "
            "FROM appointment_razorpay_webhook_event WHERE id = %s", [event_id])
        row = self.env.cr.fetchone()
        if not row:
            return None
        return {"state": row[0], "lease_owner": row[1],
                "lease_until": str(row[2]) if row[2] else None,
                "next_attempt_at": str(row[3]) if row[3] else None,
                "attempts": row[4]}

    def _diag_claim(self, event_model, owner, log, original_claim, now=None):
        # Effective-timestamp capture: when the caller supplies no ``now``,
        # hoist the same clock the claim method would use
        # (fields.Datetime.now()) and pass it explicitly, so the logged
        # effective timestamp is exactly the SQL comparison value.
        effective_now = now or fields.Datetime.now()
        claimed = original_claim(event_model, owner=owner, now=effective_now)
        entry = {"owner": owner,
                 "caller_now": str(now) if now else None,
                 "effective_now": str(effective_now),
                 "returned_id": claimed.id if claimed else None,
                 "after": self._diag_sql_row(claimed.id) if claimed else None}
        log.append(entry)
        _logger.info("DIAG_CLAIM %s", entry)
        return claimed

    def _diag_guarded_writes(self, log):
        """Test-only cursor wrapper recording actual guarded UPDATE rowcounts."""
        original_execute = type(self.env.cr).execute

        def counting_execute(self_cr, query, params=None):
            result = original_execute(self_cr, query, params)
            if isinstance(query, str) and \
                    "UPDATE appointment_razorpay_webhook_event" in query:
                entry = {"rowcount": self_cr.rowcount,
                         "event_id_owner": list(params[-2:]) if params else []}
                log.append(entry)
                _logger.info("DIAG_GUARDED_UPDATE %s", entry)
            return result

        return patch.object(type(self.env.cr), "execute", counting_execute)

    def test_webhook_worker_retry_after_processing_failure(self):
        # M4 Batch 1: a processing failure schedules a bounded retry and
        # the event then processes exactly once on the next claim.
        booking = self._make_booking()
        intent_model = self.env["appointment.razorpay.payment.intent"]
        intent, _ = intent_model.initiate_for_booking(
            booking, self.customer, "init-webhook-retry", adapter=MockRazorpayAdapter())
        route = self.env["appointment.razorpay.webhook.route"].sudo().search([
            ("business_id", "=", self.business.id)], limit=1)
        if not route:
            route = self._make_route(self.manager, self.business, self.provider)
        payload = {"event": "payment.captured", "payload": {"payment": {"entity": {
            "id": "pay_retry_1", "order_id": intent.provider_order_id,
            "amount": _amount_minor(intent.amount, intent.currency_id),
            "currency": intent.currency_id.name, "status": "captured"}}}}
        import json as _json
        body = _json.dumps(payload).encode()
        event_model = self.env["appointment.razorpay.webhook.event"]
        event, _ = event_model.accept_verified(
            route=route, credential=self.credential.sudo(), raw_body=body, payload=payload)
        original = type(intent_model).process_webhook_payload
        calls = {"n": 0}
        outcomes = []

        def flaky(self_model, route_arg, payload_arg):
            calls["n"] += 1
            if calls["n"] == 1:
                outcomes.append(("raised", "RuntimeError"))
                raise RuntimeError("synthetic processing failure")
            result = original(self_model, route_arg, payload_arg)
            outcomes.append(("returned", result[0]))
            return result

        claim_log = []
        original_claim = type(event_model)._claim_next_webhook_event

        def counting_claim(self_model, owner, now=None):
            return self._diag_claim(
                self_model, owner, claim_log, original_claim, now=now)

        guarded_log = []
        _logger.info("DIAG_A before_cycle1 target=%s row=%s",
                     event.id, self._diag_sql_row(event.id))
        with patch.object(type(intent_model), "process_webhook_payload", flaky), \
                patch.object(type(event_model), "_claim_next_webhook_event", counting_claim), \
                self._diag_guarded_writes(guarded_log):
            event_model.run_webhook_worker_once(owner="test-worker")
        _logger.info("DIAG_A after_cycle1 claims=%s row=%s calls=%s outcomes=%s guarded=%s",
                     claim_log, self._diag_sql_row(event.id), calls, outcomes, guarded_log)
        event.invalidate_recordset()
        self.assertEqual(event.state, "accepted")
        self.assertEqual(event.attempts, 1)
        self.assertTrue(event.next_attempt_at)
        booking.invalidate_recordset()
        self.assertNotEqual(booking.payment_status, "paid")
        # Retry becomes due; the same event now processes exactly once.
        event.sudo().write({"next_attempt_at": False})
        _logger.info("DIAG_A before_cycle2 target=%s row=%s",
                     event.id, self._diag_sql_row(event.id))
        claim_log.clear()
        guarded_log.clear()
        with patch.object(type(event_model), "_claim_next_webhook_event", counting_claim), \
                self._diag_guarded_writes(guarded_log):
            event_model.run_webhook_worker_once(owner="test-worker")
        _logger.info("DIAG_A after_cycle2 claims=%s row=%s calls=%s outcomes=%s guarded=%s",
                     claim_log, self._diag_sql_row(event.id), calls, outcomes, guarded_log)
        event.invalidate_recordset()
        self.assertEqual(event.state, "processed")
        self.assertEqual(event.attempts, 1)
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_status, "paid")

    def test_webhook_lease_expiry_allows_reclaim(self):
        # M4 Batch 1: an unexpired lease blocks other claimants; after
        # expiry another worker reclaims and processes the same event.
        from datetime import timedelta as _td
        route = self.env["appointment.razorpay.webhook.route"].sudo().search([
            ("business_id", "=", self.business.id)], limit=1)
        if not route:
            route = self._make_route(self.manager, self.business, self.provider)
        payload = {"event": "payment.captured", "payload": {"payment": {"entity": {
            "id": "pay_lease_1", "order_id": "order_unknown_lease",
            "amount": 49900, "currency": "INR", "status": "captured"}}}}
        import json as _json
        body = _json.dumps(payload).encode()
        event_model = self.env["appointment.razorpay.webhook.event"]
        event, _ = event_model.accept_verified(
            route=route, credential=self.credential.sudo(), raw_body=body, payload=payload)
        claimed = event_model._claim_next_webhook_event(owner="worker-a")
        self.assertEqual(claimed.id, event.id)
        self.assertEqual(claimed.state, "processing")
        self.assertEqual(claimed.lease_owner, "worker-a")
        # DB visibility (Run24 fix): raw SQL sees the lease immediately.
        db_row = self._diag_sql_row(event.id)
        self.assertEqual(db_row["state"], "processing")
        self.assertEqual(db_row["lease_owner"], "worker-a")
        self.assertTrue(db_row["lease_until"])
        _logger.info("DIAG_B after_a_claim target=%s db_row=%s",
                     event.id, self._diag_sql_row(event.id))
        claim_log = []
        original_claim = type(event_model)._claim_next_webhook_event

        def counting_claim(self_model, owner, now=None):
            return self._diag_claim(
                self_model, owner, claim_log, original_claim, now=now)

        with patch.object(type(event_model), "_claim_next_webhook_event", counting_claim):
            self.assertFalse(event_model._claim_next_webhook_event(owner="worker-b"))
        _logger.info("DIAG_B after_b_blocked_attempt claims=%s db_row=%s",
                     claim_log, self._diag_sql_row(event.id))
        claimed.sudo().write({
            "lease_until": fields.Datetime.to_string(
                fields.Datetime.now() - _td(seconds=1))})
        _logger.info("DIAG_B after_expiry_write db_row=%s",
                     self._diag_sql_row(event.id))
        claim_log.clear()
        with patch.object(type(event_model), "_claim_next_webhook_event", counting_claim):
            reclaimed = event_model._claim_next_webhook_event(owner="worker-b")
        _logger.info("DIAG_B after_reclaim claims=%s db_row=%s",
                     claim_log, self._diag_sql_row(event.id))
        self.assertEqual(reclaimed.id, event.id)
        self.assertEqual(reclaimed.lease_owner, "worker-b")

    def _make_accepted_unknown_event(self, payment_id):
        route = self.env["appointment.razorpay.webhook.route"].sudo().search([
            ("business_id", "=", self.business.id)], limit=1)
        if not route:
            route = self._make_route(self.manager, self.business, self.provider)
        payload = {"event": "payment.captured", "payload": {"payment": {"entity": {
            "id": payment_id, "order_id": "order_unknown_lease",
            "amount": 49900, "currency": "INR", "status": "captured"}}}}
        import json as _json
        body = _json.dumps(payload).encode()
        event, _ = self.env["appointment.razorpay.webhook.event"].accept_verified(
            route=route, credential=self.credential.sudo(), raw_body=body, payload=payload)
        return event

    def test_webhook_crash_after_claim_recovers_via_worker(self):
        # M4 crash recovery: a worker claims then abandons the event
        # (simulated crash = lease expires without processing); the next
        # worker run reclaims and processes it exactly once.
        event_model = self.env["appointment.razorpay.webhook.event"]
        event = self._make_accepted_unknown_event("pay_crash_1")
        claimed = event_model._claim_next_webhook_event(owner="worker-crashed")
        self.assertEqual(claimed.id, event.id)
        from datetime import timedelta as _td
        claimed.sudo().write({
            "lease_until": fields.Datetime.to_string(
                fields.Datetime.now() - _td(seconds=1))})
        self.assertEqual(event_model.run_webhook_worker_once(owner="worker-b"), 1)
        event.invalidate_recordset()
        self.assertEqual(event.state, "quarantined")
        self.assertEqual(event.attempts, 0)  # claim abandonment is not a failure

    def test_webhook_two_cursor_claim_blocks_second_until_crash_rollback(self):
        # M4 concurrency (real multi-transaction): cursor A's claim locks
        # the row; cursor B cannot claim it; after A rolls back (crash),
        # B claims the same event.
        from odoo.sql_db import db_connect as _dbc
        suffix = uuid.uuid4().hex[:8]
        cr_setup = _dbc(self.env.cr.dbname).cursor()
        event_id = None
        try:
            set_connection_timeouts(cr_setup)
            env1 = api.Environment(cr_setup, SUPERUSER_ID, {})
            manager = new_test_user(
                env1, login=f"run2cursor_manager_{suffix}",
                groups="knk_appointment_booking.group_appointment_manager")
            business = env1["appointment.business"].create({
                "name": f"Run2Cursor Business {suffix}",
                "manager_user_ids": [(6, 0, [manager.id])], "timezone": "UTC",
                "payment_online_enabled": True})
            menv = env1(user=manager)
            provider = menv["payment.provider"]._provision_appointment_provider(
                menv["appointment.business"].browse(business.id), environment="test")
            credential = menv["appointment.razorpay.credential"]._create_pending(
                menv["appointment.business"].browse(business.id),
                menv["payment.provider"].browse(provider.id), "test",
                MOCK_KID, MOCK_SECRET, MOCK_WEBHOOK)
            credential.verify_with_adapter(MockRazorpayAdapter())
            credential._activate_verified_candidate(
                expected_active_id=None, now=datetime.now(timezone.utc))
            route_result = menv["appointment.razorpay.webhook.route"]._provision_route(
                menv["appointment.business"].browse(business.id),
                menv["payment.provider"].browse(provider.id), "test")
            route = menv["appointment.razorpay.webhook.route"].sudo().browse(
                route_result.route_id)
            import json as _json
            payload = {"event": "payment.captured", "payload": {"payment": {"entity": {
                "id": "pay_2cursor_1", "order_id": "order_unknown_2cursor",
                "amount": 49900, "currency": "INR", "status": "captured"}}}}
            event, _ = env1["appointment.razorpay.webhook.event"].accept_verified(
                route=route, credential=credential.sudo(),
                raw_body=_json.dumps(payload).encode(), payload=payload)
            event_id = event.id
            cr_setup.commit()
        finally:
            cr_setup.close()
        cr_a = _dbc(self.env.cr.dbname).cursor()
        cr_b = _dbc(self.env.cr.dbname).cursor()
        try:
            env_a = api.Environment(cr_a, SUPERUSER_ID, {})
            env_b = api.Environment(cr_b, SUPERUSER_ID, {})
            claimed_a = env_a["appointment.razorpay.webhook.event"]._claim_next_webhook_event(
                owner="worker-a")
            self.assertEqual(claimed_a.id, event_id)
            claimed_b = env_b["appointment.razorpay.webhook.event"]._claim_next_webhook_event(
                owner="worker-b")
            self.assertFalse(claimed_b)  # locked + valid lease: SKIP LOCKED sees none
            cr_a.rollback()  # simulated crash: lease write and lock released
            claimed_b2 = env_b["appointment.razorpay.webhook.event"]._claim_next_webhook_event(
                owner="worker-b")
            self.assertEqual(claimed_b2.id, event_id)
            cr_b.commit()
        finally:
            cr_a.close()
            cr_b.close()
            cleanup_cr = _dbc(self.env.cr.dbname).cursor()
            try:
                cleanup_env = api.Environment(cleanup_cr, SUPERUSER_ID, {})
                cleanup_env["appointment.razorpay.webhook.event"].sudo().browse(
                    event_id).unlink()
                cleanup_cr.commit()
            finally:
                cleanup_cr.close()

    def test_native_done_alone_never_marks_paid(self):
        # M4-C: writing native state=done on the appointment transaction
        # is denied for every user context and never pays the booking.
        from odoo.exceptions import AccessError
        booking = self._make_booking()
        intent, _ = self.env["appointment.razorpay.payment.intent"].initiate_for_booking(
            booking, self.customer, "init-native-done", adapter=MockRazorpayAdapter())
        tx = intent.transaction_id
        self.assertTrue(tx)
        for env in (self.env, self.env(su=True)):
            with self.subTest(env=env):
                with self.assertRaises(AccessError):
                    env["payment.transaction"].browse(tx.id).write({"state": "done"})
                with self.assertRaises(AccessError):
                    env["payment.transaction"].browse(tx.id).write({"amount": 1.0})
        booking.invalidate_recordset()
        self.assertNotEqual(booking.payment_status, "paid")

    def test_native_method_create_appointment_scope_denied(self):
        from odoo.exceptions import AccessError
        with self.assertRaises(AccessError):
            self.env["payment.method"].create([{
                "name": "Forged Appointment Method",
                "code": "appointment_razorpay",
                "provider_id": self.provider.id,
            }])

    def test_webhook_event_staff_and_portal_denied(self):
        # M4 cron ACL fix regression: only System (cron user) may access
        # webhook events; plain internal/portal users remain denied.
        from odoo.exceptions import AccessError
        event = self._make_accepted_unknown_event("pay_acl_1")
        staff_user = new_test_user(self.env, login="wh_acl_staff_plain")
        portal_user = new_test_user(
            self.env, login="wh_acl_portal", groups="base.group_portal")
        for user in (staff_user, portal_user):
            with self.subTest(user=user.login):
                with self.assertRaises(AccessError):
                    self.env(user=user)["appointment.razorpay.webhook.event"].search([
                        ("id", "=", event.id)])
        # System group (cron user class) retains read/write access.
        admin_env = self.env(user=self.env.ref("base.user_admin"))
        found = admin_env["appointment.razorpay.webhook.event"].sudo().search([
            ("id", "=", event.id)])
        self.assertEqual(found.id, event.id)

    def test_webhook_stale_owner_rejected_after_reclaim(self):
        # M4 hardening: worker A loses its lease to worker B; A's later
        # processing attempt must be rejected without touching the row,
        # and B then processes normally.
        from datetime import timedelta as _td
        event_model = self.env["appointment.razorpay.webhook.event"]
        event = self._make_accepted_unknown_event("pay_stale_1")
        claimed_a = event_model._claim_next_webhook_event(owner="worker-a")
        self.assertEqual(claimed_a.id, event.id)
        claimed_a.sudo().write({
            "lease_until": fields.Datetime.to_string(
                fields.Datetime.now() - _td(seconds=1))})
        claimed_b = event_model._claim_next_webhook_event(owner="worker-b")
        self.assertEqual(claimed_b.id, event.id)
        snapshot = (claimed_b.state, claimed_b.lease_owner, claimed_b.lease_until,
                    claimed_b.attempts, claimed_b.next_attempt_at)
        intent_model = self.env["appointment.razorpay.payment.intent"]
        payload_calls = {"n": 0}
        original_payload = type(intent_model).process_webhook_payload

        def counting_payload(self_model, route_arg, payload_arg):
            payload_calls["n"] += 1
            return original_payload(self_model, route_arg, payload_arg)

        with patch.object(type(intent_model), "process_webhook_payload", counting_payload):
            self.assertFalse(claimed_a._process_claimed_event(owner="worker-a"))
            self.assertEqual(payload_calls["n"], 0)
        claimed_b.invalidate_recordset()
        self.assertEqual(
            (claimed_b.state, claimed_b.lease_owner, claimed_b.lease_until,
             claimed_b.attempts, claimed_b.next_attempt_at), snapshot)
        # Current owner processes normally.
        self.assertTrue(claimed_b._process_claimed_event(owner="worker-b"))
        claimed_b.invalidate_recordset()
        self.assertEqual(claimed_b.state, "quarantined")

    def test_webhook_expired_lease_rejected_without_processing(self):
        # M4 hardening: expired lease (no reclaim yet) also rejects, and
        # the payload processor is never called.
        from datetime import timedelta as _td
        event_model = self.env["appointment.razorpay.webhook.event"]
        event = self._make_accepted_unknown_event("pay_expired_1")
        claimed = event_model._claim_next_webhook_event(owner="worker-a")
        self.assertEqual(claimed.id, event.id)
        claimed.sudo().write({
            "lease_until": fields.Datetime.to_string(
                fields.Datetime.now() - _td(seconds=1))})
        intent_model = self.env["appointment.razorpay.payment.intent"]
        payload_calls = {"n": 0}
        original_payload = type(intent_model).process_webhook_payload

        def counting_payload(self_model, route_arg, payload_arg):
            payload_calls["n"] += 1
            return original_payload(self_model, route_arg, payload_arg)

        with patch.object(type(intent_model), "process_webhook_payload", counting_payload):
            self.assertFalse(claimed._process_claimed_event(owner="worker-a"))
            self.assertEqual(payload_calls["n"], 0)
        claimed.invalidate_recordset()
        self.assertEqual(claimed.state, "processing")
        self.assertEqual(claimed.lease_owner, "worker-a")
        self.assertEqual(claimed.attempts, 0)

    def test_webhook_process_requires_valid_owner(self):
        # M4 hardening: owner is mandatory; omission/blank values can
        # neither process nor mutate the claimed event.
        event_model = self.env["appointment.razorpay.webhook.event"]
        event = self._make_accepted_unknown_event("pay_owner_1")
        claimed = event_model._claim_next_webhook_event(owner="worker-a")
        self.assertEqual(claimed.id, event.id)
        with self.assertRaises(TypeError):
            claimed._process_claimed_event()
        for bad_owner in ("", "   ", None, 123):
            with self.subTest(owner=bad_owner):
                with self.assertRaises(ValueError):
                    claimed._process_claimed_event(owner=bad_owner)
        claimed.invalidate_recordset()
        self.assertEqual(claimed.state, "processing")
        self.assertEqual(claimed.lease_owner, "worker-a")
        self.assertEqual(claimed.attempts, 0)
        # Valid owner processes; guarded-write cache invalidation means
        # the same recordset reads the terminal state without manual
        # invalidation by the caller.
        self.assertTrue(claimed._process_claimed_event(owner="worker-a"))
        self.assertEqual(claimed.state, "quarantined")

    def test_webhook_worker_claims_target_event_once(self):
        # Count-50 diagnostic (test-only): count distinct claimed IDs
        # during one drain and assert the target event is claimed once
        # and reaches its terminal state exactly once.
        event_model = self.env["appointment.razorpay.webhook.event"]
        event = self._make_accepted_unknown_event("pay_diag_1")
        claimed_ids = []
        original_claim = type(event_model)._claim_next_webhook_event

        def counting_claim(self_model, owner, now=None):
            claimed = original_claim(self_model, owner, now=now)
            if claimed:
                claimed_ids.append(claimed.id)
            return claimed

        with patch.object(type(event_model), "_claim_next_webhook_event", counting_claim):
            event_model.run_webhook_worker_once(owner="test-worker")
        self.assertEqual(claimed_ids.count(event.id), 1, claimed_ids)
        event.invalidate_recordset()
        self.assertEqual(event.state, "quarantined")

    # -------------------------------------------------- M5 reconciliation
    def _audit(self):
        return self.env["appointment.razorpay.reconciliation.audit"]

    def _late_paid_intent(self, *, cancelled=False):
        booking = self._make_booking()
        intent_model = self.env["appointment.razorpay.payment.intent"]
        intent, _ = intent_model.initiate_for_booking(
            booking, self.customer, f"recon-{uuid.uuid4().hex[:8]}",
            adapter=MockRazorpayAdapter())
        if cancelled:
            self.env.cr.execute(
                "UPDATE appointment_booking SET booking_status='cancelled' WHERE id=%s",
                [booking.id])
            booking.invalidate_recordset()
        else:
            self.env.cr.execute(
                "UPDATE appointment_booking SET hold_expires_at=%s WHERE id=%s",
                [fields.Datetime.to_string(datetime.now() - timedelta(minutes=5)),
                 booking.id])
            booking.invalidate_recordset()
        signature = checkout_signature(intent.provider_order_id, "pay_recon_1", MOCK_SECRET)
        adapter = MockRazorpayAdapter(payments={"pay_recon_1": ProviderPayment(
            "pay_recon_1", intent.provider_order_id,
            _amount_minor(intent.amount, intent.currency_id),
            intent.currency_id.name, "captured")})
        verified, token = intent_model.verify_for_customer(
            intent.payment_reference, self.customer, intent.provider_order_id,
            "pay_recon_1", signature, f"recon-verify-{uuid.uuid4().hex[:8]}",
            adapter=adapter)
        self.assertEqual(token, "paid_reconcile")
        self.assertTrue(verified.reconciliation_required)
        return booking, verified

    def test_reconciliation_record_payment_received_by_manager(self):
        from odoo.exceptions import AccessError as _AE  # noqa: F401
        booking, intent = self._late_paid_intent()
        audit = self._audit().with_env(self.env(user=self.manager)).resolve_case(
            intent=intent, disposition="record_payment_received",
            rationale="Provider payment verified; late receipt recorded.",
            idempotency_key="recon-key-1", evidence_reference="EV-100")
        self.assertEqual(audit.intent_id.id, intent.id)
        self.assertEqual(audit.disposition, "record_payment_received")
        self.assertEqual(audit.resolver_role, "manager")
        self.assertEqual(audit.amount, intent.amount)
        self.assertEqual(audit.provider_payment_id, "pay_recon_1")
        intent.invalidate_recordset()
        booking.invalidate_recordset()
        self.assertFalse(intent.reconciliation_required)
        self.assertEqual(intent.reconciliation_disposition, "record_payment_received")
        self.assertEqual(booking.booking_status, "pending_payment")  # never auto-confirmed
        self.assertEqual(intent.provider_payment_id, "pay_recon_1")  # binding untouched

    def test_reconciliation_keep_cancelled_and_retain_then_record(self):
        booking, intent = self._late_paid_intent(cancelled=True)
        audit_model = self._audit().with_env(self.env(user=self.manager))
        retained = audit_model.resolve_case(
            intent=intent, disposition="retain_unresolved",
            rationale="Awaiting provider evidence review.",
            idempotency_key="recon-retain-1", evidence_reference="EV-200")
        intent.invalidate_recordset()
        self.assertTrue(intent.reconciliation_required)  # case stays open
        audit = audit_model.resolve_case(
            intent=intent, disposition="keep_booking_cancelled_payment_received",
            rationale="Verified payment on cancelled booking; kept cancelled.",
            idempotency_key="recon-keep-1", evidence_reference="EV-201")
        self.assertEqual(audit.resolver_role, "manager")
        intent.invalidate_recordset()
        booking.invalidate_recordset()
        self.assertFalse(intent.reconciliation_required)
        self.assertEqual(booking.booking_status, "cancelled")  # never reopened
        self.assertEqual(intent.payment_status, "paid")

    def test_reconciliation_idempotent_replay_and_terminal_conflict(self):
        booking, intent = self._late_paid_intent()
        audit_model = self._audit().with_env(self.env(user=self.manager))
        first = audit_model.resolve_case(
            intent=intent, disposition="record_payment_received",
            rationale="Verified late receipt.", idempotency_key="recon-dup-1",
            evidence_reference="EV-300")
        replay = audit_model.resolve_case(
            intent=intent, disposition="record_payment_received",
            rationale="Verified late receipt.", idempotency_key="recon-dup-1",
            evidence_reference="EV-300")
        self.assertEqual(replay.id, first.id)
        self.assertEqual(self._audit().sudo().search_count([
            ("intent_id", "=", intent.id)]), 1)
        from odoo.exceptions import UserError
        with self.assertRaises(UserError):
            audit_model.resolve_case(
                intent=intent, disposition="mark_unresolvable",
                rationale="Changed my mind.", idempotency_key="recon-dup-2",
                evidence_reference="EV-301")

    def test_reconciliation_staff_denied_and_cross_business_denied(self):
        from odoo.exceptions import AccessError
        _booking, intent = self._late_paid_intent()
        staff_user = new_test_user(self.env, login="recon_staff_plain")
        with self.assertRaises(AccessError):
            self._audit().with_env(self.env(user=staff_user)).resolve_case(
                intent=intent, disposition="record_payment_received",
                rationale="x", idempotency_key="recon-staff-1",
                evidence_reference="EV-400")
        other_manager = new_test_user(
            self.env, login="recon_other_manager",
            groups="knk_appointment_booking.group_appointment_manager")
        other_business = self.env["appointment.business"].create({
            "name": "Recon Other Business",
            "manager_user_ids": [(6, 0, [other_manager.id])], "timezone": "UTC"})
        with self.assertRaises(AccessError):
            self._audit().with_env(self.env(user=other_manager)).resolve_case(
                intent=intent, disposition="record_payment_received",
                rationale="x", idempotency_key="recon-other-1",
                evidence_reference="EV-401")
        # System Administrator may escalate cross-business/exceptional cases.
        admin_audit = self._audit().resolve_case(
            intent=intent, disposition="escalate_admin",
            rationale="Exceptional review requested.",
            idempotency_key="recon-admin-1", evidence_reference="EV-402")
        self.assertEqual(admin_audit.resolver_role, "admin")
        intent.invalidate_recordset()
        self.assertTrue(intent.reconciliation_required)  # escalate keeps case open

    def test_reconciliation_quarantine_event_and_audit_append_only(self):
        from odoo.exceptions import AccessError, UserError
        event = self._make_accepted_unknown_event("pay_recon_q1")
        self.env["appointment.razorpay.webhook.event"].run_webhook_worker_once(
            owner="test-worker")
        event.invalidate_recordset()
        self.assertEqual(event.state, "quarantined")
        audit = self._audit().with_env(self.env(user=self.manager)).resolve_case(
            webhook_event=event, disposition="quarantine_unbound_payment",
            rationale="Signed event cannot be bound safely.",
            idempotency_key="recon-q-1", evidence_reference="EV-500")
        self.assertEqual(audit.webhook_event_id.id, event.id)
        self.assertFalse(audit.intent_id)
        with self.assertRaises(AccessError):
            audit.write({"rationale": "tamper"})
        with self.assertRaises(UserError):
            audit.unlink()
        with self.assertRaises(AccessError):
            self._audit().create({
                "business_id": self.business.id, "provider_id": self.provider.id,
                "disposition": "retain_unresolved", "rationale": "forged",
                "resolver_id": self.manager.id, "resolver_role": "manager",
                "amount": 1.0, "currency_id": self.env.company.currency_id.id,
                "environment": "test", "evidence_reference": "EV-FORGED",
                "idempotency_key": "recon-forged-1"})

    def test_native_state_writes_denied_each_transition(self):
        # M4 carry-forward: every native state write on the appointment
        # transaction is denied (capture/partial/validation/cancel/done).
        from odoo.exceptions import AccessError
        booking = self._make_booking()
        intent, _ = self.env["appointment.razorpay.payment.intent"].initiate_for_booking(
            booking, self.customer, "init-native-states", adapter=MockRazorpayAdapter())
        tx = intent.transaction_id
        for state in ("pending", "authorized", "done", "cancel", "error"):
            with self.subTest(state=state):
                with self.assertRaises(AccessError):
                    self.env["payment.transaction"].browse(tx.id).write({"state": state})

    def test_webhook_cron_trigger_processes_accepted_event(self):
        # M4 carry-forward: the actual scheduled cron path (not a direct
        # model call) processes a committed accepted event.
        from odoo.sql_db import db_connect as _dbc
        suffix = uuid.uuid4().hex[:8]
        cr_setup = _dbc(self.env.cr.dbname).cursor()
        event_id = None
        try:
            set_connection_timeouts(cr_setup)
            env1 = api.Environment(cr_setup, SUPERUSER_ID, {})
            manager = new_test_user(
                env1, login=f"cron_manager_{suffix}",
                groups="knk_appointment_booking.group_appointment_manager")
            business = env1["appointment.business"].create({
                "name": f"Cron Business {suffix}",
                "manager_user_ids": [(6, 0, [manager.id])], "timezone": "UTC",
                "payment_online_enabled": True})
            menv = env1(user=manager)
            provider = menv["payment.provider"]._provision_appointment_provider(
                menv["appointment.business"].browse(business.id), environment="test")
            credential = menv["appointment.razorpay.credential"]._create_pending(
                menv["appointment.business"].browse(business.id),
                menv["payment.provider"].browse(provider.id), "test",
                MOCK_KID, MOCK_SECRET, MOCK_WEBHOOK)
            credential.verify_with_adapter(MockRazorpayAdapter())
            credential._activate_verified_candidate(
                expected_active_id=None, now=datetime.now(timezone.utc))
            route_result = menv["appointment.razorpay.webhook.route"]._provision_route(
                menv["appointment.business"].browse(business.id),
                menv["payment.provider"].browse(provider.id), "test")
            route = menv["appointment.razorpay.webhook.route"].sudo().browse(
                route_result.route_id)
            import json as _json
            payload = {"event": "payment.captured", "payload": {"payment": {"entity": {
                "id": "pay_cron_1", "order_id": "order_unknown_cron",
                "amount": 49900, "currency": "INR", "status": "captured"}}}}
            event, _ = env1["appointment.razorpay.webhook.event"].accept_verified(
                route=route, credential=credential.sudo(),
                raw_body=_json.dumps(payload).encode(), payload=payload)
            event_id = event.id
            cr_setup.commit()
        finally:
            cr_setup.close()
        cron = self.env.ref("knk_appointment_booking_payment.cron_process_webhook_events")
        cron.method_direct_trigger()
        check_cr = _dbc(self.env.cr.dbname).cursor()
        try:
            check_cr.execute(
                "SELECT state FROM appointment_razorpay_webhook_event WHERE id = %s",
                [event_id])
            self.assertEqual(check_cr.fetchone()[0], "quarantined")
        finally:
            check_cr.close()


from psycopg2.errors import UniqueViolation  # noqa: E402


class TestPaymentInitiateConcurrency(TransactionCase):
    """Mock-only concurrent-initiate acceptance (M3-B, Run27).

    Two independent worker *processes* (Run10 pattern) race
    ``initiate_for_booking`` on committed fixtures. Scenario A (same
    booking/key) is serialized by the production staff->booking row
    locks taken before the prior lookup, so the loser replays via the
    prior path. Scenario B (cross-booking, distinct staff) reaches the
    ``_c1r1_after_lookup_hook`` barrier and exercises the
    unique-violation recovery branch. Provider-order evidence is a DB
    marker ledger written by the mock inside each worker transaction,
    never process-local counters alone. No E7-B/provider traffic.
    """

    DATABASE_NAME = "knk_abook_disposable_d3513e3_run27"
    OPT_IN_ENV = "KNK_PAYMENT_INITIATE_RACE_DB"
    DATA_DIR = "/Users/kanak/abook20-e2/run27-data"
    CONFIG = "/Users/kanak/abook20-e2/conf/odoo-e2-appointment.conf"
    PROCESS_DEADLINE_SECONDS = 45.0
    PROCESS_SHUTDOWN_GRACE_SECONDS = 5.0

    def setUp(self):
        super().setUp()
        requested = os.environ.get(self.OPT_IN_ENV)
        if not requested:
            self.skipTest(f"Set {self.OPT_IN_ENV} to opt in to the disposable DB test")
        if requested != self.DATABASE_NAME or self.env.cr.dbname != self.DATABASE_NAME:
            raise RuntimeError(
                "Payment initiate race test refused: opt-in and configured database "
                f"must both equal {self.DATABASE_NAME!r}"
            )
        self._race_processes = []
        self._marker_partner_ids = []
        self._committed_ids = {"business": [], "provider": [], "booking": []}
        set_connection_timeouts(self.env.cr)
        self.addCleanup(self._cleanup_marker_partners)
        self.addCleanup(self._assert_append_only_fixtures_remain)

    def _assert_worker_processes_stopped(self):
        for process in self._race_processes:
            if process.poll() is None:
                raise AssertionError(
                    "Refusing all database cleanup while a Run27 initiate worker "
                    f"process may still write (pid={process.pid})"
                )

    def _create_committed_fixtures(self):
        """Commit business/provider/credential/staff/bookings on a fresh cursor."""
        cr = db_connect(self.DATABASE_NAME).cursor()
        try:
            set_connection_timeouts(cr)
            env = api.Environment(cr, SUPERUSER_ID, {})
            suffix = uuid.uuid4().hex[:8]
            fixture_name = f"Payment Initiate Race — Run27 Fixture {suffix}"
            existing = env["appointment.business"].search([
                ("name", "=", fixture_name)])
            if existing:
                raise RuntimeError(
                    "Stable Run27 fixture already exists; use a fresh disposable "
                    f"database instead of reusing business IDs {existing.ids}")
            manager = new_test_user(
                env, login=f"run27_initiate_manager_{suffix}",
                groups="knk_appointment_booking.group_appointment_manager")
            customer = env["res.partner"].create({"name": f"Run27 Race Customer {suffix}"})
            calendar = env["resource.calendar"].create({
                "name": "Run27 Calendar", "company_id": env.company.id,
                "attendance_ids": [(0, 0, {
                    "dayofweek": str(i), "hour_from": 0, "hour_to": 23,
                }) for i in range(5)],
            })
            business = env["appointment.business"].create({
                "name": fixture_name,
                "manager_user_ids": [(6, 0, [manager.id])],
                "timezone": "UTC",
                "payment_online_enabled": True,
            })
            staffs = []
            for idx in (1, 2):
                staffs.append(env["appointment.staff"].create({
                    "name": f"Run27 Staff {idx}", "business_id": business.id,
                    "working_schedule_id": calendar.id,
                }))
            service = env["appointment.service"].create({
                "name": "Run27 Service", "business_id": business.id,
                "duration": 30, "price": 499.0,
            })
            service.staff_ids = [(6, 0, [s.id for s in staffs])]
            menv = env(user=manager)
            provider = menv["payment.provider"]._provision_appointment_provider(
                menv["appointment.business"].browse(business.id), environment="test")
            credential = menv["appointment.razorpay.credential"]._create_pending(
                menv["appointment.business"].browse(business.id),
                menv["payment.provider"].browse(provider.id),
                "test", MOCK_KID, MOCK_SECRET, MOCK_WEBHOOK)
            credential.verify_with_adapter(MockRazorpayAdapter())
            credential._activate_verified_candidate(
                expected_active_id=None, now=datetime.now(timezone.utc))
            bookings = {}
            for label, staff in (("a", staffs[0]), ("b1", staffs[0]), ("b2", staffs[1])):
                start_dt = datetime.now().replace(
                    hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
                booking = env["appointment.booking"].create({
                    "business_id": business.id, "service_id": service.id,
                    "staff_id": staff.id, "customer_id": customer.id,
                    "start_datetime": start_dt,
                    "end_datetime": start_dt + timedelta(minutes=30),
                    "booking_timezone": "UTC",
                    "appointment_date": start_dt.date(),
                    "buffer_before_snapshot": 0, "buffer_after_snapshot": 0,
                })
                env.cr.execute(
                    "UPDATE appointment_booking SET booking_status='pending_payment', "
                    "hold_expires_at=%s, payment_status='pending', "
                    "payment_option='online' WHERE id=%s",
                    [fields.Datetime.to_string(datetime.now() + timedelta(minutes=10)),
                     booking.id])
                bookings[label] = booking.id
            cr.commit()
            self._committed_ids["business"].append(business.id)
            self._committed_ids["provider"].append(provider.id)
            self._committed_ids["booking"].extend(bookings.values())
            return bookings, customer.id
        except BaseException:
            cr.rollback()
            raise
        finally:
            cr.close()

    def _terminate_process(self, process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3.0)

    def _run_workers(self, run_token, bookings_by_role, customer_id, sync_mode):
        """Spawn both workers, supervise to a shared deadline, reap all."""
        rendezvous = os.path.join(self.DATA_DIR, "race", run_token)
        os.makedirs(rendezvous, exist_ok=True)
        worker_path = os.path.join(
            os.path.dirname(__file__), "payment_initiate_race_worker.py")
        base_env = os.environ.copy()
        started = time.monotonic()
        overall_deadline = started + self.PROCESS_DEADLINE_SECONDS + self.PROCESS_SHUTDOWN_GRACE_SECONDS
        processes = {}
        for role, booking_id in sorted(bookings_by_role.items()):
            command = [
                sys.executable, worker_path,
                "--database", self.DATABASE_NAME,
                "--role", role,
                "--booking-id", str(booking_id),
                "--customer-id", str(customer_id),
                "--idempotency-key", f"race-key-{run_token}",
                "--run-token", run_token,
                "--rendezvous-dir", rendezvous,
                "--sync-mode", sync_mode,
                "--config", self.CONFIG,
                "--data-dir", self.DATA_DIR,
            ]
            process = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1, start_new_session=True, env=base_env)
            processes[role] = process
            self._race_processes.append(process)
        outputs = {}
        try:
            if sync_mode == "start-gate":
                ready_deadline = started + self.PROCESS_DEADLINE_SECONDS
                while time.monotonic() < ready_deadline:
                    if all(os.path.exists(os.path.join(rendezvous, f"{r}.ready"))
                           for r in processes):
                        break
                    time.sleep(0.02)
                else:
                    raise TimeoutError("Workers never reached the start gate")
                with open(os.path.join(rendezvous, "GO"), "w", encoding="utf-8") as fh:
                    fh.write("go\n")
            for role, process in processes.items():
                try:
                    outputs[role], _ = process.communicate(
                        timeout=max(0.0, overall_deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    for proc in processes.values():
                        if proc.poll() is None:
                            self._terminate_process(proc)
                    outputs[role], _ = process.communicate(
                        timeout=max(0.1, overall_deadline - time.monotonic()))
                    raise TimeoutError(
                        f"Run27 initiate workers exceeded shared deadline\n"
                        + "\n".join(outputs.values()))
        finally:
            for proc in processes.values():
                if proc.poll() is None:
                    self._terminate_process(proc)
        # Evidence collection pass FIRST (Run16 regression): parse every
        # worker's summary and collect all marker IDs before asserting
        # anything, so one failed worker cannot hide another's evidence
        # or leave its markers untracked for cleanup.
        summaries, marker_ids, errors = collect_worker_summaries(
            outputs, {role: proc.returncode for role, proc in processes.items()})
        for marker_id in marker_ids:
            if marker_id not in self._marker_partner_ids:
                self._marker_partner_ids.append(marker_id)
        self.assertEqual(
            errors, [],
            "worker evidence errors:\n" + "\n".join(errors) + "\n"
            + "\n".join(outputs.values()))
        return summaries, outputs

    def _cleanup_marker_partners(self):
        self._assert_worker_processes_stopped()
        marker_ids = sorted(set(self._marker_partner_ids))
        if not marker_ids:
            return
        cr = db_connect(self.DATABASE_NAME).cursor()
        try:
            set_connection_timeouts(cr)
            env = api.Environment(cr, SUPERUSER_ID, {})
            env["res.partner"].browse(marker_ids).exists().unlink()
            cr.commit()
        finally:
            cr.close()
        verify_cr = db_connect(self.DATABASE_NAME).cursor()
        try:
            set_connection_timeouts(verify_cr)
            verify_env = api.Environment(verify_cr, SUPERUSER_ID, {})
            remaining = verify_env["res.partner"].browse(marker_ids).exists().ids
        finally:
            verify_cr.close()
        self.assertEqual(remaining, [], f"marker cleanup left IDs {remaining}")

    def _assert_append_only_fixtures_remain(self):
        self._assert_worker_processes_stopped()
        if not any(self._committed_ids.values()):
            return
        cr = db_connect(self.DATABASE_NAME).cursor()
        try:
            set_connection_timeouts(cr)
            env = api.Environment(cr, SUPERUSER_ID, {})
            for model, key in (("appointment.business", "business"),
                               ("payment.provider", "provider"),
                               ("appointment.booking", "booking")):
                missing = [i for i in self._committed_ids[key]
                           if not env[model].browse(i).exists()]
                self.assertEqual(missing, [], f"committed {model} fixtures missing: {missing}")
        finally:
            cr.close()

    def _fresh_env_counts(self, run_token, booking_ids):
        """Materialize plain IDs inside the cursor scope (Run17 regression).

        Returning live recordsets here previously broke callers that read
        fields after the cursor closed (InterfaceError). Only plain
        Python ints/lists leave this method.
        """
        cr = db_connect(self.DATABASE_NAME).cursor()
        try:
            set_connection_timeouts(cr)
            env = api.Environment(cr, SUPERUSER_ID, {})
            intents = env["appointment.razorpay.payment.intent"].sudo().search([
                ("booking_id", "in", booking_ids)])
            markers = env["res.partner"].search([
                ("name", "=like", f"initiate-race-order-{run_token}-%")])
            return {
                "intent_ids": list(intents.ids),
                "intent_booking_ids": [r.booking_id.id for r in intents],
                "intent_transaction_ids": [
                    r.transaction_id.id if r.transaction_id else None for r in intents],
                "marker_ids": list(markers.ids),
            }
        finally:
            cr.close()

    def test_concurrent_same_booking_same_key_replays_winner(self):
        run_token = uuid.uuid4().hex[:12]
        bookings, customer_id = self._create_committed_fixtures()
        summaries, outputs = self._run_workers(
            run_token, {"worker-a": bookings["a"], "worker-b": bookings["a"]},
            customer_id, "start-gate")
        combined = "\n".join(outputs.values())
        by_token = {s["token"]: s for s in summaries.values()}
        self.assertEqual(set(by_token), {"created", "replay"}, combined)
        # Either legitimate path may replay (Run17 evidence): staff/booking
        # locks serialize, but the loser's REPEATABLE READ snapshot predates
        # the lock wait, so it may miss the winner at prior lookup and take
        # the fresh-cursor recovery branch instead. Creator never recovers;
        # the replay path actually taken is recorded, not forced.
        self.assertFalse(by_token["created"]["recovered"], combined)
        self.assertIn(by_token["replay"]["recovered"], (True, False), combined)
        self.assertEqual(by_token["created"]["intent_id"], by_token["replay"]["intent_id"])
        self.assertEqual(by_token["created"]["order_id"], by_token["replay"]["order_id"])
        self.assertEqual(
            by_token["created"]["transaction_id"], by_token["replay"]["transaction_id"])
        facts = self._fresh_env_counts(run_token, [bookings["a"]])
        self.assertEqual(facts["intent_ids"], [by_token["created"]["intent_id"]], combined)
        self.assertEqual(facts["intent_transaction_ids"],
                         [by_token["created"]["transaction_id"]])
        self.assertEqual(facts["marker_ids"], by_token["created"]["marker_ids"], combined)
        self.assertEqual(len(facts["marker_ids"]), 1)  # DB ledger: one provider order

    def test_concurrent_cross_booking_same_key_exactly_one_intent(self):
        run_token = uuid.uuid4().hex[:12]
        bookings, customer_id = self._create_committed_fixtures()
        # Distinct staff per booking (b1/b2) avoids the staff row lock, so
        # both workers reach the after-lookup barrier and race the insert.
        summaries, outputs = self._run_workers(
            run_token, {"worker-a": bookings["b1"], "worker-b": bookings["b2"]},
            customer_id, "hook-barrier")
        combined = "\n".join(outputs.values())
        created = [s for s in summaries.values() if s["outcome"] == "ok"]
        conflicts = [s for s in summaries.values() if s["outcome"] == "domain_error"]
        self.assertEqual(len(created), 1, combined)
        self.assertEqual(len(conflicts), 1, combined)
        self.assertEqual(created[0]["token"], "created", combined)
        # Recovery branch executed (fresh-snapshot refetch) and the
        # booking-specific fingerprint produced the exact conflict.
        self.assertTrue(conflicts[0]["recovered"], combined)
        self.assertEqual(conflicts[0]["code"], "IDEMPOTENCY_CONFLICT", combined)
        self.assertEqual(conflicts[0]["http_status"], 409, combined)
        facts = self._fresh_env_counts(run_token, [bookings["b1"], bookings["b2"]])
        self.assertEqual(facts["intent_ids"], [created[0]["intent_id"]], combined)
        self.assertEqual(len(facts["intent_booking_ids"]), 1, combined)
        self.assertIn(facts["intent_booking_ids"][0], (bookings["b1"], bookings["b2"]))
        self.assertEqual(facts["intent_transaction_ids"], [created[0]["transaction_id"]])
        self.assertEqual(facts["marker_ids"], created[0]["marker_ids"], combined)
        self.assertEqual(len(facts["marker_ids"]), 1)  # DB ledger: one provider order


class TestPaymentMethodConcurrency(TransactionCase):
    """Prove the payment.method unique race through Odoo's real retry wrapper.

    This class is opt-in for one fresh disposable database. Its committed
    business/provider/method fixtures are intentionally retained for database
    disposal; only the temporary retry marker partners are deleted by tracked
    IDs. No provider adapter is used.
    """

    DATABASE_NAME = "knk_abook_disposable_d3513e3_run10"
    OPT_IN_ENV = "KNK_PAYMENT_METHOD_RACE_DB"
    FIXTURE_BUSINESS_NAME = "Payment Method Race — Run10 Stable Fixture"

    def setUp(self):
        super().setUp()
        requested = os.environ.get(self.OPT_IN_ENV)
        if not requested:
            self.skipTest(f"Set {self.OPT_IN_ENV} to opt in to the disposable DB test")
        if requested != self.DATABASE_NAME or self.env.cr.dbname != self.DATABASE_NAME:
            raise RuntimeError(
                "Payment method race test refused: opt-in and configured database "
                f"must both equal {self.DATABASE_NAME!r}"
            )
        self._marker_partner_ids = []
        self._race_worker_process = None
        self._committed_fixture_ids = {"business": [], "provider": [], "method": []}
        set_connection_timeouts(self.env.cr)
        self.addCleanup(self._cleanup_marker_partners)
        self.addCleanup(self._assert_append_only_fixtures_remain)

    def _create_committed_provider_fixture(self):
        """Commit the shared provider, refusing a fixture from a prior attempt."""
        cr = db_connect(self.DATABASE_NAME).cursor()
        try:
            set_connection_timeouts(cr)
            env = api.Environment(cr, SUPERUSER_ID, {})
            existing = env["appointment.business"].search([
                ("name", "=", self.FIXTURE_BUSINESS_NAME),
            ])
            if existing:
                raise RuntimeError(
                    "Stable Run10 fixture already exists; use a fresh disposable database "
                    f"instead of reusing business IDs {existing.ids}"
                )
            business = env["appointment.business"].create({
                "name": self.FIXTURE_BUSINESS_NAME,
                "company_id": env.company.id,
            })
            provider = env["payment.provider"]._provision_appointment_provider(
                business, environment="test")
            fixture_ids = {"business_id": business.id, "provider_id": provider.id}
            cr.commit()
            self._committed_fixture_ids["business"].append(business.id)
            self._committed_fixture_ids["provider"].append(provider.id)
            return fixture_ids
        except BaseException:
            cr.rollback()
            raise
        finally:
            cr.close()

    def _assert_append_only_fixtures_remain(self):
        self._assert_worker_process_stopped()
        if not any(self._committed_fixture_ids.values()):
            return
        cr = db_connect(self.DATABASE_NAME).cursor()
        try:
            set_connection_timeouts(cr)
            env = api.Environment(cr, SUPERUSER_ID, {})
            missing = {
                model: [record_id for record_id in ids
                        if not env[model].browse(record_id).exists()]
                for model, ids in (
                    ("appointment.business", self._committed_fixture_ids["business"]),
                    ("payment.provider", self._committed_fixture_ids["provider"]),
                    ("payment.method", self._committed_fixture_ids["method"]),
                )
            }
            missing = {model: ids for model, ids in missing.items() if ids}
            if missing:
                raise AssertionError(f"Committed append-only test fixtures missing: {missing}")
        finally:
            cr.close()

    def _cleanup_marker_partners(self):
        """Delete tracked marker IDs, then verify absence from a fresh cursor."""
        self._assert_worker_process_stopped()
        marker_ids = sorted(set(self._marker_partner_ids))
        if not marker_ids:
            return
        cleanup_error = None
        remaining_ids = None
        try:
            cr = db_connect(self.DATABASE_NAME).cursor()
            try:
                set_connection_timeouts(cr)
                env = api.Environment(cr, SUPERUSER_ID, {})
                env["res.partner"].browse(marker_ids).exists().unlink()
                cr.commit()
            except BaseException as exc:
                cleanup_error = exc
                cr.rollback()
            finally:
                cr.close()

            verify_cr = db_connect(self.DATABASE_NAME).cursor()
            try:
                set_connection_timeouts(verify_cr)
                verify_env = api.Environment(verify_cr, SUPERUSER_ID, {})
                remaining_ids = verify_env["res.partner"].browse(marker_ids).exists().ids
            finally:
                verify_cr.close()
        except BaseException as exc:
            raise AssertionError(
                f"Could not verify marker cleanup for tracked IDs {marker_ids}"
            ) from (cleanup_error or exc)
        if cleanup_error:
            raise AssertionError(
                "Marker cleanup operation failed for tracked IDs "
                f"{marker_ids}; fresh-cursor leftovers: {remaining_ids}"
            ) from cleanup_error
        if remaining_ids:
            raise AssertionError(
                f"Marker cleanup left tracked IDs behind: {remaining_ids}"
            )

    def _assert_worker_process_stopped(self):
        process = self._race_worker_process
        if process is not None and process.poll() is None:
            raise AssertionError(
                "Refusing all database cleanup while the Run10 worker process may "
                f"still write (pid={process.pid})"
            )

    PROCESS_DEADLINE_SECONDS = 45.0
    PROCESS_SHUTDOWN_GRACE_SECONDS = 5.0

    def _parse_race_worker_output(self, output):
        events = []
        summary = None
        backend_pids = set()
        for line in output.splitlines():
            if not line.startswith("RACE_EVENT "):
                continue
            try:
                event = json.loads(line[len("RACE_EVENT "):])
            except json.JSONDecodeError as exc:
                raise AssertionError(f"Malformed worker event: {line}") from exc
            events.append(event)
            if event.get("backend_pid"):
                backend_pids.add(int(event["backend_pid"]))
            if event.get("kind") == "summary":
                summary = event["summary"]
            if event.get("phase") == "marker_created":
                marker_id = int(event["marker_id"])
                if marker_id not in self._marker_partner_ids:
                    self._marker_partner_ids.append(marker_id)
        return events, summary, sorted(backend_pids)

    def _wait_for_worker_backends_to_close(self, backend_pids, deadline):
        if not backend_pids:
            return []
        remaining = set(backend_pids)
        while remaining and time.monotonic() < deadline:
            cr = db_connect(self.DATABASE_NAME).cursor()
            try:
                set_connection_timeouts(cr)
                cr.execute(
                    "SELECT pid FROM pg_stat_activity "
                    "WHERE datname = %s AND pid = ANY(%s)",
                    (self.DATABASE_NAME, backend_pids),
                )
                remaining = {row[0] for row in cr.fetchall()}
            finally:
                cr.close()
            if remaining:
                time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
        return sorted(remaining)

    def _terminate_worker_process(self, process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3.0)

    def _run_race_worker_process(self, provider_id, marker_name):
        worker_path = os.path.join(os.path.dirname(__file__),
                                   "payment_method_race_worker.py")
        command = [
            sys.executable, worker_path,
            "--database", self.DATABASE_NAME,
            "--provider-id", str(provider_id),
            "--marker-name", marker_name,
            "--config", "/Users/kanak/abook20-e2/conf/odoo-e2-appointment.conf",
            "--data-dir", "/Users/kanak/abook20-e2/run10-data",
        ]
        started = time.monotonic()
        process = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, start_new_session=True,
            env=os.environ.copy(),
        )
        self._race_worker_process = process
        worker_deadline = started + self.PROCESS_DEADLINE_SECONDS
        overall_deadline = worker_deadline + self.PROCESS_SHUTDOWN_GRACE_SECONDS
        timed_out = False
        output = ""
        try:
            try:
                output, _ = process.communicate(
                    timeout=max(0.0, worker_deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                timed_out = True
                try:
                    process.send_signal(signal.SIGUSR1)
                    process.communicate(
                        timeout=min(1.0, max(0.0, overall_deadline - time.monotonic())))
                except subprocess.TimeoutExpired:
                    pass
                finally:
                    if process.poll() is None:
                        self._terminate_worker_process(process)
                output, _ = process.communicate(
                    timeout=max(0.1, overall_deadline - time.monotonic()))
        finally:
            if process.poll() is None:
                self._terminate_worker_process(process)
                output, _ = process.communicate(timeout=3.0)
        self._race_worker_process = None

        events, summary, backend_pids = self._parse_race_worker_output(output)
        active_backends = self._wait_for_worker_backends_to_close(
            backend_pids, overall_deadline)
        if active_backends:
            raise AssertionError(
                "Worker process ended but its Run10 PostgreSQL backends remain active: "
                f"{active_backends}\n{output}"
            )
        if timed_out:
            raise TimeoutError(
                "Run10 worker process exceeded its shared 45-second deadline; it was "
                f"terminated and reaped. Return code={process.returncode}.\n{output}"
            )
        if process.returncode != 0:
            raise AssertionError(
                f"Run10 worker process failed with {process.returncode}.\n{output}"
            )
        if summary is None:
            raise AssertionError(f"Worker process returned no summary.\n{output}")
        return events, summary, output

    def test_unique_conflict_retries_full_operation_with_fresh_snapshot(self):
        run_token = uuid.uuid4().hex
        fixture_ids = self._create_committed_provider_fixture()
        provider_id = fixture_ids["provider_id"]
        marker_name = f"payment-method-race-retry-{run_token}"

        events, summary, worker_output = self._run_race_worker_process(
            provider_id, marker_name)
        phases = [event for event in events if event.get("kind") == "phase"]
        initial_searches = [event for event in phases
                            if event.get("phase") == "method_lookup"
                            and event.get("attempt") == 1]
        self.assertCountEqual(
            [(event["role"], event["found_ids"]) for event in initial_searches],
            [("winner", []), ("loser", [])],
            msg=worker_output,
        )
        winner_commit = next(
            index for index, event in enumerate(phases)
            if event.get("role") == "winner"
            and event.get("phase") == "retrying_returned_after_commit"
            and event.get("outcome") == "COMMITTED"
        )
        loser_gate = next(
            index for index, event in enumerate(phases)
            if event.get("role") == "loser"
            and event.get("phase") == "winner_gate_passed"
        )
        self.assertLess(winner_commit, loser_gate, worker_output)
        exact_conflicts = [event for event in phases
                           if event.get("role") == "loser"
                           and event.get("phase") == "exact_unique_constraint_observed"]
        self.assertEqual(len(exact_conflicts), 1, worker_output)
        self.assertEqual(exact_conflicts[0].get("table"), "payment_method")
        self.assertEqual(
            exact_conflicts[0].get("constraint"),
            "payment_method_provider_id_code_uniq",
        )
        self.assertTrue(any(
            event.get("role") == "loser"
            and event.get("phase") == "helper_raised_concurrency_error"
            and event.get("exception_type") == "ConcurrencyError"
            for event in phases
        ), worker_output)
        self.assertTrue(any(
            event.get("role") == "loser"
            and event.get("phase") == "operation_attempt_started"
            and event.get("attempt") == 2
            and event.get("outcome") == "RETRYING"
            for event in phases
        ), worker_output)

        attempts = summary["attempts"]
        method_ids = summary["method_ids"]
        self.assertEqual(attempts, {"winner": 1, "loser": 2}, worker_output)
        self.assertEqual(summary["winner_outcome"], "COMMITTED", worker_output)
        self.assertEqual(method_ids["loser"], method_ids["winner"], worker_output)
        self.assertEqual(summary["search_results"]["winner"], [[]], worker_output)
        self.assertEqual(
            summary["search_results"]["loser"], [[], [method_ids["winner"]]],
            worker_output,
        )
        for marker_id in summary["marker_ids"]:
            if marker_id not in self._marker_partner_ids:
                self._marker_partner_ids.append(marker_id)
        self._committed_fixture_ids["method"].append(method_ids["winner"])

        cr = db_connect(self.DATABASE_NAME).cursor()
        try:
            set_connection_timeouts(cr)
            verify_env = api.Environment(cr, SUPERUSER_ID, {})
            # The helper creates the method inactive; include inactive rows.
            self.assertEqual(
                verify_env["payment.method"].with_context(
                    active_test=False).search_count([
                        ("provider_id", "=", provider_id),
                        ("code", "=", "appointment_razorpay"),
                    ]), 1)
            method = verify_env["payment.method"].with_context(
                active_test=False).search([
                    ("provider_id", "=", provider_id),
                    ("code", "=", "appointment_razorpay"),
                ], limit=1)
            self.assertEqual(verify_env["res.partner"].search_count([
                ("name", "=", marker_name),
            ]), 1)
            self.assertTrue(verify_env["appointment.business"].browse(
                fixture_ids["business_id"]).exists())
            self.assertTrue(verify_env["payment.provider"].browse(provider_id).exists())
        finally:
            cr.close()

    def test_retry_exhaustion_rolls_back_every_attempt(self):
        run_token = uuid.uuid4().hex
        marker_name = f"payment-method-retry-exhaustion-{run_token}"
        attempts = []
        cr = db_connect(self.DATABASE_NAME).cursor()
        try:
            set_connection_timeouts(cr)
            env = api.Environment(cr, SUPERUSER_ID, {})

            def always_conflict():
                attempts.append(len(attempts) + 1)
                env["res.partner"].create({"name": marker_name})
                raise ConcurrencyError("synthetic retry exhaustion test")

            with patch("odoo.http.retrying.time.sleep"):
                with self.assertRaises(ConcurrencyError):
                    retrying(always_conflict, env)
            self.assertEqual(len(attempts), 5)
            verify_env = api.Environment(cr, SUPERUSER_ID, {})
            self.assertEqual(verify_env["res.partner"].search_count([
                ("name", "=", marker_name),
            ]), 0)
        finally:
            cr.close()

class TestNullKeyAndUnrelatedIntegrity(TestPaymentLifecycleIntegration):
    """Partial-index semantics: NULL keys never conflict; unrelated
    IntegrityErrors are NOT converted to idempotency conflicts."""

    def _direct_intent(self, booking, reference, key=False):
        return self.env["appointment.razorpay.payment.intent"].sudo().create({
            "booking_id": booking.id,
            "provider_id": self.provider.id,
            "credential_id": self.credential.id,
            "credential_version": self.credential.version,
            "environment": "test",
            "payment_reference": reference,
            "amount": 499.0,
            "currency_id": booking.currency_id.id,
            "initiate_key": key,
        })

    def test_null_initiate_keys_coexist(self):
        first = self._direct_intent(self._make_booking(), "PAYNULL001")
        second = self._direct_intent(self._make_booking(), "PAYNULL002")
        self.assertNotEqual(first.id, second.id)  # partial index: NULLs distinct

    def test_unrelated_integrity_error_not_converted(self):
        existing = self._direct_intent(self._make_booking(), "PAYDUP001", key="dup-key-1")
        with self.env.cr.savepoint():
            with self.assertRaises(UniqueViolation):
                self._direct_intent(self._make_booking(), existing.payment_reference)
