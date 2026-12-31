{
    "name": "Appointment & Booking Management",
    "version": "20.0.1.0.5",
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
        "views/wizard_views.xml",
        "views/calendar_views.xml",
        "views/dashboard_views.xml",
        "views/report_views.xml",
        "views/cancellation_rate_report_views.xml",
        "views/staff_utilization_report_views.xml",
        "views/menu_views.xml",
        "views/appointment_settings_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "knk_appointment_booking/static/src/dashboard/dashboard.scss",
            "knk_appointment_booking/static/src/dashboard/dashboard.xml",
            "knk_appointment_booking/static/src/dashboard/components/dashboard_kpi_card.xml",
            "knk_appointment_booking/static/src/dashboard/components/dashboard_chart.xml",
            "knk_appointment_booking/static/src/dashboard/components/dashboard_recent_appointments.xml",
            "knk_appointment_booking/static/src/dashboard/components/dashboard_kpi_card.js",
            "knk_appointment_booking/static/src/dashboard/components/dashboard_chart.js",
            "knk_appointment_booking/static/src/dashboard/components/dashboard_recent_appointments.js",
            "knk_appointment_booking/static/src/dashboard/dashboard.js",
            "knk_appointment_booking/static/src/reports/report_list_controller.xml",
            "knk_appointment_booking/static/src/reports/report_list_controller.scss",
            "knk_appointment_booking/static/src/reports/report_list_controller.js",
        ],
    },
    "installable": True,
    "application": True,
}
