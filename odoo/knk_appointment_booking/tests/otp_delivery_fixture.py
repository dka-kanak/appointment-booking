"""Test-only mock delivery gate for disposable database names."""

from unittest.mock import patch

from ..services.auth_security import OTP_DELIVERY_PARAM


TEST_DATABASE_PREFIXES = (
    "abook20_e2",
    "knk_abook_disposable_d3513e3_run",
)


def patch_disposable_otp_delivery(service_model):
    """Allow the no-network mock only with explicit opt-in on test DBs."""
    def enabled(service):
        configured = service.env["ir.config_parameter"].sudo().get_str(
            OTP_DELIVERY_PARAM)
        dbname = service.env.cr.dbname or ""
        return (
            configured in ("1", "true", "yes", "on")
            and dbname.startswith(TEST_DATABASE_PREFIXES)
        )

    return patch.object(type(service_model), "_is_delivery_enabled", enabled)
