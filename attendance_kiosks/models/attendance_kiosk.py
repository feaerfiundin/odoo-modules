from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.base.models.res_partner import _lang_get, _tz_get

from .kiosk_tools import _check_attendance_admin, _new_token


class AttendanceKiosk(models.Model):
    """Sign in kiosk: settings, statistics, checks and the buttons of the form.

    The rest of the model comes from abstract mixins, one file each:
    attendance_kiosk_eligibility.py (who can sign in), attendance_kiosk_time.py
    (dates in the kiosk's timezone), attendance_kiosk_signing.py (tickets, sign in,
    sign out, automatic sign out), attendance_kiosk_payload.py (questionnaires due
    and the data sent to the kiosk script) and attendance_kiosk_visitor_settings.py
    (visitors). The mixins are imported first (models/__init__.py).
    """

    _name = "attendance.kiosk"
    _description = "Attendance Kiosk"
    _inherit = [
        "mail.thread",
        "attendance.kiosk.eligibility.mixin",
        "attendance.kiosk.time.mixin",
        "attendance.kiosk.signing.mixin",
        "attendance.kiosk.payload.mixin",
        "attendance.kiosk.visitor.settings.mixin",
    ]
    _order = "sequence, name"
    _check_company_auto = True

    name = fields.Char(required=True, tracking=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True, tracking=True)
    company_id = fields.Many2one(
        "res.company",
        required=True,
        tracking=True,
        default=lambda self: self.env.company,
    )
    work_location_id = fields.Many2one(
        "hr.work.location",
        string="Work Location",
        required=True,
        tracking=True,
        check_company=True,
        domain="[('company_id', '=', company_id)]",
    )
    tz = fields.Selection(
        _tz_get,
        string="Timezone",
        required=True,
        default=lambda self: self.env.user.tz or "UTC",
        help=(
            "Used to work out the day for questionnaires and the time of day for "
            "automatic sign out."
        ),
    )
    manager_ids = fields.Many2many(
        "res.users",
        "attendance_kiosk_manager_rel",
        "kiosk_id",
        "user_id",
        string="Managers",
        domain="[('share', '=', False)]",
        help=(
            "Attendance officers responsible for this kiosk: they can create sign in / "
            "out alerts for its work location. Attendance administrators can do it for "
            "every site."
        ),
    )
    lang = fields.Selection(
        _lang_get,
        string="Language",
        required=True,
        default=lambda self: self.env.company.partner_id.lang
        or self.env.lang
        or "en_US",
        help="Language of the texts shown on the kiosk.",
    )

    # ── URL / PWA ──────────────────────────────────────────────────────────
    access_token = fields.Char(
        required=True,
        copy=False,
        readonly=True,
        index=True,
        default=_new_token,
        groups="hr_attendance.group_hr_attendance_officer",
    )
    offline_salt = fields.Char(
        required=True,
        copy=False,
        readonly=True,
        default=_new_token,
        groups="hr_attendance.group_hr_attendance_manager",
    )
    kiosk_url = fields.Char(
        string="Kiosk URL",
        compute="_compute_kiosk_url",
        groups="hr_attendance.group_hr_attendance_officer",
    )
    welcome_message = fields.Text(
        help="Shown on the kiosk home screen, e.g. site safety reminders.",
    )
    offline_enabled = fields.Boolean(
        string="Allow Offline Use",
        default=False,
        help="Keep a copy of who may sign in on the device so the kiosk keeps working "
        "without a connection. Sign ins and sign outs recorded offline are synced "
        "when the connection returns. Warning: the copy holds the badge IDs and PINs "
        "only hashed, and anyone with the kiosk link can download it, so short PINs "
        "can be recovered from it. Use it only on a trusted network.",
    )
    roster_refresh_minutes = fields.Integer(
        string="Refresh Every (Minutes)",
        default=15,
        help="How often the kiosk refreshes its offline copy of workers and rules.",
    )
    last_contact = fields.Datetime(
        readonly=True,
        copy=False,
        help="The last time the kiosk device contacted the server.",
    )

    # ── Identification ─────────────────────────────────────────────────────
    identify_badge = fields.Boolean(
        string="Badge Scan",
        default=True,
        help=(
            "Workers sign in by scanning the barcode on their badge (the employee's "
            "Badge ID)."
        ),
    )
    identify_name = fields.Boolean(
        string="Select Name",
        default=True,
        help="Workers find and tap their name on the kiosk.",
    )
    require_pin = fields.Boolean(
        string="Require PIN",
        default=True,
        help="Workers who select their name must also enter their employee PIN.",
    )

    # ── Who can sign in ────────────────────────────────────────────────────
    restrict_to_company = fields.Boolean(
        string="Only This Company's Employees",
        default=True,
    )
    employee_domain = fields.Char(
        string="Who Can Sign In",
        default="[]",
        help=(
            "Only employees matching this filter can sign in. Leave empty to allow "
            "everyone."
        ),
    )
    rule_ids = fields.One2many(
        "attendance.kiosk.rule", "kiosk_id", string="Sign In Rules"
    )
    eligible_employee_count = fields.Integer(compute="_compute_eligible_employee_count")

    # ── Automatic sign out ─────────────────────────────────────────────────
    auto_sign_out = fields.Boolean(string="Automatic Sign Out", tracking=True)
    auto_sign_out_type = fields.Selection(
        [("duration", "After a number of hours"), ("time", "At a time of day")],
        string="Sign Out",
        default="duration",
        required=True,
    )
    auto_sign_out_hours = fields.Float(string="After (Hours)", default=12.0)
    auto_sign_out_time = fields.Float(
        string="At (Time of Day)",
        default=18.0,
        help="Workers still signed in at this time are signed out. Workers who sign in "
        "after this time are signed out at this time the next day.",
    )
    other_sign_in_action = fields.Selection(
        [
            ("sign_out", "Sign them out here and sign them in there"),
            ("block", "Refuse until they sign out here"),
        ],
        string="Signs In at Another Kiosk",
        default="sign_out",
        required=True,
        tracking=True,
        help=(
            "What happens when a worker who is signed in at this kiosk signs in at a "
            "different kiosk."
        ),
    )
    other_sign_out_action = fields.Selection(
        [
            ("allow", "Allow - sign them out from here"),
            ("block", "Refuse - they must sign out at this kiosk"),
        ],
        string="Signs Out at Another Kiosk",
        default="allow",
        required=True,
        tracking=True,
        help=(
            "What happens when a worker who is signed in at this kiosk tries to sign "
            "out at a different kiosk."
        ),
    )

    # ── Questionnaires ─────────────────────────────────────────────────────
    questionnaire_line_ids = fields.One2many(
        "attendance.kiosk.questionnaire.line",
        "kiosk_id",
        string="Questionnaires",
    )

    # ── Statistics ─────────────────────────────────────────────────────────
    attendance_count = fields.Integer(compute="_compute_attendance_stats")
    present_count = fields.Integer(
        string="Signed In Now", compute="_compute_attendance_stats"
    )
    response_count = fields.Integer(compute="_compute_response_count")

    _sql_constraints = [
        (
            "access_token_unique",
            "unique (access_token)",
            "Each kiosk must have its own URL.",
        ),
    ]

    @api.depends("access_token")
    def _compute_kiosk_url(self):
        """
        Summary: Full URL of the kiosk page, from the base URL and the access token
        """
        for kiosk in self:
            kiosk.kiosk_url = (
                f"{kiosk.get_base_url()}/kiosk/{kiosk.access_token}"
                if kiosk.access_token
                else False
            )

    def _compute_eligible_employee_count(self):
        """
        Summary: Count the employees who may sign in at each kiosk now
        """
        for kiosk in self:
            kiosk.eligible_employee_count = len(kiosk._kiosk_eligible_employees())

    def _compute_attendance_stats(self):
        """
        Summary: Count the attendances started at each kiosk, all of them and the ones
                 still open, with one grouped query for all the kiosks
        """
        Attendance = self.env["hr.attendance"]
        totals = dict(
            Attendance._read_group(
                [("in_kiosk_id", "in", self.ids)],
                ["in_kiosk_id"],
                ["__count"],
            )
        )
        present = dict(
            Attendance._read_group(
                [("in_kiosk_id", "in", self.ids), ("check_out", "=", False)],
                ["in_kiosk_id"],
                ["__count"],
            )
        )
        for kiosk in self:
            kiosk.attendance_count = totals.get(kiosk, 0)
            kiosk.present_count = present.get(kiosk, 0)

    def _compute_response_count(self):
        """
        Summary: Count the questionnaire responses given at each kiosk
        """
        counts = dict(
            self.env["attendance.kiosk.response"]._read_group(
                [("kiosk_id", "in", self.ids)],
                ["kiosk_id"],
                ["__count"],
            )
        )
        for kiosk in self:
            kiosk.response_count = counts.get(kiosk, 0)

    @api.constrains("employee_domain")
    def _check_employee_domain(self):
        """
        Summary: Refuse a "Who Can Sign In" filter that cannot be evaluated:
                 raises ValidationError with the reason
        """
        for kiosk in self:
            kiosk._kiosk_validate_domain(kiosk.employee_domain)

    @api.constrains(
        "auto_sign_out",
        "auto_sign_out_type",
        "auto_sign_out_hours",
        "auto_sign_out_time",
    )
    def _check_auto_sign_out(self):
        """
        Summary: Refuse an automatic sign out after zero hours or at a time outside
                 00:00-23:59: raises ValidationError
        """
        for kiosk in self.filtered("auto_sign_out"):
            if (
                kiosk.auto_sign_out_type == "duration"
                and kiosk.auto_sign_out_hours <= 0
            ):
                raise ValidationError(
                    _("Automatic sign out needs a number of hours greater than zero.")
                )
            if (
                kiosk.auto_sign_out_type == "time"
                and not 0 <= kiosk.auto_sign_out_time < 24
            ):
                raise ValidationError(
                    _("Automatic sign out time must be between 00:00 and 23:59.")
                )

    @api.constrains("identify_badge", "identify_name")
    def _check_identification(self):
        """
        Summary: Refuse a kiosk where workers can neither scan a badge nor select their
                 name: raises ValidationError
        """
        for kiosk in self:
            if not kiosk.identify_badge and not kiosk.identify_name:
                raise ValidationError(
                    _(
                        'Kiosk "%s" needs at least one way for workers to identify '
                        "themselves.",
                        kiosk.name,
                    )
                )

    # ── Actions ────────────────────────────────────────────────────────────
    def action_open_kiosk(self):
        """
        Summary: Open the kiosk page in a new browser tab
        Return: URL action
        """
        self.ensure_one()
        return {"type": "ir.actions.act_url", "url": self.kiosk_url, "target": "new"}

    def action_regenerate_url(self):
        """
        Summary: Give the kiosks a new access token and a new offline salt, so the old
                 URL stops working, and note it in the chatter. Only attendance
                 administrators: the button is hidden to the others, but a method can be
                 called by RPC by anyone who can read the kiosk. The write is done as
                 superuser because the salt is readable only by administrators; raises
                 AccessError
        """
        _check_attendance_admin(
            self.env, _("Only attendance administrators can regenerate the kiosk URL.")
        )
        for kiosk in self:
            kiosk.sudo().write(
                {"access_token": _new_token(), "offline_salt": _new_token()}
            )
            kiosk.message_post(
                body=_(
                    "The kiosk URL was regenerated. Devices using the old URL must be "
                    "set up again."
                )
            )

    def action_view_attendances(self):
        """
        Summary: List the attendances started at the kiosk; with present_only in the
                 context, only the ones still open
        Return: Window action on hr.attendance
        """
        self.ensure_one()
        domain = [("in_kiosk_id", "=", self.id)]
        if self.env.context.get("present_only"):
            domain.append(("check_out", "=", False))
        return {
            "type": "ir.actions.act_window",
            "name": _("Attendances: %s", self.name),
            "res_model": "hr.attendance",
            "view_mode": "list,form",
            "views": [
                (self.env.ref("hr_attendance.view_attendance_tree").id, "list"),
                (False, "form"),
            ],
            "domain": domain,
        }

    def action_view_responses(self):
        """
        Summary: List the questionnaire responses given at the kiosk
        Return: Window action on attendance.kiosk.response
        """
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "attendance_kiosks.action_attendance_kiosk_response"
        )
        action.update({"domain": [("kiosk_id", "=", self.id)], "context": {}})
        return action

    def action_view_eligible_employees(self):
        """
        Summary: List the employees who may sign in at the kiosk now
        Return: Window action on hr.employee
        """
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Can Sign In: %s", self.name),
            "res_model": "hr.employee",
            "view_mode": "list,form",
            "domain": [("id", "in", self._kiosk_eligible_employees().ids)],
        }
