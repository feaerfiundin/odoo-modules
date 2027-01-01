# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Creation, changes, Print menu and deletion of a report."""

import json

from odoo import api, models
from odoo.exceptions import UserError

from .rs_common import EMPTY_DEFINITION


class RsReportLifecycleMixin(models.AbstractModel):
    _name = "rs.report.lifecycle.mixin"
    _description = "Report Studio - Life Cycle"

    # ----- life cycle -----

    @api.model_create_multi
    def create(self, vals_list):
        """
        Summary: Create reports and their first version. From the report page the model
                 comes from setup_model_id, or from the starting document
                 (setup_source), whose definition is copied. Raise UserError without a
                 model
        Parameters: vals_list - list of the values
        Return: The rs.report created
        """
        reports = self.browse()
        default_definition = (
            self.env.context.get("rs_initial_definition") or EMPTY_DEFINITION
        )
        default_comment = self.env.context.get("rs_initial_comment") or self.env._(
            "Initial version"
        )
        for vals in vals_list:
            vals = dict(vals)
            definition, comment = default_definition, default_comment
            kind = vals.get("report_kind") or self.env.context.get(
                "default_report_kind"
            )
            if kind == "layout":
                # Document layouts always work on the company, with their zones.
                vals["model_id"] = self._get_model("res.company").id
                if not self.env.context.get("rs_initial_definition"):
                    definition = json.dumps(self._default_layout_definition())
            source = vals.pop("setup_source", False)
            if vals.get("source_report_id"):
                source = "report:{}".format(vals["source_report_id"])
            elif vals.get("source_action_id"):
                source = "action:{}".format(vals["source_action_id"])
            if source:
                model_name, mode, definition, comment = self._source_values(source)
                vals.update(model_id=self._get_model(model_name).id, report_mode=mode)
            elif not vals.get("model_id") and vals.get("setup_model_id"):
                vals["model_id"] = vals["setup_model_id"]
            if not vals.get("model_id"):
                raise UserError(self.env._("Choose the model or a starting document."))
            report = super().create([vals])
            report._create_version(definition, comment=comment)
            reports |= report
        return reports

    # Report fields copied to the print action.
    _PRINT_FIELDS = (
        "name",
        "active",
        "enabled",
        "in_print_menu",
        "print_name",
        "paperformat_id",
        "print_report_name",
        "attachment_use",
        "attachment",
    )

    def _print_action_vals(self):
        """
        Summary: Print action values. In the Print menu only when active (enabled and
                 not archived) and added
        Return: Dict for the ir.actions.report
        """
        self.ensure_one()
        return {
            "name": self.print_name or self.name,
            "binding_model_id": self.model_id.id
            if self.active and self.enabled and self.in_print_menu
            else False,
            "paperformat_id": self.paperformat_id.id,
            "print_report_name": self.print_report_name or False,
            "attachment_use": self.attachment_use,
            "attachment": self.attachment or False,
        }

    def _check_not_archived(self):
        """
        Summary: Raise UserError when one of the reports is archived: an archived report
                 is read only
        """
        if self.filtered(lambda r: not r.active):
            raise UserError(
                self.env._(
                    "The report is archived: no change is possible. Restore it "
                    "from the archive first."
                )
            )

    def write(self, vals):
        """
        Summary: Write. An archived report accepts only its restore and suspension;
                 archiving also suspends it; the print action follows the print fields.
                 Raise UserError for changes to an archived report
        Parameters: vals - values to write
        Return: The result of the core method
        """
        vals = dict(vals)
        changes = {
            key
            for key in vals
            if key != "active"
            and not key.startswith(("message_", "activity_"))
            and not (key == "enabled" and not vals[key])
        }
        if changes and not vals.get("active"):
            self._check_not_archived()

        # An archived report cannot be enabled before it is restored
        if vals.get("active") is False:
            # Archiving suspends the report.
            vals["enabled"] = False
        elif (
            vals.get("enabled")
            and "active" not in vals
            and self.filtered(lambda r: not r.active)
        ):
            raise UserError(
                self.env._(
                    "An archived report cannot be activated: restore it from the "
                    "archive first (Actions > Unarchive)."
                )
            )

        # The print action follows the print fields
        result = super().write(vals)
        if any(key in vals for key in self._PRINT_FIELDS):
            for report in self.filtered("action_id"):
                report.action_id.sudo().write(report._print_action_vals())
        return result

    def action_add_print_menu(self):
        """
        Summary: Button "Add to Print Menu" (Reports page)
        Return: True
        """
        self.check_access("write")
        if self.filtered(lambda r: r.report_kind != "report"):
            raise UserError(
                self.env._("Only reports can be printed, not blocks or templates.")
            )
        if self.filtered(lambda r: not r.active):
            raise UserError(
                self.env._(
                    "An archived report cannot be in the Print menu: "
                    "restore it first."
                )
            )
        if self.filtered(lambda r: not r.enabled):
            raise UserError(self.env._("The report is not active: activate it first."))
        self.write({"in_print_menu": True})
        return True

    def action_remove_print_menu(self):
        """
        Summary: Button "Remove from Print Menu" (Reports page)
        Return: True
        """
        self.check_access("write")
        self.write({"in_print_menu": False})
        return True

    def unlink(self):
        """
        Summary: Also delete the QWeb views and print actions generated by the report.
                 Versions are deleted by the database (ondelete cascade) without going
                 through rs.report.version.unlink(), which protects them from being
                 deleted one by one
        Return: The result of the core method
        """
        reports = self.sudo()
        views = reports.version_ids.view_id | reports.version_ids.document_view_id
        actions = reports.action_id
        result = super().unlink()
        views.exists().unlink()
        actions.exists().unlink()
        return result
