from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .kiosk_tools import _check_attendance_admin


class AttendanceKioskVisitorSettingsMixin(models.AbstractModel):
    """Visitor settings of the kiosks: hosts, badges, privacy notice, closing time and
    retention, and what the kiosk script needs of them. The visits and the badges are
    attendance.kiosk.visit and attendance.kiosk.visitor.badge."""

    _name = "attendance.kiosk.visitor.settings.mixin"
    _description = "Attendance Kiosk: Visitor settings"

    visitor_enabled = fields.Boolean(
        string="Visitors",
        tracking=True,
        help=(
            "People from outside the company register at the kiosk when they enter, "
            "take a visitor badge from those next to the kiosk and pass it again when "
            "they leave."
        ),
    )
    visitor_host_ids = fields.Many2many(
        "hr.employee",
        "attendance_kiosk_visitor_host_rel",
        "kiosk_id",
        "employee_id",
        string="Hosts",
        check_company=True,
        domain="[('company_id', '=', company_id)]",
        help=(
            "Employees visitors can choose as the person they are visiting; those with "
            "a user receive a Discuss message when their visitor arrives."
        ),
    )
    visitor_badge_ids = fields.One2many(
        "attendance.kiosk.visitor.badge", "kiosk_id", string="Visitor Badges"
    )
    visitor_privacy_notice = fields.Text(
        string="Privacy Notice",
        translate=True,
        help=(
            "Shown to visitors when they register: they must confirm they have read "
            "it. Leave it empty to ask no confirmation."
        ),
    )
    visitor_retention_months = fields.Integer(
        string="Keep Visits For (Months)",
        default=12,
        help="Visits older than this are deleted automatically; 0 keeps them.",
    )
    visitor_close_time = fields.Float(
        string="Visitor Closing Time",
        default=20.0,
        help=(
            'Visits still open at this time of day are closed as "exit not '
            'recorded", the badge becomes free and the host receives a message.'
        ),
    )
    visitor_on_site_count = fields.Integer(
        string="Visitors On Site", compute="_compute_visitor_on_site_count"
    )

    def _compute_visitor_on_site_count(self):
        """
        Summary: Count the visitors on site at each kiosk, among the visits the user can
                 see
        """
        counts = dict(
            self.env["attendance.kiosk.visit"]._read_group(
                [("kiosk_id", "in", self.ids), ("check_out", "=", False)],
                ["kiosk_id"],
                ["__count"],
            )
        )
        for kiosk in self:
            kiosk.visitor_on_site_count = counts.get(kiosk, 0)

    @api.constrains(
        "visitor_enabled",
        "visitor_host_ids",
        "visitor_close_time",
        "visitor_retention_months",
    )
    def _check_visitors(self):
        """
        Summary: Refuse visitors without hosts, a closing time outside 00:00-24:00 or a
                 negative retention: raises ValidationError
        """
        for kiosk in self:
            if kiosk.visitor_enabled and not kiosk.visitor_host_ids:
                raise ValidationError(
                    _(
                        "Choose at least one host for the visitors of kiosk %s.",
                        kiosk.name,
                    )
                )
            if not 0 <= kiosk.visitor_close_time <= 24:
                raise ValidationError(
                    _("The visitor closing time must be between 00:00 and 24:00.")
                )
            if kiosk.visitor_retention_months < 0:
                raise ValidationError(
                    _("The months to keep visits for cannot be negative.")
                )

    def action_view_visits(self):
        """
        Summary: List the visits registered at the kiosk, those on site first
        Return: Window action on attendance.kiosk.visit
        """
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "attendance_kiosks.action_attendance_kiosk_visit"
        )
        action.update(
            {
                "domain": [("kiosk_id", "=", self.id)],
                "context": {"search_default_on_site": 1},
            }
        )
        return action

    def action_print_visitor_badges(self):
        """
        Summary: Print the active visitor badges of the kiosk as cards with their code;
                 only attendance administrators, who are the only ones to see the codes:
                 raises AccessError otherwise
        Return: Report action
        """
        self.ensure_one()
        _check_attendance_admin(
            self.env, _("Only attendance administrators can print visitor badges.")
        )
        return self.env.ref(
            "attendance_kiosks.action_report_visitor_badges"
        ).report_action(self.visitor_badge_ids)

    def _kiosk_visitor_config(self):
        """
        Summary: Visitor settings for the kiosk script: the hosts to choose from and the
                 privacy notice; None when the kiosk takes no visitors
        Return: Dictionary, or None
        """
        self.ensure_one()
        if not self.visitor_enabled:
            return None
        return {
            "hosts": [
                {"id": host.id, "name": host.name}
                for host in self.sudo().visitor_host_ids.sorted("name")
            ],
            "privacy_notice": self.visitor_privacy_notice or "",
        }

    def _kiosk_visitor_badge(self, code, archived=False):
        """
        Summary: The visitor badge of this kiosk with a code
        Parameters: code     - code read by the scanner or the camera
                    archived - True to find archived badges too, so a visitor who has a
                               badge archived during the visit can still leave
        Return: attendance.kiosk.visitor.badge (sudo), empty when there is none
        """
        self.ensure_one()
        Badge = (
            self.env["attendance.kiosk.visitor.badge"]
            .sudo()
            .with_context(active_test=not archived)
        )
        return (
            Badge.search([("kiosk_id", "=", self.id), ("code", "=", code)], limit=1)
            if code
            else Badge
        )
