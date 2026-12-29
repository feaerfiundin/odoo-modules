# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
{
    "name": "Stock Terminal Lite",
    "summary": "Pagine leggere per terminali di magazzino: inventario, prelievi, "
    "ricevimenti e trasferimenti con verifica continua della giacenza",
    "version": "18.0.1.0.0",
    "license": "AGPL-3",
    "author": "feaerfiundin",
    "website": "https://github.com/feaerfiundin/odoo-modules",
    "category": "Inventory/Inventory",
    "depends": ["stock", "mail"],
    "data": [
        "security/ir.model.access.csv",
        "views/terminal_templates.xml",
        "views/stock_location_views.xml",
        "report/label_reports.xml",
    ],
    "installable": True,
}
