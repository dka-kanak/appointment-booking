"""Pure policy helpers for the appointment credential lifecycle.

These immutable values and transitions do not provide database locking,
durable audit, or concurrency guarantees. ORM services must enforce those
properties separately.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum


class CredentialState(str, Enum):
    VERIFICATION_PENDING = "verification_pending"
    VERIFIED_CANDIDATE = "verified_candidate"
    ACTIVE = "active"
    OVERLAP = "overlap"
    RETIRED = "retired"
    REVOKED = "revoked"


class VerificationStatus(str, Enum):
    NOT_VERIFIED = "not_verified"
    VERIFIED = "verified"
    FAILED = "failed"


class CredentialLifecycleError(ValueError):
    """A lifecycle transition or scope check violates pure policy."""


class StaleActivationError(CredentialLifecycleError):
    """The active-credential snapshot changed before candidate activation."""


@dataclass(frozen=True, slots=True)
class Credential:
    credential_id: int
    business_id: int
    provider_id: int
    environment: str
    version: int
    state: CredentialState = CredentialState.VERIFICATION_PENDING
    verification_status: VerificationStatus = VerificationStatus.NOT_VERIFIED
    overlap_until: datetime | None = None
    activated_at: datetime | None = None

    def __post_init__(self) -> None:
        identifiers = (self.credential_id, self.business_id, self.provider_id, self.version)
        if any(not _positive_integer(value) for value in identifiers):
            raise CredentialLifecycleError("Invalid credential identity.")
        if not isinstance(self.environment, str) or self.environment not in {"test", "live"}:
            raise CredentialLifecycleError("Invalid credential environment.")
        if not isinstance(self.state, CredentialState) or not isinstance(
            self.verification_status, VerificationStatus
        ):
            raise CredentialLifecycleError("Invalid credential lifecycle value.")
        verified_states = {
            CredentialState.VERIFIED_CANDIDATE,
            CredentialState.ACTIVE,
            CredentialState.OVERLAP,
        }
        if (
            self.state in verified_states
            and self.verification_status is not VerificationStatus.VERIFIED
        ):
            raise CredentialLifecycleError("Verified lifecycle state requires verification.")
        if (
            self.state in {CredentialState.ACTIVE, CredentialState.OVERLAP}
            and self.activated_at is None
        ):
            raise CredentialLifecycleError("Activated lifecycle state requires an activation time.")
        if self.state is CredentialState.OVERLAP and self.overlap_until is None:
            raise CredentialLifecycleError("Overlap lifecycle state requires an expiry time.")
        if self.overlap_until is not None:
            _require_aware(self.overlap_until)
        if self.activated_at is not None:
            _require_aware(self.activated_at)


@dataclass(frozen=True, slots=True)
class ActivationResult:
    active: Credential
    previous: Credential | None
    changed: bool


def record_verification(credential: Credential, *, succeeded: bool) -> Credential:
    """Record a local verification outcome without activating a credential."""
    if not isinstance(succeeded, bool):
        raise CredentialLifecycleError("Verification outcome must be boolean.")
    if credential.state is not CredentialState.VERIFICATION_PENDING:
        raise CredentialLifecycleError("Only a pending credential can be verified.")
    if succeeded:
        return replace(
            credential,
            state=CredentialState.VERIFIED_CANDIDATE,
            verification_status=VerificationStatus.VERIFIED,
        )
    return replace(credential, verification_status=VerificationStatus.FAILED)


def supersede_candidate(credential: Credential) -> Credential:
    """Retire an unactivated candidate so it can never later be activated."""
    if credential.state is not CredentialState.VERIFIED_CANDIDATE:
        raise CredentialLifecycleError("Only a verified candidate can be superseded.")
    return replace(credential, state=CredentialState.RETIRED)


def activate_candidate(
    candidate: Credential,
    active: Credential | None,
    *,
    expected_active_id: int | None,
    now: datetime,
    overlap_duration: timedelta = timedelta(days=30),
) -> ActivationResult:
    """Activate a verified candidate and move the prior active row to overlap.

    ``expected_active_id`` is a pure stale-snapshot check, not a lock or
    concurrency guarantee. Persistence callers must serialize and recheck it.
    """
    _require_aware(now)
    if not isinstance(overlap_duration, timedelta) or overlap_duration <= timedelta(0):
        raise CredentialLifecycleError("Overlap duration must be positive.")

    actual_active_id = active.credential_id if active is not None else None
    if actual_active_id != expected_active_id:
        raise StaleActivationError("Active credential changed before activation.")

    if active is not None and active.credential_id == candidate.credential_id:
        if (
            candidate.state
            not in {CredentialState.VERIFIED_CANDIDATE, CredentialState.ACTIVE}
            or candidate.verification_status is not VerificationStatus.VERIFIED
            or active.state is not CredentialState.ACTIVE
            or active.verification_status is not VerificationStatus.VERIFIED
            or active.overlap_until is not None
        ):
            raise CredentialLifecycleError("Credential lifecycle snapshot is inconsistent.")
        _require_same_scope(candidate, active)
        if candidate.version != active.version:
            raise CredentialLifecycleError("Credential identity mismatch.")
        if candidate.state is CredentialState.VERIFIED_CANDIDATE:
            if candidate.activated_at is not None or candidate.overlap_until is not None:
                raise CredentialLifecycleError("Candidate lifecycle snapshot is inconsistent.")
        elif candidate.activated_at != active.activated_at or candidate.overlap_until is not None:
            raise CredentialLifecycleError("Active lifecycle snapshot is inconsistent.")
        return ActivationResult(active=active, previous=None, changed=False)

    if candidate.state is not CredentialState.VERIFIED_CANDIDATE:
        raise CredentialLifecycleError("Credential is not an activatable candidate.")
    if candidate.verification_status is not VerificationStatus.VERIFIED:
        raise CredentialLifecycleError("Credential verification is required.")
    if active is not None:
        if active.state is not CredentialState.ACTIVE:
            raise CredentialLifecycleError("Current credential is not active.")
        _require_same_scope(candidate, active)
        if candidate.version <= active.version:
            raise CredentialLifecycleError("Candidate version must be newer.")

    activated = replace(
        candidate,
        state=CredentialState.ACTIVE,
        activated_at=now,
        overlap_until=None,
    )
    previous = (
        replace(
            active,
            state=CredentialState.OVERLAP,
            overlap_until=now + overlap_duration,
        )
        if active is not None
        else None
    )
    return ActivationResult(active=activated, previous=previous, changed=True)


def revoke_credential(credential: Credential) -> Credential:
    """Revoke one credential without selecting or activating a fallback."""
    if credential.state is CredentialState.REVOKED:
        return credential
    return replace(credential, state=CredentialState.REVOKED)


def expire_overlap(credential: Credential, *, now: datetime) -> Credential:
    """Retire an overlap credential when its deadline has elapsed."""
    _require_aware(now)
    if credential.state is not CredentialState.OVERLAP or credential.overlap_until is None:
        raise CredentialLifecycleError("Credential is not in a bounded overlap state.")
    if now < credential.overlap_until:
        return credential
    return replace(credential, state=CredentialState.RETIRED)


def select_expired_overlap_ids(credentials, *, now: datetime, limit: int = 100):
    """Select a stable, bounded batch of elapsed overlap snapshots."""
    _require_aware(now)
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise CredentialLifecycleError("Retirement batch limit is invalid.")
    eligible = []
    for credential in credentials:
        if credential.state is CredentialState.OVERLAP and credential.overlap_until is not None:
            _require_aware(credential.overlap_until)
            if credential.overlap_until <= now:
                eligible.append(credential)
    eligible.sort(key=lambda item: (item.overlap_until, item.credential_id))
    return tuple(item.credential_id for item in eligible[:limit])


def is_webhook_eligible(credential: Credential, *, now: datetime) -> bool:
    """Return whether an active or unexpired overlap credential is eligible."""
    _require_aware(now)
    if credential.verification_status is not VerificationStatus.VERIFIED:
        return False
    if credential.state is CredentialState.ACTIVE:
        return True
    return (
        credential.state is CredentialState.OVERLAP
        and credential.overlap_until is not None
        and now < credential.overlap_until
    )


def environment_matches(credential: Credential, *, requested_environment: str) -> bool:
    """Prevent a credential in one environment satisfying the other."""
    if requested_environment not in {"test", "live"}:
        return False
    return credential.environment == requested_environment


def _require_same_scope(left: Credential, right: Credential) -> None:
    if (left.business_id, left.provider_id, left.environment) != (
        right.business_id,
        right.provider_id,
        right.environment,
    ):
        raise CredentialLifecycleError("Credential scope mismatch.")


def _require_aware(value: datetime) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise CredentialLifecycleError("Timezone-aware timestamps are required.")


def _positive_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0
