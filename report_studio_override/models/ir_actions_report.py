# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import api, fields, models

from .rs_report_override import BASE_FLAG


class IrActionsReport(models.Model):
    _inherit = "ir.actions.report"

    rs_base_report = fields.Boolean(
        string="Standard Report Entry (Report Studio)",
        copy=False,
        readonly=True,
        help='Print menu entry "Name (Odoo)" of a substituted report: it '
        "prints the standard report.",
    )
    rs_managed = fields.Boolean(
        string="Report Studio Report",
        compute="_compute_rs_managed",
        search="_search_rs_managed",
    )

    def _rs_action_ids(self):
        """
        Summary: Print actions of the Report Studio reports, archived ones included
        Return: Set of ir.actions.report ids
        """
        reports = self.env["rs.report"].sudo().with_context(active_test=False)
        return set(reports.search([("action_id", "!=", False)]).action_id.ids)

    def _compute_rs_managed(self):
        """
        Summary: Whether the action prints a Report Studio report
        """
        ids = self._rs_action_ids()
        for report in self:
            report.rs_managed = report.id in ids

    def _search_rs_managed(self, operator, value):
        """
        Summary: Search on rs_managed
        Parameters: operator - "=" or "!="
                    value    - value searched
        Return: Domain list, or NotImplemented for other operators
        """
        if operator not in ("=", "!="):
            return NotImplemented
        positive = (operator == "=") == bool(value)
        return [("id", "in" if positive else "not in", list(self._rs_action_ids()))]

    # ----- substitution of the standard reports (rs.report.override) -----

    @api.model
    def _get_report(self, report_ref):
        """
        Summary: Report by reference; by report_name, the standard report and not its
                 "(Odoo)" copy (same report_name): the copy has no attachment and no
                 invoice flag
        Parameters: report_ref - report_name, XML id, id or record
        Return: ir.actions.report
        """
        report = super()._get_report(report_ref)
        if isinstance(report_ref, str) and len(report) == 1 and report[BASE_FLAG]:
            original = report.search(
                [("report_name", "=", report_ref), (BASE_FLAG, "=", False)], limit=1
            )
            report = original or report
        return report

    def unlink(self):
        """
        Summary: Delete the reports and, first, their substitutions through the ORM (see
                 rs.report)
        Return: The result of the core method
        """
        # Substitutions of the deleted reports, through the ORM (see rs.report).
        self.env["rs.report.override"]._unlink_where(
            [("original_report_id", "in", self.ids)]
        )
        return super().unlink()

    def read(self, fields=None, load="_classic_read"):
        """
        Summary: The web client loads a report action with read() and sends its context
                 to the PDF download: the "(Odoo)" entries carry the flag that prints
                 the standard report
        Parameters: fields - fields to read, None for all
                    load   - passed to the core method
        Return: List of dicts, as the core method
        """
        result = super().read(fields, load=load)
        if not fields:
            bases = set(self.filtered(BASE_FLAG).ids)
            for vals in result:
                if vals.get("id") in bases:
                    vals["context"] = {BASE_FLAG: True}
        return result

    def _rs_substitute_ref(self, report_ref, res_ids):
        """
        Summary: report_name of the Report Studio report replacing report_ref, or
                 report_ref itself. The "(Odoo)" entries print the standard report
                 (context flag)
        Parameters: report_ref - reference of the report to print
                    res_ids    - ids of the records, a list or a single id
        Return: Reference of the report to render
        """
        if self.env.context.get(BASE_FLAG) or not report_ref:
            return report_ref
        if isinstance(res_ids, int):
            res_ids = [res_ids]
        report = self._get_report(report_ref)
        substitute = self.env["rs.report.override"]._substitute(report, res_ids)
        return substitute.report_name if substitute else report_ref

    def _render_qweb_pdf(self, report_ref, res_ids=None, data=None):
        """
        Summary: PDF rendering, with the substitute report when there is one
        Parameters: report_ref - reference of the report
                    res_ids    - ids of the records
                    data       - passed to the core method
        Return: The result of the core method
        """
        report_ref = self._rs_substitute_ref(report_ref, res_ids)
        return super()._render_qweb_pdf(report_ref, res_ids=res_ids, data=data)

    def _pre_render_qweb_pdf(self, report_ref, res_ids=None, data=None):
        """
        Summary: PDF pre-rendering (attachments, mail), with the substitute report when
                 there is one
        Parameters: report_ref - reference of the report
                    res_ids    - ids of the records
                    data       - passed to the core method
        Return: The result of the core method
        """
        report_ref = self._rs_substitute_ref(report_ref, res_ids)
        return super()._pre_render_qweb_pdf(report_ref, res_ids=res_ids, data=data)

    def _render_qweb_html(self, report_ref, docids, data=None):
        """
        Summary: HTML rendering (preview), with the substitute report when there is one
        Parameters: report_ref - reference of the report
                    docids     - ids of the records
                    data       - passed to the core method
        Return: The result of the core method
        """
        report_ref = self._rs_substitute_ref(report_ref, docids)
        return super()._render_qweb_html(report_ref, docids, data=data)
