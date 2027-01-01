"""Stock documents booked as done stock moves."""

import logging

from odoo import _, api, models
from odoo.exceptions import RedirectWarning, UserError

from .openmes_stock_document_common import (
    MOVE_REFERENCE,
    OUTGOING_TYPES,
    UNBOOKED_STATES,
)

_logger = logging.getLogger(__name__)


class OpenmesStockDocumentBookMixin(models.AbstractModel):
    _name = "openmes.stock.document.book.mixin"
    _description = "OpenMES Stock Document - Booking"

    # ── Booking ──────────────────────────────────────────────────────────────

    def _openmes_book(self):
        """
        Summary: Book every pending document of ``self``. Never raises: a problem is
                 stored on the document and the others carry on.
        """
        for record in self.filtered(lambda r: r.state in UNBOOKED_STATES):
            error = None
            try:
                with self.env.cr.savepoint():
                    record._openmes_book_one()
            except (UserError, RedirectWarning) as exc:
                error = str(exc)
            except Exception:
                _logger.exception(
                    "Booking OpenMES stock document %s failed", record.mes_id
                )
                error = _("Unexpected error; see the server log.")
            if error:
                self.env.invalidate_all()
                record.write({"state": "error", "error_message": error})

    def _openmes_book_one(self):
        """
        Summary: Book one document. A document of a manufacturing order is booked by the
                 MO itself when it is done (waiting until then). Any other becomes done
                 stock moves between the warehouse stock and the production location.
                 Raise UserError for an unknown type or warehouse, no lines, or moves
                 that cannot be completed
        """
        self.ensure_one()
        work_order = self.work_order_id
        if not work_order and self.work_order_no:
            work_order = (
                self.env["openmes.work.order"]
                .sudo()
                .search(
                    [
                        ("name", "=", self.work_order_no),
                        ("company_id", "=", self.company_id.id),
                    ],
                    limit=1,
                )
            )
        production = work_order.production_id
        # By source, not by the current mode: an MO consumes its components and
        # receives its product when it is marked as done, so booking the
        # OpenMES document as well would count it twice.
        if production and production.state != "cancel":
            vals = {"work_order_id": work_order.id, "production_id": production.id}
            if production.state == "done":
                vals.update(
                    state="booked",
                    handling="production",
                    erp_reference=production.name,
                    error_message=False,
                )
            else:
                vals.update(
                    state="waiting_production",
                    error_message=_(
                        "Waiting for manufacturing order %s to be marked as done; it "
                        "books this "
                        "consumption itself.",
                        production.name,
                    ),
                )
            self.write(vals)
            return

        if not self.document_type:
            raise UserError(
                _("Unknown OpenMES document type “%s”.", self.mes_type or "")
            )
        warehouse = self._openmes_find_warehouse(
            [self.warehouse_code, self.warehouse_erp_code], self.company_id
        )
        codes = " / ".join(
            c for c in (self.warehouse_code, self.warehouse_erp_code) if c
        )
        if not warehouse:
            raise UserError(
                _(
                    "Unknown OpenMES warehouse “%s”: set it as the OpenMES Warehouse "
                    "Code of an Odoo warehouse.",
                    codes,
                )
            )
        if len(warehouse) > 1:
            raise UserError(
                _("Several Odoo warehouses have the OpenMES code “%s”.", codes)
            )
        if not self.line_ids:
            raise UserError(_("The document has no lines."))

        company = warehouse.company_id
        stock_location = warehouse.lot_stock_id
        reference = MOVE_REFERENCE % self.name
        move_vals = []
        for line in self.line_ids:
            product, lot, qty = line._openmes_resolve(company)
            production_location = self._openmes_production_location(product, company)
            if self.document_type in OUTGOING_TYPES:
                source, destination = stock_location, production_location
            else:
                source, destination = production_location, stock_location
            line.product_id = product
            move_vals.append(
                {
                    "name": reference,
                    "origin": self.name,
                    "product_id": product.id,
                    "product_uom": product.uom_id.id,
                    "product_uom_qty": qty,
                    "location_id": source.id,
                    "location_dest_id": destination.id,
                    "company_id": company.id,
                    "openmes_stock_document_id": self.id,
                    "picked": True,
                    "move_line_ids": [
                        (
                            0,
                            0,
                            {
                                "product_id": product.id,
                                "product_uom_id": product.uom_id.id,
                                "quantity": qty,
                                "location_id": source.id,
                                "location_dest_id": destination.id,
                                "lot_id": lot.id,
                                "company_id": company.id,
                            },
                        )
                    ],
                }
            )
        moves = self.env["stock.move"].sudo().with_company(company).create(move_vals)
        moves._action_done()
        not_done = moves.filtered(lambda m: m.state != "done")
        if not_done:
            raise UserError(_("Odoo could not complete the stock moves."))
        if self.document_type not in OUTGOING_TYPES:
            # What a validated receipt does in Odoo (stock.picking
            # _action_done): reserve the waiting moves the new stock can
            # cover, e.g. the delivery of the sale order this receipt was made
            # for. These moves have no picking, so Odoo would not do it here.
            # Honours stock.picking_no_auto_reserve like Odoo does.
            moves._trigger_assign()
        self.write(
            {
                "warehouse_id": warehouse.id,
                "state": "booked",
                "handling": "moves",
                "erp_reference": moves[0].reference,
                "error_message": False,
            }
        )

    @api.model
    def _openmes_production_location(self, product, company):
        """
        Summary: Production location of a product in a company: its own, otherwise one
                 of the company; raise UserError when there is none
        Parameters: product - product.product
                    company - res.company
        Return: stock.location
        """
        location = product.with_company(company).property_stock_production
        if location and location.company_id in (company, self.env["res.company"]):
            return location
        location = (
            self.env["stock.location"]
            .sudo()
            .search(
                [
                    ("usage", "=", "production"),
                    ("company_id", "in", [company.id, False]),
                ],
                limit=1,
            )
        )
        if not location:
            raise UserError(_("Company %s has no production location.", company.name))
        return location
