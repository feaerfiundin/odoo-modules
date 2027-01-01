from datetime import datetime, time, timedelta

import pytz

from odoo import _, api, fields, models
from odoo.tools import format_datetime

# Anomalies whose hours are uncertain: they wait for the manager's check.
ANOMALIES_TO_CHECK = (
    "auto_shift_end",
    "auto_standard",
    "missing_check_in",
    "no_shift",
    "next_day",
    "late_check_out",
)


def _to_utc_naive(dt):
    """
    Summary: Naive UTC datetime of an aware datetime
    Parameters: dt - aware datetime
    Return: Naive datetime, in UTC
    """
    return dt.astimezone(pytz.utc).replace(tzinfo=None)


class HrAttendance(models.Model):
    _name = "hr.attendance"
    _inherit = ["hr.attendance", "mail.activity.mixin"]

    anomaly_type = fields.Selection(
        selection=[
            ("break_fixed", "Break check-out fixed"),
            ("double_badge", "Double badge ignored"),
            ("auto_shift_end", "Check-out forgotten: closed at shift end"),
            ("auto_standard", "Check-out forgotten: closed with tolerance"),
            ("missing_check_in", "Check-in after shift end: 0 hours"),
            ("no_shift", "Check-out forgotten on a day without shift: 0 hours"),
            ("next_day", "Check-out on a later day: closed at shift end"),
            ("late_check_out", "Check-out badged after the automatic check-out"),
        ],
        string="Anomaly",
        readonly=True,
        tracking=True,
        index=True,
    )
    anomaly_to_check = fields.Boolean(
        string="Anomaly to Check",
        readonly=True,
        index=True,
        help="The attendance was corrected automatically and its hours are "
        "uncertain: the attendance manager should check it.",
    )

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------

    def _get_check_in_day_intervals(self):
        """
        Summary: Scheduled work intervals (lunch excluded, leaves deducted) of the day
                 of the check-in, in the employee's timezone, sorted by start
        Return: Tuple (list of (start, stop) aware datetimes, aware check-in)
        """
        self.ensure_one()
        employee = self.employee_id
        tz = pytz.timezone(employee._get_tz())
        check_in = pytz.utc.localize(self.check_in).astimezone(tz)
        day_start = tz.localize(datetime.combine(check_in.date(), time.min))
        intervals = employee._get_expected_attendances(
            day_start, day_start + timedelta(days=1)
        )
        return sorted((start, stop) for start, stop, _rec in intervals), check_in

    def _get_shift_end(self):
        """
        Summary: End of the scheduled shift for the day of the check-in
        Return: Naive UTC datetime, or False when no scheduled work ends after the
                check-in (day off, public holiday, check-in after the end of the shift)
        """
        intervals, check_in = self._get_check_in_day_intervals()
        ends = [stop for _start, stop in intervals if stop > check_in]
        return _to_utc_naive(max(ends)) if ends else False

    def _format_time(self, dt):
        """
        Summary: Date and time for the messages, in the employee's timezone
        Parameters: dt - naive UTC datetime
        Return: String
        """
        return format_datetime(self.env, dt, tz=self.employee_id._get_tz())

    def _belongs_to_ended_shift(self, shift_end, now):
        """
        Summary: Whether `now` is closer to `shift_end` than to the start of the
                 employee's next scheduled shift (within 8 hours when there is none in a
                 week): a badge at that time still belongs to the shift that ended, e.g.
                 overtime past midnight
        Parameters: shift_end - naive UTC end of the shift
                    now       - naive UTC time of the badge
        Return: Boolean
        """
        self.ensure_one()
        shift_end = pytz.utc.localize(shift_end)
        now = pytz.utc.localize(now)
        intervals = self.employee_id._get_expected_attendances(
            shift_end, shift_end + timedelta(days=7)
        )
        starts = [start for start, _stop, _rec in intervals if start > shift_end]
        if not starts:
            return now - shift_end < timedelta(hours=8)
        return now - shift_end < min(starts) - now

    def _overlaps_other_attendance(self, check_out):
        """
        Summary: Whether another attendance of the employee starts between the check-in
                 and a check-out time
        Parameters: check_out - naive UTC check-out time
        Return: Boolean
        """
        self.ensure_one()
        return bool(
            self.search_count(
                [
                    ("id", "!=", self.id),
                    ("employee_id", "=", self.employee_id.id),
                    ("check_in", ">", self.check_in),
                    ("check_in", "<", check_out),
                ],
                limit=1,
            )
        )

    def _anomaly_label(self, anomaly_type):
        """
        Summary: Translated label of an anomaly type
        Parameters: anomaly_type - value of anomaly_type
        Return: String
        """
        return dict(self._fields["anomaly_type"]._description_selection(self.env))[
            anomaly_type
        ]

    def _flag_anomaly(self, anomaly_type, message):
        """
        Summary: Record an anomaly: chatter message always; the anomaly fields unless an
                 anomaly to check is already open. A new anomaly to check also sends the
                 approved overtime back to approval (validation by manager) and
                 schedules an activity for the attendance manager, when enabled
        Parameters: anomaly_type - value of anomaly_type
                    message      - text for the chatter and the activity
        """
        self.ensure_one()
        self.message_post(body=message)

        # Record the anomaly, without hiding an open one that needs a check
        to_check = anomaly_type in ANOMALIES_TO_CHECK
        if self.anomaly_to_check and not to_check:
            return  # keep the open anomaly, which needs a check
        already_open = self.anomaly_to_check
        self.write({"anomaly_type": anomaly_type, "anomaly_to_check": to_check})
        if not to_check or already_open:
            return

        # Uncertain hours: approved overtime goes back to approval
        company = self.employee_id.company_id
        if company.attendance_overtime_validation == "by_manager" and (
            self.overtime_status == "approved"
        ):
            self.overtime_status = "to_approve"

        # Activity for the attendance manager (or the user of the employee's manager)
        if not company.attendance_anomaly_activity:
            return
        manager = (
            self.employee_id.attendance_manager_id or self.employee_id.parent_id.user_id
        )
        if manager:
            self.sudo().activity_schedule(
                "mail.mail_activity_data_todo",
                user_id=manager.id,
                summary=_("Attendance anomaly: %s", self._anomaly_label(anomaly_type)),
                note=message,
            )

    def _close_with_anomaly(self, check_out, anomaly_type, reason, out_mode=None):
        """
        Summary: Close the attendance at a time and record the anomaly with that time
        Parameters: check_out    - naive UTC check-out time
                    anomaly_type - value of anomaly_type
                    reason       - first sentence of the message
                    out_mode     - check-out mode to record, None to keep it
        """
        self.ensure_one()
        vals = {"check_out": check_out}
        if out_mode:
            vals["out_mode"] = out_mode
        self.write(vals)
        self._flag_anomaly(
            anomaly_type,
            _(
                "%(reason)s Check-out set to %(time)s.",
                reason=reason,
                time=self._format_time(check_out),
            ),
        )

    def action_mark_anomaly_checked(self):
        """
        Summary: Button "Mark Anomaly Checked": clear the flag and mark the to-do
                 activities as done
        """
        self.write({"anomaly_to_check": False})
        self.activity_feedback(
            ["mail.mail_activity_data_todo"], feedback=_("Anomaly checked.")
        )

    # -------------------------------------------------------------------------
    # 1. Automatic check-out: shift end, or 0 hours when there is no shift
    # -------------------------------------------------------------------------

    @api.model
    def _cron_auto_check_out(self):
        """
        Summary: Keep the standard rule that decides *when* an attendance is closed
                 (scheduled hours + tolerance), then fix the check-out time of the
                 attendances it closed
        Return: The result of the core method
        """
        open_attendances = self.search([("check_out", "=", False)])
        res = super()._cron_auto_check_out()
        open_attendances.filtered(
            lambda att: att.check_out and att.out_mode == "auto_check_out"
        )._fix_auto_check_out()
        return res

    def _flag_auto_standard(self):
        """
        Summary: Record the anomaly of a check-out closed with the tolerance
        """
        self._flag_anomaly(
            "auto_standard",
            _("Check-out forgotten: closed with the tolerance."),
        )

    def _fix_auto_check_out(self):
        """
        Summary: Check-out time of the attendances closed by the automatic check-out:
                 the shift end, no hours without a shift or after its end, the tolerance
                 when the shift end is not usable (in the future, overlapping, or
                 disabled)
        """
        now = fields.Datetime.now()
        for attendance in self:
            if not attendance.employee_id.company_id.auto_check_out_at_shift_end:
                attendance._flag_auto_standard()
                continue
            intervals, check_in = attendance._get_check_in_day_intervals()
            if not intervals:
                attendance._close_with_anomaly(
                    attendance.check_in,
                    "no_shift",
                    _(
                        "Check-out forgotten on a day without scheduled shift: "
                        "no hours are counted."
                    ),
                )
                continue
            shift_end = attendance._get_shift_end()
            if not shift_end:
                attendance._close_with_anomaly(
                    attendance.check_in,
                    "missing_check_in",
                    _(
                        "Check-in recorded after the end of the shift, never "
                        "closed: probably a forgotten check-in that inverted the "
                        "following badges. No hours are counted."
                    ),
                )
            elif shift_end > now or attendance._overlaps_other_attendance(shift_end):
                attendance._flag_auto_standard()
            else:
                attendance._close_with_anomaly(
                    shift_end,
                    "auto_shift_end",
                    _("Check-out forgotten: closed at the end of the scheduled shift."),
                )

    # -------------------------------------------------------------------------
    # 2. Double badge at the kiosk
    # -------------------------------------------------------------------------

    def _is_double_badge(self, now):
        """
        Summary: Whether a badge comes within the double badge delay of the check-in
        Parameters: now - naive UTC time of the badge
        Return: Boolean
        """
        self.ensure_one()
        delay = self.employee_id.company_id.attendance_double_badge_delay
        return delay > 0 and now - self.check_in < timedelta(seconds=delay)

    # -------------------------------------------------------------------------
    # 3. Check-out on a later day than the check-in
    # -------------------------------------------------------------------------

    def _close_forgotten_previous_day(self, now):
        """
        Summary: Called on the open attendance when the employee badges. If it was
                 opened on an earlier day, the badge is the check-in of a new day: close
                 the open attendance at the end of its shift (0 hours without a shift).
                 Night shifts ending at midnight and overtime past midnight are regular
                 check-outs
        Parameters: now - naive UTC time of the badge
        Return: Boolean, True when the badge must become a check-in
        """
        self.ensure_one()
        employee = self.employee_id
        if not employee.company_id.attendance_next_day_fix or employee.is_flexible:
            return False
        intervals, check_in = self._get_check_in_day_intervals()
        tz = check_in.tzinfo
        if pytz.utc.localize(now).astimezone(tz).date() <= check_in.date():
            return False
        next_midnight = tz.localize(
            datetime.combine(check_in.date() + timedelta(days=1), time.min)
        )
        # A shift ending at 24:00 ends at 23:59:59.999999: night shift going on
        # past midnight, the badge is its regular check-out.
        if any(
            stop >= next_midnight - timedelta(seconds=1) for _start, stop in intervals
        ):
            return False
        shift_end = self._get_shift_end() or self.check_in
        if self._belongs_to_ended_shift(shift_end, now):
            return False  # overtime going on past midnight: a regular check-out
        reason = _(
            "Check-out badged on a later day (%s): the badge was recorded "
            "as the check-in of that day.",
            self._format_time(now),
        )
        self._close_with_anomaly(
            shift_end, "next_day", reason, out_mode="auto_check_out"
        )
        return True

    # -------------------------------------------------------------------------
    # Check-out badged after the automatic check-out
    # -------------------------------------------------------------------------

    def _reopen_for_late_check_out(self, now, mode=None):
        """
        Summary: Called on the last attendance of an employee who badges while checked
                 out. If the automatic check-out closed it during real work (overtime
                 beyond the tolerance, or work on a day without shift) and the badge
                 still belongs to that shift, the badge is the real check-out: record it
        Parameters: now  - naive UTC time of the badge
                    mode - check-out mode of the badge (kiosk, manual...)
        Return: Boolean, True when the badge was recorded as the check-out
        """
        self.ensure_one()
        if (
            not self.employee_id.company_id.auto_check_out_at_shift_end
            or self.out_mode != "auto_check_out"
            or self.anomaly_type not in ("auto_shift_end", "auto_standard", "no_shift")
            or not self.check_out
            or self.check_out > now
            or not self._belongs_to_ended_shift(self.check_out, now)
            or self._overlaps_other_attendance(now)
        ):
            return False
        self._close_with_anomaly(
            now,
            "late_check_out",
            _(
                "Check-out badged after the automatic check-out: the attendance "
                "was closed at the badge time."
            ),
            out_mode=mode or "manual",
        )
        return True

    # -------------------------------------------------------------------------
    # Check-out forgotten at the start of a break
    # -------------------------------------------------------------------------

    def _get_forgotten_break_start(self, grace):
        """
        Summary: For a closed attendance, the start of the scheduled break it spans when
                 its check-out falls between that break's start and the next shift's
                 start + grace
        Parameters: grace - timedelta after the start of the next shift
        Return: Naive UTC datetime, or False
        """
        self.ensure_one()
        intervals, check_in = self._get_check_in_day_intervals()
        tz = check_in.tzinfo
        check_out = pytz.utc.localize(self.check_out).astimezone(tz)
        break_start = False
        for (_start, stop), (next_start, _next_stop) in zip(
            intervals, intervals[1:], strict=False
        ):
            if check_in < stop < next_start and stop < check_out <= next_start + grace:
                break_start = stop
        return _to_utc_naive(break_start) if break_start else False

    def _fix_forgotten_break_check_out(self):
        """
        Summary: Called on the attendance just opened. If the employee checked out a few
                 minutes ago only to check in again after a break, the previous
                 attendance was never closed at the break: close it at the break start
        """
        self.ensure_one()
        company = self.employee_id.company_id
        if not company.attendance_break_fix:
            return
        delay = timedelta(minutes=company.attendance_break_fix_delay)
        grace = timedelta(minutes=company.attendance_break_fix_grace)
        previous = self.search(
            [
                ("id", "!=", self.id),
                ("employee_id", "=", self.employee_id.id),
                ("check_out", "!=", False),
                ("check_out", ">=", self.check_in - delay),
                ("check_out", "<=", self.check_in),
            ],
            order="check_out desc",
            limit=1,
        )
        if not previous or previous.out_mode == "auto_check_out":
            return
        break_start = previous._get_forgotten_break_start(grace)
        if not break_start or previous._overlaps_other_attendance(break_start):
            return
        previous._close_with_anomaly(
            break_start,
            "break_fixed",
            _(
                "Check-out forgotten at the start of the break: the employee "
                "checked out and in again when coming back."
            ),
        )
