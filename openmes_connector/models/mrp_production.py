from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

from .openmes_client import DEFAULT_ORDER_PREFIX, SOURCE_MANUFACTURING
from .openmes_work_order import MES_TERMINAL_STATUSES

# MO fields whose change is sent to OpenMES (as planned_qty / due_date).
TRACKED_FIELDS = {
    "product_qty",
    "product_uom_id",
    "date_deadline",
    "date_start",
    "date_finished",
}


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    openmes_work_order_ids = fields.One2many(
        "openmes.work.order", "production_id", string="OpenMES Work Orders"
    )
    openmes_work_order_count = fields.Integer(
        compute="_compute_openmes_work_order_count", compute_sudo=True
    )

    @api.depends("openmes_work_order_ids")
    def _compute_openmes_work_order_count(self):
        """
        Summary: Number of OpenMES work orders of each manufacturing order
        """
        for production in self:
            production.openmes_work_order_count = len(production.openmes_work_order_ids)

    def action_view_openmes_work_orders(self):
        """
        Summary: Smart button: the OpenMES work orders of the manufacturing order
        Return: Dict of the window action
        """
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "openmes_connector.action_openmes_work_order"
        )
        action["domain"] = [("production_id", "=", self.id)]
        action["context"] = {"create": False}
        return action

    # ── Hooks ────────────────────────────────────────────────────────────────

    def action_confirm(self):
        # Also the entry point of MOs created by procurement (MTO, reordering rules).
        """
        Summary: Confirm, then create the OpenMES work orders
        Return: The result of the core method
        """
        res = super().action_confirm()
        self._openmes_create_work_orders()
        return res

    def _split_productions(
        self, amounts=False, cancel_remaining_qty=False, set_consumed_qty=False
    ):
        # Backorders (also the one after OpenMES produced less) and manual
        # splits are created without action_confirm.
        """
        Summary: Split, then give a work order to the new MOs (backorders and manual
                 splits are created without action_confirm) of an original that is
                 itself in OpenMES
        Parameters: amounts              - passed to the core method
                    cancel_remaining_qty - passed to the core method
                    set_consumed_qty     - passed to the core method
        Return: The mrp.production of the core method
        """
        productions = super()._split_productions(
            amounts=amounts,
            cancel_remaining_qty=cancel_remaining_qty,
            set_consumed_qty=set_consumed_qty,
        )
        # Result order: [orig_1, backorder_1a, …, orig_2, backorder_2a, …]. Only
        # the new MOs of an original that is itself in OpenMES get a work order:
        # an MO made before switching to this mode stays out of OpenMES, and so
        # do its backorders.
        new_productions = self.browse()
        in_openmes = False
        for production in productions:
            if production in self:
                in_openmes = bool(
                    production.sudo().openmes_work_order_ids.filtered(
                        lambda w: w.state != "cancelled"
                    )
                )
            elif in_openmes:
                new_productions |= production
        new_productions._openmes_create_work_orders()
        return productions

    @api.ondelete(at_uninstall=False)
    def _unlink_except_openmes_work_order(self):
        # Deleting would cascade to the work orders and lose a cancellation
        # that has not reached OpenMES yet, while OpenMES keeps producing.
        """
        Summary: MOs whose work orders are still open in OpenMES (or wait for their
                 cancellation) cannot be deleted: deleting would cascade to the work
                 orders and lose a cancellation not sent yet. Raise UserError
        """
        live = self.sudo().openmes_work_order_ids.filtered(
            lambda w: w.pending_cancel
            or (
                w.state != "cancelled"
                and w.mes_id
                and w.mes_status not in MES_TERMINAL_STATUSES
            )
        )
        if live:
            raise UserError(
                _(
                    "Manufacturing orders with OpenMES work orders that are still open "
                    "in OpenMES "
                    "cannot be deleted: %(orders)s. Wait until OpenMES confirms the "
                    "cancellation.",
                    orders=", ".join(live.mapped("name")),
                )
            )

    def button_mark_done(self):
        """
        Summary: Mark done; a "could not close" error of the finished work orders of the
                 closed MOs is cleared
        Return: The result of the core method
        """
        res = super().button_mark_done()
        # Closed (by OpenMES or by hand, e.g. a serial-tracked product): a
        # "could not close" error of its finished work orders is obsolete.
        stale = (
            self.filtered(lambda p: p.state == "done")
            .sudo()
            .openmes_work_order_ids.filtered(
                lambda w: w.mes_status == "DONE" and w.state == "sent" and w.last_error
            )
        )
        if stale:
            stale.last_error = False
        return res

    def _action_cancel(self):
        """
        Summary: Cancel, and queue the cancellation of the work orders in OpenMES
        Return: The result of the core method
        """
        res = super()._action_cancel()
        self.sudo().openmes_work_order_ids._openmes_queue_cancellation()
        return res

    def write(self, vals):
        """
        Summary: Write; MOs whose quantity or due date changed are sent again
        Parameters: vals - values to write
        Return: The result of the core method
        """
        before = self._openmes_snapshots() if TRACKED_FIELDS & set(vals) else {}
        res = super().write(vals)
        self._openmes_resend_changed(before)
        return res

    # ── Helpers ──────────────────────────────────────────────────────────────

    def _openmes_planned_qty(self):
        """
        Summary: Quantity of the MO in the product's unit of measure
        Return: Float
        """
        self.ensure_one()
        return self.product_uom_id._compute_quantity(
            self.product_qty, self.product_id.uom_id, round=False
        )

    def _openmes_due_date(self):
        """
        Summary: Due date sent to OpenMES: deadline, otherwise the planned end
        Return: Date, or False
        """
        self.ensure_one()
        due = self.date_deadline or self.date_finished
        return due.date() if due else False

    def _openmes_snapshot(self):
        """
        Summary: What OpenMES receives of the MO
        Return: Tuple (planned qty, due date)
        """
        return self._openmes_planned_qty(), self._openmes_due_date()

    def _openmes_snapshots(self):
        """
        Summary: Snapshots of the MOs that have work orders
        Return: Dict id -> (planned qty, due date)
        """
        return {
            p.id: p._openmes_snapshot()
            for p in self.sudo().filtered("openmes_work_order_ids")
        }

    def _openmes_resend_changed(self, before):
        """
        Summary: Queue a resend for the MOs whose quantity or due date changed since
                 before (not for done or cancelled MOs)
        Parameters: before - dict id -> (planned qty, due date)
        """
        for production in self.sudo().browse(list(before)):
            if production.state in ("done", "cancel"):
                continue
            old_qty, old_due = before[production.id]
            new_qty, new_due = production._openmes_snapshot()
            rounding = production.product_id.uom_id.rounding
            if (
                float_compare(old_qty, new_qty, precision_rounding=rounding)
                or old_due != new_due
            ):
                production.openmes_work_order_ids._openmes_request_update(
                    {"planned_qty": new_qty}
                )

    def _openmes_origin_sale_line(self):
        """
        Summary: The sale order line this MO was made for (MTO), if any
        Return: sale.order.line
        """
        self.ensure_one()
        production = self.sudo()
        line = production.move_dest_ids.sale_line_id[:1]
        if not line and "sale_line_id" in production._fields:
            line = production.sale_line_id
        return line

    def _openmes_origin_sale_order(self):
        """
        Summary: The sale order this MO was made for, if any
        Return: sale.order
        """
        self.ensure_one()
        production = self.sudo()
        order = (
            production._openmes_origin_sale_line().order_id
            or production.procurement_group_id.sale_id
        )
        if not order and production.origin:
            # Last resort: "origin" is free text ("S00012", "S1, S2", an orderpoint…),
            # so only an exact match counts.
            order = (
                self.env["sale.order"]
                .sudo()
                .search(
                    [
                        ("name", "=", production.origin),
                        ("company_id", "=", production.company_id.id),
                    ],
                    limit=1,
                )
            )
        return order[:1]

    def _openmes_create_work_orders(self):
        """
        Summary: Create the OpenMES work orders of these MOs, each company with its own
                 settings; they are sent after the transaction commits (cron triggered)
        """
        vals_list = []
        names = set()
        for company, productions in self.grouped("company_id").items():
            vals_list += productions._openmes_work_order_vals(company.sudo(), names)
        if vals_list:
            self.env["openmes.work.order"].sudo().create(vals_list)
            # Send after this transaction commits, not during the confirmation.
            self.env.ref("openmes_connector.ir_cron_openmes_send").sudo()._trigger()

    def _openmes_work_order_vals(self, company, names):
        """
        Summary: Values of the work orders to create for the MOs of a company: confirmed
                 or running MOs of products manufactured in OpenMES, with a positive
                 quantity and no work order yet. None when the company does not use
                 manufacturing orders as the source
        Parameters: company - res.company (sudo)
                    names   - names already used in this batch, filled in place
        Return: List of dicts
        """
        if (
            not company.openmes_enabled
            or company.openmes_order_source != SOURCE_MANUFACTURING
        ):
            return []
        prefix = company.openmes_order_prefix or DEFAULT_ORDER_PREFIX
        # MRP users confirm MOs but only read OpenMES work orders.
        WorkOrder = self.env["openmes.work.order"].sudo()
        productions = self.sudo()
        existing = WorkOrder.search(
            [("production_id", "in", productions.ids)]
        ).production_id

        vals_list = []
        for production in productions:
            product = production.product_id
            if (
                production in existing
                or production.state not in ("confirmed", "progress", "to_close")
                or not product.product_tmpl_id.openmes_manufacture
                or float_compare(
                    production.product_qty,
                    0.0,
                    precision_rounding=production.product_uom_id.rounding,
                )
                <= 0
            ):
                continue
            line = production._openmes_origin_sale_line()
            if line and WorkOrder.search_count(
                [("sale_line_id", "=", line.id), ("state", "!=", "cancelled")]
            ):
                # Made in "sale order lines" mode before the switch: already in OpenMES.
                production.message_post(
                    body=_(
                        "No OpenMES work order was created: sale order line %(line)s "
                        "already has one.",
                        line=line.display_name,
                    )
                )
                continue
            name = f"{prefix}-{production.name.replace('/', '-')}"[:100]
            if name in names or WorkOrder.search_count([("name", "=", name)]):
                suffix = f"-{production.id}"
                name = name[: 100 - len(suffix)] + suffix
            names.add(name)
            vals_list.append(
                {
                    "name": name,
                    "source_type": "production",
                    "production_id": production.id,
                    "origin_sale_order_id": production._openmes_origin_sale_order().id,
                    "product_id": product.id,
                    "line_code": product.product_tmpl_id._openmes_line_code_for(
                        company
                    ),
                    "planned_qty": production._openmes_planned_qty(),
                }
            )
        return vals_list
