"""Opaque webhook route token primitives with redacted result values."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass, field


def generate_route_token() -> str:
    """Generate a URL-safe high-entropy routing hint."""
    return secrets.token_urlsafe(32)


def digest_route_token(token: str) -> str:
    if not isinstance(token, str) or not token:
        raise ValueError("Invalid route token.")
    try:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()
    except UnicodeError:
        raise ValueError("Invalid route token.") from None


@dataclass(frozen=True, slots=True, repr=False)
class RouteProvisioningResult:
    """A one-time response; repr never includes the bearer routing token."""

    route_id: int
    created: bool
    token: str | None = field(repr=False)

    def __repr__(self) -> str:
        state = "issued" if self.token else "not-issued"
        return f"RouteProvisioningResult(route_id={self.route_id}, created={self.created}, token={state})"
