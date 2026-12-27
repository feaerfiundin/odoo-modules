from odoo import fields, models


class ResUsers(models.Model):
    _inherit = "res.users"

    repair_van_location_id = fields.Many2one(
        "stock.location",
        string="Furgone",
        domain="[('is_van', '=', True)]",
        help="Furgone proposto sulle riparazioni di cui l'utente è responsabile.",
    )
