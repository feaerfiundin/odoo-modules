# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import api, models

from .rs_report_override import BASE_FLAG


class IrActionsActions(models.Model):
    _inherit = "ir.actions.actions"

    @api.model
    def get_bindings(self, model_name):
        """
        Summary: Print menu entries of a model; the "Name (Odoo)" entries of the
                 substituted reports are shown only in the companies where the substitution is
                 active
        Parameters: model_name - technical name of the model
        Return: Dict of the bindings, as the core method
        """
        result = super().get_bindings(model_name)
        reports = result.get("report")
        if not reports:
            return result
        hidden = self._rs_hidden_base_ids(model_name)
        if hidden:
            result = dict(result)
            result["report"] = [a for a in reports if a.get("id") not in hidden]
            if not result["report"]:
                del result["report"]
        return result

    @api.model
    def _rs_hidden_base_ids(self, model_name):
        """
        Summary: "(Odoo)" entries of a model whose report is not substituted in the
                 current company
        Parameters: model_name - technical name of the model
        Return: Set of ir.actions.report ids
        """
        Report = self.env["ir.actions.report"].sudo().with_context(active_test=False)
        bases = Report.search(
            [
                ("binding_model_id.model", "=", model_name),
                (BASE_FLAG, "=", True),
            ]
        )
        if not bases:
            return set()
        active = (
            self.env["rs.report.override"]
            .sudo()
            .search(
                [
                    ("original_report_name", "in", bases.mapped("report_name")),
                    ("company_id", "=", self.env.company.id),
                ]
            )
        )
        names = set(active.mapped("original_report_name"))
        return set(bases.filtered(lambda b: b.report_name not in names).ids)
