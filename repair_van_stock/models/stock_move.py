from odoo import models
from odoo.tools import float_compare


class StockMove(models.Model):
    _inherit = "stock.move"

    def _repair_van_location_ids(self, location):
        """
        Summary: Ubicazioni di tutti i furgoni dentro `location`, sotto-ubicazioni
                 comprese
        Parameters: location - stock.location di partenza del prelievo
        Return: Lista di id, vuota se dentro non ci sono furgoni
        """
        vans = self.env["stock.location"].search(
            [("is_van", "=", True), ("id", "child_of", location.id)]
        )
        if not vans:
            return []
        return self.env["stock.location"].search([("id", "child_of", vans.ids)]).ids

    def _repair_van_reserve(
        self, need, location, lot_id, package_id, owner_id, strict, **ctx
    ):
        """
        Summary: Un passo del prelievo: riserva fino a `need` da `location` col metodo
                 del core, con il contesto che include o esclude i furgoni
        Parameters: need       - quantità ancora da riservare
                    location   - stock.location del passo
                    lot_id, package_id, owner_id, strict - come nel core
                    ctx        - chiavi di contesto lette da
                                 stock.quant._get_gather_domain
        Return: Tupla (valori delle righe di movimento, quantità riservata)
        """
        if (
            float_compare(need, 0, precision_rounding=self.product_id.uom_id.rounding)
            <= 0
        ):
            return [], 0.0
        move = self.with_context(**ctx) if ctx else self
        return super(StockMove, move)._update_reserved_quantity_vals(
            need, location, lot_id, package_id, owner_id, strict
        )

    def _update_reserved_quantity_vals(
        self,
        need,
        location_id,
        lot_id=None,
        package_id=None,
        owner_id=None,
        strict=True,
    ):
        """
        Summary: Ordine di prelievo quando l'ubicazione origine contiene furgoni.
                 Riparazioni: furgone della riparazione, poi magazzino; mai gli altri
                 furgoni. Altri movimenti (consegne, trasferimenti): prima il magazzino,
                 poi i furgoni. Senza furgoni, o con strict, vale il core
        Parameters: need        - quantità da riservare
                    location_id - stock.location origine del movimento
                    lot_id, package_id, owner_id, strict - come nel core
        Return: Tupla (valori delle righe di movimento, quantità riservata)
        """
        self.ensure_one()
        van_locs = [] if strict else self._repair_van_location_ids(location_id)
        if not van_locs:
            return super()._update_reserved_quantity_vals(
                need, location_id, lot_id, package_id, owner_id, strict
            )

        # Passi: magazzino senza furgoni, preceduto dal furgone della riparazione oppure
        # seguito dai furgoni per gli altri movimenti
        args = (lot_id, package_id, owner_id, strict)
        steps = [(location_id, {"repair_van_exclude_location_ids": van_locs})]
        if self.repair_id:
            van = self.repair_id.van_location_id
            if van and van._child_of(location_id):
                steps.insert(0, (van, {}))
        else:
            steps.append((location_id, {"repair_van_only_location_ids": van_locs}))

        # Ogni passo riserva quello che i precedenti non hanno trovato
        vals_list, taken = [], 0.0
        for location, ctx in steps:
            more_vals, more_taken = self._repair_van_reserve(
                need - taken, location, *args, **ctx
            )
            vals_list += more_vals
            taken += more_taken
        return vals_list, taken
