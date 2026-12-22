"""Provider identity, scoped provisioning and native lifecycle protections."""

from psycopg2.errors import UniqueViolation

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import SQL

from ..services.native_security import (
    NativePaymentIsolationError,
    ensure_native_method_lineage,
    remove_report_records,
)


_APPOINTMENT_PROVIDER_CODE = "appointment_razorpay"
_APPOINTMENT_MANAGER_GROUP = "knk_appointment_booking.group_appointment_manager"
_SYSTEM_GROUP = "base.group_system"


def _refuse_appointment_code_reset(providers):
    """Never let field uninstallation erase an appointment provider identity."""
    if providers:
        raise UserError(
            _(
                "Appointment payment providers cannot be reset during module "
                "uninstallation. Remove their payment lineage through an approved process."
            )
        )


class PaymentProvider(models.Model):
    _inherit = "payment.provider"

    code = fields.Selection(
        selection_add=[(_APPOINTMENT_PROVIDER_CODE, "Appointment Razorpay")],
        ondelete={_APPOINTMENT_PROVIDER_CODE: _refuse_appointment_code_reset},
    )
    appointment_business_id = fields.Many2one(
        "appointment.business",
        string="Appointment Business",
        index=True,
        copy=False,
        ondelete="restrict",
        check_company=True,
    )
    appointment_payment_config_revision = fields.Integer(
        default=0,
        required=True,
        copy=False,
        groups=".",
        readonly=True,
    )

    _appointment_provider_identity_uniq = models.UniqueIndex(
        "(appointment_business_id, code, is_live) WHERE code = 'appointment_razorpay'",
        "An appointment business can only have one provider per environment.",
    )
    _appointment_provider_identity_check = models.Constraint(
        """CHECK (
            (
                code = 'appointment_razorpay'
                AND appointment_business_id IS NOT NULL
                AND is_live IS NOT NULL
                AND company_id IS NOT NULL
                AND module_id IS NULL
                AND is_published IS FALSE
            )
            OR
            (
                code <> 'appointment_razorpay'
                AND appointment_business_id IS NULL
            )
        )""",
        "Appointment provider identity must be business-scoped and private.",
    )

    @api.constrains(
        "appointment_business_id",
        "company_id",
        "code",
        "is_live",
        "module_id",
        "is_published",
    )
    def _check_appointment_provider_identity(self):
        for provider in self:
            if provider.code != _APPOINTMENT_PROVIDER_CODE:
                if provider.appointment_business_id:
                    raise ValidationError(
                        _("Only an appointment provider may reference an appointment business.")
                    )
                continue
            business = provider.appointment_business_id
            if (
                not business
                or provider.company_id != business.company_id
                or provider.is_live not in (False, True)
                or provider.module_id
                or provider.is_published
            ):
                raise ValidationError(
                    _(
                        "Appointment provider identity, company, environment or visibility "
                        "is invalid."
                    )
                )

    @api.model_create_multi
    def create(self, vals_list):
        defaults = self.default_get(["code", "appointment_business_id"])
        for values in vals_list:
            code = values.get("code", defaults.get("code"))
            business_id = values.get(
                "appointment_business_id", defaults.get("appointment_business_id")
            )
            if code == _APPOINTMENT_PROVIDER_CODE or business_id:
                raise AccessError(
                    _("Appointment payment providers can only be created by scoped provisioning.")
                )
        return super().create(vals_list)

    def write(self, vals):
        appointment_providers = self.sudo().filtered(
            lambda provider: provider.code == _APPOINTMENT_PROVIDER_CODE
            or provider.appointment_business_id
        )
        if appointment_providers:
            raise AccessError(
                _(
                    "Appointment payment provider changes require a dedicated "
                    "business-scoped configuration operation."
                )
            )
        if vals.get("code") == _APPOINTMENT_PROVIDER_CODE or vals.get(
            "appointment_business_id"
        ):
            raise AccessError(
                _("A native payment provider cannot be promoted to an appointment provider.")
            )
        return super().write(vals)

    def copy_data(self, default=None):
        defaults = dict(default or {})
        if (
            self.sudo().filtered(
                lambda provider: provider.code == _APPOINTMENT_PROVIDER_CODE
                or provider.appointment_business_id
            )
            or defaults.get("code") == _APPOINTMENT_PROVIDER_CODE
            or defaults.get("appointment_business_id")
        ):
            raise UserError(
                _("Appointment payment providers and identities cannot be copied.")
            )
        return super().copy_data(default=defaults)

    def copy(self, default=None):
        defaults = dict(default or {})
        if (
            self.sudo().filtered(
                lambda provider: provider.code == _APPOINTMENT_PROVIDER_CODE
                or provider.appointment_business_id
            )
            or defaults.get("code") == _APPOINTMENT_PROVIDER_CODE
            or defaults.get("appointment_business_id")
        ):
            raise UserError(
                _("Appointment payment providers and identities cannot be copied.")
            )
        return super().copy(default=defaults)

    def action_start_onboarding(self, menu_id=None):
        if self._has_appointment_identity():
            raise UserError(
                _("Appointment provider configuration uses business-scoped provisioning.")
            )
        return super().action_start_onboarding(menu_id=menu_id)

    def action_reset_credentials(self):
        if self._has_appointment_identity():
            raise UserError(
                _("Appointment provider identity cannot be reset by the native payment action.")
            )
        return super().action_reset_credentials()

    def action_add_payment_method(self):
        if self._has_appointment_identity():
            raise UserError(
                _("Appointment payment methods are managed only by a later scoped service.")
            )
        return super().action_add_payment_method()

    def action_toggle_is_published(self):
        if self._has_appointment_identity():
            raise UserError(_("Appointment providers cannot be published for native checkout."))
        return super().action_toggle_is_published()

    @api.ondelete(at_uninstall=False)
    def _unlink_appointment_provider(self):
        if self.sudo().filtered(
            lambda provider: provider.code == _APPOINTMENT_PROVIDER_CODE
            or provider.appointment_business_id
        ):
            raise UserError(
                _("Appointment payment providers cannot be deleted; archive them instead.")
            )

    @api.model
    def _setup_provider(self, provider_code, **kwargs):
        if provider_code == _APPOINTMENT_PROVIDER_CODE:
            raise UserError(
                _("Appointment providers must use business-scoped provisioning, not native setup.")
            )
        return super()._setup_provider(provider_code, **kwargs)

    @api.model
    def _remove_provider(self, provider_code, **kwargs):
        if provider_code == _APPOINTMENT_PROVIDER_CODE:
            raise UserError(
                _("Appointment provider identity cannot be reset by native provider removal.")
            )
        return super()._remove_provider(provider_code, **kwargs)

    @api.model
    def _find_available_providers(self, *args, report=None, **kwargs):
        providers = super()._find_available_providers(*args, report=report, **kwargs)
        appointment_ids = providers.filtered(
            lambda provider: provider.code == _APPOINTMENT_PROVIDER_CODE
            or provider.appointment_business_id
        )
        remove_report_records(
            report,
            "providers",
            lambda provider: provider.code == _APPOINTMENT_PROVIDER_CODE
            or bool(provider.appointment_business_id),
        )
        return providers - appointment_ids

    def _find_available_payment_methods(self, *args, report=None, **kwargs):
        methods = super()._find_available_payment_methods(*args, report=report, **kwargs)
        remove_report_records(
            report,
            "payment_methods",
            self._method_has_appointment_scope,
        )
        return methods.filtered(lambda method: not self._method_has_appointment_scope(method))

    def _find_available_tokens(self, partner_id, **kwargs):
        tokens = super()._find_available_tokens(partner_id, **kwargs)
        return tokens.filtered(
            lambda token: token.provider_id.code != _APPOINTMENT_PROVIDER_CODE
            and not token.provider_id.appointment_business_id
            and token.payment_method_id.provider_id == token.provider_id
            and not self._method_has_appointment_scope(token.payment_method_id)
        )

    @api.model
    def _method_has_appointment_scope(self, method):
        if not method:
            return False
        try:
            ensure_native_method_lineage(method)
            return False
        except NativePaymentIsolationError:
            return True

    @api.model
    def _provision_appointment_provider(self, business, *, environment):
        """Return the unique provider for an authorized business and environment.

        This private server-side entry point creates provider identities only.
        It never copies a provider, credentials, payment methods or brands.
        """
        if getattr(business, "_name", None) != "appointment.business":
            raise ValidationError(_("An appointment business is required."))
        business.ensure_one()
        if not isinstance(environment, str) or environment not in {"test", "live"}:
            raise ValidationError(_("The payment environment is invalid."))
        business = self.env["appointment.business"].browse(business.id).exists()
        if not business:
            raise ValidationError(_("The appointment business is unavailable."))
        business.ensure_one()
        self._check_provisioning_actor(business)

        business._touch_payment_configuration()
        business.invalidate_recordset(["company_id", "manager_user_ids", "active"])
        self._check_provisioning_actor(business)
        if not business.active:
            raise UserError(_("Payment provider setup requires an active business."))

        is_live = environment == "live"
        providers_sudo = self.sudo().with_context(active_test=False)
        domain = [
            ("appointment_business_id", "=", business.id),
            ("code", "=", _APPOINTMENT_PROVIDER_CODE),
            ("is_live", "=", is_live),
        ]
        providers = providers_sudo.search(domain, limit=2)
        if len(providers) > 1:
            raise UserError(
                _(
                    "Appointment provider identity is ambiguous; reload and contact an "
                    "administrator."
                )
            )
        if providers:
            provider = providers
            provider._touch_payment_configuration()
            provider.invalidate_recordset(
                ["appointment_business_id", "company_id", "code", "is_live", "module_id"]
            )
            provider._check_appointment_provider_identity()
            return provider.with_env(self.env(su=False))

        values = {
            "name": _(
                "%(business)s — Razorpay (%(environment)s)",
                business=business.display_name,
                environment=environment.title(),
            ),
            "code": _APPOINTMENT_PROVIDER_CODE,
            "appointment_business_id": business.id,
            "company_id": business.company_id.id,
            "is_live": is_live,
            "module_id": False,
            "is_published": False,
            "active": True,
            "capture_manually": False,
            "allow_tokenization": False,
            "allow_express_checkout": False,
        }
        try:
            with providers_sudo.env.cr.savepoint():
                provider = super(PaymentProvider, providers_sudo).create([values])
        except UniqueViolation:
            raise UserError(
                _("Payment provider configuration changed; reload and retry.")
            ) from None
        provider._check_appointment_provider_identity()
        return provider.with_env(self.env(su=False))

    @api.model
    def _archive_appointment_provider(self, provider):
        """Archive one appointment provider through an authorized scoped path."""
        if getattr(provider, "_name", None) != "payment.provider":
            raise ValidationError(_("A payment provider is required."))
        provider.ensure_one()
        provider = self.sudo().browse(provider.id).exists()
        if not provider or provider.code != _APPOINTMENT_PROVIDER_CODE:
            raise ValidationError(_("An appointment payment provider is required."))
        provider.ensure_one()
        provider._check_appointment_provider_identity()
        business = provider.appointment_business_id.with_env(self.env(su=False))
        self._check_provisioning_actor(business)
        business._touch_payment_configuration()
        business.invalidate_recordset(["company_id", "manager_user_ids", "active"])
        self._check_provisioning_actor(business)
        provider.invalidate_recordset(
            ["appointment_business_id", "company_id", "code", "is_live", "module_id", "active"]
        )
        provider._check_appointment_provider_identity()
        provider._touch_payment_configuration()
        if provider.active:
            super(PaymentProvider, provider).write(
                {"active": False, "is_published": False}
            )
        return provider.with_env(self.env(su=False))

    def _check_provisioning_actor(self, business):
        business = business.with_env(self.env(su=False))
        user = self.env.user
        is_system_admin = user.has_group(_SYSTEM_GROUP)
        is_assigned_manager = (
            user.has_group(_APPOINTMENT_MANAGER_GROUP)
            and user in business.manager_user_ids
        )
        if not (is_system_admin or is_assigned_manager):
            raise AccessError(_("You are not authorized to configure this business."))
        business.check_access("write")
        if business.company_id not in self.env.companies:
            raise AccessError(_("Select the business company before configuring its provider."))

    def _has_appointment_identity(self):
        return bool(
            self.sudo().filtered(
                lambda provider: provider.code == _APPOINTMENT_PROVIDER_CODE
                or provider.appointment_business_id
            )
        )

    def _touch_payment_configuration(self):
        """Update this provider row after the business configuration row lock."""
        self.ensure_one()
        self.flush_recordset(["appointment_payment_config_revision"])
        revision = SQL.identifier("appointment_payment_config_revision")
        self.env.cr.execute(
            SQL(
                "UPDATE %s SET %s = %s + 1 WHERE id = %s",
                SQL.identifier(self._table),
                revision,
                revision,
                self.id,
            )
        )
        if self.env.cr.rowcount != 1:
            raise ValidationError(_("The payment provider no longer exists."))
        self.invalidate_recordset(["appointment_payment_config_revision"], flush=False)


def uninstall_hook(env):
    """Veto uninstall while any appointment provider identity exists."""
    providers = env["payment.provider"].sudo().with_context(active_test=False)
    if providers.search_count([
        "|",
        ("code", "=", _APPOINTMENT_PROVIDER_CODE),
        ("appointment_business_id", "!=", False),
    ]):
        raise UserError(
            _(
                "The appointment payment module cannot be uninstalled while provider "
                "identities or payment lineage remain."
            )
        )
