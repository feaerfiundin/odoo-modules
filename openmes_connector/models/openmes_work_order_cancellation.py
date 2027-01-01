"""Work orders being cancelled (see openmes_cancellation.py)."""

import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .common import (
    MES_TERMINAL_STATUSES,
)
from .openmes_client import OpenmesApiError

_logger = logging.getLogger(__name__)


class OpenmesWorkOrderCancellationMixin(models.AbstractModel):
    _name = "openmes.work.order.cancellation.mixin"
    _description = "OpenMES Work Order - Cancellation"

    cancelling = fields.Boolean(
        "Being Cancelled", readonly=True, copy=False, index=True
    )

    def _openmes_cancel_client(self):
        """
        Summary: OpenMES client of the work order's company
        Return: openmes.client
        """
        self.ensure_one()
        return (
            self.env["openmes.client"]
            .sudo()
            .with_company(self.company_id or self.env.company)
        )

    def _openmes_lock_for_cancel(self):
        """
        Summary: Reserve the rows before calling OpenMES: each call raises an event that
                 updates them, and the cancellation must not be rolled back by it.
        Raise UserError when some are locked
        """
        if len(self._openmes_try_lock()) < len(self):
            raise UserError(
                _(
                    "These OpenMES work orders are being updated right now: try again "
                    "in a moment."
                )
            )

    def _openmes_is_live(self):
        """
        Summary: Known to OpenMES and neither finished nor cancelled there.
        Return: Boolean
        """
        self.ensure_one()
        return (
            bool(self.mes_id)
            and self.state != "cancelled"
            and self.mes_status not in MES_TERMINAL_STATUSES
        )

    def _openmes_mark_cancelled(self):
        """
        Summary: Mark the work orders cancelled, as OpenMES confirmed; a cancellation
                 request of theirs becomes applied
        """
        vals = {
            "state": "cancelled",
            "cancelling": False,
            "pending_cancel": False,
            "mes_status": "CANCELLED",
            "last_error": False,
        }
        for record in self:
            record.write(
                dict(vals, change_request_status="APPLIED")
                if record.change_request_type == "CANCEL"
                else vals
            )

    def _openmes_send(self):
        # Sending would raise a change request on an order being cancelled.
        """
        Summary: Send, except the work orders being cancelled
        Return: The result of the core method
        """
        return super(
            OpenmesWorkOrderCancellationMixin, self.filtered(lambda r: not r.cancelling)
        )._openmes_send()

    def _openmes_request_update(self, vals):
        """
        Summary: Request an update, except for the work orders being cancelled
        Parameters: vals - values that changed
        Return: The result of the core method
        """
        return super(
            OpenmesWorkOrderCancellationMixin, self.filtered(lambda r: not r.cancelling)
        )._openmes_request_update(vals)

    def write(self, vals):
        """
        Summary: Write; when the work orders become cancelled, the to-dos of a sale
                 order whose work orders are all cancelled are closed
        Parameters: vals - values to write
        Return: The result of the core method
        """
        res = super().write(vals)
        if vals.get("state") == "cancelled":
            # A sale order's to-dos wait for all of its work orders.
            for sale in self.sudo().sale_order_id:
                if all(w.state == "cancelled" for w in sale.openmes_work_order_ids):
                    sale.activity_ids._openmes_close_cancelled()
        if {"mes_status", "change_request_status"} & set(vals) and any(
            self.mapped("cancelling")
        ):
            self.env.ref("openmes_connector.ir_cron_openmes_send").sudo()._trigger()
        return res

    @api.model
    def _cron_openmes_send(self):
        """
        Summary: Cron: send the work orders, then advance the cancellations
        Return: The result of the sending cron
        """
        res = super()._cron_openmes_send()
        self.env["openmes.cancellation"].sudo()._cron_advance()
        return res

    def action_openmes_cancel_in_mes(self):
        """
        Summary: Cancel a sale-line work order that was already in production.
        Raise UserError when OpenMES has finished an order or cannot be asked
        Return: True
        """
        self.check_access("write")
        orders = self.sudo().filtered(
            lambda w: w.source_type == "sale_line"
            and w._openmes_is_live()
            and not w.cancelling
        )
        orders._openmes_lock_for_cancel()
        Cancellation = self.env["openmes.cancellation"]
        held = orders.browse()
        try:
            for work_order in orders:
                if Cancellation._hold(work_order) != "held":
                    raise UserError(
                        _(
                            "OpenMES has already finished work order %(order)s.",
                            order=work_order.name,
                        )
                    )
                held |= work_order
        except OpenmesApiError as exc:
            Cancellation._release(held)
            raise UserError(
                _(
                    "Nothing was cancelled, because OpenMES could not be asked: "
                    "%(error)s",
                    error=str(exc),
                )
            ) from exc
        except UserError:
            Cancellation._release(held)
            raise
        for work_order in held:
            Cancellation.sudo()._start(root_orders=work_order)
        return True

    # ── The source document was cancelled ────────────────────────────────────

    def _openmes_queue_cancellation(self):
        """
        Summary: The source document was cancelled: cancel its work orders too.
        """
        work_orders = self.filtered(lambda w: w.state != "cancelled")
        # Never reached OpenMES: drop locally.
        unsent = work_orders.filtered(
            lambda w: not w.mes_id and w.state in ("to_send", "error")
        )
        unsent.write({"state": "cancelled", "last_error": False})
        # Known to OpenMES and not finished: cancel there too. OpenMES cancels
        # at once before production starts, otherwise it asks a manager.
        to_cancel = (work_orders - unsent).filtered(
            lambda w: w.mes_status not in MES_TERMINAL_STATUSES
        )
        if not to_cancel:
            return
        to_cancel.write(
            {"pending_cancel": True, "attempt_count": 0, "last_error": False}
        )
        by_source = {}
        for work_order in to_cancel:
            by_source.setdefault(work_order._source_document(), []).append(
                work_order.name
            )
        for source, names in by_source.items():
            source.sudo().message_post(
                body=_(
                    "The cancellation of OpenMES work orders %(orders)s is being sent "
                    "to OpenMES.",
                    orders=", ".join(names),
                )
            )
        self.env.ref("openmes_connector.ir_cron_openmes_send").sudo()._trigger()
