"""Work orders sent to OpenMES, and sent again when their source document changes."""

import logging
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.tools import float_compare, float_round, split_every

from .common import (
    MAX_AUTO_ATTEMPTS,
    MES_TERMINAL_STATUSES,
    in_user_lang,
)
from .openmes_client import CONCURRENCY_ERRORS, OpenmesApiError

_logger = logging.getLogger(__name__)

# ImportWorkOrdersRequest::MAX_ORDERS
MAX_ORDERS_PER_REQUEST = 1000
# A send that met a work order being changed by someone else (a webhook event)
# is tried again this much later.
BUSY_RETRY_DELAY = timedelta(seconds=60)
EXTERNAL_SYSTEM = "odoo"


class OpenmesWorkOrderSendMixin(models.AbstractModel):
    _name = "openmes.work.order.send.mixin"
    _description = "OpenMES Work Order - Sending"

    # ── Sending ──────────────────────────────────────────────────────────────

    def _openmes_check_ready(self):
        """
        Summary: Return why this order cannot be sent, or None.
        Return: String, or None
        """
        self.ensure_one()
        if not self.product_id.default_code:
            return _(
                "Product %(product)s has no Internal Reference. It is sent to OpenMES "
                "as the product type code.",
                product=self.product_id.display_name,
            )
        if not self.line_code:
            return _(
                "No OpenMES line code: set one on the product or a default line in "
                "Settings."
            )
        if float_compare(self.planned_qty, 0.01, precision_digits=2) < 0:
            return _("Planned quantity must be at least 0.01.")
        return None

    def _openmes_base_payload(self):
        """
        Summary: Fields of the payload common to both sources
        Return: Dict (order_no, line_code, product_type_code, planned_qty)
        """
        return {
            "order_no": self.name,
            "line_code": self.line_code,
            "product_type_code": self.product_id.default_code,
            "planned_qty": float_round(self.planned_qty, precision_digits=4),
        }

    def _openmes_prepare_payload(self):
        """
        Summary: Payload of the work order for the OpenMES import: of its sale line, or
                 of its manufacturing order
        Return: Dict
        """
        self.ensure_one()
        if self.source_type == "production":
            return self._openmes_prepare_production_payload()
        order = self.sale_order_id
        line = self.sale_line_id
        payload = {
            **self._openmes_base_payload(),
            "customer_order_no": (order.client_order_ref or order.name)[:100],
            "description": (line.name or self.product_id.display_name or "")[:2000]
            or None,
            "external_system": EXTERNAL_SYSTEM,
            "external_ref": f"sale.order.line,{line.id}"
            if line
            else f"openmes.work.order,{self.id}",
            "customer_name": (order.partner_id.commercial_partner_id.name or "")[:255]
            or None,
            "extra_data": {"sale_order": order.name},
            "change_reason": _(
                "Changed in Odoo sale order %(order)s.", order=order.name
            ),
        }
        if line and line.product_uom_qty:
            # Net price per product UoM. OpenMES stores two decimals and treats
            # any other price on an order in production as a locked-field change,
            # so round the same way it does.
            qty = line.product_uom._compute_quantity(
                line.product_uom_qty, self.product_id.uom_id, round=False
            )
            if qty:
                payload["unit_price"] = max(
                    0.0, float_round(line.price_subtotal / qty, precision_digits=2)
                )
                payload["price_currency"] = order.currency_id.name
        due = order.commitment_date or order.expected_date
        if due:
            payload["due_date"] = fields.Date.to_string(due.date())
        return payload

    def _openmes_prepare_production_payload(self):
        """
        Summary: Payload of a work order made from a manufacturing order. No unit price:
                 an MO has none, and a missing key means "no opinion" to OpenMES, while
                 a different price on an order in production is an error.
        Return: Dict
        """
        production = self.production_id
        order = self.origin_sale_order_id
        line = production._openmes_origin_sale_line()
        extra = {"manufacturing_order": production.name}
        if order:
            extra["sale_order"] = order.name
        payload = {
            **self._openmes_base_payload(),
            "description": (line.name or self.product_id.display_name or "")[:2000]
            or None,
            "external_system": EXTERNAL_SYSTEM,
            "external_ref": f"mrp.production,{production.id}",
            "extra_data": extra,
            "change_reason": _(
                "Changed in Odoo manufacturing order %(order)s.", order=production.name
            ),
        }
        if order:
            payload["customer_order_no"] = (order.client_order_ref or order.name)[:100]
            payload["customer_name"] = (
                order.partner_id.commercial_partner_id.name or ""
            )[:255] or None
        due = production._openmes_due_date()
        if due:
            payload["due_date"] = fields.Date.to_string(due)
        return payload

    def _openmes_mark_error(self, message):
        """
        Summary: Mark the work orders failed and count the attempt
        Parameters: message - text of the error
        """
        for record in self:
            record.write(
                {
                    "state": "error",
                    "last_error": message,
                    "attempt_count": record.attempt_count + 1,
                }
            )

    def _openmes_apply_result(self, result, now):
        """
        Summary: Store one row of the import report on this order.
        Parameters: result - row of the report
                    now    - datetime of the send
        """
        self.ensure_one()
        vals = {
            "state": "sent",
            "sent_date": now,
            "last_error": False,
            "attempt_count": 0,
            "mes_status": self.mes_status or "PENDING",
        }
        if result.get("id"):
            vals["mes_id"] = int(result["id"])
        action = result.get("action")
        if action in ("created", "updated"):
            vals["mes_planned_qty"] = self.planned_qty
        if action == "change_requested" and result.get("change_request_id"):
            is_new = int(result["change_request_id"]) != self.change_request_id
            vals.update(
                {
                    "change_request_id": int(result["change_request_id"]),
                    "change_request_type": "CHANGE",
                    "change_request_status": "SUBMITTED",
                }
            )
            self.write(vals)
            if is_new:
                self._post_on_source(
                    _(
                        "OpenMES work order %(order)s is already in production, so the "
                        "change "
                        "(planned %(qty)s %(uom)s) was sent as a change request. It "
                        "applies once "
                        "a manager approves it in OpenMES.",
                        order=self.name,
                        qty=self.planned_qty,
                        uom=in_user_lang(self.product_uom_id).name,
                    )
                )
            return
        self.write(vals)

    def _openmes_try_lock(self):
        """
        Summary: Lock the rows of these work orders for this transaction, without
                 waiting. Returns the ones locked; the others are being changed by
                 another transaction right now (a webhook event, another send) or were
                 changed since this transaction started. Taken before a send: the import
                 report is then written on rows nobody else can change in the meantime,
                 so the result of a successful send is never lost to a serialization
                 failure after the HTTP call.
        Return: openmes.work.order
        """
        if not self:
            return self

        def lock(records):
            """
            Summary: Lock rows without waiting, in a savepoint
            Parameters: records - openmes.work.order
            Return: Boolean, False when another transaction holds one
            """
            try:
                with self.env.cr.savepoint(flush=False):
                    # Row locking has no ORM equivalent; only ids are passed.
                    self.env.cr.execute(
                        "SELECT id FROM openmes_work_order WHERE id IN %s FOR NO KEY "
                        "UPDATE NOWAIT",
                        (tuple(records.ids),),
                        log_exceptions=False,
                    )
            except CONCURRENCY_ERRORS:
                return False
            return True

        # Usually nobody else holds them: one statement. Otherwise row by row.
        if lock(self):
            return self
        if len(self) == 1:
            return self.browse()
        return self.browse([record.id for record in self if lock(record)])

    def _openmes_retry_busy(self, busy):
        """
        Summary: Send ``busy`` again a little later: they were being changed by another
                 transaction. Their state and attempts are left as they were.
        Parameters: busy - openmes.work.order
        """
        if not busy:
            return
        _logger.info(
            "OpenMES send: work orders %s are being changed elsewhere; retried shortly",
            busy.ids,
        )
        self.env.ref("openmes_connector.ir_cron_openmes_send").sudo()._trigger(
            fields.Datetime.now() + BUSY_RETRY_DELAY
        )

    def _openmes_send(self):
        """
        Summary: Push the orders that are waiting (or failed) to OpenMES. Uses
                 ``update_or_create``: the order number is deterministic, so a retry
                 after a lost response never duplicates an order. OpenMES applies a
                 change at once while the order has not started; once it is in
                 production the change becomes a change request a manager approves.
                 Returns the orders skipped because another transaction was changing
                 them; they are sent again by the cron within a minute.
        Return: openmes.work.order skipped because another transaction was changing them
        """
        pending = self.filtered(
            lambda r: r.state in ("to_send", "error") and not r.pending_cancel
        )
        locked = pending._openmes_try_lock()
        busy = pending - locked
        pending = locked
        self._openmes_retry_busy(busy)
        # Finished in OpenMES while an update was queued: nothing left to change there.
        finished = pending.filtered(lambda r: r.mes_status in MES_TERMINAL_STATUSES)
        finished.write({"state": "sent", "attempt_count": 0, "last_error": False})
        pending -= finished
        ready = self.browse()
        for record in pending:
            problem = record._openmes_check_ready()
            if problem:
                record._openmes_mark_error(problem)
            else:
                ready |= record

        for company, records in ready._openmes_by_company():
            client = self.env["openmes.client"].sudo().with_company(company)
            for chunk in split_every(MAX_ORDERS_PER_REQUEST, records.ids, self.browse):
                busy |= records._openmes_send_chunk(client, chunk)
        return busy

    def _openmes_send_chunk(self, client, chunk):
        """
        Summary: Send one chunk of work orders and apply the import report; a failed
                 request marks the whole chunk failed
        Parameters: client - openmes.client of the company
                    chunk  - openmes.work.order
        Return: openmes.work.order skipped because another transaction was changing them
        """
        body = {
            "strategy": "update_or_create",
            "orders": [record._openmes_prepare_payload() for record in chunk],
        }
        try:
            report = client._post_import("/work-orders/import", body)
        except OpenmesApiError as exc:
            chunk._openmes_mark_error(str(exc))
            return self.browse()

        errors_by_row = {}
        for error in report["errors"]:
            field = error.get("field")
            message = error.get("message") or _("Unknown error")
            errors_by_row.setdefault(error.get("row"), []).append(
                f"{field}: {message}" if field else message
            )
        results_by_row = {res.get("row"): res for res in report["results"]}

        now = fields.Datetime.now()
        busy = self.browse()
        for row, record in enumerate(chunk, start=1):
            try:
                with self.env.cr.savepoint():
                    if row in errors_by_row:
                        record._openmes_mark_error("; ".join(errors_by_row[row]))
                    else:
                        record._openmes_apply_result(results_by_row.get(row, {}), now)
                    record.flush_recordset()
            except CONCURRENCY_ERRORS:
                # The rows are locked before the call, so this should not
                # happen; if it does, the order keeps its state and attempts and
                # is sent again (update_or_create makes that harmless).
                self.env.invalidate_all()
                _logger.warning(
                    "OpenMES send: the result of work order %s could not be saved; "
                    "resent",
                    record.id,
                )
                busy |= record
        self._openmes_retry_busy(busy)
        return busy

    def _openmes_send_cancellations(self):
        """
        Summary: Send the cancellations of cancelled sale orders to OpenMES. Returns the
                 ones skipped because another transaction was changing them.
        Return: openmes.work.order
        """
        pending = self.filtered("pending_cancel")
        locked = pending._openmes_try_lock()
        busy = pending - locked
        self._openmes_retry_busy(busy)
        for record in locked:
            client = (
                self.env["openmes.client"]
                .sudo()
                .with_company(record.company_id or self.env.company)
            )
            if record.source_type == "production":
                reason = _(
                    "Manufacturing order %(order)s was cancelled in Odoo.",
                    order=record.production_id.name,
                )
            else:
                reason = _(
                    "Sale order %(order)s was cancelled in Odoo.",
                    order=record.sale_order_id.name,
                )
            try:
                data = client._cancel_work_order(record.name, reason)
            except OpenmesApiError as exc:
                if exc.status_code == 409:
                    # Already finished in OpenMES: nothing left to cancel.
                    record.write({"pending_cancel": False, "last_error": str(exc)})
                    record._post_on_source(
                        _(
                            "OpenMES did not cancel work order %(order)s: %(reason)s",
                            order=record.name,
                            reason=str(exc),
                        )
                    )
                elif exc.status_code == 404:
                    # Never reached OpenMES (or was removed there).
                    record.write(
                        {
                            "pending_cancel": False,
                            "state": "cancelled",
                            "last_error": False,
                        }
                    )
                else:
                    record.write(
                        {
                            "last_error": str(exc),
                            "attempt_count": record.attempt_count + 1,
                        }
                    )
                continue

            work_order = data.get("work_order") or {}
            vals = {"pending_cancel": False, "last_error": False, "attempt_count": 0}
            if work_order.get("id"):
                vals["mes_id"] = int(work_order["id"])
            if data.get("result") == "cancelled":
                vals.update({"state": "cancelled", "mes_status": "CANCELLED"})
                record.write(vals)
                record._post_on_source(
                    _("OpenMES work order %(order)s was cancelled.", order=record.name)
                )
            elif data.get("result") == "change_requested":
                vals.update(
                    {
                        "change_request_id": int(data.get("change_request_id") or 0),
                        "change_request_type": "CANCEL",
                        "change_request_status": (data.get("change_request") or {}).get(
                            "status"
                        )
                        or "SUBMITTED",
                    }
                )
                record.write(vals)
                record._post_on_source(
                    _(
                        "OpenMES work order %(order)s is in production, so its "
                        "cancellation was "
                        "sent as a change request. It is cancelled once a manager "
                        "approves it.",
                        order=record.name,
                    )
                )
            else:
                record.write(
                    {
                        "last_error": _(
                            "Unexpected answer from OpenMES to the cancellation."
                        )
                    }
                )
        return busy

    @api.model
    def _cron_openmes_send(self):
        # sudo: the cron user is not necessarily a member of every company.
        """
        Summary: Cron: send the waiting work orders and cancellations of every enabled
                 company
        """
        self.env["res.company"]._openmes_cron_each(
            "work order send",
            lambda company: self.sudo()
            .with_company(company)
            ._openmes_cron_send(company),
        )

    @api.model
    def _openmes_cron_send(self, company):
        """
        Summary: Send the work orders of a company that wait, or failed less than
                 MAX_AUTO_ATTEMPTS times, and their pending cancellations
        Parameters: company - res.company
        """
        records = self.search(
            [
                ("company_id", "=", company.id),
                "|",
                "|",
                ("state", "=", "to_send"),
                "&",
                ("state", "=", "error"),
                ("attempt_count", "<", MAX_AUTO_ATTEMPTS),
                "&",
                ("pending_cancel", "=", True),
                ("attempt_count", "<", MAX_AUTO_ATTEMPTS),
            ]
        )
        records._openmes_send()
        records._openmes_send_cancellations()

    # ── Changes from the source document ─────────────────────────────────────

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

    def _openmes_request_update(self, vals):
        """
        Summary: Queue a resend after the source document changed (quantity, dates).
        Parameters: vals - values that changed
        """
        updatable = self.filtered(
            lambda r: r.state != "cancelled"
            and not r.pending_cancel
            and r.mes_status not in MES_TERMINAL_STATUSES
        )
        if not updatable:
            return
        updatable.write(dict(vals, state="to_send", attempt_count=0))
        self.env.ref("openmes_connector.ir_cron_openmes_send").sudo()._trigger()
