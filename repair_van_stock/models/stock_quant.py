from odoo import api, models


class StockQuant(models.Model):
    _inherit = "stock.quant"

    @api.model
    def _get_gather_domain(self, product_id, location_id, lot_id=None,
                           package_id=None, owner_id=None, strict=False):
        domain = super()._get_gather_domain(
            product_id, location_id, lot_id=lot_id, package_id=package_id,
            owner_id=owner_id, strict=strict,
        )
        excluded = self.env.context.get("repair_van_exclude_location_ids")
        if excluded and not strict:
            domain = [("location_id", "not in", excluded)] + domain
        return domain
