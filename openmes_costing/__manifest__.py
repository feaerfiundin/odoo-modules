{
    "name": "OpenMES Costing",
    "summary": "Median and mean production cost per product from OpenMES, automatic "
    "cost updates and cost analysis",
    "version": "18.0.1.0.0",
    "category": "Manufacturing",
    "author": "feaerfiundin",
    "website": "https://github.com/feaerfiundin/odoo-modules",
    "license": "LGPL-3",
    "depends": ["openmes_connector", "mail"],
    "data": [
        "security/openmes_costing_security.xml",
        "security/ir.model.access.csv",
        "views/openmes_costing_config_views.xml",
        "views/openmes_cost_update_views.xml",
        "views/openmes_cost_analysis_views.xml",
        "views/openmes_costing_menus.xml",
    ],
    "installable": True,
    "application": False,
}
