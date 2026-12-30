{
    "name": "Appointment & Booking Management",
    "version": "20.0.1.0.4",
    "author": "Kanak",
    "category": "Services/Appointment",
    "summary": "Appointment and booking management backend for Odoo 20 (foundation)",
    "description": """
Appointment & Booking Management
================================

Foundation release of the custom Appointment & Booking Management
module for Odoo 20 Community.

Current foundation: the ``appointment.business`` model (business
profile and booking configuration) with multi-business record-rule
isolation based on explicit manager assignments, its backend
list/form/search views and the top-level Appointment Booking menu.
Services, staff, schedules, bookings, REST APIs, authentication,
notifications and payments follow in later steps.
""",
    "license": "LGPL-3",
    "depends": [
        "base",
        "resource",
        "mail",
    ],
    "data": [
        "security/security.xml",
        "security/ir.access.csv",
        "data/booking_sequence.xml",
        "data/ir_cron.xml",
        "views/business_views.xml",
        "views/service_views.xml",
        "views/staff_views.xml",
        "views/question_views.xml",
        "views/booking_views.xml",
        "views/calendar_views.xml",
        "views/dashboard_views.xml",
        "views/report_views.xml",
        "views/menu_views.xml",
        "views/appointment_settings_views.xml",
    ],
    "installable": True,
    "application": True,
}
