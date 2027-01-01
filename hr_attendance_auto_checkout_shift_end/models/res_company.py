from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.osv.expression import OR

STEP_FIELDS = ("attendance_overtime_step", "attendance_lateness_step")


class ResCompany(models.Model):
    _inherit = "res.company"

    auto_check_out_at_shift_end = fields.Boolean(
        string="Check-Out at Shift End",
        default=True,
        help="When an attendance is closed by the automatic check-out, record "
        "the end of the employee's scheduled shift as check-out time instead "
        "of the time computed from the tolerance. An attendance opened after "
        "the end of the shift, or on a day without shift, is closed with no "
        "hours.",
    )
    attendance_break_fix = fields.Boolean(
        string="Fix Forgotten Break Check-Out",
        default=True,
        help="When an employee forgot to check out at the start of a scheduled "
        "break, then checks out and in again when coming back, record the "
        "check-out at the start of the break.",
    )
    attendance_break_fix_delay = fields.Integer(
        string="Max Minutes Between Check-Out and Check-In",
        default=5,
    )
    attendance_break_fix_grace = fields.Integer(
        string="Max Minutes After Next Shift Start",
        default=60,
    )
    attendance_double_badge_delay = fields.Integer(
        string="Double Badge Delay (seconds)",
        default=60,
        help="At the kiosk, a check-out badged within this many seconds of the "
        "check-in is ignored. 0 disables the check.",
    )
    attendance_next_day_fix = fields.Boolean(
        string="Check-Out on a Later Day",
        default=True,
        help="When an employee badges on a later day than the open check-in, "
        "close the open attendance at the end of its shift and record the "
        "badge as the check-in of the new day.",
    )
    attendance_anomaly_activity = fields.Boolean(
        string="Anomaly Activities",
        default=True,
        help="Schedule an activity for the attendance manager of the employee "
        "on every attendance anomaly to check.",
    )
    attendance_overtime_step = fields.Integer(
        string="Overtime Step (minutes)",
        default=0,
        help="Overtime counts only in whole steps on the clock grid: with 15, "
        "a check-in at 07:40 counts from 07:45 and a check-out at 17:29 counts "
        "until 17:15. 0 disables the rounding. Must divide 60.",
    )
    attendance_lateness_step = fields.Integer(
        string="Lateness Step (minutes)",
        default=0,
        help="Late arrivals and early departures count in whole steps on the "
        "clock grid: with 10, a check-in at 08:03 counts from 08:10 and a "
        "check-out at 16:55 counts until 16:50. 0 disables the rounding. Must "
        "divide 60.",
    )

    @api.constrains(*STEP_FIELDS)
    def _check_attendance_steps(self):
        """
        Summary: The rounding steps must be 0 or divide 60; raise ValidationError
                 otherwise
        """
        for company in self:
            for field in STEP_FIELDS:
                step = company[field]
                if step and (step < 0 or 60 % step):
                    raise ValidationError(
                        _(
                            "The %(field)s must be 0 or divide 60 "
                            "(1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30, 60).",
                            field=self._fields[field].get_description(self.env)[
                                "string"
                            ],
                        )
                    )

    def write(self, vals):
        # Like Odoo does for the tolerances: a new step recomputes the
        # overtime of the company's attendances.
        """
        Summary: Write; a new rounding step recomputes the overtime of the company's
                 attendances, as Odoo does for the tolerances
        Parameters: vals - values to write
        Return: The result of the core method
        """
        changed = self.filtered(
            lambda c: any(f in vals and vals[f] != c[f] for f in STEP_FIELDS)
        )
        res = super().write(vals)
        if changed:
            self.env["hr.attendance"].search(
                OR([[("employee_id.company_id", "=", c.id)] for c in changed])
            )._update_overtime()
        return res
