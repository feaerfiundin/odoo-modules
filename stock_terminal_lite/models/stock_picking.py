from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_is_zero


def _fmt(qty):
    """
    Summary: Format a quantity without trailing zeros, with at most 3 decimals
    Parameters: qty - number, or None/False for 0
    Return: String, e.g. 2.500 -> "2.5", 3.0 -> "3"
    """
    return ("%.3f" % (qty or 0.0)).rstrip("0").rstrip(".")


class StockPicking(models.Model):
    _inherit = "stock.picking"

    stl_line_ids = fields.One2many(
        "stock.terminal.line", "picking_id", "Terminal Reads"
    )
    stl_direct = fields.Boolean(
        "Terminal Transfer",
        copy=False,
        help="Created from the terminal: lines carry the exact locations scanned.",
    )

    # ------------------------------------------------------------------
    # Creation and reads
    # ------------------------------------------------------------------
    @api.model
    def stl_transfer_create(self, location, location_dest):
        """
        Summary: Create a terminal transfer (internal type of the source's warehouse,
                 or of the company's first warehouse). Raise UserError if source and
                 destination are the same
        Parameters: location      - stock.location to take from
                    location_dest - stock.location to put into
        Return: The new stock.picking, in draft: moves are created at validation
        """
        if location == location_dest:
            raise UserError(_("Source and destination are the same."))
        warehouse = location.warehouse_id or self.env["stock.warehouse"].search(
            [("company_id", "=", self.env.company.id)], limit=1
        )
        return self.create(
            {
                "picking_type_id": warehouse.int_type_id.id,
                "location_id": location.id,
                "location_dest_id": location_dest.id,
                "origin": _("Terminal"),
                "stl_direct": True,
            }
        )

    def _stl_lines_for(self, move_line):
        """
        Summary: Read lines linked to a reserved move line
        Parameters: move_line - stock.move.line record
        Return: stock.terminal.line recordset, empty if nothing was read on it
        """
        return self.stl_line_ids.filtered(lambda tl: tl.move_line_id == move_line)

    def _stl_rounding(self, product):
        """
        Summary: Rounding of the product's unit of measure, for quantity comparisons
        Parameters: product - product.product record
        Return: Float, e.g. 0.01
        """
        return product.uom_id.rounding

    def _stl_check_open(self):
        """
        Summary: Raise UserError if the document is already done or cancelled
        """
        if self.state in ("done", "cancel"):
            raise UserError(_("Document %s is already closed.", self.name))

    def stl_scan_product(self, product, qty=1.0):
        """
        Summary: Add `qty` read units of `product` to a picking or a receipt. The units
                 fill the product's reserved move lines in order; a receipt accepts
                 more than expected on the last line. Raise UserError if the
                 quantity is not positive, the product is not in the document or not
                 reserved, or all its units were already read
        Parameters: product - product.product scanned
                    qty     - units read
        Return: Warning to show (more received than expected), or ""
        """
        self.ensure_one()
        self._stl_check_open()

        # Checks: positive quantity, not a transfer, product reserved in the document
        if float_compare(qty, 0, precision_rounding=self._stl_rounding(product)) <= 0:
            raise UserError(_("Invalid quantity."))
        if self.stl_direct:
            raise UserError(_("In transfers use stl_transfer_add."))
        Line = self.env["stock.terminal.line"]
        mls = self.move_line_ids.filtered(lambda ml: ml.product_id == product).sorted(
            "id"
        )
        if not mls:
            if self.move_ids.filtered(lambda m: m.product_id == product):
                raise UserError(
                    _(
                        "%s is not available: no reserved quantity.",
                        product.display_name,
                    )
                )
            raise UserError(
                _(
                    "%(product)s is not in %(document)s.",
                    product=product.display_name,
                    document=self.name,
                )
            )

        # Fill the move lines in order, each up to its reserved quantity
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

        # Units left over: accepted only in a receipt
        if self.picking_type_code == "incoming":
            # More arrived than expected: accept it on the last line.
            ml = last.move_line_id or mls[-1]
            self._stl_add_to_line(last, ml, remaining)
            return _(
                "Warning: more units received than expected for %s.",
                product.display_name,
            )
        raise UserError(
            _(
                "You have already read all the expected units of %s.",
                product.display_name,
            )
        )

    def _stl_add_to_line(self, line, ml, qty):
        """
        Summary: Add read units to the line of a move line, creating it if needed. A
                 line that changes must be checked again
        Parameters: line - stock.terminal.line of the move line, or empty
                    ml   - stock.move.line the units belong to
                    qty  - units to add
        Return: The stock.terminal.line updated or created
        """
        if line:
            line.qty += qty
            line.check_state = "todo"
            return line
        return self.env["stock.terminal.line"].create(
            {
                "picking_id": self.id,
                "move_line_id": ml.id,
                "product_id": ml.product_id.id,
                "location_id": ml.location_id.id,
                "location_dest_id": ml.location_dest_id.id,
                "qty": qty,
            }
        )

    def stl_transfer_add(self, product, location, location_dest, qty=1.0):
        """
        Summary: Add `qty` units of `product`, taken from `location` and put into
                 `location_dest`, to a terminal transfer. A negative quantity removes
                 units; a line that drops to zero is deleted. Raise UserError if the
                 transfer is closed, a location is outside the document, the two
                 locations are the same or the product is not storable
        Parameters: product       - product.product scanned
                    location      - stock.location the units are taken from
                    location_dest - stock.location they are put into
                    qty           - units to add (negative to remove)
        Return: The stock.terminal.line updated or created, empty if it was deleted
        """
        self.ensure_one()

        # Checks on the transfer, the locations and the product
        if not self.stl_direct or self.state in ("done", "cancel"):
            raise UserError(_("The transfer cannot be changed."))
        if not location._child_of(self.location_id):
            raise UserError(
                _(
                    "%(location)s is not inside %(parent)s.",
                    location=location.complete_name,
                    parent=self.location_id.complete_name,
                )
            )
        if not location_dest._child_of(self.location_dest_id):
            raise UserError(
                _(
                    "%(location)s is not inside %(parent)s.",
                    location=location_dest.complete_name,
                    parent=self.location_dest_id.complete_name,
                )
            )
        if location == location_dest:
            raise UserError(
                _("You are taking from and putting into the same location.")
            )
        if not product.is_storable:
            raise UserError(_("%s is not a storable product.", product.display_name))

        # One line per product and pair of locations; a changed line is checked again
        line = self.stl_line_ids.filtered(
            lambda tl: tl.product_id == product
            and tl.location_id == location
            and tl.location_dest_id == location_dest
        )[:1]
        if line:
            line.qty = max(line.qty + qty, 0.0)
            line.check_state = "todo"
        else:
            line = self.env["stock.terminal.line"].create(
                {
                    "picking_id": self.id,
                    "product_id": product.id,
                    "location_id": location.id,
                    "location_dest_id": location_dest.id,
                    "qty": max(qty, 0.0),
                }
            )

        # Nothing left on the line: remove it
        if float_is_zero(line.qty, precision_rounding=self._stl_rounding(product)):
            line.unlink()
            return self.env["stock.terminal.line"]
        return line

    def stl_set_line_qty(self, line, qty):
        """
        Summary: Replace the quantity of a read line; 0 deletes it. A changed line is
                 checked again. Raise UserError if the line is not in this document,
                 the quantity is negative or, outside receipts, above the reserved one
        Parameters: line - stock.terminal.line to change
                    qty  - new quantity
        """
        self.ensure_one()
        line = line.filtered(lambda tl: tl.picking_id == self)
        if not line:
            raise UserError(_("Line not found."))

        # Checks on the quantity
        rounding = self._stl_rounding(line.product_id)
        if qty < 0:
            raise UserError(_("Invalid quantity."))
        if (
            line.move_line_id
            and self.picking_type_code != "incoming"
            and float_compare(
                qty, line.move_line_id.quantity, precision_rounding=rounding
            )
            > 0
        ):
            raise UserError(_("At most %s for this line.", line.move_line_id.quantity))

        # Write or delete the line
        if float_is_zero(qty, precision_rounding=rounding):
            line.unlink()
        else:
            line.write({"qty": qty, "check_state": "todo"})

    # ------------------------------------------------------------------
    # Continuous stock check
    # ------------------------------------------------------------------
    def _stl_lines_to_check(self):
        """
        Summary: Read lines that need a stock check: storable products taken from an
                 internal location, with a quantity
        Return: stock.terminal.line recordset, whatever their check state
        """
        return self.stl_line_ids.filtered(
            lambda tl: tl.location_id.usage == "internal"
            and tl.product_id.is_storable
            and not float_is_zero(
                tl.qty, precision_rounding=self._stl_rounding(tl.product_id)
            )
        )

    def stl_next_check(self):
        """
        Summary: Next group of lines still to check: the lines with the same product
                 and source location as the first line to check. They are checked
                 together, with one count
        Return: stock.terminal.line recordset, empty when everything is checked
        """
        self.ensure_one()
        todo = self._stl_lines_to_check().filtered(lambda tl: tl.check_state == "todo")
        if not todo:
            return self.env["stock.terminal.line"]
        first = todo[0]
        return todo.filtered(
            lambda tl: tl.product_id == first.product_id
            and tl.location_id == first.location_id
        )

    def stl_expected_after(self, product, location):
        """
        Summary: Units that should remain in `location` after this document, using
                 the formula: stock now - units read from there + units read into there
        Parameters: product  - product.product record
                    location - stock.location record
        Return: Float, the expected quantity
        """
        self.ensure_one()

        # sudo: every quant of the location, whatever the user's access rights
        quants = (
            self.env["stock.quant"]
            .sudo()
            .search(
                [("product_id", "=", product.id), ("location_id", "=", location.id)]
            )
        )
        taken = sum(
            self.stl_line_ids.filtered(
                lambda tl: tl.product_id == product and tl.location_id == location
            ).mapped("qty")
        )
        put = sum(
            self.stl_line_ids.filtered(
                lambda tl: tl.product_id == product and tl.location_dest_id == location
            ).mapped("qty")
        )
        return sum(quants.mapped("quantity")) - taken + put

    def stl_confirm_check(self, lines, counted=None):
        """
        Summary: Record a stock check on every line with the product and location of
                 `lines`: "ok" if the count matches the expected quantity, "diff"
                 otherwise. Raise UserError for a negative count
        Parameters: lines   - stock.terminal.line group shown in the check dialog
                    counted - units counted by the operator; None means the expected
                              quantity is confirmed
        """
        self.ensure_one()
        first = lines[:1]
        if not first:
            return

        # The check covers every line of this product and location, also those
        # checked earlier: otherwise their stale result would be the one posted.
        lines = self._stl_lines_to_check().filtered(
            lambda tl: tl.product_id == first.product_id
            and tl.location_id == first.location_id
        )

        # Compare the count with the expected quantity
        expected = self.stl_expected_after(first.product_id, first.location_id)
        if counted is None:
            counted = expected
        if counted < 0:
            raise UserError(_("Invalid counted quantity."))
        same = float_is_zero(
            counted - expected, precision_rounding=self._stl_rounding(first.product_id)
        )

        # Store the result, who checked and when
        lines.write(
            {
                "check_state": "ok" if same else "diff",
                "expected_qty": expected,
                "counted_qty": counted,
                "check_user_id": self.env.uid,
                "check_date": fields.Datetime.now(),
            }
        )

    def _stl_post_checks(self):
        """
        Summary: After validation, for each checked product and location: post a note
                 on the product, authored by who checked it, and for a difference
                 record the count in the physical inventory, to be applied by the office
        """
        self.ensure_one()
        done = set()
        for line in self._stl_lines_to_check().filtered(
            lambda tl: tl.check_state != "todo"
        ):
            # One note per product and location, even with more lines
            key = (line.product_id.id, line.location_id.id)
            if key in done:
                continue
            done.add(key)
            user = line.check_user_id or self.env.user
            body = self._stl_check_message(line)

            # Difference: the count goes to the physical inventory
            if line.check_state != "ok":
                self.env["stock.terminal.line"].with_user(user).stl_count(
                    line.product_id, line.location_id, line.counted_qty, absolute=True
                )

            # Note on the product (sudo: whatever the user's rights on products)
            line.product_id.product_tmpl_id.sudo().message_post(
                body=body,
                author_id=user.partner_id.id,
                message_type="comment",
                subtype_xmlid="mail.mt_note",
            )

    def _stl_check_message(self, line):
        """
        Summary: Text of the product note for a check
        Parameters: line - checked stock.terminal.line
        Return: Markup (HTML) with location, quantities and document: the confirmed
                quantity, or expected and counted quantities for a difference
        """
        uom = line.product_id.uom_id.name
        loc = line.location_id.complete_name

        # Check confirmed
        if line.check_state == "ok":
            return Markup(
                "<p><b>%s</b></p><ul><li>%s: %s</li><li>%s: %s %s</li><li>%s: "
                "%s</li></ul>"
            ) % (
                _("Stock checked from the terminal"),
                _("Location"),
                loc,
                _("Confirmed quantity"),
                _fmt(line.counted_qty),
                uom,
                _("Document"),
                self.name,
            )

        # Difference
        return Markup(
            "<p><b>%s</b></p><ul><li>%s: %s</li><li>%s: %s %s</li>"
            "<li>%s: %s %s</li><li>%s: %s</li></ul><p>%s</p>"
        ) % (
            _("Stock difference found from the terminal"),
            _("Location"),
            loc,
            _("Expected"),
            _fmt(line.expected_qty),
            uom,
            _("Counted"),
            _fmt(line.counted_qty),
            uom,
            _("Document"),
            self.name,
            _("The count is in Physical Inventory, to be checked and applied."),
        )

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------
    def stl_missing(self):
        """
        Summary: Moves of a picking or receipt with fewer read units than requested
        Return: stock.move recordset, always empty for terminal transfers
        """
        self.ensure_one()
        if self.stl_direct:
            return self.env["stock.move"]
        missing = self.env["stock.move"]
        for move in self.move_ids.filtered(lambda m: m.state not in ("done", "cancel")):
            read = sum(
                self.stl_line_ids.filtered(
                    lambda tl, move=move: tl.move_line_id.move_id == move
                ).mapped("qty")
            )
            if (
                float_compare(
                    read,
                    move.product_uom_qty,
                    precision_rounding=move.product_uom.rounding,
                )
                < 0
            ):
                missing |= move
        return missing

    def _stl_unlinked_lines(self):
        """
        Summary: Read lines whose move line is gone, because the reservation was
                 cancelled and redone from a computer
        Return: stock.terminal.line recordset, always empty for terminal transfers
                (their lines have no move line)
        """
        if self.stl_direct:
            return self.env["stock.terminal.line"]
        return self.stl_line_ids.filtered(lambda tl: not tl.move_line_id)

    def _stl_unlinked_message(self):
        """
        Summary: Message shown when the reservation was redone from a computer
        Return: Translated string
        """
        return _(
            "The reservation of %s was redone from a computer: "
            "read the units again.",
            self.name,
        )

    def stl_validate(self, backorder=True):
        """
        Summary: Validate the document with the quantities read on the terminal, then
                 post the stock checks. Raise UserError if the document is closed, the
                 reservation was redone, nothing was read, checks are still to do or
                 Odoo asks for a confirmation the terminal cannot show
        Parameters: backorder - True to keep the units not read open in a backorder
                                (ignored in transfers, which never have one)
        Return: The result of button_validate
        """
        self.ensure_one()

        # Checks before validating
        self._stl_check_open()
        if self._stl_unlinked_lines():
            raise UserError(self._stl_unlinked_message())
        if not self.stl_line_ids:
            raise UserError(_("You have not read any unit."))
        if self.stl_next_check():
            raise UserError(_("Check the stock first."))

        # Bring the reads into the Odoo moves
        if self.stl_direct:
            self._stl_prepare_direct()
        else:
            self._stl_prepare_reserved()

        # Validate without the wizards (backorder, SMS, expiry dates): the terminal
        # already asked about the backorder
        ctx = {"skip_backorder": True, "skip_sms": True, "skip_expired": True}
        if not backorder or self.stl_direct:
            ctx["picking_ids_not_to_backorder"] = self.ids
        res = self.with_context(**ctx).button_validate()

        # Not done: Odoo opened another wizard
        if self.state != "done":
            raise UserError(
                _(
                    "Odoo asks for a confirmation the terminal cannot handle: "
                    "open %s from a computer.",
                    self.name,
                )
            )
        self._stl_post_checks()
        return res

    def _stl_prepare_reserved(self):
        """
        Summary: Picking and receipts: set each reserved move line to the units read on
                 it, delete the move lines nothing was read on, and mark the moves with
                 a quantity as picked
        """
        for ml in self.move_line_ids:
            read = sum(self._stl_lines_for(ml).mapped("qty"))
            if float_is_zero(read, precision_rounding=ml.product_uom_id.rounding):
                ml.unlink()
            else:
                ml.write({"quantity": read, "picked": True})
        self.move_ids.filtered(lambda m: m.quantity).picked = True

    def _stl_prepare_direct(self):
        """
        Summary: Terminal transfers: create one move per product with the total read,
                 then one move line per read line, with the exact locations scanned
        """
        lines = self.stl_line_ids.filtered(lambda tl: tl.qty > 0)

        # One move per product, between the document's locations
        Move = self.env["stock.move"]
        for product, plines in lines.grouped("product_id").items():
            Move.create(
                {
                    "name": product.display_name,
                    "picking_id": self.id,
                    "product_id": product.id,
                    "product_uom": product.uom_id.id,
                    "product_uom_qty": sum(plines.mapped("qty")),
                    "location_id": self.location_id.id,
                    "location_dest_id": self.location_dest_id.id,
                }
            )

        # Drop the reservation Odoo makes on confirmation: it could choose other
        # shelves than the ones scanned
        self.action_confirm()
        self.do_unreserve()

        # Move lines with the exact locations of the reads
        MoveLine = self.env["stock.move.line"]
        for move in self.move_ids:
            for tl in lines.filtered(
                lambda tl, move=move: tl.product_id == move.product_id
            ):
                MoveLine.create(
                    {
                        "move_id": move.id,
                        "picking_id": self.id,
                        "product_id": tl.product_id.id,
                        "product_uom_id": tl.product_id.uom_id.id,
                        "location_id": tl.location_id.id,
                        "location_dest_id": tl.location_dest_id.id,
                        "quantity": tl.qty,
                        "picked": True,
                    }
                )
        self.move_ids.picked = True
