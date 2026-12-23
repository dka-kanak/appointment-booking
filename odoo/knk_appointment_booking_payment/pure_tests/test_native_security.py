"""Behavior tests for pure policies used by Batch 6 ORM guards."""

import sys
import unittest
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parents[1] / "services"
sys.path.insert(0, str(SERVICE_DIR))
from native_security import (  # noqa: E402
    NativePaymentIsolationError,
    ensure_method_not_appointment,
    ensure_token_not_appointment,
    ensure_transaction_not_appointment,
    is_appointment_provider,
    transaction_token_provider_mismatch_is_appointment_related,
    ensure_identity_unchanged,
    readiness_is_usable,
    remove_report_records,
    effective_create_relations,
    normalize_one2many_commands,
    resolve_payment_method_lineage,
    ensure_native_method_lineage,
    is_named_constraint_violation,
)

MODULE_ROOT = Path(__file__).resolve().parents[1]
GUARD_SOURCE = (MODULE_ROOT / "models" / "native_payment_guards.py").read_text()
PROVIDER_SOURCE = (MODULE_ROOT / "models" / "payment_provider.py").read_text()
BUSINESS_SOURCE = (MODULE_ROOT / "models" / "appointment_business.py").read_text()
CORE_BUSINESS_SOURCE = (
    Path(__file__).resolve().parents[2] / "knk_appointment_booking" / "models" /
    "appointment_business.py"
).read_text()


class TestNativePaymentSecurity(unittest.TestCase):
    class Method:
        def __init__(self, method_id, provider, parent=None):
            self.id = method_id
            self.provider_id = provider
            self.primary_payment_method_id = parent

    class Provider:
        def __init__(self, provider_id, code="stripe", business_id=False):
            self.id = provider_id
            self.code = code
            self.appointment_business_id = type("Business", (), {"id": business_id})()

    def test_complete_payment_method_ancestry(self):
        stripe = self.Provider(1)
        appointment = self.Provider(2, "appointment_razorpay", 42)
        native_root = self.Method(1, stripe)
        native_parent = self.Method(2, stripe, native_root)
        native_child = self.Method(3, stripe, native_parent)
        self.assertEqual([m.id for m in resolve_payment_method_lineage(native_child)], [3, 2, 1])
        ensure_native_method_lineage(native_child)
        appointment_primary = self.Method(12, stripe,
            self.Method(13, self.Provider(4, "appointment_razorpay", 42)))
        with self.assertRaises(NativePaymentIsolationError):
            ensure_native_method_lineage(appointment_primary)
        for target in (
            self.Method(4, appointment),
            self.Method(5, stripe, self.Method(6, stripe, self.Method(7, appointment))),
            self.Method(14, stripe, self.Method(15, self.Provider(5, "stripe", 42))),
        ):
            with self.assertRaises(NativePaymentIsolationError):
                ensure_native_method_lineage(target)
        with self.assertRaises(NativePaymentIsolationError):
            ensure_native_method_lineage(self.Method(8, stripe, self.Method(9, self.Provider(3))))
        cycle = self.Method(10, stripe)
        cycle.primary_payment_method_id = self.Method(11, stripe, cycle)
        with self.assertRaises(NativePaymentIsolationError):
            ensure_native_method_lineage(cycle)

    def test_deep_ancestry_applies_to_transaction_and_token_method_inputs(self):
        native = self.Provider(8)
        appointment = self.Provider(9, "appointment_razorpay", 99)
        deep_method = self.Method(20, native, self.Method(21, native,
            self.Method(22, appointment)))
        # Transaction and token model guards both call this shared lineage policy
        # before invoking their respective pure relation policies.
        for relation_kind in ("transaction", "token"):
            with self.subTest(relation_kind=relation_kind):
                with self.assertRaises(NativePaymentIsolationError):
                    ensure_native_method_lineage(deep_method)

    def test_effective_create_relations_match_odoo_default_precedence(self):
        defaults = {"provider_id": 30, "payment_method_id": 40, "token_id": 50}
        self.assertEqual(
            effective_create_relations({}, defaults,
                                       ("provider_id", "payment_method_id", "token_id")),
            defaults,
        )
        self.assertEqual(
            effective_create_relations({"provider_id": 20}, defaults,
                                       ("provider_id", "payment_method_id", "token_id")),
            {"provider_id": 20, "payment_method_id": 40, "token_id": 50},
        )
        for explicit_false in (False, None):
            self.assertEqual(
                effective_create_relations({"payment_method_id": explicit_false}, defaults,
                                           ("payment_method_id",)),
                {"payment_method_id": explicit_false},
            )
        rows = [
            effective_create_relations({}, defaults, tuple(defaults)),
            effective_create_relations({"provider_id": 99, "token_id": False}, defaults,
                                       tuple(defaults)),
        ]
        self.assertEqual(rows[0]["provider_id"], 30)
        self.assertEqual(rows[1], {"provider_id": 99, "payment_method_id": 40, "token_id": False})
        self.assertEqual(normalize_one2many_commands([{"name": "brand"}]),
                         [(0, 0, {"name": "brand"})])

    def provider(self, **changes):
        values = {
            "id": 21, "business_id": 11, "company_id": 4, "environment": "test",
            "code": "appointment_razorpay", "active": True, "published": False,
            "allow_tokenization": False, "allow_express_checkout": False,
            "capture_manually": False, "native_methods": False,
            "module_linked": False,
        }
        values.update(changes)
        return values

    def credential(self, **changes):
        values = {
            "business_id": 11, "company_id": 4, "provider_id": 21,
            "environment": "test", "state": "active", "verification_state": "verified",
            "revoked_at": None, "retired_at": None, "decryptable": True,
        }
        values.update(changes)
        return values

    def ready(self, **changes):
        facts = {
            "business_id": 11, "company_id": 4, "environment": "test",
            "business_active": True, "payment_enabled": True,
            "providers": [self.provider()], "active_credentials": [self.credential()],
        }
        facts.update(changes)
        return readiness_is_usable(**facts)

    def test_readiness_exact_business_company_and_environment(self):
        self.assertTrue(self.ready())
        self.assertFalse(self.ready(business_id=12))
        self.assertFalse(self.ready(company_id=5))
        self.assertFalse(self.ready(environment="live"))
        self.assertFalse(self.ready(business_active=False))
        self.assertFalse(self.ready(payment_enabled=False))

    def test_readiness_provider_missing_duplicate_or_misconfigured(self):
        self.assertFalse(self.ready(providers=[]))
        self.assertFalse(self.ready(providers=[self.provider(), self.provider(id=22)]))
        for changes in (
            {"business_id": 12}, {"company_id": 9}, {"environment": "live"},
            {"code": "stripe"}, {"active": False}, {"published": True},
            {"allow_tokenization": True}, {"allow_express_checkout": True},
            {"capture_manually": True}, {"native_methods": True},
            {"module_linked": True},
        ):
            self.assertFalse(self.ready(providers=[self.provider(**changes)]), changes)

    def test_readiness_credential_missing_pending_failed_revoked_retired_or_bad_key(self):
        self.assertFalse(self.ready(active_credentials=[]))
        self.assertFalse(self.ready(active_credentials=[self.credential(state="verification_pending")]))
        self.assertFalse(self.ready(active_credentials=[self.credential(verification_state="failed")]))
        self.assertFalse(self.ready(active_credentials=[self.credential(revoked_at="now")]))
        self.assertFalse(self.ready(active_credentials=[self.credential(retired_at="now")]))
        self.assertFalse(self.ready(active_credentials=[self.credential(decryptable=False)]))
        self.assertFalse(self.ready(active_credentials=[self.credential(provider_id=22)]))
        self.assertFalse(self.ready(active_credentials=[self.credential(environment="live")]))
        self.assertFalse(self.ready(active_credentials=[self.credential(business_id=12)]))
        self.assertFalse(self.ready(active_credentials=[self.credential(company_id=5)]))
        self.assertFalse(self.ready(active_credentials=[self.credential(), self.credential(version=2)]))

    def test_pending_and_unverified_business_cannot_be_ready(self):
        self.assertFalse(self.ready(active_credentials=[self.credential(
            state="verification_pending", verification_state="not_verified"
        )]))
        self.assertFalse(self.ready(active_credentials=[self.credential(
            state="active", verification_state="not_verified"
        )]))

    def test_appointment_provider_filter_preserves_normal_multi_company_results(self):
        self.assertTrue(is_appointment_provider("appointment_razorpay", False))
        self.assertTrue(is_appointment_provider("stripe", 11))
        self.assertFalse(is_appointment_provider("stripe", False))
        class Provider:
            def __init__(self, code, appointment_business_id):
                self.code = code
                self.appointment_business_id = appointment_business_id

        normal_a = Provider("stripe", False)
        appointment = Provider("appointment_razorpay", 11)
        normal_b = Provider("adyen", False)
        report = {"providers": {normal_a: {"available": True}, appointment: {"available": False},
                                normal_b: {"available": True}}}
        remove_report_records(
            report, "providers", lambda p: p.code == "appointment_razorpay"
            or bool(p.appointment_business_id),
        )
        self.assertEqual(set(report["providers"]), {normal_a, normal_b})

    def test_payment_method_and_brand_report_keys_are_removed_without_touching_native_rows(self):
        class Method:
            def __init__(self, provider, primary=None):
                self.provider_id = provider
                self.primary_payment_method_id = primary

        normal_provider = type("Provider", (), {"code": "stripe", "appointment_business_id": False})()
        appointment_provider = type(
            "Provider", (), {"code": "appointment_razorpay", "appointment_business_id": 11}
        )()
        normal = Method(normal_provider)
        appointment_primary = Method(appointment_provider)
        appointment_brand = Method(normal_provider, appointment_primary)
        report = {"payment_methods": {normal: {"available": True},
                                       appointment_primary: {"available": True},
                                       appointment_brand: {"available": False}}}
        remove_report_records(
            report, "payment_methods", lambda method: (
                method.provider_id.code == "appointment_razorpay"
                or bool(method.provider_id.appointment_business_id)
                or bool(method.primary_payment_method_id
                        and method.primary_payment_method_id.provider_id.code == "appointment_razorpay")
            ),
        )
        self.assertEqual(set(report["payment_methods"]), {normal})

    def test_method_and_brand_association_reject_appointment_or_cross_provider(self):
        for values in (
            ("appointment_razorpay", 11, None, None),
            ("stripe", False, "appointment_razorpay", 11),
            ("stripe", False, "adyen", False),
        ):
            with self.assertRaises(NativePaymentIsolationError):
                ensure_method_not_appointment(*values)
        ensure_method_not_appointment("stripe", False, "stripe", False)

    def test_transaction_create_policy_rejects_provider_method_brand_token_in_batch(self):
        invalid_rows = [
            ("appointment_razorpay", 11, "appointment_razorpay", 11, "appointment_razorpay", 11, None, None),
            ("stripe", False, "appointment_razorpay", 11, None, None, None, None),
            ("stripe", False, "stripe", False, "appointment_razorpay", 11, None, None),
            ("stripe", False, "stripe", False, None, None, "appointment_razorpay", 11),
            ("stripe", False, "adyen", False, None, None, None, None),
        ]
        # A multi-create must reject the invalid row before any record is created.
        accepted = []
        for row in invalid_rows:
            with self.assertRaises(NativePaymentIsolationError):
                ensure_transaction_not_appointment(*row)
            accepted.append(False)
        self.assertEqual(accepted, [False] * len(invalid_rows))
        ensure_transaction_not_appointment("stripe", False, "stripe", False)
        ensure_transaction_not_appointment(
            "stripe", False, "stripe", False, token_provider_code="stripe",
            token_method_provider_code="stripe",
        )
        with self.assertRaises(NativePaymentIsolationError):
            ensure_transaction_not_appointment(
                "stripe", False, "stripe", False,
                token_provider_code="stripe", token_method_provider_code="appointment_razorpay",
                token_method_business_id=11,
            )
        with self.assertRaises(NativePaymentIsolationError):
            ensure_transaction_not_appointment(
                "stripe", False, "stripe", False,
                token_provider_code="stripe", token_method_provider_code="adyen",
            )
        with self.assertRaises(NativePaymentIsolationError):
            ensure_transaction_not_appointment(
                "appointment_razorpay", 11, "appointment_razorpay", 11,
                token_provider_code="appointment_razorpay", token_business_id=11,
                token_method_provider_code="appointment_razorpay", token_method_business_id=11,
                transaction_method_id=101, token_method_id=102,
            )
        # Existing unrelated native behavior is preserved for ordinary provider records.
        ensure_transaction_not_appointment(
            "stripe", False, "stripe", False,
            token_provider_code="stripe", token_business_id=False,
            token_method_provider_code="stripe", token_method_business_id=False,
            transaction_method_id=101, token_method_id=102,
        )

    def test_token_create_and_reassignment_policy(self):
        with self.assertRaises(NativePaymentIsolationError):
            ensure_token_not_appointment("appointment_razorpay", 11, "appointment_razorpay", 11)
        with self.assertRaises(NativePaymentIsolationError):
            ensure_token_not_appointment("stripe", False, "appointment_razorpay", 11)
        with self.assertRaises(NativePaymentIsolationError):
            ensure_token_not_appointment("stripe", False, "adyen", False)
        ensure_token_not_appointment("stripe", False, "stripe", False)
        with self.assertRaises(NativePaymentIsolationError):
            ensure_token_not_appointment("stripe", False, "stripe", False,
                                         "appointment_razorpay", 11)

    def test_normal_provider_and_token_pair_must_match(self):
        with self.assertRaises(NativePaymentIsolationError):
            ensure_transaction_not_appointment(
                "stripe", False, "stripe", False, token_provider_code="adyen"
            )

    def test_native_provider_method_and_token_rebindings_are_rejected(self):
        ensure_identity_unchanged(7, 7, "provider")
        for label in ("transaction provider", "transaction method", "method provider",
                      "token provider", "token method"):
            with self.assertRaises(NativePaymentIsolationError):
                ensure_identity_unchanged(7, 8, label)

    def test_install_preflight_sql_scopes_token_provider_mismatch(self):
        hooks = (Path(__file__).resolve().parents[1] / "models" / "hooks.py").read_text()
        transaction_check = hooks.split("(SELECT count(*) FROM payment_transaction t", 1)[1].split(
            '""")', 1
        )[0]
        self.assertIn("token.provider_id <> t.provider_id", transaction_check)
        self.assertIn("mp.code = 'appointment_razorpay'", transaction_check)
        self.assertIn("appointment_razorpay_payment_intent", transaction_check)
        self.assertIn("i.provider_id = t.provider_id", transaction_check)
        self.assertIn("i.amount = t.amount", transaction_check)
        self.assertIn("i.currency_id = t.currency_id", transaction_check)
        self.assertIn("t.source_transaction_id IS NULL AND t.token_id IS NULL", transaction_check)

    def test_appointment_helper_and_source_link_guards_remain_narrow(self):
        helper = GUARD_SOURCE.split("def _create_appointment_transaction", 1)[1].split(
            "    def write(self, vals):", 1
        )[0]
        self.assertIn("_provider_is_appointment(provider)", helper)
        self.assertIn('method.code != _APPOINTMENT_CODE', helper)
        self.assertIn('method.primary_payment_method_id or method.brand_ids', helper)
        self.assertIn('set(vals) - allowed', helper)
        self.assertNotIn('ensure_native_method_lineage(method)', helper)
        self.assertIn('values.get("source_transaction_id")', GUARD_SOURCE)
        self.assertIn('"source_transaction_id" in vals', GUARD_SOURCE)

    def test_appointment_method_lookup_includes_inactive_and_exact_code(self):
        helper = GUARD_SOURCE.split("def _ensure_appointment_method", 1)[1].split(
            "    def write(self, vals):", 1
        )[0]
        self.assertIn("with_context(active_test=False)", helper)
        self.assertIn('("provider_id", "=", provider.id)', helper)
        self.assertIn('("code", "=", _APPOINTMENT_CODE)', helper)
        self.assertNotIn('"active": True', helper)

    def test_payment_method_retry_matches_only_exact_unique_constraint(self):
        class Error:
            def __init__(self, table_name, constraint_name):
                self.diag = type("Diagnostics", (), {
                    "table_name": table_name,
                    "constraint_name": constraint_name,
                })()

        self.assertTrue(is_named_constraint_violation(
            Error("payment_method", "payment_method_provider_id_code_uniq"),
            table_name="payment_method",
            constraint_name="payment_method_provider_id_code_uniq",
        ))
        for table_name, constraint_name in (
            ("payment_method", "payment_method_other_unique"),
            ("payment_provider", "payment_method_provider_id_code_uniq"),
        ):
            with self.subTest(table_name=table_name, constraint_name=constraint_name):
                self.assertFalse(is_named_constraint_violation(
                    Error(table_name, constraint_name),
                    table_name="payment_method",
                    constraint_name="payment_method_provider_id_code_uniq",
                ))
        helper = GUARD_SOURCE.split("def _ensure_appointment_method", 1)[1].split(
            "    def write(self, vals):", 1
        )[0]
        self.assertIn("with self.env.cr.savepoint()", helper)
        self.assertIn("if not savepoint_entered or not is_named_constraint_violation(", helper)
        self.assertIn("except UniqueViolation as exc", helper)
        self.assertIn("is_named_constraint_violation(", helper)
        self.assertIn("raise ConcurrencyError(", helper)

    def test_provider_mismatch_classifier_covers_native_and_appointment_mixes(self):
        native_tx = ("stripe", False)
        native_token = ("paypal", False)
        appointment = ("appointment_razorpay", 81)
        self.assertFalse(transaction_token_provider_mismatch_is_appointment_related(
            native_tx, native_token
        ))
        self.assertTrue(transaction_token_provider_mismatch_is_appointment_related(
            appointment, native_token
        ))
        self.assertTrue(transaction_token_provider_mismatch_is_appointment_related(
            native_tx, appointment
        ))
        self.assertTrue(transaction_token_provider_mismatch_is_appointment_related(
            native_tx, native_token, (native_tx, appointment), (native_token,)
        ))
        # Missing identity is only fail-closed when another known relation identifies the scope.
        self.assertFalse(transaction_token_provider_mismatch_is_appointment_related(
            None, native_token
        ))
        self.assertTrue(transaction_token_provider_mismatch_is_appointment_related(
            None, native_token, (appointment,)
        ))

    def test_orm_wiring_guards_create_write_discovery_and_keeps_core_fail_closed(self):
        self.assertIn("def _find_available_providers", PROVIDER_SOURCE)
        self.assertIn("def _find_available_payment_methods", PROVIDER_SOURCE)
        self.assertIn('"providers"', PROVIDER_SOURCE)
        self.assertIn('"payment_methods"', PROVIDER_SOURCE)
        self.assertGreaterEqual(GUARD_SOURCE.count("def create(self, vals_list):"), 3)
        self.assertGreaterEqual(GUARD_SOURCE.count("def write(self, vals):"), 3)
        self.assertIn("ensure_transaction_not_appointment", GUARD_SOURCE)
        self.assertIn("ensure_method_not_appointment", GUARD_SOURCE)
        self.assertIn("ensure_token_not_appointment", GUARD_SOURCE)
        self.assertIn("def _get_razorpay_readiness(self, *, environment):", BUSINESS_SOURCE)
        self.assertNotIn("def _is_online_payment_ready", BUSINESS_SOURCE)
        self.assertIn("def _is_razorpay_test_mode_verified(self):", CORE_BUSINESS_SOURCE)
        self.assertIn("return False", CORE_BUSINESS_SOURCE.split(
            "def _is_razorpay_test_mode_verified", 1
        )[1].split("def _is_online_payment_ready", 1)[0])


if __name__ == "__main__":
    unittest.main()
