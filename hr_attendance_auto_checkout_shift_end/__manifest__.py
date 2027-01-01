{
    "name": "Attendances: Auto Check-Out at Shift End",
    "summary": "Forgotten check-in/check-out: shift-end check-out, break, "
    "double badge and next-day fixes, anomalies to check",
    "version": "18.0.1.3.0",
    "category": "Human Resources/Attendances",
    "license": "LGPL-3",
    "author": "feaerfiundin",
    "website": "https://github.com/feaerfiundin/odoo-modules",
    "depends": ["hr_attendance", "mail"],
    "data": [
        "views/res_config_settings_views.xml",
        "views/hr_attendance_views.xml",
    ],
    "installable": True,
    "application": False,
}
