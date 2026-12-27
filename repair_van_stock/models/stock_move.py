from odoo import models
from odoo.tools import float_compare


class StockMove(models.Model):
    _inherit = "stock.move"

    def _repair_van_excluded_location_ids(self, location):
        """Ubicazioni (con le figlie) di tutti i furgoni dentro `location`."""
        vans = self.env["stock.location"].search(
            [("is_van", "=", True), ("id", "child_of", location.id)]
        )
        if not vans:
            return []
        return self.env["stock.location"].search([("id", "child_of", vans.ids)]).ids

    def _update_reserved_quantity_vals(self, need, location_id, lot_id=None,
                                       package_id=None, owner_id=None, strict=True):
        self.ensure_one()
        if strict or not self.repair_id:
            return super()._update_reserved_quantity_vals(
                need, location_id, lot_id, package_id, owner_id, strict)
        van = self.repair_id.van_location_id
        vals_list, taken = [], 0.0
        # 1. prima dal furgone della riparazione
        if van and van._child_of(location_id):
            vals_list, taken = super()._update_reserved_quantity_vals(
                need, van, lot_id, package_id, owner_id, strict)
        # 2. il resto dal magazzino, senza toccare nessun furgone
        rest = need - taken
        if float_compare(rest, 0, precision_rounding=self.product_id.uom_id.rounding) > 0:
            excluded = self._repair_van_excluded_location_ids(location_id)
            move = self.with_context(repair_van_exclude_location_ids=excluded)
            more_vals, more_taken = super(StockMove, move)._update_reserved_quantity_vals(
                rest, location_id, lot_id, package_id, owner_id, strict)
            vals_list += more_vals
            taken += more_taken
        return vals_list, taken
