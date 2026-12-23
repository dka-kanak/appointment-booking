"""Opt-in cursor, timeout and synchronization primitives for DB race tests.

The harness receives Odoo's real db_connect factory and a registry from its
caller. Keeping those dependencies injected lets pure tests exercise these
primitives without starting Odoo or opening a database.
"""

from contextlib import ExitStack, contextmanager
import json
import os
import threading
import time
import sys
import traceback
from unittest.mock import patch


OPT_IN_ENV = "KNK_C1R1_DISPOSABLE_DB"
DISPOSABLE_PREFIX = "odoo_c1r1_disposable_"


def require_disposable_database(configured_name, environ=None):
    environ = os.environ if environ is None else environ
    requested = environ.get(OPT_IN_ENV)
    if not requested:
        raise RuntimeError(f"Set {OPT_IN_ENV} to opt in to C1-R1 tests")
    if not requested.startswith(DISPOSABLE_PREFIX) or requested == DISPOSABLE_PREFIX:
        raise RuntimeError("C1-R1 database name must use the disposable prefix")
    if requested != configured_name:
        raise RuntimeError(
            f"C1-R1 opt-in database {requested!r} does not match configured "
            f"database {configured_name!r}"
        )
    return requested


def set_connection_timeouts(cursor, lock_ms=5000, statement_ms=15000):
    if lock_ms <= 0 or statement_ms <= 0:
        raise ValueError("Connection timeout values must be positive")
    cursor.execute("SELECT set_config('lock_timeout', %s, true)",
                   (f"{lock_ms}ms",))
    cursor.execute("SELECT set_config('statement_timeout', %s, true)",
                   (f"{statement_ms}ms",))


def wait_event(event, label, timeout):
    if timeout <= 0:
        raise ValueError("Wait timeout must be positive")
    if not event.wait(timeout):
        raise TimeoutError(f"Timed out waiting for {label}")


def wait_barrier(barrier, label, timeout):
    if timeout <= 0:
        raise ValueError("Wait timeout must be positive")
    try:
        barrier.wait(timeout=timeout)
    except threading.BrokenBarrierError as exc:
        raise TimeoutError(f"Timed out waiting at {label}") from exc


def join_workers(threads, timeout):
    if timeout <= 0:
        raise ValueError("Join timeout must be positive")
    for thread in threads:
        thread.join(timeout)
    alive = [thread.name for thread in threads if thread.is_alive()]
    if alive:
        raise TimeoutError("Workers still alive: " + ", ".join(alive))


def join_workers_until(threads, deadline):
    """Join workers against one absolute monotonic deadline.

    Returns the still-live threads. Callers must not begin cleanup while this
    list is non-empty.
    """
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    return [thread for thread in threads if thread.is_alive()]


def capture_worker_stacks(threads, phases=None, backend_pids=None):
    """Describe live worker frames and last known phase without guessing waits."""
    phases = phases or {}
    backend_pids = backend_pids or {}
    frames = sys._current_frames()
    details = []
    for thread in threads:
        frame = frames.get(thread.ident)
        stack = "".join(traceback.format_stack(frame)) if frame else "<no frame available>"
        details.append(
            f"worker={thread.name} phase={phases.get(thread.name, 'unknown')} "
            f"backend_pid={backend_pids.get(thread.name, 'unknown')}\n{stack}"
        )
    return "\n".join(details)


def cancel_worker_cursors(cursors):
    """Request cancellation of active worker SQL; process supervision remains the hard stop."""
    failures = []
    for name, cursor in cursors:
        try:
            cursor._cnx.cancel()
        except BaseException as exc:
            failures.append((name, exc))
    return failures


def collect_worker_summaries(outputs, returncodes):
    """Parse every worker's RACE_EVENT summary before any assertion.

    Returns ``(summaries, marker_ids, errors)``: summaries keyed by role,
    every valid marker ID collected from all parseable summaries
    (deduplicated, order‑preserving — including from workers that exited
    nonzero), and one explicit error string per missing/malformed summary
    or nonzero return code. Collecting evidence never implies acceptance:
    callers must assert ``errors`` is empty after this collection pass.
    """
    summaries = {}
    marker_ids = []
    errors = []
    for role in sorted(outputs):
        output = outputs[role] or ""
        summary = None
        for line in output.splitlines():
            if not line.startswith("RACE_EVENT "):
                continue
            try:
                event = json.loads(line[len("RACE_EVENT "):])
            except (ValueError, TypeError):
                errors.append(f"worker {role}: malformed RACE_EVENT line: {line!r}")
                continue
            if isinstance(event, dict) and event.get("kind") == "summary":
                candidate = event.get("summary")
                if isinstance(candidate, dict):
                    summary = candidate
                else:
                    errors.append(f"worker {role}: summary payload is not an object")
        if summary is None:
            errors.append(f"worker {role}: no summary received")
        else:
            summaries[role] = summary
            for marker_id in summary.get("marker_ids", []) or []:
                if isinstance(marker_id, int) and not isinstance(marker_id, bool) \
                        and marker_id > 0 and marker_id not in marker_ids:
                    marker_ids.append(marker_id)
        returncode = (returncodes or {}).get(role)
        if returncode != 0:
            errors.append(f"worker {role}: exited {returncode}")
    return summaries, marker_ids, errors


def raise_worker_errors(errors):
    if errors:
        raise RuntimeError(f"C1-R1 worker failed ({len(errors)} exception(s))") from errors[0]


class IndependentCursorHarness:
    """Open real pooled cursors and temporarily route recovery cursors to them."""

    def __init__(self, database_name, db_connect, registry, lock_ms=5000,
                 statement_ms=15000):
        self.database_name = database_name
        self.db_connect = db_connect
        self.registry = registry
        self.lock_ms = lock_ms
        self.statement_ms = statement_ms

    @contextmanager
    def real_registry_cursors(self):
        """Override TransactionCase's registry TestCursor substitution safely."""
        def real_cursor(readonly=False):
            del readonly
            return self.db_connect(self.database_name).cursor()

        with patch.object(self.registry, "cursor", real_cursor):
            yield

    @contextmanager
    def transaction(self):
        """Yield one independent Odoo pooled cursor with bounded SQL waits."""
        cursor = self.db_connect(self.database_name).cursor()
        try:
            set_connection_timeouts(cursor, self.lock_ms, self.statement_ms)
            yield cursor
            cursor.commit()
        except BaseException:
            cursor.rollback()
            raise
        finally:
            cursor.close()


class RaceOrdering:
    """Two deterministic gate arrangements used by future DB race cases."""

    def __init__(self, timeout=30):
        if timeout <= 0:
            raise ValueError("Race timeout must be positive")
        self.timeout = timeout
        self.both_at_lookup = threading.Barrier(2)
        self.loser_snapshot_taken = threading.Event()
        self.release_loser = threading.Event()
        self.winner_committed = threading.Event()

    def both_requests_reach_lookup(self, *_identity):
        wait_barrier(self.both_at_lookup, "both after-lookup hooks", self.timeout)

    def hold_loser_after_lookup(self):
        self.loser_snapshot_taken.set()
        wait_event(self.release_loser, "loser release after winner commit", self.timeout)

    def mark_winner_committed(self):
        self.winner_committed.set()

    def release_loser_after_winner(self):
        wait_event(self.winner_committed, "winner commit", self.timeout)
        self.release_loser.set()


@contextmanager
def registry_seams(registry, after_lookup=None, recovery_observer=None):
    """Install and always restore in-process C1 seams."""
    with ExitStack() as stack:
        stack.enter_context(patch.object(
            registry, "_c1r1_after_lookup_hook", after_lookup, create=True))
        stack.enter_context(patch.object(
            registry, "_c1r1_recovery_observer", recovery_observer, create=True))
        yield
