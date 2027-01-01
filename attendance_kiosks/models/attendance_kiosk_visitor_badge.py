import secrets

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


def _new_badge_code():
    """
    Summary: Random code for a new visitor badge, ten digits, so that badge codes cannot
             be guessed one after the other
    Return: String
    """
    return "".join(secrets.choice("0123456789") for _digit in range(10))


class AttendanceKioskVisitorBadge(models.Model):
    """Reusable badge kept next to a kiosk, lent to one visitor at a time."""

    _name = "attendance.kiosk.visitor.badge"
    _description = "Attendance Kiosk Visitor Badge"
    _order = "kiosk_id, name"
    _check_company_auto = True

    name = fields.Char(
        required=True, help="Label printed on the badge, e.g. Visitor 7."
    )
    code = fields.Char(
        required=True,
        copy=False,
        default=lambda self: _new_badge_code(),
        groups="hr_attendance.group_hr_attendance_manager",
        help=(
            "Code read by the badge scanner or the camera. Only attendance "
            "administrators see it: with the kiosk URL it lets anyone register "
            "visitors."
        ),
    )
    kiosk_id = fields.Many2one(
        "attendance.kiosk",
        required=True,
        ondelete="cascade",
        index=True,
        check_company=True,
    )
    company_id = fields.Many2one(related="kiosk_id.company_id", store=True)
    active = fields.Boolean(default=True)
    visit_id = fields.Many2one(
        "attendance.kiosk.visit",
        string="Current Visit",
        compute="_compute_visit_id",
        help="Visit of the visitor who has the badge now.",
    )

    _sql_constraints = [
        (
            "code_company_unique",
            "unique (company_id, code)",
            "Each visitor badge of a company must have its own code.",
        ),
    ]

    def _compute_visit_id(self):
        """
        Summary: Open visit of each badge, with one search for all the badges
        """
        visits = self.env["attendance.kiosk.visit"].search(
            [("badge_id", "in", self.ids), ("check_out", "=", False)]
        )
        by_badge = {visit.badge_id: visit for visit in visits}
        for badge in self:
            badge.visit_id = by_badge.get(badge, False)

    @api.constrains("code", "company_id")
    def _check_code_not_employee_badge(self):
        """
        Summary: Refuse a visitor badge code that is also the badge of an employee of
                 the company, so a scanned code means one person only: raises
                 ValidationError
        """
        for badge in self:
            if (
                self.env["hr.employee"]
                .sudo()
                .with_context(active_test=False)
                .search_count(
                    [
                        ("company_id", "=", badge.company_id.id),
                        ("barcode", "=", badge.code),
                    ],
                    limit=1,
                )
            ):
                raise ValidationError(
                    _(
                        "The code of visitor badge %s is already the badge of an "
                        "employee.",
                        badge.name,
                    )
                )
