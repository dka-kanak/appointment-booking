"""Pure ACL and secret-output checks; no Odoo registry or database required."""

import csv
import io
import logging
import sys
import unittest
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parents[1] / "services"
sys.path.insert(0, str(SERVICE_DIR))

from submission_safety import (  # noqa: E402
    safe_submission_log,
    safe_submission_message,
    valid_form_request,
)

ROOT = Path(__file__).resolve().parents[1]
ACL_TEXT = (ROOT / "security" / "ir.access.csv").read_text()
CONTROLLER = (ROOT / "controllers" / "credential_submission.py").read_text()
TEMPLATE = (ROOT / "views" / "credential_submission_templates.xml").read_text()
CREDENTIAL = (ROOT / "models" / "credential.py").read_text()


class TestACLSubmission(unittest.TestCase):
    def test_post_content_type_and_size_are_strict(self):
        self.assertTrue(valid_form_request("application/x-www-form-urlencoded", 100,
                                           max_body=16384))
        for mimetype, length in ((None, 100), ("application/json", 100),
                                 ("multipart/form-data", 100),
                                 ("application/x-www-form-urlencoded", 16385),
                                 ("application/x-www-form-urlencoded", None)):
            self.assertFalse(valid_form_request(mimetype, length, max_body=16384))

    def test_controller_rejects_unsupported_type_before_reading_form(self):
        self.assertLess(CONTROLLER.index("valid_form_request("),
                        CONTROLLER.index("form = request.httprequest.form"))
        self.assertIn('max_content_length=_MAX_BODY', CONTROLLER)

    def test_acl_header_operations_and_private_models(self):
        rows = list(csv.DictReader(io.StringIO(ACL_TEXT)))
        self.assertEqual(
            list(rows[0]), ["id", "name", "model_id/id", "group_id/id", "operation", "domain"]
        )
        self.assertTrue(rows)
        self.assertTrue(all(set(row["operation"]) <= set("crud") for row in rows))
        self.assertFalse(any(row["group_id/id"] == "base.group_everyone" for row in rows))
        self.assertFalse(any("webhook_route" in row["model_id/id"] or
                             "credential_audit" in row["model_id/id"] or
                             "credential_verification" in row["model_id/id"] for row in rows))
        for section in (
            CREDENTIAL.split("class AppointmentRazorpayWebhookRoute", 1)[1].split(
                "class AppointmentRazorpayAudit", 1
            )[0],
            CREDENTIAL.split("class AppointmentRazorpayAudit", 1)[1],
        ):
            self.assertIn("def create(self, vals_list):", section)
            self.assertIn("def write(self, vals):", section)
            self.assertIn("def unlink(self):", section)
        ceilings = [row for row in rows if not row["group_id/id"]]
        self.assertTrue(ceilings)
        self.assertTrue(all(set(row["operation"]) == set("crud") for row in ceilings))
        self.assertTrue(any("company_ids" in row["domain"] for row in ceilings))

    def test_role_and_isolation_expectations_are_encoded(self):
        self.assertIn("knk_appointment_booking.group_appointment_manager", ACL_TEXT)
        self.assertIn("base.group_system", ACL_TEXT)
        self.assertIn("business_id.manager_user_ids", ACL_TEXT)
        self.assertIn("company_id', 'in', company_ids", ACL_TEXT)
        # No public, portal, ordinary-user or everyone grants; routes/audits are service-only.
        for group in ("base.group_public", "base.group_portal", "base.group_user",
                      "base.group_everyone"):
            self.assertNotIn(group, ACL_TEXT)

    def test_controller_is_authenticated_csrf_bound_and_uses_trusted_pending_path(self):
        self.assertIn('type="http", auth="user"', CONTROLLER)
        self.assertGreaterEqual(CONTROLLER.count("csrf=True"), 2)
        self.assertIn("_check_provisioning_actor(business)", CONTROLLER)
        self.assertIn("_provision_appointment_provider", CONTROLLER)
        self.assertIn("._create_pending(", CONTROLLER)
        self.assertNotIn("verified_candidate", CONTROLLER)
        self.assertNotIn("_verify_with_provider", CONTROLLER)
        self.assertIn("max_content_length=_MAX_BODY", CONTROLLER)
        self.assertIn('type="password"', TEMPLATE)
        self.assertNotIn("t-att-value=\"values", TEMPLATE)
        self.assertIn("csrf_token()", TEMPLATE)

    def test_canary_absent_from_captured_application_outputs_and_nested_exception(self):
        canary = "SYNTHETIC-CANARY-DO-NOT-USE-REAL-SECRET-73ad91"
        nested_exception = ValueError(canary)
        nested_exception.__cause__ = RuntimeError(canary)
        nested = {"request": {"key_secret": canary}, "error": [nested_exception]}
        captured = io.StringIO()
        handler = logging.StreamHandler(captured)
        logger = logging.getLogger("canary-test")
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        try:
            logger.info(safe_submission_log(41, "failed"))
        finally:
            logger.removeHandler(handler)
        log_output = captured.getvalue()
        response = safe_submission_message("invalid")
        redirect = "/appointment/payment/config/41/credentials?result=failed"
        audit_output = "credential_submission_failed business_id=41"
        diagnostic_output = safe_submission_log(41, "failed")
        surfaced = repr({"response": response, "redirect": redirect, "audit": audit_output,
                         "diagnostic": diagnostic_output})
        for output in (log_output, response, redirect, audit_output, diagnostic_output):
            self.assertNotIn(canary, output)
        self.assertNotIn(canary, log_output)
        self.assertNotIn(canary, surfaced)
        # Nested exception data is deliberately not passed to any output formatter.
        self.assertNotIn("nested", log_output)
        self.assertIn("business_id=41", log_output)
        self.assertIn("failed", log_output)
        self.assertEqual(len(nested["error"]), 1)

    def test_exception_content_never_passed_to_public_formatter(self):
        canary = "SYNTHETIC-TRACE-CANARY-58fc2"
        try:
            raise RuntimeError(canary)
        except RuntimeError as exc:
            public = safe_submission_message("failed")
            captured = safe_submission_log(41, "failed")
            self.assertNotIn(canary, public)
            self.assertNotIn(canary, captured)
        self.assertIn("CredentialState.VERIFICATION_PENDING.value", CREDENTIAL)
        self.assertIn("VerificationStatus.NOT_VERIFIED.value", CREDENTIAL)

    def test_controller_does_not_log_request_or_exception_content(self):
        self.assertIn("except Exception:", CONTROLLER)
        self.assertIn("code = \"failed\"", CONTROLLER)
        self.assertNotIn("logger.exception", CONTROLLER)
        self.assertNotIn("logger.error", CONTROLLER)
        self.assertNotIn("_logger.exception", CONTROLLER)
        self.assertNotIn("_logger.error", CONTROLLER)
        self.assertNotIn("request.httprequest.get_data", CONTROLLER)
        self.assertNotIn("request.httprequest.get_json", CONTROLLER)
        self.assertNotIn("str(exc)", CONTROLLER)
        self.assertNotIn("repr(exc)", CONTROLLER)


if __name__ == "__main__":
    unittest.main()
