"""Pure tests for digest-only webhook route token primitives."""

import unittest
import sys
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parents[1] / "services"
sys.path.insert(0, str(SERVICE_DIR))

from routing import (  # noqa: E402
    RouteProvisioningResult,
    digest_route_token,
    generate_route_token,
)


class TestRouteTokenPrimitives(unittest.TestCase):
    def test_tokens_are_random_and_unique(self):
        first = generate_route_token()
        second = generate_route_token()
        self.assertNotEqual(first, second)
        self.assertGreaterEqual(len(first), 40)

    def test_only_digest_is_persistable(self):
        token = generate_route_token()
        digest = digest_route_token(token)
        self.assertEqual(len(digest), 64)
        self.assertNotIn(token, digest)
        self.assertEqual(digest, digest_route_token(token))

    def test_provisioning_result_repr_redacts_one_time_token(self):
        token = generate_route_token()
        result = RouteProvisioningResult(4, True, token)
        self.assertNotIn(token, repr(result))
        self.assertEqual(result.token, token)

    def test_duplicate_result_carries_no_token(self):
        result = RouteProvisioningResult(4, False, None)
        self.assertIsNone(result.token)
        self.assertFalse(result.created)

    def test_invalid_token_is_rejected(self):
        with self.assertRaises(ValueError):
            digest_route_token("")


if __name__ == "__main__":
    unittest.main()
