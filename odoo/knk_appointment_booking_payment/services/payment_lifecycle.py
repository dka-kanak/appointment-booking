"""Pure payment-lifecycle decision policies (framework-independent).

These functions decide *what may happen*; ORM models apply the decisions
under row locks. No secrets are handled here except opaque identifiers and
amounts already loaded by the service layer from trusted records.
"""

from __future__ import annotations

import hashlib
import json

INTENT_STATES = frozenset({
    "intent_persisted", "dispatch_not_started", "provider_request_in_progress",
    "outcome_unknown", "provider_order_bound", "known_failed_no_order",
})
ACTIVE_INTENT_STATES = INTENT_STATES - {"known_failed_no_order"}
TERMINAL_INTENT_STATES = frozenset({"known_failed_no_order"})


def request_fingerprint(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def decide_initiate(*, existing_state, same_key, same_fingerprint):
    """Return a decision token for a repeat initiation attempt.

    existing_state: current intent state or None.
    same_key / same_fingerprint: compared against the stored first request.
    """
    if existing_state is None:
        return "create"
    if same_key and not same_fingerprint:
        return "idempotency_conflict"
    if existing_state == "outcome_unknown":
        return "reconciliation_required" if not same_key else "replay"
    if existing_state in ACTIVE_INTENT_STATES:
        return "replay" if same_key else "payment_in_progress"
    return "replay"  # known_failed_no_order terminal: same-key replay


def new_intent_payment_available(payment_online_enabled):
    """Frozen API_SPEC §7.1: a *new* intent requires Online Payment enabled
    on the business. Existing intents/replays are decided before this gate
    and are never invalidated by a later disable. Strictly boolean."""
    return payment_online_enabled is True


def replay_token_for_state(state):
    """Service token for returning an already-stored intent (replay path)."""
    if state == "known_failed_no_order":
        return "known_failed"
    if state == "outcome_unknown":
        return "outcome_unknown"
    return "replay"


def initiate_http_status(*, token, state):
    """Frozen §7.1 status mapping for POST /payments/initiate.

    201 only when this request newly created the intent and bound the
    provider order; 200 for already-bound replay and terminal
    known_failed_no_order replay; 202 for every non-terminal state
    (intent_persisted, dispatch_not_started, provider_request_in_progress,
    outcome_unknown), including same-key replays of those states.
    """
    if token == "created":
        return 201
    if state == "known_failed_no_order":
        return 200
    if state == "provider_order_bound":
        return 200
    return 202


def classify_verification(*, signature_ok, fetched_status, amount_match,
                          currency_match, order_match, payment_bound_elsewhere,
                          already_bound_payment_id, presented_payment_id):
    """Classify a verify attempt into one frozen outcome token.

    fetched_status: 'captured' | 'authorized' | 'failed' | 'pending' | None
    (None = no authoritative provider evidence obtained).
    """
    if not signature_ok:
        # Tampered/missing signature is never trusted and reveals nothing
        # about bindings: always not-verifiable, even if fetch is unknown.
        return "not_verifiable"
    if payment_bound_elsewhere:
        return "binding_conflict"
    if already_bound_payment_id and presented_payment_id != already_bound_payment_id:
        return "binding_conflict"
    if fetched_status is not None and not (amount_match and currency_match and order_match):
        return "binding_conflict"
    if fetched_status is None:
        return "not_verifiable"
    if fetched_status == "failed":
        return "failed"
    if fetched_status in {"captured", "authorized"}:
        return "success"
    return "not_verifiable"  # pending/anything else is not authoritative


def success_disposition(*, booking_status, hold_active):
    """Where a verified success may land. Never auto-confirms late/cancelled."""
    if booking_status == "cancelled":
        return "reconcile_cancelled"
    if booking_status != "pending_payment":
        return "reconcile_late"
    if not hold_active:
        return "reconcile_late"
    return "confirm"


def webhook_dedup_key(*, business_id, environment, event_id, raw_body: bytes) -> str:
    identity = event_id or hashlib.sha256(raw_body).hexdigest()
    material = f"{business_id}|{environment}|{identity}"
    return hashlib.sha256(material.encode()).hexdigest()


WEBHOOK_MAX_ATTEMPTS = 5
WEBHOOK_LEASE_SECONDS = 120
WEBHOOK_RETRY_BASE_SECONDS = 60
WEBHOOK_RETRY_MAX_SECONDS = 3600


def webhook_retry_delay_seconds(attempts):
    """Bounded exponential backoff for webhook processing failures.

    ``attempts`` is the failure count *after* incrementing (>= 1 for a
    first failure). Delay doubles per attempt, capped at the max.
    """
    exponent = max(0, attempts - 1)
    return min(WEBHOOK_RETRY_MAX_SECONDS,
               WEBHOOK_RETRY_BASE_SECONDS * (2 ** exponent))


def webhook_claim_eligible(state, lease_until, next_attempt_at, now):
    """Pure claim predicate for the webhook worker (M4 Batch 1).

    Claimable: an ``accepted`` event whose retry time is due (or unset),
    or a ``processing`` event whose lease has expired (crash recovery).
    Terminal states are never claimable.
    """
    if state == "accepted":
        return next_attempt_at is None or next_attempt_at <= now
    if state == "processing":
        return lease_until is not None and lease_until <= now
    return False


RECONCILIATION_DISPOSITIONS = (
    "record_payment_received",
    "keep_booking_cancelled_payment_received",
    "retain_unresolved",
    "quarantine_unbound_payment",
    "escalate_admin",
    "mark_unresolvable",
)
RECONCILIATION_TERMINAL_DISPOSITIONS = frozenset({
    "record_payment_received",
    "keep_booking_cancelled_payment_received",
    "quarantine_unbound_payment",
    "mark_unresolvable",
})


def reconciliation_eligible(disposition, *, payment_status=None,
                            booking_status=None, failure_code=None,
                            has_intent=False, has_event=False,
                            event_state=None):
    """Pure eligibility gate for manual reconciliation dispositions (M5).

    A disposition is eligible only for the case class it names; the
    resolver service re-checks under lock before applying anything.
    """
    if disposition not in RECONCILIATION_DISPOSITIONS:
        return False
    if disposition == "record_payment_received":
        return bool(has_intent and payment_status == "paid"
                    and booking_status != "cancelled")
    if disposition == "keep_booking_cancelled_payment_received":
        return bool(has_intent and payment_status == "paid"
                    and booking_status == "cancelled")
    if disposition == "quarantine_unbound_payment":
        return bool((has_event and event_state in {"quarantined", "conflict"})
                    or (has_intent and failure_code == "binding_conflict"))
    # retain_unresolved / escalate_admin / mark_unresolvable: any case.
    return bool(has_intent or has_event)


def webhook_ack_decision(*, signature_ok, route_known, already_seen,
                         storage_ok, matched, conflict):
    """Frozen acknowledgement table (API_SPEC §7.5) as a decision token."""
    if not signature_ok or not route_known:
        return "reject_400"
    if already_seen:
        return "ack_duplicate"
    if not storage_ok:
        return "reject_503"
    if conflict:
        return "ack_conflict"
    if not matched:
        return "ack_quarantine"
    return "ack_process"
