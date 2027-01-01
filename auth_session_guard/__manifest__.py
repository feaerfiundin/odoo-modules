# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
{
    "name": "Auth Session Guard",
    "summary": "Closes idle sessions (even in the open page) and limits "
    "concurrent sessions per user and IP address",
    "version": "18.0.1.0.0",
    "license": "AGPL-3",
    "author": "feaerfiundin",
    "website": "https://github.com/feaerfiundin/odoo-modules",
    "category": "Hidden/Tools",
    "depends": ["web", "base_setup"],
    "data": [
        "security/ir.model.access.csv",
        "data/ir_config_parameter.xml",
        "data/ir_cron.xml",
        "views/auth_session_guard_session_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "auth_session_guard/static/src/idle_guard.js",
            "auth_session_guard/static/src/session_guard_service.esm.js",
        ],
    },
    "installable": True,
}
