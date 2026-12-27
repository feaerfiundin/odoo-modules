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
        if not strict:
            ctx = self.env.context
            if ctx.get("repair_van_exclude_location_ids"):
                domain = [
                    ("location_id", "not in", ctx["repair_van_exclude_location_ids"])
                ] + domain
            if ctx.get("repair_van_only_location_ids"):
                domain = [
                    ("location_id", "in", ctx["repair_van_only_location_ids"])
                ] + domain
        return domain
