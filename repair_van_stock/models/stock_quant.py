from odoo import api, models


class StockQuant(models.Model):
    _inherit = "stock.quant"

    @api.model
    def _get_gather_domain(
        self,
        product_id,
        location_id,
        lot_id=None,
        package_id=None,
        owner_id=None,
        strict=False,
    ):
        """
        Summary: Dominio delle giacenze da cui prelevare, ristretto dalle chiavi di
                 contesto dei passi di prelievo (solo in modalità non strict):
                 repair_van_exclude_location_ids esclude i furgoni,
                 repair_van_only_location_ids prende solo i furgoni
        Parameters: product_id, location_id, lot_id, package_id, owner_id, strict - come
                    nel core
        Return: Dominio (lista)
        """
        domain = super()._get_gather_domain(
            product_id,
            location_id,
            lot_id=lot_id,
            package_id=package_id,
            owner_id=owner_id,
            strict=strict,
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
