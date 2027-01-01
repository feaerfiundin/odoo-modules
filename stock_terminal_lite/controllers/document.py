"""Terminal pages of a document: reads, line quantities, reservation, check,
cancellation and validation."""

from urllib.parse import urlencode

from werkzeug.exceptions import NotFound

from odoo import _, http
from odoo.http import request
from odoo.tools import float_compare

from ..models.stl_common import _fmt
from .common import (
    BASE,
    StockTerminalBase,
    _qty,
    _short,
    _terminal_page,
)


class StockTerminalDocument(StockTerminalBase):
    # ------------------------------------------------------------------
    # Document: reads, check, validation
    # ------------------------------------------------------------------
    @http.route(
        f"{BASE}/doc/<int:picking_id>", type="http", auth="public", sitemap=False
    )
    @_terminal_page
    def document(self, picking_id, fase=None, **kw):
        """
        Summary: Document page: rows read so far, and the dialog of the phase, if any
        Parameters: picking_id - id of the stock.picking
                    fase       - "verifica" (stock check), "mancanti" (missing units)
                                 or "scegli" (choose a product; with code and qty in kw)
        Return: The document page
        """
        picking = self._picking(picking_id)
        values = {"picking": picking, "fase": fase, "rows": self._rows(picking)}
        if picking.stl_direct:
            values["cur_src"], values["cur_dst"] = self._cursor(picking)

        # Stock check: the next group of lines to check; none left closes the dialog
        if fase == "verifica":
            group = picking.stl_next_check()
            if group:
                values["check"] = {
                    "product": group.product_id,
                    "location": group.location_id,
                    "taken": sum(group.mapped("qty")),
                    "expected": picking.stl_expected_after(
                        group.product_id, group.location_id
                    ),
                    "line_ids": ",".join(str(i) for i in group.ids),
                }
            else:
                values["fase"] = None

        # Missing units: the moves read only in part, to decide about the backorder
        elif fase == "mancanti":
            values["missing"] = picking.stl_missing()

        # Choose a product: the text typed matched more than one product by name
        elif fase == "scegli":
            values["product_choices"] = self._search_products(kw.get("code") or "")
            values["qty"] = kw.get("qty")
        return self._render("stock_terminal_lite.page_document", values)

    def _rows(self, picking):
        """
        Summary: Rows of the document page
        Parameters: picking - stock.picking record
        Return: List of dicts with line (stock.terminal.line or None), product, src,
                dst, read (units read), todo (units to read, None in transfers) and,
                for the units Odoo could not reserve, unavailable=True
        """
        rows = []

        # Terminal transfer: one row per read line, with its exact locations
        if picking.stl_direct:
            for tl in picking.stl_line_ids:
                rows.append(
                    {
                        "line": tl,
                        "product": tl.product_id,
                        "src": tl.location_id,
                        "dst": tl.location_dest_id,
                        "read": tl.qty,
                        "todo": None,
                    }
                )
            return rows

        # Picking and receipts: one row per reserved move line. Picking rows are
        # sorted by source location, receipt rows by product reference
        internal_src = picking.picking_type_code != "incoming"
        mls = picking.move_line_ids.sorted(
            lambda ml: (
                ml.location_id.complete_name or "",
                ml.product_id.default_code or "",
            )
            if internal_src
            else (ml.product_id.default_code or "", ml.id)
        )
        for ml in mls:
            tl = picking._stl_lines_for(ml)[:1]
            rows.append(
                {
                    "line": tl,
                    "product": ml.product_id,
                    "src": ml.location_id,
                    "dst": ml.location_dest_id,
                    "read": tl.qty if tl else 0.0,
                    "todo": ml.quantity,
                }
            )

        # Requested units without a reservation: shown as not available in stock
        for move in picking.move_ids.filtered(
            lambda m: m.state not in ("done", "cancel")
        ):
            short = move.product_uom_qty - move.quantity
            if (
                float_compare(short, 0, precision_rounding=move.product_uom.rounding)
                > 0
            ):
                rows.append(
                    {
                        "line": None,
                        "product": move.product_id,
                        "src": None,
                        "dst": None,
                        "read": 0.0,
                        "todo": short,
                        "unavailable": True,
                    }
                )
        return rows

    @http.route(
        f"{BASE}/doc/<int:picking_id>/leggi",
        type="http",
        auth="public",
        methods=["POST"],
        sitemap=False,
    )
    @_terminal_page
    def document_scan(self, picking_id, code=None, qty=None, pid=None, **kw):
        """
        Summary: Read in a document. In a transfer a location code changes the source
                 or the destination; a product code adds `qty` units read
        Parameters: picking_id - id of the stock.picking
                    code       - text scanned or typed
                    qty        - units to add (empty = 1; negative in transfers to
                                 remove units)
                    pid        - id of a product chosen from the list
        Return: Redirect to the document page, possibly on the "choose a product" phase
        """
        picking = self._picking(picking_id)
        back = self._doc_url(picking)
        Line = request.env["stock.terminal.line"]
        code = (code or "").strip()

        # Transfer: a location code moves the cursor
        if picking.stl_direct and code and not pid:
            location = Line._stl_find_location(code)
            if location:
                return self._move_cursor(picking, location, back)

        # Product: exact code, or in a transfer a list to choose from by name
        product, error = self._scanned_product(code, pid)
        if error:
            return self._fail(error, back)
        if not product and code and not pid and picking.stl_direct:
            if self._search_products(code):
                return request.redirect(
                    f"{back}?"
                    + urlencode({"fase": "scegli", "code": code, "qty": qty or ""})
                )
        if not product:
            return self._fail(_("Unknown code: %s", code), back)

        # Record the units: in a transfer between the cursor locations, otherwise
        # on the reserved move lines
        if picking.stl_direct:
            src, dst = self._cursor(picking)

            def action():
                """
                Summary: Add the units to the transfer and confirm the new total
                Return: "" (no warning)
                """
                line = picking.stl_transfer_add(product, src, dst, _qty(qty))
                if line:
                    self._flash(
                        _(
                            "%(product)s: %(qty)s from %(src)s",
                            product=product.display_name,
                            qty=_fmt(line.qty),
                            src=_short(src),
                        )
                    )
                return ""
        else:

            def action():
                """
                Summary: Add the units to the reserved move lines
                Return: Warning to show (e.g. more received than expected), or ""
                """
                return picking.stl_scan_product(product, _qty(qty))

        return self._run(action, back)

    def _move_cursor(self, picking, location, back):
        """
        Summary: A location scanned in a transfer becomes the new source, if it is
                 inside the document's source, or the new destination, if it is inside
                 the document's destination
        Parameters: picking  - stock.picking record of a terminal transfer
                    location - stock.location scanned
                    back     - URL of the document page
        Return: Redirect to the document page
        """
        src, dst = self._cursor(picking)

        # The location must be inside the source or the destination of the document
        roots = [
            root
            for root in (picking.location_id, picking.location_dest_id)
            if location._child_of(root)
        ]
        if not roots:
            return self._fail(
                _("%s is not part of this transfer.", location.complete_name), back
            )

        # Inside both (e.g. Stock and Stock/Van): the more specific one, the
        # deeper in the tree, decides
        root = max(roots, key=lambda r: len(r.parent_path or ""))
        if root == picking.location_id:
            src = location
            self._flash(_("Taking from: %s", location.complete_name))
        else:
            dst = location
            self._flash(_("Putting into: %s", location.complete_name))
        self._set_cursor(picking, src, dst)
        return request.redirect(back)

    @http.route(
        f"{BASE}/doc/<int:picking_id>/riga",
        type="http",
        auth="public",
        methods=["POST"],
        sitemap=False,
    )
    @_terminal_page
    def document_line(self, picking_id, line_id=None, qty=None, **kw):
        """
        Summary: Fix the quantity of a read line (0 or empty removes it)
        Parameters: picking_id - id of the stock.picking
                    line_id    - id of the stock.terminal.line
                    qty        - new quantity
        Return: Redirect to the document page
        """
        picking = self._picking(picking_id)
        line = self._browse("stock.terminal.line", line_id)
        return self._run(
            lambda: picking.stl_set_line_qty(line, _qty(qty, 0.0)),
            self._doc_url(picking),
        )

    @http.route(
        f"{BASE}/doc/<int:picking_id>/riserva",
        type="http",
        auth="public",
        methods=["POST"],
        sitemap=False,
    )
    @_terminal_page
    def document_reserve(self, picking_id, **kw):
        """
        Summary: "Check availability" button: ask Odoo to reserve the document again
        Parameters: picking_id - id of the stock.picking
        Return: Redirect to the document page
        """
        picking = self._picking(picking_id)
        return self._run(picking.action_assign, self._doc_url(picking))

    @http.route(
        f"{BASE}/doc/<int:picking_id>/annulla",
        type="http",
        auth="public",
        methods=["POST"],
        sitemap=False,
    )
    @_terminal_page
    def document_cancel(self, picking_id, **kw):
        """
        Summary: Cancel a terminal transfer not validated yet, deleting it. Any other
                 document gives NotFound (404)
        Parameters: picking_id - id of the stock.picking
        Return: Redirect to the new transfer page
        """
        picking = self._picking(picking_id)
        if not picking.stl_direct or picking.state != "draft":
            raise NotFound()

        def action():
            """
            Summary: Delete the transfer and confirm it
            """
            picking.unlink()
            self._flash(_("Transfer cancelled"))

        return self._run(action, f"{BASE}/trasferimento")

    @http.route(
        f"{BASE}/doc/<int:picking_id>/valida",
        type="http",
        auth="public",
        methods=["POST"],
        sitemap=False,
    )
    @_terminal_page
    def document_validate(self, picking_id, backorder=None, **kw):
        """
        Summary: "Validate" button and the choices of the missing units dialog
        Parameters: picking_id - id of the stock.picking
                    backorder  - "1" keep the rest open, "0" no backorder, empty
                                 not chosen yet
        Return: Redirect, see _validate_flow
        """
        picking = self._picking(picking_id)
        return self._validate_flow(picking, backorder)

    @http.route(
        f"{BASE}/doc/<int:picking_id>/verifica",
        type="http",
        auth="public",
        methods=["POST"],
        sitemap=False,
    )
    @_terminal_page
    def document_check(
        self, picking_id, line_ids=None, counted=None, confirm=None, **kw
    ):
        """
        Summary: Answer of the stock check dialog, then go on with the validation
        Parameters: picking_id - id of the stock.picking
                    line_ids   - ids of the checked lines, comma separated
                    counted    - units counted by the operator
                    confirm    - set when the operator confirms the expected quantity
        Return: Redirect, see _validate_flow; back to the dialog on errors
        """
        picking = self._picking(picking_id)

        # Only lines of this document: the ids come from the page
        ids = [int(i) for i in (line_ids or "").split(",") if i.isdigit()]
        lines = (
            request.env["stock.terminal.line"]
            .browse(ids)
            .exists()
            .filtered(lambda tl: tl.picking_id == picking)
        )
        back = self._doc_url(picking, "verifica")

        # Either confirm or a count is needed
        if not confirm and counted in (None, ""):
            return self._fail(_("Enter how many units you counted."), back)

        # Record the check, then the next check or the validation
        ok, _result = self._try(
            lambda: picking.stl_confirm_check(lines, None if confirm else _qty(counted))
        )
        if not ok:
            return request.redirect(back)
        return self._validate_flow(picking, kw.get("backorder"))

    def _validate_flow(self, picking, backorder):
        """
        Summary: Steps of the validation: stock checks first, then the backorder choice
                 if units are missing, then the validation itself. Each step sends the
                 operator to its dialog, and the dialog comes back here
        Parameters: picking   - stock.picking record
                    backorder - "1" keep the rest open, "0" no backorder, None or ""
                                not chosen yet
        Return: Redirect to the next dialog, back to the document on errors, or to
                the list after the validation
        """
        back = self._doc_url(picking)

        # Reservation redone from a computer: the reads can no longer be matched
        unlinked = picking._stl_unlinked_lines()
        if unlinked:
            # Their units can no longer be matched to the document: clear them,
            # the operator reads the units again.
            unlinked.unlink()
            return self._fail(picking._stl_unlinked_message(), back)

        # Stock checks still to do, then the choice about the missing units
        if picking.stl_next_check():
            return request.redirect(self._doc_url(picking, "verifica"))
        if backorder in (None, "") and picking.stl_missing():
            return request.redirect(self._doc_url(picking, "mancanti"))

        # Validation
        ok, _result = self._try(
            lambda: picking.stl_validate(backorder=backorder != "0")
        )
        if not ok:
            return request.redirect(back)
        self._flash(_("%s validated", picking.name))
        self._clear_cursor(picking)

        # Back to where the operator started: new transfer or the document list
        if picking.stl_direct:
            return request.redirect(f"{BASE}/trasferimento")
        return request.redirect(f"{BASE}/documenti/{self._doc_kind(picking)}")
