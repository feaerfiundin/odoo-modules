"""Component orders (semi-finished products) of a cancelled order: cancelled with
it when nobody has started them and nothing else needs them."""

import logging

from odoo import _, api, models

from .common import (
    in_user_lang,
)
from .openmes_client import OpenmesApiError

_logger = logging.getLogger(__name__)


class OpenmesCancellationComponentsMixin(models.AbstractModel):
    _name = "openmes.cancellation.components.mixin"
    _description = "OpenMES Cancellation - Component Orders"

    # ── Checking the component orders ────────────────────────────────────────

    @api.model
    def _hold_idle(self, productions):
        """
        Summary: Check each MO and hold those nobody has started. Returns ``({mo id:
                 (blocker, step details)}, {"held": …, "unsent": …})``.
        Parameters: productions - mrp.production
        Return: Tuple (dict, dict)
        """
        report = {}
        orders = {
            key: self.env["openmes.work.order"].sudo() for key in ("held", "unsent")
        }
        try:
            for production in productions.sudo():
                blocker, details = False, []
                if production.state == "done":
                    blocker = _("already done")
                elif production.openmes_cancelling:
                    blocker = _("already being cancelled")
                elif (
                    production.state in ("progress", "to_close")
                    or production.qty_producing
                    or any(
                        m.picked and m.quantity
                        for m in production.move_raw_ids
                        if m.state != "cancel"
                    )
                ):
                    blocker = _("production has started in Odoo")
                work_orders = production.openmes_work_order_ids.filtered(
                    lambda w: w.state != "cancelled"
                )
                if not work_orders:
                    details.append(_("not in OpenMES"))
                for work_order in work_orders:
                    if blocker:
                        details.append(self._describe(work_order))
                        continue
                    result = self._hold(work_order, only_if_not_started=True)
                    if result == "unsent":
                        orders["unsent"] |= work_order
                        details.append(
                            _(
                                "%(order)s: not sent to OpenMES yet",
                                order=work_order.name,
                            )
                        )
                        continue
                    if result == "held":
                        orders["held"] |= work_order
                    elif result == "cancelled":
                        work_order._openmes_mark_cancelled()
                    else:
                        blocker = _("production has started in OpenMES")
                    details.append(self._describe(work_order))
                report[production.id] = (blocker, details)
        except OpenmesApiError:
            # The caller cannot know what was held here: undo it before giving up.
            self._release(orders["held"])
            raise
        return report, orders

    @api.model
    def _describe(self, work_order):
        """
        Summary: One line on a work order and every one of its steps, from OpenMES.
        Parameters: work_order - openmes.work.order
        Return: String
        """
        data = work_order._openmes_cancel_client()._get_work_order_progress(
            work_order.name
        )
        statuses = dict(
            work_order._fields["mes_status"]._description_selection(
                in_user_lang(work_order).env
            )
        )
        step_statuses = {
            "PENDING": _("Pending"),
            "READY": _("Ready"),
            "IN_PROGRESS": _("In progress"),
            "DONE": _("Done"),
            "SKIPPED": _("Skipped"),
        }
        operations = data.get("operations") or []
        if operations:
            phases = _(
                "steps completed %(done)s of %(total)s (%(steps)s)",
                done=sum(1 for step in operations if step.get("status") == "DONE"),
                total=len(operations),
                steps="; ".join(
                    "{}. {}: {}".format(  # noqa: UP032 (f-strings break the .pot export)
                        step.get("step_number"),
                        step.get("name"),
                        step_statuses.get(step.get("status"), step.get("status")),
                    )
                    for step in operations
                ),
            )
        else:
            phases = _("no production step opened yet")
        return _(
            "%(order)s: %(status)s, produced %(produced)s, %(phases)s",
            order=work_order.name,
            status=statuses.get(data.get("status"), data.get("status")),
            produced=format(float(data.get("produced_qty") or 0.0), "g"),
            phases=phases,
        )

    @api.model
    def _pick(self, leaving_roots, candidates, report, sale_order=None):
        """
        Summary: The MOs that go: idle, and everything they make was for orders that go.
        Parameters: leaving_roots - mrp.production that go
                    candidates    - mrp.production generated
                    report        - result of _hold_idle
                    sale_order    - sale.order cancelled, if any
        Return: mrp.production
        """
        idle = candidates.filtered(lambda p: p.id in report and not report[p.id][0])
        cancel = candidates.browse()
        while True:
            leaving = leaving_roots | cancel
            more = (idle - cancel).filtered(
                lambda p, leaving=leaving: not p._openmes_other_consumer(
                    leaving, sale_order
                )
            )
            if not more:
                break
            cancel |= more
        for production in idle - cancel:
            consumer = production._openmes_other_consumer(
                leaving_roots | cancel, sale_order
            )
            report[production.id] = (
                _("also needed by %(order)s", order=consumer),
                report[production.id][1],
            )
        return cancel
