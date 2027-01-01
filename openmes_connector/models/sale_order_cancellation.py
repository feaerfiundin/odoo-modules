"""Sales orders being cancelled (see openmes_cancellation.py)."""

import logging

from markupsafe import Markup

from odoo import _, fields, models
from odoo.exceptions import UserError

from .common import (
    CONFIRMED,
    TODO_ACTIVITY,
)
from .openmes_client import OpenmesApiError

_logger = logging.getLogger(__name__)


class SaleOrderCancellationMixin(models.AbstractModel):
    _name = "openmes.sale.order.cancellation.mixin"
    _description = "OpenMES Sales Order - Cancellation"
    # Its field is tracked in the chatter.
    _inherit = "mail.thread"

    openmes_cancelling = fields.Boolean(
        "Being Cancelled", readonly=True, copy=False, tracking=True
    )

    def _action_cancel(self):
        """
        Summary: Cancel sale orders. Orders of enabled companies are first checked and
                 held (all or none: a failure releases the holds), then cancelled where
                 production has not started
        Return: The result of the core method
        """
        if self.env.su and self.env.context.get(CONFIRMED):
            return super()._action_cancel()
        if any(self.mapped("openmes_cancelling")):
            raise UserError(
                _(
                    "This order is already waiting for OpenMES to confirm its "
                    "cancellation."
                )
            )
        managed = self.filtered(lambda o: o.company_id.sudo().openmes_enabled)
        res = True
        if self - managed:
            res = super(SaleOrderCancellationMixin, self - managed)._action_cancel()
        # Checked before anything: what follows works as superuser and calls OpenMES.
        managed.check_access("write")
        plans = []
        try:
            for order in managed:
                plans.append(order._openmes_prepare_sale_cancel())
        except UserError:
            for plan in plans:
                self.env["openmes.cancellation"]._release(plan["held"])
            raise
        for order, plan in zip(managed, plans, strict=False):
            order._openmes_cancel_sale(plan)
        return res

    def _openmes_prepare_sale_cancel(self):
        """
        Summary: Check production and hold what has not started. Nothing is cancelled
                 yet, so a failure leaves everything as it was.
        Raise UserError when OpenMES cannot be asked
        Return: Dict, the plan (held, unsent, started, productions...)
        """
        self.ensure_one()
        Cancellation = self.env["openmes.cancellation"]
        order = self.sudo()
        line_orders = order.openmes_work_order_ids.filtered(
            lambda w: w.state != "cancelled"
        )
        Production = self.env["mrp.production"].sudo()
        roots = (
            self.env["openmes.work.order"]
            .sudo()
            .search([("origin_sale_order_id", "=", self.id)])
            .production_id
            | order.procurement_group_id.mrp_production_ids
            # Also the MOs OpenMES knows nothing about, found from the deliveries.
            | Production._openmes_producing(order.order_line.move_ids.move_orig_ids)
        )
        productions = (roots | roots._openmes_generated_productions()).filtered(
            lambda p: p.state not in ("cancel", "done")
        )
        held = self.env["openmes.work.order"].sudo()
        unsent, started = held, held
        (line_orders | productions.openmes_work_order_ids)._openmes_lock_for_cancel()
        try:
            for work_order in line_orders:
                result = Cancellation._hold(work_order, only_if_not_started=True)
                if result == "unsent":
                    unsent |= work_order
                elif result == "held":
                    held |= work_order
                elif result == "cancelled":
                    work_order._openmes_mark_cancelled()
                else:
                    started |= work_order
            report, idle = Cancellation._hold_idle(productions)
            held |= idle["held"]
            unsent |= idle["unsent"]
            cancel = Cancellation._pick(
                Production, productions, report, sale_order=self
            )
            Cancellation._release(
                idle["held"].filtered(lambda w: w.production_id not in cancel)
            )
        except OpenmesApiError as exc:
            if not Cancellation._release(held):
                raise UserError(
                    _(
                        "Nothing was cancelled, because OpenMES could not be asked: "
                        "%(error)s",
                        error=str(exc),
                    )
                ) from exc
            raise UserError(
                _(
                    "Nothing was cancelled, because OpenMES could not be asked. Some "
                    "work orders may still "
                    "be on hold there: cancel again once OpenMES is reachable. "
                    "%(error)s",
                    error=str(exc),
                )
            ) from exc
        return {
            "held": held,
            "unsent": unsent,
            "started": started,
            "productions": productions,
            "report": report,
            "cancel": cancel,
        }

    def _openmes_cancel_sale(self, plan):
        """
        Summary: Cancel what production has not started; tell about the rest.
        Parameters: plan - result of _openmes_prepare_sale_cancel
        """
        self.ensure_one()
        Cancellation = self.env["openmes.cancellation"]
        order = self.sudo()
        held, unsent, cancel = plan["held"], plan["unsent"], plan["cancel"]
        going = held.filtered(
            lambda w: w.source_type == "sale_line" or w.production_id in cancel
        )
        unsent.filtered(
            lambda w: w.source_type == "sale_line" or w.production_id in cancel
        ).write({"state": "cancelled", "last_error": False})
        self._openmes_notify_started(
            plan["productions"] - cancel, plan["report"], plan["started"]
        )
        # The sale order itself is cancelled once OpenMES confirmed all of these.
        Cancellation._start(
            child_productions=cancel, child_orders=going, sale_order=order
        )

    def _openmes_notify_started(self, productions, report, line_orders):
        """
        Summary: Production that goes on although the sale is cancelled needs a person.
        Parameters: productions - mrp.production that go on
                    report      - result of _hold_idle
                    line_orders - openmes.work.order of the sale lines
        """
        for production in productions:
            blocker = report.get(production.id, (False, []))[0] or _(
                "also needed by another order"
            )
            user = production.user_id if production.user_id.active else self.env.user
            production.activity_schedule(
                TODO_ACTIVITY,
                user_id=user.id,
                openmes_until_cancelled=True,
                summary=_("Sale order cancelled: cancel this production?"),
                note=Markup("<p>%s</p>")
                % _(
                    "Sale order %(order)s was cancelled. This manufacturing order was "
                    "not cancelled "
                    "(%(reason)s): cancel it if it is no longer needed.",
                    order=self.name,
                    reason=blocker,
                ),
            )
            self.message_post(
                body=_(
                    "Manufacturing order %(mo)s was not cancelled (%(reason)s): it "
                    "needs to be cancelled "
                    "by hand if no longer needed.",
                    mo=production.name,
                    reason=blocker,
                )
            )
        if line_orders:
            self.sudo().activity_schedule(
                TODO_ACTIVITY,
                user_id=(self.user_id if self.user_id.active else self.env.user).id,
                openmes_until_cancelled=True,
                summary=_("Production started: it needs to be cancelled"),
                note=Markup("<p>%s</p>")
                % _(
                    "OpenMES work orders %(orders)s are in production. Open each one "
                    "and press "
                    "Cancel in OpenMES.",
                    orders=", ".join(line_orders.mapped("name")),
                ),
            )
