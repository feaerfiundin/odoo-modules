"""What the kiosk script receives: the questionnaires due, the employees with their
state (and the hashes for offline use) and the kiosk settings."""

import hashlib

from odoo import _, fields, models

from .kiosk_tools import _iso_utc


class AttendanceKioskPayloadMixin(models.AbstractModel):
    _name = "attendance.kiosk.payload.mixin"
    _description = "Attendance Kiosk: Data sent to the kiosk page"

    # ── Questionnaires ─────────────────────────────────────────────────────
    def _kiosk_active_questionnaire_lines(self):
        """
        Summary: Questionnaire lines of the kiosk whose questionnaire is active and has
                 questions, in sequence
        Return: attendance.kiosk.questionnaire.line recordset
        """
        return self.questionnaire_line_ids.filtered(
            lambda line: line.questionnaire_id.active
            and line.questionnaire_id.question_ids
        ).sorted("sequence")

    def _kiosk_history(self, employees):
        """
        Summary: Last sign in dates that the questionnaire triggers depend on, with two
                 grouped queries for all the employees
        Parameters: employees - hr.employee recordset
        Return: Dictionary {employee_id: {'any': 'YYYY-MM-DD' or None, 'loc':
                'YYYY-MM-DD' or None}}: kiosk date of the last sign in anywhere and at
                this kiosk's work location
        """
        self.ensure_one()
        Attendance = self.env["hr.attendance"].sudo()
        last_any = dict(
            Attendance._read_group(
                [("employee_id", "in", employees.ids)],
                ["employee_id"],
                ["check_in:max"],
            )
        )
        last_loc = dict(
            Attendance._read_group(
                [
                    ("employee_id", "in", employees.ids),
                    ("kiosk_work_location_id", "=", self.work_location_id.id),
                ],
                ["employee_id"],
                ["check_in:max"],
            )
        )

        def as_date(dt):
            """
            Summary: Kiosk date of a naive UTC datetime, as text
            Parameters: dt - naive UTC datetime, or None
            Return: String 'YYYY-MM-DD', or None
            """
            return self._kiosk_local_date(dt).isoformat() if dt else None

        return {
            employee.id: {
                "any": as_date(last_any.get(employee)),
                "loc": as_date(last_loc.get(employee)),
            }
            for employee in employees
        }

    def _kiosk_line_targets(self, employees):
        """
        Summary: Employees each active questionnaire line applies to
        Parameters: employees - hr.employee recordset
        Return: Dictionary {line_id: set of employee ids}
        """
        return {
            line.id: self._kiosk_matching_ids(line.employee_domain, employees)
            for line in self._kiosk_active_questionnaire_lines()
        }

    def _kiosk_questionnaires_due(self, employee, now):
        """
        Summary: Questionnaires the employee must answer to sign in now, according to
                 the lines that apply to them and their triggers
        Parameters: employee - hr.employee
                    now      - naive UTC datetime of the sign in
        Return: attendance.kiosk.questionnaire recordset
        """
        self.ensure_one()
        history = self._kiosk_history(employee)[employee.id]
        targets = self._kiosk_line_targets(employee)
        today = self._kiosk_local_date(now).isoformat()
        due = self.env["attendance.kiosk.questionnaire"]
        for line in self._kiosk_active_questionnaire_lines():
            if employee.id not in targets[line.id]:
                continue
            if line._is_due(history, today):
                due |= line.questionnaire_id
        return due

    # ── Kiosk payloads ─────────────────────────────────────────────────────
    def _kiosk_hash(self, value):
        """
        Summary: Hash a badge ID or a PIN with the kiosk's salt, as the kiosk script
                 does offline: sha256('<salt>:<value>')
        Parameters: value - badge ID or PIN
        Return: Hexadecimal string, or None without a value
        """
        if not value:
            return None
        return hashlib.sha256(
            f"{self.sudo().offline_salt}:{value}".encode()
        ).hexdigest()

    def _kiosk_open_payload(self, attendance):
        """
        Summary: Data of an open attendance for the kiosk script: where and when it
                 started, when it is signed out automatically, and whether the kiosk it
                 started at refuses sign ins or sign outs elsewhere
        Parameters: attendance - open hr.attendance, or an empty recordset
        Return: Dictionary, or None without an attendance
        """
        if not attendance:
            return None
        other = attendance.in_kiosk_id
        due = other._kiosk_auto_sign_out_due(attendance.check_in) if other else None
        return {
            "kiosk_id": other.id or None,
            "kiosk_name": other.name or _("Attendances app"),
            "check_in": _iso_utc(attendance.check_in),
            "auto_out": _iso_utc(due),
            "block_in": bool(
                other and other.id != self.id and other.other_sign_in_action == "block"
            ),
            "block_out": bool(
                other and other.id != self.id and other.other_sign_out_action == "block"
            ),
        }

    def _kiosk_employee_payloads(self, employees):
        """
        Summary: Everything the kiosk needs to know about these employees, online or
                 offline: name, photo, eligibility, open attendance, history and
                 questionnaire lines; the hashes of badge and PIN only with offline use
        Parameters: employees - hr.employee recordset, in the order to show
        Return: List of dictionaries, one per employee
        """
        self.ensure_one()
        # Read everything for all the employees at once
        employees = employees.sudo()
        evaluation = self._kiosk_evaluate(employees)
        history = self._kiosk_history(employees)
        targets = self._kiosk_line_targets(employees)
        open_attendances = {
            attendance.employee_id.id: attendance
            for attendance in self.env["hr.attendance"]
            .sudo()
            .search(
                [("employee_id", "in", employees.ids), ("check_out", "=", False)],
                order="check_in",
            )
        }
        # One entry per employee; the hashes are sent only when the kiosk may work
        # offline
        payloads = []
        for employee in employees:
            payloads.append(
                {
                    "id": employee.id,
                    "name": employee.name,
                    "job": employee.job_title or "",
                    "avatar": f"/kiosk/{self.sudo().access_token}/avatar/{employee.id}",
                    "badge": self._kiosk_hash(employee.barcode)
                    if self.offline_enabled
                    else None,
                    "pin": self._kiosk_hash(employee.pin)
                    if self.offline_enabled
                    else None,
                    "has_pin": bool(employee.pin),
                    **evaluation[employee.id],
                    "open": self._kiosk_open_payload(open_attendances.get(employee.id)),
                    "history": history[employee.id],
                    "lines": [
                        line_id
                        for line_id, ids in targets.items()
                        if employee.id in ids
                    ],
                }
            )
        return payloads

    def _kiosk_config(self):
        """
        Summary: Settings of the kiosk for the kiosk script (config.json):
                 identification, offline use, automatic sign out, questionnaire lines
                 and questionnaires
        Return: Dictionary
        """
        self.ensure_one()
        lines = self._kiosk_active_questionnaire_lines()
        return {
            "id": self.id,
            "name": self.name,
            "company": self.company_id.name,
            "location": self.work_location_id.name,
            "welcome": self.welcome_message or "",
            "identify_badge": self.identify_badge,
            "identify_name": self.identify_name,
            "require_pin": self.require_pin,
            "offline": self.offline_enabled,
            "refresh_minutes": max(self.roster_refresh_minutes, 1),
            "salt": self.sudo().offline_salt if self.offline_enabled else None,
            "auto_sign_out": {
                "enabled": self.auto_sign_out,
                "type": self.auto_sign_out_type,
                "hours": self.auto_sign_out_hours,
                "time": self.auto_sign_out_time,
            },
            "lines": [
                {
                    "id": line.id,
                    "questionnaire_id": line.questionnaire_id.id,
                    "trigger": line.trigger,
                }
                for line in lines
            ],
            "questionnaires": [q._kiosk_payload() for q in lines.questionnaire_id],
            "visitors": self._kiosk_visitor_config(),
            "server_time": _iso_utc(fields.Datetime.now()),
        }
