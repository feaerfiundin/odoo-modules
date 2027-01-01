"""Stock documents posted in OpenMES, booked as stock moves in Odoo.

OpenMES posts a material issue for what a work order consumed and a product
receipt for what it produced (plus the reverse types). Odoo is the source of
truth for stock and pushes a snapshot that replaces the OpenMES balance, so
every posted document must be booked in Odoo before that snapshot goes out —
otherwise the consumption reported by OpenMES disappears.

Flow: fetch the ``unsynced_only`` backlog (every page first), book each new
document as done stock moves (one document = one set of moves with the
reference ``OpenMES <document_no>``), then acknowledge it with that
reference. The OpenMES document id is unique here, so a document is never
booked twice; a failed acknowledgement is only re-sent.
"""

import logging

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_compare, float_round

from .common import in_user_lang
from .openmes_client import OpenmesApiError
from .openmes_stock_document_common import (
    DOCUMENT_TYPES,
    MANAGER_GROUPS,
    NOT_BOOKED_REFERENCE,
    UNBOOKED_STATES,
    units_match,
    uom_names,
)

_logger = logging.getLogger(__name__)


class OpenmesStockDocument(models.Model):
    _name = "openmes.stock.document"
    _description = "OpenMES Stock Document"
    # Features in mixins, one file each (see their module docstring).
    _inherit = [
        "openmes.stock.document.fetch.mixin",
        "openmes.stock.document.book.mixin",
        "openmes.stock.document.sync.mixin",
    ]
    _order = "posted_at desc, id desc"

    name = fields.Char("Document No.", required=True, readonly=True, index=True)
    mes_id = fields.Integer(
        "OpenMES ID", required=True, readonly=True, index=True, copy=False
    )
    document_type = fields.Selection(DOCUMENT_TYPES, "Type", readonly=True)
    mes_type = fields.Char(
        "OpenMES Type",
        readonly=True,
        help="The document type exactly as OpenMES sent it.",
    )
    direction = fields.Selection([("in", "In"), ("out", "Out")], readonly=True)
    posted_at = fields.Datetime("Posted", readonly=True)
    warehouse_code = fields.Char("OpenMES Warehouse", readonly=True)
    warehouse_erp_code = fields.Char("OpenMES Warehouse ERP Code", readonly=True)
    warehouse_id = fields.Many2one(
        "stock.warehouse", "Warehouse", readonly=True, index=True
    )
    company_id = fields.Many2one(
        "res.company",
        "Company",
        required=True,
        readonly=True,
        index=True,
        default=lambda self: self.env.company,
        help="The company whose OpenMES instance sent the document.",
    )
    work_order_no = fields.Char("OpenMES Work Order", readonly=True, index=True)
    work_order_id = fields.Many2one(
        "openmes.work.order", readonly=True, ondelete="set null"
    )
    production_id = fields.Many2one(
        "mrp.production", "Manufacturing Order", readonly=True, ondelete="set null"
    )
    state = fields.Selection(
        [
            ("pending", "Pending"),
            ("waiting_production", "Waiting for MO"),
            ("error", "Error"),
            ("booked", "Booked"),
            ("acked", "Acknowledged"),
        ],
        default="pending",
        required=True,
        readonly=True,
        index=True,
        help=(
            "Booked: the stock moves are done in Odoo, the acknowledgement to OpenMES "
            "is still to be sent. Acknowledged: OpenMES knows the document is booked."
        ),
    )
    handling = fields.Selection(
        [
            ("moves", "Stock moves"),
            ("production", "Manufacturing order"),
            ("manual", "Not booked"),
            ("external", "Acknowledged outside Odoo"),
        ],
        readonly=True,
        help="Stock moves: booked by this module. Manufacturing order: the MO already "
        "consumed the components and received the product, so nothing was booked "
        "twice. Not booked: acknowledged by a user without booking. Acknowledged "
        "outside Odoo: the document left the OpenMES backlog before Odoo booked it.",
    )
    move_ids = fields.One2many(
        "stock.move", "openmes_stock_document_id", "Stock Moves", readonly=True
    )
    line_ids = fields.One2many(
        "openmes.stock.document.line", "document_id", "Lines", readonly=True
    )
    erp_reference = fields.Char(
        "Odoo Reference",
        readonly=True,
        help="Sent to OpenMES with the acknowledgement.",
    )
    error_message = fields.Text("Booking Error", readonly=True)
    ack_error = fields.Text("Acknowledgement Error", readonly=True)
    attempt_count = fields.Integer("Acknowledgement Attempts", readonly=True)
    acked_at = fields.Datetime("Acknowledged On", readonly=True)

    _sql_constraints = [
        # Same name as before: ids are unique within one OpenMES instance only.
        (
            "mes_id_unique",
            "unique(mes_id, company_id)",
            "An OpenMES stock document can only be imported once per company.",
        ),
    ]

    @api.ondelete(at_uninstall=False)
    def _unlink_except_booked(self):
        """
        Summary: A booked document still on the OpenMES backlog would be imported and
                 booked again by the next run; an acknowledged one too, if OpenMES ever
                 returns it. Its record is what keeps it from being booked twice.
        """
        booked = self.filtered(lambda r: r.state in ("booked", "acked"))
        if booked:
            raise UserError(
                _(
                    "Stock document %s is booked or acknowledged and cannot be "
                    "deleted: the record "
                    "is what keeps OpenMES from having it booked in Odoo a second "
                    "time.",
                    booked[0].name,
                )
            )

    # ── Actions ──────────────────────────────────────────────────────────────

    def _openmes_check_manager(self):
        """
        Summary: The model is read-only for everyone but admins (its fields drive the
                 snapshot block); the two actions below check the manager groups here
                 and then work as superuser. Raise AccessError for other users,
                 UserError when another run is booking
        """
        self.check_access("read")
        if not any(self.env.user.has_group(group) for group in MANAGER_GROUPS):
            raise AccessError(
                _(
                    "Only inventory or manufacturing managers can book or acknowledge "
                    "OpenMES stock documents."
                )
            )
        if not self._openmes_try_lock():
            raise UserError(
                _(
                    "Another run is booking the OpenMES stock documents right now; try "
                    "again in a minute."
                )
            )

    def action_retry(self):
        """
        Summary: Book again (after fixing the product, unit, lot…) and resend the ack.
                 An unbooked document is booked only if it is still on the OpenMES
                 backlog: the backlog of its company is read again first, so a document
                 acknowledged in OpenMES in the meantime is never booked here. The
                 acknowledgements are sent by their own cron once this transaction is
                 committed
        Return: Dict of the notification
        """
        self._openmes_check_manager()
        records = self.sudo().filtered(lambda r: r.state != "acked")
        records.write({"attempt_count": 0})
        unbooked = records.filtered(lambda r: r.state in UNBOOKED_STATES)
        to_book, errors = records.browse(), []
        for company, documents in unbooked.grouped("company_id").items():
            still_listed, company_errors = documents.with_company(
                company
            )._openmes_refresh()
            to_book |= still_listed
            errors += company_errors
        to_book._openmes_book()
        if records.filtered(lambda r: r.state == "booked"):
            self._openmes_trigger_acknowledge()
        failed = records.filtered(lambda r: r.state in UNBOOKED_STATES)
        if failed or errors:
            message = _(
                "%(count)s stock document(s) could not be booked. See the message on "
                "each document.",
                count=len(failed),
            )
            return self._notify("\n".join([message] + errors), "warning")
        return self._notify(
            _(
                "Stock documents booked. OpenMES receives the acknowledgements in a "
                "moment."
            ),
            "success",
        )

    def _openmes_refresh(self):
        """
        Summary: Read the OpenMES backlog of ``self.env.company`` again for the unbooked
                 documents in ``self`` (all of that company). Returns ``(documents that
                 may be booked, error messages)``: the ones still on the backlog, with
                 their current lines. The ones gone from it are marked as acknowledged
                 elsewhere. When the backlog cannot be read (or one of its rows cannot),
                 nothing missing from it may be booked and it is left as it is.
        Return: Tuple (openmes.stock.document, list of error messages)
        """
        company = self.env.company
        try:
            fetched, fetch_errors = self.with_company(company)._openmes_fetch()
        except OpenmesApiError as exc:
            return self.browse(), [
                _(
                    "Stock documents of %(company)s could not be read from OpenMES: "
                    "%(error)s",
                    company=company.name,
                    error=exc,
                )
            ]
        listed = self & fetched
        if not fetch_errors:
            (self - fetched)._openmes_mark_external()
        return listed.filtered(lambda r: r.state in UNBOOKED_STATES), list(fetch_errors)

    def _openmes_mark_external(self):
        """
        Summary: Mark the documents as acknowledged in OpenMES before Odoo booked them;
                 nothing was booked in Odoo
        """
        self.write(
            {
                "state": "acked",
                "handling": "external",
                "error_message": _(
                    "Acknowledged in OpenMES before Odoo booked it; nothing was booked "
                    "in Odoo."
                ),
            }
        )

    def action_acknowledge_without_booking(self):
        """
        Summary: Take a document off the OpenMES backlog without booking it in Odoo (for
                 example after booking it by hand); releases the stock snapshot. The
                 decision is committed before the acknowledgement is sent (by its own
                 cron): the document becomes booked with “Not booked” handling, so a
                 failed acknowledgement is only re-sent later, never booked.
        Return: Dict of the notification
        """
        self._openmes_check_manager()
        records = self.sudo().filtered(lambda r: r.state in UNBOOKED_STATES)
        records.write(
            {
                "state": "booked",
                "handling": "manual",
                "erp_reference": NOT_BOOKED_REFERENCE,
                "error_message": False,
                "attempt_count": 0,
            }
        )
        if records:
            self._openmes_trigger_acknowledge()
        return self._notify(
            _(
                "Stock documents taken off the OpenMES backlog without booking. "
                "OpenMES receives the acknowledgements in a moment."
            ),
            "success",
        )

    def _notify(self, message, kind):
        """
        Summary: Notification action
        Parameters: message - text
                    kind    - success, info, warning or danger (sticky unless success)
        Return: Dict of the client action
        """
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "message": message,
                "type": kind,
                "sticky": kind != "success",
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }


class OpenmesStockDocumentLine(models.Model):
    _name = "openmes.stock.document.line"
    _description = "OpenMES Stock Document Line"
    _order = "id"

    document_id = fields.Many2one(
        "openmes.stock.document", required=True, ondelete="cascade", index=True
    )
    material_code = fields.Char(readonly=True)
    product_type_code = fields.Char(readonly=True)
    product_id = fields.Many2one("product.product", "Product", readonly=True)
    lot_number = fields.Char(readonly=True)
    quantity = fields.Float(digits="Product Unit of Measure", readonly=True)
    invalid_quantity = fields.Char(
        readonly=True,
        help="The quantity exactly as OpenMES sent it, when it was not a number.",
    )
    unit_of_measure = fields.Char("Unit", readonly=True)
    notes = fields.Char(readonly=True)

    def _openmes_resolve(self, company):
        """
        Summary: Return ``(product, lot, quantity in the product's unit)`` or raise
                 UserError.
        Parameters: company - res.company of the warehouse
        Return: Tuple (product.product, stock.lot, Float)
        """
        self.ensure_one()
        code = self.material_code or self.product_type_code
        if not code:
            raise UserError(_("A line has no material or product code."))
        products = (
            self.env["product.product"]
            .sudo()
            .search(
                [("default_code", "=", code), ("company_id", "in", [False, company.id])]
            )
        )
        if not products:
            raise UserError(
                _("Unknown product “%s”: no product has this Internal Reference.", code)
            )
        if len(products) > 1:
            raise UserError(
                _("Several products have the Internal Reference “%s”.", code)
            )
        product = products
        if not product.is_storable:
            raise UserError(_("Product “%s” does not track inventory.", code))

        if self.invalid_quantity:
            raise UserError(
                _(
                    "Quantity “%(qty)s” of “%(product)s” is not a number.",
                    qty=self.invalid_quantity,
                    product=code,
                )
            )
        uom = product.uom_id
        if not self.unit_of_measure:
            raise UserError(_("The line of “%s” has no unit of measure.", code))
        if not units_match(self.unit_of_measure, uom_names(uom)):
            raise UserError(
                _(
                    "Unit “%(unit)s” does not match the unit of “%(product)s” "
                    "(%(uom)s); units are not converted.",
                    unit=self.unit_of_measure,
                    product=code,
                    uom=in_user_lang(uom).name,
                )
            )
        qty = float_round(self.quantity, precision_rounding=uom.rounding)
        if float_compare(qty, 0.0, precision_rounding=uom.rounding) <= 0:
            raise UserError(_("Quantity of “%s” must be greater than zero.", code))

        lot = self.env["stock.lot"]
        if product.tracking != "none":
            if not self.lot_number:
                raise UserError(
                    _(
                        "Product “%s” is tracked by lot or serial number, but the "
                        "line has none.",
                        code,
                    )
                )
            if product.tracking == "serial" and float_compare(
                qty, 1.0, precision_rounding=uom.rounding
            ):
                raise UserError(
                    _(
                        "Serial-tracked product “%s” must come with quantity 1 per "
                        "line.",
                        code,
                    )
                )
            Lot = self.env["stock.lot"].sudo().with_company(company)
            lot = Lot.search(
                [
                    ("name", "=", self.lot_number),
                    ("product_id", "=", product.id),
                    ("company_id", "in", [company.id, False]),
                ],
                limit=1,
            ) or Lot.create(
                {
                    "name": self.lot_number,
                    "product_id": product.id,
                    "company_id": company.id,
                }
            )
        return product, lot, qty
