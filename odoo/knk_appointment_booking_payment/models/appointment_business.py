"""Appointment business hooks for payment identity and configuration locking."""

from odoo import _, fields, models
from odoo.exceptions import MissingError, UserError
from odoo.tools import SQL

from ..services.native_security import readiness_is_usable


_PAYMENT_REVISION_FIELD = "appointment_payment_config_revision"
_PAYMENT_PROVIDER_CODE = "appointment_razorpay"


class AppointmentBusiness(models.Model):
    _inherit = "appointment.business"

    appointment_payment_config_revision = fields.Integer(
        default=0,
        required=True,
        copy=False,
        groups=".",
        readonly=True,
    )
    appointment_payment_provider_ids = fields.One2many(
        "payment.provider", "appointment_business_id", readonly=True,
    )
    appointment_payment_credential_ids = fields.One2many(
        "appointment.razorpay.credential", "business_id", readonly=True,
    )

    def action_open_razorpay_credential_submission(self):
        """Open the authenticated, business-scoped credential form."""
        self.ensure_one()
        provider_model = self.env["payment.provider"]
        provider_model._check_provisioning_actor(self)
        if not self.active:
            raise UserError(_("Payment setup requires an active business."))
        return {
            "type": "ir.actions.act_url",
            "url": f"/appointment/payment/config/{self.id}/credentials",
            "target": "self",
        }

    def _get_razorpay_readiness(self, *, environment):
        """Return an opaque, exact-scope readiness result for internal callers only."""
        self.ensure_one()
        if not isinstance(environment, str) or environment not in {"test", "live"}:
            return False
        provider_model = self.env["payment.provider"]
        provider_model._check_provisioning_actor(self)
        if not self.active or not self.company_id:
            return False

        providers = provider_model.sudo().with_context(active_test=False).search([
            ("appointment_business_id", "=", self.id),
            ("is_live", "=", environment == "live"),
        ])
        Credential = self.env["appointment.razorpay.credential"].sudo().with_context(
            active_test=False
        )
        credentials = Credential.search([
            ("business_id", "=", self.id),
            ("environment", "=", environment),
            ("state", "=", "active"),
        ])
        if providers:
            # Also inspect every active row attached to the selected provider, even if a
            # malformed row claims another business or environment.
            credentials |= Credential.search([
                ("provider_id", "in", providers.ids),
                ("state", "=", "active"),
            ])
        provider_facts = []
        for provider in providers:
            provider_facts.append({
                "id": provider.id,
                "business_id": provider.appointment_business_id.id,
                "company_id": provider.company_id.id,
                "environment": "live" if provider.is_live else "test",
                "code": provider.code,
                "module_linked": bool(provider.module_id),
                "active": provider.active,
                "published": provider.is_published,
                "allow_tokenization": provider.allow_tokenization,
                "allow_express_checkout": provider.allow_express_checkout,
                "capture_manually": provider.capture_manually,
                "native_methods": bool(provider.payment_method_ids),
            })
        credential_facts = []
        for credential in credentials:
            decryptable = False
            if (
                credential.verification_state == "verified"
                and not credential.revoked_at
                and not credential.retired_at
            ):
                try:
                    credential._check_ciphertexts_decryptable()
                    decryptable = True
                except Exception:
                    decryptable = False
            credential_facts.append({
                "business_id": credential.business_id.id,
                "company_id": credential.company_id.id,
                "provider_id": credential.provider_id.id,
                "environment": credential.environment,
                "state": credential.state,
                "verification_state": credential.verification_state,
                "revoked_at": credential.revoked_at,
                "retired_at": credential.retired_at,
                "decryptable": decryptable,
            })
        return readiness_is_usable(
            business_id=self.id,
            company_id=self.company_id.id,
            environment=environment,
            business_active=self.active,
            payment_enabled=self.payment_online_enabled,
            providers=provider_facts,
            active_credentials=credential_facts,
        )

    def _is_razorpay_configured(self):
        """Authoritative config predicate (merchant configuration exists).

        True only with exactly one active test provider for this business
        (exact company, unpublished) and exactly one active, verified,
        decryptable test credential. Never raises for unauthorized callers
        (DTO/public contexts): any failure is simply False (fail closed).
        This does not imply Test Mode verification (see below).
        """
        self.ensure_one()
        try:
            providers = self.env["payment.provider"].sudo().with_context(
                active_test=False).search([
                    ("appointment_business_id", "=", self.id),
                    ("code", "=", _PAYMENT_PROVIDER_CODE),
                    ("is_live", "=", False),
                ])
            if len(providers) != 1:
                return False
            provider = providers
            if not provider.active or provider.is_published \
                    or provider.module_id \
                    or provider.company_id != self.company_id:
                return False
            credentials = self.env["appointment.razorpay.credential"].sudo().search([
                ("business_id", "=", self.id),
                ("provider_id", "=", provider.id),
                ("environment", "=", "test"),
                ("state", "=", "active"),
            ])
            if len(credentials) != 1:
                return False
            credential = credentials
            if credential.verification_state != "verified" \
                    or credential.revoked_at or credential.retired_at:
                return False
            credential._check_ciphertexts_decryptable()
            return True
        except Exception:
            return False

    def _is_razorpay_test_mode_verified(self):
        """Test Mode verification is NOT established until E7-B.

        Deliberately always False in this phase: mocked/local verification
        evidence is not Razorpay Test Mode verification. A future E7-B
        phase must replace this with evidence-backed state under separate
        approval. Customer-facing online availability therefore stays off.
        """
        self.ensure_one()
        return False

    def _touch_payment_configuration(self):
        """Update the business row to serialize payment-scope mutations.

        This is an actual row update, not a read lock. Under Odoo's
        repeatable-read isolation, a stale concurrent writer must restart its
        transaction instead of retrying against the same snapshot.
        """
        self.ensure_one()
        self.flush_recordset([_PAYMENT_REVISION_FIELD])
        revision = SQL.identifier(_PAYMENT_REVISION_FIELD)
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
            raise MissingError(_("The appointment business no longer exists."))
        self.invalidate_recordset([_PAYMENT_REVISION_FIELD], flush=False)

    def write(self, vals):
        guarded_fields = {"company_id", "manager_user_ids", "active"}
        if guarded_fields.intersection(vals):
            businesses = self.sorted("id")
            for business in businesses:
                business._touch_payment_configuration()
            self.invalidate_recordset(["company_id", "manager_user_ids", "active"])

            if "company_id" in vals:
                providers = self.env["payment.provider"].sudo().with_context(
                    active_test=False
                )
                for business in businesses:
                    if providers.search_count([
                        ("appointment_business_id", "=", business.id),
                        ("code", "=", _PAYMENT_PROVIDER_CODE),
                    ]):
                        raise UserError(
                            _(
                                "A business company cannot change after an appointment "
                                "payment provider has been created."
                            )
                        )
        return super().write(vals)
