"""Stock snapshots and material lots pushed to OpenMES, the runs per company and
warehouse, and the cron entry points."""

import logging

import pytz

from odoo import _, api, models
from odoo.tools import float_round

from .openmes_sync_common import (
    CHUNK_LOTS,
    CHUNK_STOCK,
    MAX_ZERO_REFUSALS,
)

_logger = logging.getLogger(__name__)


class OpenmesSyncStockMixin(models.AbstractModel):
    _name = "openmes.sync.stock.mixin"
    _description = "OpenMES Synchronisation - Stock"

    @api.model
    def _stock_rows(self, warehouse, products, materials):
        """
        Summary: Stock on hand of the products and components in the warehouse, one row
                 per item with a reference
        Parameters: warehouse - stock.warehouse
                    products  - product.product
                    materials - product.product
        Return: List of dicts
        """
        items = (products | materials).filtered("default_code")
        groups = self.env["stock.quant"]._read_group(
            [
                ("location_id", "child_of", warehouse.lot_stock_id.id),
                ("product_id", "in", items.ids),
            ],
            ["product_id"],
            ["quantity:sum"],
        )
        on_hand = {product: qty for product, qty in groups}
        rows = []
        # Zero rows are sent on purpose: the import is a snapshot, so an item
        # that ran out in Odoo must also drop to zero in OpenMES.
        for kind, records in (
            ("product_type_code", products),
            ("material_code", materials),
        ):
            for product in records.filtered("default_code"):
                rows.append(
                    {
                        kind: product.default_code,
                        "quantity": max(
                            0.0,
                            float_round(on_hand.get(product, 0.0), precision_digits=4),
                        ),
                        "unit_of_measure": self._unit_name(product),
                    }
                )
        return rows

    # ── Material lots ────────────────────────────────────────────────────────

    @api.model
    def _lot_time_zone(self, warehouse):
        """
        Summary: Time zone of the expiry dates of ``warehouse``: its address's, else the
                 company's, else UTC — never the user's, so the cron and the button send
                 the same date.
        Parameters: warehouse - stock.warehouse
        Return: pytz timezone
        """
        name = warehouse.sudo().partner_id.tz or self.env.company.partner_id.tz or "UTC"
        try:
            return pytz.timezone(name)
        except pytz.UnknownTimeZoneError:
            return pytz.utc

    @api.model
    def _lot_expiry(self, lot, tz=pytz.utc):
        """
        Summary: Expiry date of ``lot`` in ``tz`` as an ISO date, or None.
                 ``expiration_date`` comes with the optional ``product_expiry`` module,
                 which this module does not depend on.
        Parameters: lot - stock.lot
                    tz  - pytz timezone
        Return: String, or None
        """
        if "expiration_date" not in lot._fields or not lot.expiration_date:
            return None
        return pytz.utc.localize(lot.expiration_date).astimezone(tz).date().isoformat()

    @api.model
    def _lot_rows(self, warehouse, materials):
        """
        Summary: Lots of the lot-tracked ``materials`` on hand in ``warehouse``, plus a
                 0 for every lot sent before that is no longer on hand. Returns (rows,
                 {(material_code, lot_number): stock.lot}) for the rows with a quantity.
        Parameters: warehouse - stock.warehouse
                    materials - product.product
        """
        tracked = materials.filtered(lambda p: p.tracking == "lot" and p.default_code)
        rows, lots_by_key = [], {}
        tz = self._lot_time_zone(warehouse)
        if tracked:
            groups = self.env["stock.quant"]._read_group(
                [
                    ("location_id", "child_of", warehouse.lot_stock_id.id),
                    ("product_id", "in", tracked.ids),
                    ("lot_id", "!=", False),
                ],
                ["product_id", "lot_id"],
                ["quantity:sum"],
            )
            for product, lot, qty in sorted(
                groups, key=lambda g: (g[0].default_code, g[1].name)
            ):
                qty = float_round(qty, precision_digits=4)
                key = (product.default_code, lot.name)
                if qty <= 0 or key in lots_by_key:
                    # A negative lot is not stock (a remembered one gets its 0
                    # below); a second product with the same code is ambiguous.
                    continue
                row = {
                    "material_code": product.default_code,
                    "lot_number": lot.name,
                    "quantity_available": qty,
                    "unit_of_measure": self._unit_name(product),
                }
                expiry = self._lot_expiry(lot, tz)
                if expiry:
                    row["expiry_date"] = expiry
                if lot.ref:
                    row["supplier_lot_no"] = lot.ref
                rows.append(row)
                lots_by_key[key] = lot
        for sent in self._lots_sent(warehouse):
            if (sent.material_code, sent.lot_number) not in lots_by_key:
                # No unit: a 0 is a 0 in any unit, and a unit changed in
                # OpenMES meanwhile must not make it fail.
                rows.append(
                    {
                        "material_code": sent.material_code,
                        "lot_number": sent.lot_number,
                        "quantity_available": 0.0,
                    }
                )
        return rows, lots_by_key

    @api.model
    def _lots_sent(self, warehouse):
        """
        Summary: Lots sent to OpenMES for a warehouse of the current company
        Parameters: warehouse - stock.warehouse
        Return: openmes.material.lot.sent
        """
        return (
            self.env["openmes.material.lot.sent"]
            .sudo()
            .search(
                [
                    ("warehouse_id", "=", warehouse.id),
                    ("company_id", "=", self.env.company.id),
                ]
            )
        )

    @api.model
    def _sync_material_lots(self, warehouse, materials):
        """
        Summary: Push the lot balances of ``warehouse``; None when there is nothing to
                 send. A lot with a quantity is remembered BEFORE it is sent (a timeout
                 may still have written it in OpenMES); a 0 is forgotten once OpenMES
                 accepted it. A refused 0 is sent again by the next syncs and given up
                 after MAX_ZERO_REFUSALS refusals, with a line in the log.
        Parameters: warehouse - stock.warehouse
                    materials - product.product
        Return: openmes.sync.log, or None
        """
        rows, lots_by_key = self._lot_rows(warehouse, materials)
        if not rows:
            return None
        Sent = self.env["openmes.material.lot.sent"].sudo()
        sent_by_key = {
            (s.material_code, s.lot_number): s for s in self._lots_sent(warehouse)
        }
        new_keys = set()
        for row in rows:
            key = (row["material_code"], row["lot_number"])
            if not row["quantity_available"]:
                continue
            lot = lots_by_key[key]
            vals = {
                "unit_of_measure": row.get("unit_of_measure"),
                "product_id": lot.product_id.id,
                "lot_id": lot.id,
                "zero_refusals": 0,
            }
            if key in sent_by_key:
                sent_by_key[key].write(vals)
            else:
                sent_by_key[key] = Sent.create(
                    dict(
                        vals,
                        company_id=self.env.company.id,
                        warehouse_id=warehouse.id,
                        material_code=key[0],
                        lot_number=key[1],
                    )
                )
                new_keys.add(key)

        def on_report(part, failed_rows):
            """
            Summary: Update the remembered lots from the report of a chunk: a refused
                     new lot is forgotten, an accepted 0 is forgotten, a refused 0
                     counts a refusal and is given up after MAX_ZERO_REFUSALS
            Parameters: part        - rows of the chunk
                        failed_rows - indexes of the failed rows, None when unknown
            Return: List of log lines
            """
            if failed_rows is None:
                # Which rows failed is unknown: keep every remembered lot, so
                # none of them misses its 0 later.
                return []
            done, notes = Sent, []
            for index, row in enumerate(part):
                key = (row["material_code"], row["lot_number"])
                sent = sent_by_key[key]
                if row["quantity_available"]:
                    if index in failed_rows and key in new_keys:
                        # Refused, so OpenMES does not hold it: no 0 to send later.
                        done |= sent
                elif index not in failed_rows:
                    done |= sent
                elif sent.zero_refusals + 1 >= MAX_ZERO_REFUSALS:
                    done |= sent
                    notes.append(
                        self.env._(
                            "[%(warehouse)s] %(material)s / %(lot)s: the 0 was refused "
                            "%(count)s times and is "
                            "no longer sent; set the lot to 0 in OpenMES.",
                            warehouse=warehouse.openmes_code,
                            material=key[0],
                            lot=key[1],
                            count=MAX_ZERO_REFUSALS,
                        )
                    )
                else:
                    sent.zero_refusals += 1
            done.unlink()
            return notes

        return self._run_import(
            "material_lots",
            "/material-lots/import",
            "lots",
            rows,
            CHUNK_LOTS,
            envelope={"warehouse_code": warehouse.openmes_code},
            row_label=lambda row: f"{row['material_code']} / {row['lot_number']}",
            on_report=on_report,
            error_prefix=f"[{warehouse.openmes_code}] ",
        )

    @api.model
    def _stock_blocked_log(self, warehouse, message):
        """
        Summary: Log a stock snapshot not sent for a warehouse
        Parameters: warehouse - stock.warehouse
                    message   - reason
        Return: openmes.sync.log
        """
        _logger.info(
            "OpenMES stock snapshot of warehouse %s not sent: %s",
            warehouse.openmes_code,
            message,
        )
        return self.env["openmes.sync.log"]._failed("stock", message)

    @api.model
    def _sync_stock(self, products, materials):
        """
        Summary: Push the lot balances and the stock snapshot of each warehouse with an
                 OpenMES code. A warehouse with OpenMES documents not booked yet is
                 skipped: its snapshot would erase that consumption
        Parameters: products  - product.product
                    materials - product.product
        Return: openmes.sync.log, the lot logs folded into one
        """
        logs = lot_logs = self.env["openmes.sync.log"]
        warehouses = self._openmes_warehouses()
        Document = self.env["openmes.stock.document"]
        for warehouse in warehouses:
            # A snapshot replaces the OpenMES balance: sending it before an
            # OpenMES document is booked here would erase that consumption.
            blocking = Document._openmes_blocking(warehouse)
            if blocking:
                names = blocking.mapped("name")
                listed = ", ".join(names[:20]) + (" …" if len(names) > 20 else "")
                logs |= self._stock_blocked_log(
                    warehouse,
                    _(
                        "Stock snapshot of warehouse %(warehouse)s not sent: %(count)s "
                        "OpenMES stock "
                        "document(s) are not booked in Odoo yet (%(documents)s). Fix "
                        "them under "
                        "OpenMES > Stock Documents.",
                        warehouse=warehouse.openmes_code,
                        count=len(names),
                        documents=listed,
                    ),
                )
                continue
            # Lots first: a lot import recomputes the OpenMES warehouse total
            # from the lots, the snapshot then sets it to Odoo's on-hand.
            lot_log = self._sync_material_lots(warehouse, materials)
            if lot_log:
                lot_logs |= lot_log
                logs |= lot_log
            rows = self._stock_rows(warehouse, products, materials)
            if rows:
                logs |= self._run_import(
                    "stock",
                    "/stock/import",
                    "balances",
                    rows,
                    CHUNK_STOCK,
                    envelope={"warehouse_code": warehouse.openmes_code},
                )
        # One "Material lots" entry per run; its lines name the warehouse.
        merged = self._merge_logs(lot_logs)
        return logs - lot_logs + merged

    @api.model
    def _sync_master_data(self):
        """
        Summary: Products → routings → materials → recipes, in dependency order.
        Return: openmes.sync.log
        """
        products = self._manufactured_products()
        boms = self._boms_by_product(products)
        materials = self._materials(boms)
        logs = self.env["openmes.sync.log"]
        # Products whose BoM has operations get their routing below; the rest
        # get a one-step default template so their orders are accepted.
        routed = self.env["product.product"].browse(
            [p.id for p, bom in boms.items() if self._routing_operations(p, bom)]
        )
        product_logs = self.env["openmes.sync.log"]
        if products - routed:
            product_logs |= self._sync_products(
                products - routed, create_default_template=True
            )
        if routed:
            product_logs |= self._sync_products(routed)
        logs |= self._merge_logs(product_logs)
        if routed:
            logs |= self._sync_routings(boms)
        if materials:
            logs |= self._sync_materials(materials)
        if boms:
            logs |= self._sync_boms(boms)
        return logs

    @api.model
    def _merge_logs(self, logs):
        """
        Summary: Fold several logs of one operation into a single entry.
        Parameters: logs - openmes.sync.log
        Return: openmes.sync.log
        """
        if len(logs) < 2:
            return logs
        states = set(logs.mapped("state"))
        merged = logs[0]
        merged.write(
            {
                "state": "success"
                if states == {"success"}
                else ("failed" if states == {"failed"} else "partial"),
                "sent_count": sum(logs.mapped("sent_count")),
                "imported_count": sum(logs.mapped("imported_count")),
                "updated_count": sum(logs.mapped("updated_count")),
                "skipped_count": sum(logs.mapped("skipped_count")),
                "error_count": sum(logs.mapped("error_count")),
                "message": "\n".join(m for m in logs.mapped("message") if m) or False,
            }
        )
        (logs - merged).unlink()
        return merged

    @api.model
    def _openmes_warehouses(self):
        """
        Summary: Warehouses of the current company with an OpenMES code
        Return: stock.warehouse
        """
        return (
            self.env["stock.warehouse"]
            .sudo()
            .search(
                [
                    ("openmes_code", "!=", False),
                    ("company_id", "=", self.env.company.id),
                ]
            )
        )

    @api.model
    def _sync_all_stock(self):
        """
        Summary: Book the OpenMES stock documents first, then push the snapshot of every
                 warehouse that has nothing left to book.
        Return: openmes.sync.log
        """
        document_log, backlog_read = self.env[
            "openmes.stock.document"
        ]._openmes_sync_documents()
        if not backlog_read:
            # Unknown backlog: any snapshot could overwrite unbooked consumption.
            logs = document_log
            if self._openmes_warehouses():
                message = _(
                    "Stock snapshot not sent: the OpenMES stock documents could not be "
                    "booked first, so "
                    "unbooked consumption could be overwritten (%s). Check the scope "
                    "erp:stock:read.",
                    document_log.message,
                )
                _logger.info(
                    "OpenMES stock snapshot not sent: stock documents could not be read"
                )
                logs |= self.env["openmes.sync.log"]._failed("stock", message)
            return logs
        products = self._manufactured_products()
        materials = self._materials(self._boms_by_product(products))
        return document_log | self._sync_stock(products, materials)

    # ── Cron entry points ────────────────────────────────────────────────────

    @api.model
    def _cron_sync_master_data(self):
        """
        Summary: Cron: push the master data of every enabled company
        """
        self.env["res.company"]._openmes_cron_each(
            "master data sync",
            lambda company: self.sudo().with_company(company)._sync_master_data(),
        )

    @api.model
    def _cron_sync_stock(self):
        """
        Summary: Cron: book the documents and push the stock of every enabled company,
                 each one in its own savepoint
        """
        self.env["res.company"]._openmes_cron_each(
            "stock sync",
            lambda company: self.sudo().with_company(company)._sync_all_stock(),
        )
