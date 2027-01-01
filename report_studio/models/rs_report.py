# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import json

from lxml import etree

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.safe_eval import test_python_expr


class RsReport(models.Model):
    """Report designed with Report Studio.

    The record holds the identity of the report, the Odoo model it runs on,
    the linked print action and the pointer to the active version. The
    content lives in the versions (rs.report.version): a JSON definition in
    blocks mode, a QWeb template in free QWeb mode.

    Note on access rights: regular users cannot read ir.model,
    ir.model.fields and ir.ui.view. That is why the technical name of the
    model is stored in ``model_name`` and the editor uses
    get_model_options() and get_model_fields() instead of reading those
    models directly.
    """

    _name = "rs.report"
    _description = "Report Studio - Report"
    # The features live in mixins, one file each. The first one listed runs
    # first: the layout and template overrides of write, unlink and
    # _sync_template_view come before the life cycle ones, and mail.thread
    # comes last, as when the features were extensions of the model.
    _inherit = [
        "rs.report.block.mixin",
        "rs.report.layout.mixin",
        "rs.report.template.mixin",
        "rs.report.export.mixin",
        "rs.report.lifecycle.mixin",
        "rs.report.compile.mixin",
        "rs.report.versioning.mixin",
        "rs.report.editor.mixin",
        "rs.report.creation.mixin",
        "mail.thread",
        "mail.activity.mixin",
    ]
    _order = "name"

    name = fields.Char(required=True, tracking=True)
    # Archived = active False (standard Odoo archive): hidden from the lists,
    # shown only with the Archived filter. Enabled = the report is in use (it
    # can be in the Print menu); an archived report is never enabled.
    active = fields.Boolean(default=True, string="Not Archived", tracking=True)
    enabled = fields.Boolean(
        string="Active",
        default=True,
        copy=False,
        tracking=True,
        help="The report is in use: it can be in the Print menu. Off: suspended, "
        "still listed. An archived report is never active.",
    )
    # A reusable block is a Report Studio record like a report (page, versions,
    # chatter, archive), without print action: its content is copied into the
    # reports (custom content of the editor toolbox).
    report_kind = fields.Selection(
        [
            ("report", "Report"),
            ("block", "Reusable Block"),
            ("template", "Template"),
            ("layout", "Document Layout"),
        ],
        string="Type",
        default="report",
        required=True,
        readonly=True,
        index=True,
    )
    report_mode = fields.Selection(
        [("blocks", "Blocks"), ("qweb", "Free QWeb")],
        default="blocks",
        required=True,
        string="Mode",
    )
    model_id = fields.Many2one(
        "ir.model",
        string="Odoo Model",
        required=True,
        ondelete="cascade",
        help="Model the report runs on (e.g. sale.order).",
    )
    model_name = fields.Char(
        related="model_id.model",
        store=True,
        readonly=True,
        index=True,
        string="Technical Model Name",
    )
    action_id = fields.Many2one(
        "ir.actions.report",
        string="Print Action",
        readonly=True,
        copy=False,
        ondelete="set null",
    )
    report_key = fields.Char(
        related="action_id.report_name",
        string="Template Technical Name",
    )

    # ----- printing (Reports page) -----
    # Copied to the print action (ir.actions.report) on every change: editors
    # have no write access to actions, the module updates them in sudo, only
    # for the reports it manages.
    in_print_menu = fields.Boolean(
        copy=False,
        tracking=True,
        help="The report is listed in the Print menu of its model (e.g. on the "
        "invoice). An archived report is never listed.",
    )
    print_name = fields.Char(
        string="Print Menu Name",
        help="Entry in the Print menu. Empty: the report name.",
    )
    paperformat_id = fields.Many2one(
        "report.paperformat", string="Paper Format", tracking=True
    )
    print_report_name = fields.Char(
        string="Printed Report Name",
        help="Python expression for the PDF file name, with the record in "
        "'object'. E.g.: 'Invoice - %s' % object.name",
    )
    attachment_use = fields.Boolean(
        string="Reload from Attachment",
        help="When the PDF was already saved as an attachment, printing again "
        "uses it.",
    )
    attachment = fields.Char(
        string="Save as Attachment",
        help="Python expression for the attachment name; empty: not saved. "
        "E.g.: (object.name + '.pdf')",
    )

    version_ids = fields.One2many("rs.report.version", "report_id", string="Versions")
    current_version_id = fields.Many2one(
        "rs.report.version",
        string="Active Version",
        copy=False,
    )
    # ----- report page (form) -----
    # Setup of a new report: model, or starting document (Odoo document or
    # Studio report), chosen only at creation.
    setup_model_id = fields.Many2one(
        "ir.model",
        string="Model",
        copy=False,
    )
    source_report_id = fields.Many2one(
        "rs.report",
        string="Starting Report",
        copy=False,
        domain="[('report_kind', '=', 'report')]",
        help="Optional: a Report Studio report to start from (copy of its active "
        "version). Its model is used.",
    )
    source_action_id = fields.Many2one(
        "ir.actions.report",
        string="Starting Odoo Document",
        copy=False,
        domain="[('report_type', '=', 'qweb-pdf'), ('model', '!=', False), "
        "('report_name', 'not like', 'report_studio.')]",
        help="Optional (Report Studio administrators): an Odoo document to copy "
        "as free QWeb. Its model is used.",
    )
    note = fields.Html(string="Notes")
    # Language of the texts and printing in the customer language: they live in
    # the definition; changing them here saves a new version.
    base_lang = fields.Selection(
        selection="_selection_langs",
        string="Main Language",
        compute="_compute_lang_settings",
        inverse="_inverse_lang_settings",
    )
    print_lang_enabled = fields.Boolean(
        string="Print in the Customer Language",
        compute="_compute_lang_settings",
        inverse="_inverse_lang_settings",
    )
    print_lang_field = fields.Char(
        string="Language Read from",
        compute="_compute_lang_settings",
        inverse="_inverse_lang_settings",
        help="Contact field (many2one to res.partner) whose language is used, "
        "e.g. partner_id.",
    )
    definition_json = fields.Text(string="JSON", compute="_compute_sources_preview")
    qweb_xml = fields.Text(string="QWeb / XML", compute="_compute_sources_preview")

    # Work in progress saved without a new version: the editor opens it, the
    # print action keeps using the active version.
    draft_definition = fields.Text(copy=False)
    draft_comment = fields.Char(copy=False)
    version_count = fields.Integer(
        compute="_compute_version_count", string="Number of Versions"
    )

    @api.model
    def _selection_langs(self):
        """
        Summary: Active languages, for the selection fields
        Return: List of (code, name)
        """
        return self.env["res.lang"].get_installed()

    def _current_definition(self):
        """
        Summary: Definition being edited: the draft, or the active version
        Return: Dict, {} when missing or not valid JSON
        """
        self.ensure_one()
        try:
            return json.loads(
                self.draft_definition or self.current_version_id.definition or "{}"
            )
        except (TypeError, ValueError):
            return {}

    @api.depends("current_version_id", "draft_definition")
    def _compute_lang_settings(self):
        """
        Summary: Language settings of the report page, read from the definition: main
                 language, printing in the customer language and its contact field
        """
        for report in self:
            definition = report._current_definition() if report.id else {}
            options = definition.get("print_lang") or {}
            report.base_lang = (
                definition.get("base_lang")
                or (report.id and self._main_lang())
                or False
            )
            report.print_lang_enabled = bool(options.get("enabled"))
            report.print_lang_field = options.get("field") or "partner_id"

    def _inverse_lang_settings(self):
        """
        Summary: Language settings changed from the report page: a new version with the
                 options in the definition (only when they change), and the same options
                 in the draft. Not for free QWeb reports
        """
        for report in self:
            if report.report_mode == "qweb" or not report.current_version_id:
                continue
            definition = json.loads(report.current_version_id.definition)
            values = {
                "base_lang": report.base_lang or definition.get("base_lang"),
                "print_lang": {
                    "enabled": bool(report.print_lang_enabled),
                    "field": report.print_lang_field or "partner_id",
                },
            }
            if not values["print_lang"]["enabled"]:
                values["print_lang"] = None
            if all(definition.get(key) == value for key, value in values.items()):
                continue
            for key, value in values.items():
                if value is None:
                    definition.pop(key, None)
                else:
                    definition[key] = value
            report._create_version(
                json.dumps(definition),
                comment=self.env._("Language settings changed from the report page"),
            )
            if report.draft_definition:
                draft = json.loads(report.draft_definition)
                for key, value in values.items():
                    if value is None:
                        draft.pop(key, None)
                    else:
                        draft[key] = value
                report.draft_definition = json.dumps(draft)

    @api.depends("current_version_id")
    def _compute_sources_preview(self):
        """
        Summary: Sources tab: the definition JSON and the QWeb of the active version,
                 indented
        """
        for report in self:
            version = report.current_version_id.sudo()
            if not version:
                report.definition_json = report.qweb_xml = False
                continue
            try:
                report.definition_json = json.dumps(
                    json.loads(version.definition), indent=2, ensure_ascii=False
                )
            except (TypeError, ValueError):
                report.definition_json = version.definition
            archs = []
            for view in version.document_view_id | version.view_id:
                try:
                    node = etree.fromstring(view.arch_db)
                    etree.indent(node, space="    ")
                    archs.append(etree.tostring(node, encoding="unicode"))
                except etree.XMLSyntaxError:
                    archs.append(view.arch_db)
            report.qweb_xml = "\n\n".join(archs)

    @api.depends("version_ids")
    def _compute_version_count(self):
        """
        Summary: Number of versions, for the button
        """
        for report in self:
            report.version_count = len(report.version_ids)

    @api.constrains("print_report_name", "attachment")
    def _check_print_expressions(self):
        """
        Summary: The file name and attachment expressions must be valid Python
                 expressions; raise ValidationError otherwise
        """
        for report in self:
            for field in ("print_report_name", "attachment"):
                expr = report[field]
                message = expr and test_python_expr(expr.strip(), mode="eval")
                if message:
                    raise ValidationError(
                        self.env._(
                            "%(field)s: invalid expression.\n%(error)s",
                            field=report._fields[field]._description_string(self.env),
                            error=message,
                        )
                    )
