"""Install-time gate for optional addons with independent native provider paths."""

from odoo.exceptions import UserError

from .credential import FernetCredentialCipher
from ..services.encryption import key_configuration_present

from ..services.native_security import (
    catalog_check_matches,
    catalog_fk_matches,
    catalog_index_matches,
    missing_required_columns,
    missing_stored_key_versions,
)


def _catalog_has_restrictive_fk(env, table, column, target_table, target_column):
    env.cr.execute("""
        SELECT array_agg(sa.attname ORDER BY k.ordinality),
               array_agg(ta.attname ORDER BY k.ordinality),
               c.confdeltype, c.convalidated
        FROM pg_constraint c
        JOIN pg_class st ON st.oid = c.conrelid
        JOIN pg_class tt ON tt.oid = c.confrelid
        JOIN LATERAL unnest(c.conkey, c.confkey) WITH ORDINALITY k(source_attnum, target_attnum, ordinality) ON TRUE
        JOIN pg_attribute sa ON sa.attrelid = st.oid AND sa.attnum = k.source_attnum
        JOIN pg_attribute ta ON ta.attrelid = tt.oid AND ta.attnum = k.target_attnum
        WHERE pg_table_is_visible(st.oid) AND st.relname = %s
          AND tt.relname = %s AND c.contype = 'f'
        GROUP BY c.oid, c.confdeltype, c.convalidated
    """, (table, target_table))
    return any(catalog_fk_matches(source, target, delete_action=action, validated=validated,
                                  source_column=column, target_column=target_column)
               for source, target, action, validated in env.cr.fetchall())


def _catalog_has_unique_index(env, table, columns, predicate=None):
    env.cr.execute("""
        SELECT ARRAY(
                   SELECT a.attname
                   FROM unnest(i.indkey::smallint[]) WITH ORDINALITY k(attnum, ordinality)
                   LEFT JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = k.attnum
                   WHERE k.ordinality <= i.indnkeyatts
                   ORDER BY k.ordinality
               ), i.indisunique, i.indisvalid, i.indisready, pg_get_expr(i.indpred, i.indrelid)
        FROM pg_index i JOIN pg_class t ON t.oid = i.indrelid
        WHERE pg_table_is_visible(t.oid) AND t.relname = %s
    """, (table,))
    for actual_columns, unique, valid, ready, actual_predicate in env.cr.fetchall():
        if catalog_index_matches(actual_columns, unique=unique, valid=valid, ready=ready,
                                 predicate=actual_predicate, required_columns=columns,
                                 required_predicate=predicate):
            return True
    return False


def _catalog_has_check(env, table, expected_expression):
    # Mirror Odoo 20's own constraint_definition (odoo/tools/sql.py): prefer
    # the stored constraint comment (the exact declared definition written by
    # sql.add_constraint) and fall back to pg_get_constraintdef deparse.
    # The definition is still compared as a full expression tree below;
    # a comment alone never accepts a constraint.
    env.cr.execute("""
        SELECT COALESCE(d.description, pg_get_constraintdef(c.oid))
        FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        LEFT JOIN pg_description d ON c.oid = d.objoid
        WHERE pg_table_is_visible(t.oid) AND t.relname = %s
          AND c.contype = 'c' AND c.convalidated
          AND t.relnamespace = current_schema::regnamespace
    """, (table,))
    return any(catalog_check_matches(definition, expected_expression)
               for (definition,) in env.cr.fetchall())


def _invalid_appointment_transaction_count(env, transaction_id=None):
    """Count appointment-scoped native transactions without one exact intent binding."""
    env.cr.execute("""
        WITH RECURSIVE method_lineage(root_id, method_id, provider_id, primary_id, path, cycle) AS (
            SELECT id, id, provider_id, primary_payment_method_id, ARRAY[id], FALSE FROM payment_method
            UNION ALL
            SELECT l.root_id, parent.id, parent.provider_id, parent.primary_payment_method_id,
                   l.path || parent.id, parent.id = ANY(l.path)
            FROM method_lineage l JOIN payment_method parent ON parent.id = l.primary_id
            WHERE NOT l.cycle
        )
        SELECT count(*)
        FROM payment_transaction t JOIN payment_provider p ON p.id = t.provider_id
        LEFT JOIN payment_token token ON token.id = t.token_id
        WHERE (%s IS NULL OR t.id = %s)
          AND (p.code = 'appointment_razorpay' OR p.appointment_business_id IS NOT NULL
               OR EXISTS (SELECT 1 FROM method_lineage l JOIN payment_provider mp ON mp.id = l.provider_id
                          WHERE l.root_id = t.payment_method_id
                            AND (l.cycle OR l.provider_id <> t.provider_id OR mp.code = 'appointment_razorpay'
                                 OR mp.appointment_business_id IS NOT NULL))
               OR (token.id IS NOT NULL AND (token.provider_id <> t.provider_id OR EXISTS (
                    SELECT 1 FROM method_lineage l JOIN payment_provider mp ON mp.id = l.provider_id
                    WHERE l.root_id = token.payment_method_id
                      AND (l.cycle OR l.provider_id <> token.provider_id OR mp.code = 'appointment_razorpay'
                           OR mp.appointment_business_id IS NOT NULL)))))
          AND NOT (t.source_transaction_id IS NULL AND t.token_id IS NULL
                   AND (SELECT count(*) FROM appointment_razorpay_payment_intent i
                        WHERE i.transaction_id = t.id) = 1
                   AND EXISTS (SELECT 1 FROM appointment_razorpay_payment_intent i
                               JOIN payment_method m ON m.id = t.payment_method_id
                               WHERE i.transaction_id = t.id AND i.provider_id = t.provider_id
                                 AND i.amount = t.amount AND i.currency_id = t.currency_id
                                 AND m.provider_id = t.provider_id AND m.code = 'appointment_razorpay'))
    """, (transaction_id, transaction_id))
    return env.cr.fetchone()[0]


def _catalog_column_required(env, table, column):
    env.cr.execute("""
        SELECT EXISTS (
            SELECT 1 FROM pg_attribute a JOIN pg_class t ON t.oid = a.attrelid
            WHERE pg_table_is_visible(t.oid) AND t.relname = %s
              AND a.attname = %s AND a.attnum > 0 AND NOT a.attisdropped AND a.attnotnull
        )
    """, (table, column))
    return env.cr.fetchone()[0]


def pre_init_hook(env):
    try:
        FernetCredentialCipher.from_environment(write_key_version=1)
    except Exception:
        # Absent configuration is not invalid configuration: a fresh
        # install with no key variables at all may proceed and stays
        # fail-closed (credential creation and readiness require a
        # configured cipher). Present-but-invalid configuration — or a
        # failed validation on an upgrade — still rejects installation.
        if key_configuration_present():
            raise UserError(
                "Appointment payment encryption is not configured. Set the approved versioned key environment before installation."
            ) from None
def post_init_hook(env):
    """Fail closed on legacy payment relationships and missing catalog protections."""
    schema_columns = {
        "payment_provider": {"code", "appointment_business_id", "company_id", "module_id", "is_published", "is_live"},
        "appointment_business": {"id", "company_id"},
        "payment_method": {"id", "provider_id", "primary_payment_method_id"},
        "payment_token": {"id", "provider_id", "payment_method_id"},
        "payment_transaction": {"id", "provider_id", "payment_method_id", "token_id", "source_transaction_id", "amount", "currency_id"},
        "appointment_razorpay_payment_intent": {"id", "transaction_id", "provider_id", "amount", "currency_id"},
        "appointment_razorpay_credential": {"business_id", "provider_id", "environment", "version", "encryption_key_version", "state", "verification_state", "key_id_encrypted", "key_secret_encrypted", "webhook_secret_encrypted"},
        "appointment_razorpay_credential_verification": {"business_id", "provider_id", "credential_id", "actor_id", "environment", "credential_version", "evidence_reference", "outcome", "verified_at"},
        "appointment_razorpay_webhook_route": {"business_id", "provider_id", "environment", "token_digest", "enabled", "generation"},
        "appointment_razorpay_credential_audit": {"business_id", "provider_id", "credential_id", "verification_id", "route_id", "actor_id", "operation", "outcome_code"},
    }
    env.cr.execute("""
        SELECT t.relname, a.attname
        FROM pg_class t JOIN pg_attribute a ON a.attrelid = t.oid
        WHERE pg_table_is_visible(t.oid) AND t.relname = ANY(%s)
          AND a.attnum > 0 AND NOT a.attisdropped
    """, (list(schema_columns),))
    present_columns = {}
    for table, column in env.cr.fetchall():
        present_columns.setdefault(table, set()).add(column)
    missing_schema = [f"{table}.{column}" for table, columns in schema_columns.items()
                      for column in missing_required_columns(present_columns.get(table, set()), columns)]
    if missing_schema:
        raise UserError("Appointment payment post-schema validation cannot inspect required columns: %s."
                        % ", ".join(missing_schema))
    Provider = env["payment.provider"].sudo().with_context(active_test=False)

    duplicate_provider_groups = Provider._read_group(
        [("code", "=", "appointment_razorpay")],
        ["appointment_business_id", "is_live"], ["__count"],
    )
    duplicate_count = sum(1 for row in duplicate_provider_groups if row[2] > 1)
    env.cr.execute("""
        WITH RECURSIVE method_lineage(root_id, method_id, provider_id, primary_id, path, cycle) AS (
            SELECT id, id, provider_id, primary_payment_method_id, ARRAY[id], FALSE
            FROM payment_method
            UNION ALL
            SELECT l.root_id, parent.id, parent.provider_id, parent.primary_payment_method_id,
                   l.path || parent.id, parent.id = ANY(l.path)
            FROM method_lineage l
            JOIN payment_method parent ON parent.id = l.primary_id
            WHERE NOT l.cycle
        )
        SELECT
          (SELECT count(*) FROM payment_provider p
           LEFT JOIN appointment_business b ON b.id = p.appointment_business_id
           WHERE (p.code = 'appointment_razorpay' AND
                    (p.appointment_business_id IS NULL OR p.company_id IS DISTINCT FROM b.company_id
                     OR p.module_id IS NOT NULL OR p.is_published IS TRUE))
              OR (p.code <> 'appointment_razorpay' AND p.appointment_business_id IS NOT NULL)),
          (SELECT count(*) FROM payment_method root
           WHERE EXISTS (
             SELECT 1 FROM method_lineage l
             LEFT JOIN payment_provider p ON p.id = l.provider_id
             WHERE l.root_id = root.id AND
               (l.cycle OR l.provider_id <> root.provider_id
                OR p.code = 'appointment_razorpay' OR p.appointment_business_id IS NOT NULL))),
          (SELECT count(*) FROM payment_token t
           JOIN payment_provider p ON p.id = t.provider_id
           WHERE p.code = 'appointment_razorpay' OR p.appointment_business_id IS NOT NULL
              OR EXISTS (SELECT 1 FROM method_lineage l JOIN payment_provider mp ON mp.id = l.provider_id
                         WHERE l.root_id = t.payment_method_id AND
                           (l.cycle OR l.provider_id <> t.provider_id OR mp.code = 'appointment_razorpay'
                            OR mp.appointment_business_id IS NOT NULL))),
          (SELECT count(*) FROM payment_transaction t
           JOIN payment_provider p ON p.id = t.provider_id
           LEFT JOIN payment_token token ON token.id = t.token_id
           WHERE (
             p.code = 'appointment_razorpay' OR p.appointment_business_id IS NOT NULL
             OR EXISTS (SELECT 1 FROM method_lineage l JOIN payment_provider mp ON mp.id = l.provider_id
                        WHERE l.root_id = t.payment_method_id
                          AND (l.cycle OR l.provider_id <> t.provider_id
                               OR mp.code = 'appointment_razorpay' OR mp.appointment_business_id IS NOT NULL))
             OR (token.id IS NOT NULL AND (
                 token.provider_id <> t.provider_id OR EXISTS (
                   SELECT 1 FROM method_lineage l JOIN payment_provider mp ON mp.id = l.provider_id
                   WHERE l.root_id = token.payment_method_id
                     AND (l.cycle OR l.provider_id <> token.provider_id
                          OR mp.code = 'appointment_razorpay' OR mp.appointment_business_id IS NOT NULL))))
           )
           AND NOT (
             t.source_transaction_id IS NULL AND t.token_id IS NULL
             AND (SELECT count(*) FROM appointment_razorpay_payment_intent i
                  WHERE i.transaction_id = t.id) = 1
             AND EXISTS (SELECT 1 FROM appointment_razorpay_payment_intent i
                         JOIN payment_method m ON m.id = t.payment_method_id
                         WHERE i.transaction_id = t.id
                           AND i.provider_id = t.provider_id
                           AND i.amount = t.amount
                           AND i.currency_id = t.currency_id
                           AND m.provider_id = t.provider_id
                           AND m.code = 'appointment_razorpay')
           ))
    """)
    invalid_provider_count, bad_methods, bad_tokens, _ = env.cr.fetchone()
    bad_transactions = _invalid_appointment_transaction_count(env)
    if any((duplicate_count, invalid_provider_count, bad_tokens, bad_transactions, bad_methods)):
        raise UserError(
            "Appointment payment preflight failed: provider_duplicates=%d provider_identity=%d "
            "tokens=%d transactions=%d methods=%d. No records were changed."
            % (duplicate_count, invalid_provider_count, bad_tokens, bad_transactions, bad_methods)
        )

    required_unique_indexes = (
        ("payment_provider", ("appointment_business_id", "code", "is_live"),
         "code = 'appointment_razorpay'"),
        ("appointment_razorpay_credential", ("business_id", "provider_id", "environment", "version"), None),
        ("appointment_razorpay_credential", ("business_id", "provider_id", "environment"), "state = 'active'"),
        ("appointment_razorpay_credential_verification", ("credential_id", "evidence_reference"), None),
        ("appointment_razorpay_webhook_route", ("business_id", "environment"), None),
        ("appointment_razorpay_webhook_route", ("token_digest",), None),
    )
    required_foreign_keys = (
        ("payment_provider", "appointment_business_id", "appointment_business", "id"),
        ("appointment_razorpay_credential", "business_id", "appointment_business", "id"),
        ("appointment_razorpay_credential", "provider_id", "payment_provider", "id"),
        ("appointment_razorpay_credential_verification", "business_id", "appointment_business", "id"),
        ("appointment_razorpay_credential_verification", "provider_id", "payment_provider", "id"),
        ("appointment_razorpay_credential_verification", "credential_id", "appointment_razorpay_credential", "id"),
        ("appointment_razorpay_credential_verification", "actor_id", "res_users", "id"),
        ("appointment_razorpay_webhook_route", "business_id", "appointment_business", "id"),
        ("appointment_razorpay_webhook_route", "provider_id", "payment_provider", "id"),
        ("appointment_razorpay_credential_audit", "business_id", "appointment_business", "id"),
        ("appointment_razorpay_credential_audit", "provider_id", "payment_provider", "id"),
        ("appointment_razorpay_credential_audit", "credential_id", "appointment_razorpay_credential", "id"),
        ("appointment_razorpay_credential_audit", "verification_id", "appointment_razorpay_credential_verification", "id"),
        ("appointment_razorpay_credential_audit", "route_id", "appointment_razorpay_webhook_route", "id"),
        ("appointment_razorpay_credential_audit", "actor_id", "res_users", "id"),
    )
    required_checks = (
        ("payment_provider", "CHECK (((code = 'appointment_razorpay' AND appointment_business_id IS NOT NULL AND is_live IS NOT NULL AND company_id IS NOT NULL AND module_id IS NULL AND is_published IS FALSE) OR (code <> 'appointment_razorpay' AND appointment_business_id IS NULL)))", "_appointment_provider_identity_check"),
        ("appointment_razorpay_credential", "CHECK (version > 0 AND encryption_key_version > 0)", "_credential_positive_version"),
        ("appointment_razorpay_credential", "CHECK (state NOT IN ('verified_candidate', 'active', 'overlap') OR verification_state = 'verified')", "_credential_verified_state"),
        ("appointment_razorpay_credential", "CHECK (state NOT IN ('active', 'overlap') OR activated_at IS NOT NULL)", "_credential_activation_facts"),
        ("appointment_razorpay_credential", "CHECK (state <> 'overlap' OR overlap_until IS NOT NULL)", "_credential_overlap_fact"),
        ("appointment_razorpay_credential", "CHECK (state <> 'retired' OR retired_at IS NOT NULL)", "_credential_retirement_fact"),
        ("appointment_razorpay_credential", "CHECK (state <> 'revoked' OR revoked_at IS NOT NULL)", "_credential_revocation_fact"),
        ("appointment_razorpay_credential_verification", "CHECK (credential_version > 0)", "_evidence_positive_version"),
        ("appointment_razorpay_webhook_route", "CHECK (generation > 0)", "_route_generation_positive"),
        ("appointment_razorpay_credential_audit", "CHECK ((credential_id IS NOT NULL AND route_id IS NULL) OR (credential_id IS NULL AND route_id IS NOT NULL))", "_audit_single_subject"),
    )
    required_columns = (
        ("appointment_razorpay_credential", "business_id"),
        ("appointment_razorpay_credential", "provider_id"),
        ("appointment_razorpay_credential", "environment"),
        ("appointment_razorpay_credential", "version"),
        ("appointment_razorpay_credential", "encryption_key_version"),
        ("appointment_razorpay_credential", "state"),
        ("appointment_razorpay_credential", "verification_state"),
        ("appointment_razorpay_credential", "key_id_encrypted"),
        ("appointment_razorpay_credential", "key_secret_encrypted"),
        ("appointment_razorpay_credential", "webhook_secret_encrypted"),
        ("appointment_razorpay_credential_verification", "business_id"),
        ("appointment_razorpay_credential_verification", "provider_id"),
        ("appointment_razorpay_credential_verification", "credential_id"),
        ("appointment_razorpay_credential_verification", "environment"),
        ("appointment_razorpay_credential_verification", "credential_version"),
        ("appointment_razorpay_credential_verification", "evidence_reference"),
        ("appointment_razorpay_credential_verification", "outcome"),
        ("appointment_razorpay_credential_verification", "verified_at"),
        ("appointment_razorpay_credential_verification", "actor_id"),
        ("appointment_razorpay_webhook_route", "business_id"),
        ("appointment_razorpay_webhook_route", "provider_id"),
        ("appointment_razorpay_webhook_route", "environment"),
        ("appointment_razorpay_webhook_route", "token_digest"),
        ("appointment_razorpay_webhook_route", "enabled"),
        ("appointment_razorpay_webhook_route", "generation"),
        ("appointment_razorpay_credential_audit", "business_id"),
        ("appointment_razorpay_credential_audit", "provider_id"),
        ("appointment_razorpay_credential_audit", "actor_id"),
        ("appointment_razorpay_credential_audit", "operation"),
        ("appointment_razorpay_credential_audit", "outcome_code"),
    )
    missing_catalog = []
    for table, columns, predicate in required_unique_indexes:
        if not _catalog_has_unique_index(env, table, columns, predicate):
            missing_catalog.append(f"unique index: {table} ({', '.join(columns)})")
    for table, column, target_table, target_column in required_foreign_keys:
        if not _catalog_has_restrictive_fk(env, table, column, target_table, target_column):
            missing_catalog.append(f"restrictive foreign key: {table}.{column}")
    for table, expression, label in required_checks:
        if not _catalog_has_check(env, table, expression):
            missing_catalog.append(f"check constraint: {table}.{label}")
    for table, column in required_columns:
        if not _catalog_column_required(env, table, column):
            missing_catalog.append(f"required column: {table}.{column}")
    if missing_catalog:
        raise UserError(
            "Appointment payment catalog validation failed for required invariants: %s."
            % "; ".join(missing_catalog)
        )

    env.cr.execute(
        "SELECT DISTINCT encryption_key_version "
        "FROM appointment_razorpay_credential ORDER BY encryption_key_version"
    )
    required_versions = {row[0] for row in env.cr.fetchall()}
    try:
        cipher = FernetCredentialCipher.from_environment(write_key_version=1)
    except Exception:
        # Stored credentials make a configured cipher mandatory. With no
        # stored credentials, only *present-but-invalid* configuration
        # rejects install; wholly absent configuration installs fail-closed.
        if required_versions or key_configuration_present():
            raise UserError(
                "Appointment payment encryption key configuration is invalid."
            ) from None
        cipher = None
    missing_versions = (
        missing_stored_key_versions(required_versions, cipher.read_key_versions)
        if cipher is not None else ()
    )
    if missing_versions:
        raise UserError(
            "Appointment payment encryption preflight failed: configured key versions are missing for stored credentials (%s)."
            % ", ".join(str(version) for version in missing_versions)
        )
