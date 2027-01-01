"""Stock documents read from the OpenMES backlog and stored in Odoo."""

import logging
import math

from odoo import _, api, models

from .openmes_client import parse_iso_datetime
from .openmes_stock_document_common import (
    DOCUMENT_TYPES,
)

_logger = logging.getLogger(__name__)


class OpenmesStockDocumentFetchMixin(models.AbstractModel):
    _name = "openmes.stock.document.fetch.mixin"
    _description = "OpenMES Stock Document - Fetching"

    # ── Fetching ─────────────────────────────────────────────────────────────

    @api.model
    def _openmes_find_warehouse(self, codes, company=None):
        """
        Summary: Warehouses of ``company`` (default: the current one) with one of
                 ``codes``.
        Parameters: codes   - OpenMES warehouse codes
                    company - res.company, the current one by default
        Return: stock.warehouse
        """
        codes = [c for c in codes if c]
        if not codes:
            return self.env["stock.warehouse"]
        company = company or self.env.company
        return (
            self.env["stock.warehouse"]
            .sudo()
            .search([("openmes_code", "in", codes), ("company_id", "=", company.id)])
        )

    @staticmethod
    def _openmes_float(value):
        """
        Summary: ``value`` as a float, ``None`` when it is not a finite number ("nan"
                 and "inf" cannot be booked, nor stored as a quantity).
        Parameters: value - value from OpenMES
        Return: Float, or None
        """
        if value is None or isinstance(value, bool):
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if math.isfinite(number) else None

    @api.model
    def _openmes_header_vals(self, row):
        """
        Summary: Values of a document and its lines from a backlog row: type, warehouse
                 and work order of the current company, lines with quantities and lots
        Parameters: row - document row from OpenMES
        Return: Dict
        """
        mes_type = row.get("type") or False
        warehouses = self._openmes_find_warehouse(
            [row.get("warehouse_code"), row.get("warehouse_erp_code")]
        )
        work_order = self.env["openmes.work.order"]
        if row.get("work_order_no"):
            work_order = work_order.sudo().search(
                [
                    ("name", "=", row["work_order_no"]),
                    ("company_id", "=", self.env.company.id),
                ],
                limit=1,
            )
        lines = [line for line in (row.get("lines") or []) if isinstance(line, dict)]
        return {
            "name": (row.get("document_no") or str(row["id"]))[:255],
            "document_type": mes_type if mes_type in dict(DOCUMENT_TYPES) else False,
            "mes_type": mes_type,
            "direction": row.get("direction")
            if row.get("direction") in ("in", "out")
            else False,
            "posted_at": parse_iso_datetime(row.get("posted_at")),
            "warehouse_code": row.get("warehouse_code") or False,
            "warehouse_erp_code": row.get("warehouse_erp_code") or False,
            "warehouse_id": warehouses.id if len(warehouses) == 1 else False,
            "work_order_no": row.get("work_order_no") or False,
            "work_order_id": work_order.id,
            "production_id": work_order.production_id.id,
            "line_ids": [(5, 0, 0)]
            + [
                (
                    0,
                    0,
                    {
                        "material_code": line.get("material_code") or False,
                        "product_type_code": line.get("product_type_code") or False,
                        "lot_number": line.get("lot_number") or False,
                        "quantity": self._openmes_float(line.get("quantity")) or 0.0,
                        "invalid_quantity": (
                            str(line.get("quantity"))[:64]
                            if self._openmes_float(line.get("quantity")) is None
                            else False
                        ),
                        "unit_of_measure": line.get("unit_of_measure") or False,
                        "notes": line.get("notes") or False,
                    },
                )
                for line in lines
            ],
        }

    @api.model
    def _openmes_fetch(self):
        """
        Summary: Store the OpenMES backlog. Returns ``(documents on the backlog, error
                 messages)``; raises OpenmesApiError when it cannot be read.
        Return: Tuple (openmes.stock.document, list of error messages)
        """
        client = self.env["openmes.client"].sudo().with_company(self.env.company)
        # Every page first: acknowledging while paging would shift the
        # unsynced_only cursor and skip documents.
        rows = list(client._iter_export("/stock-documents", {"unsynced_only": 1}))
        Document = self.sudo().browse()
        errors = []
        fetched = Document
        for row in rows:
            try:
                mes_id = int(row["id"])
                if mes_id <= 0:
                    raise ValueError(mes_id)
            except (TypeError, ValueError, KeyError):
                label = row.get("document_no") if isinstance(row, dict) else None
                errors.append(
                    _(
                        "A stock document without a valid id was skipped (%s).",
                        label or "?",
                    )
                )
                continue
            try:
                with self.env.cr.savepoint():
                    fetched |= self._openmes_store_row(mes_id, row)
            except Exception:
                # One malformed row must not stop the backlog (and every
                # stock snapshot) for good.
                _logger.exception("Storing OpenMES stock document %s failed", mes_id)
                self.env.invalidate_all()
                errors.append(
                    _(
                        "Stock document %s could not be read; see the server log.",
                        mes_id,
                    )
                )
        return fetched, errors

    @api.model
    def _openmes_store_row(self, mes_id, row):
        """
        Summary: Store a backlog row: a booked document waits for its acknowledgement
                 only, an acknowledged one whose ack OpenMES lost is sent again (never
                 booked again), any other is updated and pending, a new one is created
        Parameters: mes_id - id of the document in OpenMES
                    row    - document row
        Return: openmes.stock.document
        """
        Document = self.sudo()
        company = self.env.company
        document = Document.search(
            [("mes_id", "=", mes_id), ("company_id", "=", company.id)]
        )
        if document and document.state == "booked":
            pass  # booked here already; only the acknowledgement is missing
        elif document and document.state == "acked" and document.handling != "external":
            # OpenMES lost our acknowledgement: send it again, never rebook.
            document.write({"state": "booked", "attempt_count": 0})
        elif document:
            document.write(
                dict(
                    self._openmes_header_vals(row),
                    state="pending",
                    handling=False,
                    error_message=False,
                )
            )
        else:
            document = Document.create(
                dict(
                    self._openmes_header_vals(row), mes_id=mes_id, company_id=company.id
                )
            )
        return document
