"""Durable appointment payment intents and webhook events (M3 lifecycle).

One active intent per booking; stable payment_reference assigned at
persistence; provider payment binding is immutable (global unique index).
Payment truth changes only through the dedicated booking transition in the
main module after signature + provider verification under the approved
lock order (staff -> booking -> payment transaction). Late/cancelled
success is recorded as paid with reconciliation_required and never
auto-confirms, reopens, reclaims or rebinds.
"""

import hashlib
import json
import logging
import uuid
from datetime import timezone

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from psycopg2.errors import UniqueViolation

from ..services.payment_lifecycle import (
    ACTIVE_INTENT_STATES,
    classify_verification,
    decide_initiate,
    new_intent_payment_available,
    replay_token_for_state,
    request_fingerprint,
    RECONCILIATION_DISPOSITIONS,
    RECONCILIATION_TERMINAL_DISPOSITIONS,
    reconciliation_eligible,
    success_disposition,
    WEBHOOK_LEASE_SECONDS,
    WEBHOOK_MAX_ATTEMPTS,
    webhook_ack_decision,
    webhook_dedup_key,
    webhook_retry_delay_seconds,
)
from ..services.provider_adapter import (
    ProviderRejected,
    ProviderTimeout,
    ProviderUnavailable,
    get_default_adapter,
    verify_checkout_signature,
    verify_webhook_signature,
)
from ..services.routing import digest_route_token

_logger = logging.getLogger(__name__)
PROVIDER_CODE = "appointment_razorpay"

INTENT_STATES = [
    ("intent_persisted", "Intent Persisted"),
    ("dispatch_not_started", "Dispatch Not Started"),
    ("provider_request_in_progress", "Provider Request In Progress"),
    ("outcome_unknown", "Outcome Unknown"),
    ("provider_order_bound", "Provider Order Bound"),
    ("known_failed_no_order", "Known Failed (No Order)"),
]
PAYMENT_STATUSES = [
    ("unpaid", "Unpaid"), ("pending", "Pending"),
    ("paid", "Paid"), ("failed", "Failed"),
]


class PaymentDomainError(Exception):
    """Customer-facing payment error with a frozen stable code."""

    def __init__(self, code, message, http_status=422, retry_after=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.retry_after = retry_after


class _RecoveryReplayIntent:
    """Minimal DTO-compatible view of a winner invisible to the RR cursor."""

    def __init__(self, values):
        self.id = values["id"]
        self.state = values["state"]
        self._values = values

    def to_payment_dto(self):
        return _payment_intent_dto(self._values)


def _payment_intent_dto(values):
    """Build the frozen customer-safe Payment DTO from ORM or SQL values."""
    hold = fields.Datetime.to_datetime(values["hold_expires_at"]) \
        if values["hold_expires_at"] else None
    now = fields.Datetime.to_datetime(fields.Datetime.now())
    return {
        "payment_reference": values["payment_reference"],
        "booking_id": values["booking_id"],
        "booking_number": values["booking_number"] or False,
        "provider": PROVIDER_CODE,
        "amount": f"{values['amount']:.2f}",
        "currency": values["currency"] or "",
        "payment_status": values["payment_status"],
        "intent_state": values["state"],
        "provider_order_id": values["provider_order_id"] or None,
        "provider_key_id": values["provider_key_id"] or None,
        "hold_active": bool(hold and hold > now),
        "hold_expires_at": hold.strftime("%Y-%m-%dT%H:%M:%SZ") if hold else None,
        "reconciliation_required": bool(values["reconciliation_required"]),
        "created_at": values["create_date"].strftime("%Y-%m-%dT%H:%M:%SZ")
        if values["create_date"] else None,
        "updated_at": values["write_date"].strftime("%Y-%m-%dT%H:%M:%SZ")
        if values["write_date"] else None,
    }


def _amount_minor(amount, currency):
    places = getattr(currency, "decimal_places", 2) if currency else 2
    try:
        places = int(places)
    except (TypeError, ValueError):
        places = 2
    return int(round(amount * (10 ** places)))


def _lock_row(env, table, record_id):
    if record_id:
        env.cr.execute(f"SELECT id FROM {table} WHERE id = %s FOR UPDATE", [record_id])


class AppointmentRazorpayPaymentIntent(models.Model):
    _name = "appointment.razorpay.payment.intent"
    _description = "Appointment Razorpay Payment Intent"
    _order = "id desc"
    _check_company_auto = True

    booking_id = fields.Many2one(
        "appointment.booking", required=True, index=True, ondelete="restrict",
        check_company=True, copy=False)
    business_id = fields.Many2one(
        "appointment.business", related="booking_id.business_id", store=True,
        readonly=True, index=True, copy=False)
    company_id = fields.Many2one(
        "res.company", related="business_id.company_id", store=True,
        readonly=True, index=True, copy=False)
    customer_id = fields.Many2one(
        "res.partner", related="booking_id.customer_id", store=True,
        readonly=True, index=True, copy=False)
    provider_id = fields.Many2one(
        "payment.provider", required=True, index=True, ondelete="restrict",
        check_company=True, copy=False)
    credential_id = fields.Many2one(
        "appointment.razorpay.credential", required=True, index=True,
        ondelete="restrict", check_company=True, copy=False)
    credential_version = fields.Integer(required=True, copy=False)
    environment = fields.Selection(
        [("test", "Test"), ("live", "Live")], required=True, index=True, copy=False)
    payment_reference = fields.Char(required=True, index=True, copy=False)
    amount = fields.Monetary(required=True, currency_field="currency_id", copy=False)
    currency_id = fields.Many2one("res.currency", required=True, copy=False)
    state = fields.Selection(INTENT_STATES, required=True, default="intent_persisted",
                             index=True, copy=False)
    payment_status = fields.Selection(PAYMENT_STATUSES, required=True,
                                      default="pending", index=True, copy=False)
    provider_code = fields.Char(required=True, default=PROVIDER_CODE, copy=False)
    provider_order_id = fields.Char(index=True, copy=False)
    provider_payment_id = fields.Char(index=True, copy=False, groups=".")
    provider_key_id = fields.Char(copy=False)  # public key id only, never secret
    transaction_id = fields.Many2one(
        "payment.transaction", ondelete="restrict", copy=False, groups=".")
    initiate_key = fields.Char(copy=False, groups=".")
    initiate_fingerprint = fields.Char(copy=False, groups=".")
    verify_key = fields.Char(copy=False, groups=".")
    verify_fingerprint = fields.Char(copy=False, groups=".")
    reconciliation_required = fields.Boolean(default=False, copy=False)
    failure_code = fields.Char(copy=False)
    reconciliation_disposition = fields.Selection(
        [(value, value.replace("_", " ").title()) for value in (
            "record_payment_received", "keep_booking_cancelled_payment_received",
            "retain_unresolved", "quarantine_unbound_payment",
            "escalate_admin", "mark_unresolvable")],
        copy=False, readonly=True)
    reconciled_by_id = fields.Many2one(
        "res.users", copy=False, readonly=True, ondelete="restrict")
    reconciled_at = fields.Datetime(copy=False, readonly=True)

    _payment_reference_uniq = models.Constraint(
        "UNIQUE(payment_reference)", "Payment references must be unique.")
    _one_active_intent = models.UniqueIndex(
        "(booking_id) WHERE state IN ('intent_persisted', 'dispatch_not_started', "
        "'provider_request_in_progress', 'outcome_unknown', 'provider_order_bound')",
        "Only one active payment intent is allowed per booking.")
    _provider_payment_uniq = models.UniqueIndex(
        "(provider_code, provider_payment_id) WHERE provider_payment_id IS NOT NULL",
        "A provider payment may be bound to only one intent.")
    # C1: an Idempotency-Key is scoped to (customer, operation). Sequential
    # reuse is handled by the service lookup; this partial unique index is
    # the database backstop for the cross-booking concurrent race (two
    # requests for different bookings of one customer, same key). NULL keys
    # (legacy/manual records) never conflict.
    _customer_initiate_key_uniq = models.UniqueIndex(
        "(customer_id, initiate_key) WHERE initiate_key IS NOT NULL",
        "An idempotency key may be used only once per customer.")

    # ------------------------------------------------------------- helpers
    def _sudo(self):
        return self.sudo().with_context({})

    @api.model
    def _lock_staff_booking(self, booking):
        """Approved lock order: staff row first, then the booking row."""
        if booking.staff_id:
            _lock_row(self.env, "appointment_staff", booking.staff_id.id)
        booking._lock_booking_row()
        booking.invalidate_recordset()

    def _active_credential(self, business, provider, environment):
        rows = self.env["appointment.razorpay.credential"].sudo().search([
            ("business_id", "=", business.id),
            ("provider_id", "=", provider.id),
            ("environment", "=", environment),
            ("state", "=", "active"),
        ], order="id desc")
        if len(rows) != 1 or rows.verification_state != "verified":
            return self.env["appointment.razorpay.credential"]
        return rows

    def _secrets(self):
        self.ensure_one()
        return self.credential_id._decrypt_secrets()

    def to_payment_dto(self):
        self.ensure_one()
        booking = self.booking_id
        return _payment_intent_dto({
            "payment_reference": self.payment_reference,
            "booking_id": booking.id,
            "booking_number": booking.name or False,
            "hold_expires_at": booking.hold_expires_at,
            "amount": self.amount,
            "currency": self.currency_id.name or "",
            "payment_status": self.payment_status,
            "state": self.state,
            "provider_order_id": self.provider_order_id,
            "provider_key_id": self.provider_key_id,
            "reconciliation_required": self.reconciliation_required,
            "create_date": self.create_date,
            "write_date": self.write_date,
        })

    def _booking_hold_active(self):
        hold = self.booking_id.hold_expires_at
        return bool(hold and fields.Datetime.to_datetime(hold) > fields.Datetime.to_datetime(fields.Datetime.now()))

    def _c1r1_after_lookup(self, customer_id, idempotency_key, booking_id):
        """Optional in-process test seam; absent from production behavior."""
        hook = getattr(self.env.registry, "_c1r1_after_lookup_hook", None)
        if hook is not None:
            hook(customer_id, idempotency_key, booking_id)

    def _c1r1_recovery_observed(self, customer_id, request_booking_id,
                                winner_id, winner_booking_id):
        """Optional observer for tests proving the recovery branch executed."""
        observer = getattr(self.env.registry, "_c1r1_recovery_observer", None)
        if observer is not None:
            observer({
                "customer_id": customer_id,
                "request_booking_id": request_booking_id,
                "winner_id": winner_id,
                "winner_booking_id": winner_booking_id,
            })

    def _refetch_winner_rc(self, customer_id, idempotency_key):
        """Re-fetch the winning intent row on a fresh READ COMMITTED cursor.

        Called only after a UniqueViolation on the (customer_id, initiate_key)
        partial unique index. The insert savepoint has already rolled back our
        own (speculative) row, so the original transaction is usable again; by
        the time PostgreSQL raises UniqueViolation the conflicting transaction
        has committed (a rollback would have let our insert succeed), so its
        committed row is visible to a *new* READ COMMITTED snapshot while our
        REPEATABLE READ request snapshot cannot see it (PostgreSQL: a RR
        transaction sees a snapshot taken at its first query and does not see
        commits made after that; ROLLBACK TO SAVEPOINT does not refresh it).

        Odoo 20 cursors are created at REPEATABLE READ (`sql_db.PsycoConnection
        .cursor()` -> `set_session(isolation_level=ISOLATION_LEVEL_REPEATABLE_
        READ)`), so a new registry cursor alone is not enough: we open one fresh
        cursor from the registry pool (a different pooled connection / new
        transaction) and issue `SET TRANSACTION ISOLATION LEVEL READ COMMITTED`
        as its FIRST statement (before any query), which PostgreSQL accepts and
        applies to the whole new transaction -- every subsequent statement in
        it then sees the latest committed data (READ COMMITTED snapshot rules).

        Raw parameterized SQL reads the winner's identity plus the already
        approved customer-safe replay DTO fields. It uses no ORM, no sudo and
        no row lock (plain SELECT, no FOR UPDATE), so the approved lock order
        cannot invert. The exact customer_id + initiate_key filter prevents
        cross-customer data from being returned.

        Returns a dictionary containing the winner's identity and customer-safe
        replay fields, or ``None`` when no committed row exists for the exact
        identity (in which case the caller re-raises the original
        UniqueViolation: the violation did not come from the
        (customer_id, initiate_key) race, so it is an unrelated constraint
        failure).

        No broad exception masking: a cursor/connection/SQL failure is NOT
        converted to ``None``. Only the empty-result case returns ``None``;
        everything else propagates (fail-closed) and the caller leaves the
        original exception as the error path. The cursor is always closed
        (``Cursor.close()`` rolls back and returns the connection to the pool)
        in ``finally``.
        """
        cr = self.env.registry.cursor()
        try:
            cr.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
            cr.execute("SHOW transaction_isolation")
            isolation = cr.fetchone()
            if not isolation or isolation[0] != "read committed":
                raise RuntimeError("Recovery cursor is not using READ COMMITTED")
            cr.execute(
                "SELECT i.id, i.booking_id, i.initiate_fingerprint, i.state, "
                "i.payment_reference, i.amount, i.payment_status, "
                "i.provider_order_id, i.provider_key_id, i.reconciliation_required, "
                "i.create_date, i.write_date, b.name, b.hold_expires_at, c.name "
                "FROM appointment_razorpay_payment_intent i "
                "JOIN appointment_booking b ON b.id = i.booking_id "
                "JOIN res_currency c ON c.id = i.currency_id "
                "WHERE i.customer_id = %s AND i.initiate_key = %s "
                "ORDER BY i.id DESC LIMIT 1",
                [customer_id, idempotency_key])
            row = cr.fetchone()
            if not row:
                return None
            return {
                "id": row[0], "booking_id": row[1], "fingerprint": row[2],
                "booking_number": row[12], "hold_expires_at": row[13],
                "currency": row[14], "state": row[3],
                "payment_reference": row[4], "amount": row[5],
                "payment_status": row[6], "provider_order_id": row[7],
                "provider_key_id": row[8], "reconciliation_required": row[9],
                "create_date": row[10], "write_date": row[11],
            }
        finally:
            cr.close()

    # ------------------------------------------------------------ initiate
    @api.model
    def initiate_for_booking(self, booking, customer, idempotency_key, adapter=None):
        """Returns (intent, token) token in created|replay|outcome_unknown|known_failed."""
        if not idempotency_key:
            raise PaymentDomainError("VALIDATION_ERROR", "Idempotency-Key is required.", 422)
        booking_id = booking if isinstance(booking, int) and not isinstance(booking, bool) else booking.id
        booking = self.env["appointment.booking"].sudo().search([
            ("id", "=", booking_id),
            ("customer_id", "=", customer.id),
        ], limit=1)
        if not booking:
            raise PaymentDomainError("BOOKING_NOT_FOUND", "Booking not found.", 404)
        fingerprint = request_fingerprint({"booking_id": booking.id})
        self._lock_staff_booking(booking)
        # Idempotency-Key is scoped to (customer, operation): resolve any
        # prior intent by customer+key BEFORE per-booking lookup, including
        # terminal states. Same key + different fingerprint (incl. a
        # different booking) is a conflict; same key + same fingerprint is
        # a replay of the stored intent (terminal or active) and must never
        # create a second intent/order. A new intent after terminal failure
        # therefore requires a new key.
        prior = self.sudo().search([
            ("customer_id", "=", customer.id),
            ("initiate_key", "=", idempotency_key),
        ], order="id desc", limit=1)
        if prior:
            if prior.initiate_fingerprint != fingerprint or prior.booking_id != booking:
                raise PaymentDomainError(
                    "IDEMPOTENCY_CONFLICT",
                    "Idempotency-Key was reused with a different request.", 409)
            return prior, replay_token_for_state(prior.state)
        if booking.payment_option != "online" or booking.booking_status != "pending_payment" \
                or booking.payment_status == "paid" or not booking.total_amount:
            raise PaymentDomainError(
                "VALIDATION_ERROR", "Booking is not eligible for online payment initiation.", 422)
        if not booking.hold_expires_at or \
                fields.Datetime.to_datetime(booking.hold_expires_at) <= fields.Datetime.to_datetime(fields.Datetime.now()):
            raise PaymentDomainError(
                "PAYMENT_HOLD_EXPIRED", "The payment hold has expired.", 409)
        business = booking.business_id
        if not business._is_razorpay_configured():
            raise PaymentDomainError(
                "PAYMENT_OPTION_NOT_AVAILABLE", "Online payment is not available.", 422)
        intent_model = self.sudo()
        existing = intent_model.search([
            ("booking_id", "=", booking.id),
            ("state", "in", list(ACTIVE_INTENT_STATES)),
        ], order="id desc", limit=1)
        if existing:
            decision = decide_initiate(
                existing_state=existing.state,
                same_key=existing.initiate_key == idempotency_key,
                same_fingerprint=existing.initiate_fingerprint == fingerprint)
            if decision == "idempotency_conflict":
                raise PaymentDomainError(
                    "IDEMPOTENCY_CONFLICT", "Idempotency-Key was reused with a different request.", 409)
            if decision == "reconciliation_required":
                raise PaymentDomainError(
                    "RECONCILIATION_REQUIRED", "Payment outcome requires reconciliation.", 409)
            if decision == "payment_in_progress":
                raise PaymentDomainError(
                    "PAYMENT_IN_PROGRESS", "A payment is already in progress for this booking.", 409)
            return existing, "replay"

        # New-intent gate only (API_SPEC §7.1): replays/existing intents
        # above keep working after a later disable; a new provider order
        # requires Online Payment currently enabled for this business.
        if not new_intent_payment_available(business.payment_online_enabled):
            raise PaymentDomainError(
                "PAYMENT_OPTION_NOT_AVAILABLE", "Online payment is not available.", 422)

        provider = self.env["payment.provider"].sudo().search([
            ("appointment_business_id", "=", business.id),
            ("code", "=", PROVIDER_CODE),
            ("is_live", "=", False),
        ], order="id desc")
        if len(provider) != 1:
            raise PaymentDomainError(
                "PAYMENT_OPTION_NOT_AVAILABLE", "Online payment is not available.", 422)
        credential = self._active_credential(business, provider, "test")
        if not credential:
            raise PaymentDomainError(
                "PAYMENT_OPTION_NOT_AVAILABLE", "Online payment is not available.", 422)

        if getattr(self.env.registry, "_c1r1_after_lookup_hook", None) is not None:
            self._c1r1_after_lookup(customer.id, idempotency_key, booking.id)
        reference = self.env["ir.sequence"].sudo().next_by_code(
            "appointment.razorpay.payment.reference") or False
        try:
            with self.env.cr.savepoint():
                intent = intent_model.create({
                    "booking_id": booking.id,
                    "provider_id": provider.id,
                    "credential_id": credential.id,
                    "credential_version": credential.version,
                    "environment": "test",
                    "payment_reference": reference or "PENDING",
                    "amount": booking.total_amount,
                    "currency_id": booking.currency_id.id,
                    "initiate_key": idempotency_key,
                    "initiate_fingerprint": fingerprint,
                })
        except UniqueViolation:
            # Concurrent race on (customer_id, initiate_key). The savepoint
            # has rolled back our insert. The new READ COMMITTED transaction
            # finds a committed winner; compare both canonical request fields.
            # On a match, return a DTO snapshot from that fresh read because the
            # original REPEATABLE READ ORM snapshot cannot see the winner.
            winner = self._refetch_winner_rc(customer.id, idempotency_key)
            if not winner:
                raise
            if getattr(self.env.registry, "_c1r1_recovery_observer", None) is not None:
                self._c1r1_recovery_observed(
                    customer.id, booking.id, winner["id"], winner["booking_id"])
            if winner["fingerprint"] != fingerprint or winner["booking_id"] != booking.id:
                raise PaymentDomainError(
                    "IDEMPOTENCY_CONFLICT",
                    "Idempotency-Key was reused with a different request.", 409) from None
            replay_intent = _RecoveryReplayIntent(winner)
            return replay_intent, replay_token_for_state(replay_intent.state)
        if not reference:
            intent.write({"payment_reference": f"PAY{intent.id:06d}"})
        intent.write({"state": "provider_request_in_progress"})
        key_id, key_secret, _wh = credential._decrypt_secrets()
        method = self.env["payment.method"]._ensure_appointment_method(provider.sudo())
        tx = self.env["payment.transaction"]._create_appointment_transaction({
            "provider_id": provider.id,
            "payment_method_id": method.id,
            "partner_id": customer.id,
            "amount": booking.total_amount,
            "currency_id": booking.currency_id.id,
        })
        intent.write({"transaction_id": tx.id, "provider_key_id": key_id})
        adapter = adapter or get_default_adapter()
        try:
            order = adapter.create_order(
                amount_minor=_amount_minor(booking.total_amount, booking.currency_id),
                currency=booking.currency_id.name,
                receipt=intent.payment_reference,
                key_id=key_id, key_secret=key_secret)
        except (ProviderTimeout, ProviderUnavailable):
            intent.write({"state": "outcome_unknown", "failure_code": "provider_ambiguous"})
            return intent, "outcome_unknown"
        except ProviderRejected:
            intent.write({"state": "known_failed_no_order",
                          "payment_status": "failed", "failure_code": "provider_rejected"})
            return intent, "known_failed"
        intent.write({"state": "provider_order_bound",
                      "provider_order_id": order.order_id})
        return intent, "created"

    # -------------------------------------------------------------- verify
    def _apply_success(self, disposition):
        self.ensure_one()
        booking = self.booking_id
        if disposition == "confirm":
            booking._apply_verified_online_outcome("paid_confirm")
            self.sudo().write({"payment_status": "paid"})
        else:
            booking._apply_verified_online_outcome("paid_reconcile")
            self.sudo().write({"payment_status": "paid", "reconciliation_required": True})

    @api.model
    def verify_for_customer(self, payment_reference, customer, order_id,
                            payment_id, signature, idempotency_key, adapter=None):
        if not idempotency_key:
            raise PaymentDomainError("VALIDATION_ERROR", "Idempotency-Key is required.", 422)
        intent = self.sudo().search([("payment_reference", "=", payment_reference)], limit=1)
        if not intent or intent.booking_id.customer_id != customer:
            raise PaymentDomainError("NOT_FOUND", "Payment not found.", 404)
        booking = intent.booking_id
        self._lock_staff_booking(booking)
        _lock_row(self.env, intent._table, intent.id)
        if intent.transaction_id:
            _lock_row(self.env, "payment_transaction", intent.transaction_id.id)
        intent.invalidate_recordset()
        fingerprint = request_fingerprint({
            "payment_reference": payment_reference,
            "provider_order_id": order_id,
            "provider_payment_id": payment_id,
        })
        if intent.verify_key:
            if intent.verify_key == idempotency_key and intent.verify_fingerprint != fingerprint:
                raise PaymentDomainError(
                    "IDEMPOTENCY_CONFLICT", "Idempotency-Key was reused with a different request.", 409)
            if intent.verify_key == idempotency_key:
                return intent, "replay"
            if intent.verify_fingerprint == fingerprint and intent.payment_status in {"paid", "failed"}:
                return intent, "replay"
        if intent.payment_status in {"paid", "failed"} and \
                intent.provider_payment_id == payment_id:
            return intent, "replay"

        key_id, key_secret, _wh = intent._secrets()
        signature_ok = verify_checkout_signature(order_id, payment_id, signature, key_secret)
        adapter = adapter or get_default_adapter()
        fetched = None
        fetched_unknown = False
        try:
            fetched = adapter.fetch_payment(payment_id, key_id=key_id, key_secret=key_secret)
        except (ProviderTimeout, ProviderUnavailable):
            fetched_unknown = True
        except ProviderRejected:
            fetched = None
        bound_elsewhere = bool(self.sudo().search([
            ("provider_payment_id", "=", payment_id),
            ("id", "!=", intent.id),
        ], limit=1))
        outcome = classify_verification(
            signature_ok=signature_ok,
            fetched_status=fetched.status if fetched else None,
            amount_match=bool(fetched and _amount_minor(intent.amount, intent.currency_id) == fetched.amount_minor),
            currency_match=bool(fetched and (fetched.currency or "").upper() == (intent.currency_id.name or "").upper()),
            order_match=bool(fetched and fetched.order_id == intent.provider_order_id == order_id),
            payment_bound_elsewhere=bound_elsewhere,
            already_bound_payment_id=intent.provider_payment_id or False,
            presented_payment_id=payment_id)
        sudo_intent = intent.sudo()
        if outcome == "not_verifiable":
            if not signature_ok:
                raise PaymentDomainError(
                    "PAYMENT_NOT_VERIFIABLE", "Payment could not be verified.", 422)
            if fetched_unknown:
                sudo_intent.write({"state": "outcome_unknown", "failure_code": "provider_ambiguous",
                                   "verify_key": idempotency_key,
                                   "verify_fingerprint": fingerprint})
                return intent, "outcome_unknown"
            raise PaymentDomainError(
                "PAYMENT_NOT_VERIFIABLE", "Payment could not be verified.", 422)
        # Terminal classifications persist the verify idempotency record first.
        sudo_intent.write({"verify_key": idempotency_key, "verify_fingerprint": fingerprint})
        if outcome == "binding_conflict":
            sudo_intent.write({"reconciliation_required": True, "failure_code": "binding_conflict"})
            raise PaymentDomainError(
                "PAYMENT_BINDING_CONFLICT", "Payment binding conflict.", 409)
        if outcome == "failed":
            sudo_intent.write({"provider_payment_id": payment_id, "payment_status": "failed"})
            if booking.booking_status == "pending_payment":
                booking._apply_verified_online_outcome("failed")
            return intent, "failed"
        # success: bind immutably (unique index guards cross-intent reuse)
        try:
            with self.env.cr.savepoint():
                sudo_intent.write({"provider_payment_id": payment_id})
        except Exception:
            sudo_intent.write({"reconciliation_required": True, "failure_code": "binding_conflict"})
            raise PaymentDomainError(
                "PAYMENT_BINDING_CONFLICT", "Payment binding conflict.", 409) from None
        disposition = success_disposition(
            booking_status=booking.booking_status, hold_active=intent._booking_hold_active())
        try:
            intent._apply_success(disposition)
        except AccessError:
            # Eligibility changed under the lock between classification and
            # application (e.g. hold expired): fail closed to the frozen
            # ambiguous/reconciliation outcome instead of an unhandled 500.
            # The binding write above is in this transaction; recording the
            # unknown state + reconciliation flag is the safe 202 outcome.
            sudo_intent.write({"state": "outcome_unknown",
                               "reconciliation_required": True,
                               "failure_code": "verify_race"})
            return intent, "outcome_unknown"
        return intent, ("paid_confirm" if disposition == "confirm" else "paid_reconcile")

    def action_open_reconciliation(self):
        """Open the internal reconciliation wizard for this intent (M5)."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Reconcile Payment Case",
            "res_model": "appointment.razorpay.reconciliation.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_intent_id": self.id,
                        "default_idempotency_key": uuid.uuid4().hex},
        }

    # ------------------------------------------------------------- webhook
    @api.model
    def process_webhook_payload(self, route, payload):
        """Apply a signature-verified webhook payload. Returns (state, intent)."""
        event_payload = (payload or {}).get("payload") or {}
        payment_entity = ((event_payload.get("payment") or {}).get("entity") or {})
        event_type = (payload or {}).get("event") or ""
        payment_id = payment_entity.get("id")
        order_id = payment_entity.get("order_id")
        intent = self.sudo().search([
            ("provider_order_id", "=", order_id),
        ], limit=1) if order_id else self.env["appointment.razorpay.payment.intent"]
        if payment_id and not intent:
            intent = self.sudo().search([("provider_payment_id", "=", payment_id)], limit=1)
        if not intent:
            return "quarantined", intent
        if intent.business_id != route.business_id or intent.provider_id != route.provider_id \
                or intent.environment != route.environment:
            return "conflict", intent
        amount_ok = _amount_minor(intent.amount, intent.currency_id) == int(payment_entity.get("amount") or -1)
        currency_ok = (payment_entity.get("currency") or "").upper() == (intent.currency_id.name or "").upper()
        if not (amount_ok and currency_ok):
            return "conflict", intent
        if intent.provider_payment_id and payment_id != intent.provider_payment_id:
            return "conflict", intent
        status = payment_entity.get("status") or ""
        event_kind = event_type.split(".")[-1] if "." in event_type else event_type
        if status == "captured" or event_kind == "captured":
            if not intent.provider_payment_id and payment_id:
                try:
                    with self.env.cr.savepoint():
                        intent.sudo().write({"provider_payment_id": payment_id})
                except Exception:
                    return "conflict", intent
            disposition = success_disposition(
                booking_status=intent.booking_id.booking_status,
                hold_active=intent._booking_hold_active())
            intent._apply_success(disposition)
            return "processed", intent
        if status == "failed" or event_kind == "failed":
            if intent.payment_status != "paid":
                intent.sudo().write({"payment_status": "failed"})
                if intent.booking_id.booking_status == "pending_payment":
                    intent.booking_id._apply_verified_online_outcome("failed")
            return "processed", intent
        return "processed", intent  # authorized/pending: recorded, no truth change


class AppointmentRazorpayWebhookEvent(models.Model):
    _name = "appointment.razorpay.webhook.event"
    _description = "Appointment Razorpay Webhook Event"
    _order = "id desc"
    _check_company_auto = True

    route_id = fields.Many2one(
        "appointment.razorpay.webhook.route", required=True, index=True,
        ondelete="restrict", check_company=True, copy=False)
    business_id = fields.Many2one(
        "appointment.business", required=True, index=True, ondelete="restrict",
        check_company=True, copy=False)
    company_id = fields.Many2one(
        "res.company", related="business_id.company_id", store=True,
        readonly=True, index=True, copy=False)
    provider_id = fields.Many2one(
        "payment.provider", required=True, index=True, ondelete="restrict",
        check_company=True, copy=False)
    environment = fields.Selection(
        [("test", "Test"), ("live", "Live")], required=True, index=True, copy=False)
    dedup_key = fields.Char(required=True, index=True, copy=False)
    provider_event_id = fields.Char(index=True, copy=False)
    event_type = fields.Char(copy=False)
    body_hash = fields.Char(required=True, copy=False)
    raw_body = fields.Text(copy=False, groups=".")  # verified payloads only
    signature_credential_version = fields.Integer(copy=False, groups=".")
    state = fields.Selection(
        [("accepted", "Accepted"), ("processing", "Processing"),
         ("processed", "Processed"),
         ("quarantined", "Quarantined"), ("conflict", "Conflict")],
        required=True, default="accepted", index=True, copy=False)
    lease_owner = fields.Char(copy=False)
    lease_until = fields.Datetime(copy=False, index=True)
    next_attempt_at = fields.Datetime(copy=False, index=True)
    payment_intent_id = fields.Many2one(
        "appointment.razorpay.payment.intent", ondelete="set null", copy=False)
    booking_id = fields.Many2one(
        "appointment.booking", ondelete="set null", copy=False)
    attempts = fields.Integer(default=0, copy=False)
    error_code = fields.Char(copy=False)

    _dedup_uniq = models.Constraint(
        "UNIQUE(dedup_key)", "Webhook dedup keys must be unique.")

    @api.model
    def accept_verified(self, *, route, credential, raw_body, payload):
        """Durably persist a signature-verified event. Returns (event, decision).

        Raises PaymentDomainError('WEBHOOK_STORAGE_UNAVAILABLE', 503) when
        durable acceptance fails (incl. quarantine capacity), so the caller
        never acknowledges success without a committed record.
        """
        if len(raw_body) > 64 * 1024:
            raise PaymentDomainError("BAD_REQUEST", "Webhook body too large.", 400)
        business = route.business_id
        # quarantine capacity (initial MVP defaults, frozen)
        total = self.sudo().search_count([])
        per_business = self.sudo().search_count([("business_id", "=", business.id)])
        if total >= 5000 or per_business >= 500:
            raise PaymentDomainError(
                "WEBHOOK_STORAGE_UNAVAILABLE", "Webhook storage unavailable.", 503)
        body_hash = hashlib.sha256(raw_body).hexdigest()
        event_id = (payload or {}).get("event_id") or (payload or {}).get("id") or False
        dedup = webhook_dedup_key(
            business_id=business.id, environment=route.environment,
            event_id=event_id or False, raw_body=raw_body)
        existing = self.sudo().search([("dedup_key", "=", dedup)], limit=1)
        if existing:
            return existing, webhook_ack_decision(
                signature_ok=True, route_known=True, already_seen=True,
                storage_ok=True, matched=True, conflict=False)
        try:
            with self.env.cr.savepoint():
                event = self.sudo().create({
                    "route_id": route.id,
                    "business_id": business.id,
                    "provider_id": route.provider_id.id,
                    "environment": route.environment,
                    "dedup_key": dedup,
                    "provider_event_id": event_id or False,
                    "event_type": (payload or {}).get("event") or False,
                    "body_hash": body_hash,
                    "raw_body": raw_body.decode("utf-8", "replace"),
                    "signature_credential_version": credential.version,
                })
        except Exception:
            # Concurrent duplicate race: another transaction committed the
            # same dedup key between precheck and insert. Re-fetch and ack
            # as duplicate ONLY when the stored body hash matches exactly;
            # anything else stays a storage failure (503), fail-closed.
            winner = self.sudo().search([("dedup_key", "=", dedup)], limit=1)
            if winner and winner.body_hash == body_hash:
                return winner, webhook_ack_decision(
                    signature_ok=True, route_known=True, already_seen=True,
                    storage_ok=True, matched=True, conflict=False)
            raise PaymentDomainError(
                "WEBHOOK_STORAGE_UNAVAILABLE", "Webhook storage unavailable.", 503) from None
        # Durable acceptance only (M4): processing happens in the bounded
        # worker (run_webhook_worker_once), never in the ack request path,
        # so HTTP 200 means receipt committed — not processing completed.
        return event, webhook_ack_decision(
            signature_ok=True, route_known=True, already_seen=False,
            storage_ok=True, matched=True, conflict=False)

    # ---------------------------------------------------------- worker (M4)
    @api.model
    def _claim_next_webhook_event(self, owner, now=None):
        """Claim one due event with a lease; empty recordset when none.

        Uses FOR UPDATE SKIP LOCKED so concurrent workers never claim the
        same row. Expired-processing rows are reclaimable (crash recovery).
        """
        from datetime import timedelta
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        # Flush pending ORM writes before the raw SQL eligibility SELECT:
        # claim eligibility depends on event-table fields (state,
        # next_attempt_at, lease_until) that a prior same-transaction ORM
        # write may not yet have flushed (Run24 evidence). flush() is not
        # a commit; lock ordering and transaction boundaries are unchanged.
        self.env.cr.flush()
        self.env.cr.execute("""
            SELECT id FROM appointment_razorpay_webhook_event
            WHERE (state = 'accepted'
                   AND (next_attempt_at IS NULL OR next_attempt_at <= %s))
               OR (state = 'processing' AND lease_until < %s)
            ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED
        """, [fields.Datetime.to_string(now), fields.Datetime.to_string(now)])
        row = self.env.cr.fetchone()
        if not row:
            return self.env["appointment.razorpay.webhook.event"]
        event = self.sudo().browse(row[0])
        event.sudo().write({
            "state": "processing",
            "lease_owner": owner,
            "lease_until": fields.Datetime.to_string(
                now + timedelta(seconds=WEBHOOK_LEASE_SECONDS)),
        })
        # Flush the lease fields so subsequent raw SQL in this transaction
        # (guarded writes, later claims) sees processing + owner + expiry.
        event.flush_recordset(["state", "lease_owner", "lease_until"])
        return event

    def _process_claimed_event(self, now=None, *, owner):
        """Process one leased event; schedule bounded retry on failure.

        ``owner`` is mandatory (keyword‑only, non‑blank): ownership cannot
        be bypassed by omitting it. The lease is re-verified before any
        payload processing: the event must still be ``processing``, still
        owned by this worker, and its lease unexpired. A stale worker is
        rejected without calling ``process_webhook_payload`` and without
        touching the row — the current owner's lease, state and retry
        schedule are preserved. Terminal/retry writes are additionally
        guarded by a conditional UPDATE on (id, lease_owner,
        state='processing') so a reclaim racing between check and write
        cannot be overwritten; successful guarded writes invalidate the
        local recordset cache (raw SQL bypasses ORM cache).
        """
        from datetime import timedelta
        if not isinstance(owner, str) or not owner.strip():
            raise ValueError("webhook lease owner is required")
        self.ensure_one()
        event = self.sudo().browse(self.id)
        event.invalidate_recordset()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        if (event.state != "processing" or event.lease_owner != owner
                or not event.lease_until or event.lease_until <= now):
            return False

        def guarded_write(values):
            columns = ", ".join(f"{column} = %s" for column in values)
            params = [None if value is False else value for value in values.values()]
            self.env.cr.execute(
                f"UPDATE appointment_razorpay_webhook_event SET {columns} "
                "WHERE id = %s AND lease_owner = %s AND state = 'processing'",
                [*params, event.id, owner])
            if self.env.cr.rowcount > 0:
                event.invalidate_recordset()
                self.invalidate_recordset()
                return True
            return False
        try:
            try:
                payload = json.loads(event.raw_body or "{}")
            except (ValueError, TypeError):
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            intent_model = self.env["appointment.razorpay.payment.intent"]
            state, intent = intent_model.process_webhook_payload(
                event.route_id, payload)
        except Exception:
            attempts = (event.attempts or 0) + 1
            if attempts >= WEBHOOK_MAX_ATTEMPTS:
                guarded_write({
                    "state": "conflict", "attempts": attempts,
                    "error_code": "processing_failed",
                    "lease_owner": False, "lease_until": False,
                    "next_attempt_at": False,
                })
            else:
                guarded_write({
                    "state": "accepted", "attempts": attempts,
                    "lease_owner": False, "lease_until": False,
                    "next_attempt_at": fields.Datetime.to_string(
                        now + timedelta(seconds=webhook_retry_delay_seconds(attempts))),
                })
            return False
        if not guarded_write({
            "state": state,
            "payment_intent_id": intent.id if intent else False,
            "booking_id": intent.booking_id.id if intent else False,
            "error_code": "quarantined" if state == "quarantined" else
                          ("conflict" if state == "conflict" else False),
            "lease_owner": False, "lease_until": False, "next_attempt_at": False,
        }):
            return False
        if state == "conflict" and intent:
            intent.sudo().write({"reconciliation_required": True,
                                 "failure_code": "webhook_conflict"})
        return True

    @api.model
    def run_webhook_worker_once(self, owner="webhook-cron", limit=50, now=None):
        """Claim and process up to ``limit`` due events. Returns count processed."""
        # No commit here: the cron framework commits the run transaction.
        # A crash rolls the whole run back, returning claimed events to
        # their prior claimable state for lease-expiry reclaim.
        processed = 0
        for _ in range(limit):
            event = self._claim_next_webhook_event(owner, now=now)
            if not event:
                break
            if event._process_claimed_event(now=now, owner=owner):
                processed += 1
        return processed


class AppointmentRazorpayReconciliationAudit(models.Model):
    """Append-only manual-reconciliation audit evidence (M5, PRD §9.6).

    Records are created only by ``resolve_case`` (via ``super().create`` on
    a sudo recordset, mirroring the credential-audit pattern); generic
    create/write/unlink/copy are denied. No secrets are ever stored here:
    provider identifiers, exact amount/currency and an evidence reference
    only.
    """
    _name = "appointment.razorpay.reconciliation.audit"
    _description = "Razorpay Reconciliation Audit Evidence"
    _order = "create_date desc, id desc"
    _check_company_auto = True

    intent_id = fields.Many2one(
        "appointment.razorpay.payment.intent", index=True,
        ondelete="restrict", check_company=True, copy=False)
    webhook_event_id = fields.Many2one(
        "appointment.razorpay.webhook.event", index=True,
        ondelete="restrict", check_company=True, copy=False)
    booking_id = fields.Many2one(
        "appointment.booking", index=True, ondelete="restrict",
        check_company=True, copy=False)
    business_id = fields.Many2one(
        "appointment.business", required=True, index=True,
        ondelete="restrict", check_company=True, copy=False)
    company_id = fields.Many2one(
        "res.company", related="business_id.company_id", store=True,
        readonly=True, index=True, copy=False)
    provider_id = fields.Many2one(
        "payment.provider", required=True, index=True,
        ondelete="restrict", check_company=True, copy=False)
    disposition = fields.Selection(
        [(value, value.replace("_", " ").title()) for value in RECONCILIATION_DISPOSITIONS],
        required=True, readonly=True, index=True, copy=False)
    rationale = fields.Text(required=True, readonly=True, copy=False)
    resolver_id = fields.Many2one(
        "res.users", required=True, readonly=True, ondelete="restrict", copy=False)
    resolver_role = fields.Selection(
        [("admin", "System Administrator"), ("manager", "Business Manager")],
        required=True, readonly=True, copy=False)
    amount = fields.Monetary(required=True, readonly=True, copy=False,
                             currency_field="currency_id")
    currency_id = fields.Many2one(
        "res.currency", required=True, readonly=True, ondelete="restrict", copy=False)
    provider_order_id = fields.Char(readonly=True, copy=False)
    provider_payment_id = fields.Char(readonly=True, copy=False)
    environment = fields.Selection(
        [("test", "Test"), ("live", "Live")], required=True, readonly=True, copy=False)
    evidence_reference = fields.Char(required=True, readonly=True, copy=False)
    idempotency_key = fields.Char(required=True, readonly=True, copy=False)

    _one_subject = models.Constraint(
        "CHECK((intent_id IS NOT NULL AND webhook_event_id IS NULL) OR "
        "(intent_id IS NULL AND webhook_event_id IS NOT NULL))",
        "A reconciliation audit must identify exactly one intent or webhook event.")
    _intent_key_uniq = models.UniqueIndex(
        "(intent_id, idempotency_key) WHERE intent_id IS NOT NULL",
        "A reconciliation idempotency key may be used only once per intent.")
    _event_key_uniq = models.UniqueIndex(
        "(webhook_event_id, idempotency_key) WHERE webhook_event_id IS NOT NULL",
        "A reconciliation idempotency key may be used only once per webhook event.")

    @api.constrains("intent_id", "webhook_event_id", "business_id", "provider_id")
    def _check_subject_scope(self):
        for audit in self:
            subject = audit.intent_id or audit.webhook_event_id
            if not subject or audit.business_id != subject.business_id \
                    or audit.provider_id != subject.provider_id:
                raise ValidationError(_("Reconciliation audit scope is invalid."))

    @api.model_create_multi
    def create(self, vals_list):
        if vals_list:
            raise AccessError(_("Reconciliation audit records are service-managed."))
        return super().create(vals_list)

    def write(self, vals):
        if vals:
            raise AccessError(_("Reconciliation audit records are append-only."))
        return super().write(vals)

    def unlink(self):
        if self:
            raise UserError(_("Reconciliation audit history cannot be deleted."))
        return super().unlink()

    def copy_data(self, default=None):
        raise UserError(_("Reconciliation audit records cannot be copied."))

    @api.model
    def resolve_case(self, *, intent=None, webhook_event=None, disposition,
                     rationale, idempotency_key, evidence_reference):
        """Resolve one reconciliation case atomically with audit evidence.

        Authorization is enforced here (not only in views): System
        Administrators may act on any business; assigned Business
        Managers only on their own business; Staff/Portal/public callers
        are denied. Locks follow staff -> booking -> intent ->
        transaction. The payment binding, provider order/payment IDs and
        booking status are never mutated by resolution.
        """
        if bool(intent) == bool(webhook_event):
            raise ValidationError(_("Exactly one reconciliation subject is required."))
        if not disposition or disposition not in RECONCILIATION_DISPOSITIONS:
            raise ValidationError(_("Reconciliation disposition is invalid."))
        if not rationale or not str(rationale).strip():
            raise ValidationError(_("Reconciliation rationale is required."))
        if not idempotency_key or not str(idempotency_key).strip():
            raise ValidationError(_("Reconciliation idempotency key is required."))
        if not evidence_reference or not str(evidence_reference).strip():
            raise ValidationError(_("Reconciliation evidence reference is required."))
        subject = intent or webhook_event
        business = subject.business_id
        provider = subject.provider_id
        user = self.env.user
        is_admin = user.has_group("base.group_system")
        is_manager = (user.has_group("knk_appointment_booking.group_appointment_manager")
                      and user in business.manager_user_ids)
        if not (is_admin or is_manager):
            raise AccessError(_("You are not authorized to reconcile payments."))
        if not is_admin:
            business.with_env(self.env(su=False)).check_access("read")
        Intent = self.env["appointment.razorpay.payment.intent"]
        if intent:
            Intent._lock_staff_booking(intent.booking_id)
            _lock_row(self.env, intent._table, intent.id)
            if intent.transaction_id:
                _lock_row(self.env, "payment_transaction", intent.transaction_id.id)
            intent.invalidate_recordset()
            subject = intent
        else:
            _lock_row(self.env, webhook_event._table, webhook_event.id)
            if webhook_event.booking_id:
                Intent._lock_staff_booking(webhook_event.booking_id)
            webhook_event.invalidate_recordset()
            subject = webhook_event
        domain = ([("intent_id", "=", subject.id)] if intent
                  else [("webhook_event_id", "=", subject.id)])
        existing = self.sudo().search(domain + [("idempotency_key", "=", idempotency_key)], limit=1)
        if existing:
            return existing
        if intent and intent.reconciliation_disposition \
                in RECONCILIATION_TERMINAL_DISPOSITIONS:
            raise UserError(_("This payment case is already resolved."))
        if not reconciliation_eligible(
                disposition,
                payment_status=intent.payment_status if intent else None,
                booking_status=intent.booking_id.booking_status if intent else None,
                failure_code=intent.failure_code if intent else None,
                has_intent=bool(intent), has_event=bool(webhook_event),
                event_state=webhook_event.state if webhook_event else None):
            raise ValidationError(_("Disposition is not eligible for this case."))
        now = fields.Datetime.now()
        if intent:
            values = {
                "reconciliation_disposition": disposition,
                "reconciled_by_id": user.id,
                "reconciled_at": fields.Datetime.to_string(now),
            }
            if disposition in RECONCILIATION_TERMINAL_DISPOSITIONS:
                values["reconciliation_required"] = False
            intent.sudo().write(values)
            amount = intent.amount
            currency = intent.currency_id
            order_id = intent.provider_order_id or False
            payment_id = intent.provider_payment_id or False
            booking = intent.booking_id
            environment = intent.environment
        else:
            try:
                entity = (json.loads(webhook_event.raw_body or "{}")
                          .get("payload", {}).get("payment", {}).get("entity", {}))
            except (ValueError, TypeError):
                entity = {}
            amount = (entity.get("amount") or 0) / 100.0
            currency = self.env["res.currency"].search(
                [("name", "=", entity.get("currency") or "")], limit=1) or business.currency_id
            order_id = entity.get("order_id") or False
            payment_id = entity.get("id") or False
            booking = webhook_event.booking_id
            environment = webhook_event.environment
        Audit = self.sudo().with_context({})
        created = super(AppointmentRazorpayReconciliationAudit, Audit).create({
            "intent_id": intent.id if intent else False,
            "webhook_event_id": webhook_event.id if webhook_event else False,
            "booking_id": booking.id if booking else False,
            "business_id": business.id,
            "provider_id": provider.id,
            "disposition": disposition,
            "rationale": rationale,
            "resolver_id": user.id,
            "resolver_role": "admin" if is_admin else "manager",
            "amount": amount or 0,
            "currency_id": currency.id if currency else business.currency_id.id,
            "provider_order_id": order_id,
            "provider_payment_id": payment_id,
            "environment": environment,
            "evidence_reference": evidence_reference,
            "idempotency_key": idempotency_key,
        })
        return created.with_env(self.env(su=False))


class AppointmentRazorpayReconciliationWizard(models.TransientModel):
    _name = "appointment.razorpay.reconciliation.wizard"
    _description = "Reconcile Razorpay Payment Case"

    intent_id = fields.Many2one(
        "appointment.razorpay.payment.intent", required=True, ondelete="cascade")
    disposition = fields.Selection(
        [(value, value.replace("_", " ").title()) for value in RECONCILIATION_DISPOSITIONS],
        required=True)
    rationale = fields.Text(required=True)
    evidence_reference = fields.Char(required=True)
    idempotency_key = fields.Char(required=True, default=lambda self: uuid.uuid4().hex)

    def action_resolve(self):
        self.ensure_one()
        self.env["appointment.razorpay.reconciliation.audit"].resolve_case(
            intent=self.intent_id, disposition=self.disposition,
            rationale=self.rationale, idempotency_key=self.idempotency_key,
            evidence_reference=self.evidence_reference)
        return {
            "type": "ir.actions.act_window",
            "res_model": "appointment.razorpay.payment.intent",
            "res_id": self.intent_id.id,
            "view_mode": "form",
            "target": "current",
        }
