"""Standalone tests for payment credential encryption; no Odoo bootstrap."""

import unittest
import sys
from pathlib import Path

from cryptography.fernet import Fernet

SERVICE_DIR = Path(__file__).resolve().parents[1] / "services"
sys.path.insert(0, str(SERVICE_DIR))

from encryption import (  # noqa: E402
    KEY_ENVIRONMENT_VARIABLE,
    CredentialEncryptionError,
    CredentialScope,
    EncryptedCredential,
    FernetCredentialCipher,
)


def make_cipher(version=1, key=None):
    return FernetCredentialCipher(
        {version: key or Fernet.generate_key()}, write_key_version=version
    )


class TestCredentialEncryption(unittest.TestCase):
    def setUp(self):
        self.cipher = make_cipher()
        self.scope = CredentialScope(10, 20, "test", 3, "key_secret")
        self.secret = "synthetic-secret-canary-4f20"

    def test_valid_encrypt_decrypt_roundtrip(self):
        encrypted = self.cipher.encrypt(self.secret, scope=self.scope)
        self.assertEqual(self.cipher.decrypt(encrypted, expected_scope=self.scope), self.secret)
        self.assertEqual(encrypted.encryption_key_version, 1)

    def test_missing_environment_key_fails_closed(self):
        with self.assertRaises(CredentialEncryptionError):
            FernetCredentialCipher.from_environment(
                write_key_version=1, environ={}
            )

    def test_malformed_key_fails_closed(self):
        with self.assertRaises(CredentialEncryptionError):
            make_cipher(key="not-a-fernet-key")

    def test_wrong_key_fails_closed(self):
        encrypted = self.cipher.encrypt(self.secret, scope=self.scope)
        wrong_cipher = make_cipher()
        with self.assertRaises(CredentialEncryptionError):
            wrong_cipher.decrypt(encrypted, expected_scope=self.scope)

    def test_invalid_ciphertext_fails_closed(self):
        encrypted = EncryptedCredential(1, "not-valid-ciphertext")
        with self.assertRaises(CredentialEncryptionError):
            self.cipher.decrypt(encrypted, expected_scope=self.scope)

    def test_tampered_ciphertext_fails_closed(self):
        encrypted = self.cipher.encrypt(self.secret, scope=self.scope)
        token = encrypted.ciphertext
        replacement = "A" if token[-1] != "A" else "B"
        tampered = EncryptedCredential(1, token[:-1] + replacement)
        with self.assertRaises(CredentialEncryptionError):
            self.cipher.decrypt(tampered, expected_scope=self.scope)

    def test_wrong_business_scope_fails(self):
        encrypted = self.cipher.encrypt(self.secret, scope=self.scope)
        with self.assertRaises(CredentialEncryptionError):
            self.cipher.decrypt(
                encrypted,
                expected_scope=CredentialScope(11, 20, "test", 3, "key_secret"),
            )

    def test_wrong_provider_scope_fails(self):
        encrypted = self.cipher.encrypt(self.secret, scope=self.scope)
        with self.assertRaises(CredentialEncryptionError):
            self.cipher.decrypt(
                encrypted,
                expected_scope=CredentialScope(10, 21, "test", 3, "key_secret"),
            )

    def test_wrong_environment_scope_fails(self):
        encrypted = self.cipher.encrypt(self.secret, scope=self.scope)
        with self.assertRaises(CredentialEncryptionError):
            self.cipher.decrypt(
                encrypted,
                expected_scope=CredentialScope(10, 20, "live", 3, "key_secret"),
            )

    def test_wrong_credential_version_scope_fails(self):
        encrypted = self.cipher.encrypt(self.secret, scope=self.scope)
        with self.assertRaises(CredentialEncryptionError):
            self.cipher.decrypt(
                encrypted,
                expected_scope=CredentialScope(10, 20, "test", 4, "key_secret"),
            )

    def test_wrong_field_purpose_fails(self):
        encrypted = self.cipher.encrypt(self.secret, scope=self.scope)
        with self.assertRaises(CredentialEncryptionError):
            self.cipher.decrypt(
                encrypted,
                expected_scope=CredentialScope(10, 20, "test", 3, "webhook_secret"),
            )

    def test_unknown_encryption_key_version_fails(self):
        encrypted = self.cipher.encrypt(self.secret, scope=self.scope)
        unknown_version = EncryptedCredential(99, encrypted.ciphertext)
        with self.assertRaises(CredentialEncryptionError):
            self.cipher.decrypt(unknown_version, expected_scope=self.scope)

    def test_sanitized_failure_does_not_include_secret(self):
        encrypted = self.cipher.encrypt(self.secret, scope=self.scope)
        with self.assertRaises(CredentialEncryptionError) as raised:
            self.cipher.decrypt(
                encrypted,
                expected_scope=CredentialScope(10, 20, "test", 3, "key_id"),
            )
        self.assertNotIn(self.secret, str(raised.exception))
        self.assertNotIn(encrypted.ciphertext, repr(encrypted))

    def test_environment_key_uses_explicit_write_version(self):
        key = Fernet.generate_key().decode("ascii")
        cipher = FernetCredentialCipher.from_environment(
            write_key_version=1, environ={KEY_ENVIRONMENT_VARIABLE: key}
        )
        encrypted = cipher.encrypt(self.secret, scope=self.scope)
        self.assertEqual(cipher.write_key_version, 1)
        self.assertEqual(encrypted.encryption_key_version, 1)

    def test_multi_version_keyring_reads_only_recorded_version(self):
        old_key = Fernet.generate_key()
        new_key = Fernet.generate_key()
        cipher = FernetCredentialCipher({1: old_key, 2: new_key}, write_key_version=2)
        old_cipher = FernetCredentialCipher({1: old_key, 2: new_key}, write_key_version=1)
        old_value = old_cipher.encrypt(self.secret, scope=self.scope)
        new_value = cipher.encrypt(self.secret, scope=self.scope)
        self.assertEqual(old_value.encryption_key_version, 1)
        self.assertEqual(new_value.encryption_key_version, 2)
        self.assertEqual(cipher.decrypt(old_value, expected_scope=self.scope), self.secret)
        self.assertEqual(cipher.decrypt(new_value, expected_scope=self.scope), self.secret)

    def test_environment_loads_explicit_versioned_keys_and_write_selection(self):
        old_key = Fernet.generate_key().decode("ascii")
        new_key = Fernet.generate_key().decode("ascii")
        cipher = FernetCredentialCipher.from_environment(
            write_key_version=1,
            environ={
                KEY_ENVIRONMENT_VARIABLE: old_key,
                "KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET_V2": new_key,
                "KNK_ABOOK_PAYMENT_CREDENTIAL_WRITE_VERSION": "2",
            },
        )
        encrypted = cipher.encrypt(self.secret, scope=self.scope)
        self.assertEqual(cipher.write_key_version, 2)
        self.assertEqual(encrypted.encryption_key_version, 2)
        self.assertEqual(cipher.decrypt(encrypted, expected_scope=self.scope), self.secret)

    def test_unknown_write_version_and_missing_recorded_key_fail_closed(self):
        with self.assertRaises(CredentialEncryptionError):
            FernetCredentialCipher.from_environment(
                write_key_version=1,
                environ={KEY_ENVIRONMENT_VARIABLE: Fernet.generate_key().decode(),
                         "KNK_ABOOK_PAYMENT_CREDENTIAL_WRITE_VERSION": "9"},
            )

    def test_missing_old_version_fails_without_trial_decryption(self):
        old_key = Fernet.generate_key()
        newer_key = Fernet.generate_key()
        old_value = make_cipher(version=1, key=old_key).encrypt(self.secret, scope=self.scope)
        new_only = FernetCredentialCipher({2: newer_key}, write_key_version=2)
        with self.assertRaises(CredentialEncryptionError):
            new_only.decrypt(old_value, expected_scope=self.scope)

    def test_environment_contract_does_not_assign_one_key_to_an_invented_version(self):
        with self.assertRaises(CredentialEncryptionError):
            FernetCredentialCipher.from_environment(
                write_key_version=2,
                environ={KEY_ENVIRONMENT_VARIABLE: Fernet.generate_key().decode("ascii")},
            )


if __name__ == "__main__":
    unittest.main()
