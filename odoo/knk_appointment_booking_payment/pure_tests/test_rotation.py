"""Standalone policy tests for credential rotation; no Odoo bootstrap."""

import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import sys
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parents[1] / "services"
sys.path.insert(0, str(SERVICE_DIR))

from rotation import (  # noqa: E402
    Credential,
    CredentialLifecycleError,
    CredentialState,
    StaleActivationError,
    VerificationStatus,
    activate_candidate,
    environment_matches,
    expire_overlap,
    is_webhook_eligible,
    record_verification,
    revoke_credential,
    supersede_candidate,
    select_expired_overlap_ids,
)


NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def pending(credential_id=1, *, environment="test", version=1):
    return Credential(credential_id, 10, 20, environment, version)


def verified_candidate(credential_id=1, *, environment="test", version=1):
    return record_verification(
        pending(credential_id, environment=environment, version=version), succeeded=True
    )


def active(credential_id=1, *, environment="test", version=1):
    candidate = verified_candidate(credential_id, environment=environment, version=version)
    return activate_candidate(
        candidate, None, expected_active_id=None, now=NOW
    ).active


class TestCredentialRotation(unittest.TestCase):
    def test_expired_overlap_selection_is_bounded_stable_and_idempotent(self):
        rows = []
        for ident in range(1, 105):
            old = activate_candidate(verified_candidate(ident), active=None,
                                     expected_active_id=None, now=NOW).active
            overlap = replace(old, state=CredentialState.OVERLAP,
                              overlap_until=NOW - timedelta(seconds=1))
            rows.append(overlap)
        active = activate_candidate(verified_candidate(999), active=None,
                                    expected_active_id=None, now=NOW).active
        self.assertEqual(select_expired_overlap_ids(rows + [active], now=NOW),
                         tuple(range(1, 101)))
        self.assertEqual(select_expired_overlap_ids(rows[:2], now=NOW), (1, 2))

    def test_pending_verification_success_creates_candidate_not_active(self):
        candidate = record_verification(pending(), succeeded=True)
        self.assertEqual(candidate.state, CredentialState.VERIFIED_CANDIDATE)
        self.assertEqual(candidate.verification_status, VerificationStatus.VERIFIED)

    def test_failed_verification_remains_pending_and_cannot_activate(self):
        failed = record_verification(pending(), succeeded=False)
        self.assertEqual(failed.state, CredentialState.VERIFICATION_PENDING)
        self.assertEqual(failed.verification_status, VerificationStatus.FAILED)
        with self.assertRaises(CredentialLifecycleError):
            activate_candidate(failed, None, expected_active_id=None, now=NOW)

    def test_valid_first_activation(self):
        result = activate_candidate(
            verified_candidate(), None, expected_active_id=None, now=NOW
        )
        self.assertTrue(result.changed)
        self.assertEqual(result.active.state, CredentialState.ACTIVE)
        self.assertIsNone(result.previous)

    def test_unverified_candidate_cannot_activate(self):
        with self.assertRaises(CredentialLifecycleError):
            activate_candidate(pending(), None, expected_active_id=None, now=NOW)

    def test_candidate_supersession_prevents_later_activation(self):
        superseded = supersede_candidate(verified_candidate())
        self.assertEqual(superseded.state, CredentialState.RETIRED)
        with self.assertRaises(CredentialLifecycleError):
            activate_candidate(superseded, None, expected_active_id=None, now=NOW)

    def test_test_credential_does_not_satisfy_live(self):
        test_credential = active(1, environment="test")
        self.assertTrue(environment_matches(test_credential, requested_environment="test"))
        self.assertFalse(environment_matches(test_credential, requested_environment="live"))

    def test_live_credential_does_not_satisfy_test(self):
        live_credential = active(1, environment="live")
        self.assertTrue(environment_matches(live_credential, requested_environment="live"))
        self.assertFalse(environment_matches(live_credential, requested_environment="test"))

    def test_activation_rejects_cross_environment_replacement(self):
        with self.assertRaises(CredentialLifecycleError):
            activate_candidate(
                verified_candidate(2, environment="live", version=2),
                active(1, environment="test"),
                expected_active_id=1,
                now=NOW,
            )

    def test_replacement_moves_previous_active_into_overlap(self):
        previous = active(1, version=1)
        candidate = verified_candidate(2, version=2)
        result = activate_candidate(
            candidate, previous, expected_active_id=1, now=NOW
        )
        self.assertEqual(result.active.state, CredentialState.ACTIVE)
        self.assertEqual(result.previous.state, CredentialState.OVERLAP)
        self.assertEqual(result.previous.overlap_until, NOW + timedelta(days=30))
        self.assertTrue(is_webhook_eligible(result.previous, now=NOW))

    def test_stale_active_snapshot_conflicts(self):
        with self.assertRaises(StaleActivationError):
            activate_candidate(
                verified_candidate(2, version=2),
                active(1),
                expected_active_id=999,
                now=NOW,
            )

    def test_candidate_version_must_be_newer_than_active(self):
        with self.assertRaises(CredentialLifecycleError):
            activate_candidate(
                verified_candidate(2, version=1),
                active(1, version=1),
                expected_active_id=1,
                now=NOW,
            )

    def test_repeated_activation_of_current_credential_is_idempotent(self):
        current = active(1)
        result = activate_candidate(
            verified_candidate(1), current, expected_active_id=1, now=NOW
        )
        self.assertFalse(result.changed)
        self.assertEqual(result.active, current)
        self.assertIsNone(result.previous)

    def test_same_id_retry_requires_current_expected_active_id(self):
        current = active(1)
        with self.assertRaises(StaleActivationError):
            activate_candidate(
                verified_candidate(1), current, expected_active_id=999, now=NOW
            )

    def test_same_id_retry_rejects_unexpected_current_active_state(self):
        current_overlap = replace(
            active(1), state=CredentialState.OVERLAP,
            overlap_until=NOW + timedelta(days=1),
        )
        with self.assertRaises(CredentialLifecycleError):
            activate_candidate(
                verified_candidate(1), current_overlap, expected_active_id=1, now=NOW
            )

    def test_same_id_revoked_candidate_is_rejected(self):
        current = active(1)
        revoked_candidate = replace(verified_candidate(1), state=CredentialState.REVOKED)
        with self.assertRaises(CredentialLifecycleError):
            activate_candidate(
                revoked_candidate, current, expected_active_id=1, now=NOW
            )

    def test_same_id_retired_candidate_is_rejected(self):
        current = active(1)
        retired_candidate = replace(verified_candidate(1), state=CredentialState.RETIRED)
        with self.assertRaises(CredentialLifecycleError):
            activate_candidate(
                retired_candidate, current, expected_active_id=1, now=NOW
            )

    def test_same_id_candidate_with_mismatched_scope_is_rejected(self):
        current = active(1)
        mismatched_candidate = replace(verified_candidate(1), business_id=11)
        with self.assertRaises(CredentialLifecycleError):
            activate_candidate(
                mismatched_candidate, current, expected_active_id=1, now=NOW
            )

    def test_same_id_candidate_with_mismatched_version_is_rejected(self):
        current = active(1)
        mismatched_candidate = replace(verified_candidate(1), version=2)
        with self.assertRaises(CredentialLifecycleError):
            activate_candidate(
                mismatched_candidate, current, expected_active_id=1, now=NOW
            )

    def test_same_id_active_candidate_with_stale_activation_time_is_rejected(self):
        current = active(1)
        stale_active = replace(
            current, activated_at=NOW - timedelta(days=1)
        )
        with self.assertRaises(CredentialLifecycleError):
            activate_candidate(stale_active, current, expected_active_id=1, now=NOW)

    def test_revocation_does_not_activate_previous_or_fallback(self):
        current = active(1)
        revoked = revoke_credential(current)
        self.assertEqual(revoked.state, CredentialState.REVOKED)
        self.assertEqual(current.state, CredentialState.ACTIVE)
        self.assertEqual(revoke_credential(revoked), revoked)
        self.assertFalse(is_webhook_eligible(revoked, now=NOW))

    def test_expired_overlap_is_no_longer_eligible(self):
        previous = active(1)
        overlap = activate_candidate(
            verified_candidate(2, version=2), previous, expected_active_id=1, now=NOW
        ).previous
        self.assertTrue(is_webhook_eligible(overlap, now=NOW + timedelta(days=29)))
        self.assertFalse(is_webhook_eligible(overlap, now=NOW + timedelta(days=30)))
        expired = expire_overlap(overlap, now=NOW + timedelta(days=30))
        self.assertEqual(expired.state, CredentialState.RETIRED)
        self.assertFalse(is_webhook_eligible(expired, now=NOW + timedelta(days=30)))

    def test_unexpired_overlap_remains_unchanged(self):
        overlap = activate_candidate(
            verified_candidate(2, version=2),
            active(1),
            expected_active_id=1,
            now=NOW,
        ).previous
        self.assertEqual(
            expire_overlap(overlap, now=NOW + timedelta(days=1)), overlap
        )

    def test_naive_clock_is_rejected(self):
        with self.assertRaises(CredentialLifecycleError):
            activate_candidate(
                verified_candidate(), None, expected_active_id=None, now=datetime(2026, 1, 1)
            )


if __name__ == "__main__":
    unittest.main()
