# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
{
    "name": "Repair Van Stock",
    "summary": "Ricambi delle riparazioni prelevati prima dal furgone del tecnico, "
    "il resto dal magazzino",
    "version": "18.0.1.1.0",
    "license": "AGPL-3",
    "author": "feaerfiundin",
    "website": "https://github.com/feaerfiundin/odoo-modules",
    "category": "Inventory/Inventory",
    "depends": ["repair"],
    "data": [
        "views/stock_location_views.xml",
        "views/res_users_views.xml",
        "views/repair_order_views.xml",
    ],
    "installable": True,
}
