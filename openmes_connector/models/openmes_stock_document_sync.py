"""Acknowledgements sent to OpenMES after the commit, and the runs (crons and
buttons) that fetch, book and acknowledge the stock documents."""

import logging

from odoo import _, api, fields, models

from .openmes_client import OpenmesApiError
from .openmes_stock_document_common import (
    BOOKING_LOCK_KEY,
    MAX_AUTO_ATTEMPTS,
    UNBOOKED_STATES,
)

_logger = logging.getLogger(__name__)


class OpenmesStockDocumentSyncMixin(models.AbstractModel):
    _name = "openmes.stock.document.sync.mixin"
    _description = "OpenMES Stock Document - Acknowledging and Runs"

    # ── Acknowledging ────────────────────────────────────────────────────────

    def _openmes_acknowledge(self):
        """
        Summary: Send the acknowledgement; on failure keep the document booked so the
                 next run only re-sends it.
        """
        for record in self:
            client = self.env["openmes.client"].sudo().with_company(record.company_id)
            try:
                client._ack_stock_document(record.mes_id, record.erp_reference)
            except OpenmesApiError as exc:
                if exc.status_code == 404:
                    # Permanent: OpenMES does not know the id (or it is another
                    # tenant's). No automatic retry; Retry still re-sends it.
                    record.write(
                        {
                            "ack_error": _(
                                "OpenMES does not know this document (HTTP 404); it is "
                                "not acknowledged "
                                "automatically any more. Check the document in OpenMES."
                            ),
                            "attempt_count": MAX_AUTO_ATTEMPTS,
                        }
                    )
                else:
                    record.write(
                        {
                            "ack_error": str(exc),
                            "attempt_count": record.attempt_count + 1,
                        }
                    )
                continue
            record.write(
                {
                    "state": "acked",
                    "acked_at": fields.Datetime.now(),
                    "ack_error": False,
                    "attempt_count": 0,
                }
            )

    # ── Entry points ─────────────────────────────────────────────────────────

    @api.model
    def _openmes_trigger_acknowledge(self):
        """
        Summary: Ask the acknowledgement cron to run. An acknowledgement takes the
                 document off the OpenMES backlog for good, so it must never be sent for
                 a booking that could still be rolled back (a serialization failure
                 replays the request, and the replay would no longer see the document).
                 The trigger is a record written in this transaction: the cron sees it
                 only once the bookings are committed, and never if they are rolled back
        """
        self.env.ref(
            "openmes_connector.ir_cron_openmes_stock_document_ack"
        ).sudo()._trigger()

    @api.model
    def _openmes_acknowledge_pending(self):
        """
        Summary: Send the acknowledgements of the booked documents of
                 ``self.env.company`` (up to the automatic attempts) and log the outcome
        Return: openmes.sync.log, empty when there was nothing to acknowledge
        """
        company = self.env.company
        to_ack = self.sudo().search(
            [
                ("company_id", "=", company.id),
                ("state", "=", "booked"),
                ("attempt_count", "<", MAX_AUTO_ATTEMPTS),
            ]
        )
        if not to_ack:
            return self.env["openmes.sync.log"]
        to_ack._openmes_acknowledge()
        errors = [
            f"{doc.name}: {doc.ack_error}"
            for doc in to_ack
            if doc.state == "booked" and doc.ack_error
        ]
        SyncLog = self.env["openmes.sync.log"]
        return SyncLog.sudo().create(
            {
                "company_id": company.id,
                "operation": "stock_documents",
                "state": "partial" if errors else "success",
                "sent_count": len(to_ack),
                "updated_count": len(to_ack.filtered(lambda d: d.state == "acked")),
                "error_count": len(errors),
                "message": SyncLog._errors_message(errors) or False,
            }
        )

    @api.model
    def _openmes_try_lock(self):
        """
        Summary: Transaction-level advisory lock: one run books at a time, until its
                 transaction ends. The acknowledgements are sent by their own cron,
                 without the lock: two of them at the same time are harmless (an ack is
                 idempotent in OpenMES and the document row write serialises them).
        Return: Boolean, True when the lock was taken
        """
        self.env.cr.execute("SELECT pg_try_advisory_xact_lock(%s)", (BOOKING_LOCK_KEY,))
        return self.env.cr.fetchone()[0]

    @api.model
    def _openmes_failed_log(self, message):
        """
        Summary: Log a failed run
        Parameters: message - text of the error
        Return: openmes.sync.log
        """
        return self.env["openmes.sync.log"]._failed("stock_documents", message)

    @api.model
    def _openmes_sync_documents(self):
        """
        Summary: Fetch and book the documents of ``self.env.company``; the booked ones
                 are acknowledged by their own cron after the commit. Returns ``(sync
                 log, backlog_read)``; ``backlog_read`` is False when the backlog could
                 not be read or booked (OpenMES unreachable, or another run is booking
                 right now).
        Return: Tuple (openmes.sync.log, Boolean)
        """
        company = self.env.company
        Document = self.sudo().with_company(company)
        if not self._openmes_try_lock():
            return self._openmes_failed_log(
                _(
                    "Another run is booking the OpenMES stock documents right now; "
                    "skipped."
                )
            ), False
        try:
            fetched, fetch_errors = Document._openmes_fetch()
        except OpenmesApiError as exc:
            return self._openmes_failed_log(
                _("Stock documents could not be read from OpenMES: %s", exc)
            ), False

        # Only what is still on the backlog is booked: a document that left it
        # was acknowledged in OpenMES by someone else (e.g. booked by hand),
        # so booking it here would count it twice.
        # Skipped when a row could not be read: it may be one of them.
        gone = Document
        if not fetch_errors:
            gone = Document.search(
                [
                    ("company_id", "=", company.id),
                    ("state", "in", UNBOOKED_STATES),
                    ("id", "not in", fetched.ids),
                ]
            )
        gone._openmes_mark_external()
        to_book = fetched.filtered(lambda d: d.state in UNBOOKED_STATES)
        to_book._openmes_book()
        if Document.search_count(
            [
                ("company_id", "=", company.id),
                ("state", "=", "booked"),
                ("attempt_count", "<", MAX_AUTO_ATTEMPTS),
            ],
            limit=1,
        ):
            self._openmes_trigger_acknowledge()

        errors = list(fetch_errors) + [
            f"{doc.name}: {doc.error_message}"
            for doc in fetched
            if doc.state == "error" and doc.error_message
        ]
        message = self.env["openmes.sync.log"]._errors_message(errors)
        log = (
            self.env["openmes.sync.log"]
            .sudo()
            .create(
                {
                    "company_id": company.id,
                    "operation": "stock_documents",
                    "state": "partial" if errors else "success",
                    "sent_count": len(fetched),
                    "imported_count": len(
                        to_book.filtered(lambda d: d.state in ("booked", "acked"))
                    ),
                    "skipped_count": len(gone),
                    "error_count": len(errors),
                    "message": message or False,
                }
            )
        )
        return log, True

    @api.model
    def _openmes_blocking(self, warehouse):
        """
        Summary: Documents of ``warehouse`` that are not in Odoo's stock yet.
        Parameters: warehouse - stock.warehouse
        Return: openmes.stock.document
        """
        code = warehouse.openmes_code
        domain = [("warehouse_id", "=", warehouse.id)]
        if code:
            domain = (
                ["|", "|"]
                + domain
                + [("warehouse_code", "=", code), ("warehouse_erp_code", "=", code)]
            )
        return self.sudo().search(
            [
                ("state", "in", UNBOOKED_STATES),
                ("company_id", "=", warehouse.company_id.id),
            ]
            + domain
        )

    @api.model
    def _cron_openmes_stock_documents(self):
        """
        Summary: Cron: fetch and book the documents of every enabled company, each one
                 in its own savepoint; the acknowledgements follow with their own cron
        """
        self.env["res.company"]._openmes_cron_each(
            "stock document run",
            lambda company: self.sudo().with_company(company)._openmes_sync_documents(),
        )

    @api.model
    def _cron_openmes_acknowledge_documents(self):
        """
        Summary: Cron: send the acknowledgements of the booked documents of every
                 enabled company, each one in its own savepoint. Triggered after each
                 booking; its interval re-sends the failed ones
        """
        self.env["res.company"]._openmes_cron_each(
            "stock document acknowledgement",
            lambda company: self.sudo()
            .with_company(company)
            ._openmes_acknowledge_pending(),
        )
