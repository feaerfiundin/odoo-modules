"""Steps of a manufacturing order (confirm, split, delete, done, cancel, change)
reflected on its OpenMES work orders."""

from odoo import _, api, models
from odoo.exceptions import UserError

from .common import MES_TERMINAL_STATUSES

# MO fields whose change is sent to OpenMES (as planned_qty / due_date).
TRACKED_FIELDS = {
    "product_qty",
    "product_uom_id",
    "date_deadline",
    "date_start",
    "date_finished",
}


class MrpProductionLifecycleMixin(models.AbstractModel):
    _name = "openmes.mrp.production.lifecycle.mixin"
    _description = "OpenMES Manufacturing Order - Steps"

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
