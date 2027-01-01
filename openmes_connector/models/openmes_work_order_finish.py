"""Closing the manufacturing order of a work order that OpenMES has finished."""

import logging

from odoo import _, models
from odoo.exceptions import RedirectWarning, UserError
from odoo.tools import float_compare

from .common import (
    in_user_lang,
)
from .openmes_client import CONCURRENCY_ERRORS

_logger = logging.getLogger(__name__)


class OpenmesWorkOrderFinishMixin(models.AbstractModel):
    _name = "openmes.work.order.finish.mixin"
    _description = "OpenMES Work Order - Closing the Manufacturing Order"

    # ── Closing the manufacturing order ──────────────────────────────────────

    def action_openmes_finish_production(self):
        """
        Summary: Retry closing the MO after OpenMES finished (e.g. once lots are set).
        Return: Dict of the notification
        """
        self.check_access("write")
        records = self.filtered(lambda r: r.production_id and r.mes_status == "DONE")
        records.production_id.check_access("write")
        records._openmes_finish_production()
        failed = records.filtered(lambda r: r.production_id.state != "done")
        if failed:
            return self._notify(
                _(
                    "%(count)s manufacturing order(s) could not be marked as done. "
                    "See the error on each order.",
                    count=len(failed),
                ),
                "warning",
            )
        return self._notify(_("Manufacturing orders marked as done."), "success")

    def _openmes_finish_production(self):
        """
        Summary: Mark the MO done with the quantity OpenMES produced. Runs from the
                 status cron, so it never raises: a failure (missing lot, a confirmation
                 Odoo wants from a person…) is written on the work order and the MO, and
                 the MO stays open for a manual close.
        """
        for record in self.filtered("production_id"):
            # Pickings, moves and the backorder belong to the MO's company,
            # not to the cron user's default one.
            production = record.production_id.with_company(
                record.production_id.company_id
            )
            if production.state in ("done", "cancel"):
                continue
            if float_compare(record.produced_qty, 0.0, precision_digits=4) <= 0:
                message = _(
                    "OpenMES finished work order %(order)s with nothing produced; the "
                    "manufacturing "
                    "order was left open.",
                    order=record.name,
                )
                record.last_error = message
                record._post_on_source(message)
                continue
            uom = production.product_uom_id
            if production.product_id.tracking == "serial":
                # OpenMES reports no serial numbers, and one per unit cannot be
                # made up: a person assigns them and closes the MO in Odoo.
                record._openmes_serial_left_open()
                continue
            qty = record.product_id.uom_id._compute_quantity(
                record.produced_qty, uom, rounding_method="HALF-UP"
            )
            under_produced = (
                float_compare(
                    qty, production.product_qty, precision_rounding=uom.rounding
                )
                < 0
            )
            siblings = production.procurement_group_id.mrp_production_ids
            error = None
            try:
                with self.env.cr.savepoint():
                    if (
                        production.product_id.tracking == "lot"
                        and not production.lot_producing_id
                    ):
                        # Before qty_producing, so the finished move lines get the lot.
                        record._openmes_generate_finished_lot(production)
                    production.qty_producing = qty
                    production._set_qty_producing()
                with self.env.cr.savepoint():
                    production.with_context(
                        skip_backorder=True,
                        mo_ids_to_backorder=production.ids if under_produced else [],
                    ).button_mark_done()
                    if production.state != "done":
                        # A wizard (e.g. the consumption warning) wants a person.
                        raise UserError(
                            _("Odoo needs a manual confirmation to close it.")
                        )
            except CONCURRENCY_ERRORS:
                # Another transaction changed the same rows: not a reason to
                # leave the MO open, the caller runs it again.
                raise
            except (UserError, RedirectWarning) as exc:
                error = str(exc)
            except Exception:
                # Anything else (a third-party override…) must not stop the
                # status pull for every other order; details go to the log only.
                _logger.exception(
                    "Closing manufacturing order %s for OpenMES failed", production.id
                )
                error = _("Unexpected error; see the server log.")
            if error:
                self.env.invalidate_all()
                record.last_error = _(
                    "Odoo could not mark the manufacturing order as done: %(error)s",
                    error=error,
                )
                record._post_on_source(
                    _(
                        "OpenMES finished work order %(order)s (%(qty)s %(uom)s "
                        "produced), but Odoo could "
                        "not mark the manufacturing order as done: %(error)s",
                        order=record.name,
                        qty=record.produced_qty,
                        uom=in_user_lang(record.product_uom_id).name,
                        error=error,
                    )
                )
                continue
            record.last_error = False
            backorder = production.procurement_group_id.mrp_production_ids - siblings
            if under_produced and backorder:
                # The backorder (with its own work order) carries the rest: this
                # work order planned what was made, so it is no quantity difference.
                record.planned_qty = record.produced_qty
                message = _(
                    "Marked as done with %(qty)s %(uom)s produced in OpenMES (work "
                    "order %(order)s); "
                    "the rest is in backorder %(backorder)s.",
                    qty=qty,
                    uom=in_user_lang(uom).name,
                    order=record.name,
                    backorder=", ".join(backorder.mapped("name")),
                )
            else:
                message = _(
                    "Marked as done with %(qty)s %(uom)s produced in OpenMES (work "
                    "order %(order)s).",
                    qty=qty,
                    uom=in_user_lang(uom).name,
                    order=record.name,
                )
            if production.lot_producing_id:
                message += " " + _(
                    "Finished product lot: %(lot)s.",
                    lot=production.lot_producing_id.name,
                )
                # The lot also belongs on the OpenMES work order (set by hand or by
                # Odoo).
                record.sudo().message_post(body=message)
            record._post_on_source(message)
            # Its stock documents waited for the close: book them now, so they
            # stop holding back the stock snapshot.
            self.env.ref(
                "openmes_connector.ir_cron_openmes_stock_documents"
            ).sudo()._trigger()

    def _openmes_generate_finished_lot(self, production):
        """
        Summary: Give a lot-tracked MO a lot from Odoo's standard lot numbering. OpenMES
                 does not report lot numbers of finished products. The lot is kept even
                 if the close fails afterwards, so a retry reuses it.
        Raise UserError when Odoo cannot create it
        Parameters: production - mrp.production
        Return: stock.lot
        """
        self.ensure_one()
        # Ignores the auto-print action it may return: nobody sees it in a cron.
        production.action_generate_serial()
        lot = production.lot_producing_id
        if not lot:
            raise UserError(_("Odoo could not create a lot for the finished product."))
        message = _(
            "Odoo created lot %(lot)s for the finished product %(product)s: OpenMES "
            "does not report "
            "lot numbers of finished products.",
            lot=lot.name,
            product=production.product_id.display_name,
        )
        self._post_on_source(message)
        self.sudo().message_post(body=message)
        return lot
