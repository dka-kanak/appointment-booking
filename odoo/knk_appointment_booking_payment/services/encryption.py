"""Scoped, versioned encryption for appointment payment credentials.

This module is deliberately independent of Odoo. Ciphertexts carry an
authenticated scope envelope inside Fernet's authenticated encryption. Callers
must supply the expected scope and exact key version when decrypting; keys are
never tried in sequence.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Mapping

from cryptography.fernet import Fernet, InvalidToken


KEY_ENVIRONMENT_VARIABLE = "KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET"
KEY_VERSION_PREFIX = "KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET_V"
WRITE_VERSION_VARIABLE = "KNK_ABOOK_PAYMENT_CREDENTIAL_WRITE_VERSION"
FIELD_PURPOSES = frozenset({"key_id", "key_secret", "webhook_secret"})
_ERROR_MESSAGE = "Credential encryption operation failed."


class CredentialEncryptionError(ValueError):
    """Sanitized encryption failure that never includes input values."""

    def __init__(self) -> None:
        super().__init__(_ERROR_MESSAGE)


@dataclass(frozen=True, slots=True)
class CredentialScope:
    """Identity and purpose authenticated into a credential ciphertext."""

    business_id: int
    provider_id: int
    environment: str
    credential_version: int
    field_purpose: str

    def __post_init__(self) -> None:
        if (
            not _positive_integer(self.business_id)
            or not _positive_integer(self.provider_id)
            or not _positive_integer(self.credential_version)
            or not isinstance(self.environment, str)
            or self.environment not in {"test", "live"}
            or not isinstance(self.field_purpose, str)
            or self.field_purpose not in FIELD_PURPOSES
        ):
            raise CredentialEncryptionError()


@dataclass(frozen=True, slots=True, repr=False)
class EncryptedCredential:
    """Ciphertext and its explicit Fernet key version; repr hides ciphertext."""

    encryption_key_version: int
    ciphertext: str

    def __post_init__(self) -> None:
        if not _positive_integer(self.encryption_key_version) or not isinstance(
            self.ciphertext, str
        ):
            raise CredentialEncryptionError()

    def __repr__(self) -> str:
        return "EncryptedCredential(<redacted>)"


class FernetCredentialCipher:
    """Encrypt scoped credential values with an explicit versioned keyring."""

    __slots__ = ("_fernets", "_write_key_version")

    def __init__(
        self,
        keyring: Mapping[int, bytes | str],
        *,
        write_key_version: int,
    ) -> None:
        if not isinstance(keyring, Mapping) or not keyring:
            raise CredentialEncryptionError()
        if not _positive_integer(write_key_version):
            raise CredentialEncryptionError()

        fernets: dict[int, Fernet] = {}
        try:
            for version, key in keyring.items():
                if not _positive_integer(version) or not isinstance(key, (str, bytes)):
                    raise CredentialEncryptionError()
                key_bytes = key.encode("ascii") if isinstance(key, str) else key
                fernets[version] = Fernet(key_bytes)
        except (UnicodeEncodeError, TypeError, ValueError) as exc:
            raise CredentialEncryptionError() from None

        if write_key_version not in fernets:
            raise CredentialEncryptionError()
        self._fernets = fernets
        self._write_key_version = write_key_version

    @classmethod
    def from_environment(
        cls,
        *,
        write_key_version: int,
        environ: Mapping[str, str] | None = None,
    ) -> "FernetCredentialCipher":
        """Load explicitly versioned keys, preserving the original v1 variable."""
        source = os.environ if environ is None else environ
        keyring = {}
        legacy_key = source.get(KEY_ENVIRONMENT_VARIABLE)
        if legacy_key:
            keyring[1] = legacy_key
        for name, value in source.items():
            if not name.startswith(KEY_VERSION_PREFIX) or not value:
                continue
            suffix = name[len(KEY_VERSION_PREFIX):]
            if not suffix.isdigit() or int(suffix) < 1:
                continue
            keyring[int(suffix)] = value
        configured_write_version = source.get(WRITE_VERSION_VARIABLE)
        if configured_write_version is not None:
            if not configured_write_version.isdigit() or int(configured_write_version) < 1:
                raise CredentialEncryptionError()
            write_key_version = int(configured_write_version)
        if not keyring or write_key_version not in keyring:
            raise CredentialEncryptionError()
        return cls(keyring, write_key_version=write_key_version)

    @property
    def write_key_version(self) -> int:
        return self._write_key_version

    @property
    def read_key_versions(self) -> frozenset[int]:
        """Configured key versions available for exact-version decryption."""
        return frozenset(self._fernets)

    def encrypt(self, plaintext: str, *, scope: CredentialScope) -> EncryptedCredential:
        """Encrypt one non-empty secret and authenticate its exact scope."""
        if (
            not isinstance(plaintext, str)
            or not plaintext
            or not isinstance(scope, CredentialScope)
        ):
            raise CredentialEncryptionError()
        payload = {
            "business_id": scope.business_id,
            "provider_id": scope.provider_id,
            "environment": scope.environment,
            "credential_version": scope.credential_version,
            "field_purpose": scope.field_purpose,
            "secret": plaintext,
        }
        try:
            encoded = json.dumps(
                payload, ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8")
            token = self._fernets[self._write_key_version].encrypt(encoded).decode("ascii")
        except (UnicodeEncodeError, TypeError, ValueError, KeyError):
            raise CredentialEncryptionError() from None
        return EncryptedCredential(self._write_key_version, token)

    def decrypt(
        self,
        encrypted: EncryptedCredential,
        *,
        expected_scope: CredentialScope,
    ) -> str:
        """Decrypt with one exact key version and reject any scope mismatch."""
        if not isinstance(encrypted, EncryptedCredential) or not isinstance(
            expected_scope, CredentialScope
        ):
            raise CredentialEncryptionError()
        fernet = self._fernets.get(encrypted.encryption_key_version)
        if fernet is None:
            raise CredentialEncryptionError()
        try:
            plaintext = fernet.decrypt(encrypted.ciphertext.encode("ascii"))
            payload = json.loads(plaintext.decode("utf-8"))
        except (InvalidToken, UnicodeEncodeError, UnicodeDecodeError, TypeError, ValueError):
            raise CredentialEncryptionError() from None

        expected = {
            "business_id": expected_scope.business_id,
            "provider_id": expected_scope.provider_id,
            "environment": expected_scope.environment,
            "credential_version": expected_scope.credential_version,
            "field_purpose": expected_scope.field_purpose,
        }
        if not isinstance(payload, dict) or any(
            payload.get(key) != value for key, value in expected.items()
        ):
            raise CredentialEncryptionError()
        secret = payload.get("secret")
        if not isinstance(secret, str) or not secret:
            raise CredentialEncryptionError()
        return secret


def key_configuration_present(environ=None) -> bool:
    """True if any keyring/write-version variable is configured at all.

    Distinguishes *absent* configuration (no variable set: a fresh install
    may proceed and stays fail-closed until a key is configured) from
    *present but invalid* configuration (must be rejected). Empty values
    count as absent, mirroring :meth:`FernetCredentialCipher.from_environment`.
    A versioned variable with a malformed suffix counts as present so a
    typo'd configuration attempt fails closed instead of looking absent.
    """
    source = os.environ if environ is None else environ
    if source.get(KEY_ENVIRONMENT_VARIABLE) or source.get(WRITE_VERSION_VARIABLE):
        return True
    for name, value in source.items():
        if not name.startswith(KEY_VERSION_PREFIX):
            continue
        suffix = name[len(KEY_VERSION_PREFIX):]
        if value or not suffix.isdigit() or int(suffix) < 1:
            return True
    return False


def _positive_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0
