"""Pure checks for fresh-install security wiring and deferred release migrations."""

import sys
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE / "services"))
from encryption import (  # noqa: E402
    CredentialEncryptionError,
    FernetCredentialCipher,
    key_configuration_present,
)
from native_security import missing_required_columns, missing_stored_key_versions  # noqa: E402


class TestInstallPreflight(unittest.TestCase):
    def test_post_init_required_column_snapshot_fails_closed(self):
        required = {"business_id", "provider_id", "encryption_key_version"}
        self.assertEqual(missing_required_columns(required, required), ())
        self.assertEqual(missing_required_columns({"business_id", "provider_id"}, required),
                         ("encryption_key_version",))

    def test_missing_stored_read_key_version_fails_closed(self):
        self.assertEqual(missing_stored_key_versions({1, 2}, {2}), (1,))
        self.assertEqual(missing_stored_key_versions({1, 2}, {1, 2}), ())

    def test_fresh_install_hooks_remain_mandatory_and_custom_migrations_are_deferred(self):
        manifest = (MODULE / "__manifest__.py").read_text()
        hooks = (MODULE / "models" / "hooks.py").read_text()
        deployment = (MODULE / "DEPLOYMENT.md").read_text()
        self.assertIn('"pre_init_hook": "pre_init_hook"', manifest)
        self.assertIn('"post_init_hook": "post_init_hook"', manifest)
        self.assertIn("def pre_init_hook(env):", hooks)
        self.assertIn("def post_init_hook(env):", hooks)
        self.assertIn("required_unique_indexes", hooks)
        self.assertIn("required_foreign_keys", hooks)
        self.assertIn("required_checks", hooks)
        self.assertIn("required_columns", hooks)
        self.assertNotIn("optional_checkout_blockers", hooks)
        self.assertNotIn("pos_online_payment", hooks)
        self.assertIn("missing_stored_key_versions", hooks)
        self.assertIn("Custom production upgrade migration scripts are intentionally deferred.", deployment)
        self.assertIn("Production upgrade compatibility has not been verified.", deployment)
        self.assertFalse((MODULE / "migrations").exists())

    def test_absent_key_configuration_is_distinguished_from_invalid(self):
        from cryptography.fernet import Fernet
        valid = Fernet.generate_key().decode("ascii")
        absent = ({}, {"KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET": ""},
                  {"UNRELATED": "x"})
        for environ in absent:
            with self.subTest(environ=environ):
                self.assertFalse(key_configuration_present(environ))
                with self.assertRaises(CredentialEncryptionError):
                    FernetCredentialCipher.from_environment(
                        write_key_version=1, environ=environ)
        present = (
            {"KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET": valid},
            {"KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET": "not-a-fernet-key"},
            {"KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET_V2": valid},
            {"KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET_VX": "anything"},
            {"KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET_V0": valid},
            {"KNK_ABOOK_PAYMENT_CREDENTIAL_WRITE_VERSION": "2"},
            {"KNK_ABOOK_PAYMENT_CREDENTIAL_WRITE_VERSION": "bogus"},
        )
        for environ in present:
            with self.subTest(environ=environ):
                self.assertTrue(key_configuration_present(environ))

    def test_valid_and_invalid_mandatory_configuration_states(self):
        from cryptography.fernet import Fernet
        valid = Fernet.generate_key().decode("ascii")
        # Valid configured state loads.
        cipher = FernetCredentialCipher.from_environment(
            write_key_version=1,
            environ={"KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET": valid})
        self.assertEqual(cipher.read_key_versions, frozenset({1}))
        # Present-but-invalid mandatory configuration still fails closed.
        for environ in (
                {"KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET": "not-a-fernet-key"},
                {"KNK_ABOOK_PAYMENT_CREDENTIAL_WRITE_VERSION": "2",
                 "KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET": valid},
                {"KNK_ABOOK_PAYMENT_CREDENTIAL_WRITE_VERSION": "bogus",
                 "KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET": valid}):
            with self.subTest(environ=environ):
                with self.assertRaises(CredentialEncryptionError):
                    FernetCredentialCipher.from_environment(
                        write_key_version=1, environ=environ)

    def test_hooks_reject_present_invalid_but_allow_wholly_absent(self):
        hooks = (MODULE / "models" / "hooks.py").read_text()
        self.assertIn("key_configuration_present()", hooks)
        # pre-init: only present configuration rejects.
        pre_init = hooks.split("def pre_init_hook(env):", 1)[1].split(
            "def post_init_hook(env):", 1)[0]
        self.assertIn("if key_configuration_present():", pre_init)
        # post-init: stored credentials or present config reject; absent allows.
        self.assertIn("if required_versions or key_configuration_present():", hooks)

    def test_pos_status_does_not_block_fresh_install(self):
        hooks = (MODULE / "models" / "hooks.py").read_text()
        pre_init = hooks.split("def pre_init_hook(env):", 1)[1].split(
            "def post_init_hook(env):", 1
        )[0]
        self.assertNotIn("ir.module.module", pre_init)
        self.assertNotIn("pos_online_payment", hooks)


if __name__ == "__main__":
    unittest.main()
