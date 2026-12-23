"""Pure tests for the opt-in C1-R1 harness primitives."""

import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import payment_initiate_race_worker as initiate_worker  # noqa: E402
import payment_method_race_worker as race_worker  # noqa: E402
from c1_r1_harness import (  # noqa: E402
    cancel_worker_cursors,
    collect_worker_summaries,
    capture_worker_stacks,
    IndependentCursorHarness,
    RaceOrdering,
    raise_worker_errors,
    registry_seams,
    require_disposable_database,
    set_connection_timeouts,
    wait_barrier,
    wait_event,
    join_workers,
    join_workers_until,
)


class TestDisposableGuard(unittest.TestCase):
    def test_missing_opt_in_refuses(self):
        with self.assertRaisesRegex(RuntimeError, "opt in"):
            require_disposable_database("odoo_c1r1_disposable_x", {})

    def test_non_disposable_or_mismatched_database_refuses(self):
        for requested, configured in (
            ("production", "production"),
            ("odoo_c1r1_disposable_a", "odoo_c1r1_disposable_b"),
        ):
            with self.subTest(requested=requested), self.assertRaises(RuntimeError):
                require_disposable_database(
                    configured, {"KNK_C1R1_DISPOSABLE_DB": requested})

    def test_exact_explicit_disposable_database_is_accepted(self):
        name = "odoo_c1r1_disposable_run42"
        self.assertEqual(require_disposable_database(
            name, {"KNK_C1R1_DISPOSABLE_DB": name}), name)


class TestRun10WorkerDatabaseGuard(unittest.TestCase):
    """Standalone worker guard: exact Run10 name + exact opt-in, fail closed."""

    NAME = race_worker.RUN10_DATABASE_NAME
    OPT = race_worker.OPT_IN_ENV
    ARGV = ["--provider-id", "7", "--marker-name", "m",
            "--config", "c", "--data-dir", "d"]

    def test_constants_match_parent_convention(self):
        self.assertEqual(self.NAME, "knk_abook_disposable_d3513e3_run10")
        self.assertEqual(self.OPT, "KNK_PAYMENT_METHOD_RACE_DB")

    def test_exact_name_and_opt_in_accepted(self):
        self.assertEqual(
            race_worker.require_run10_database(self.NAME, {self.OPT: self.NAME}),
            self.NAME)

    def test_name_without_opt_in_rejected(self):
        for environ in ({}, {self.OPT: ""}, {"OTHER": self.NAME}):
            with self.subTest(environ=environ):
                with self.assertRaisesRegex(RuntimeError, "refused"):
                    race_worker.require_run10_database(self.NAME, environ)

    def test_name_with_wrong_opt_in_rejected(self):
        for value in ("knk_abook_disposable_d3513e3_run08", "postgres",
                      self.NAME + "x", " " + self.NAME):
            with self.subTest(value=value):
                with self.assertRaises(RuntimeError):
                    race_worker.require_run10_database(self.NAME, {self.OPT: value})

    def test_other_database_names_rejected_with_exact_opt_in(self):
        for name in ("knk_abook_disposable_d3513e3_run08",  # Run08
                     "postgres", "odoo", "production", ""):  # protected/default
            with self.subTest(name=name):
                with self.assertRaises(RuntimeError):
                    race_worker.require_run10_database(name, {self.OPT: self.NAME})

    def test_prefix_suffix_and_case_variants_rejected(self):
        for name in (self.NAME + "x", "x" + self.NAME, self.NAME[:-1],
                     self.NAME.upper(), self.NAME + " ", " " + self.NAME):
            with self.subTest(name=name):
                with self.assertRaises(RuntimeError):
                    race_worker.require_run10_database(name, {self.OPT: self.NAME})

    def test_missing_database_argument_rejected(self):
        with self.assertRaises(SystemExit) as caught:
            race_worker.main(list(self.ARGV))
        self.assertNotEqual(caught.exception.code, 0)

    def test_main_entry_point_rejects_before_database_access(self):
        # main() must refuse through the real entry path, not only via helper.
        argv = ["--database", "postgres", *self.ARGV]
        with patch.dict(os.environ, {self.OPT: self.NAME}):
            with self.assertRaisesRegex(RuntimeError, "refused"):
                race_worker.main(argv)
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "refused"):
                race_worker.main(["--database", self.NAME, *self.ARGV])


class TestRun27InitiateWorkerDatabaseGuard(unittest.TestCase):
    """Initiate-race worker guard: exact Run27 name + exact opt-in, fail closed."""

    NAME = initiate_worker.RUN27_DATABASE_NAME
    OPT = initiate_worker.OPT_IN_ENV
    ARGV = ["--role", "worker-a", "--booking-id", "1", "--customer-id", "2",
            "--idempotency-key", "k", "--run-token", "t",
            "--rendezvous-dir", "/tmp/r", "--sync-mode", "start-gate",
            "--config", "c", "--data-dir", "d"]

    def test_constants_and_exact_acceptance(self):
        self.assertEqual(self.NAME, "knk_abook_disposable_d3513e3_run27")
        self.assertEqual(self.OPT, "KNK_PAYMENT_INITIATE_RACE_DB")
        self.assertEqual(
            initiate_worker.require_run27_database(self.NAME, {self.OPT: self.NAME}),
            self.NAME)

    def test_prior_runs_and_protected_names_rejected(self):
        for name in ("knk_abook_disposable_d3513e3_run19",
                     "knk_abook_disposable_d3513e3_run18",
                     "knk_abook_disposable_d3513e3_run17",
                     "knk_abook_disposable_d3513e3_run16",
                     "knk_abook_disposable_d3513e3_run15",
                     "knk_abook_disposable_d3513e3_run14",
                     "knk_abook_disposable_d3513e3_run13",
                     "knk_abook_disposable_d3513e3_run12",
                     "knk_abook_disposable_d3513e3_run11",
                     "knk_abook_disposable_d3513e3_run10",
                     "knk_abook_disposable_d3513e3_run09",
                     "knk_abook_disposable_d3513e3_run08",
                     "abook20_e2_base", "postgres", self.NAME + "x"):
            with self.subTest(name=name):
                with self.assertRaises(RuntimeError):
                    initiate_worker.require_run27_database(name, {self.OPT: self.NAME})

    def test_missing_or_wrong_opt_in_rejected(self):
        for environ in ({}, {self.OPT: "knk_abook_disposable_d3513e3_run14"}):
            with self.subTest(environ=environ):
                with self.assertRaises(RuntimeError):
                    initiate_worker.require_run27_database(self.NAME, environ)

    def test_main_entry_point_rejects_before_database_access(self):
        argv = ["--database", "knk_abook_disposable_d3513e3_run14", *self.ARGV]
        with patch.dict(os.environ, {self.OPT: self.NAME}):
            with self.assertRaisesRegex(RuntimeError, "refused"):
                initiate_worker.main(argv)

    def test_addon_imports_only_after_config_and_registry(self):
        # Regression (Run15): addon imports before parse_config() raised
        # ModuleNotFoundError because addons_path was not yet registered.
        source = Path(initiate_worker.__file__).read_text()
        guard_at = source.index("require_run27_database(args.database)")
        parse_at = source.index("config.parse_config([")
        registry_at = source.index("registry = Registry(args.database)")
        addon_at = source.index(
            "from odoo.addons.knk_appointment_booking_payment.models.payment_intent import")
        self.assertLess(guard_at, parse_at)
        self.assertLess(parse_at, registry_at)
        self.assertLess(registry_at, addon_at)


class TestWorkerEntrypointAndEvidence(unittest.TestCase):
    """Run16 regressions: worker exit semantics + collect-before-assert."""

    @staticmethod
    def _event(**payload):
        import json as _json
        return "RACE_EVENT " + _json.dumps(payload)

    def test_successful_worker_exit_remains_zero(self):
        self.assertEqual(initiate_worker.entrypoint(lambda: 0), 0)

    def test_nonzero_system_exit_remains_nonzero(self):
        def boom():
            raise SystemExit(3)
        with self.assertRaises(SystemExit) as caught:
            initiate_worker.entrypoint(boom)
        self.assertEqual(caught.exception.code, 3)

    def test_genuine_exception_remains_failure(self):
        def boom():
            raise RuntimeError("synthetic worker failure")
        with self.assertRaises(SystemExit) as caught:
            initiate_worker.entrypoint(boom)
        self.assertEqual(caught.exception.code, 1)

    def test_both_summaries_collected_when_worker_a_exits_nonzero(self):
        outputs = {
            "worker-a": self._event(kind="summary", summary={
                "role": "worker-a", "outcome": "ok", "marker_ids": [11]}),
            "worker-b": self._event(kind="summary", summary={
                "role": "worker-b", "outcome": "domain_error", "marker_ids": [12]}),
        }
        summaries, marker_ids, errors = collect_worker_summaries(
            outputs, {"worker-a": 1, "worker-b": 0})
        self.assertEqual(set(summaries), {"worker-a", "worker-b"})
        self.assertEqual(marker_ids, [11, 12])
        # Collection is not acceptance: the nonzero exit is an explicit error.
        self.assertTrue(any("worker-a" in e and "exited 1" in e for e in errors))

    def test_missing_summary_reported_without_skipping_other_evidence(self):
        outputs = {
            "worker-a": "no events at all",
            "worker-b": self._event(kind="summary", summary={
                "role": "worker-b", "outcome": "ok", "marker_ids": [7]}),
        }
        summaries, marker_ids, errors = collect_worker_summaries(
            outputs, {"worker-a": 0, "worker-b": 0})
        self.assertEqual(set(summaries), {"worker-b"})
        self.assertEqual(marker_ids, [7])
        self.assertTrue(any("worker-a" in e and "no summary" in e for e in errors))

    def test_malformed_summary_reported_without_skipping_other_evidence(self):
        outputs = {
            "worker-a": "RACE_EVENT {not json",
            "worker-b": self._event(kind="summary", summary={
                "role": "worker-b", "outcome": "ok", "marker_ids": [9, 9]}),
        }
        summaries, marker_ids, errors = collect_worker_summaries(
            outputs, {"worker-a": 1, "worker-b": 0})
        self.assertEqual(set(summaries), {"worker-b"})
        self.assertEqual(marker_ids, [9])  # duplicates deduplicated
        self.assertTrue(any("malformed" in e for e in errors))
        self.assertTrue(any("worker-a" in e and "no summary" in e for e in errors))


class TestWorkerSummaryBuilder(unittest.TestCase):
    """Fix A (Run17): summary must work for recordset and recovery DTO."""

    class _RecordsetIntent:
        id = 7
        transaction_id = type("_Tx", (), {"id": 42})()

        def to_payment_dto(self):
            return {"provider_order_id": "order_recordset", "state": "provider_order_bound"}

    class _RecoveryIntent:
        id = 9

        def to_payment_dto(self):
            return {"provider_order_id": "order_recovery", "state": "provider_order_bound"}

    def test_recordset_shape_uses_dto_and_relation(self):
        summary = initiate_worker.build_ok_summary(
            self._RecordsetIntent(), role="worker-a", token="created",
            local_order_calls=1, marker_ids=[11], recovered=False)
        self.assertEqual(summary["intent_id"], 7)
        self.assertEqual(summary["order_id"], "order_recordset")
        self.assertEqual(summary["transaction_id"], 42)
        self.assertEqual(summary["marker_ids"], [11])
        self.assertFalse(summary["recovered"])

    def test_recovery_shape_uses_dto_and_supplied_transaction(self):
        summary = initiate_worker.build_ok_summary(
            self._RecoveryIntent(), role="worker-b", token="replay",
            local_order_calls=0, marker_ids=[], recovered=True, transaction_id=55)
        self.assertEqual(summary["intent_id"], 9)
        self.assertEqual(summary["order_id"], "order_recovery")
        self.assertEqual(summary["transaction_id"], 55)
        self.assertTrue(summary["recovered"])

    def test_recovery_shape_without_supplied_transaction_does_not_crash(self):
        summary = initiate_worker.build_ok_summary(
            self._RecoveryIntent(), role="worker-b", token="replay",
            local_order_calls=0, marker_ids=[], recovered=True)
        self.assertIsNone(summary["transaction_id"])
        self.assertEqual(summary["order_id"], "order_recovery")

    def test_parent_counts_materialize_plain_data(self):
        # Fix B (Run17): _fresh_env_counts must not return live recordsets
        # bound to a closed cursor; runtime proof is Run18 acceptance.
        source = Path(initiate_worker.__file__).with_name(
            "test_payment_lifecycle_integration.py").read_text()
        helper = source.split("def _fresh_env_counts", 1)[1].split(
            "def test_concurrent_same_booking", 1)[0]
        self.assertIn('"intent_ids": list(intents.ids)', helper)
        self.assertIn('"marker_ids": list(markers.ids)', helper)
        self.assertNotIn("return intents, markers", helper)


class TestWaitAndFailureHandling(unittest.TestCase):
    def test_connection_timeouts_are_set_and_invalid_values_rejected(self):
        cursor = Mock()
        set_connection_timeouts(cursor, 123, 456)
        self.assertEqual(cursor.execute.call_args_list[0].args,
                         ("SELECT set_config('lock_timeout', %s, true)", ("123ms",)))
        self.assertEqual(cursor.execute.call_args_list[1].args,
                         ("SELECT set_config('statement_timeout', %s, true)",
                          ("456ms",)))
        with self.assertRaises(ValueError):
            set_connection_timeouts(cursor, 0, 456)

    def test_event_and_barrier_timeouts_propagate(self):
        with self.assertRaisesRegex(TimeoutError, "event"):
            wait_event(threading.Event(), "event", 0.001)
        barrier = threading.Barrier(2)
        with self.assertRaisesRegex(TimeoutError, "barrier"):
            wait_barrier(barrier, "barrier", 0.001)

    def test_live_worker_and_worker_exception_fail(self):
        thread = threading.Thread(target=lambda: threading.Event().wait(0.1),
                                  name="stuck-worker")
        thread.start()
        with self.assertRaisesRegex(TimeoutError, "stuck-worker"):
            join_workers([thread], 0.001)
        thread.join(1)
        error = ValueError("worker detail")
        with self.assertRaisesRegex(RuntimeError, "worker failed") as caught:
            raise_worker_errors([error])
        self.assertIs(caught.exception.__cause__, error)
        raise_worker_errors([])

    def test_join_workers_until_uses_one_shared_deadline(self):
        release = threading.Event()
        threads = [threading.Thread(target=release.wait, name=f"bounded-{i}")
                   for i in range(2)]
        for thread in threads:
            thread.start()
        deadline = time.monotonic() + 0.03
        live = join_workers_until(threads, deadline)
        self.assertEqual({thread.name for thread in live}, {"bounded-0", "bounded-1"})
        self.assertLessEqual(time.monotonic(), deadline + 0.15)
        release.set()
        for thread in threads:
            thread.join(1)
        self.assertFalse(any(thread.is_alive() for thread in threads))

    def test_worker_stack_capture_and_postgres_cancel_are_observable(self):
        ready = threading.Event()
        release = threading.Event()

        def blocked_worker():
            ready.set()
            release.wait()

        thread = threading.Thread(target=blocked_worker, name="phase-worker")
        thread.start()
        self.assertTrue(ready.wait(1))
        stacks = capture_worker_stacks([thread], {"phase-worker": "waiting"},
                                       {"phase-worker": 1234})
        self.assertIn("worker=phase-worker phase=waiting backend_pid=1234", stacks)
        self.assertIn("blocked_worker", stacks)

        class FakeConnection:
            def __init__(self):
                self.cancel_count = 0

            def cancel(self):
                self.cancel_count += 1

        class FakeCursor:
            def __init__(self):
                self._cnx = FakeConnection()

        cursor = FakeCursor()
        self.assertEqual(cancel_worker_cursors([("phase-worker", cursor)]), [])
        self.assertEqual(cursor._cnx.cancel_count, 1)
        release.set()
        thread.join(1)
        self.assertFalse(thread.is_alive())


class TestCursorAndPatchRestoration(unittest.TestCase):
    def test_independent_cursor_factory_routes_registry_and_closes_transactions(self):
        cursors = []

        class FakeCursor:
            def __init__(self):
                self.calls = []

            def execute(self, *args):
                self.calls.append(args)

            def commit(self):
                self.calls.append(("commit",))

            def rollback(self):
                self.calls.append(("rollback",))

            def close(self):
                self.calls.append(("close",))

        class FakeConnection:
            def cursor(self):
                result = FakeCursor()
                cursors.append(result)
                return result

        class Registry:
            def cursor(self):
                return "original"

        registry = Registry()
        original = registry.cursor
        db_connect = Mock(return_value=FakeConnection())
        harness = IndependentCursorHarness("odoo_c1r1_disposable_x", db_connect,
                                           registry)
        with harness.real_registry_cursors():
            a = registry.cursor()
            b = registry.cursor()
            self.assertIsNot(a, b)
            with harness.transaction() as c:
                self.assertIsNot(c, a)
        self.assertEqual(registry.cursor(), "original")
        self.assertEqual(original(), "original")
        self.assertEqual(cursors[-1].calls[-1], ("close",))
        self.assertIn(("commit",), cursors[-1].calls)
        self.assertEqual(db_connect.call_count, 3)

    def test_registry_seams_restore_after_exception(self):
        class Registry:
            _c1r1_after_lookup_hook = "prior-hook"
            _c1r1_recovery_observer = "prior-observer"

        registry = Registry()
        with self.assertRaisesRegex(ValueError, "sentinel"):
            with registry_seams(registry, lambda: None, lambda: None):
                self.assertTrue(callable(registry._c1r1_after_lookup_hook))
                raise ValueError("sentinel")
        self.assertEqual(registry._c1r1_after_lookup_hook, "prior-hook")
        self.assertEqual(registry._c1r1_recovery_observer, "prior-observer")

    def test_both_ordering_gates_are_available(self):
        ordering = RaceOrdering(timeout=0.1)
        self.assertTrue(ordering.loser_snapshot_taken.is_set() is False)
        self.assertTrue(ordering.release_loser.is_set() is False)
        ordering.mark_winner_committed()
        ordering.release_loser_after_winner()
        self.assertTrue(ordering.winner_committed.is_set())
        self.assertTrue(ordering.release_loser.is_set())


if __name__ == "__main__":
    unittest.main()
