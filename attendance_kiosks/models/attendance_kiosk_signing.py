"""Sign in and sign out at a kiosk: identification tickets, the attendance values,
the moves between kiosks and the automatic sign out."""

import logging
import time as time_module
import uuid

from odoo import _, api, fields, models
from odoo.tools import consteq
from odoo.tools.misc import hmac as hmac_tool

from .kiosk_tools import _iso_utc

_logger = logging.getLogger(__name__)

# How long a worker's identification at the kiosk stays valid for an action.
TICKET_LIFETIME_SECONDS = 10 * 60


class AttendanceKioskSigningMixin(models.AbstractModel):
    _name = "attendance.kiosk.signing.mixin"
    _description = "Attendance Kiosk: Sign in and sign out"

    # ── Automatic sign out ─────────────────────────────────────────────────
    def _kiosk_apply_auto_sign_out(self, attendance, due):
        """
        Summary: Close an attendance as signed out automatically by this kiosk, never
                 before its sign in, and note it in the attendance chatter
        Parameters: attendance - open hr.attendance started at this kiosk
                    due        - naive UTC datetime of the automatic sign out
        """
        self.ensure_one()
        attendance.sudo().write(
            {
                "check_out": max(due, attendance.check_in),
                "out_mode": "auto_check_out",
                "out_kiosk_id": self.id,
            }
        )
        attendance.sudo().message_post(
            body=_(
                "Automatically signed out by kiosk %(kiosk)s at %(time)s.",
                kiosk=self.name,
                time=self._kiosk_format_datetime(attendance.check_out),
            )
        )

    @api.model
    def _cron_auto_sign_out(self):
        """
        Summary: Scheduled action: sign out every open attendance whose automatic sign
                 out is due. Each attendance has its own savepoint, so one failure is
                 logged and does not stop the others
        """
        now = fields.Datetime.now()
        attendances = (
            self.env["hr.attendance"]
            .sudo()
            .search(
                [
                    ("check_out", "=", False),
                    ("in_kiosk_id.auto_sign_out", "=", True),
                ]
            )
        )
        for attendance in attendances:
            kiosk = attendance.in_kiosk_id
            due = kiosk._kiosk_auto_sign_out_due(attendance.check_in)
            if due and due <= now:
                try:
                    with self.env.cr.savepoint():
                        kiosk._kiosk_apply_auto_sign_out(attendance, due)
                except Exception:
                    _logger.exception(
                        "Automatic sign out failed for attendance %s", attendance.id
                    )

    def _kiosk_open_attendance(self, employee, now):
        """
        Summary: The employee's open attendance, after applying an overdue automatic
                 sign out: the cron runs every few minutes, the kiosk must not wait for
                 it
        Parameters: employee - hr.employee
                    now      - naive UTC datetime of the request
        Return: hr.attendance (sudo), empty when the employee is not signed in
        """
        attendance = (
            self.env["hr.attendance"]
            .sudo()
            .search(
                [
                    ("employee_id", "=", employee.id),
                    ("check_out", "=", False),
                ],
                order="check_in desc",
                limit=1,
            )
        )

        # An attendance started at a kiosk may already be past its automatic sign out
        if attendance and attendance.in_kiosk_id:
            due = attendance.in_kiosk_id._kiosk_auto_sign_out_due(attendance.check_in)
            if due and due <= now:
                attendance.in_kiosk_id._kiosk_apply_auto_sign_out(attendance, due)
                return self.env["hr.attendance"]
        return attendance

    # ── Identification tickets ─────────────────────────────────────────────
    def _kiosk_make_ticket(self, employee):
        """
        Summary: Ticket that proves the worker was identified at this kiosk (badge or
                 name and PIN): '<kiosk>:<employee>:<issued>:<nonce>:<HMAC signature>'.
                 The random nonce makes two tickets of the same second different, so
                 that using one does not use the other. The sign in or sign out that
                 follows must present it within TICKET_LIFETIME_SECONDS
        Parameters: employee - hr.employee just identified
        Return: String
        """
        self.ensure_one()
        issued = int(time_module.time())
        message = f"{self.id}:{employee.id}:{issued}:{uuid.uuid4().hex}"
        signature = hmac_tool(self.env(su=True), "attendance_kiosk", message)
        return f"{message}:{signature}"

    def _kiosk_check_ticket(self, ticket, employee_id):
        """
        Summary: Check a ticket made by _kiosk_make_ticket: same kiosk, same employee,
                 not expired, with a valid signature and not used yet
                 (_kiosk_use_ticket)
        Parameters: ticket      - string sent by the kiosk
                    employee_id - id of the employee the action is for
        Return: Boolean
        """
        self.ensure_one()
        try:
            kiosk_id, emp_id, issued, nonce, signature = (ticket or "").split(":")
            kiosk_id, emp_id, issued = int(kiosk_id), int(emp_id), int(issued)
        except ValueError:
            return False

        # Same kiosk and employee, still valid, and signed by this database
        if kiosk_id != self.id or emp_id != employee_id:
            return False
        if time_module.time() - issued > TICKET_LIFETIME_SECONDS:
            return False
        expected = hmac_tool(
            self.env(su=True),
            "attendance_kiosk",
            f"{kiosk_id}:{emp_id}:{issued}:{nonce}",
        )
        if not consteq(expected, signature):
            return False
        return (
            not self.env["attendance.kiosk.attempt"]
            .sudo()
            .search_count(
                [
                    ("kiosk_id", "=", self.id),
                    ("kind", "=", "ticket"),
                    ("value", "=", signature),
                ],
                limit=1,
            )
        )

    def _kiosk_use_ticket(self, ticket):
        """
        Summary: Mark a ticket as used, so that it cannot sign in or out a second time
        Parameters: ticket - ticket checked by _kiosk_check_ticket
        """
        self.ensure_one()
        self.env["attendance.kiosk.attempt"]._kiosk_record(
            self, "ticket", value=ticket.rsplit(":", 1)[-1]
        )

    # ── Sign in / sign out ─────────────────────────────────────────────────
    def _kiosk_sign_in(self, employee, when, answers, offline=False, event=None):
        """
        Summary: Sign the employee in at this kiosk. Online, the sign in rules, the
                 settings of the kiosk where they are signed in and the questionnaires
                 are enforced; offline events were already checked by the kiosk with the
                 data it had, so they are recorded as they happened. An open attendance
                 at another kiosk is closed first. Creates the attendance and the
                 questionnaire responses
        Parameters: employee - hr.employee
                    when     - naive UTC datetime of the sign in
                    answers  - questionnaire answers posted by the kiosk
                    offline  - True for an event recorded offline and synced now
                    event    - id of the offline event, so a re-sent event is applied
                               once
        Return: Dictionary for the kiosk, with 'status' signed_in, refused, blocked,
                questionnaire_required or error
        """
        self.ensure_one()
        # An offline event already synced, or a worker already signed in here
        employee = employee.sudo()
        if event and self.env["hr.attendance"].sudo().search_count(
            [("kiosk_event_in", "=", event)], limit=1
        ):
            return {"status": "signed_in", "duplicate": True}
        attendance = self._kiosk_open_attendance(employee, when)
        if attendance and attendance.in_kiosk_id == self:
            if offline:
                return {"status": "signed_in", "duplicate": True}
            return {"status": "error", "message": _("You are already signed in here.")}

        # Online only: sign in rules, and the kiosk where they are signed in may refuse
        if not offline:
            evaluation = self._kiosk_evaluate(employee)[employee.id]
            if not evaluation["ok"]:
                return {"status": "refused", "reasons": evaluation["reasons"]}
            if attendance and self._kiosk_open_payload(attendance)["block_in"]:
                return {
                    "status": "error",
                    "message": _(
                        "You are signed in at %(kiosk)s. Please sign out there first.",
                        kiosk=attendance.in_kiosk_id.name,
                    ),
                }

        # Questionnaires: refuse the sign in when one is unanswered or an answer blocks
        # it
        questionnaires = self._kiosk_questionnaires_due(employee, when)
        if offline:
            # Record whatever the kiosk asked, even if the rules have changed since.
            answered = {int(a.get("questionnaire_id") or 0) for a in answers or []}
            questionnaires = (
                self.env["attendance.kiosk.questionnaire"]
                .sudo()
                .browse([qid for qid in answered if qid])
                .exists()
            )
        response_vals, blocked, missing = self.env[
            "attendance.kiosk.response"
        ]._kiosk_prepare(
            self,
            employee,
            questionnaires,
            answers,
            when,
            strict=not offline,
        )
        if missing:
            return {
                "status": "questionnaire_required",
                "questionnaire_ids": missing.ids,
                "message": _("Please answer every question."),
            }
        Response = self.env["attendance.kiosk.response"].sudo()
        if blocked:
            for vals in response_vals:
                vals["blocked"] = True
            Response.create(response_vals)
            return {"status": "blocked", "messages": blocked}

        # Close the attendance open at another kiosk, then open the new one with its
        # responses
        if attendance:
            if attendance.check_in > when:
                return {
                    "status": "error",
                    "message": _(
                        "A later sign in already exists for %s.", employee.name
                    ),
                }
            attendance.write(
                {
                    "check_out": when,
                    "out_mode": "kiosk",
                    "out_kiosk_id": self.id,
                    "kiosk_transferred": True,
                    "kiosk_offline_out": offline,
                }
            )
        new_attendance = (
            self.env["hr.attendance"]
            .sudo()
            .create(self._kiosk_prepare_attendance_vals(employee, when, offline, event))
        )
        for vals in response_vals:
            vals["attendance_id"] = new_attendance.id
        Response.create(response_vals)
        return {
            "status": "signed_in",
            "time": _iso_utc(new_attendance.check_in),
            "open": self._kiosk_open_payload(new_attendance),
            "transferred_from": attendance.in_kiosk_id.name if attendance else None,
        }

    def _kiosk_prepare_attendance_vals(self, employee, when, offline, event):
        """
        Summary: Values of the attendance a sign in at this kiosk creates
        Parameters: employee - hr.employee
                    when     - naive UTC datetime of the sign in
                    offline  - True for an event recorded offline
                    event    - id of the offline event, or None
        Return: Dictionary for hr.attendance.create
        """
        return {
            "employee_id": employee.id,
            "check_in": when,
            "in_mode": "kiosk",
            "in_kiosk_id": self.id,
            "kiosk_offline_in": offline,
            "kiosk_event_in": event or False,
        }

    def _kiosk_correct_auto_sign_out(self, employee, when, event):
        """
        Summary: Offline sign out of a worker the server already signed out
                 automatically: keep the time the worker actually left, if it is not
                 before the sign in, and note it in the attendance chatter. Otherwise
                 the event is taken as already applied
        Parameters: employee - hr.employee
                    when     - naive UTC datetime of the offline sign out
                    event    - id of the offline event
        Return: Dictionary for the kiosk, with 'status' signed_out
        """
        last = (
            self.env["hr.attendance"]
            .sudo()
            .search([("employee_id", "=", employee.id)], order="check_in desc", limit=1)
        )
        if last and last.out_mode == "auto_check_out" and last.check_in <= when:
            last.write(
                {
                    "check_out": when,
                    "out_mode": "kiosk",
                    "out_kiosk_id": self.id,
                    "kiosk_offline_out": True,
                    "kiosk_event_out": event or False,
                }
            )
            last.message_post(
                body=_("Sign out time corrected from the offline kiosk %s.", self.name)
            )
            return {"status": "signed_out", "time": _iso_utc(when)}
        return {"status": "signed_out", "duplicate": True}

    def _kiosk_sign_out(self, employee, when, offline=False, event=None):
        """
        Summary: Sign the employee out at this kiosk. Online, the setting of the kiosk
                 where they signed in can refuse it. Offline, a sign out that arrives
                 after the server already signed them out automatically corrects that
                 time
        Parameters: employee - hr.employee
                    when     - naive UTC datetime of the sign out
                    offline  - True for an event recorded offline and synced now
                    event    - id of the offline event, so a re-sent event is applied
                               once
        Return: Dictionary for the kiosk, with 'status' signed_out or error
        """
        self.ensure_one()
        employee = employee.sudo()
        Attendance = self.env["hr.attendance"].sudo()
        if event and Attendance.search_count(
            [("kiosk_event_out", "=", event)], limit=1
        ):
            return {"status": "signed_out", "duplicate": True}

        # Not signed in: online it is an error, offline it may correct an automatic sign
        # out
        attendance = self._kiosk_open_attendance(employee, when)
        if not attendance:
            if offline:
                return self._kiosk_correct_auto_sign_out(employee, when, event)
            return {"status": "error", "message": _("You are not signed in.")}

        # The kiosk where they signed in may require the sign out there
        if not offline and self._kiosk_open_payload(attendance)["block_out"]:
            return {
                "status": "error",
                "message": _(
                    "You signed in at %(kiosk)s, so you must sign out there.",
                    kiosk=attendance.in_kiosk_id.name,
                ),
            }

        # Never close before the sign in: offline it is an error, online the sign out
        # moves to it
        if attendance.check_in > when:
            if offline:
                return {
                    "status": "error",
                    "message": _(
                        "A later sign in already exists for %s.", employee.name
                    ),
                }
            when = attendance.check_in
        attendance.write(
            {
                "check_out": when,
                "out_mode": "kiosk",
                "out_kiosk_id": self.id,
                "kiosk_offline_out": offline,
                "kiosk_event_out": event or False,
            }
        )
        return {
            "status": "signed_out",
            "time": _iso_utc(attendance.check_out),
            "check_in": _iso_utc(attendance.check_in),
            "worked_hours": attendance.worked_hours,
        }
