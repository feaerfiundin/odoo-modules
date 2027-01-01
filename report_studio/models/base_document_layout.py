# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import api, models
from odoo.exceptions import AccessError


class BaseDocumentLayout(models.TransientModel):
    """Configure Document Layout for the Report Studio administrators.

    The wizard writes its values on the company (related fields), which
    needs the "Access Rights" group. A Report Studio administrator without it
    can still use the wizard: only the fields of the wizard, and only for the
    companies of the user, are written as superuser.
    """

    _inherit = "base.document.layout"

    def _rs_needs_sudo(self):
        """
        Summary: Whether the wizard must run as superuser: a Report Studio administrator
                 without the right to change the companies
        Return: Boolean
        """
        return (
            self.env.user.has_group("report_studio.group_rs_manager")
            and not self.env.su
            and not self.env["res.company"].has_access("write")
        )

    def _rs_check_companies(self, vals_list):
        """
        Summary: Raise AccessError for a company the user cannot access
        Parameters: vals_list - list of the values being written
        """
        allowed = self.env.user.company_ids.ids
        for vals in vals_list:
            company_id = vals.get("company_id") or self.env.company.id
            if company_id not in allowed:
                raise AccessError(
                    self.env._("You cannot configure the layout of this company.")
                )
        for wizard in self:
            if wizard.company_id.id not in allowed:
                raise AccessError(
                    self.env._("You cannot configure the layout of this company.")
                )

    def _rs_check_fields(self, vals_list):
        """
        Summary: Only the fields of the wizard (no other field of the company); raise
                 AccessError otherwise
        Parameters: vals_list - list of the values being written
        """
        for vals in vals_list:
            unknown = set(vals) - set(self._fields)
            if unknown:
                raise AccessError(
                    self.env._("Unknown fields: %s", ", ".join(sorted(unknown)))
                )

    @api.model_create_multi
    def create(self, vals_list):
        """
        Summary: Create the wizard, as superuser for a Report Studio administrator after
                 the checks; sudo() keeps the user, so the wizard stays theirs
        Parameters: vals_list - list of the values
        Return: The base.document.layout created
        """
        if not self._rs_needs_sudo():
            return super().create(vals_list)
        self._rs_check_fields(vals_list)
        self._rs_check_companies(vals_list)
        # sudo() keeps the user: the wizard stays the user's (create_uid).
        return super(BaseDocumentLayout, self.sudo()).create(vals_list).sudo(False)

    def write(self, vals):
        """
        Summary: Write, as superuser for a Report Studio administrator after the checks
        Parameters: vals - values to write
        Return: The result of the core method
        """
        if not self._rs_needs_sudo():
            return super().write(vals)
        self._rs_check_owner()
        self._rs_check_fields([vals])
        self._rs_check_companies([vals])
        return super(BaseDocumentLayout, self.sudo()).write(vals)

    def _rs_check_owner(self):
        """
        Summary: Transient records: only the wizards of the user (as Odoo does); raise
                 AccessError otherwise
        """
        if self.sudo().filtered(lambda w: w.create_uid != self.env.user):
            raise AccessError(
                self.env._("You cannot configure the layout of this company.")
            )

    # The web client also reads the many2one fields of the wizard (e.g. the
    # current layout, an ir.ui.view): read and save as superuser too.

    def onchange(self, values, field_names, fields_spec):
        """
        Summary: Onchange of the wizard, as superuser for a Report Studio administrator
        Parameters: values      - current values
                    field_names - changed fields
                    fields_spec - fields to return
        Return: The result of the core method
        """
        if not self._rs_needs_sudo():
            return super().onchange(values, field_names, fields_spec)
        self._rs_check_fields([{k: v for k, v in values.items() if k in self._fields}])
        return super(BaseDocumentLayout, self.sudo()).onchange(
            values, field_names, fields_spec
        )

    def web_read(self, specification):
        """
        Summary: Read of the wizard, as superuser for a Report Studio administrator
        Parameters: specification - fields to read
        Return: The result of the core method
        """
        if not self._rs_needs_sudo():
            return super().web_read(specification)
        self._rs_check_owner()
        return super(BaseDocumentLayout, self.sudo()).web_read(specification)

    def web_save(self, vals, specification, next_id=None):
        """
        Summary: Save of the wizard, as superuser for a Report Studio administrator
                 after the checks
        Parameters: vals          - values to write
                    specification - fields to return
                    next_id       - next record, passed to the core method
        Return: The result of the core method
        """
        if not self._rs_needs_sudo():
            return super().web_save(vals, specification, next_id=next_id)
        self._rs_check_fields([vals])
        if self:
            self._rs_check_owner()
            self._rs_check_companies([vals])
            return super(BaseDocumentLayout, self.sudo()).web_save(
                vals, specification, next_id=next_id
            )
        self._rs_check_companies([vals])
        return super(BaseDocumentLayout, self.sudo()).web_save(
            vals, specification, next_id=next_id
        )

    def rs_document_layout_save(self):
        """
        Summary: "Continue" button of the wizard opened from Report Studio: the standard
                 save (other modules also mark their onboarding step), as superuser for
                 a Report Studio administrator without the rights
        Return: The action of the core method
        """
        if not self._rs_needs_sudo():
            return self.document_layout_save()
        self._rs_check_owner()
        self._rs_check_companies([])
        return self.sudo().document_layout_save()
