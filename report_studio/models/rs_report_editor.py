# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Languages, labels, models, fields and sources offered by the editor."""

from odoo import api, models
from odoo.exceptions import UserError


class RsReportEditorMixin(models.AbstractModel):
    _name = "rs.report.editor.mixin"
    _description = "Report Studio - Editor Data"

    # ----- languages -----

    def _active_lang_codes(self):
        """
        Summary: Codes of the active languages
        Return: List of strings
        """
        return [code for code, _name in self.env["res.lang"].get_installed()]

    @api.model
    def _main_lang(self):
        """
        Summary: Main Odoo language: the default one of contacts, then the company one,
                 then the first active one
        Return: String, language code
        """
        codes = self._active_lang_codes()
        for code in (
            self.env["ir.default"]._get("res.partner", "lang"),
            self.env.company.partner_id.lang,
        ):
            if code in codes:
                return code
        return codes[0] if codes else "en_US"

    @api.model
    def get_languages(self):
        """
        Summary: Languages for the editor: the active ones in Odoo and the main one
        Return: Dict {main, langs: [{code, name}]}
        """
        return {
            "main": self._main_lang(),
            "langs": [
                {"code": code, "name": name}
                for code, name in self.env["res.lang"].get_installed()
            ],
        }

    # ----- data for the editor -----

    @api.model
    def get_editor_labels(self):
        """
        Summary: Labels of the editor, translated on the server. Short common words
                 (Table, Solid, Top...) would get the translation of other modules in
                 the web client, where JS translations are global; Python translations
                 are per module, so these stay the module's own
        Return: Dict {key: label}
        """
        _ = self.env._
        return {
            "groups": {
                "content": _("Content"),
                "custom": _("Custom Content"),
                "layout": _("Layout"),
            },
            "blocks": {
                "text": _("Text"),
                "field": _("Field"),
                "table": _("Table"),
                "section": _("Section"),
                "columns": _("Columns"),
                "column": _("Column"),
                "grid": _("Grid"),
                "cell": _("Cell"),
                "if": _("Condition"),
                "separator": _("Separator"),
                "spacer": _("Spacer"),
                "page_break": _("Page Break"),
                "template": _("Template"),
                "shape": _("Shape"),
                "page_number": _("Page Number"),
                "zone": _("Zone"),
                "doc_content": _("Document Content"),
                "layout_group": _("Document Layout"),
                # Default text of a new Page Number block ("Page 1 / 3").
                "page_word": _("Page"),
            },
            "zones": {
                "header": _("Header (every page)"),
                "before": _("Before the document"),
                "after": _("After the document"),
                "footer": _("Footer (every page)"),
            },
            "shapes": {
                "wave": _("Wave"),
                "bubbles": _("Bubbles"),
                "diagonal": _("Diagonal band"),
                "band": _("Straight band"),
                "svg": _("SVG image (imported)"),
            },
            "company_colors": {
                "primary": _("Primary color of the company"),
                "secondary": _("Secondary color of the company"),
                "primary_value": self.env.company.primary_color or "#000000",
                "secondary_value": self.env.company.secondary_color or "#000000",
            },
            "margins": {
                "top": _("Top"),
                "right": _("Right"),
                "bottom": _("Bottom"),
                "left": _("Left"),
            },
            "aligns": {
                "left": _("Left"),
                "center": _("Center"),
                "right": _("Right"),
                "justify": _("Justify"),
            },
            "separators": {
                "solid": _("Solid"),
                "dashed": _("Dashed"),
                "dotted": _("Dotted"),
            },
            "borders": {
                "solid": _("Single"),
                "double": _("Double"),
                "dashed": _("Dashed"),
                "dotted": _("Dotted"),
            },
            "border_presets": {
                "all": _("All"),
                "none": _("No borders"),
                "outer": _("Outer"),
                "horizontal": _("Horizontal lines"),
                "vertical": _("Vertical lines"),
                "header": _("Under the header"),
            },
            "section_positions": {
                "flow": _("In the flow of the page"),
                "header": _("At the top of every page"),
                "footer": _("At the bottom of every page"),
            },
            "width_modes": {
                "full": _("Full width"),
                "percent": _("Percent of the page"),
                "mm": _("Fixed width (mm)"),
            },
            "valigns": {
                "top": _("Top of the cell"),
                "middle": _("Middle of the cell"),
                "bottom": _("Bottom of the cell"),
            },
            # Classes offered by the CSS Class menu of the Section: Bootstrap
            # utilities available in the reports, plus o_rs_keep_together
            # (static/src/scss/report.scss).
            "css_classes": [
                ["small", _("Small text")],
                ["text-muted", _("Grey text")],
                ["fw-bold", _("Bold text")],
                ["fst-italic", _("Italic text")],
                ["text-uppercase", _("Uppercase text")],
                ["bg-light", _("Light grey background")],
                ["rounded", _("Rounded corners")],
                ["p-2", _("Inner spacing")],
                ["mt-3", _("Space above")],
                ["mb-3", _("Space below")],
                ["o_rs_keep_together", _("Do not split across pages")],
            ],
            "soon": {
                "template": _("Template"),
                "saveTemplate": _("Save as Template"),
                "testPrint": _("Test Print"),
                "help": _("Help"),
            },
        }

    @api.model
    def get_model_options(self):
        """
        Summary: Models available for a new report: only those the user can read
        Return: List of dicts {model, name}
        """
        options = []
        models_ = (
            self.env["ir.model"]
            .sudo()
            .with_context(rs_report_models=False)
            .search([("transient", "=", False)], order="model")
        )
        for model in models_:
            if model.model not in self.env:
                continue
            records = self.env[model.model]
            if records._abstract or not records.has_access("read"):
                continue
            options.append({"model": model.model, "name": model.name})
        return options

    @api.model
    def get_model_fields(self, model_name):
        """
        Summary: Fields of a model for the editor suggestions
        Parameters: model_name - technical name of the model
        Return: List of dicts describing the fields
        """
        if model_name not in self.env:
            raise UserError(self.env._("Model %s not found.", model_name))
        records = self.env[model_name]
        records.check_access("read")
        info = records.fields_get(attributes=["type", "relation", "string"])
        return [
            {
                "name": name,
                "type": field["type"],
                "relation": field.get("relation") or False,
                "string": field.get("string") or name,
            }
            for name, field in sorted(info.items())
        ]

    @api.model
    def get_source_catalog(self):
        """
        Summary: Starting documents: native Odoo/module documents and Studio reports.
                 Native documents and free QWeb reports become free QWeb copies,
                 editable by system administrators only: they are not offered to the
                 other roles
        Return: List of dicts {key, name, ...}
        """
        items = []
        can_edit_qweb = self._can_edit_qweb()
        if can_edit_qweb:
            actions = self.env["ir.actions.report"].search(
                [("report_type", "=", "qweb-pdf")], order="name"
            )
            for action in actions:
                if not action.model or (action.report_name or "").startswith(
                    "report_studio."
                ):
                    continue
                items.append(
                    {
                        "key": f"action:{action.id}",
                        "label": f"{action.name} ({action.model})",
                        "group": self.env._("Odoo Documents"),
                    }
                )
        for report in self.search([("report_kind", "=", "report")]):
            # a copy of a free QWeb report is free QWeb too
            if report.report_mode == "qweb" and not can_edit_qweb:
                continue
            items.append(
                {
                    "key": f"report:{report.id}",
                    "label": f"{report.name} ({report.model_name})",
                    "group": "Report Studio",
                }
            )
        return items
