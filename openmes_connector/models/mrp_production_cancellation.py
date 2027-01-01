"""Manufacturing orders being cancelled (see openmes_cancellation.py)."""

import logging

from markupsafe import Markup

from odoo import _, fields, models
from odoo.exceptions import UserError

from .common import (
    CONFIRMED,
    TODO_ACTIVITY,
    in_user_lang,
)
from .openmes_client import OpenmesApiError

_logger = logging.getLogger(__name__)


class MrpProductionCancellationMixin(models.AbstractModel):
    _name = "openmes.mrp.production.cancellation.mixin"
    _description = "OpenMES Manufacturing Order - Cancellation"
    # Its field is tracked in the chatter.
    _inherit = "mail.thread"

    openmes_cancelling = fields.Boolean(
        "Being Cancelled", readonly=True, copy=False, tracking=True
    )

    # ── Guards ───────────────────────────────────────────────────────────────

    def _openmes_live_orders(self):
        """
        Summary: Work orders still open in OpenMES of the open MOs of enabled companies
        Return: openmes.work.order
        """
        productions = self.sudo().filtered(
            lambda p: p.state not in ("done", "cancel") and p.company_id.openmes_enabled
        )
        return productions.openmes_work_order_ids.filtered(
            lambda w: w._openmes_is_live()
        )

    def _openmes_check_not_cancelling(self):
        """
        Summary: Raise UserError for MOs waiting for OpenMES to confirm their
                 cancellation
        """
        cancelling = self.filtered("openmes_cancelling")
        if cancelling:
            raise UserError(
                _(
                    "%(orders)s: waiting for OpenMES to confirm the cancellation.",
                    orders=", ".join(cancelling.mapped("name")),
                )
            )

    def _action_cancel(self):
        """
        Summary: Cancel; refused while work orders are open in OpenMES, unless the
                 cancellation was confirmed by it (superuser with the CONFIRMED context)
        Return: The result of the core method
        """
        if not (self.env.su and self.env.context.get(CONFIRMED)):
            live = self._openmes_live_orders()
            if live:
                raise UserError(
                    _(
                        "OpenMES work orders %(orders)s are open: use Cancel on the "
                        "manufacturing order, "
                        "which waits for OpenMES to confirm.",
                        orders=", ".join(live.mapped("name")),
                    )
                )
        res = super()._action_cancel()
        self.sudo().filtered(
            lambda p: p.state == "cancel"
        ).activity_ids._openmes_close_cancelled()
        return res

    def button_mark_done(self):
        """
        Summary: Mark done, refused while the cancellation waits for OpenMES
        Return: The result of the core method
        """
        self._openmes_check_not_cancelling()
        return super().button_mark_done()

    def write(self, vals):
        """
        Summary: Write; a new quantity or unit is refused while the cancellation waits
                 for OpenMES
        Parameters: vals - values to write
        Return: The result of the core method
        """
        if {"product_qty", "product_uom_id"} & set(vals):
            self._openmes_check_not_cancelling()
        return super().write(vals)

    def unlink(self):
        # Odoo cancels before deleting; a cancellation OpenMES has not confirmed
        # cannot be followed by a deletion.
        """
        Summary: Delete; refused while work orders are open in OpenMES (Odoo cancels
                 before deleting)
        Return: The result of the core method
        """
        live = self._openmes_live_orders()
        if live:
            raise UserError(
                _(
                    "Cancel these manufacturing orders and wait for OpenMES to confirm "
                    "before deleting "
                    "them: %(orders)s.",
                    orders=", ".join(live.production_id.mapped("name")),
                )
            )
        return super().unlink()

    def action_merge(self):
        """
        Summary: Merge MOs. Their open OpenMES work orders are held and cancelled first
                 (OpenMES cannot be undone, so every check comes before). When the merge
                 fails, the holds are released; orders OpenMES already cancelled are
                 named in a note instead of raising
        Return: The result of the core method, or Dict of the notification
        """
        live = self._openmes_live_orders()
        if not live:
            return super().action_merge()
        # OpenMES cannot be undone: everything that can refuse the merge comes first.
        self.check_access("write")
        self.check_access("create")
        self._pre_action_split_merge_hook(merge=True)
        Cancellation = self.env["openmes.cancellation"]
        live._openmes_lock_for_cancel()
        held = live.browse()
        try:
            for work_order in live:
                result = Cancellation._hold(work_order, only_if_not_started=True)
                if result != "held":
                    raise UserError(
                        _(
                            "Not merged: production of %(order)s has started or "
                            "finished in OpenMES.",
                            order=work_order.name,
                        )
                    )
                held |= work_order
        except OpenmesApiError as exc:
            Cancellation._release(held)
            raise UserError(_("Not merged: %(error)s", error=str(exc))) from exc
        except UserError:
            Cancellation._release(held)
            raise
        problem = False
        for work_order in held:
            if Cancellation._ask_cancel(work_order) != "cancelled":
                problem = _("Not merged: OpenMES did not confirm; try again.")
                break
        if not problem:
            try:
                with self.env.cr.savepoint():
                    return super().action_merge()
            except UserError as exc:
                self.env.invalidate_all()
                problem = _(
                    "Not merged: %(error)s",
                    error=str(exc.args[0]) if exc.args else str(exc),
                )
        cancelled = held.filtered(lambda w: w.state == "cancelled")
        Cancellation._release_later(Cancellation._release(held - cancelled))
        if not cancelled:
            raise UserError(problem)
        # Raising would make Odoo forget what OpenMES has already cancelled.
        problem += " " + _(
            "OpenMES had already cancelled work orders %(orders)s: send them again "
            "from the work "
            "order if still needed.",
            orders=", ".join(cancelled.mapped("name")),
        )
        for production in self:
            production.message_post(body=problem)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"message": problem, "type": "danger", "sticky": True},
        }

    # ── Cancelling ───────────────────────────────────────────────────────────

    def action_cancel(self):
        """
        Summary: Cancel; MOs of enabled companies go through OpenMES (see
                 _openmes_cancel)
        Return: The result of the core method, or Dict of the notification
        """
        if any(production.state == "done" for production in self):
            return super().action_cancel()  # refused by Odoo
        managed = self.filtered(
            lambda p: p.state != "cancel" and p.company_id.sudo().openmes_enabled
        )
        res = True
        if self - managed:
            res = super(MrpProductionCancellationMixin, self - managed).action_cancel()
        # Checked before anything: what follows works as superuser and calls OpenMES.
        managed.check_access("write")
        managed._openmes_check_not_cancelling()
        if managed:
            return managed._openmes_cancel() or res
        return res

    def _openmes_cancel(self):
        """
        Summary: Hold, then cancel what OpenMES confirms. Returns a notification when
                 some of it has to wait.
        Return: Dict of the notification, or False
        """
        Cancellation = self.env["openmes.cancellation"]
        children = (
            self.sudo()
            ._openmes_generated_productions()
            .filtered(lambda p: p.state != "cancel")
            - self.sudo()
        )
        held = self.env["openmes.work.order"].sudo()
        unsent = held
        root_orders = held
        (self | children).sudo().openmes_work_order_ids._openmes_lock_for_cancel()
        try:
            for work_order in self.sudo().openmes_work_order_ids.filtered(
                lambda w: w.state != "cancelled"
            ):
                result = Cancellation._hold(work_order)
                if result == "finished":
                    raise UserError(
                        _(
                            "Not cancelled: OpenMES has already finished work order "
                            "%(order)s.",
                            order=work_order.name,
                        )
                    )
                if result == "unsent":
                    unsent |= work_order
                elif result == "cancelled":
                    work_order._openmes_mark_cancelled()
                else:
                    held |= work_order
                    root_orders |= work_order
            report, idle_orders = Cancellation._hold_idle(children)
            held |= idle_orders["held"]
            unsent |= idle_orders["unsent"]
            cancel = Cancellation._pick(self.sudo(), children, report)
            # Held only to be checked: their order stays.
            Cancellation._release(
                idle_orders["held"].filtered(lambda w: w.production_id not in cancel)
            )
        except OpenmesApiError as exc:
            return self._openmes_give_up(held, exc)
        except UserError:
            Cancellation._release(held)
            raise
        unsent.filtered(lambda w: w.production_id in (self.sudo() | cancel)).write(
            {"state": "cancelled", "last_error": False}
        )
        # Looked up now: cancelling unlinks the moves that lead to the components.
        linked = {
            parent.id: parent.sudo()._openmes_generated_productions().ids
            for parent in self
        }
        record = Cancellation._start(
            root_productions=self.sudo(),
            child_productions=cancel,
            root_orders=root_orders,
            child_orders=idle_orders["held"].filtered(
                lambda w: w.production_id in cancel
            ),
        )
        for parent in self:
            ids = [i for i in children.ids if i in linked[parent.id]]
            if ids:
                parent._openmes_report_linked(ids, cancel, report)
        if record.state != "done":
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "message": _(
                        "Being cancelled: the orders are on hold in OpenMES and are "
                        "cancelled in Odoo "
                        "when OpenMES confirms."
                    ),
                    "type": "warning",
                    "sticky": True,
                    "next": {"type": "ir.actions.client", "tag": "soft_reload"},
                },
            }
        return False

    def _openmes_give_up(self, held, exc):
        """
        Summary: OpenMES cannot be asked: cancel nothing.
        Parameters: held - openmes.work.order held
                    exc  - the OpenmesApiError
        Raise UserError, or return Dict of the notification when holds remain
        """
        failed = self.env["openmes.cancellation"]._release(held)
        if not failed:
            raise UserError(
                _(
                    "Nothing was cancelled, because OpenMES could not be asked: "
                    "%(error)s",
                    error=str(exc),
                )
            ) from exc
        # Raising would forget which orders are still on hold: record them instead.
        self.env["openmes.cancellation"]._release_later(failed)
        message = _(
            "Nothing was cancelled, because OpenMES could not be asked: %(error)s",
            error=str(exc),
        )
        for production in self:
            production.message_post(body=message)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"message": message, "type": "danger", "sticky": True},
        }

    # ── Component orders ─────────────────────────────────────────────────────

    def _openmes_component_productions(self):
        """
        Summary: The MOs producing what this one consumes (one level), also through the
                 internal transfers of a multi-step warehouse.
        Return: mrp.production
        """
        self.ensure_one()
        return self._openmes_producing(self.move_raw_ids.move_orig_ids) - self

    def _openmes_producing(self, moves):
        """
        Summary: The MOs that produce what these moves carry.
        Parameters: moves - stock.move
        Return: mrp.production
        """
        found = self.browse()
        seen = self.env["stock.move"]
        while moves:
            seen |= moves
            found |= moves.production_id
            moves = moves.filtered(lambda m: not m.production_id).move_orig_ids - seen
        return found

    def _openmes_generated_productions(self):
        """
        Summary: Every MO generated for these ones, level by level.
        Return: mrp.production
        """
        found = self.browse()
        level = self
        while level:
            children = self.browse()
            for production in level:
                children |= production._openmes_component_productions()
            level = children - found - self
            found |= level
        return found

    def _openmes_other_consumer(self, leaving, sale_order=None):
        """
        Summary: Name of an order outside ``leaving`` (and ``sale_order``) that needs
                 what this MO makes.
        Parameters: leaving    - mrp.production that go
                    sale_order - sale.order cancelled, if any
        Return: String, or False
        """
        self.ensure_one()
        seen = self.env["stock.move"]
        moves = self.move_finished_ids.filtered(
            lambda m: m.product_id == self.product_id
        ).move_dest_ids
        while moves:
            move, moves = moves[0], moves[1:]
            if move in seen or move.state == "cancel":
                continue
            seen |= move
            consumer = move.raw_material_production_id
            if consumer:
                if consumer not in leaving and consumer.state != "cancel":
                    return consumer.name
            elif sale_order and (
                move.sale_line_id.order_id == sale_order
                or move.group_id.sale_id == sale_order
            ):
                continue
            elif move.move_dest_ids:
                moves |= move.move_dest_ids
            else:
                return move.picking_id.name or move.reference
        return False

    def _openmes_report_linked(self, ids, cancel, report):
        """
        Summary: Chatter note with every generated MO, and a to-do for those left open.
        Parameters: ids    - ids of the generated MOs
                    cancel - mrp.production cancelled
                    report - result of _hold_idle
        """
        self.ensure_one()
        items, kept = [], []
        for production in self.env["mrp.production"].sudo().browse(ids):
            blocker, details = report.get(production.id, (False, []))
            uom = in_user_lang(production.product_uom_id).name
            label = (
                f"{production.name} ({production.product_id.display_name}, "
                f"{production.product_qty:g} {uom})"
            )
            if production in cancel:
                outcome = _("not started: cancelled with this order")
            else:
                blocker = blocker or _("also needed by another order")
                outcome = _("left as it is: %(reason)s", reason=blocker)
                if production.state != "done":
                    kept.append(Markup("<li><b>%s</b>: %s</li>") % (label, blocker))
            items.append(
                Markup("<li><b>%s</b>: %s%s</li>")
                % (
                    label,
                    outcome,
                    Markup("").join(Markup("<br/>%s") % text for text in details),
                )
            )
        self.message_post(
            body=Markup("<p>%s</p><ul>%s</ul>")
            % (_("Manufacturing orders generated by this one:"), Markup("").join(items))
        )
        if kept:
            self.activity_schedule(
                TODO_ACTIVITY,
                user_id=(self.user_id if self.user_id.active else self.env.user).id,
                summary=_("Generated manufacturing orders still open"),
                note=Markup("<p>%s</p><ul>%s</ul>")
                % (
                    _(
                        "These orders were not cancelled together with this one. "
                        "Check whether they are still needed."
                    ),
                    Markup("").join(kept),
                ),
            )
