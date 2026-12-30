# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
{
    "name": "Web Responsive App Badge",
    "summary": "Contatore dei messaggi da leggere sull'icona di Comunicazioni e "
    "schermata delle icone dopo il login",
    "version": "18.0.1.0.0",
    "license": "AGPL-3",
    "author": "feaerfiundin",
    "website": "https://github.com/feaerfiundin/odoo-modules",
    "category": "Hidden/Tools",
    "depends": ["web_responsive", "mail"],
    "post_init_hook": "post_init_hook",
    "assets": {
        "web.assets_backend": [
            "web_responsive_app_badge/static/src/app_badge.esm.js",
            "web_responsive_app_badge/static/src/app_badge.xml",
            "web_responsive_app_badge/static/src/app_badge.scss",
        ],
    },
    "installable": True,
}
