# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Versions of a report: creation, temporary reports for the previews, and the
public methods of the editor that work on versions."""

import uuid
from contextlib import contextmanager

from odoo import models
from odoo.exceptions import AccessError, UserError

from odoo.addons.base.models.ir_qweb import QWebException

from .rs_common import EMPTY_DEFINITION


class RsReportVersioningMixin(models.AbstractModel):
    _name = "rs.report.versioning.mixin"
    _description = "Report Studio - Versioning"

    # ----- versions -----

    def _create_version(self, definition, comment=False):
        """
        Summary: Compile the definition, create a new immutable version and activate it.
                 Raise when the report cannot be changed or the definition is not
                 allowed
        Parameters: definition - JSON string, empty for an empty report
                    comment    - comment of the version
        Return: The rs.report.version
        """
        self._check_editable()
        self._check_model_access()
        definition = definition or EMPTY_DEFINITION
        self._check_definition_permission(definition)
        next_no = max(self.version_ids.mapped("version_no"), default=0) + 1
        report_key = f"report_studio.rs_report_{self.id}_v{next_no}"
        templates = self._compile(definition, report_key)
        views = self._create_qweb_views(f"{self.name} - v{next_no}", templates)
        version = self.env["rs.report.version"].create(
            {
                "report_id": self.id,
                "version_no": next_no,
                "definition": definition,
                "comment": comment,
                "arch": "\n".join(arch for _key, arch in templates),
                "view_id": views[0].id,
                "document_view_id": views[1].id if len(views) > 1 else False,
            }
        )
        self.current_version_id = version
        self._ensure_report_action(report_key)
        return version

    def _get_own_version(self, version):
        """
        Summary: The version, checking that it belongs to this report; raise UserError
                 otherwise
        Parameters: version - rs.report.version record or id
        Return: The rs.report.version
        """
        self.ensure_one()
        if isinstance(version, int):
            version = self.env["rs.report.version"].browse(version)
        version = version.exists()
        if not version or version.report_id != self:
            raise UserError(self.env._("The version does not belong to this report."))
        return version

    @contextmanager
    def _temporary_report(self, definition, annotate=False):
        """
        Summary: Temporary QWeb views and print action for an unsaved definition; views
                 and action are always deleted on exit, errors included. Access and user
                 errors raised while rendering are given back as they are
        Parameters: definition - JSON string
                    annotate   - mark the blocks for the editor
        Return: Context manager yielding the template key
        """
        self.ensure_one()
        definition = definition or EMPTY_DEFINITION
        self._check_definition_permission(definition)
        key = f"report_studio.preview_{self.id}_{uuid.uuid4().hex}"
        templates = self._compile(definition, key, annotate=annotate)
        views = self._create_qweb_views(f"{self.name} - preview", templates)
        action = self._create_print_action(key, name=f"{self.name} - preview")
        try:
            yield key
        except QWebException as exc:
            # Access and user errors raised while rendering come wrapped in a
            # QWebException: give them back to the caller as they are.
            if isinstance(exc.__cause__, AccessError | UserError):
                raise exc.__cause__ from None
            raise
        finally:
            action.unlink()
            for view in reversed(views):
                view.unlink()

    def _render_preview_pdf(self, definition, res_id):
        """
        Summary: Preview PDF from a definition not saved yet. Rendering happens with the
                 current user (not in sudo), so it respects the read access on the
                 record and related fields; the caller checks the read access on the
                 record anyway
        Parameters: definition - JSON string
                    res_id     - id of the record
        Return: Bytes of the PDF
        """
        with self._temporary_report(definition) as key:
            pdf, _fmt = self.env["ir.actions.report"]._render_qweb_pdf(
                key, res_ids=[res_id]
            )
            return pdf

    def render_canvas(self, definition, res_id, lang=None):
        """
        Summary: HTML of the visual view of the editor for a record. It is the same page
                 as the PDF (company layout included) with the blocks marked by
                 data-rs-path for selection; incomplete blocks are shown as placeholders
                 instead of raising an error. Raise UserError when the record does not
                 exist
        Parameters: definition - JSON string
                    res_id     - id of the record
                    lang       - language being edited: translated texts and Odoo fields
                                 are shown in it (active languages only)
        Return: String, the HTML
        """
        self.ensure_one()
        self.check_access("read")
        if lang and lang in self._active_lang_codes():
            self = self.with_context(lang=lang, rs_ui_lang=self.env.lang)  # noqa: PLW0642
        record = self.env[self.model_name].browse(int(res_id)).exists()
        if not record:
            raise UserError(self.env._("Record not found."))
        record.check_access("read")
        with self._temporary_report(definition, annotate=True) as key:
            html, _fmt = self.env["ir.actions.report"]._render_qweb_html(
                key, docids=[record.id]
            )
        return html.decode() if isinstance(html, bytes) else html

    # ----- public methods called by the editor (they return ids) -----

    def _log(self, body):
        """
        Summary: Note in the chatter of the report (history of the interactions)
        Parameters: body - text of the note
        """
        self.message_post(body=body, subtype_xmlid="mail.mt_note")

    def action_open_editor(self):
        """
        Summary: Button "Editor" of the report page
        Return: Dict of the client action of the editor
        """
        self.ensure_one()
        return {
            "type": "ir.actions.client",
            "tag": "report_studio.editor",
            "name": self.name,
            "params": {"report_id": self.id},
        }

    def action_save_version(self, definition, comment=False):
        """
        Summary: New version from the editor; the draft, if any, is consumed
        Parameters: definition - JSON string
                    comment    - comment of the version
        Return: Id of the rs.report.version
        """
        self.ensure_one()
        version = self._create_version(definition, comment=comment)
        self.write({"draft_definition": False, "draft_comment": False})
        self._log(
            self.env._(
                "New version %(version)s saved: %(comment)s",
                version=version.version_no,
                comment=comment or "-",
            )
        )
        return version.id

    def save_draft(self, definition, comment=False):
        """
        Summary: Save the work in progress without a new version (not printed)
        Parameters: definition - JSON string
                    comment    - comment of the draft
        Return: True
        """
        self._check_editable()
        self._check_definition_permission(definition or EMPTY_DEFINITION)
        self.write({"draft_definition": definition, "draft_comment": comment or False})
        self._log(self.env._("Draft saved: %s", comment or "-"))
        return True

    def discard_draft(self):
        """
        Summary: Discard the work in progress
        Return: True
        """
        self._check_editable()
        self.write({"draft_definition": False, "draft_comment": False})
        self._log(self.env._("Draft discarded"))
        return True

    def activate_version_by_id(self, version_id):
        """
        Summary: Make an existing version the active (printed) one, without copying it;
                 a free QWeb version needs the right to edit free QWeb
        Parameters: version_id - id of the rs.report.version
        Return: Id of the version
        """
        self._check_editable()
        version = self._get_own_version(int(version_id))
        # an old free QWeb version runs code again when printed
        self._check_definition_permission(version.definition)
        self.current_version_id = version
        self._ensure_report_action(version.view_id.key)
        self._log(self.env._("Version %s is now the active one", version.version_no))
        return version.id

    def delete_version_by_id(self, version_id):
        """
        Summary: Delete an old version (never the active one)
        Parameters: version_id - id of the rs.report.version
        Return: True
        """
        self._check_editable()
        version = self._get_own_version(int(version_id))
        number = version.version_no
        version.unlink()
        self._log(self.env._("Version %s deleted", number))
        return True

    def set_version_comment(self, version_id, comment):
        """
        Summary: Change the comment of a version
        Parameters: version_id - id of the rs.report.version
                    comment    - new comment, empty to remove it
        Return: True
        """
        self._check_editable()
        self._get_own_version(int(version_id)).write({"comment": comment or False})
        return True

    def restore_version_by_id(self, version_id):
        """
        Summary: Editor call of action_restore_version
        Parameters: version_id - id of the rs.report.version
        Return: Id of the new version
        """
        return self.action_restore_version(int(version_id)).id

    def copy_version_by_id(self, version_id, name=None):
        """
        Summary: Editor call of action_copy_version_to_new_report
        Parameters: version_id - id of the rs.report.version
                    name       - name of the new report
        Return: Id of the new rs.report
        """
        return self.action_copy_version_to_new_report(int(version_id), name=name).id
