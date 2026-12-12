from odoo import _, fields, models


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    def _attendance_action_change(self, geo_information=None):
        self.ensure_one()
        if self.attendance_state == "checked_in":
            open_attendance = self.env["hr.attendance"].search(
                [("employee_id", "=", self.id), ("check_out", "=", False)], limit=1
            )
            now = fields.Datetime.now()
            if open_attendance:
                mode = (geo_information or {}).get("mode")
                if mode == "kiosk" and open_attendance._is_double_badge(now):
                    # Second badge right after the check-in: ignore it.
                    open_attendance._flag_anomaly(
                        "double_badge",
                        _("Check-out badged %(seconds)s seconds after the "
                          "check-in at the kiosk: ignored as a double badge.",
                          seconds=int((now - open_attendance.check_in).total_seconds())),
                    )
                    return open_attendance
                if open_attendance._close_forgotten_previous_day(now):
                    self.invalidate_recordset(["last_attendance_id", "attendance_state"])
        else:
            last = self.env["hr.attendance"].search(
                [("employee_id", "=", self.id)], order="check_in desc", limit=1
            )
            mode = (geo_information or {}).get("mode")
            if last and last._reopen_for_late_check_out(fields.Datetime.now(), mode):
                self.invalidate_recordset(["last_attendance_id", "attendance_state"])
                return last
        attendance = super()._attendance_action_change(geo_information)
        if attendance and not attendance.check_out:
            # A check-in: if it comes right after a check-out that was really
            # a forgotten break check-out, fix it.
            attendance._fix_forgotten_break_check_out()
        return attendance
