import logging

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .common import (
    CHANGE_REQUEST_STATUSES,
    MES_STATUSES,
)

_logger = logging.getLogger(__name__)

# Mirrors App\Enums\ChangeRequestType in OpenMES.
CHANGE_REQUEST_TYPES = [("CHANGE", "Change"), ("CANCEL", "Cancellation")]


class OpenmesWorkOrder(models.Model):
    _name = "openmes.work.order"
    _description = "OpenMES Work Order"
    # The features are mixins, one file each. The order keeps their overrides
    # chained as when they were extensions built one after the other: the
    # first one listed runs first.
    _inherit = [
        "openmes.work.order.cancellation.mixin",
        "openmes.work.order.settlement.mixin",
        "openmes.work.order.attention.mixin",
        "openmes.work.order.finish.mixin",
        "openmes.work.order.pull.mixin",
        "openmes.work.order.send.mixin",
        "mail.thread",
    ]
    _order = "id desc"

    name = fields.Char(
        "OpenMES Order No.",
        required=True,
        readonly=True,
        index=True,
        copy=False,
        help="order_no of the work order in OpenMES. Unique and stable, so a "
        "repeated send never creates a duplicate.",
    )
    source_type = fields.Selection(
        [("sale_line", "Sale Order Line"), ("production", "Manufacturing Order")],
        "Source",
        required=True,
        default="sale_line",
        readonly=True,
        index=True,
        help="What the work order was created from: a confirmed sale order line or "
        "a confirmed manufacturing order.",
    )
    sale_order_id = fields.Many2one(
        "sale.order", readonly=True, index=True, ondelete="cascade"
    )
    sale_line_id = fields.Many2one(
        "sale.order.line", readonly=True, ondelete="set null"
    )
    production_id = fields.Many2one(
        "mrp.production",
        "Manufacturing Order",
        readonly=True,
        index=True,
        ondelete="cascade",
        copy=False,
    )
    production_lot_name = fields.Char(
        "Finished Product Lot",
        related="production_id.lot_producing_id.name",
        help=(
            "Lot of the finished product on the manufacturing order. Odoo creates it "
            "when it closes the order after OpenMES, unless one was set by hand."
        ),
    )
    production_state = fields.Selection(
        related="production_id.state",
        string="Manufacturing Order Status",
        help="Status of the manufacturing order in Odoo.",
    )
    origin_sale_order_id = fields.Many2one(
        "sale.order",
        "Customer Sale Order",
        readonly=True,
        index=True,
        ondelete="set null",
        help="The sale order the manufacturing order was made for, if any.",
    )
    source_name = fields.Char(
        "Source Document", compute="_compute_source_name", compute_sudo=True
    )
    company_id = fields.Many2one(
        "res.company",
        compute="_compute_company_id",
        store=True,
        index=True,
        compute_sudo=True,
    )
    partner_id = fields.Many2one(
        "res.partner",
        "Customer",
        compute="_compute_partner_id",
        store=True,
        index=True,
        compute_sudo=True,
    )
    product_id = fields.Many2one("product.product", required=True, readonly=True)
    product_uom_id = fields.Many2one(
        related="product_id.uom_id", string="Unit of Measure"
    )
    line_code = fields.Char(
        "OpenMES Line Code",
        tracking=True,
        help="Code of the OpenMES production line the order is planned on.",
    )
    planned_qty = fields.Float(
        "Planned Quantity",
        digits="Product Unit of Measure",
        readonly=True,
        tracking=True,
        help="The quantity Odoo asks for. While a change request is open it can "
        "differ from the quantity OpenMES is producing.",
    )
    mes_planned_qty = fields.Float(
        "Planned in OpenMES",
        digits="Product Unit of Measure",
        readonly=True,
        help="The quantity OpenMES is currently planned to produce.",
    )
    produced_qty = fields.Float(
        "Produced Quantity", digits="Product Unit of Measure", readonly=True
    )
    state = fields.Selection(
        [
            ("to_send", "To Send"),
            ("sent", "Sent"),
            ("error", "Error"),
            ("cancelled", "Cancelled"),
        ],
        default="to_send",
        required=True,
        readonly=True,
        index=True,
        tracking=True,
    )
    mes_status = fields.Selection(
        MES_STATUSES, "OpenMES Status", readonly=True, tracking=True
    )
    mes_id = fields.Integer("OpenMES ID", readonly=True, copy=False)
    pending_cancel = fields.Boolean(
        "Cancellation to Send",
        readonly=True,
        copy=False,
        help=(
            "The source document was cancelled; the cancellation is waiting to be sent "
            "to OpenMES."
        ),
    )
    change_request_id = fields.Integer(
        "OpenMES Change Request", readonly=True, copy=False
    )
    change_request_type = fields.Selection(
        CHANGE_REQUEST_TYPES, readonly=True, copy=False
    )
    change_request_status = fields.Selection(
        CHANGE_REQUEST_STATUSES,
        readonly=True,
        copy=False,
        tracking=True,
    )
    sent_date = fields.Datetime(readonly=True)
    completed_at = fields.Datetime(readonly=True)
    mes_updated_at = fields.Datetime(
        "Last Change in OpenMES",
        readonly=True,
        copy=False,
        help="updated_at of the newest OpenMES state applied. An older state (a late "
        "webhook or a re-read) never overwrites a newer one.",
    )
    attempt_count = fields.Integer(readonly=True)
    last_error = fields.Text(readonly=True)

    qty_discrepancy = fields.Selection(
        [
            ("plan", "OpenMES plans a different quantity"),
            ("production", "OpenMES produced a different quantity"),
        ],
        "Quantity Difference",
        # Computed in openmes_work_order_attention.py
        compute="_compute_qty_discrepancy",
        store=True,
        index=True,
        help=(
            "Set when OpenMES plans a different quantity than Odoo once no change "
            "request is open any more, or when OpenMES finished with a different "
            "quantity than planned in Odoo."
        ),
    )

    _sql_constraints = [
        ("name_unique", "unique(name)", "An OpenMES order number must be unique."),
    ]

    @api.depends("sale_order_id.company_id", "production_id.company_id")
    def _compute_company_id(self):
        """
        Summary: Company of the work order: that of its sale order or manufacturing
                 order
        """
        for record in self:
            record.company_id = (
                record.sale_order_id.company_id or record.production_id.company_id
            )

    @api.depends("sale_order_id.partner_id", "origin_sale_order_id.partner_id")
    def _compute_partner_id(self):
        """
        Summary: Customer of the work order: that of its sale order, or of the sale
                 order its manufacturing order was made for
        """
        for record in self:
            record.partner_id = (
                record.sale_order_id or record.origin_sale_order_id
            ).partner_id

    @api.depends("sale_order_id.name", "production_id.name")
    def _compute_source_name(self):
        """
        Summary: Name of the source document
        """
        for record in self:
            record.source_name = (
                record.sale_order_id or record.production_id
            ).name or False

    @api.constrains("source_type", "sale_order_id", "production_id")
    def _check_source(self):
        """
        Summary: A work order has exactly the source of its type: a sale order for sale
                 lines, a manufacturing order for production; raise ValidationError
                 otherwise
        """
        for record in self:
            if record.source_type == "production":
                valid = record.production_id and not record.sale_order_id
            else:
                valid = record.sale_order_id and not record.production_id
            if not valid:
                raise ValidationError(
                    _(
                        "An OpenMES work order needs exactly one source: a sale order "
                        "or a manufacturing order."
                    )
                )

    @api.constrains("line_code")
    def _check_line_code(self):
        """
        Summary: The line code has at most 100 characters and no surrounding spaces;
                 raise ValidationError otherwise
        """
        for record in self:
            code = record.line_code
            if code and (len(code) > 100 or code != code.strip()):
                raise ValidationError(
                    _(
                        "The OpenMES line code must be at most 100 characters, without "
                        "leading or trailing spaces."
                    )
                )

    # ── Actions ──────────────────────────────────────────────────────────────

    def action_send(self):
        """
        Summary: Send the work orders and their cancellations now, attempts reset
        Return: Dict of the notification: sent, failed or retried shortly
        """
        self.check_access("write")
        self.write({"attempt_count": 0})
        busy = self._openmes_send()
        busy |= self._openmes_send_cancellations()
        failed = (
            self.filtered(
                lambda r: r.state == "error" or (r.pending_cancel and r.last_error)
            )
            - busy
        )
        if busy:
            return self._notify(
                _(
                    "%(count)s work order(s) are being updated right now; they are "
                    "sent again within a minute.",
                    count=len(busy),
                ),
                "warning",
            )
        if failed:
            return self._notify(
                _(
                    "%(count)s work order(s) could not be sent. See the error on each "
                    "order.",
                    count=len(failed),
                ),
                "warning",
            )
        return self._notify(_("Work orders sent to OpenMES."), "success")

    def action_cancel(self):
        """
        Summary: Cancel the work orders that never reached OpenMES
        """
        self.check_access("write")
        self.filtered(lambda r: r.state in ("to_send", "error") and not r.mes_id).write(
            {"state": "cancelled"}
        )

    def action_reset_to_send(self):
        """
        Summary: Queue failed or cancelled work orders again (not those whose
                 cancellation is pending)
        """
        self.check_access("write")
        self.filtered(
            lambda r: r.state in ("error", "cancelled") and not r.pending_cancel
        ).write({"state": "to_send", "attempt_count": 0, "last_error": False})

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
                # Reload the open form/list so the new state shows at once.
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    def _openmes_by_company(self):
        """
        Summary: ``[(company, records)]``: each company talks to its own OpenMES.
        Return: List of tuples (res.company, openmes.work.order)
        """
        groups = {}
        for record in self:
            groups.setdefault(record.company_id or self.env.company, []).append(
                record.id
            )
        return [(company, self.browse(ids)) for company, ids in groups.items()]

    def _source_document(self):
        """
        Summary: The record the work order comes from: its sale order or manufacturing
                 order.
        Return: sale.order or mrp.production
        """
        self.ensure_one()
        return self.sale_order_id or self.production_id

    def _post_on_source(self, body):
        # Users who send work orders do not necessarily have access to the
        # source document (e.g. a sales manager and an MO); the author stays theirs.
        """
        Summary: Post a note on the source document of each work order (sudo: users who
                 send work orders may not have access to it)
        Parameters: body - text of the note
        """
        for record in self:
            record._source_document().sudo().message_post(body=body)
