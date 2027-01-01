# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Access rights of the editor, and compilation of a definition into QWeb views
and the print action."""

from odoo import models
from odoo.exceptions import UserError

from ..lib.compiler import CompileError, compile_layout_templates, compile_templates
from .rs_common import _is_qweb_definition


class RsReportCompileMixin(models.AbstractModel):
    _name = "rs.report.compile.mixin"
    _description = "Report Studio - Access and Compilation"

    # ----- access rights -----

    def _check_editable(self):
        """
        Summary: The report can be changed: write access and not archived; raise
                 AccessError or UserError otherwise
        """
        self.ensure_one()
        self.check_access("write")
        self._check_not_archived()

    def _check_model_access(self):
        """
        Summary: Users can only work on reports of models they can read; raise
                 AccessError otherwise
        """
        self.ensure_one()
        self.env[self.model_name].check_access("read")

    def _can_edit_qweb(self):
        """
        Summary: Whether the user can edit free QWeb. Free QWeb can run code on the
                 server (e.g. o.sudo().write(...)): like the QWeb views of Odoo, system
                 administrators only
        Return: Boolean
        """
        return self.env.user.has_group("base.group_system")

    def _check_definition_permission(self, definition):
        """
        Summary: Raise UserError when the definition is free QWeb and the user cannot
                 edit it
        Parameters: definition - JSON string
        """
        if _is_qweb_definition(definition) and not self._can_edit_qweb():
            raise UserError(
                self.env._("Only Report Studio Administrators can edit free QWeb.")
            )

    # ----- compilation, views and print action -----

    def _resolve_field(self, model_name, path):
        """
        Summary: Type and comodel of a field path, for the compiler
        Parameters: model_name - technical name of the model
                    path       - dotted field path
        Return: Tuple (type, comodel), None when the path is not valid
        """
        current = model_name
        ftype = comodel = None
        parts = path.split(".")
        for index, part in enumerate(parts):
            if current not in self.env:
                return None
            field = self.env[current]._fields.get(part)
            if not field:
                return None
            ftype = field.type
            comodel = field.comodel_name if field.relational else None
            if index < len(parts) - 1:
                if not field.relational:
                    return None
                current = comodel
        return ftype, comodel

    def _gettext(self, text):
        """
        Summary: Translate a compiler message in the user interface language. The visual
                 view is rendered in the language being edited (render_canvas), while
                 its placeholders and errors belong to the editor: rs_ui_lang keeps the
                 language of the user interface
        Parameters: text - English message
        Return: String
        """
        ui_lang = self.env.context.get("rs_ui_lang")
        env = self.with_context(lang=ui_lang).env if ui_lang else self.env
        return env._(text)

    def _compile(self, definition, report_key, annotate=False):
        """
        Summary: Compile the definition into QWeb templates; errors are raised as
                 UserError, in the user language
        Parameters: definition - JSON string
                    report_key - key of the main template
                    annotate   - mark the blocks for the editor
        Return: List of (key, xml)
        """
        self.ensure_one()
        if self.report_kind == "layout":
            try:
                return compile_layout_templates(
                    definition,
                    report_key,
                    resolver=self._resolve_field,
                    annotate=annotate,
                    gettext=self._gettext,
                )
            except CompileError as exc:
                raise UserError(
                    self.env._(
                        "Invalid document layout: %s", exc.translate(self._gettext)
                    )
                ) from exc
        try:
            return compile_templates(
                definition,
                self.model_name,
                report_key,
                resolver=self._resolve_field,
                annotate=annotate,
                gettext=self._gettext,
                # Only reports use templates (a block or a template cannot).
                templates=self._template_info if self.report_kind == "report" else None,
            )
        except CompileError as exc:
            raise UserError(
                self.env._(
                    "Invalid report definition: %s", exc.translate(self._gettext)
                )
            ) from exc

    def _create_qweb_views(self, name, templates):
        """
        Summary: One QWeb view per template; the first one is the main one
        Parameters: name      - name of the views
                    templates - list of (key, xml)
        Return: List of ir.ui.view
        """
        return [
            self._create_qweb_view(name if index == 0 else f"{name} - page", key, arch)
            for index, (key, arch) in enumerate(templates)
        ]

    def _create_qweb_view(self, name, key, arch):
        """
        Summary: Create a QWeb view (sudo: the templates come from the compiler, which
                 validates every value)
        Parameters: name - name of the view
                    key  - key of the template
                    arch - QWeb of the template
        Return: The ir.ui.view
        """
        return (
            self.env["ir.ui.view"]
            .sudo()
            .create(
                {
                    "name": name,
                    "type": "qweb",
                    "key": key,
                    "arch": arch,
                }
            )
        )

    def _create_print_action(self, report_key, **vals):
        """
        Summary: PDF print action of the report model for a template
        Parameters: report_key - key of the template
                    vals       - other values of the action
        Return: The ir.actions.report (sudo)
        """
        return (
            self.env["ir.actions.report"]
            .sudo()
            .create(
                {
                    **vals,
                    "model": self.model_name,
                    "report_type": "qweb-pdf",
                    "report_name": report_key,
                }
            )
        )

    def _ensure_report_action(self, report_key):
        """
        Summary: Create the print action on first use, then point it to the active
                 version
        Parameters: report_key - key of the active template
        """
        self.ensure_one()
        if self.report_kind != "report":
            return
        if self.action_id:
            self.action_id.sudo().write({"report_name": report_key})
            return
        self.action_id = self._create_print_action(
            report_key, **self._print_action_vals(), binding_type="report"
        )
