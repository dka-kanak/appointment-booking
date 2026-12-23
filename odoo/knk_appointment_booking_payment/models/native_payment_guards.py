"""Fail-closed isolation of appointment identities from native payment flows."""

from odoo import api, models
from odoo.exceptions import AccessError, ConcurrencyError, ValidationError
from psycopg2.errors import UniqueViolation

from ..services.native_security import (
    NativePaymentIsolationError,
    ensure_method_not_appointment,
    ensure_identity_unchanged,
    ensure_token_not_appointment,
    ensure_transaction_not_appointment,
    ensure_native_method_lineage,
    effective_create_relations,
    normalize_one2many_commands,
    is_appointment_provider,
    is_named_constraint_violation,
)


_APPOINTMENT_CODE = "appointment_razorpay"
_APPOINTMENT_METHOD_UNIQUE_CONSTRAINT = "payment_method_provider_id_code_uniq"


def _provider_is_appointment(provider):
    return bool(provider) and is_appointment_provider(
        provider.code, provider.appointment_business_id.id
    )


def _provider_for_id(env, provider_id):
    if not provider_id:
        return env["payment.provider"]
    return env["payment.provider"].sudo().browse(provider_id).exists()


def _method_for_id(env, method_id):
    if not method_id:
        return env["payment.method"]
    return env["payment.method"].sudo().browse(method_id).exists()


def _effective_relations(model, values, field_names):
    omitted = [name for name in field_names if name not in values]
    defaults = model.default_get(omitted) if omitted else {}
    return effective_create_relations(values, defaults, field_names)


def _require_existing_relation(record, label, *, required=False):
    if not record and required:
        raise ValidationError(f"The effective {label} relation is missing or invalid.")
    return record


def _method_is_appointment_scope(method):
    if not method:
        return False
    try:
        ensure_native_method_lineage(method)
        return False
    except NativePaymentIsolationError:
        return True


def _transaction_is_appointment_scope(transaction):
    return (
        _provider_is_appointment(transaction.provider_id)
        or _method_is_appointment_scope(transaction.payment_method_id)
        or bool(transaction.token_id and (
            _provider_is_appointment(transaction.token_id.provider_id)
            or _method_is_appointment_scope(transaction.token_id.payment_method_id)
        ))
    )


def _source_is_appointment_scope(env, source_transaction_id):
    if not source_transaction_id:
        return False
    source = env["payment.transaction"].sudo().browse(source_transaction_id).exists()
    return bool(source and source.filtered(_transaction_is_appointment_scope))


def _validate_brand_commands(env, primary_provider, commands, primary_method=None):
    """Validate inverse brand relation commands before native method writes."""
    for command in commands or ():
        if not isinstance(command, (tuple, list)) or len(command) < 1:
            raise ValidationError("Payment method brand operation is invalid.")
        operation = command[0]
        if operation == 0:
            values = command[2] if len(command) > 2 else {}
            provider = _provider_for_id(
                env, values.get("provider_id", primary_provider.id if primary_provider else False)
            )
            ensure_method_not_appointment(
                provider.code if provider else None,
                provider.appointment_business_id.id if provider else None,
                primary_provider.code if primary_provider else None,
                primary_provider.appointment_business_id.id if primary_provider else None,
            )
        elif operation in {1, 4, 6}:
            lineage_ids = None
            ids = ([command[1]] if operation in {1, 4} else list(command[2]))
            if operation == 6 and primary_method:
                desired_ids = set(ids)
                current_ids = set(primary_method.brand_ids.ids)
                lineage_ids = desired_ids.symmetric_difference(current_ids)
                changed = current_ids != desired_ids
                ids = list(desired_ids)
            elif operation == 6:
                changed = bool(ids)
            brands = env["payment.method"].sudo().browse(ids).exists()
            for brand in brands:
                ensure_native_method_lineage(brand)
                values = command[2] if operation == 1 and len(command) > 2 and isinstance(command[2], dict) else {}
                provider = _provider_for_id(
                    env, values.get("provider_id", brand.provider_id.id),
                )
                ensure_method_not_appointment(
                    provider.code if provider else None,
                    provider.appointment_business_id.id if provider else None,
                    primary_provider.code if primary_provider else None,
                    primary_provider.appointment_business_id.id if primary_provider else None,
                )
            if operation == 1:
                changed = bool({"provider_id", "primary_payment_method_id"} & command[2].keys()) \
                    if len(command) > 2 and isinstance(command[2], dict) else False
            elif operation == 4:
                changed = bool(brands and primary_method and
                               brands[0].primary_payment_method_id != primary_method)
                lineage_ids = set(brands.ids) if changed else set()
            elif operation == 6 and not primary_method:
                lineage_ids = set(brands.ids) if changed else set()
            lineage_brands = env["payment.method"].sudo().browse(list(lineage_ids or brands.ids)).exists()
            if changed and lineage_brands:
                used_tx = env["payment.transaction"].sudo().search_count([
                    ("payment_method_id", "in", lineage_brands.ids),
                ])
                used_tokens = env["payment.token"].sudo().search_count([
                    ("payment_method_id", "in", lineage_brands.ids),
                ])
                if used_tx or used_tokens:
                    raise ValidationError("A payment brand with payment lineage cannot be reassigned.")
        elif operation in {2, 3}:
            brand = env["payment.method"].sudo().browse(command[1]).exists()
            if brand and primary_method and brand.primary_payment_method_id == primary_method:
                if (env["payment.transaction"].sudo().search_count([
                        ("payment_method_id", "=", brand.id),
                    ]) or env["payment.token"].sudo().search_count([
                        ("payment_method_id", "=", brand.id),
                    ])):
                    raise ValidationError("A payment brand with payment lineage cannot be detached.")
        elif operation == 5:
            brands = primary_method.brand_ids if primary_method else env["payment.method"]
            if brands and (env["payment.transaction"].sudo().search_count([
                    ("payment_method_id", "in", brands.ids),
                ]) or env["payment.token"].sudo().search_count([
                    ("payment_method_id", "in", brands.ids),
                ])):
                raise ValidationError("Payment brands with lineage cannot be cleared.")
        else:
            raise ValidationError("Payment method brand operation is unsupported.")


class PaymentTransaction(models.Model):
    _inherit = "payment.transaction"

    @api.model_create_multi
    def create(self, vals_list):
        # Validate the entire batch before native reference allocation, mode and partner snapshots,
        # provider-specific create hooks, or the inherited ORM create.
        for values in vals_list:
            if _source_is_appointment_scope(self.env, values.get("source_transaction_id")):
                raise AccessError("Native transactions cannot link to an appointment transaction.")
            relations = _effective_relations(
                self, values, ("provider_id", "payment_method_id", "token_id")
            )
            provider = _require_existing_relation(
                _provider_for_id(self.env, relations.get("provider_id")),
                "transaction provider", required=True,
            )
            method = _require_existing_relation(
                _method_for_id(self.env, relations.get("payment_method_id")),
                "transaction payment method", required=True,
            )
            primary = method.primary_payment_method_id if method else self.env["payment.method"]
            token = _require_existing_relation(
                self.env["payment.token"].sudo().browse(relations.get("token_id")).exists(),
                "transaction token", required=bool(relations.get("token_id")),
            )
            token_method = token.payment_method_id if token else self.env["payment.method"]
            token_primary = token_method.primary_payment_method_id if token_method else self.env["payment.method"]
            try:
                ensure_native_method_lineage(method)
                if token_method:
                    ensure_native_method_lineage(token_method)
                ensure_transaction_not_appointment(
                    provider.code if provider else None,
                    provider.appointment_business_id.id if provider else None,
                    method.provider_id.code if method else None,
                    method.provider_id.appointment_business_id.id if method else None,
                    primary.provider_id.code if primary else None,
                    primary.provider_id.appointment_business_id.id if primary else None,
                    token.provider_id.code if token else None,
                    token.provider_id.appointment_business_id.id if token else None,
                    token_method.provider_id.code if token_method else None,
                    token_method.provider_id.appointment_business_id.id if token_method else None,
                    token_primary.provider_id.code if token_primary else None,
                    token_primary.provider_id.appointment_business_id.id if token_primary else None,
                    transaction_method_id=method.id,
                    token_method_id=token_method.id if token_method else None,
                )
            except NativePaymentIsolationError as exc:
                raise AccessError(str(exc)) from None
        return super().create(vals_list)

    def _create_appointment_transaction(self, vals):
        """Trusted creation path for the payment-intent service only.

        Generic create above remains denied for appointment providers. This
        private helper is callable only from server-side intent code after
        booking ownership, readiness and lock checks; it validates that the
        provider/method pair is genuinely appointment-scoped, then delegates
        to the native create exactly once.
        """
        provider = _require_existing_relation(
            _provider_for_id(self.env, vals.get("provider_id")),
            "transaction provider", required=True)
        method = _require_existing_relation(
            _method_for_id(self.env, vals.get("payment_method_id")),
            "transaction payment method", required=True)
        if not _provider_is_appointment(provider) \
                or method.provider_id != provider:
            raise AccessError("Appointment transaction requires its appointment provider and method.")
        allowed = {"provider_id", "payment_method_id", "partner_id", "amount", "currency_id"}
        if set(vals) - allowed or not method or method.primary_payment_method_id or method.brand_ids:
            raise AccessError("Appointment transaction method lineage is not valid for this flow.")
        if method.code != _APPOINTMENT_CODE or not provider.appointment_business_id:
            raise AccessError("Appointment transaction method lineage is not valid for this flow.")
        return super(PaymentTransaction, self.sudo().with_context({})).create([dict(vals)])

    def write(self, vals):
        if "source_transaction_id" in vals and _source_is_appointment_scope(
                self.env, vals.get("source_transaction_id")):
            raise AccessError("Native transactions cannot link to an appointment transaction.")
        if self.sudo().filtered(_transaction_is_appointment_scope):
            raise AccessError("Appointment transactions cannot use native lifecycle writes.")
        touches_identity = bool({"provider_id", "payment_method_id", "token_id"} & vals.keys())
        if touches_identity:
            for transaction in self.sudo():
                current_provider = transaction.provider_id
                target_provider = _provider_for_id(
                    self.env, vals.get("provider_id", current_provider.id)
                )
                current_method = transaction.payment_method_id
                target_method = _method_for_id(
                    self.env, vals.get("payment_method_id", current_method.id)
                )
                current_token = transaction.token_id
                target_token = self.env["payment.token"].sudo().browse(
                    vals.get("token_id", current_token.id)
                ).exists()
                current_token_method = current_token.payment_method_id if current_token else self.env["payment.method"]
                current_token_primary = current_token_method.primary_payment_method_id if current_token_method else self.env["payment.method"]
                target_token_method = target_token.payment_method_id if target_token else self.env["payment.method"]
                target_token_primary = target_token_method.primary_payment_method_id if target_token_method else self.env["payment.method"]
                try:
                    ensure_native_method_lineage(current_method)
                    ensure_native_method_lineage(target_method)
                    if current_token_method:
                        ensure_native_method_lineage(current_token_method)
                    if target_token_method:
                        ensure_native_method_lineage(target_token_method)
                    ensure_transaction_not_appointment(
                        current_provider.code,
                        current_provider.appointment_business_id.id,
                        current_method.provider_id.code,
                        current_method.provider_id.appointment_business_id.id,
                        (current_method.primary_payment_method_id.provider_id.code
                         if current_method.primary_payment_method_id else current_method.provider_id.code),
                        (current_method.primary_payment_method_id.provider_id.appointment_business_id.id
                         if current_method.primary_payment_method_id else current_method.provider_id.appointment_business_id.id),
                        current_token.provider_id.code if current_token else None,
                        current_token.provider_id.appointment_business_id.id if current_token else None,
                        current_token_method.provider_id.code if current_token_method else None,
                        current_token_method.provider_id.appointment_business_id.id if current_token_method else None,
                        current_token_primary.provider_id.code if current_token_primary else None,
                        current_token_primary.provider_id.appointment_business_id.id if current_token_primary else None,
                        transaction_method_id=current_method.id,
                        token_method_id=current_token_method.id if current_token_method else None,
                    )
                    ensure_transaction_not_appointment(
                        target_provider.code if target_provider else None,
                        target_provider.appointment_business_id.id if target_provider else None,
                        target_method.provider_id.code if target_method else None,
                        target_method.provider_id.appointment_business_id.id if target_method else None,
                        (target_method.primary_payment_method_id.provider_id.code
                         if target_method and target_method.primary_payment_method_id else
                         target_method.provider_id.code if target_method else None),
                        (target_method.primary_payment_method_id.provider_id.appointment_business_id.id
                         if target_method and target_method.primary_payment_method_id else
                         target_method.provider_id.appointment_business_id.id if target_method else None),
                        target_token.provider_id.code if target_token else None,
                        target_token.provider_id.appointment_business_id.id if target_token else None,
                        target_token_method.provider_id.code if target_token_method else None,
                        target_token_method.provider_id.appointment_business_id.id if target_token_method else None,
                        target_token_primary.provider_id.code if target_token_primary else None,
                        target_token_primary.provider_id.appointment_business_id.id if target_token_primary else None,
                        transaction_method_id=target_method.id if target_method else None,
                        token_method_id=target_token_method.id if target_token_method else None,
                    )
                except NativePaymentIsolationError as exc:
                    raise AccessError(str(exc)) from None
                try:
                    if "provider_id" in vals:
                        ensure_identity_unchanged(current_provider.id, target_provider.id, "transaction provider")
                    if "payment_method_id" in vals:
                        ensure_identity_unchanged(current_method.id, target_method.id, "transaction method")
                except NativePaymentIsolationError as exc:
                    raise ValidationError(str(exc)) from None
        return super().write(vals)


class PaymentMethod(models.Model):
    _inherit = "payment.method"

    @api.model_create_multi
    def create(self, vals_list):
        for values in vals_list:
            relations = _effective_relations(
                    self, values, ("provider_id", "primary_payment_method_id", "brand_ids")
            )
            provider = _require_existing_relation(
                _provider_for_id(self.env, relations.get("provider_id")),
                "payment-method provider", required=True,
            )
            primary = _require_existing_relation(
                _method_for_id(self.env, relations.get("primary_payment_method_id")),
                "primary payment method", required=bool(relations.get("primary_payment_method_id")),
            )
            primary_primary = primary.primary_payment_method_id if primary else self.env["payment.method"]
            try:
                if primary:
                    ensure_native_method_lineage(primary)
                ensure_method_not_appointment(
                    provider.code if provider else None,
                    provider.appointment_business_id.id if provider else None,
                    primary.provider_id.code if primary else None,
                    primary.provider_id.appointment_business_id.id if primary else None,
                    primary_primary.provider_id.code if primary_primary else None,
                    primary_primary.provider_id.appointment_business_id.id if primary_primary else None,
                )
                _validate_brand_commands(
                    self.env, provider, normalize_one2many_commands(relations.get("brand_ids"))
                )
            except NativePaymentIsolationError as exc:
                raise AccessError(str(exc)) from None
        return super().create(vals_list)

    def _ensure_appointment_method(self, provider):
        """Return (creating if needed) the appointment provider's method.

        Trusted path for the payment-intent service only; generic create
        above remains denied for appointment scope. The method is a plain
        native record bound to the appointment provider, unpublished by
        virtue of its provider, with no tokenization/express flags copied.
        """
        if not _provider_is_appointment(provider):
            raise AccessError("Appointment method requires an appointment provider.")
        existing = self.sudo().with_context(active_test=False).search([
            ("provider_id", "=", provider.id),
            ("code", "=", _APPOINTMENT_CODE),
        ], limit=1)
        if existing:
            return existing
        savepoint_entered = False
        try:
            with self.env.cr.savepoint():
                savepoint_entered = True
                return super(PaymentMethod, self.sudo().with_context({})).create([{
                    "name": "Appointment Razorpay",
                    "code": _APPOINTMENT_CODE,
                    "provider_id": provider.id,
                }])
        except UniqueViolation as exc:
            if not savepoint_entered or not is_named_constraint_violation(
                exc,
                table_name="payment_method",
                constraint_name=_APPOINTMENT_METHOD_UNIQUE_CONSTRAINT,
            ):
                raise
            # The savepoint has rolled back. Odoo's outer request/RPC retry
            # rolls back this transaction and reruns the complete operation
            # with a fresh REPEATABLE READ snapshot.
            raise ConcurrencyError(
                "Appointment payment method was concurrently created; retry the transaction."
            ) from exc

    def write(self, vals):
        methods_sudo = self.sudo()
        if (methods_sudo | methods_sudo.mapped("brand_ids")).filtered(
            _method_is_appointment_scope
        ):
            raise AccessError("Appointment payment methods are not available to native flows.")
        touches_association = bool({"provider_id", "primary_payment_method_id"} & vals.keys())
        if touches_association:
            for method in self.sudo():
                dependent_brands = self.sudo().search([("primary_payment_method_id", "=", method.id)])
                provider = _provider_for_id(self.env, vals.get("provider_id", method.provider_id.id))
                primary = _method_for_id(
                    self.env,
                    vals.get("primary_payment_method_id", method.primary_payment_method_id.id),
                )
                primary_primary = primary.primary_payment_method_id if primary else self.env["payment.method"]
                if dependent_brands and "provider_id" in vals and provider.id != method.provider_id.id:
                    raise ValidationError("A primary payment method with brands cannot be reassigned.")
                if "primary_payment_method_id" in vals and vals.get("primary_payment_method_id"):
                    related_tx = self.env["payment.transaction"].sudo().search_count([
                        ("payment_method_id", "in", dependent_brands.ids),
                    ])
                    related_tokens = self.env["payment.token"].sudo().search_count([
                        ("payment_method_id", "in", dependent_brands.ids),
                    ])
                    if related_tx or related_tokens:
                        raise ValidationError("A primary method with payment lineage cannot be reassigned.")
                if "primary_payment_method_id" in vals and vals.get("primary_payment_method_id") != method.primary_payment_method_id.id:
                    used_tx = self.env["payment.transaction"].sudo().search_count([
                        ("payment_method_id", "in", method.ids + method.brand_ids.ids),
                    ])
                    used_tokens = self.env["payment.token"].sudo().search_count([
                        ("payment_method_id", "in", method.ids + method.brand_ids.ids),
                    ])
                    if used_tx or used_tokens:
                        raise ValidationError("A payment method with payment lineage cannot change its primary method.")
                try:
                    ensure_native_method_lineage(method)
                    if primary:
                        ensure_native_method_lineage(primary)
                    ensure_method_not_appointment(
                        method.provider_id.code,
                        method.provider_id.appointment_business_id.id,
                        (method.primary_payment_method_id.provider_id.code
                         if method.primary_payment_method_id else None),
                        (method.primary_payment_method_id.provider_id.appointment_business_id.id
                         if method.primary_payment_method_id else None),
                    )
                    ensure_method_not_appointment(
                        provider.code if provider else None,
                        provider.appointment_business_id.id if provider else None,
                        primary.provider_id.code if primary else None,
                        primary.provider_id.appointment_business_id.id if primary else None,
                        primary_primary.provider_id.code if primary_primary else None,
                        primary_primary.provider_id.appointment_business_id.id if primary_primary else None,
                    )
                except NativePaymentIsolationError as exc:
                    raise AccessError(str(exc)) from None
                if "provider_id" in vals:
                    if provider.id != method.provider_id.id:
                        used_method_ids = method.ids + method.brand_ids.ids
                        has_transactions = self.env["payment.transaction"].sudo().search_count([
                            ("payment_method_id", "in", used_method_ids),
                        ])
                        has_tokens = self.env["payment.token"].sudo().search_count([
                            ("payment_method_id", "in", used_method_ids),
                        ])
                        if has_transactions or has_tokens:
                            raise ValidationError(
                                "A payment method with transaction or token lineage cannot be reassigned."
                            )
        if "brand_ids" in vals:
            for method in self.sudo():
                _validate_brand_commands(self.env, method.provider_id, vals["brand_ids"], method)
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_appointment_payment_method(self):
        methods_sudo = self.sudo()
        if (methods_sudo | methods_sudo.mapped("brand_ids")).filtered(
            _method_is_appointment_scope
        ):
            raise AccessError("Appointment payment methods cannot be removed through native flows.")


class PaymentToken(models.Model):
    _inherit = "payment.token"

    @api.model_create_multi
    def create(self, vals_list):
        for values in vals_list:
            relations = _effective_relations(self, values, ("provider_id", "payment_method_id"))
            provider = _require_existing_relation(
                _provider_for_id(self.env, relations.get("provider_id")),
                "token provider", required=True,
            )
            method = _require_existing_relation(
                _method_for_id(self.env, relations.get("payment_method_id")),
                "token payment method", required=True,
            )
            primary = method.primary_payment_method_id if method else self.env["payment.method"]
            try:
                ensure_native_method_lineage(method)
                ensure_token_not_appointment(
                    provider.code if provider else None,
                    provider.appointment_business_id.id if provider else None,
                    method.provider_id.code if method else None,
                    method.provider_id.appointment_business_id.id if method else None,
                    primary.provider_id.code if primary else None,
                    primary.provider_id.appointment_business_id.id if primary else None,
                )
            except NativePaymentIsolationError as exc:
                raise AccessError(str(exc)) from None
        return super().create(vals_list)

    def write(self, vals):
        if self.sudo().filtered(lambda token: (
            _provider_is_appointment(token.provider_id)
            or _method_is_appointment_scope(token.payment_method_id)
        )):
            raise AccessError("Appointment tokens are not available to native flows.")
        if {"provider_id", "payment_method_id"} & vals.keys():
            for token in self.sudo():
                provider = _provider_for_id(self.env, vals.get("provider_id", token.provider_id.id))
                method = _method_for_id(
                    self.env, vals.get("payment_method_id", token.payment_method_id.id)
                )
                current_primary = token.payment_method_id.primary_payment_method_id
                primary = method.primary_payment_method_id if method else self.env["payment.method"]
                try:
                    ensure_native_method_lineage(token.payment_method_id)
                    if method:
                        ensure_native_method_lineage(method)
                    ensure_token_not_appointment(
                        token.provider_id.code,
                        token.provider_id.appointment_business_id.id,
                        token.payment_method_id.provider_id.code,
                        token.payment_method_id.provider_id.appointment_business_id.id,
                        current_primary.provider_id.code if current_primary else None,
                        current_primary.provider_id.appointment_business_id.id if current_primary else None,
                    )
                    ensure_token_not_appointment(
                        provider.code if provider else None,
                        provider.appointment_business_id.id if provider else None,
                        method.provider_id.code if method else None,
                        method.provider_id.appointment_business_id.id if method else None,
                        primary.provider_id.code if primary else None,
                        primary.provider_id.appointment_business_id.id if primary else None,
                    )
                except NativePaymentIsolationError as exc:
                    raise AccessError(str(exc)) from None
                try:
                    if "provider_id" in vals:
                        ensure_identity_unchanged(token.provider_id.id, provider.id, "token provider")
                    if "payment_method_id" in vals:
                        ensure_identity_unchanged(token.payment_method_id.id, method.id, "token method")
                except NativePaymentIsolationError as exc:
                    raise ValidationError(str(exc)) from None
        return super().write(vals)
