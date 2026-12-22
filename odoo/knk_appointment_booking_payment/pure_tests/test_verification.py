"""Pure tests for the nonsecret credential verification evidence contract."""

import unittest
from datetime import datetime, timezone
import sys
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parents[1] / "services"
sys.path.insert(0, str(SERVICE_DIR))

from verification import (  # noqa: E402
    CredentialVerificationError,
    CredentialVerificationEvidence,
    apply_verification_evidence,
    new_evidence_reference,
)


NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def evidence(**changes):
    values = {
        "business_id": 10,
        "provider_id": 20,
        "environment": "test",
        "credential_version": 3,
        "succeeded": True,
        "evidence_reference": "a" * 32,
        "verified_at": NOW,
    }
    values.update(changes)
    return CredentialVerificationEvidence(**values)


class TestCredentialVerificationEvidence(unittest.TestCase):
    def test_exact_scope_matches(self):
        self.assertTrue(
            evidence().matches(
                business_id=10, provider_id=20, environment="test", version=3
            )
        )

    def test_wrong_business_provider_environment_or_version_does_not_match(self):
        for values in (
            {"business_id": 11},
            {"provider_id": 21},
            {"environment": "live"},
            {"credential_version": 4},
        ):
            with self.subTest(values=values):
                self.assertFalse(evidence(**values).matches(
                    business_id=10, provider_id=20, environment="test", version=3
                ))

    def test_failed_evidence_is_distinct_from_success(self):
        self.assertFalse(evidence(succeeded=False).succeeded)

    def test_naive_timestamp_and_unbounded_reference_fail_closed(self):
        with self.assertRaises(CredentialVerificationError):
            evidence(verified_at=datetime(2026, 12, 21, 12, 0))
        with self.assertRaises(CredentialVerificationError):
            evidence(evidence_reference="mock-verification-reference")

    def test_evidence_reference_is_local_opaque_id(self):
        self.assertRegex(new_evidence_reference(), r"^[0-9a-f]{32}$")

    def test_repr_redacts_evidence_reference(self):
        item = evidence()
        self.assertNotIn(item.evidence_reference, repr(item))

    def test_successful_evidence_promotes_pending_only_to_candidate(self):
        result = apply_verification_evidence(
            evidence=evidence(),
            business_id=10,
            provider_id=20,
            environment="test",
            credential_version=3,
            current_state="verification_pending",
            current_verification_state="not_verified",
        )
        self.assertEqual((result.state, result.verification_state), ("verified_candidate", "verified"))
        self.assertTrue(result.changed)

    def test_failed_evidence_remains_pending_and_failed(self):
        result = apply_verification_evidence(
            evidence=evidence(succeeded=False),
            business_id=10,
            provider_id=20,
            environment="test",
            credential_version=3,
            current_state="verification_pending",
            current_verification_state="not_verified",
        )
        self.assertEqual((result.state, result.verification_state), ("verification_pending", "failed"))

    def test_stale_scope_and_version_are_rejected(self):
        for scope in (
            {"business_id": 11, "provider_id": 20, "environment": "test", "credential_version": 3},
            {"business_id": 10, "provider_id": 21, "environment": "test", "credential_version": 3},
            {"business_id": 10, "provider_id": 20, "environment": "live", "credential_version": 3},
            {"business_id": 10, "provider_id": 20, "environment": "test", "credential_version": 4},
        ):
            with self.subTest(scope=scope), self.assertRaises(CredentialVerificationError):
                apply_verification_evidence(
                    evidence=evidence(), current_state="verification_pending",
                    current_verification_state="not_verified", **scope,
                )

    def test_repeated_identical_success_is_idempotent(self):
        result = apply_verification_evidence(
            evidence=evidence(),
            business_id=10,
            provider_id=20,
            environment="test",
            credential_version=3,
            current_state="verified_candidate",
            current_verification_state="verified",
            existing_outcome="verified",
        )
        self.assertFalse(result.changed)

    def test_client_state_cannot_be_used_as_verification_evidence(self):
        with self.assertRaises(CredentialVerificationError):
            apply_verification_evidence(
                evidence="verified",
                business_id=10,
                provider_id=20,
                environment="test",
                credential_version=3,
                current_state="verification_pending",
                current_verification_state="not_verified",
            )


if __name__ == "__main__":
    unittest.main()
