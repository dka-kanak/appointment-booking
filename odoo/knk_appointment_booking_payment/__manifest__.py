{
    "name": "Appointment Booking Payment Foundation",
    "version": "20.0.1.2.0",
    "summary": "Secure payment credential foundation for appointment businesses",
    "license": "LGPL-3",
    "depends": [
        "knk_appointment_booking",
        "payment",
    ],
    "external_dependencies": {"python": ["cryptography"]},
    "data": [
        "security/ir.access.csv",
        "data/payment_sequence.xml",
        "data/ir_cron.xml",
        "views/credential_submission_templates.xml",
        "views/appointment_payment_views.xml",
        "views/payment_intent_views.xml",
    ],
    "pre_init_hook": "pre_init_hook",
    "post_init_hook": "post_init_hook",
    "uninstall_hook": "uninstall_hook",
    "installable": True,
    "application": False,
}
