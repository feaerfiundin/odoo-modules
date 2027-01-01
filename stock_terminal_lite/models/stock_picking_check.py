"""Check of a transfer on the terminal: each line is counted again and compared
with the expected quantity."""

from markupsafe import Markup

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_is_zero

from .stl_common import _fmt


class StockPickingCheckMixin(models.AbstractModel):
    _name = "stl.stock.picking.check.mixin"
    _description = "Terminal Transfer - Check"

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
