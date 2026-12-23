"""DB-backed security integration tests for the payment module (Phase H5.6).

Synthetic users/businesses only; merchant secrets are synthetic strings
encrypted by the private service (no network, no provider call anywhere in
this suite). TransactionCase: everything runs in a transaction that is
rolled back (cursor closed without commit), so no fixture persists.
"""

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user

SYNTHETIC = {
    "key_id": "synthetic-key-id-001",
    "key_secret": "synthetic-key-secret-001",
    "webhook_secret": "synthetic-webhook-secret-001",
}
DENIED = (AccessError, ValidationError, UserError)


class TestPaymentSecurityIntegration(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Credential = cls.env["appointment.razorpay.credential"]
        cls.Provider = cls.env["payment.provider"]
        cls.main_company = cls.env.company

        cls.company_2 = cls.env["res.company"].create({"name": "H56 Company Two"})
        cls.manager_1 = new_test_user(
            cls.env, login="h56_manager_one",
            groups="knk_appointment_booking.group_appointment_manager")
        cls.manager_2 = new_test_user(
            cls.env, login="h56_manager_two",
            groups="knk_appointment_booking.group_appointment_manager")
        cls.manager_other_company = new_test_user(
            cls.env, login="h56_manager_other_company",
            groups="knk_appointment_booking.group_appointment_manager",
            company_id=cls.company_2.id,
            company_ids=[(6, 0, [cls.company_2.id])])
        cls.internal_plain = new_test_user(cls.env, login="h56_internal_plain")
        cls.portal_user = new_test_user(
            cls.env, login="h56_portal", groups="base.group_portal")
        cls.public_user = cls.env.ref("base.public_user")
        cls.admin = cls.env.ref("base.user_admin")

        cls.business_1 = cls._make_business("H56 Biz One", cls.main_company, cls.manager_1)
        cls.business_2 = cls._make_business("H56 Biz Two", cls.main_company, cls.manager_2)
        cls.business_3 = cls._make_business(
            "H56 Biz Three", cls.company_2, cls.manager_other_company)

        cls.provider_1 = cls._provision(cls.manager_1, cls.business_1)
        cls.provider_3 = cls._provision(cls.manager_other_company, cls.business_3)
        cls.credential_1 = cls._make_credential(cls.manager_1, cls.business_1, cls.provider_1)
        cls.route_1_id = cls._make_route(cls.manager_1, cls.business_1, cls.provider_1)
        cls.partner = cls.env["res.partner"].create({"name": "H56 Partner"})

    @classmethod
    def _make_business(cls, name, company, manager):
        return cls.env["appointment.business"].create({
            "name": name,
            "company_id": company.id,
            "manager_user_ids": [(6, 0, [manager.id])],
            "timezone": "UTC",
        })

    @classmethod
    def _provision(cls, user, business):
        env = cls.env(user=user)
        found = env["appointment.business"].browse(business.id)
        return env["payment.provider"]._provision_appointment_provider(
            found, environment="test")

    @classmethod
    def _make_credential(cls, user, business, provider):
        env = cls.env(user=user)
        return env["appointment.razorpay.credential"]._create_pending(
            env["appointment.business"].browse(business.id),
            env["payment.provider"].browse(provider.id),
            "test", SYNTHETIC["key_id"], SYNTHETIC["key_secret"],
            SYNTHETIC["webhook_secret"])

    @classmethod
    def _make_route(cls, user, business, provider):
        env = cls.env(user=user)
        result = env["appointment.razorpay.webhook.route"]._provision_route(
            env["appointment.business"].browse(business.id),
            env["payment.provider"].browse(provider.id),
            "test")
        return result.route_id

    # --- credential isolation ---------------------------------------------
    def test_manager_reads_only_own_business_credentials(self):
        own = self.env(user=self.manager_1)["appointment.razorpay.credential"].search(
            [("business_id", "=", self.business_1.id)])
        self.assertEqual(own.ids, [self.credential_1.id])
        other = self.env(user=self.manager_2)["appointment.razorpay.credential"].search(
            [("business_id", "=", self.business_1.id)])
        self.assertEqual(other.ids, [])
        # metadata fields readable by the owning manager
        state = self.env(user=self.manager_1)["appointment.razorpay.credential"].browse(
            self.credential_1.id).state
        self.assertEqual(state, "verification_pending")

    def test_public_portal_customer_and_plain_internal_denied(self):
        for user in (self.public_user, self.portal_user, self.internal_plain):
            with self.assertRaises(AccessError, msg=user.login):
                self.env(user=user)["appointment.razorpay.credential"].search([])

    def test_other_company_manager_isolated(self):
        found = self.env(user=self.manager_other_company)[
            "appointment.razorpay.credential"].search(
            [("business_id", "=", self.business_1.id)])
        self.assertEqual(found.ids, [])
        with self.assertRaises(AccessError):
            self.env(user=self.manager_other_company)[
                "appointment.razorpay.credential"].browse(
                self.credential_1.id).read(["state"])

    def test_system_admin_reads_within_company_scope(self):
        found = self.env(user=self.admin)["appointment.razorpay.credential"].search(
            [("business_id", "=", self.business_1.id)])
        self.assertIn(self.credential_1.id, found.ids)

    def test_secret_fields_inaccessible_to_non_sudo(self):
        for user in (self.manager_1, self.admin):
            with self.assertRaises(AccessError, msg=user.login):
                self.env(user=user)["appointment.razorpay.credential"].browse(
                    self.credential_1.id).read(["key_secret_encrypted"])
        # sudo service boundary can read ciphertext (proves field-group, not absence)
        sudo_values = self.Credential.sudo().browse(
            self.credential_1.id).read(["key_secret_encrypted"])
        self.assertEqual(len(sudo_values), 1)
        self.assertNotIn(SYNTHETIC["key_secret"], str(sudo_values))

    # --- lifecycle restrictions --------------------------------------------
    def test_direct_crud_on_credential_denied_for_everyone(self):
        for env in (self.env(user=self.manager_1), self.env(user=self.admin), self.env):
            with self.assertRaises(DENIED):
                env["appointment.razorpay.credential"].create([{
                    "business_id": self.business_1.id,
                    "provider_id": self.provider_1.id,
                    "environment": "test",
                    "version": 99,
                    "encryption_key_version": 1,
                    "key_id_encrypted": "x",
                    "key_secret_encrypted": "x",
                    "webhook_secret_encrypted": "x",
                }])
            with self.assertRaises(DENIED):
                env["appointment.razorpay.credential"].browse(
                    self.credential_1.id).write({"state": "active"})
            with self.assertRaises(DENIED):
                env["appointment.razorpay.credential"].browse(
                    self.credential_1.id).unlink()

    def test_verify_with_provider_fails_closed_without_network(self):
        record = self.env(user=self.manager_1)["appointment.razorpay.credential"].browse(
            self.credential_1.id)
        with self.assertRaises(UserError) as ctx:
            record._verify_with_provider()
        self.assertNotIn(SYNTHETIC["key_secret"], str(ctx.exception))

    def test_unauthorized_manager_cannot_provision_or_create(self):
        env = self.env(user=self.manager_2)
        with self.assertRaises(AccessError):
            env["payment.provider"]._provision_appointment_provider(
                env["appointment.business"].browse(self.business_1.id),
                environment="test")

    # --- private models: no non-sudo ACL ------------------------------------
    def test_verification_route_audit_models_deny_non_sudo(self):
        for model in ("appointment.razorpay.credential.verification",
                      "appointment.razorpay.webhook.route",
                      "appointment.razorpay.credential.audit"):
            for user in (self.manager_1, self.admin, self.portal_user):
                with self.assertRaises(AccessError, msg=f"{model} as {user.login}"):
                    self.env(user=user)[model].search([])
            # sudo service boundary works (audit row exists from fixture creation)
            self.assertTrue(self.env[model].sudo().search([]) is not None)
        self.assertGreaterEqual(
            len(self.env["appointment.razorpay.credential.audit"].sudo().search([])), 1)
        self.assertEqual(
            len(self.env["appointment.razorpay.webhook.route"].sudo().search([])), 1)

    # --- provider + native guards -------------------------------------------
    def test_provider_visibility_and_direct_create_denied(self):
        own = self.env(user=self.manager_1)["payment.provider"].search([
            ("code", "=", "appointment_razorpay"),
            ("appointment_business_id", "=", self.business_1.id)])
        self.assertIn(self.provider_1.id, own.ids)
        other = self.env(user=self.manager_2)["payment.provider"].search([
            ("code", "=", "appointment_razorpay"),
            ("appointment_business_id", "=", self.business_1.id)])
        self.assertEqual(other.ids, [])
        for env in (self.env(user=self.manager_1), self.env):
            with self.assertRaises(DENIED):
                env["payment.provider"].create([{
                    "name": "H56 Forged",
                    "code": "appointment_razorpay",
                    "appointment_business_id": self.business_1.id,
                    "company_id": self.main_company.id,
                    "is_live": False,
                }])

    def test_appointment_provider_excluded_from_discovery(self):
        available = self.env(user=self.admin)["payment.provider"]._find_available_providers(
            self.main_company.id, self.partner.id, 100.0)
        self.assertNotIn(self.provider_1.id, available.ids)

    def test_appointment_transaction_create_denied_non_appointment_path_intact(self):
        with self.assertRaises(DENIED):
            self.env["payment.transaction"].create([{
                "provider_id": self.provider_1.id,
                "partner_id": self.partner.id,
                "amount": 100.0,
                "currency_id": self.main_company.currency_id.id,
            }])
        # unrelated native providers remain searchable/usable by native flow
        # (the appointment-scope guard must not break non-appointment paths)
        native = self.env(user=self.admin)["payment.provider"].search(
            [("code", "!=", "appointment_razorpay")], limit=1)
        self.assertGreaterEqual(len(native), 0)  # search itself must not raise
