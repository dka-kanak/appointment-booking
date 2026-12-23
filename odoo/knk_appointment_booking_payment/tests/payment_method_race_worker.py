"""Run10-only subprocess coordinator for the payment.method retry race.

The parent Odoo test owns this process. If its deadline expires it terminates
and reaps this process, which also ends both worker threads and closes their
PostgreSQL connections before the parent can run test cleanup.
"""

from __future__ import annotations

import argparse
import faulthandler
import json
import os
import signal
import sys
import threading
import time
import traceback
from unittest.mock import patch


REPO = "/Users/kanak/workspace/appointment-booking"
ODOO_SOURCE = "/Users/kanak/workspace/odoo/community/20.0"
SOCKET = "/Users/kanak/abook20-e2/pgsocket"
PORT = "5434"
WORKER_DEADLINE_SECONDS = 35.0
WORKER_SHUTDOWN_GRACE_SECONDS = 3.0
SYNC_TIMEOUT_SECONDS = 20.0
# Same exact Run10 opt-in convention as the parent integration test
# (TestPaymentMethodConcurrency.DATABASE_NAME / OPT_IN_ENV). Both the
# --database argument and the environment variable must equal this name
# exactly; there is no fallback selection.
RUN10_DATABASE_NAME = "knk_abook_disposable_d3513e3_run10"
OPT_IN_ENV = "KNK_PAYMENT_METHOD_RACE_DB"


def require_run10_database(database, environ=None):
    """Refuse unless --database and the opt-in env both exactly match Run10."""
    environ = os.environ if environ is None else environ
    if database != RUN10_DATABASE_NAME or environ.get(OPT_IN_ENV) != RUN10_DATABASE_NAME:
        raise RuntimeError(
            "Payment method race worker refused: --database and "
            f"{OPT_IN_ENV} must both exactly equal {RUN10_DATABASE_NAME!r}"
        )
    return database


def emit(event_lock, **payload):
    payload.setdefault("timestamp_monotonic_ns", time.monotonic_ns())
    with event_lock:
        print("RACE_EVENT " + json.dumps(payload, sort_keys=True), flush=True)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--database", required=True)
    parser.add_argument("--provider-id", required=True, type=int)
    parser.add_argument("--marker-name", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--data-dir", required=True)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    # Fail closed before any Odoo import, registry or database access.
    require_run10_database(args.database)
    sys.path.insert(0, ODOO_SOURCE)
    sys.path.insert(0, os.path.join(REPO, "odoo"))

    # The parent owns the hard process deadline. SIGUSR1 captures this
    # process's current worker and coordinator stacks for that report.
    faulthandler.register(signal.SIGUSR1, file=sys.stderr, all_threads=True)

    from odoo import SUPERUSER_ID, api
    from odoo.http.retrying import retrying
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
    from odoo.addons.knk_appointment_booking_payment.models import native_payment_guards
    from odoo.exceptions import ConcurrencyError

    event_lock = threading.Lock()
    state_lock = threading.Lock()
    abort_event = threading.Event()
    both_empty = threading.Barrier(2)
    winner_outcome_ready = threading.Event()
    winner_outcome = {"status": None}
    thread_local = threading.local()
    cursors = {}
    phases = {}
    backend_pids = {}
    attempts = {"winner": 0, "loser": 0}
    search_results = {"winner": [], "loser": []}
    method_ids = {}
    marker_ids = []
    worker_errors = []
    event_history = []
    payment_method_model = registry["payment.method"]
    original_search = payment_method_model.search
    original_ensure_method = payment_method_model._ensure_appointment_method
    original_constraint_check = native_payment_guards.is_named_constraint_violation

    def phase(role, name, *, attempt=None, outcome=None, **extra):
        with state_lock:
            phases[role] = name
        event = {
            "role": role,
            "phase": name,
            "attempt": attempts.get(role) if attempt is None else attempt,
            "backend_pid": backend_pids.get(role),
            "outcome": outcome,
            **extra,
        }
        event_history.append(event)
        emit(event_lock, kind="phase", **event)

    def diagnostic_constraint_check(exc, *, table_name, constraint_name):
        diagnostics = getattr(exc, "diag", None)
        matched = original_constraint_check(
            exc, table_name=table_name, constraint_name=constraint_name)
        if matched:
            phase(
                getattr(thread_local, "role", "unknown"),
                "exact_unique_constraint_observed",
                exception_type=type(exc).__name__,
                table=diagnostics.table_name,
                constraint=diagnostics.constraint_name,
            )
        return matched

    def synchronized_search(recordset, domain, *positional, **keyword):
        found = original_search(recordset, domain, *positional, **keyword)
        role = getattr(thread_local, "role", None)
        exact_domain = [
            ("provider_id", "=", args.provider_id),
            ("code", "=", "appointment_razorpay"),
        ]
        if role and domain == exact_domain:
            ids = tuple(found.ids)
            search_results[role].append(ids)
            attempt = attempts[role]
            phase(role, "method_lookup", attempt=attempt, found_ids=ids)
            if attempt == 1:
                if ids:
                    raise AssertionError(
                        f"Initial method lookup was unexpectedly non-empty: {ids}")
                try:
                    both_empty.wait(timeout=SYNC_TIMEOUT_SECONDS)
                except threading.BrokenBarrierError as exc:
                    raise TimeoutError("Both initial empty searches did not meet") from exc
                phase(role, "both_initial_searches_empty", attempt=attempt)
                if role == "loser":
                    phase(role, "waiting_for_winner_outcome", attempt=attempt)
                    if not winner_outcome_ready.wait(SYNC_TIMEOUT_SECONDS):
                        raise TimeoutError("Timed out waiting for winner outcome")
                    if winner_outcome["status"] != "COMMITTED":
                        raise RuntimeError(
                            "Winner did not commit; loser aborted before method creation")
                    phase(role, "winner_gate_passed", attempt=attempt,
                          outcome=winner_outcome["status"])
            elif attempt == 2:
                phase(role, "retry_second_lookup", attempt=attempt, found_ids=ids)
            if abort_event.is_set():
                raise RuntimeError("Worker operation aborted")
        return found

    def observed_ensure_method(recordset, provider):
        role = getattr(thread_local, "role", "unknown")
        try:
            return original_ensure_method(recordset, provider)
        except ConcurrencyError as exc:
            phase(role, "helper_raised_concurrency_error",
                  exception_type=type(exc).__name__, exception_message=str(exc))
            raise

    def cancel_other_cursors(except_role=None):
        with state_lock:
            active = [(role, cursor) for role, cursor in cursors.items()
                      if role != except_role]
        for role, cursor in active:
            try:
                cursor._cnx.cancel()
                phase(role, "postgres_cancel_requested")
            except BaseException as exc:
                phase(role, "postgres_cancel_failed", exception_type=type(exc).__name__,
                      exception_message=str(exc))

    def worker(role):
        cursor = None
        try:
            thread_local.role = role
            phase(role, "opening_cursor")
            cursor = db_connect(args.database).cursor()
            with state_lock:
                cursors[role] = cursor
            cursor.execute("SELECT pg_backend_pid()")
            backend_pids[role] = cursor.fetchone()[0]
            phase(role, "cursor_ready")
            env = api.Environment(cursor, SUPERUSER_ID, {})
            provider = env["payment.provider"].browse(args.provider_id)

            def full_operation():
                if abort_event.is_set():
                    raise RuntimeError("Worker operation aborted")
                attempts[role] += 1
                attempt = attempts[role]
                # Odoo retrying() rolls back the whole transaction after a
                # ConcurrencyError. Reapply SET values on every fresh attempt.
                cursor.execute(
                    "SELECT set_config('lock_timeout', %s, true)", ("5000ms",))
                cursor.execute(
                    "SELECT set_config('statement_timeout', %s, true)", ("15000ms",))
                phase(role, "operation_attempt_started", attempt=attempt,
                      outcome="RETRYING" if attempt > 1 else None)
                if abort_event.is_set():
                    raise RuntimeError("Worker operation aborted")
                if role == "loser":
                    marker = env["res.partner"].create({"name": args.marker_name})
                    marker_ids.append(marker.id)
                    phase(role, "marker_created", attempt=attempt, marker_id=marker.id)
                if abort_event.is_set():
                    raise RuntimeError("Worker operation aborted")
                method = env["payment.method"]._ensure_appointment_method(provider)
                return method.id

            phase(role, "calling_odoo_retrying")
            method_ids[role] = retrying(full_operation, env)
            if role == "winner":
                # retrying() commits before returning (Odoo 20 source).
                winner_outcome["status"] = "COMMITTED"
                phase(role, "retrying_returned_after_commit", outcome="COMMITTED",
                      method_id=method_ids[role])
                winner_outcome_ready.set()
            else:
                phase(role, "retrying_returned_after_commit", outcome="COMMITTED",
                      method_id=method_ids[role])
        except BaseException as exc:
            with state_lock:
                worker_errors.append((role, type(exc).__name__, str(exc),
                                      traceback.format_exc()))
                phases[role] = "worker_exception"
            phase(role, "worker_exception", outcome="FAILED",
                  exception_type=type(exc).__name__, exception_message=str(exc))
            abort_event.set()
            try:
                both_empty.abort()
            except BaseException:
                pass
            if role == "winner" and winner_outcome["status"] is None:
                winner_outcome["status"] = "FAILED"
            winner_outcome_ready.set()
            cancel_other_cursors(except_role=role)
        finally:
            if cursor is not None:
                phase(role, "closing_cursor")
                try:
                    cursor.close()
                except BaseException as exc:
                    with state_lock:
                        worker_errors.append((role, type(exc).__name__, str(exc),
                                              traceback.format_exc()))
                    phase(role, "cursor_close_failed", outcome="FAILED",
                          exception_type=type(exc).__name__, exception_message=str(exc))
                    abort_event.set()
                    winner_outcome_ready.set()
                finally:
                    with state_lock:
                        cursors.pop(role, None)
            phase(role, "worker_exited", outcome=(
                "COMMITTED" if role in method_ids else "FAILED"))

    def dump_live_stacks(threads):
        frames = sys._current_frames()
        for thread in threads:
            frame = frames.get(thread.ident)
            stack = "".join(traceback.format_stack(frame)) if frame else "<no frame>"
            emit(event_lock, kind="stack", role=thread.name,
                 phase=phases.get(thread.name, "unknown"),
                 backend_pid=backend_pids.get(thread.name), stack=stack)

    with patch.object(payment_method_model, "search", synchronized_search), \
            patch.object(payment_method_model, "_ensure_appointment_method",
                         observed_ensure_method), \
            patch.object(native_payment_guards, "is_named_constraint_violation",
                         diagnostic_constraint_check):
        threads = [threading.Thread(target=worker, args=(role,),
                                    name=f"payment-method-{role}")
                   for role in ("winner", "loser")]
        deadline = time.monotonic() + WORKER_DEADLINE_SECONDS
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        alive = [thread for thread in threads if thread.is_alive()]
        if alive:
            emit(event_lock, kind="shared_deadline_expired", alive=[t.name for t in alive],
                 phases=dict(phases), backend_pids=dict(backend_pids))
            dump_live_stacks(alive)
            abort_event.set()
            winner_outcome["status"] = winner_outcome["status"] or "FAILED"
            winner_outcome_ready.set()
            try:
                both_empty.abort()
            except BaseException:
                pass
            for role, active_cursor in list(cursors.items()):
                try:
                    active_cursor._cnx.cancel()
                    phase(role, "deadline_postgres_cancel_requested")
                except BaseException as exc:
                    phase(role, "deadline_postgres_cancel_failed",
                          exception_type=type(exc).__name__, exception_message=str(exc))
            shutdown_deadline = time.monotonic() + WORKER_SHUTDOWN_GRACE_SECONDS
            for thread in alive:
                thread.join(max(0.0, shutdown_deadline - time.monotonic()))
            alive = [thread for thread in threads if thread.is_alive()]
            if alive:
                dump_live_stacks(alive)
                raise TimeoutError(
                    "Worker threads survived SQL cancellation; parent must terminate "
                    "this process before test cleanup: " + ", ".join(t.name for t in alive)
                )

    if worker_errors:
        role, exception_type, message, trace = worker_errors[0]
        raise RuntimeError(
            f"Worker {role} failed with {exception_type}: {message}\n{trace}")
    summary = {
        "attempts": attempts,
        "search_results": {role: [list(ids) for ids in values]
                           for role, values in search_results.items()},
        "method_ids": method_ids,
        "marker_ids": marker_ids,
        "winner_outcome": winner_outcome["status"],
        "events": event_history,
    }
    emit(event_lock, kind="summary", summary=summary)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BaseException as exc:
        print(f"RACE_FATAL type={type(exc).__name__} message={exc}", flush=True)
        traceback.print_exc()
        raise
