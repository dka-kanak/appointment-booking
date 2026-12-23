"""Pure fail-closed policies shared by native payment model guards."""

import re


APPOINTMENT_PROVIDER_CODE = "appointment_razorpay"


class NativePaymentIsolationError(ValueError):
    """A native payment record would cross the appointment provider boundary."""


def catalog_index_matches(columns, *, unique, valid, ready, predicate, required_columns,
                          required_predicate=None):
    """Match an exact ordinary-column unique index and its complete simple predicate."""
    if not (unique and valid and ready) or columns is None:
        return False
    actual = tuple(columns)
    required = tuple(required_columns)
    if any(column is None for column in actual) or len(actual) != len(required):
        return False
    if set(actual) != set(required):
        return False
    if required_predicate is None:
        return predicate is None
    return _predicate_terms(predicate) == _predicate_terms(required_predicate)


def _predicate_terms(expression):
    if not expression:
        return None
    # Only accept conjunctions of simple equality clauses. Anything more complex
    # fails closed; model invariants use equality predicates only.
    terms = re.split(r"\s+AND\s+", expression, flags=re.IGNORECASE)
    normalized = []
    for term in terms:
        term = re.sub(r"::(?:character varying|varchar|text|integer|boolean)", "", term,
                      flags=re.IGNORECASE)
        while re.search(r"\(([a-z_][a-z0-9_]*)\)", term, flags=re.IGNORECASE):
            term = re.sub(r"\(([a-z_][a-z0-9_]*)\)", r"\1", term, flags=re.IGNORECASE)
        term = re.sub(r"\s+", "", term)
        while term.startswith("(") and term.endswith(")"):
            term = term[1:-1]
        match = re.fullmatch(r"([a-z_][a-z0-9_]*)=('(?:''|[^'])*'|true|false|[0-9]+)",
                             term, flags=re.IGNORECASE)
        if not match:
            return None
        column, value = match.groups()
        normalized.append(column.lower() + "=" + (value if value.startswith("'") else value.lower()))
    return frozenset(normalized)


def catalog_fk_matches(source_columns, target_columns, *, delete_action, validated,
                       source_column, target_column):
    return (validated and delete_action == "r"
            and tuple(source_columns or ()) == (source_column,)
            and tuple(target_columns or ()) == (target_column,))


def catalog_check_matches(actual, expected):
    """Compare complete CHECK expressions as conservative boolean expression trees."""
    def parse(value):
        value = re.sub(r"::(?:character varying|varchar|text|integer|boolean)", "", value,
                       flags=re.IGNORECASE)
        value = re.sub(r"^\s*CHECK\s*", "", value, flags=re.IGNORECASE)
        tokens = re.findall(
            r"<>|<=|>=|!=|=|[()]|[A-Za-z_][A-Za-z_0-9]*|'(?:''|[^'])*'|[0-9]+|\S",
            value,
        )
        tokens = [token if token.startswith("'") else token.lower() for token in tokens]
        tokens = ["<>" if token == "!=" else token for token in tokens]
        position = 0

        def peek():
            return tokens[position] if position < len(tokens) else None

        def take(expected_token=None):
            nonlocal position
            token = peek()
            if token is None or (expected_token is not None and token != expected_token):
                raise ValueError("unsupported check expression")
            position += 1
            return token

        def parse_array_values():
            # Consume ALL/ANY array form deparsed by PostgreSQL for IN/NOT IN:
            #   <> ALL (ARRAY['a', 'b'])            -> not-in node (caller maps)
            #   = ANY ((ARRAY['a'])::text[])        -> any node (caller maps)
            # PostgreSQL documents NOT IN as shorthand for <> ALL, and
            # NOT (x IN y) == NOT (x = ANY y) in all cases, NULL semantics
            # included; canonicalizing both to ("not-in", left, values) is
            # therefore an exact equivalence, not an approximation.
            take()  # 'all' or 'any'
            take("(")
            depth = 1
            while peek() == "(":
                take("(")
                depth += 1
            if peek() == "array":
                take("array")
                take("[")
                values = [primary()]
                while peek() == ",":
                    take(",")
                    values.append(primary())
                take("]")
            elif peek() and peek().startswith("'{") and peek().endswith("}'"):
                token = take()
                inner = token[1:-1][1:-1]  # strip quotes, then braces
                if not inner:
                    raise ValueError("unsupported check expression")
                values = [("atom", "'" + v.replace("'", "''") + "'")
                          for v in inner.split(",")]
            else:
                raise ValueError("unsupported check expression")
            while depth > 0:
                if peek() == ")":
                    take(")")
                    depth -= 1
                elif peek() == "[":
                    take("[")
                    take("]")  # ::type[] cast residue (cast already stripped)
                else:
                    raise ValueError("unsupported check expression")
            return tuple(values)

        def primary():
            if peek() == "not":
                take("not")
                inner = primary()
                if isinstance(inner, tuple) and len(inner) == 3 and inner[0] == "any":
                    return ("not-in", inner[1], inner[2])
                raise ValueError("unsupported check expression")
            if peek() == "(":
                take("(")
                value = disjunction()
                take(")")
                return value
            token = take()
            if token in {"and", "or", "not", ")"}:
                raise ValueError("unsupported check expression")
            return ("atom", token)

        def comparison():
            left = primary()
            if peek() == "is":
                take("is")
                negate = peek() == "not"
                if negate:
                    take("not")
                right = take()
                if right not in {"null", "true", "false"}:
                    raise ValueError("unsupported check expression")
                return ("is-not" if negate else "is", left, right)
            negate = False
            if peek() == "not":
                take("not")
                negate = True
            if peek() == "in":
                take("in")
                take("(")
                values = [primary()]
                while peek() == ",":
                    take(",")
                    values.append(primary())
                take(")")
                return ("not-in" if negate else "in", left, tuple(values))
            if negate:
                raise ValueError("unsupported check expression")
            if peek() in {"=", "<>", "!=", "<", ">", "<=", ">="}:
                operator = take()
                if peek() == "any" and operator == "=":
                    return ("any", left, parse_array_values())
                if peek() == "all" and operator == "<>":
                    return ("not-in", left, parse_array_values())
                if peek() in {"any", "all"}:
                    raise ValueError("unsupported check expression")
                return (operator, left, primary())
            return left

        def conjunction():
            nodes = [comparison()]
            while peek() == "and":
                take("and")
                nodes.append(comparison())
            return nodes[0] if len(nodes) == 1 else ("and", tuple(nodes))

        def disjunction():
            nodes = [conjunction()]
            while peek() == "or":
                take("or")
                nodes.append(conjunction())
            return nodes[0] if len(nodes) == 1 else ("or", tuple(nodes))

        result = disjunction()
        if position != len(tokens):
            raise ValueError("unsupported check expression")
        return result

    try:
        return parse(actual) == parse(expected)
    except (ValueError, IndexError):
        return False


def missing_required_columns(existing_columns, required_columns):
    """Return required catalog columns absent from a table snapshot."""
    return tuple(sorted(set(required_columns) - set(existing_columns)))


def missing_stored_key_versions(stored_versions, configured_read_versions):
    return tuple(sorted(set(stored_versions) - set(configured_read_versions)))


def resolve_payment_method_lineage(method):
    """Return the complete primary-method chain; reject cycles and provider drift."""
    chain = []
    seen = set()
    current = method
    expected_provider_id = method.provider_id.id if method else None
    while current:
        if current.id in seen:
            raise NativePaymentIsolationError("Payment method primary ancestry contains a cycle.")
        seen.add(current.id)
        provider = current.provider_id
        if not provider or provider.id != expected_provider_id:
            raise NativePaymentIsolationError("Payment method primary ancestry has inconsistent providers.")
        chain.append(current)
        current = current.primary_payment_method_id
    return tuple(chain)


def ensure_native_method_lineage(method):
    chain = resolve_payment_method_lineage(method)
    for item in chain:
        if is_appointment_provider(item.provider_id.code, item.provider_id.appointment_business_id.id):
            raise NativePaymentIsolationError("Appointment payment methods are not available to native flows.")
    return chain


def effective_create_relations(values, defaults, field_names):
    """Model Odoo create precedence: defaults fill omitted fields, explicit vals win."""
    effective = {name: defaults[name] for name in field_names
                 if name not in values and name in defaults}
    effective.update({name: values[name] for name in field_names if name in values})
    return effective


def normalize_one2many_commands(value):
    """Mirror Odoo's dict-list normalization for one2many defaults."""
    if value and isinstance(value, (list, tuple)) and isinstance(value[0], dict):
        return [(0, 0, item) for item in value]
    return value or []


def ensure_identity_unchanged(current_id, target_id, label):
    if current_id != target_id:
        raise NativePaymentIsolationError(f"The {label} binding is immutable.")


def is_appointment_provider(code, business_id):
    return code == APPOINTMENT_PROVIDER_CODE or bool(business_id)


def is_named_constraint_violation(exc, *, table_name, constraint_name):
    """Match one PostgreSQL constraint failure from driver diagnostics."""
    diagnostics = getattr(exc, "diag", None)
    return bool(
        diagnostics
        and diagnostics.table_name == table_name
        and diagnostics.constraint_name == constraint_name
    )


def transaction_token_provider_mismatch_is_appointment_related(
        transaction_provider, token_provider, transaction_method_providers=(),
        token_method_providers=()):
    """Classify provider mismatch only when an identity in the relation is appointment scoped."""
    return any(
        provider is not None and is_appointment_provider(*provider)
        for provider in (transaction_provider, token_provider,
                         *transaction_method_providers, *token_method_providers)
    )


def readiness_is_usable(*, business_id, company_id, environment, business_active,
                        payment_enabled, providers, active_credentials):
    """Evaluate exact provider and credential snapshots without exposing their data."""
    if (not business_id or not company_id or environment not in {"test", "live"}
            or not business_active or not payment_enabled or len(providers) != 1
            or len(active_credentials) != 1):
        return False
    provider = providers[0]
    credential = active_credentials[0]
    if (provider.get("business_id") != business_id
            or provider.get("company_id") != company_id
            or provider.get("environment") != environment
            or provider.get("code") != APPOINTMENT_PROVIDER_CODE
            or not provider.get("active") or provider.get("published")
            or provider.get("allow_tokenization") or provider.get("allow_express_checkout")
            or provider.get("capture_manually") or provider.get("native_methods")
            or provider.get("module_linked")):
        return False
    if (credential.get("business_id") != business_id
            or credential.get("company_id") != company_id
            or credential.get("provider_id") != provider.get("id")
            or credential.get("environment") != environment
            or credential.get("state") != "active"
            or credential.get("verification_state") != "verified"
            or credential.get("revoked_at") or credential.get("retired_at")
            or not credential.get("decryptable")):
        return False
    return True


def ensure_method_not_appointment(provider_code, provider_business_id,
                                  primary_provider_code=None, primary_business_id=None,
                                  ancestor_provider_code=None, ancestor_business_id=None):
    if (is_appointment_provider(provider_code, provider_business_id)
            or is_appointment_provider(primary_provider_code, primary_business_id)
            or is_appointment_provider(ancestor_provider_code, ancestor_business_id)):
        raise NativePaymentIsolationError("Appointment payment methods are not available to native flows.")
    if (primary_provider_code and primary_provider_code != provider_code
            or primary_business_id and primary_business_id != provider_business_id):
        raise NativePaymentIsolationError("Payment brand and primary method do not match.")
    if (ancestor_provider_code and ancestor_provider_code != primary_provider_code
            or ancestor_business_id and ancestor_business_id != primary_business_id):
        raise NativePaymentIsolationError("Payment method primary relationship is inconsistent.")


def ensure_transaction_not_appointment(provider_code, provider_business_id,
                                       method_provider_code, method_business_id,
                                       primary_provider_code=None, primary_business_id=None,
                                       token_provider_code=None, token_business_id=None,
                                       token_method_provider_code=None,
                                       token_method_business_id=None,
                                       token_primary_provider_code=None,
                                       token_primary_business_id=None,
                                       transaction_method_id=None, token_method_id=None):
    appointment_relevant = any((
        is_appointment_provider(provider_code, provider_business_id),
        is_appointment_provider(method_provider_code, method_business_id),
        is_appointment_provider(primary_provider_code, primary_business_id),
        is_appointment_provider(token_provider_code, token_business_id),
        is_appointment_provider(token_method_provider_code, token_method_business_id),
        is_appointment_provider(token_primary_provider_code, token_primary_business_id),
    ))
    if (appointment_relevant and token_provider_code and transaction_method_id
            and token_method_id != transaction_method_id):
        raise NativePaymentIsolationError("Appointment transaction and token methods must match.")
    if any((
        is_appointment_provider(provider_code, provider_business_id),
        is_appointment_provider(method_provider_code, method_business_id),
        is_appointment_provider(primary_provider_code, primary_business_id),
        is_appointment_provider(token_provider_code, token_business_id),
        is_appointment_provider(token_method_provider_code, token_method_business_id),
        is_appointment_provider(token_primary_provider_code, token_primary_business_id),
    )):
        raise NativePaymentIsolationError("Appointment payments cannot use native transactions.")
    if provider_code != method_provider_code or provider_business_id != method_business_id:
        raise NativePaymentIsolationError("Payment provider and method do not match.")
    if primary_provider_code and primary_provider_code != method_provider_code:
        raise NativePaymentIsolationError("Payment brand and primary method do not match.")
    if token_provider_code and (
        token_provider_code != provider_code
        or bool(token_business_id) != bool(provider_business_id)
        or token_provider_code != method_provider_code
        or bool(token_business_id) != bool(method_business_id)
    ):
        raise NativePaymentIsolationError("Payment token and transaction provider do not match.")
    if token_provider_code and (
        token_provider_code != token_method_provider_code
        or bool(token_business_id) != bool(token_method_business_id)
        or (token_primary_provider_code and token_primary_provider_code != token_method_provider_code)
        or (token_primary_business_id and token_primary_business_id != token_method_business_id)
    ):
        raise NativePaymentIsolationError("Payment token and method relationships do not match.")


def ensure_token_not_appointment(provider_code, provider_business_id,
                                 method_provider_code, method_business_id,
                                 primary_provider_code=None, primary_business_id=None):
    if any((
        is_appointment_provider(provider_code, provider_business_id),
        is_appointment_provider(method_provider_code, method_business_id),
        is_appointment_provider(primary_provider_code, primary_business_id),
    )):
        raise NativePaymentIsolationError("Appointment payment tokens are not available to native flows.")
    if provider_code != method_provider_code or provider_business_id != method_business_id:
        raise NativePaymentIsolationError("Payment provider and token method do not match.")
    if primary_provider_code and primary_provider_code != method_provider_code:
        raise NativePaymentIsolationError("Payment token brand and primary method do not match.")
    if primary_business_id and primary_business_id != method_business_id:
        raise NativePaymentIsolationError("Payment token brand and primary method do not match.")


def remove_report_records(report, category, predicate):
    """Remove matching record keys while preserving all unrelated report entries."""
    entries = (report or {}).get(category)
    if not isinstance(entries, dict):
        return
    for record in tuple(entries):
        if predicate(record):
            entries.pop(record, None)
