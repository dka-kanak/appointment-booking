"""Static checks for narrowly scoped provider access guards."""

import unittest
from pathlib import Path


PROVIDER_SOURCE = (
    Path(__file__).resolve().parents[1] / "models" / "payment_provider.py"
).read_text()
CREDENTIAL_SOURCE = (
    Path(__file__).resolve().parents[1] / "models" / "credential.py"
).read_text()
MANIFEST_SOURCE = (Path(__file__).resolve().parents[1] / "__manifest__.py").read_text()
ROUTING_SOURCE = (Path(__file__).resolve().parents[1] / "services" / "routing.py").read_text()
VERIFICATION_SOURCE = (
    Path(__file__).resolve().parents[1] / "services" / "verification.py"
).read_text()
ENCRYPTION_SOURCE = (
    Path(__file__).resolve().parents[1] / "services" / "encryption.py"
).read_text()
MODULE_ROOT = Path(__file__).resolve().parents[1]


class TestProviderSourceGuards(unittest.TestCase):
    def test_archive_rebinds_business_to_non_sudo_caller_environment(self):
        archive = PROVIDER_SOURCE.split("def _archive_appointment_provider(", 1)[1]
        archive = archive.split("def _check_provisioning_actor(", 1)[0]
        self.assertIn(
            "business = provider.appointment_business_id.with_env(self.env(su=False))",
            archive,
        )
        self.assertLess(
            archive.index("business = provider.appointment_business_id.with_env(self.env(su=False))"),
            archive.index("self._check_provisioning_actor(business)"),
        )

    def test_provisioning_actor_checks_access_after_non_sudo_rebind(self):
        check = PROVIDER_SOURCE.split("def _check_provisioning_actor(", 1)[1]
        check = check.split("def _has_appointment_identity(", 1)[0]
        rebind = "business = business.with_env(self.env(su=False))"
        self.assertIn(rebind, check)
        self.assertLess(check.index(rebind), check.index('business.check_access("write")'))
        self.assertIn("user.has_group(_SYSTEM_GROUP)", check)
        self.assertIn("user.has_group(_APPOINTMENT_MANAGER_GROUP)", check)
        self.assertIn("user in business.manager_user_ids", check)
        self.assertIn("business.company_id not in self.env.companies", check)

    def test_secret_fields_are_ciphertext_only_and_not_exportable(self):
        for field_name in (
            "key_id_encrypted", "key_secret_encrypted", "webhook_secret_encrypted"
        ):
            lines = CREDENTIAL_SOURCE.splitlines()
            start = next(i for i, line in enumerate(lines) if line.startswith(f"    {field_name} ="))
            field_definition = "\n".join(lines[start:start + 3])
            self.assertIn('groups="."', field_definition)
            self.assertIn("exportable=False", field_definition)
        self.assertIn("cipher.encrypt(value, scope=scope)", CREDENTIAL_SOURCE)
        self.assertNotIn("ir.config_parameter", CREDENTIAL_SOURCE)
        self.assertNotIn("plaintext_secret", CREDENTIAL_SOURCE)

    def test_protected_models_reject_generic_mutation_and_delete(self):
        for model_section in (
            CREDENTIAL_SOURCE.split("class AppointmentRazorpayCredential", 1)[1].split(
                "class AppointmentRazorpayWebhookRoute", 1
            )[0],
            CREDENTIAL_SOURCE.split("class AppointmentRazorpayWebhookRoute", 1)[1].split(
                "class AppointmentRazorpayAudit", 1
            )[0],
            CREDENTIAL_SOURCE.split("class AppointmentRazorpayAudit", 1)[1],
        ):
            self.assertIn("def create(self, vals_list):", model_section)
            self.assertIn("def write(self, vals):", model_section)
            self.assertIn("def unlink(self):", model_section)
            self.assertIn("def copy_data(self, default=None):", model_section)
            self.assertIn('ondelete="restrict"', model_section)

    def test_route_uses_opaque_digest_and_no_endpoint(self):
        route = CREDENTIAL_SOURCE.split("class AppointmentRazorpayWebhookRoute", 1)[1]
        self.assertIn("generate_route_token()", route)
        self.assertIn("digest_route_token(token)", route)
        self.assertIn("secrets.token_urlsafe(32)", ROUTING_SOURCE)
        self.assertIn("hashlib.sha256(token.encode(\"utf-8\")).hexdigest()", ROUTING_SOURCE)
        self.assertIn("token_digest = fields.Char(", route)
        self.assertNotIn("token = fields.Char(", route)
        self.assertIn("_provision_route", route)
        self.assertIn("if rows:", route)
        self.assertIn("return RouteProvisioningResult(route.id, False, None)", route)
        self.assertIn("def _rotate_route_token", route)
        self.assertIn("if not route.enabled:", route)
        self.assertIn("def _append_audit", route)
        self.assertNotIn("@http.route", CREDENTIAL_SOURCE)

    def test_route_enablement_has_no_m2_consumer_and_future_contract_is_documented(self):
        # Production source only: test fixtures may enable routes on
        # disposable databases (M4 webhook HTTP tests); no production
        # caller may enable a route.
        module_text = "\n".join(
            path.read_text() for path in MODULE_ROOT.rglob("*.py")
            if "pure_tests" not in path.parts and "tests" not in path.parts
        )
        deployment = (MODULE_ROOT / "DEPLOYMENT.md").read_text()
        self.assertEqual(module_text.count("._set_enabled("), 0)
        self.assertIn("no webhook route consumer", deployment)
        self.assertIn("one active and decryptable credential", deployment)
        self.assertIn("successful verification evidence", deployment)
        self.assertIn("environment", deployment)

    def test_webhook_event_acl_is_system_write_only(self):
        # Run29 root cause: code-cron server actions require write access
        # for the cron user; the webhook-event model must grant exactly
        # update-only ('u') to System (no read/create/unlink, no
        # manager/staff rows) — all worker event access is raw SQL/sudo,
        # so read is not required by any cron execution path.
        import csv as _csv
        rows = list(_csv.DictReader(
            open(MODULE_ROOT / "security" / "ir.access.csv")))
        event_rows = [r for r in rows
                      if r["model_id/id"] == "model_appointment_razorpay_webhook_event"]
        by_id = {r["id"]: r for r in event_rows}
        self.assertIn("access_webhook_event_system_write", by_id)
        grant = by_id["access_webhook_event_system_write"]
        self.assertEqual(grant["group_id/id"], "base.group_system")
        self.assertEqual(grant["operation"], "u")  # update only: no read/create/unlink
        self.assertIn("restrict_webhook_event_scope", by_id)
        for row in event_rows:
            self.assertNotIn("group_appointment_manager", row["group_id/id"])
            self.assertNotIn("group_portal", row["group_id/id"])

    def test_pos_direct_provider_selection_is_documented_as_unsupported(self):
        deployment = (MODULE_ROOT / "DEPLOYMENT.md").read_text()
        self.assertIn("does not by itself block this module's installation", deployment)
        self.assertIn("_get_online_payment_providers()", deployment)
        self.assertIn("not supported or runtime-verified", deployment)
        self.assertIn("Do not configure the appointment provider on a POS payment method", deployment)
        self.assertNotIn("payment_razorpay", MANIFEST_SOURCE)

    def test_verification_application_is_disabled_without_trusted_provider_verifier(self):
        self.assertIn("class CredentialVerificationEvidence", VERIFICATION_SOURCE)
        self.assertIn("apply_verification_evidence", VERIFICATION_SOURCE)
        # M3: verification is recorded through the private service path; the
        # default adapter has no transport and fails closed (E7-B gate).
        self.assertIn("def _record_verification_evidence", CREDENTIAL_SOURCE)
        self.assertIn("def verify_with_adapter", CREDENTIAL_SOURCE)
        self.assertIn("get_default_adapter", CREDENTIAL_SOURCE)
        self.assertIn("verification_id", CREDENTIAL_SOURCE)
        self.assertIn("def _verify_with_provider(self)", CREDENTIAL_SOURCE)
        verify = CREDENTIAL_SOURCE.split("def _verify_with_provider(self):", 1)[1]
        verify = verify.split("def _activate_verified_candidate", 1)[0]
        self.assertIn("verify_with_adapter", verify)
        self.assertNotIn("provider.request", CREDENTIAL_SOURCE)

    def test_keyring_reads_recorded_version_without_trial_fallback(self):
        self.assertIn("self._fernets.get(encrypted.encryption_key_version)", ENCRYPTION_SOURCE)
        self.assertNotIn("for fernet in self._fernets", ENCRYPTION_SOURCE)
        self.assertIn("KEY_VERSION_PREFIX", ENCRYPTION_SOURCE)
        self.assertIn("WRITE_VERSION_VARIABLE", ENCRYPTION_SOURCE)
        self.assertNotIn("cipher=None", CREDENTIAL_SOURCE)
        self.assertNotIn("cipher=cipher", CREDENTIAL_SOURCE)
        self.assertIn("cipher.decrypt(", CREDENTIAL_SOURCE)

    def test_provider_sudo_returns_are_rebound_to_non_sudo_environment(self):
        self.assertEqual(PROVIDER_SOURCE.count("return provider.with_env(self.env(su=False))"), 3)

    def test_state_and_audit_writes_share_savepoints(self):
        self.assertGreaterEqual(CREDENTIAL_SOURCE.count("with self.env.cr.savepoint():"), 5)
        self.assertIn('candidate._append_audit("activated"', CREDENTIAL_SOURCE)
        self.assertIn('route._append_audit("route_provisioned"', CREDENTIAL_SOURCE)

    def test_route_provisioning_is_scoped_and_does_not_reissue_existing_token(self):
        route = CREDENTIAL_SOURCE.split("class AppointmentRazorpayWebhookRoute", 1)[1]
        self.assertIn("Credential._authorized_scope(business, provider)", route)
        self.assertIn("provider.is_live) != (environment == \"live\")", route)
        self.assertIn("limit=2", route)
        self.assertIn("RouteProvisioningResult(route.id, False, None)", route)
        self.assertIn("if not route.enabled:", route)
        self.assertIn("_route_business_environment_uniq", route)

    def test_verification_state_is_never_a_public_rpc_bypass(self):
        self.assertNotIn("def verify_credentials(", CREDENTIAL_SOURCE)
        self.assertNotIn("context.get(\"verified\")", CREDENTIAL_SOURCE)
        # Evidence recording/decryption are private (underscore) model
        # methods reachable only through the authorized service path.
        self.assertIn("def _record_verification_evidence", CREDENTIAL_SOURCE)
        self.assertIn("def _decrypt_secrets", CREDENTIAL_SOURCE)

    def test_no_serializable_bypass_context_or_plaintext_persistence(self):
        self.assertNotIn("with_context(appointment_", CREDENTIAL_SOURCE)
        self.assertNotIn("context.get(\"appointment_", CREDENTIAL_SOURCE)
        self.assertNotIn("key_secret = fields.Char(", CREDENTIAL_SOURCE)
        self.assertNotIn("webhook_secret = fields.Char(", CREDENTIAL_SOURCE)

    def test_token_relationships_are_checked_before_native_create_and_discovery(self):
        guard = (MODULE_ROOT / "models" / "native_payment_guards.py").read_text()
        provider = (MODULE_ROOT / "models" / "payment_provider.py").read_text()
        self.assertIn("token_method.provider_id.code", guard)
        self.assertIn("token_primary.provider_id.code", guard)
        self.assertIn("def _validate_brand_commands", guard)
        self.assertIn("token.payment_method_id.provider_id == token.provider_id", provider)

    def test_cron_views_and_install_preflight_are_wired(self):
        credential = CREDENTIAL_SOURCE
        hooks = (MODULE_ROOT / "models" / "hooks.py").read_text()
        manifest = (MODULE_ROOT / "__manifest__.py").read_text()
        cron = (MODULE_ROOT / "data" / "ir_cron.xml").read_text()
        views = (MODULE_ROOT / "views" / "appointment_payment_views.xml").read_text()
        self.assertIn("limit=100", credential)
        self.assertIn("_retire_expired_overlap", credential)
        self.assertIn("post_init_hook", manifest)
        self.assertIn("pg_constraint", hooks)
        self.assertIn("payment_transaction", hooks)
        self.assertNotIn("pos_online_payment", hooks)
        self.assertIn("model._cron_retire_expired_overlaps()", cron)
        self.assertIn('ref="base.user_root"', cron)
        self.assertIn("action_open_razorpay_credential_submission", views)
        for secret_name in ("key_secret_encrypted", "webhook_secret_encrypted", "token_digest"):
            self.assertNotIn(secret_name, views)

    def test_create_guards_resolve_omitted_relations_before_super(self):
        guard = (MODULE_ROOT / "models" / "native_payment_guards.py").read_text()
        for relation in ('"provider_id", "payment_method_id", "token_id"',
                         '"provider_id", "primary_payment_method_id", "brand_ids"',
                         '"provider_id", "payment_method_id"'):
            self.assertIn(relation, guard)
        self.assertIn("model.default_get(omitted)", guard)
        self.assertIn("effective_create_relations(values, defaults, field_names)", guard)
        policies = (MODULE_ROOT / "services" / "native_security.py").read_text()
        self.assertIn("if name not in values and name in defaults", policies)
        self.assertIn("ensure_native_method_lineage", policies)

    def test_catalog_key_version_and_fresh_install_hooks_are_wired(self):
        hooks = (MODULE_ROOT / "models" / "hooks.py").read_text()
        manifest = (MODULE_ROOT / "__manifest__.py").read_text()
        self.assertIn("indisvalid", hooks)
        self.assertIn("indisready", hooks)
        self.assertIn("_catalog_has_restrictive_fk", hooks)
        self.assertIn("unnest(c.conkey, c.confkey)", hooks)
        self.assertIn("required_unique_indexes", hooks)
        self.assertIn("required_checks", hooks)
        self.assertIn("required_columns", hooks)
        self.assertIn("missing_stored_key_versions", hooks)
        self.assertIn('"version": "20.0.1.2.0"', manifest)
        self.assertIn('"pre_init_hook": "pre_init_hook"', manifest)
        self.assertIn('"post_init_hook": "post_init_hook"', manifest)
        self.assertIn("def pre_init_hook(env):", hooks)
        self.assertIn("def post_init_hook(env):", hooks)
        self.assertIn("WITH RECURSIVE method_lineage", hooks)


if __name__ == "__main__":
    unittest.main()
