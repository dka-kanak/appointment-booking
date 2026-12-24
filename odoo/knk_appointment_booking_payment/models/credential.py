"""Private credential, webhook routing and security audit records."""

from __future__ import annotations

import re
from datetime import timezone
from datetime import datetime

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from ..services.encryption import CredentialScope, EncryptedCredential, FernetCredentialCipher
from ..services.provider_adapter import (
    ProviderRejected,
    ProviderTimeout,
    ProviderUnavailable,
    get_default_adapter,
)
from ..services.verification import (
    CredentialVerificationError,
    CredentialVerificationEvidence,
    apply_verification_evidence,
    new_evidence_reference,
)
from ..services.routing import (
    RouteProvisioningResult,
    digest_route_token,
    generate_route_token,
)
from ..services.rotation import (
    Credential as LifecycleCredential,
    CredentialLifecycleError,
    CredentialState,
    VerificationStatus,
    activate_candidate,
    expire_overlap,
    revoke_credential,
    supersede_candidate,
)


_PROVIDER_CODE = "appointment_razorpay"
_MANAGER_GROUP = "knk_appointment_booking.group_appointment_manager"
_SYSTEM_GROUP = "base.group_system"
_LIFECYCLE_SELECTION = [
    ("verification_pending", "Verification Pending"),
    ("verified_candidate", "Verified Candidate"),
    ("active", "Active"),
    ("overlap", "Overlap"),
    ("retired", "Retired"),
    ("revoked", "Revoked"),
]
_VERIFICATION_SELECTION = [
    ("not_verified", "Not Verified"),
    ("verified", "Verified"),
    ("failed", "Failed"),
]
_SECRET_FIELDS = ("key_id_encrypted", "key_secret_encrypted", "webhook_secret_encrypted")


def _datetime_to_odoo(value):
    if value is None:
        return False
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValidationError(_("Credential lifecycle timestamps must be timezone-aware."))
    return fields.Datetime.to_string(value.astimezone(timezone.utc).replace(tzinfo=None))


class AppointmentRazorpayCredential(models.Model):
    _name = "appointment.razorpay.credential"
    _description = "Appointment Razorpay Credential"
    _order = "business_id, provider_id, environment, version desc, id desc"
    _check_company_auto = True

    business_id = fields.Many2one(
        "appointment.business", required=True, index=True, ondelete="restrict", check_company=True,
        copy=False,
    )
    provider_id = fields.Many2one(
        "payment.provider", required=True, index=True, ondelete="restrict", check_company=True,
        copy=False,
    )
    company_id = fields.Many2one(
        "res.company", related="business_id.company_id", store=True, readonly=True, index=True,
        copy=False,
    )
    environment = fields.Selection(
        [("test", "Test"), ("live", "Live")], required=True, index=True, copy=False
    )
    version = fields.Integer(required=True, readonly=True, copy=False)
    state = fields.Selection(
        _LIFECYCLE_SELECTION, required=True, default="verification_pending", index=True,
        readonly=True, copy=False,
    )
    verification_state = fields.Selection(
        _VERIFICATION_SELECTION, required=True, default="not_verified", readonly=True,
        copy=False,
    )
    activated_at = fields.Datetime(readonly=True, copy=False)
    overlap_until = fields.Datetime(readonly=True, copy=False, index=True)
    retired_at = fields.Datetime(readonly=True, copy=False)
    revoked_at = fields.Datetime(readonly=True, copy=False)
    encryption_key_version = fields.Integer(required=True, readonly=True, copy=False, groups=".")
    key_id_encrypted = fields.Char(required=True, readonly=True, copy=False, groups=".",
                                   prefetch=False, exportable=False)
    key_secret_encrypted = fields.Char(required=True, readonly=True, copy=False, groups=".",
                                       prefetch=False, exportable=False)
    webhook_secret_encrypted = fields.Char(required=True, readonly=True, copy=False, groups=".",
                                           prefetch=False, exportable=False)

    _credential_version_uniq = models.Constraint(
        "UNIQUE(business_id, provider_id, environment, version)",
        "Credential versions must be unique inside a business/provider environment.",
    )
    _credential_positive_version = models.Constraint(
        "CHECK(version > 0 AND encryption_key_version > 0)",
        "Credential and encryption key versions must be positive.",
    )
    _credential_verified_state = models.Constraint(
        "CHECK(state NOT IN ('verified_candidate', 'active', 'overlap') "
        "OR verification_state = 'verified')",
        "Verified credential states require successful verification.",
    )
    _credential_activation_facts = models.Constraint(
        "CHECK(state NOT IN ('active', 'overlap') OR activated_at IS NOT NULL)",
        "Active and overlap credentials require an activation timestamp.",
    )
    _credential_overlap_fact = models.Constraint(
        "CHECK(state <> 'overlap' OR overlap_until IS NOT NULL)",
        "Overlap credentials require an expiry timestamp.",
    )
    _credential_retirement_fact = models.Constraint(
        "CHECK(state <> 'retired' OR retired_at IS NOT NULL)",
        "Retired credentials require a retirement timestamp.",
    )
    _credential_revocation_fact = models.Constraint(
        "CHECK(state <> 'revoked' OR revoked_at IS NOT NULL)",
        "Revoked credentials require a revocation timestamp.",
    )
    _one_active_credential = models.UniqueIndex(
        "(business_id, provider_id, environment) WHERE state = 'active'",
        "Only one active credential is allowed per provider environment.",
    )

    @api.constrains("business_id", "provider_id", "environment", "company_id")
    def _check_scope(self):
        for credential in self:
            provider = credential.provider_id.sudo()
            business = credential.business_id.sudo()
            expected_live = credential.environment == "live"
            if (
                provider.code != _PROVIDER_CODE
                or provider.appointment_business_id != business
                or provider.company_id != business.company_id
                or provider.is_live != expected_live
                or credential.company_id != business.company_id
            ):
                raise ValidationError(_("Credential scope is invalid."))

    @api.constrains(*_SECRET_FIELDS, "encryption_key_version")
    def _check_encrypted_material(self):
        for credential in self:
            if credential.encryption_key_version < 1 or any(
                not credential[field_name] for field_name in _SECRET_FIELDS
            ):
                raise ValidationError(_("Encrypted credential material is incomplete."))

    @api.model_create_multi
    def create(self, vals_list):
        if vals_list:
            raise AccessError(_("Credential records require the private credential service."))
        return super().create(vals_list)

    def write(self, vals):
        if vals:
            raise AccessError(_("Credential lifecycle changes require a private service."))
        return super().write(vals)

    def unlink(self):
        if self:
            raise UserError(_("Credential history cannot be deleted."))
        return super().unlink()

    def copy_data(self, default=None):
        raise UserError(_("Credential records cannot be copied."))

    def _authorized_scope(self, business, provider):
        caller_business = business.with_env(self.env(su=False))
        caller_provider = provider.with_env(self.env(su=False))
        caller_business.ensure_one()
        caller_provider.ensure_one()
        is_system_admin = self.env.user.has_group(_SYSTEM_GROUP)
        is_assigned_manager = (
            self.env.user.has_group(_MANAGER_GROUP)
            and self.env.user in caller_business.manager_user_ids
        )
        if not (is_system_admin or is_assigned_manager):
            raise AccessError(_("You are not authorized to configure payment credentials."))
        caller_business.check_access("write")
        if caller_business.company_id not in self.env.companies:
            raise AccessError(_("Select the business company before configuring credentials."))
        trusted_provider = caller_provider.sudo()
        if (
            trusted_provider.code != _PROVIDER_CODE
            or trusted_provider.appointment_business_id != caller_business
            or trusted_provider.company_id != caller_business.company_id
        ):
            raise ValidationError(_("Credential scope is invalid."))
        return caller_business, trusted_provider

    @api.model
    def _create_pending(
        self, business, provider, environment, key_id, key_secret, webhook_secret
    ):
        """Create encrypted pending material through an internal authorized caller."""
        if not isinstance(environment, str) or environment not in {"test", "live"}:
            raise ValidationError(_("Credential environment is invalid."))
        business, provider = self._authorized_scope(business, provider)
        expected_live = environment == "live"
        if bool(provider.is_live) != expected_live:
            raise ValidationError(_("Credential environment does not match its provider."))
        self._touch_configuration_scope(business, provider)
        Credential = self.sudo().with_context({})
        current = Credential.search(
            [("business_id", "=", business.id), ("provider_id", "=", provider.id),
             ("environment", "=", environment)], order="version desc, id desc", limit=1,
        )
        version = current.version + 1 if current else 1
        cipher = FernetCredentialCipher.from_environment(write_key_version=1)
        values = {
            "business_id": business.id,
            "provider_id": provider.id,
            "environment": environment,
            "version": version,
            "state": CredentialState.VERIFICATION_PENDING.value,
            "verification_state": VerificationStatus.NOT_VERIFIED.value,
            "encryption_key_version": cipher.write_key_version,
        }
        for purpose, value in zip(("key_id", "key_secret", "webhook_secret"),
                                  (key_id, key_secret, webhook_secret)):
            scope = CredentialScope(business.id, provider.id, environment, version, purpose)
            encrypted = cipher.encrypt(value, scope=scope)
            values[f"{purpose}_encrypted"] = encrypted.ciphertext
        with self.env.cr.savepoint():
            record = super(AppointmentRazorpayCredential, Credential).create(values)
            record._append_audit("credential_created", None, record.state, "pending")
        return record.with_env(self.env(su=False))

    @api.model
    def _touch_configuration_scope(self, business, provider):
        business._touch_payment_configuration()
        provider._touch_payment_configuration()

    def _as_lifecycle_value(self):
        self.ensure_one()
        overlap_until = fields.Datetime.to_datetime(self.overlap_until) if self.overlap_until else None
        activated_at = fields.Datetime.to_datetime(self.activated_at) if self.activated_at else None
        if overlap_until is not None and overlap_until.tzinfo is None:
            overlap_until = overlap_until.replace(tzinfo=timezone.utc)
        if activated_at is not None and activated_at.tzinfo is None:
            activated_at = activated_at.replace(tzinfo=timezone.utc)
        return LifecycleCredential(
            credential_id=self.id,
            business_id=self.business_id.id,
            provider_id=self.provider_id.id,
            environment=self.environment,
            version=self.version,
            state=CredentialState(self.state),
            verification_status=VerificationStatus(self.verification_state),
            overlap_until=overlap_until,
            activated_at=activated_at,
        )

    def _check_ciphertexts_decryptable(self):
        self.ensure_one()
        credential = self.sudo()
        cipher = FernetCredentialCipher.from_environment(
            write_key_version=credential.encryption_key_version
        )
        from ..services.encryption import EncryptedCredential

        for purpose, field_name in zip(
            ("key_id", "key_secret", "webhook_secret"), _SECRET_FIELDS
        ):
            scope = CredentialScope(
                credential.business_id.id,
                credential.provider_id.id,
                credential.environment,
                credential.version,
                purpose,
            )
            cipher.decrypt(
                EncryptedCredential(credential.encryption_key_version, credential[field_name]),
                expected_scope=scope,
            )

    def _decrypt_secrets(self):
        """Decrypt this credential's secrets inside the trusted boundary.

        Returns (key_id, key_secret, webhook_secret). Callers must never log
        or persist the plaintext. The cipher is constructed with the exact
        stored encryption key version; scope is authenticated per field.
        """
        self.ensure_one()
        credential = self.sudo()
        cipher = FernetCredentialCipher.from_environment(
            write_key_version=credential.encryption_key_version
        )
        values = []
        for purpose, field_name in zip(
            ("key_id", "key_secret", "webhook_secret"), _SECRET_FIELDS
        ):
            scope = CredentialScope(
                credential.business_id.id,
                credential.provider_id.id,
                credential.environment,
                credential.version,
                purpose,
            )
            values.append(cipher.decrypt(
                EncryptedCredential(
                    credential.encryption_key_version, credential[field_name]),
                expected_scope=scope,
            ))
        return tuple(values)

    def _record_verification_evidence(self, evidence):
        """Persist immutable verification evidence (service-internal only)."""
        Verification = self.env["appointment.razorpay.credential.verification"]
        record = super(AppointmentRazorpayVerification, Verification.sudo()).create({
            "business_id": evidence.business_id,
            "provider_id": evidence.provider_id,
            "credential_id": self.id,
            "environment": evidence.environment,
            "credential_version": evidence.credential_version,
            "evidence_reference": evidence.evidence_reference,
            "outcome": "verified" if evidence.succeeded else "failed",
            "verified_at": _datetime_to_odoo(evidence.verified_at),
            "actor_id": self.env.user.id,
        })
        return record

    def verify_with_adapter(self, adapter=None):
        """Verify this pending credential through a provider adapter.

        Fail-closed semantics: rejected credentials record failed evidence;
        timeouts/unavailability record nothing and raise a sanitized error
        (the evidence model has no 'unknown' outcome, so ambiguous results
        must not create evidence). The default adapter has no transport
        configured and therefore always fails closed until E7-B transport
        is separately authorized; tests inject MockRazorpayAdapter.
        """
        self.ensure_one()
        business, provider = self._authorized_scope(self.business_id, self.provider_id)
        self._touch_configuration_scope(business, provider)
        credential = self.sudo().browse(self.id).exists()
        credential.invalidate_recordset()
        adapter = adapter or get_default_adapter()
        key_id, key_secret, _webhook = credential._decrypt_secrets()
        try:
            adapter.verify_credentials(key_id, key_secret)
            succeeded = True
        except ProviderRejected:
            succeeded = False
        except (ProviderTimeout, ProviderUnavailable):
            raise UserError(_(
                "Provider credential verification is unavailable; "
                "the credential was not verified.")) from None
        evidence = CredentialVerificationEvidence(
            business_id=business.id,
            provider_id=provider.id,
            environment=credential.environment,
            credential_version=credential.version,
            succeeded=succeeded,
            evidence_reference=new_evidence_reference(),
            verified_at=datetime.now(timezone.utc),
        )
        latest = self.env["appointment.razorpay.credential.verification"].sudo().search([
            ("credential_id", "=", credential.id),
            ("credential_version", "=", credential.version),
        ], order="verified_at desc, id desc", limit=1)
        try:
            transition = apply_verification_evidence(
                evidence=evidence,
                business_id=business.id,
                provider_id=provider.id,
                environment=credential.environment,
                credential_version=credential.version,
                current_state=credential.state,
                current_verification_state=credential.verification_state,
                existing_outcome=latest.outcome if latest else None,
            )
        except CredentialVerificationError:
            raise ValidationError(_(
                "Credential verification evidence is stale or inconsistent.")) from None
        if not transition.changed:
            credential._append_audit(
                "verification_repeated", credential.state,
                credential.state, "verified" if succeeded else "failed")
            return credential.with_env(self.env(su=False))
        with self.env.cr.savepoint():
            record = credential._record_verification_evidence(evidence)
            super(AppointmentRazorpayCredential, credential).write({
                "state": transition.state,
                "verification_state": transition.verification_state,
            })
            credential._append_audit(
                "verification_succeeded" if succeeded else "verification_failed",
                "verification_pending", transition.state,
                "verified" if succeeded else "failed", verification=record)
        return credential.with_env(self.env(su=False))

    def _verify_with_provider(self):
        """Verify via the configured adapter (fail-closed without transport)."""
        return self.verify_with_adapter()

    def _activate_verified_candidate(self, *, expected_active_id, now):
        """Apply the pure lifecycle decision; transaction retries remain caller-owned."""
        self.ensure_one()
        business, provider = self._authorized_scope(self.business_id, self.provider_id)
        self._touch_configuration_scope(business, provider)
        Credential = self.sudo().with_context({})
        candidate = Credential.browse(self.id).exists()
        candidate.invalidate_recordset()
        active_rows = Credential.search(
            [("business_id", "=", business.id), ("provider_id", "=", provider.id),
             ("environment", "=", candidate.environment), ("state", "=", "active")],
            order="id", limit=2,
        )
        if len(active_rows) > 1:
            raise ValidationError(_("Active credential state is ambiguous."))
        active = active_rows[:1]
        candidate._check_ciphertexts_decryptable()
        if active and active.id != candidate.id:
            active._check_ciphertexts_decryptable()
        old_candidate_state = candidate.state
        try:
            result = activate_candidate(
                candidate._as_lifecycle_value(),
                active._as_lifecycle_value() if active else None,
                expected_active_id=expected_active_id,
                now=now,
            )
        except CredentialLifecycleError:
            raise ValidationError(_("Credential activation is stale or inconsistent.")) from None
        if not result.changed:
            candidate._append_audit("activation_repeated", result.active.state.value,
                                    result.active.state.value, "idempotent")
            return candidate.with_env(self.env(su=False))
        with self.env.cr.savepoint():
            if active:
                previous_until = result.previous.overlap_until
                super(AppointmentRazorpayCredential, active).write({
                    "state": CredentialState.OVERLAP.value,
                    "overlap_until": _datetime_to_odoo(previous_until),
                })
                active._append_audit("activated_replaced", "active", "overlap", "rotated")
            super(AppointmentRazorpayCredential, candidate).write({
                "state": CredentialState.ACTIVE.value,
                "activated_at": _datetime_to_odoo(now),
                "overlap_until": False,
            })
            candidate._append_audit("activated", old_candidate_state, "active", "verified")
        return candidate.with_env(self.env(su=False))

    def _retire_expired_overlap(self, *, now):
        self.ensure_one()
        if self.state == CredentialState.RETIRED.value and self.retired_at:
            return self.with_env(self.env(su=False))
        business, provider = self._authorized_scope(self.business_id, self.provider_id)
        if self.state != CredentialState.OVERLAP:
            raise ValidationError(_("Credential is not in overlap."))
        try:
            retired = expire_overlap(self._as_lifecycle_value(), now=now)
        except CredentialLifecycleError:
            raise ValidationError(_("Credential overlap state is invalid.")) from None
        if retired.state is CredentialState.OVERLAP:
            return self.with_env(self.env(su=False))
        self._touch_configuration_scope(business, provider)
        record = self.sudo().browse(self.id)
        record.invalidate_recordset()
        if record.state == CredentialState.RETIRED.value and record.retired_at:
            return record.with_env(self.env(su=False))
        try:
            retired = expire_overlap(record._as_lifecycle_value(), now=now)
        except CredentialLifecycleError:
            raise ValidationError(_("Credential overlap state is invalid.")) from None
        if retired.state is CredentialState.OVERLAP:
            return record.with_env(self.env(su=False))
        with self.env.cr.savepoint():
            super(AppointmentRazorpayCredential, record).write({
                "state": CredentialState.RETIRED.value,
                "retired_at": _datetime_to_odoo(now),
            })
            record._append_audit("overlap_retired", "overlap", "retired", "expired")
        return record.with_env(self.env(su=False))

    @api.model
    def _cron_retire_expired_overlaps(self):
        """Retire at most 100 elapsed overlap rows; never changes active rows."""
        now = datetime.now(timezone.utc)
        records = self.sudo().search(
            [("state", "=", "overlap"), ("overlap_until", "<=", fields.Datetime.to_string(now.replace(tzinfo=None)))],
            order="overlap_until, id", limit=100,
        )
        for credential in records:
            credential.with_company(credential.company_id)._retire_expired_overlap(now=now)
        return len(records)

    def _supersede_candidate(self, *, now):
        self.ensure_one()
        business, provider = self._authorized_scope(self.business_id, self.provider_id)
        self._touch_configuration_scope(business, provider)
        record = self.sudo().browse(self.id)
        record.invalidate_recordset()
        try:
            superseded = supersede_candidate(record._as_lifecycle_value())
        except CredentialLifecycleError:
            raise ValidationError(_("Only a verified candidate can be superseded.")) from None
        with self.env.cr.savepoint():
            super(AppointmentRazorpayCredential, record).write({
                "state": superseded.state.value,
                "retired_at": _datetime_to_odoo(now),
            })
            record._append_audit(
                "candidate_superseded", "verified_candidate", "retired", "superseded"
            )
        return record.with_env(self.env(su=False))

    def _revoke(self, *, now):
        self.ensure_one()
        business, provider = self._authorized_scope(self.business_id, self.provider_id)
        if self.state in {CredentialState.RETIRED.value, CredentialState.REVOKED.value}:
            if self.state == CredentialState.REVOKED.value:
                return self.with_env(self.env(su=False))
            raise ValidationError(_("Retired credentials cannot be revoked."))
        self._touch_configuration_scope(business, provider)
        credential = self.sudo().browse(self.id)
        credential.invalidate_recordset()
        old_state = credential.state
        if old_state in {CredentialState.RETIRED.value, CredentialState.REVOKED.value}:
            if old_state == CredentialState.REVOKED.value:
                return credential.with_env(self.env(su=False))
            raise ValidationError(_("Retired credentials cannot be revoked."))
        try:
            revoked = revoke_credential(credential._as_lifecycle_value())
        except CredentialLifecycleError:
            raise ValidationError(_("Credential cannot be revoked.")) from None
        with self.env.cr.savepoint():
            super(AppointmentRazorpayCredential, credential).write({
                "state": revoked.state.value,
                "revoked_at": _datetime_to_odoo(now),
            })
            credential._append_audit("revoked", old_state, "revoked", "authorized")
        return credential.with_env(self.env(su=False))

    def _append_audit(self, operation, old_state, new_state, outcome, *, verification=None):
        self.ensure_one()
        Audit = self.env["appointment.razorpay.credential.audit"].sudo().with_context({})
        values = {
            "business_id": self.business_id.id,
            "provider_id": self.provider_id.id,
            "credential_id": self.id,
            "verification_id": verification.id if verification else False,
            "actor_id": self.env.uid,
            "operation": operation,
            "old_state": old_state or False,
            "new_state": new_state or False,
            "outcome_code": outcome,
        }
        created = super(AppointmentRazorpayAudit, Audit).create(values)
        return created.with_env(self.env(su=False))


class AppointmentRazorpayVerification(models.Model):
    _name = "appointment.razorpay.credential.verification"
    _description = "Immutable Credential Verification Evidence"
    _order = "verified_at desc, id desc"
    _check_company_auto = True

    business_id = fields.Many2one(
        "appointment.business", required=True, index=True, ondelete="restrict", check_company=True,
        copy=False,
    )
    company_id = fields.Many2one(
        "res.company", related="business_id.company_id", store=True, readonly=True, index=True,
        copy=False,
    )
    provider_id = fields.Many2one(
        "payment.provider", required=True, index=True, ondelete="restrict", check_company=True,
        copy=False,
    )
    credential_id = fields.Many2one(
        "appointment.razorpay.credential", required=True, index=True, ondelete="restrict",
        check_company=True, copy=False,
    )
    environment = fields.Selection(
        [("test", "Test"), ("live", "Live")], required=True, readonly=True, index=True,
        copy=False,
    )
    credential_version = fields.Integer(required=True, readonly=True, index=True, copy=False)
    evidence_reference = fields.Char(required=True, readonly=True, index=True, copy=False)
    outcome = fields.Selection(
        [("verified", "Verified"), ("failed", "Failed")], required=True, readonly=True,
        index=True, copy=False,
    )
    verified_at = fields.Datetime(required=True, readonly=True, index=True, copy=False)
    actor_id = fields.Many2one("res.users", required=True, readonly=True, ondelete="restrict")

    _evidence_reference_uniq = models.Constraint(
        "UNIQUE(credential_id, evidence_reference)",
        "Verification evidence references must be unique per credential.",
    )
    _evidence_positive_version = models.Constraint(
        "CHECK(credential_version > 0)", "Verification evidence requires a positive credential version."
    )

    @api.constrains("business_id", "provider_id", "credential_id", "environment", "credential_version")
    def _check_evidence_scope(self):
        for evidence in self:
            credential = evidence.credential_id.sudo()
            provider = evidence.provider_id.sudo()
            business = evidence.business_id.sudo()
            if (
                credential.business_id != business
                or credential.provider_id != provider
                or credential.environment != evidence.environment
                or credential.version != evidence.credential_version
                or provider.appointment_business_id != business
                or provider.company_id != business.company_id
                or provider.is_live != (evidence.environment == "live")
            ):
                raise ValidationError(_("Verification evidence scope is invalid."))

    @api.model_create_multi
    def create(self, vals_list):
        if vals_list:
            raise AccessError(_("Verification evidence is private and immutable."))
        return super().create(vals_list)

    def write(self, vals):
        if vals:
            raise AccessError(_("Verification evidence is immutable."))
        return super().write(vals)

    def unlink(self):
        if self:
            raise UserError(_("Verification evidence cannot be deleted."))
        return super().unlink()

    def copy_data(self, default=None):
        raise UserError(_("Verification evidence cannot be copied."))


class AppointmentRazorpayWebhookRoute(models.Model):
    _name = "appointment.razorpay.webhook.route"
    _description = "Private Appointment Razorpay Webhook Route"
    _check_company_auto = True

    business_id = fields.Many2one(
        "appointment.business", required=True, index=True, ondelete="restrict", check_company=True,
        copy=False,
    )
    provider_id = fields.Many2one(
        "payment.provider", required=True, index=True, ondelete="restrict", check_company=True,
        copy=False,
    )
    company_id = fields.Many2one(
        "res.company", related="business_id.company_id", store=True, readonly=True, index=True,
        copy=False,
    )
    environment = fields.Selection(
        [("test", "Test"), ("live", "Live")], required=True, index=True, copy=False
    )
    token_digest = fields.Char(
        required=True, index=True, readonly=True, copy=False, groups=".", prefetch=False,
        exportable=False,
    )
    enabled = fields.Boolean(default=False, required=True, readonly=True, copy=False)
    generation = fields.Integer(required=True, default=1, readonly=True, copy=False)

    _route_business_environment_uniq = models.Constraint(
        "UNIQUE(business_id, environment)",
        "Only one webhook route is allowed per business environment.",
    )
    _route_digest_uniq = models.Constraint(
        "UNIQUE(token_digest)", "Webhook route digests must be unique."
    )
    _route_generation_positive = models.Constraint(
        "CHECK(generation > 0)", "Webhook route generations must be positive."
    )

    @api.constrains("business_id", "provider_id", "environment", "company_id")
    def _check_scope(self):
        for route in self:
            provider = route.provider_id.sudo()
            business = route.business_id.sudo()
            if (
                provider.code != _PROVIDER_CODE
                or provider.appointment_business_id != business
                or provider.company_id != business.company_id
                or provider.is_live != (route.environment == "live")
                or route.company_id != business.company_id
            ):
                raise ValidationError(_("Webhook route scope is invalid."))

    @api.constrains("token_digest")
    def _check_token_digest(self):
        for route in self:
            if not re.fullmatch(r"[0-9a-f]{64}", route.token_digest or ""):
                raise ValidationError(_("Webhook route digest is invalid."))

    @api.model_create_multi
    def create(self, vals_list):
        if vals_list:
            raise AccessError(_("Webhook routes require the private routing service."))
        return super().create(vals_list)

    def write(self, vals):
        if vals:
            raise AccessError(_("Webhook route changes require a private routing service."))
        return super().write(vals)

    def unlink(self):
        if self:
            raise UserError(_("Webhook route history cannot be deleted."))
        return super().unlink()

    def copy_data(self, default=None):
        raise UserError(_("Webhook routes cannot be copied."))

    @api.model
    def _provision_route(self, business, provider, environment):
        """Provision once and return a raw token only to this private caller."""
        if not isinstance(environment, str) or environment not in {"test", "live"}:
            raise ValidationError(_("Webhook route environment is invalid."))
        Credential = self.env["appointment.razorpay.credential"]
        business, provider = Credential._authorized_scope(business, provider)
        if bool(provider.is_live) != (environment == "live"):
            raise ValidationError(_("Webhook route environment does not match its provider."))
        Credential._touch_configuration_scope(business, provider)
        Route = self.sudo().with_context({})
        rows = Route.search(
            [("business_id", "=", business.id), ("environment", "=", environment)],
            order="id", limit=2,
        )
        if len(rows) > 1:
            raise ValidationError(_("Webhook route identity is ambiguous."))
        if rows:
            route = rows[0]
            if route.provider_id != provider:
                raise ValidationError(_("Webhook route is bound to a different provider."))
            return RouteProvisioningResult(route.id, False, None)
        token = generate_route_token()
        with self.env.cr.savepoint():
            route = super(AppointmentRazorpayWebhookRoute, Route).create({
                "business_id": business.id,
                "provider_id": provider.id,
                "environment": environment,
                "token_digest": digest_route_token(token),
                "enabled": False,
                "generation": 1,
            })
            route._append_audit("route_provisioned", "absent", "disabled", "created")
        return RouteProvisioningResult(route.id, True, token)

    def _rotate_route_token(self):
        """Replace the route digest immediately; V5 defines no overlap for route tokens."""
        self.ensure_one()
        Credential = self.env["appointment.razorpay.credential"]
        business, provider = Credential._authorized_scope(self.business_id, self.provider_id)
        Credential._touch_configuration_scope(business, provider)
        route = self.sudo().browse(self.id)
        route.invalidate_recordset()
        if route.provider_id != provider or route.business_id != business:
            raise ValidationError(_("Webhook route scope is invalid."))
        if not route.enabled:
            raise ValidationError(_("A disabled webhook route cannot be rotated or reactivated."))
        token = generate_route_token()
        old_generation = route.generation
        with self.env.cr.savepoint():
            super(AppointmentRazorpayWebhookRoute, route).write({
                "token_digest": digest_route_token(token),
                "generation": old_generation + 1,
            })
            route._append_audit(
                "route_rotated", f"generation:{old_generation}",
                f"generation:{old_generation + 1}", "rotated",
            )
        return RouteProvisioningResult(route.id, False, token)

    def _set_enabled(self, enabled):
        self.ensure_one()
        if not isinstance(enabled, bool):
            raise ValidationError(_("Webhook route state is invalid."))
        credential_model = self.env["appointment.razorpay.credential"]
        business, provider = credential_model._authorized_scope(self.business_id, self.provider_id)
        credential_model._touch_configuration_scope(business, provider)
        route = self.sudo().browse(self.id)
        route.invalidate_recordset()
        previous_enabled = route.enabled
        if previous_enabled == enabled:
            return route.with_env(self.env(su=False))
        with self.env.cr.savepoint():
            super(AppointmentRazorpayWebhookRoute, route).write({"enabled": enabled})
            route._append_audit(
                "route_enabled" if enabled else "route_disabled",
                "disabled" if not previous_enabled else "enabled",
                "enabled" if enabled else "disabled",
                "authorized",
            )
        return route.with_env(self.env(su=False))

    def _append_audit(self, operation, old_state, new_state, outcome):
        self.ensure_one()
        Audit = self.env["appointment.razorpay.credential.audit"].sudo().with_context({})
        created = super(AppointmentRazorpayAudit, Audit).create({
            "business_id": self.business_id.id,
            "provider_id": self.provider_id.id,
            "route_id": self.id,
            "actor_id": self.env.uid,
            "operation": operation,
            "old_state": old_state,
            "new_state": new_state,
            "outcome_code": outcome,
        })
        return created.with_env(self.env(su=False))


class AppointmentRazorpayAudit(models.Model):
    _name = "appointment.razorpay.credential.audit"
    _description = "Append-only Appointment Payment Security Audit"
    _order = "create_date desc, id desc"
    _check_company_auto = True

    business_id = fields.Many2one(
        "appointment.business", required=True, index=True, ondelete="restrict", check_company=True,
        copy=False,
    )
    company_id = fields.Many2one(
        "res.company", related="business_id.company_id", store=True, readonly=True, index=True,
        copy=False,
    )
    provider_id = fields.Many2one(
        "payment.provider", required=True, index=True, ondelete="restrict", check_company=True,
        copy=False,
    )
    credential_id = fields.Many2one(
        "appointment.razorpay.credential", index=True, ondelete="restrict", copy=False
    )
    verification_id = fields.Many2one(
        "appointment.razorpay.credential.verification", index=True, ondelete="restrict",
        check_company=True, copy=False,
    )
    route_id = fields.Many2one(
        "appointment.razorpay.webhook.route", index=True, ondelete="restrict", copy=False
    )
    actor_id = fields.Many2one("res.users", required=True, readonly=True, ondelete="restrict")
    operation = fields.Selection(
        [(value, value.replace("_", " ").title()) for value in (
            "credential_created", "activation_repeated", "activated_replaced", "activated",
            "overlap_retired", "candidate_superseded", "revoked", "route_enabled", "route_disabled",
            "verification_succeeded", "verification_failed", "verification_repeated",
            "route_provisioned", "route_rotated",
        )], required=True, readonly=True, index=True,
    )
    old_state = fields.Char(readonly=True)
    new_state = fields.Char(readonly=True)
    outcome_code = fields.Selection(
        [(value, value.replace("_", " ").title()) for value in (
            "pending", "idempotent", "rotated", "verified", "expired", "authorized",
            "superseded", "created", "failed",
        )], required=True, readonly=True,
    )

    _audit_single_subject = models.Constraint(
        "CHECK((credential_id IS NOT NULL AND route_id IS NULL) OR "
        "(credential_id IS NULL AND route_id IS NOT NULL))",
        "An audit event must identify exactly one credential or route.",
    )

    @api.constrains(
        "credential_id", "verification_id", "route_id", "business_id", "provider_id"
    )
    def _check_subject_scope(self):
        for audit in self:
            subject = audit.credential_id or audit.route_id
            verification_matches = (
                not audit.verification_id
                or audit.verification_id.credential_id == audit.credential_id
            )
            if (
                not subject
                or audit.business_id != subject.business_id
                or audit.provider_id != subject.provider_id
                or not verification_matches
            ):
                raise ValidationError(_("Payment audit scope is invalid."))

    @api.model_create_multi
    def create(self, vals_list):
        if vals_list:
            raise AccessError(_("Payment audit records are service-managed."))
        return super().create(vals_list)

    def write(self, vals):
        if vals:
            raise AccessError(_("Payment audit records are append-only."))
        return super().write(vals)

    def unlink(self):
        if self:
            raise UserError(_("Payment audit history cannot be deleted."))
        return super().unlink()

    def copy_data(self, default=None):
        raise UserError(_("Payment audit records cannot be copied."))
