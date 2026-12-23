"""Standalone tests for the local Odoo launcher; no Odoo bootstrap, no DB.

Ephemeral Fernet keys are generated in-memory per test, following the
existing payment pure_tests convention. The real config file is never read
or written: every test uses a temporary file.
"""

import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cryptography.fernet import Fernet  # noqa: E402

import odoo_local_launcher as launcher  # noqa: E402

CANARY = "synthetic-canary-secret-value"


def write_config(path, body, mode=0o600):
    if path.exists():
        os.chmod(path, 0o600)  # make rewritable even after a 0400 case
    path.write_text("[options]\n" + body, encoding="utf-8")
    os.chmod(path, mode)
    return path


class TestLoadKeyring(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name) / "odoo.conf"

    def tearDown(self):
        self.tmp.cleanup()

    def test_valid_v1_parsing(self):
        key = Fernet.generate_key().decode()
        write_config(self.cfg, f"knk_abook_payment_credential_secret = {key}\n")
        keyring, write = launcher.load_keyring(str(self.cfg))
        self.assertEqual(keyring, {1: key})
        self.assertIsNone(write)

    def test_missing_key_rejected(self):
        write_config(self.cfg, "db_name = something\n")
        with self.assertRaises(launcher.LauncherError) as ctx:
            launcher.load_keyring(str(self.cfg))
        self.assertNotIn(CANARY, str(ctx.exception))

    def test_missing_file_rejected(self):
        with self.assertRaises(launcher.LauncherError):
            launcher.load_keyring(str(self.cfg))

    def test_invalid_fernet_key_rejected_without_echo(self):
        write_config(self.cfg, f"knk_abook_payment_credential_secret = {CANARY}\n")
        with self.assertRaises(launcher.LauncherError) as ctx:
            launcher.load_keyring(str(self.cfg))
        self.assertNotIn(CANARY, str(ctx.exception))

    def test_permissions_rejected(self):
        key = Fernet.generate_key().decode()
        write_config(self.cfg, f"knk_abook_payment_credential_secret = {key}\n", mode=0o644)
        with self.assertRaises(launcher.LauncherError):
            launcher.load_keyring(str(self.cfg))

    def test_exact_mode_0600_accepted_0400_and_0700_rejected(self):
        key = Fernet.generate_key().decode()
        body = f"knk_abook_payment_credential_secret = {key}\n"
        write_config(self.cfg, body, mode=0o600)
        keyring, _ = launcher.load_keyring(str(self.cfg))  # 0600 accepted
        self.assertEqual(keyring, {1: key})
        for bad_mode in (0o400, 0o700):
            write_config(self.cfg, body, mode=bad_mode)
            with self.assertRaises(launcher.LauncherError):
                launcher.load_keyring(str(self.cfg))

    def test_incorrect_owner_rejected(self):
        from unittest import mock

        key = Fernet.generate_key().decode()
        write_config(self.cfg, f"knk_abook_payment_credential_secret = {key}\n", mode=0o600)
        with mock.patch.object(os, "getuid", return_value=999999):
            with self.assertRaises(launcher.LauncherError):
                launcher.load_keyring(str(self.cfg))

    def test_empty_designated_key_rejected(self):
        key = Fernet.generate_key().decode()
        for body in (
            "knk_abook_payment_credential_secret = \n",
            f"knk_abook_payment_credential_secret = {key}\n"
            "knk_abook_payment_credential_secret_v2 = \n",
        ):
            write_config(self.cfg, body)
            with self.assertRaises(launcher.LauncherError):
                launcher.load_keyring(str(self.cfg))

    def test_malformed_version_suffix_rejected(self):
        key = Fernet.generate_key().decode()
        for suffix in ("vx", "v0", "v01", "v-1", "v2x"):
            write_config(
                self.cfg,
                f"knk_abook_payment_credential_secret = {key}\n"
                f"knk_abook_payment_credential_secret_{suffix} = {key}\n",
            )
            with self.assertRaises(launcher.LauncherError, msg=suffix):
                launcher.load_keyring(str(self.cfg))

    def test_duplicate_version_alias_rejected(self):
        k1, k2 = Fernet.generate_key().decode(), Fernet.generate_key().decode()
        # legacy v1 name plus explicit _v1 alias for the same version
        write_config(
            self.cfg,
            f"knk_abook_payment_credential_secret = {k1}\n"
            f"knk_abook_payment_credential_secret_v1 = {k2}\n",
        )
        with self.assertRaises(launcher.LauncherError):
            launcher.load_keyring(str(self.cfg))

    def test_empty_write_version_rejected(self):
        key = Fernet.generate_key().decode()
        write_config(
            self.cfg,
            f"knk_abook_payment_credential_secret = {key}\n"
            "knk_abook_payment_credential_write_version = \n",
        )
        with self.assertRaises(launcher.LauncherError):
            launcher.load_keyring(str(self.cfg))

    def test_unrelated_options_unaffected(self):
        key = Fernet.generate_key().decode()
        write_config(
            self.cfg,
            "db_name = abook20_e2_base\n"
            "some_unrelated_option = \n"
            f"knk_abook_payment_credential_secret = {key}\n",
        )
        keyring, _ = launcher.load_keyring(str(self.cfg))
        self.assertEqual(keyring, {1: key})

    def test_multi_version_and_write_version(self):
        k1, k2 = Fernet.generate_key().decode(), Fernet.generate_key().decode()
        write_config(
            self.cfg,
            f"knk_abook_payment_credential_secret = {k1}\n"
            f"knk_abook_payment_credential_secret_v2 = {k2}\n"
            "knk_abook_payment_credential_write_version = 2\n",
        )
        keyring, write = launcher.load_keyring(str(self.cfg))
        self.assertEqual(keyring, {1: k1, 2: k2})
        self.assertEqual(write, 2)

    def test_invalid_write_version_rejected(self):
        key = Fernet.generate_key().decode()
        write_config(
            self.cfg,
            f"knk_abook_payment_credential_secret = {key}\n"
            "knk_abook_payment_credential_write_version = zero\n",
        )
        with self.assertRaises(launcher.LauncherError):
            launcher.load_keyring(str(self.cfg))


class TestBuildChildEnv(unittest.TestCase):
    def test_sanitizes_conflicting_and_preserves_unrelated(self):
        k1, k2 = Fernet.generate_key().decode(), Fernet.generate_key().decode()
        base = {
            "PATH": "/usr/bin",
            "PGHOST": "/some/socket",
            "KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET": "stale-v1",
            "KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET_V9": "stale-v9",
            "KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET_Vx": "stale-malformed",
            "KNK_ABOOK_PAYMENT_CREDENTIAL_WRITE_VERSION": "9",
        }
        env = launcher.build_child_env(base, {1: k1, 2: k2}, 2)
        self.assertEqual(env["PATH"], "/usr/bin")
        self.assertEqual(env["PGHOST"], "/some/socket")
        self.assertEqual(env["KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET"], k1)
        self.assertEqual(env["KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET_V2"], k2)
        self.assertEqual(env["KNK_ABOOK_PAYMENT_CREDENTIAL_WRITE_VERSION"], "2")
        self.assertNotIn("KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET_V9", env)
        self.assertNotIn("KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET_Vx", env)
        # caller's environment object is not mutated
        self.assertEqual(base["KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET"], "stale-v1")


class TestMainWithInjectedExec(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name) / "odoo.conf"
        self.key = Fernet.generate_key().decode()
        write_config(self.cfg, f"knk_abook_payment_credential_secret = {self.key}\n")
        self.calls = []

    def tearDown(self):
        self.tmp.cleanup()

    def fake_exec(self, executable, argv, env):
        self.calls.append((executable, argv, dict(env)))

    def run_main(self, extra_argv, environ=None):
        return launcher.main(
            ["--config", str(self.cfg)] + extra_argv,
            environ={"PATH": "/usr/bin"} if environ is None else environ,
            exec_fn=self.fake_exec,
        )

    def test_exec_receives_sanitized_env_and_exact_argv(self):
        rc = self.run_main([], environ={
            "PATH": "/usr/bin",
            "KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET": "stale",
        })
        self.assertEqual(rc, 0)
        executable, argv, env = self.calls[0]
        self.assertEqual(executable, launcher.PYTHON)
        self.assertEqual(argv, launcher.odoo_argv(str(self.cfg)))
        self.assertIn("abook20_e2_base", argv)
        self.assertEqual(env["KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET"], self.key)
        self.assertEqual(env["KNK_ABOOK_PAYMENT_CREDENTIAL_WRITE_VERSION"], "1")
        self.assertEqual(env["PATH"], "/usr/bin")

    def test_test_enable_argv_has_no_install_flag(self):
        argv = launcher.odoo_argv(str(self.cfg), test_enable=True,
                                  test_tags="/knk_appointment_booking_payment")
        self.assertNotIn("-i", argv)
        self.assertIn("--test-enable", argv)
        self.assertIn("--test-tags=/knk_appointment_booking_payment", argv)
        self.assertIn("--stop-after-init", argv)
        self.assertIn("abook20_e2_base", argv)

    def test_upgrade_module_argv_and_validation(self):
        argv = launcher.odoo_argv(str(self.cfg),
                                  upgrade_module="knk_appointment_booking_payment")
        self.assertIn("-u", argv)
        self.assertIn("knk_appointment_booking_payment", argv)
        self.assertNotIn("-i", argv)
        self.assertNotIn("--test-enable", argv)
        for bad in ("knk_appointment_booking_payment,base", "mod; rm -rf",
                    "Mod", "1abc", "a b", "", "-u"):
            with self.assertRaises(launcher.LauncherError, msg=bad):
                launcher.validate_module_name(bad)

    def test_upgrade_and_test_flags_mutually_exclusive(self):
        with self.assertRaises(launcher.LauncherError):
            self.run_main(["--upgrade-module", "knk_appointment_booking_payment",
                           "--test-enable"])
        self.assertEqual(self.calls, [])

    def test_upgrade_executes_with_u_argv(self):
        rc = self.run_main(["--upgrade-module", "knk_appointment_booking_payment"])
        self.assertEqual(rc, 0)
        _exe, argv, _env = self.calls[0]
        self.assertIn("-u", argv)
        self.assertNotIn("-i", argv)

    def test_write_version_not_in_keyring_rejected(self):
        with self.assertRaises(launcher.LauncherError):
            self.run_main(["--write-version", "2"])
        self.assertEqual(self.calls, [])

    def test_duplicate_write_version_rejected(self):
        with self.assertRaises(SystemExit) as ctx:
            self.run_main(["--write-version", "1", "--write-version", "1"])
        self.assertEqual(ctx.exception.code, 2)
        self.assertEqual(self.calls, [])

    def test_unknown_and_positional_args_rejected(self):
        for bad in (["--nope"], ["positional"], ["--write-version=0"]):
            with self.assertRaises(SystemExit) as ctx:
                self.run_main(bad)
            self.assertEqual(ctx.exception.code, 2)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
