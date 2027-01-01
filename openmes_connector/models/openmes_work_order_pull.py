"""Status, quantities and change requests of the work orders read back from OpenMES."""

import logging
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.tools import float_compare

from .common import (
    CHANGE_REQUEST_OPEN,
    CHANGE_REQUEST_STATUSES,
    MES_STATUSES,
    MES_TERMINAL_STATUSES,
    in_user_lang,
)
from .openmes_client import OpenmesApiError, parse_iso_datetime

_logger = logging.getLogger(__name__)

# Re-read a little before the last seen change, in case one landed while we
# were paging.
POLL_OVERLAP = timedelta(minutes=2)


class OpenmesWorkOrderPullMixin(models.AbstractModel):
    _name = "openmes.work.order.pull.mixin"
    _description = "OpenMES Work Order - Reading Back"

    # ── Pulling state back ───────────────────────────────────────────────────

    def _openmes_apply_status(self, row):
        """
        Summary: Apply one OpenMES work order state (status pull row or webhook
                 payload).
        Parameters: row - status row
        """
        self.ensure_one()
        vals = {}
        updated = parse_iso_datetime(row.get("updated_at"))
        if updated and self.mes_updated_at:
            if updated < self.mes_updated_at:
                # Out of order (a retried webhook, a re-read): a newer state is applied
                # already.
                return
        status = row.get("status")
        if (
            updated
            and updated == self.mes_updated_at
            and self.mes_status in MES_TERMINAL_STATUSES
            and status
            and status not in MES_TERMINAL_STATUSES
        ):
            # Timestamps have whole seconds: the last progress event and the
            # completion can share one and arrive in either order.
            return
        if updated and updated != self.mes_updated_at:
            vals["mes_updated_at"] = updated
        if status in dict(MES_STATUSES) and status != self.mes_status:
            vals["mes_status"] = status
        if row.get("id") and int(row["id"]) != self.mes_id:
            vals["mes_id"] = int(row["id"])
        for key in ("produced_qty", "planned_qty"):
            value = row.get(key)
            if value is None:
                continue
            target = "produced_qty" if key == "produced_qty" else "mes_planned_qty"
            if float_compare(float(value), self[target], precision_digits=4):
                vals[target] = float(value)
        completed = parse_iso_datetime(row.get("completed_at"))
        if completed != self.completed_at:
            vals["completed_at"] = completed
        if status == "CANCELLED" and self.state != "cancelled":
            vals["state"] = "cancelled"
        if not vals:
            return
        self.write(vals)
        if "mes_status" in vals:
            self._post_on_source(
                _(
                    "OpenMES work order %(order)s is now %(status)s (produced "
                    "%(produced)s of %(planned)s %(uom)s).",
                    order=self.name,
                    status=dict(
                        in_user_lang(self)
                        ._fields["mes_status"]
                        ._description_selection(in_user_lang(self).env)
                    )[self.mes_status],
                    produced=self.produced_qty,
                    planned=self.mes_planned_qty or self.planned_qty,
                    uom=in_user_lang(self.product_uom_id).name,
                )
            )
        if vals.get("mes_status") == "DONE" and self.production_id:
            # By source, not by the current mode: MO work orders created before
            # a switch back to sale lines still close their MO.
            self._openmes_finish_production()

    def _openmes_apply_change_request(self, row):
        """
        Summary: Store the new status of the change request of the work order and post
                 it on the source document (applied, approved or rejected)
        Parameters: row - change request from OpenMES
        """
        self.ensure_one()
        status = row.get("status")
        if (
            status not in dict(CHANGE_REQUEST_STATUSES)
            or status == self.change_request_status
        ):
            return
        self.write({"change_request_status": status})
        cancellation = self.change_request_type == "CANCEL"
        if status == "APPLIED":
            message = (
                _(
                    "OpenMES applied the cancellation of work order %(order)s.",
                    order=self.name,
                )
                if cancellation
                else _(
                    "OpenMES applied the change of work order %(order)s.",
                    order=self.name,
                )
            )
        elif status == "APPROVED":
            message = (
                _(
                    "OpenMES approved the cancellation of work order %(order)s.",
                    order=self.name,
                )
                if cancellation
                else _(
                    "OpenMES approved the change of work order %(order)s.",
                    order=self.name,
                )
            )
        elif status == "REJECTED":
            reason = row.get("rejection_reason") or _("no reason given")
            message = (
                _(
                    "OpenMES rejected the cancellation of work order %(order)s: "
                    "%(reason)s",
                    order=self.name,
                    reason=reason,
                )
                if cancellation
                else _(
                    "OpenMES rejected the change of work order %(order)s: %(reason)s",
                    order=self.name,
                    reason=reason,
                )
            )
        else:
            return
        self._post_on_source(message)

    def _openmes_apply_pulled(self, apply, row, feed):
        """
        Summary: Apply one row of a feed in a savepoint. A row with values of the wrong
                 type (a quantity or an id that is not a number) is logged and skipped,
                 so it never blocks the feed of the company for good
        Parameters: apply - method of this record applying the row
                    row   - dict, the row
                    feed  - name of the feed, for the log
        """
        try:
            with self.env.cr.savepoint():
                apply(row)
        except (ValueError, TypeError, OverflowError):
            self.env.invalidate_all()
            # Ids only: the row may name a customer.
            _logger.warning(
                "OpenMES %s: row of work order %s skipped, invalid values",
                feed,
                self.id,
            )

    @api.model
    def _openmes_since(self, company, field, records, date_field):
        """
        Summary: Start of a pull: the stored date, or the earliest date of the records,
                 minus POLL_OVERLAP
        Parameters: company    - res.company
                    field      - field of the company holding the date
                    records    - records followed
                    date_field - their date used without a stored date
        Return: Tuple (stored date or False, datetime to pull from)
        """
        stored = company.sudo()[field]
        if stored:
            return stored, stored - POLL_OVERLAP
        dates = [d for d in records.mapped(date_field) if d]
        return False, (min(dates) if dates else fields.Datetime.now()) - POLL_OVERLAP

    @api.model
    def _cron_openmes_pull_status(self):
        """
        Summary: Cron: pull the statuses and change requests of every enabled company
        """

        def pull(company):
            """
            Summary: Pull the statuses and change requests of a company
            Parameters: company - res.company
            """
            model = self.sudo().with_company(company)
            client = model.env["openmes.client"]
            model._openmes_pull_orders(client)
            model._openmes_pull_change_requests(client)

        self.env["res.company"]._openmes_cron_each("status pull", pull)

    @api.model
    def _openmes_pull_orders(self, client):
        """
        Summary: Apply the statuses of the work orders OpenMES knows and that are not
                 finished (also those with an update queued or a cancellation waiting
                 for approval), for the client's company only (another company's
                 instance may use the same numbers). The pull date advances only when
                 every page was read
        Parameters: client - openmes.client of the company
        """
        company = client.env.company
        tracked = self.sudo().search(
            [
                ("company_id", "=", company.id),
                ("mes_status", "not in", MES_TERMINAL_STATUSES),
                "|",
                ("state", "=", "sent"),
                ("mes_id", "!=", 0),
            ]
        )
        if not tracked:
            return
        stored, since = self._openmes_since(
            company, "openmes_status_since", tracked, "sent_date"
        )
        by_name = {record.name: record for record in tracked}
        latest = stored

        def rows():
            """
            Summary: Rows of the completion export; an OpenMES without the multi-status
                     export (422) is asked once per status
            Return: Generator of dicts
            """
            params = {"since": since.strftime("%Y-%m-%dT%H:%M:%SZ")}
            try:
                yield from client._iter_export(
                    "/production/completions", dict(params, status="all")
                )
            except OpenmesApiError as exc:
                if exc.status_code != 422:
                    raise
                # OpenMES before multi-status export: one request per status.
                for status, _label in MES_STATUSES:
                    yield from client._iter_export(
                        "/production/completions", dict(params, status=status)
                    )

        try:
            for row in rows():
                updated = parse_iso_datetime(row.get("updated_at"))
                if updated and (not latest or updated > latest):
                    latest = updated
                order_no = row.get("order_no")
                record = by_name.get(order_no) if isinstance(order_no, str) else None
                if record:
                    record._openmes_apply_pulled(
                        record._openmes_apply_status, row, "status pull"
                    )
        except OpenmesApiError as exc:
            _logger.warning("OpenMES status pull failed: %s", exc)
            return

        if latest and latest != stored:
            company.sudo().openmes_status_since = latest

    @api.model
    def _openmes_pull_change_requests(self, client):
        """
        Summary: Apply the change requests of the work orders whose request is open, for
                 the client's company only
        Parameters: client - openmes.client of the company
        """
        company = client.env.company
        tracked = self.sudo().search(
            [
                ("company_id", "=", company.id),
                ("change_request_id", "!=", 0),
                ("change_request_status", "in", CHANGE_REQUEST_OPEN),
            ]
        )
        if not tracked:
            return
        stored, since = self._openmes_since(
            company, "openmes_cr_since", tracked, "write_date"
        )
        by_id = {record.change_request_id: record for record in tracked}
        latest = stored
        try:
            for row in client._iter_export(
                "/change-requests", {"since": since.strftime("%Y-%m-%dT%H:%M:%SZ")}
            ):
                updated = parse_iso_datetime(row.get("updated_at"))
                if updated and (not latest or updated > latest):
                    latest = updated
                mes_id = row.get("id")
                record = by_id.get(mes_id) if isinstance(mes_id, int) else None
                if record:
                    record._openmes_apply_pulled(
                        record._openmes_apply_change_request, row, "change-request pull"
                    )
        except OpenmesApiError as exc:
            # 404 = OpenMES without the change-request feed; nothing to follow.
            if exc.status_code != 404:
                _logger.warning("OpenMES change-request pull failed: %s", exc)
            return
        if latest and latest != stored:
            company.sudo().openmes_cr_since = latest
