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

    def test_check_constraint_postgresql_not_in_deparse_forms(self):
        # Regression (H5 install failure): PostgreSQL deparses NOT IN as
        # <> ALL (ARRAY[...]) or NOT (= ANY (...)); both must canonicalize
        # to the declared not-in invariant, casts/parens included.
        verified = ("CHECK (state NOT IN ('verified_candidate', 'active', 'overlap') "
                    "OR verification_state = 'verified')")
        self.assertTrue(catalog_check_matches(
            "CHECK (((state)::text <> ALL ((ARRAY['verified_candidate'::text, "
            "'active'::text, 'overlap'::text])::text[])) "
            "OR (verification_state = 'verified'::text))", verified))
        self.assertTrue(catalog_check_matches(
            "CHECK ((NOT ((state)::text = ANY ((ARRAY['active'::text, "
            "'overlap'::text])::text[]))) OR (activated_at IS NOT NULL))",
            "CHECK (state NOT IN ('active', 'overlap') OR activated_at IS NOT NULL)"))
        self.assertTrue(catalog_check_matches(
            "CHECK ((state <> ALL (ARRAY['active', 'overlap'])) "
            "OR (activated_at IS NOT NULL))",
            "CHECK (state NOT IN ('active', 'overlap') OR activated_at IS NOT NULL)"))
        self.assertTrue(catalog_check_matches(
            "CHECK (((version > 0) AND (encryption_key_version > 0)))",
            "CHECK (version > 0 AND encryption_key_version > 0)"))

    def test_check_constraint_rejects_weakened_or_altered(self):
        verified = ("CHECK (state NOT IN ('verified_candidate', 'active', 'overlap') "
                    "OR verification_state = 'verified')")
        # missing one enum value (in ALL form and literal form)
        self.assertFalse(catalog_check_matches(
            "CHECK (((state)::text <> ALL ((ARRAY['active'::text, 'overlap'::text])::text[])) "
            "OR (verification_state = 'verified'::text))", verified))
        self.assertFalse(catalog_check_matches(
            "CHECK (state NOT IN ('active', 'overlap') OR verification_state = 'verified')",
            verified))
        # IN replacing NOT IN; AND replacing OR
        self.assertFalse(catalog_check_matches(
            "CHECK (((state)::text = ANY ((ARRAY['verified_candidate'::text, "
            "'active'::text, 'overlap'::text])::text[])) "
            "OR (verification_state = 'verified'::text))", verified))
        self.assertFalse(catalog_check_matches(
            "CHECK (state NOT IN ('verified_candidate', 'active', 'overlap') "
            "AND verification_state = 'verified')", verified))
        # incorrect NULL check; malformed/empty array; wrong operator
        self.assertFalse(catalog_check_matches(
            "CHECK (state NOT IN ('active', 'overlap') OR activated_at IS NULL)",
            "CHECK (state NOT IN ('active', 'overlap') OR activated_at IS NOT NULL)"))
        self.assertFalse(catalog_check_matches(
            "CHECK ((state <> ALL (ARRAY[])) OR (activated_at IS NOT NULL))",
            "CHECK (state NOT IN ('active', 'overlap') OR activated_at IS NOT NULL)"))
        self.assertFalse(catalog_check_matches(
            "CHECK ((state = ALL (ARRAY['active', 'overlap'])) OR (activated_at IS NOT NULL))",
            "CHECK (state NOT IN ('active', 'overlap') OR activated_at IS NOT NULL)"))
        # unrelated/other-table-style constraint cannot satisfy a required check
        self.assertFalse(catalog_check_matches("CHECK (generation > 0)", verified))

    def test_catalog_check_query_uses_odoo_comment_first_lookup(self):
        # Source-level guard (hooks.py imports Odoo, so pure tests assert its
        # structure): comment-first COALESCE like odoo/tools/sql.py, with the
        # validated/type/table safeguards retained.
        hooks = (Path(__file__).resolve().parents[1] / "models" / "hooks.py").read_text()
        self.assertIn("COALESCE(d.description, pg_get_constraintdef(c.oid))", hooks)
        self.assertIn("LEFT JOIN pg_description d ON c.oid = d.objoid", hooks)
        self.assertIn("c.contype = 'c' AND c.convalidated", hooks)
        self.assertIn("pg_table_is_visible(t.oid)", hooks)
        self.assertIn("check constraint: {table}.{label}", hooks)


if __name__ == "__main__":
    unittest.main()
