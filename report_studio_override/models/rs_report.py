# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import models


class RsReport(models.Model):
    _inherit = "rs.report"

    def unlink(self):
        """
        Summary: Delete the Report Studio reports and, first, their substitutions,
                 through the ORM and not the database cascade, so that their "(Odoo)"
                 Print menu entries go too
        Return: The result of the core method
        """
        # Through the ORM, not the database cascade: the substitutions remove
        # their "(Odoo)" Print menu entries.
        self.env["rs.report.override"]._unlink_where([("rs_report_id", "in", self.ids)])
        return super().unlink()
