"""Products, process templates (routings), materials and recipes (bills of
materials) pushed to OpenMES."""

import logging

from odoo import _, api, models
from odoo.tools import float_round, html2plaintext

from .openmes_sync_common import (
    CHUNK_BOMS,
    CHUNK_MATERIALS,
    CHUNK_PRODUCTS,
    CHUNK_ROUTINGS,
    EXTERNAL_SYSTEM,
    MAX_BOM_COMPONENTS,
    MAX_ROUTING_STEPS,
    MAX_STEP_CODE,
    QUOTED_RE,
    STEP_FIELD_RE,
)

_logger = logging.getLogger(__name__)


class OpenmesSyncMasterMixin(models.AbstractModel):
    _name = "openmes.sync.master.mixin"
    _description = "OpenMES Synchronisation - Master Data"

    # ── Operations ───────────────────────────────────────────────────────────

    @api.model
    def _sync_products(self, products, create_default_template=False):
        """
        Summary: Push products. With ``create_default_template`` OpenMES gives a product
                 type that has no process template a one-step one, so orders for it are
                 accepted before anyone models its routing.
        Parameters: products                - product.product
                    create_default_template - ask OpenMES for a default template
        Return: openmes.sync.log
        """
        coded, local_errors = self._split_coded(products, _("Product"))
        rows = [self._product_row(p) for p in coded]
        envelope = {"strategy": "update_or_create", "external_system": EXTERNAL_SYSTEM}
        if create_default_template:
            envelope["create_default_template"] = True
        return self._run_import(
            "products",
            "/products/import",
            "products",
            rows,
            CHUNK_PRODUCTS,
            envelope=envelope,
            local_errors=local_errors,
        )

    @api.model
    def _routing_operations(self, product, bom):
        """
        Summary: Operations of a BoM that apply to the product, in order
        Parameters: product - product.product
                    bom     - mrp.bom
        Return: mrp.routing.workcenter
        """
        return bom.operation_ids.filtered(
            lambda op: not op._skip_operation_line(product)
        ).sorted(lambda op: (op.sequence, op.id))

    @api.model
    def _openmes_workstation_code(self, workcenter):
        """
        Summary: Workstation code of ``workcenter`` for this company's OpenMES. A shared
                 BoM can use another company's work center; its code names a workstation
                 in that company's OpenMES, so it is not sent here.
        Parameters: workcenter - mrp.workcenter
        Return: String, or False
        """
        workcenter = workcenter.sudo()
        if workcenter.company_id and workcenter.company_id != self.env.company:
            return False
        return workcenter.openmes_workstation_code or False

    @api.model
    def _routing_row(self, product, bom):
        """
        Summary: Routing of a product for OpenMES: its line and up to MAX_ROUTING_STEPS
                 steps with their workstations
        Parameters: product - product.product
                    bom     - mrp.bom
        Return: Dict
        """
        line_code = product.product_tmpl_id._openmes_line_code_for(self.env.company)
        if line_code and len(line_code) > MAX_STEP_CODE:
            line_code = False
        steps = []
        for index, operation in enumerate(
            self._routing_operations(product, bom)[:MAX_ROUTING_STEPS], start=1
        ):
            capacity = operation.workcenter_id.default_capacity or 1.0
            step = {
                "step_number": index * 10,
                "name": (operation.name or _("Operation %s", index))[:255],
                # Odoo times one cycle of the work center; OpenMES wants minutes per
                # unit.
                "run_time_per_unit_minutes": float_round(
                    (operation.time_cycle_manual or 0.0) / capacity, precision_digits=4
                ),
            }
            if operation.note:
                step["instruction"] = html2plaintext(operation.note)[:10000] or None
            # Without a code the planner picks the workstation in OpenMES.
            # A changed code changes the routing, so the next sync makes a
            # new version; an unchanged one is skipped by OpenMES.
            workstation_code = self._openmes_workstation_code(operation.workcenter_id)
            if workstation_code:
                step["workstation_code"] = workstation_code
                # The line the product's work orders go to: narrows the
                # lookup when OpenMES has the code on several lines.
                if line_code:
                    step["line_code"] = line_code
            steps.append(step)
        return {
            "product_type_code": product.default_code,
            "template_name": bom.display_name[:255],
            "steps": steps,
        }

    @api.model
    def _sync_routings(self, boms_by_product):
        """
        Summary: Push the routings; errors on a workstation or line name the Odoo work
                 center
        Parameters: boms_by_product - dict product -> mrp.bom
        Return: openmes.sync.log
        """
        rows = []
        names_by_code = {}
        for product, bom in boms_by_product.items():
            operations = self._routing_operations(product, bom)
            if not (product.default_code and operations):
                continue
            rows.append(self._routing_row(product, bom))
            for workcenter in operations[:MAX_ROUTING_STEPS].workcenter_id.sudo():
                code = self._openmes_workstation_code(workcenter)
                if code:
                    names_by_code.setdefault(code, set()).add(workcenter.display_name)

        def explain_error(source, error):
            """
            Summary: Name the Odoo work center behind a workstation/line error
            Parameters: source - source row
                        error  - row error of OpenMES
            Return: String, or None
            """
            match = STEP_FIELD_RE.match(error.get("field") or "")
            if not match:
                return None
            steps = source.get("steps") or []
            row_codes = {step.get("workstation_code") for step in steps} - {None}
            # The code quoted in the message ("Workstation 'WS-1' not found"),
            # else the step the field points at. That fallback assumes the
            # step index is 0-based (Laravel's ``steps.N`` validation keys,
            # i.e. a position in the ``steps`` array we sent); the API docs do
            # not say, so a line error could name the next step's work center
            # if OpenMES ever counted from 1.
            code = next(
                (
                    c
                    for c in QUOTED_RE.findall(error.get("message") or "")
                    if c in row_codes
                ),
                None,
            )
            index = int(match.group(1))
            if not code and index < len(steps):
                code = steps[index].get("workstation_code")
            if not code or code not in names_by_code:
                return None
            return self.env._(
                " (Odoo work center: %(names)s)",
                names=", ".join(sorted(names_by_code[code])),
            )

        return self._run_import(
            "routings",
            "/process-templates/import",
            "templates",
            rows,
            CHUNK_ROUTINGS,
            # A new active version; orders already in production keep the
            # snapshot of the version they started with.
            envelope={"mode": "new_version"},
            explain_error=explain_error,
        )

    @api.model
    def _sync_materials(self, materials):
        """
        Summary: Push the components as materials
        Parameters: materials - product.product
        Return: openmes.sync.log
        """
        coded, local_errors = self._split_coded(materials, _("Component"))
        rows = [self._material_row(p) for p in coded]
        return self._run_import(
            "materials",
            "/materials/import",
            "materials",
            rows,
            CHUNK_MATERIALS,
            envelope={
                "strategy": "update_or_create",
                "external_system": EXTERNAL_SYSTEM,
            },
            local_errors=local_errors,
        )

    @api.model
    def _sync_boms(self, boms_by_product):
        """
        Summary: Push the bills of materials (quantities per one unit of the product);
                 products without a reference were reported by the product sync
        Parameters: boms_by_product - dict product -> mrp.bom
        Return: openmes.sync.log
        """
        rows, local_errors = [], []
        for product, bom in boms_by_product.items():
            if not product.default_code:
                continue  # already reported by the product sync
            components = self._bom_components(product, bom)
            uncoded = [c.display_name for c in components if not c.default_code]
            if uncoded:
                local_errors.append(
                    _(
                        "%(product)s: recipe skipped, components without Internal "
                        "Reference: %(items)s",
                        product=product.default_code,
                        items=", ".join(uncoded),
                    )
                )
                continue
            lines = [
                {
                    "material_code": c.default_code,
                    "quantity_per_unit": float_round(qty, precision_digits=6),
                }
                for c, qty in components.items()
                if qty > 0
            ]
            if not lines:
                continue
            if len(lines) > MAX_BOM_COMPONENTS:
                local_errors.append(
                    _(
                        "%(product)s: recipe skipped, more than %(max)s components.",
                        product=product.default_code,
                        max=MAX_BOM_COMPONENTS,
                    )
                )
                continue
            rows.append(
                {"product_type_code": product.default_code, "components": lines}
            )
        return self._run_import(
            "boms",
            "/boms/import",
            "recipes",
            rows,
            CHUNK_BOMS,
            envelope={"mode": "replace"},
            local_errors=local_errors,
        )
