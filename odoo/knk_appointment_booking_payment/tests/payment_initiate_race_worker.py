"""Run27-only subprocess worker for the concurrent-initiate race (M3-B).

One worker per process, mirroring the Run10 payment-method race pattern:
exact DB-name + opt-in guard before any Odoo import, parent-supervised
lifetime, RACE_EVENT JSON lines on stdout. Synchronization modes:

- ``start-gate``: worker signals ready, waits for the parent's GO file,
  then calls initiate. Used for the same-booking scenario, where the
  staff->booking row locks (payment_intent.py) serialize the workers
  before the prior-lookup; the loser replays via the prior path.
- ``hook-barrier``: the registry ``_c1r1_after_lookup_hook`` signals
  ready and waits for the peer worker's ready file. Used for the
  cross-booking scenario (distinct staff/bookings, no lock collision),
  which reaches the unique-violation recovery branch.

Order-call evidence is a DB marker partner written by the mock adapter
inside the worker transaction (see LedgerMockAdapter): committed
atomically with the intent, so the parent can count provider orders
from final DB state instead of trusting process-local counters.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import traceback


REPO = "/Users/kanak/workspace/appointment-booking"
ODOO_SOURCE = "/Users/kanak/workspace/odoo/community/20.0"
SOCKET = "/Users/kanak/abook20-e2/pgsocket"
PORT = "5434"
# Same exact-guard convention as the other race harnesses, retargeted to
# the fresh Run27 disposable database.
RUN27_DATABASE_NAME = "knk_abook_disposable_d3513e3_run27"
OPT_IN_ENV = "KNK_PAYMENT_INITIATE_RACE_DB"
SYNC_TIMEOUT_SECONDS = 20.0
WORKER_DEADLINE_SECONDS = 35.0


def require_run27_database(database, environ=None):
    """Refuse unless --database and the opt-in env both exactly match Run27."""
    environ = os.environ if environ is None else environ
    if database != RUN27_DATABASE_NAME or environ.get(OPT_IN_ENV) != RUN27_DATABASE_NAME:
        raise RuntimeError(
            "Payment initiate race worker refused: --database and "
            f"{OPT_IN_ENV} must both exactly equal {RUN27_DATABASE_NAME!r}"
        )
    return database


def parse_args(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--database", required=True)
    parser.add_argument("--role", required=True)
    parser.add_argument("--booking-id", required=True, type=int)
    parser.add_argument("--customer-id", required=True, type=int)
    parser.add_argument("--idempotency-key", required=True)
    parser.add_argument("--run-token", required=True)
    parser.add_argument("--rendezvous-dir", required=True)
    parser.add_argument("--sync-mode", required=True, choices=("start-gate", "hook-barrier"))
    parser.add_argument("--config", required=True)
    parser.add_argument("--data-dir", required=True)
    return parser.parse_args(argv)


def emit(event_lock, **payload):
    payload.setdefault("timestamp_monotonic_ns", time.monotonic_ns())
    with event_lock:
        print("RACE_EVENT " + json.dumps(payload, sort_keys=True), flush=True)


def build_ok_summary(intent, *, role, token, local_order_calls, marker_ids,
                     recovered, transaction_id=None):
    """Build the success summary from the shared DTO contract (Fix A).

    ``initiate_for_booking`` returns either a real recordset or
    ``_RecoveryReplayIntent`` (id/state/to_payment_dto only). Order id
    therefore comes from ``to_payment_dto()`` for both shapes. The DTO
    carries no transaction id, so callers supply it explicitly for the
    recovery shape (fresh‑cursor lookup); for a recordset it is read
    from the ``transaction_id`` relation when not supplied.
    """
    dto = intent.to_payment_dto()
    if transaction_id is None:
        tx = getattr(intent, "transaction_id", None)
        transaction_id = tx.id if tx else None
    return {
        "role": role, "outcome": "ok", "token": token,
        "code": None, "http_status": None,
        "local_order_calls": local_order_calls,
        "marker_ids": list(marker_ids), "recovered": bool(recovered),
        "intent_id": intent.id,
        "order_id": dto.get("provider_order_id") or None,
        "transaction_id": transaction_id,
    }


def wait_for_file(path, deadline):
    while time.monotonic() < deadline:
        if os.path.exists(path):
            return True
        time.sleep(0.02)
    return os.path.exists(path)


def main(argv=None):
    args = parse_args(argv)
    # Fail closed before any Odoo import, registry or database access.
    require_run27_database(args.database)
    sys.path.insert(0, ODOO_SOURCE)
    sys.path.insert(0, os.path.join(REPO, "odoo"))

    from odoo import SUPERUSER_ID, api
    from odoo.orm.registry import Registry
    from odoo.sql_db import db_connect
    from odoo.tools import config

    config.parse_config([
        "-c", args.config,
        "-d", args.database,
        f"--db-filter=^{args.database}$",
        f"--db_host={SOCKET}",
        f"--db_port={PORT}",
        f"--data-dir={args.data_dir}",
        "--no-http",
        "--log-level=error",
    ], setup_logging=True)

    registry = Registry(args.database)
    # Addon imports only after parse_config()/Registry: parse_config calls
    # initialize_sys_path(), which registers the configured addons_path
    # (incl. this repo's odoo/ dir) on odoo.addons.__path__. Importing the
    # addon earlier raises ModuleNotFoundError (Run15 failure, 2026-12-23).
    # This mirrors the proven Run10 worker ordering.
    from odoo.addons.knk_appointment_booking_payment.models.payment_intent import (
        PaymentDomainError,
    )
    from odoo.addons.knk_appointment_booking_payment.services.provider_adapter import (
        MockRazorpayAdapter,
    )

    event_lock = threading.Lock()
    deadline = time.monotonic() + WORKER_DEADLINE_SECONDS
    ready_path = os.path.join(args.rendezvous_dir, f"{args.role}.ready")
    peer_ready_path = os.path.join(
        args.rendezvous_dir,
        ("worker-b" if args.role == "worker-a" else "worker-a") + ".ready",
    )
    go_path = os.path.join(args.rendezvous_dir, "GO")
    recovered = {"observed": False}

    def touch(path):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("ready\n")

    def hook_barrier(customer_id, idempotency_key, booking_id):
        touch(ready_path)
        emit(event_lock, kind="phase", role=args.role, phase="hook_barrier_wait")
        if not wait_for_file(peer_ready_path, min(deadline, time.monotonic() + SYNC_TIMEOUT_SECONDS)):
            raise TimeoutError("Peer worker never reached the after-lookup hook")
        emit(event_lock, kind="phase", role=args.role, phase="hook_barrier_released")

    def recovery_observer(record):
        recovered["observed"] = True
        emit(event_lock, kind="phase", role=args.role, phase="recovery_observed",
             winner_id=record.get("winner_id"))

    if args.sync_mode == "hook-barrier":
        registry._c1r1_after_lookup_hook = hook_barrier
    registry._c1r1_recovery_observer = recovery_observer

    cursor = db_connect(args.database).cursor()
    try:
        from odoo.addons.knk_appointment_booking_payment.tests.c1_r1_harness import (
            set_connection_timeouts,
        )
        set_connection_timeouts(cursor)
        env = api.Environment(cursor, SUPERUSER_ID, {})
        customer = env["res.partner"].browse(args.customer_id)
        booking = env["appointment.booking"].browse(args.booking_id)
        marker_name = f"initiate-race-order-{args.run_token}-{args.role}"
        marker_ids = []

        class LedgerMockAdapter(MockRazorpayAdapter):
            """Mock adapter recording each order as a DB marker in this tx."""

            def create_order(self, **kwargs):
                order = super().create_order(**kwargs)
                marker = env["res.partner"].create({"name": marker_name})
                marker_ids.append(marker.id)
                emit(event_lock, kind="phase", role=args.role,
                     phase="provider_order_created", marker_id=marker.id,
                     order_id=order.order_id)
                return order

        adapter = LedgerMockAdapter()
        if args.sync_mode == "start-gate":
            touch(ready_path)
            emit(event_lock, kind="phase", role=args.role, phase="start_gate_wait")
            if not wait_for_file(go_path, deadline):
                raise TimeoutError("Parent never released the start gate")
            emit(event_lock, kind="phase", role=args.role, phase="start_gate_released")

        emit(event_lock, kind="phase", role=args.role, phase="calling_initiate",
             booking_id=args.booking_id)
        try:
            intent, token = env["appointment.razorpay.payment.intent"].initiate_for_booking(
                booking, customer, args.idempotency_key, adapter=adapter)
        except PaymentDomainError as exc:
            cursor.rollback()
            summary = {
                "role": args.role, "outcome": "domain_error",
                "code": exc.code, "http_status": exc.http_status,
                "local_order_calls": adapter.create_order_calls,
                "marker_ids": marker_ids, "recovered": recovered["observed"],
                "intent_id": None, "order_id": None, "transaction_id": None,
                "token": None,
            }
            emit(event_lock, kind="summary", summary=summary)
            return 0
        env.cr.commit()
        fetched_tx_id = None
        if getattr(intent, "transaction_id", None) is None:
            # _RecoveryReplayIntent: DTO has no transaction id and this
            # worker's RR snapshot cannot see the winner row; read it on
            # a fresh cursor (new snapshot) by intent id.
            fresh = db_connect(args.database).cursor()
            try:
                fresh.execute(
                    "SELECT transaction_id FROM appointment_razorpay_payment_intent "
                    "WHERE id = %s", [intent.id])
                row = fresh.fetchone()
                fetched_tx_id = row[0] if row else None
            finally:
                fresh.close()
        summary = build_ok_summary(
            intent, role=args.role, token=token,
            local_order_calls=adapter.create_order_calls,
            marker_ids=marker_ids, recovered=recovered["observed"],
            transaction_id=fetched_tx_id)
        emit(event_lock, kind="summary", summary=summary)
        return 0
    except BaseException as exc:
        try:
            cursor.rollback()
        except Exception:
            pass
        emit(event_lock, kind="fatal", role=args.role,
             exception_type=type(exc).__name__, exception_message=str(exc))
        raise
    finally:
        cursor.close()


def entrypoint(main_fn):
    """Run ``main_fn`` preserving exit semantics (Run16 regression).

    Successful completion returns 0 and must never be converted to 1 by a
    broad ``except BaseException`` around ``SystemExit``: ``SystemExit``
    (including argparse's 2 and successful 0) propagates unchanged, while
    genuine unexpected exceptions print a fatal diagnostic and exit 1.
    Structured domain‑error outcomes are returned by ``main`` itself as
    ordinary 0 exits carrying a summary, so they are unaffected.
    """
    try:
        return main_fn()
    except SystemExit:
        raise
    except BaseException as exc:
        print(f"RACE_FATAL type={type(exc).__name__} message={exc}", flush=True)
        traceback.print_exc()
        raise SystemExit(1) from None


if __name__ == "__main__":
    raise SystemExit(entrypoint(main))
