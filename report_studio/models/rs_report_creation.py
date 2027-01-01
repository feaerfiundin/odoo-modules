# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""New reports: empty, from a version of another report, or from a document
report of Odoo."""

import json

from odoo import api, models
from odoo.exceptions import UserError


class RsReportCreationMixin(models.AbstractModel):
    _name = "rs.report.creation.mixin"
    _description = "Report Studio - Creation"

    # ----- creation: new report, version copy, document copy -----

    def _get_model(self, model_name):
        """
        Summary: ir.model of a model; raise UserError when it does not exist
        Parameters: model_name - technical name of the model
        Return: The ir.model
        """
        model = self.env["ir.model"]._get(model_name)
        if not model:
            raise UserError(self.env._("Model %s not found.", model_name))
        return model

    @api.model
    def create_new_report(self, name, model_name):
        """
        Summary: New empty blocks report on the given model
        Parameters: name       - name of the report
                    model_name - technical name of the model
        Return: Id of the rs.report
        """
        model = self._get_model(model_name)
        return self.create(
            {"name": name, "model_id": model.id, "report_mode": "blocks"}
        ).id

    @api.model
    def _parse_source_key(self, source_key):
        """
        Summary: Kind and id of a starting document key such as "report:12"; raise
                 UserError when the id is not a number in the database range
        Parameters: source_key - key from the catalog
        Return: Tuple ("report" or "action" or other text, id)
        """
        kind, _sep, raw_id = (source_key or "").partition(":")
        # ids are PostgreSQL integers: a larger number would fail in the query
        if not (raw_id.isascii() and raw_id.isdigit()) or int(raw_id) > 2**31 - 1:
            raise UserError(self.env._("Invalid starting document."))
        return kind, int(raw_id)

    @api.model
    def _source_values(self, source_key):
        """
        Summary: What a new report copies from a starting document: a Studio report, or
                 the QWeb template of an Odoo document; raise UserError when it is not
                 found
        Parameters: source_key - key from the catalog
        Return: Tuple (model, mode, definition, comment)
        """
        kind, source_id = self._parse_source_key(source_key)
        if kind == "report":
            source = self.browse(source_id).exists()
            if not source:
                raise UserError(self.env._("Starting report not found."))
            return (
                source.model_name,
                source.report_mode,
                source.current_version_id.definition,
                self.env._("Copy of %s", source.name),
            )
        if kind == "action":
            action = self.env["ir.actions.report"].browse(source_id).exists()
            if not action:
                raise UserError(self.env._("Starting document not found."))
            view = (
                self.env["ir.ui.view"]
                .sudo()
                .search(
                    [("key", "=", action.report_name), ("type", "=", "qweb")], limit=1
                )
            )
            if not view:
                raise UserError(
                    self.env._("QWeb template of document %s not found.", action.name)
                )
            return (
                action.model,
                "qweb",
                json.dumps({"mode": "qweb", "arch": view.arch_db}),
                self.env._("Copy of Odoo document %s", action.name),
            )
        raise UserError(self.env._("Invalid starting document."))

    @api.model
    def create_from_source(self, name, source_key):
        """
        Summary: Create an editable report from an Odoo document or a Studio report
        Parameters: name       - name of the report
                    source_key - key from the catalog
        Return: Id of the rs.report
        """
        kind, source_id = self._parse_source_key(source_key)
        field = {"report": "source_report_id", "action": "source_action_id"}.get(kind)
        if not field:
            raise UserError(self.env._("Invalid starting document."))
        return self.create({"name": name, field: source_id}).id

    def action_copy_version_to_new_report(self, version, name=None):
        """
        Summary: Create a new report from the definition of a version, without history:
                 the new report starts from version 1 and does not inherit the earlier
                 versions of the original
        Parameters: version - rs.report.version record or id
                    name    - name of the new report, default "<name> (copy)"
        Return: The new rs.report
        """
        version = self._get_own_version(version)
        copy = self.with_context(
            rs_initial_definition=version.definition,
            rs_initial_comment=self.env._(
                "Copy of %(name)s, version %(version)s",
                name=self.name,
                version=version.version_no,
            ),
        ).create(
            {
                "name": name or self.env._("%s (copy)", self.name),
                "model_id": self.model_id.id,
                "report_mode": self.report_mode,
            }
        )
        self._log(
            self.env._(
                "Version %(version)s copied into the new report %(name)s",
                version=version.version_no,
                name=copy.name,
            )
        )
        return copy

    def action_restore_version(self, version):
        """
        Summary: Restore a version by creating a new version copied from it
        Parameters: version - rs.report.version record or id
        Return: The new rs.report.version
        """
        version = self._get_own_version(version)
        restored = self._create_version(
            version.definition,
            comment=self.env._("Restored from version %s", version.version_no),
        )
        self._log(
            self.env._(
                "Version %(old)s restored as version %(new)s",
                old=version.version_no,
                new=restored.version_no,
            )
        )
        return restored
