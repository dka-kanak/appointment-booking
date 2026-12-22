"""Typed, nonsecret evidence contract for trusted credential verifiers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import secrets
import re


class CredentialVerificationError(ValueError):
    """A verification result is malformed, stale or out of scope."""


def new_evidence_reference() -> str:
    """Create a local opaque event ID, never derived from a provider payload."""
    return secrets.token_hex(16)


@dataclass(frozen=True, slots=True, repr=False)
class CredentialVerificationEvidence:
    """Minimal server-created verification metadata; never provider payloads."""

    business_id: int
    provider_id: int
    environment: str
    credential_version: int
    succeeded: bool
    evidence_reference: str
    verified_at: datetime

    def __post_init__(self) -> None:
        if any(
            isinstance(value, bool) or not isinstance(value, int) or value < 1
            for value in (self.business_id, self.provider_id, self.credential_version)
        ):
            raise CredentialVerificationError("Verification evidence is invalid.")
        if (
            not isinstance(self.environment, str)
            or self.environment not in {"test", "live"}
            or not isinstance(self.succeeded, bool)
        ):
            raise CredentialVerificationError("Verification evidence is invalid.")
        if (
            not isinstance(self.evidence_reference, str)
            or not re.fullmatch(r"[0-9a-f]{32}", self.evidence_reference)
        ):
            raise CredentialVerificationError("Verification evidence is invalid.")
        if (
            not isinstance(self.verified_at, datetime)
            or self.verified_at.tzinfo is None
            or self.verified_at.utcoffset() is None
        ):
            raise CredentialVerificationError("Verification evidence is invalid.")

    def matches(self, *, business_id: int, provider_id: int, environment: str, version: int) -> bool:
        return (
            self.business_id,
            self.provider_id,
            self.environment,
            self.credential_version,
        ) == (business_id, provider_id, environment, version)

    def __repr__(self) -> str:
        return "CredentialVerificationEvidence(<metadata redacted>)"


@dataclass(frozen=True, slots=True)
class VerificationTransition:
    state: str
    verification_state: str
    changed: bool


def apply_verification_evidence(
    *,
    evidence: CredentialVerificationEvidence,
    business_id: int,
    provider_id: int,
    environment: str,
    credential_version: int,
    current_state: str,
    current_verification_state: str,
    existing_outcome: str | None = None,
) -> VerificationTransition:
    """Validate exact scope/version and compute an idempotent local transition."""
    if not isinstance(evidence, CredentialVerificationEvidence) or not evidence.matches(
        business_id=business_id,
        provider_id=provider_id,
        environment=environment,
        version=credential_version,
    ):
        raise CredentialVerificationError("Verification evidence is stale or out of scope.")
    outcome = "verified" if evidence.succeeded else "failed"
    if existing_outcome is not None:
        if existing_outcome != outcome:
            raise CredentialVerificationError("Verification evidence conflicts with its prior result.")
        expected = ("verified_candidate", "verified") if evidence.succeeded else (
            "verification_pending", "failed"
        )
        if (current_state, current_verification_state) != expected:
            raise CredentialVerificationError("Verification evidence cannot change this lifecycle.")
        return VerificationTransition(*expected, changed=False)
    if current_state != "verification_pending":
        raise CredentialVerificationError("Only a pending credential can receive verification evidence.")
    return VerificationTransition(
        "verified_candidate" if evidence.succeeded else "verification_pending",
        "verified" if evidence.succeeded else "failed",
        changed=True,
    )
