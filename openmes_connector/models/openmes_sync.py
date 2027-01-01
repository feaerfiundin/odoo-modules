"""Master-data push from Odoo to OpenMES: products, materials, recipes, stock.

Scope: products flagged "Manufacture in OpenMES" become OpenMES product types;
the components of their bills of materials become OpenMES materials; each BoM
becomes a recipe; and the on-hand quantities of all of those, per warehouse
with an OpenMES code, are pushed as a stock snapshot. Odoo is the source of
truth for all four, so every push is an idempotent upsert.
"""

import logging
from collections import OrderedDict

from odoo import _, api, models
from odoo.tools import float_round

from .openmes_client import OpenmesApiError
from .openmes_sync_common import (
    EXTERNAL_SYSTEM,
    TRACKING_MAP,
)

_logger = logging.getLogger(__name__)


class OpenmesSync(models.AbstractModel):
    _name = "openmes.sync"
    # Features in mixins, one file each (see their module docstring).
    _inherit = [
        "openmes.sync.master.mixin",
        "openmes.sync.stock.mixin",
    ]
    _description = "OpenMES master data synchronisation"

    # ── Scope ────────────────────────────────────────────────────────────────

    # Everything runs for ``self.env.company``: its products (and the shared
    # ones), its BoMs and its warehouses go to its own OpenMES instance.

    @api.model
    def _manufactured_products(self):
        """
        Summary: Products manufactured in OpenMES, of the current company or shared
        Return: product.product
        """
        return self.env["product.product"].search(
            [
                ("product_tmpl_id.openmes_manufacture", "=", True),
                ("company_id", "in", [False, self.env.company.id]),
            ]
        )

    @api.model
    def _boms_by_product(self, products):
        """
        Summary: Normal bill of materials of each product, for the current company
        Parameters: products - product.product
        Return: Dict product -> mrp.bom, products without BoM left out
        """
        boms = self.env["mrp.bom"]._bom_find(
            products, company_id=self.env.company.id, bom_type="normal"
        )
        return {product: bom for product, bom in boms.items() if bom}

    @api.model
    def _bom_components(self, product, bom):
        """
        Summary: Return {component product: quantity per ONE unit of ``product``}.
        Parameters: product - product.product
                    bom     - mrp.bom
        Return: OrderedDict product -> quantity
        """
        bom_qty = bom.product_uom_id._compute_quantity(
            bom.product_qty, product.uom_id, round=False
        )
        components = OrderedDict()
        if not bom_qty:
            return components
        for line in bom.bom_line_ids:
            if line._skip_bom_line(product):
                continue
            component = line.product_id
            qty = line.product_uom_id._compute_quantity(
                line.product_qty, component.uom_id, round=False
            )
            components[component] = components.get(component, 0.0) + qty / bom_qty
        return components

    @api.model
    def _materials(self, boms_by_product):
        """
        Summary: Components of the bills of materials
        Parameters: boms_by_product - dict product -> mrp.bom
        Return: product.product
        """
        materials = self.env["product.product"]
        for product, bom in boms_by_product.items():
            for component in self._bom_components(product, bom):
                materials |= component
        return materials

    # ── Payloads ─────────────────────────────────────────────────────────────

    @api.model
    def _item_name(self, product):
        """
        Summary: Name sent to OpenMES, without the reference, in the export language
        Parameters: product - product.product
        Return: String, at most 255 characters
        """
        return product.with_context(
            display_default_code=False, lang=self._export_lang()
        ).display_name[:255]

    @api.model
    def _export_lang(self):
        """
        Summary: Language of the texts sent to OpenMES: the company's. The hourly jobs
                 run as the scheduler, without a language (so in English), while a
                 button is pressed by a user in theirs. Names and units that follow
                 whoever runs the sync would flip between "Units" and "Unità" from one
                 run to the next, and OpenMES refuses a quantity whose unit differs from
                 the one it holds.
        Return: String, language code
        """
        return self.env.company.partner_id.lang or "en_US"

    @api.model
    def _unit_name(self, product):
        """
        Summary: Unit name of a product in the export language
        Parameters: product - product.product
        Return: String, at most 20 characters
        """
        return product.uom_id.with_context(lang=self._export_lang()).name[:20]

    @api.model
    def _product_row(self, product):
        """
        Summary: Row of a product for the OpenMES product import
        Parameters: product - product.product
        Return: Dict
        """
        product = product.with_context(lang=self._export_lang())
        return {
            "code": product.default_code,
            "name": self._item_name(product),
            "description": (product.description_sale or "")[:2000] or None,
            "category": product.categ_id.name[:100] if product.categ_id else None,
            "unit_of_measure": self._unit_name(product),
            "external_code": str(product.id),
            "external_system": EXTERNAL_SYSTEM,
            "is_active": bool(product.active),
        }

    @api.model
    def _material_row(self, product):
        # The cost is per company.
        """
        Summary: Row of a component for the OpenMES material import, with its cost as
                 the price
        Parameters: product - product.product
        Return: Dict
        """
        product = product.with_company(self.env.company).with_context(
            lang=self._export_lang()
        )
        row = {
            "code": product.default_code,
            "name": self._item_name(product),
            "category": product.categ_id.name[:100] if product.categ_id else None,
            "unit_of_measure": self._unit_name(product),
            "tracking_type": TRACKING_MAP.get(product.tracking, "none"),
            "external_code": str(product.id),
            "external_system": EXTERNAL_SYSTEM,
            "is_active": bool(product.active),
        }
        if product.standard_price:
            row["unit_price"] = max(
                0.0, float_round(product.standard_price, precision_digits=4)
            )
            row["price_currency"] = (
                product.cost_currency_id or self.env.company.currency_id
            ).name
        return row

    @api.model
    def _split_coded(self, products, label):
        """
        Summary: Split ``products`` into (rows with a code, local error messages).
        Parameters: products - product.product
                    label    - kind of item, for the messages
        Return: Tuple (product.product with a code, list of error messages)
        """
        coded = products.filtered("default_code")
        errors = [
            _(
                "%(kind)s %(product)s skipped: no Internal Reference.",
                kind=label,
                product=p.display_name,
            )
            for p in products - coded
        ]
        return coded, errors

    # ── Runner ───────────────────────────────────────────────────────────────

    @api.model
    def _run_import(
        self,
        operation,
        path,
        list_key,
        rows,
        chunk_size,
        envelope=None,
        local_errors=None,
        explain_error=None,
        row_label=None,
        on_report=None,
        error_prefix="",
    ):
        """
        Summary: Send ``rows`` in chunks and record the outcome in openmes.sync.log.
                 ``explain_error(source_row, error)`` may return text appended to the
                 logged line of a row error (e.g. the Odoo record behind a code).
                 ``row_label(source_row)`` names a row in the log (default: its code).
                 ``on_report(part, failed_rows)`` is called for every chunk OpenMES
                 answered, with the indexes (0-based, in ``part``) of the failed rows,
                 or None when an error names no usable row (it is unknown which rows
                 failed); it may return extra lines for the log. ``error_prefix`` starts
                 every line logged by this call.
        Parameters: operation     - value of openmes.sync.log operation
                    path          - import endpoint
                    list_key      - key of the rows in the payload
                    rows          - rows to send
                    chunk_size    - rows per request
                    envelope      - other keys of the payload
                    local_errors  - errors found before sending
                    explain_error - see above
                    row_label     - see above
                    on_report     - see above
                    error_prefix  - text before each row error
        Return: openmes.sync.log
        """
        client = self.env["openmes.client"].sudo().with_company(self.env.company)
        totals = {"imported": 0, "updated": 0, "skipped": 0}
        errors = list(local_errors or [])
        failed = False

        for offset in range(0, len(rows), chunk_size):
            part = rows[offset : offset + chunk_size]
            body = dict(envelope or {}, **{list_key: part})
            try:
                report = client._post_import(path, body)
            except OpenmesApiError as exc:
                errors.append(f"{error_prefix}{exc}")
                failed = True
                break
            for key in totals:
                totals[key] += report[key]
            failed_rows = set()
            for error in report["errors"]:
                row_no = error.get("row")
                valid = isinstance(row_no, int) and 0 < row_no <= len(part)
                source = part[row_no - 1] if valid else {}
                if valid:
                    failed_rows.add(row_no - 1)
                if row_label and source:
                    label = row_label(source)
                else:
                    label = (
                        source.get("code")
                        or source.get("product_type_code")
                        or source.get("material_code")
                        or "?"
                    )
                field = error.get("field")
                message = error.get("message") or _("Unknown error")
                hint = explain_error(source, error) if explain_error else None
                where = f"{field}: " if field else ""
                errors.append(f"{error_prefix}{label}: {where}{message}{hint or ''}")
            if on_report:
                if any(
                    not isinstance(e.get("row"), int) or not 0 < e["row"] <= len(part)
                    for e in report["errors"]
                ):
                    failed_rows = None
                errors.extend(on_report(part, failed_rows) or [])

        if failed and not any(totals.values()):
            state = "failed"
        elif errors:
            state = "partial"
        else:
            state = "success"
        message = self.env["openmes.sync.log"]._errors_message(errors)

        return (
            self.env["openmes.sync.log"]
            .sudo()
            .create(
                {
                    "company_id": self.env.company.id,
                    "operation": operation,
                    "state": state,
                    "sent_count": len(rows),
                    "imported_count": totals["imported"],
                    "updated_count": totals["updated"],
                    "skipped_count": totals["skipped"],
                    "error_count": len(errors),
                    "message": message or False,
                }
            )
        )
