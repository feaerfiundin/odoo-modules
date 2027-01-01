import math
from datetime import datetime, time, timedelta

import pytz

from odoo import models
from odoo.tools.float_utils import float_compare


def round_to_step(dt, step, tz, up):
    """
    Summary: Round an aware datetime to the clock grid of `step` minutes (08:00, 08:10,
             08:20... for 10) in timezone `tz`. Seconds are ignored, so 08:00:40 is
             still 08:00
    Parameters: dt   - aware datetime
                step - minutes of the grid, a divisor of 60
                tz   - pytz timezone of the grid
                up   - True to round up (check-ins), False down (check-outs)
    Return: Aware datetime, in UTC
    """
    local = dt.astimezone(tz)
    midnight = tz.localize(datetime.combine(local.date(), time.min))
    minutes = (local.replace(second=0, microsecond=0) - midnight).total_seconds() // 60
    slots = math.ceil(minutes / step) if up else math.floor(minutes / step)
    return tz.normalize(midnight + timedelta(minutes=slots * step)).astimezone(pytz.utc)


def _snap_to_planned(dt, planned, early, late):
    """
    Summary: The planned time when `dt` is within `early` before it or `late` after it
    Parameters: dt      - aware datetime of the badge
                planned - aware planned time
                early   - tolerance before the planned time (timedelta)
                late    - tolerance after the planned time (timedelta)
    Return: Aware datetime
    """
    if (dt < planned and planned - dt <= early) or (
        dt > planned and dt - planned <= late
    ):
        return planned
    return dt


def _local_day_bounds(day, tz):
    """
    Summary: Local midnight of `day` and of the next day. On DST change days the local
             day lasts 23 or 25 hours, and the day start given by Odoo keeps the UTC
             offset of the badge, so it can be an hour off
    Parameters: day - date
                tz  - pytz timezone of the employee
    Return: Tuple (start, stop) of naive UTC datetimes
    """
    start, stop = (
        tz.localize(datetime.combine(d, time.min))
        .astimezone(pytz.utc)
        .replace(tzinfo=None)
        for d in (day, day + timedelta(days=1))
    )
    return start, stop


def _has_shift(employee, day_start, day_stop, day, tz):
    """
    Summary: Whether the employee has scheduled work starting on `day`
    Parameters: employee  - hr.employee
                day_start - naive UTC local midnight of the day
                day_stop  - naive UTC local midnight of the next day
                day       - date
                tz        - pytz timezone of the employee
    Return: Boolean
    """
    intervals = employee._employee_attendance_intervals(
        pytz.utc.localize(day_start), pytz.utc.localize(day_stop)
    )
    return any(start.astimezone(tz).date() == day for start, _stop, _rec in intervals)


class HrAttendance(models.Model):
    _inherit = "hr.attendance"

    # -------------------------------------------------------------------------
    # Working days: round each check-in/check-out before Odoo splits the day
    # into time before, during and after the scheduled shift
    # -------------------------------------------------------------------------

    def _get_pre_post_work_time(self, employee, working_times, attendance_date):
        """
        Summary: Working days: round each check-in / check-out before Odoo splits the
                 day into time before, during and after the scheduled shift. The
                 tolerances apply first, as in Odoo
        Parameters: employee        - hr.employee
                    working_times   - dict date -> scheduled (start, stop) intervals
                    attendance_date - date
        Return: The result of the core method on the rounded attendances
        """
        company = employee.company_id
        overtime_step = company.attendance_overtime_step
        lateness_step = company.attendance_lateness_step
        day_times = working_times[attendance_date]
        if not (overtime_step or lateness_step) or not day_times:
            return super()._get_pre_post_work_time(
                employee, working_times, attendance_date
            )

        tz = pytz.timezone(employee._get_tz())
        planned_start = min(start for start, _stop in day_times)
        planned_end = max(stop for _start, stop in day_times)
        company_threshold = timedelta(minutes=company.overtime_company_threshold)
        employee_threshold = timedelta(minutes=company.overtime_employee_threshold)

        rounded = self.browse()
        for attendance in self:
            check_in = pytz.utc.localize(attendance.check_in)
            check_out = pytz.utc.localize(attendance.check_out)
            # Tolerances first, as Odoo does: within them the time counts as
            # the scheduled start/end and there is nothing to round.
            check_in = _snap_to_planned(
                check_in,
                planned_start,
                early=company_threshold,
                late=employee_threshold,
            )
            check_out = _snap_to_planned(
                check_out, planned_end, early=employee_threshold, late=company_threshold
            )
            check_in = self._round_check_in(
                check_in, planned_start, overtime_step, lateness_step, tz
            )
            check_out = self._round_check_out(
                check_out, planned_end, overtime_step, lateness_step, tz
            )
            check_out = max(check_out, check_in)
            rounded |= self.new(
                {
                    "employee_id": attendance.employee_id.id,
                    "check_in": check_in.replace(tzinfo=None),
                    "check_out": check_out.replace(tzinfo=None),
                }
            )
        return super(HrAttendance, rounded)._get_pre_post_work_time(
            employee, working_times, attendance_date
        )

    def _round_check_in(
        self, check_in, planned_start, overtime_step, lateness_step, tz
    ):
        """
        Summary: Check-ins are rounded up: an early arrival counts only whole overtime
                 steps (up to the planned start), a late arrival (also back from a
                 break) counts whole lateness steps
        Parameters: check_in      - aware check-in
                    planned_start - aware planned start
                    overtime_step - minutes, 0 for no rounding
                    lateness_step - minutes, 0 for no rounding
                    tz            - pytz timezone of the employee
        Return: Aware datetime
        """
        if check_in < planned_start:
            if not overtime_step:
                return check_in
            return min(
                round_to_step(check_in, overtime_step, tz, up=True), planned_start
            )
        if not lateness_step:
            return check_in
        return round_to_step(check_in, lateness_step, tz, up=True)

    def _round_check_out(
        self, check_out, planned_end, overtime_step, lateness_step, tz
    ):
        """
        Summary: Check-outs are rounded down: a late departure counts only whole
                 overtime steps (down to the planned end), an early departure counts
                 whole lateness steps
        Parameters: check_out     - aware check-out
                    planned_end   - aware planned end
                    overtime_step - minutes, 0 for no rounding
                    lateness_step - minutes, 0 for no rounding
                    tz            - pytz timezone of the employee
        Return: Aware datetime
        """
        if check_out > planned_end:
            if not overtime_step:
                return check_out
            return max(
                round_to_step(check_out, overtime_step, tz, up=False), planned_end
            )
        if not lateness_step:
            return check_out
        return round_to_step(check_out, lateness_step, tz, up=False)

    # -------------------------------------------------------------------------
    # Days without scheduled shift: every hour is overtime, in whole steps
    # -------------------------------------------------------------------------

    def _update_overtime(self, employee_attendance_dates=None):
        """
        Summary: Overtime of Odoo, then the rounding of the days without scheduled shift
        Parameters: employee_attendance_dates - dict employee -> set of (day start,
                                                date)
        Return: The result of the core method
        """
        if employee_attendance_dates is None:
            employee_attendance_dates = self._get_attendances_dates()
        res = super()._update_overtime(employee_attendance_dates)
        self._round_overtime_days_without_shift(employee_attendance_dates)
        return res

    def _round_overtime_days_without_shift(self, employee_attendance_dates):
        """
        Summary: Days without scheduled shift: every hour is overtime, in whole steps.
                 The overtime record of each such day (all attendances closed) gets the
                 rounded hours, or is deleted when none are left
        Parameters: employee_attendance_dates - dict employee -> set of (day start,
                                                date)
        """
        Overtime = self.env["hr.attendance.overtime"].sudo()
        to_recompute = self.browse()
        for employee, dates in employee_attendance_dates.items():
            step = employee.company_id.attendance_overtime_step
            if not step or employee.is_flexible:
                continue
            tz = pytz.timezone(employee._get_tz())
            for day in {day for _day_start, day in dates}:
                day_start, day_stop = _local_day_bounds(day, tz)
                if _has_shift(employee, day_start, day_stop, day, tz):
                    continue  # working day: handled by _get_pre_post_work_time
                attendances = self.search(
                    [
                        ("employee_id", "=", employee.id),
                        ("check_in", ">=", day_start),
                        ("check_in", "<", day_stop),
                    ]
                )
                if not attendances or any(not att.check_out for att in attendances):
                    continue
                overtime = Overtime.search(
                    [
                        ("employee_id", "=", employee.id),
                        ("date", "=", day),
                        ("adjustment", "=", False),
                    ]
                )
                if not overtime:
                    continue
                hours = attendances._rounded_hours(step, tz)
                if hours:
                    overtime.write({"duration": hours})
                else:
                    overtime.unlink()
                to_recompute |= attendances
        if to_recompute:
            to_recompute._recompute_overtime_hours()

    def _rounded_hours(self, step, tz):
        """
        Summary: Hours of these attendances with check-ins rounded up and check-outs
                 down
        Parameters: step - minutes of the grid
                    tz   - pytz timezone of the employee
        Return: Float, hours
        """
        return sum(
            max(
                timedelta(0),
                round_to_step(pytz.utc.localize(att.check_out), step, tz, up=False)
                - round_to_step(pytz.utc.localize(att.check_in), step, tz, up=True),
            ).total_seconds()
            / 3600
            for att in self
        )

    def _recompute_overtime_hours(self):
        # Same rule as Odoo: keep validated hours changed by hand
        """
        Summary: Recompute the overtime hours of these attendances, and their validated
                 hours unless changed by hand (same rule as Odoo)
        """
        manually_validated = self.filtered(
            lambda att: att.employee_id.company_id.attendance_overtime_validation
            == "no_validation"
            and float_compare(
                att.overtime_hours, att.validated_overtime_hours, precision_digits=2
            )
        )
        self.env.add_to_compute(self._fields["overtime_hours"], self)
        self.env.add_to_compute(
            self._fields["validated_overtime_hours"], self - manually_validated
        )
