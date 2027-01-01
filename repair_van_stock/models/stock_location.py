from odoo import fields, models


class StockLocation(models.Model):
    _inherit = "stock.location"

    is_van = fields.Boolean(
        string="Van",
        help="Location of a service vehicle. Its stock is used only by the repairs "
        "assigned to this van.",
    )
