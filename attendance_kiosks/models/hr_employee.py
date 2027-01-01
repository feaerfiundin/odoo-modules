"""Employees: a badge ID cannot also be the code of a visitor badge."""

from odoo import _, api, models
from odoo.exceptions import ValidationError


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    @api.constrains("barcode", "company_id")
    def _check_barcode_not_visitor_badge(self):
        """
        Summary: Refuse an employee badge that is also the code of a visitor badge of the
                 company, so a scanned code means one person only (the visitor badge has
                 the same check the other way round): raises ValidationError
        """
        Badge = (
            self.env["attendance.kiosk.visitor.badge"]
            .sudo()
            .with_context(active_test=False)
        )
        for employee in self.filtered("barcode"):
            if Badge.search_count(
                [
                    ("company_id", "=", employee.company_id.id),
                    ("code", "=", employee.barcode),
                ],
                limit=1,
            ):
                raise ValidationError(
                    _(
                        "The badge ID of %s is already the code of a visitor badge.",
                        employee.name,
                    )
                )
