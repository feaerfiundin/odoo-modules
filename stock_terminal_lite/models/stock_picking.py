from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_is_zero


def _fmt(qty):
    """Quantity without trailing zeros: 2.500 -> '2.5'."""
    return ("%.3f" % (qty or 0.0)).rstrip("0").rstrip(".")


class StockPicking(models.Model):
    _inherit = "stock.picking"

    stl_line_ids = fields.One2many("stock.terminal.line", "picking_id", "Terminal Reads")
    stl_direct = fields.Boolean(
        "Terminal Transfer", copy=False,
        help="Created from the terminal: lines carry the exact locations scanned.")

    # ------------------------------------------------------------------
    # Creation and reads
    # ------------------------------------------------------------------
    @api.model
    def stl_transfer_create(self, location, location_dest):
        if location == location_dest:
            raise UserError(_("Source and destination are the same."))
        warehouse = location.warehouse_id or self.env["stock.warehouse"].search(
            [("company_id", "=", self.env.company.id)], limit=1)
        return self.create({
            "picking_type_id": warehouse.int_type_id.id,
            "location_id": location.id,
            "location_dest_id": location_dest.id,
            "origin": _("Terminal"),
            "stl_direct": True,
        })

    def _stl_lines_for(self, move_line):
        """Read lines linked to a reserved move line."""
        return self.stl_line_ids.filtered(lambda tl: tl.move_line_id == move_line)

    def _stl_rounding(self, product):
        return product.uom_id.rounding

    def _stl_check_open(self):
        if self.state in ("done", "cancel"):
            raise UserError(_("Document %s is already closed.", self.name))

    def stl_scan_product(self, product, qty=1.0):
        """Add `qty` read units of `product`. Return a warning or ''."""
        self.ensure_one()
        self._stl_check_open()
        if float_compare(qty, 0, precision_rounding=self._stl_rounding(product)) <= 0:
            raise UserError(_("Invalid quantity."))
        if self.stl_direct:
            raise UserError(_("In transfers use stl_transfer_add."))
        Line = self.env["stock.terminal.line"]
        mls = self.move_line_ids.filtered(lambda ml: ml.product_id == product).sorted("id")
        if not mls:
            if self.move_ids.filtered(lambda m: m.product_id == product):
                raise UserError(_("%s is not available: no reserved quantity.",
                                  product.display_name))
            raise UserError(_("%s is not in %s.", product.display_name, self.name))
        rounding = self._stl_rounding(product)
        remaining = qty
        last = Line
        for ml in mls:
            line = self._stl_lines_for(ml)[:1]
            free = ml.quantity - (line.qty if line else 0.0)
            if float_compare(free, 0, precision_rounding=rounding) <= 0:
                last = line or last
                continue
            take = min(free, remaining)
            line = self._stl_add_to_line(line, ml, take)
            last = line
            remaining -= take
            if float_is_zero(remaining, precision_rounding=rounding):
                return ""
        if self.picking_type_code == "incoming":
            # More arrived than expected: accept it on the last line.
            ml = last.move_line_id or mls[-1]
            self._stl_add_to_line(last, ml, remaining)
            return _("Warning: more units received than expected for %s.", product.display_name)
        raise UserError(_("You have already read all the expected units of %s.", product.display_name))

    def _stl_add_to_line(self, line, ml, qty):
        if line:
            line.qty += qty
            line.check_state = "todo"
            return line
        return self.env["stock.terminal.line"].create({
            "picking_id": self.id, "move_line_id": ml.id, "product_id": ml.product_id.id,
            "location_id": ml.location_id.id, "location_dest_id": ml.location_dest_id.id,
            "qty": qty,
        })

    def stl_transfer_add(self, product, location, location_dest, qty=1.0):
        """Direct transfer: `qty` units taken from `location` and put into `location_dest`."""
        self.ensure_one()
        if not self.stl_direct or self.state in ("done", "cancel"):
            raise UserError(_("The transfer cannot be changed."))
        if not location._child_of(self.location_id):
            raise UserError(_("%s is not inside %s.", location.complete_name,
                              self.location_id.complete_name))
        if not location_dest._child_of(self.location_dest_id):
            raise UserError(_("%s is not inside %s.", location_dest.complete_name,
                              self.location_dest_id.complete_name))
        if location == location_dest:
            raise UserError(_("You are taking from and putting into the same location."))
        if not product.is_storable:
            raise UserError(_("%s is not a storable product.", product.display_name))
        line = self.stl_line_ids.filtered(
            lambda tl: tl.product_id == product and tl.location_id == location
            and tl.location_dest_id == location_dest)[:1]
        if line:
            line.qty = max(line.qty + qty, 0.0)
            line.check_state = "todo"
        else:
            line = self.env["stock.terminal.line"].create({
                "picking_id": self.id, "product_id": product.id, "location_id": location.id,
                "location_dest_id": location_dest.id, "qty": max(qty, 0.0),
            })
        if float_is_zero(line.qty, precision_rounding=self._stl_rounding(product)):
            line.unlink()
            return self.env["stock.terminal.line"]
        return line

    def stl_set_line_qty(self, line, qty):
        self.ensure_one()
        line = line.filtered(lambda tl: tl.picking_id == self)
        if not line:
            raise UserError(_("Line not found."))
        rounding = self._stl_rounding(line.product_id)
        if qty < 0:
            raise UserError(_("Invalid quantity."))
        if line.move_line_id and self.picking_type_code != "incoming" and float_compare(
                qty, line.move_line_id.quantity, precision_rounding=rounding) > 0:
            raise UserError(_("At most %s for this line.", line.move_line_id.quantity))
        if float_is_zero(qty, precision_rounding=rounding):
            line.unlink()
        else:
            line.write({"qty": qty, "check_state": "todo"})

    # ------------------------------------------------------------------
    # Continuous stock check
    # ------------------------------------------------------------------
    def _stl_lines_to_check(self):
        return self.stl_line_ids.filtered(
            lambda tl: tl.location_id.usage == "internal"
            and tl.product_id.is_storable
            and not float_is_zero(tl.qty, precision_rounding=self._stl_rounding(tl.product_id)))

    def stl_next_check(self):
        """Group of lines (same product and location) still to check."""
        self.ensure_one()
        todo = self._stl_lines_to_check().filtered(lambda tl: tl.check_state == "todo")
        if not todo:
            return self.env["stock.terminal.line"]
        first = todo[0]
        return todo.filtered(lambda tl: tl.product_id == first.product_id
                             and tl.location_id == first.location_id)

    def stl_expected_after(self, product, location):
        """Units that should remain in `location` after this document."""
        self.ensure_one()
        quants = self.env["stock.quant"].sudo().search([
            ("product_id", "=", product.id), ("location_id", "=", location.id)])
        taken = sum(self.stl_line_ids.filtered(
            lambda tl: tl.product_id == product and tl.location_id == location).mapped("qty"))
        put = sum(self.stl_line_ids.filtered(
            lambda tl: tl.product_id == product and tl.location_dest_id == location).mapped("qty"))
        return sum(quants.mapped("quantity")) - taken + put

    def stl_confirm_check(self, lines, counted=None):
        """Record the check: `counted` None = expected quantity confirmed."""
        self.ensure_one()
        first = lines[:1]
        if not first:
            return
        # The check covers every line of this product and location, also those
        # checked earlier: otherwise their stale result would be the one posted.
        lines = self._stl_lines_to_check().filtered(
            lambda tl: tl.product_id == first.product_id and tl.location_id == first.location_id)
        expected = self.stl_expected_after(first.product_id, first.location_id)
        if counted is None:
            counted = expected
        if counted < 0:
            raise UserError(_("Invalid counted quantity."))
        same = float_is_zero(counted - expected,
                             precision_rounding=self._stl_rounding(first.product_id))
        lines.write({
            "check_state": "ok" if same else "diff",
            "expected_qty": expected,
            "counted_qty": counted,
            "check_user_id": self.env.uid,
            "check_date": fields.Datetime.now(),
        })

    def _stl_post_checks(self):
        """After validation: message on the product and, if needed, a count to apply."""
        self.ensure_one()
        done = set()
        for line in self._stl_lines_to_check().filtered(lambda tl: tl.check_state != "todo"):
            key = (line.product_id.id, line.location_id.id)
            if key in done:
                continue
            done.add(key)
            user = line.check_user_id or self.env.user
            body = self._stl_check_message(line)
            if line.check_state != "ok":
                self.env["stock.terminal.line"].with_user(user).stl_count(
                    line.product_id, line.location_id, line.counted_qty, absolute=True)
            line.product_id.product_tmpl_id.sudo().message_post(
                body=body,
                author_id=user.partner_id.id,
                message_type="comment",
                subtype_xmlid="mail.mt_note",
            )

    def _stl_check_message(self, line):
        """Text of the product note for a check: confirmed or with a difference."""
        uom = line.product_id.uom_id.name
        loc = line.location_id.complete_name
        if line.check_state == "ok":
            return Markup(
                "<p><b>%s</b></p><ul><li>%s: %s</li><li>%s: %s %s</li><li>%s: %s</li></ul>"
            ) % (_("Stock checked from the terminal"), _("Location"), loc,
                 _("Confirmed quantity"), _fmt(line.counted_qty), uom,
                 _("Document"), self.name)
        return Markup(
            "<p><b>%s</b></p><ul><li>%s: %s</li><li>%s: %s %s</li>"
            "<li>%s: %s %s</li><li>%s: %s</li></ul><p>%s</p>"
        ) % (_("Stock difference found from the terminal"),
             _("Location"), loc,
             _("Expected"), _fmt(line.expected_qty), uom,
             _("Counted"), _fmt(line.counted_qty), uom,
             _("Document"), self.name,
             _("The count is in Physical Inventory, to be checked and applied."))

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------
    def stl_missing(self):
        """Moves with fewer read units than requested (picking and receipts)."""
        self.ensure_one()
        if self.stl_direct:
            return self.env["stock.move"]
        missing = self.env["stock.move"]
        for move in self.move_ids.filtered(lambda m: m.state not in ("done", "cancel")):
            read = sum(self.stl_line_ids.filtered(
                lambda tl: tl.move_line_id.move_id == move).mapped("qty"))
            if float_compare(read, move.product_uom_qty,
                             precision_rounding=move.product_uom.rounding) < 0:
                missing |= move
        return missing

    def _stl_unlinked_lines(self):
        """Read lines whose move line is gone (reservation redone from a computer)."""
        if self.stl_direct:
            return self.env["stock.terminal.line"]
        return self.stl_line_ids.filtered(lambda tl: not tl.move_line_id)

    def _stl_unlinked_message(self):
        return _("The reservation of %s was redone from a computer: "
                 "read the units again.", self.name)

    def stl_validate(self, backorder=True):
        self.ensure_one()
        self._stl_check_open()
        if self._stl_unlinked_lines():
            raise UserError(self._stl_unlinked_message())
        if not self.stl_line_ids:
            raise UserError(_("You have not read any unit."))
        if self.stl_next_check():
            raise UserError(_("Check the stock first."))
        if self.stl_direct:
            self._stl_prepare_direct()
        else:
            self._stl_prepare_reserved()
        ctx = {"skip_backorder": True, "skip_sms": True, "skip_expired": True}
        if not backorder or self.stl_direct:
            ctx["picking_ids_not_to_backorder"] = self.ids
        res = self.with_context(**ctx).button_validate()
        if self.state != "done":
            raise UserError(_("Odoo asks for a confirmation the terminal cannot handle: "
                              "open %s from a computer.", self.name))
        self._stl_post_checks()
        return res

    def _stl_prepare_reserved(self):
        for ml in self.move_line_ids:
            read = sum(self._stl_lines_for(ml).mapped("qty"))
            if float_is_zero(read, precision_rounding=ml.product_uom_id.rounding):
                ml.unlink()
            else:
                ml.write({"quantity": read, "picked": True})
        self.move_ids.filtered(lambda m: m.quantity).picked = True

    def _stl_prepare_direct(self):
        lines = self.stl_line_ids.filtered(lambda tl: tl.qty > 0)
        Move = self.env["stock.move"]
        for product in lines.product_id:
            plines = lines.filtered(lambda tl: tl.product_id == product)
            Move.create({
                "name": product.display_name,
                "picking_id": self.id,
                "product_id": product.id,
                "product_uom": product.uom_id.id,
                "product_uom_qty": sum(plines.mapped("qty")),
                "location_id": self.location_id.id,
                "location_dest_id": self.location_dest_id.id,
            })
        self.action_confirm()
        self.do_unreserve()
        MoveLine = self.env["stock.move.line"]
        for move in self.move_ids:
            for tl in lines.filtered(lambda tl: tl.product_id == move.product_id):
                MoveLine.create({
                    "move_id": move.id,
                    "picking_id": self.id,
                    "product_id": tl.product_id.id,
                    "product_uom_id": tl.product_id.uom_id.id,
                    "location_id": tl.location_id.id,
                    "location_dest_id": tl.location_dest_id.id,
                    "quantity": tl.qty,
                    "picked": True,
                })
        self.move_ids.picked = True
