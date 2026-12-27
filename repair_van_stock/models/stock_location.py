from odoo import fields, models


class StockLocation(models.Model):
    _inherit = "stock.location"

    is_van = fields.Boolean(
        string="Furgone",
        help="Ubicazione di un mezzo di assistenza. Le sue giacenze sono "
        "usate solo dalle riparazioni assegnate a questo furgone.",
    )
