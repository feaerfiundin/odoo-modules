from odoo import _, api, fields, models
from odoo.tools import float_compare

from .openmes_client import DEFAULT_ORDER_PREFIX, SOURCE_MANUFACTURING


class MrpProduction(models.Model):
    _name = "mrp.production"
    # The OpenMES features are mixins, one file each, listed before the core
    # model: their overrides run before it, the first one listed first.
    _inherit = [
        "openmes.mrp.production.cost.mixin",
        "openmes.mrp.production.cancellation.mixin",
        "openmes.mrp.production.lifecycle.mixin",
        "mrp.production",
    ]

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
