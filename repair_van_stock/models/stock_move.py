from odoo import models
from odoo.tools import float_compare


class StockMove(models.Model):
    _inherit = "stock.move"

    def _repair_van_location_ids(self, location):
        """Ubicazioni (con le figlie) di tutti i furgoni dentro `location`."""
        vans = self.env["stock.location"].search(
            [("is_van", "=", True), ("id", "child_of", location.id)]
        )
        if not vans:
            return []
        return self.env["stock.location"].search([("id", "child_of", vans.ids)]).ids

    def _repair_van_reserve(self, need, location, lot_id, package_id, owner_id,
                            strict, **ctx):
        if float_compare(need, 0, precision_rounding=self.product_id.uom_id.rounding) <= 0:
            return [], 0.0
        move = self.with_context(**ctx) if ctx else self
        return super(StockMove, move)._update_reserved_quantity_vals(
            need, location, lot_id, package_id, owner_id, strict)

    def _update_reserved_quantity_vals(self, need, location_id, lot_id=None,
                                       package_id=None, owner_id=None, strict=True):
        """Ordine di prelievo quando l'ubicazione origine contiene furgoni.

        Riparazioni: furgone della riparazione, poi magazzino; mai gli altri
        furgoni. Altri movimenti (consegne, trasferimenti): prima il magazzino,
        poi i furgoni.
        """
        self.ensure_one()
        if strict:
            return super()._update_reserved_quantity_vals(
                need, location_id, lot_id, package_id, owner_id, strict)
        van_locs = self._repair_van_location_ids(location_id)
        if not van_locs:
            return super()._update_reserved_quantity_vals(
                need, location_id, lot_id, package_id, owner_id, strict)
        args = (lot_id, package_id, owner_id, strict)
        steps = []
        if self.repair_id:
            van = self.repair_id.van_location_id
            if van and van._child_of(location_id):
                steps.append((van, {}))
            steps.append((location_id, {"repair_van_exclude_location_ids": van_locs}))
        else:
            steps.append((location_id, {"repair_van_exclude_location_ids": van_locs}))
            steps.append((location_id, {"repair_van_only_location_ids": van_locs}))
        vals_list, taken = [], 0.0
        for location, ctx in steps:
            more_vals, more_taken = self._repair_van_reserve(
                need - taken, location, *args, **ctx)
            vals_list += more_vals
            taken += more_taken
        return vals_list, taken
