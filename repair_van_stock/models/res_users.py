from odoo import fields, models


class ResUsers(models.Model):
    _inherit = "res.users"

    repair_van_location_id = fields.Many2one(
        "stock.location",
        string="Van",
        domain="[('is_van', '=', True)]",
        help="Van proposed on the repairs the user is responsible for.",
    )
