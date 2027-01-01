{
    "name": "Attendance Kiosks",
    "version": "18.0.1.2.1",
    "category": "Human Resources/Attendances",
    "summary": "Multiple sign in kiosks with their own URL, sign in rules, "
    "auto sign out, questionnaires, visitors and offline PWA support",
    # Odoo 18 fork of attendance_kiosks 19.0.1.1.0 (github.com/dan-cliff/system,
    # commit 3ea4379, LGPL-3), without the Learning capabilities
    "author": "Cliff's Country Crafts, feaerfiundin",
    "depends": ["hr_attendance"],
    "data": [
        "security/attendance_kiosk_security.xml",
        "security/ir.model.access.csv",
        "data/ir_cron_data.xml",
        "data/attendance_kiosk_questionnaire_data.xml",
        "views/attendance_kiosk_rule_views.xml",
        "views/attendance_kiosk_questionnaire_views.xml",
        "views/attendance_kiosk_response_views.xml",
        "views/attendance_kiosk_views.xml",
        "views/hr_attendance_views.xml",
        "views/attendance_alert_views.xml",
        "views/attendance_kiosk_visitor_views.xml",
        "views/attendance_kiosk_menus.xml",
        "views/attendance_kiosk_templates.xml",
    ],
    "installable": True,
    "application": False,
    "license": "LGPL-3",
}
