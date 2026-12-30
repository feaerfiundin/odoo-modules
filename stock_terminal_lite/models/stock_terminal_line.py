from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.sql import escape_psql


class StockTerminalLine(models.Model):
    """Units read by the terminal for an inventory document.

    For picking and receipts each line is linked to a reserved move line; for
    direct transfers it carries the exact location the operator took the unit
    from and the one they put it into.
    """

    _name = "stock.terminal.line"
    _description = "Terminal Read Line"
    _order = "id"

    picking_id = fields.Many2one(
        "stock.picking", required=True, ondelete="cascade", index=True)
    move_line_id = fields.Many2one("stock.move.line", ondelete="set null")
    product_id = fields.Many2one("product.product", required=True)
    location_id = fields.Many2one("stock.location", "From", required=True)
    location_dest_id = fields.Many2one("stock.location", "To", required=True)
    qty = fields.Float("Quantity", digits="Product Unit of Measure")
    check_state = fields.Selection(
        [("todo", "To check"), ("ok", "Confirmed"), ("diff", "Difference")],
        default="todo", required=True)
    expected_qty = fields.Float("Expected", digits="Product Unit of Measure")
    counted_qty = fields.Float("Counted", digits="Product Unit of Measure")
    check_user_id = fields.Many2one("res.users", "Checked By")
    check_date = fields.Datetime("Checked On")

    # ------------------------------------------------------------------
    # Lookup of scanned codes
    # ------------------------------------------------------------------
    @api.model
    def _stl_clean(self, code):
        return (code or "").strip()

    @api.model
    def _stl_find_location(self, code):
        """Internal location from the barcode or the full name, otherwise empty."""
        code = self._stl_clean(code)
        if not code:
            return self.env["stock.location"]
        Location = self.env["stock.location"]
        base = [("usage", "in", ("internal", "transit"))]
        loc = Location.search(base + [("barcode", "=", code)], limit=1)
        if not loc:
            loc = Location.search(base + [("complete_name", "=ilike", escape_psql(code))], limit=2)
            if len(loc) != 1:
                return Location
        return loc

    @api.model
    def _stl_find_product(self, code, raise_if_missing=True):
        """Product from the barcode or the internal reference."""
        code = self._stl_clean(code)
        Product = self.env["product.product"]
        if not code:
            return Product
        product = Product.search([("barcode", "=", code)], limit=2)
        if not product:
            product = Product.search([("default_code", "=ilike", escape_psql(code))], limit=2)
        if len(product) > 1:
            raise UserError(_("Code %s matches more than one product: "
                              "fix the product data.", code))
        if not product and raise_if_missing:
            raise UserError(_("Unknown code: %s", code))
        return product

    # ------------------------------------------------------------------
    # Inventory
    # ------------------------------------------------------------------
    @api.model
    def stl_count(self, product, location, qty, absolute=False):
        """Record a count in the physical inventory (to be applied by the office).

        `qty` is added to the existing count, or replaces it if `absolute`.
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
