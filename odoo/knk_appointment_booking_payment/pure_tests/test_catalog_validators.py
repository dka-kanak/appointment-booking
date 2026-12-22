"""Pure tests for conservative PostgreSQL catalog match policies."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services"))
from native_security import (  # noqa: E402
    catalog_check_matches,
    catalog_fk_matches,
    catalog_index_matches,
)


class TestCatalogValidators(unittest.TestCase):
    def test_exact_unique_index_and_all_fail_closed_conditions(self):
        expected = ("business_id", "environment")
        good = dict(unique=True, valid=True, ready=True, predicate=None,
                    required_columns=expected, required_predicate=None)
        self.assertTrue(catalog_index_matches(expected, **good))
        self.assertFalse(catalog_index_matches(None, **good))
        self.assertFalse(catalog_index_matches((*expected, "state"), **good))
        self.assertFalse(catalog_index_matches(expected, **{**good, "unique": False}))
        self.assertFalse(catalog_index_matches(expected, **{**good, "valid": False}))
        self.assertFalse(catalog_index_matches(expected, **{**good, "ready": False}))
        partial = {**good, "required_predicate": "state = 'active'"}
        self.assertTrue(catalog_index_matches(expected, **{**partial,
            "predicate": "(state = 'active'::text)"}))
        self.assertFalse(catalog_index_matches(expected, **{**partial,
            "predicate": "state = 'retired'"}))
        self.assertFalse(catalog_index_matches(expected, **{**partial,
            "predicate": "state = 'ACTIVE'"}))
        self.assertFalse(catalog_index_matches(expected, **{**partial,
            "predicate": "(state = 'active'::text) AND (enabled IS TRUE)"}))

    def test_fk_requires_exact_single_column_mapping_and_restrict(self):
        args = dict(delete_action="r", validated=True, source_column="provider_id",
                    target_column="id")
        self.assertTrue(catalog_fk_matches(("provider_id",), ("id",), **args))
        self.assertFalse(catalog_fk_matches(("provider_id", "business_id"), ("id", "id"), **args))
        self.assertFalse(catalog_fk_matches(("provider_id",), ("code",), **args))
        self.assertFalse(catalog_fk_matches(("provider_id",), ("id",),
                                            **{**args, "delete_action": "c"}))
        self.assertFalse(catalog_fk_matches(("provider_id",), ("id",),
                                            **{**args, "validated": False}))

    def test_check_constraint_uses_complete_expression(self):
        expected = "CHECK (generation > 0)"
        self.assertTrue(catalog_check_matches("CHECK ((generation > 0))", expected))
        self.assertFalse(catalog_check_matches("CHECK ((generation > 0) OR enabled)", expected))
        self.assertFalse(catalog_check_matches("CHECK (other_generation > 0)", expected))


if __name__ == "__main__":
    unittest.main()
