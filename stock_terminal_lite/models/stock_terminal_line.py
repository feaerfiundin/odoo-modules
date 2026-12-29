from odoo import _, api, fields, models
from odoo.exceptions import UserError


class StockTerminalLine(models.Model):
    """Pezzi letti dal terminale per un documento di magazzino.

    Per prelievi e ricevimenti ogni riga è legata a una riga di movimento
    riservata; per i trasferimenti diretti porta l'ubicazione esatta da cui
    l'operatore ha preso il pezzo e quella in cui lo ha messo.
    """

    _name = "stock.terminal.line"
    _description = "Riga letta dal terminale"
    _order = "id"

    picking_id = fields.Many2one(
        "stock.picking", required=True, ondelete="cascade", index=True)
    move_line_id = fields.Many2one("stock.move.line", ondelete="set null")
    product_id = fields.Many2one("product.product", required=True)
    location_id = fields.Many2one("stock.location", "Da", required=True)
    location_dest_id = fields.Many2one("stock.location", "A", required=True)
    qty = fields.Float("Quantità", digits="Product Unit of Measure")
    check_state = fields.Selection(
        [("todo", "Da verificare"), ("ok", "Confermata"), ("diff", "Differenza")],
        default="todo", required=True)
    expected_qty = fields.Float("Attesa", digits="Product Unit of Measure")
    counted_qty = fields.Float("Contata", digits="Product Unit of Measure")
    check_user_id = fields.Many2one("res.users", "Verificata da")
    check_date = fields.Datetime("Verificata il")

    # ------------------------------------------------------------------
    # Ricerca dei codici letti
    # ------------------------------------------------------------------
    @api.model
    def _stl_clean(self, code):
        return (code or "").strip()

    @api.model
    def _stl_find_location(self, code):
        """Ubicazione interna dal codice a barre o dal nome completo, altrimenti vuoto."""
        code = self._stl_clean(code)
        if not code:
            return self.env["stock.location"]
        Location = self.env["stock.location"]
        base = [("usage", "in", ("internal", "transit"))]
        loc = Location.search(base + [("barcode", "=", code)], limit=1)
        if not loc:
            loc = Location.search(base + [("complete_name", "=ilike", code)], limit=2)
            if len(loc) != 1:
                return Location
        return loc

    @api.model
    def _stl_find_product(self, code, raise_if_missing=True):
        """Prodotto dal codice a barre o dal codice interno."""
        code = self._stl_clean(code)
        Product = self.env["product.product"]
        if not code:
            return Product
        product = Product.search([("barcode", "=", code)], limit=2)
        if not product:
            product = Product.search([("default_code", "=ilike", code)], limit=2)
        if len(product) > 1:
            raise UserError(_("Il codice %s corrisponde a più prodotti: "
                              "correggi l'anagrafica.", code))
        if not product and raise_if_missing:
            raise UserError(_("Codice non riconosciuto: %s", code))
        return product

    # ------------------------------------------------------------------
    # Inventario
    # ------------------------------------------------------------------
    @api.model
    def stl_count(self, product, location, qty, absolute=False):
        """Registra un conteggio nell'inventario fisico (da applicare in ufficio).

        `qty` si somma al conteggio già fatto, oppure lo sostituisce se `absolute`.
        """
        Quant = self.env["stock.quant"].with_context(inventory_mode=True)
        quant = Quant.search([
            ("product_id", "=", product.id), ("location_id", "=", location.id),
            ("lot_id", "=", False), ("package_id", "=", False), ("owner_id", "=", False),
        ], limit=1)
        if quant:
            base = 0.0 if absolute or not quant.inventory_quantity_set else quant.inventory_quantity
            quant.write({"inventory_quantity": max(base + qty, 0.0),
                         "user_id": self.env.uid})
        else:
            quant = Quant.create({
                "product_id": product.id, "location_id": location.id,
                "inventory_quantity": max(qty, 0.0), "user_id": self.env.uid,
            })
        quant.inventory_quantity_set = True
        return quant

    @api.model
    def stl_counted_quants(self, location):
        return self.env["stock.quant"].search([
            ("location_id", "=", location.id), ("inventory_quantity_set", "=", True),
        ], order="write_date desc")
