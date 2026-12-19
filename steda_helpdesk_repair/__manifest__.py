# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
{
    "name": "STEDA - Ticket helpdesk e riparazioni",
    "summary": "Crea riparazioni dai ticket e ticket dalle riparazioni, collegati fra loro",
    "version": "18.0.1.0.0",
    "license": "AGPL-3",
    "author": "STEDA, feaerfiundin",
    "website": "https://github.com/feaerfiundin/odoo-modules",
    "category": "Inventory/Inventory",
    "depends": ["helpdesk_mgmt", "helpdesk_product", "base_repair"],
    "data": ["views/repair_order.xml", "views/helpdesk_ticket.xml"],
    "post_init_hook": "post_init_hook",
    "installable": True,
    # si installa da solo durante il salto 17 -> 18
    "auto_install": True,
}
