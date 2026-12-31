from datetime import date, datetime

from odoo.exceptions import ValidationError
from odoo.tests.common import tagged

from .test_auto_checkout_shift_end import AttendanceShiftCase


@tagged("post_install", "-at_install")
class TestRounding(AttendanceShiftCase):
    """Calendar Mon-Fri 08:00-12:00 / lunch / 13:00-17:00, overtime every 15
    minutes, lateness every 10. 2024-02-01 is a Thursday."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.write({
            "overtime_company_threshold": 0,
            "overtime_employee_threshold": 0,
            "attendance_overtime_step": 15,
            "attendance_lateness_step": 10,
        })

    def _day(self, morning_in, afternoon_out, morning_out="12:00",
             afternoon_in="13:00", day="2024-02-01", employee=None):
        employee = employee or self.employee
        dt = lambda t: datetime.strptime(f"{day} {t}", "%Y-%m-%d %H:%M" + (":%S" if t.count(":") == 2 else ""))
        self.env["hr.attendance"].create([
            {"employee_id": employee.id, "check_in": dt(morning_in), "check_out": dt(morning_out)},
            {"employee_id": employee.id, "check_in": dt(afternoon_in), "check_out": dt(afternoon_out)},
        ])

    def _balance(self, day=date(2024, 2, 1), employee=None):
        """Overtime balance of the day, in minutes."""
        overtime = self.env["hr.attendance.overtime"].search([
            ("employee_id", "=", (employee or self.employee).id),
            ("date", "=", day),
            ("adjustment", "=", False),
        ])
        return round(sum(overtime.mapped("duration")) * 60)

    # Lateness ---------------------------------------------------------------

    def test_late_arrival_rounded_up(self):
        self._day("08:03", "17:00")
        self.assertEqual(self._balance(), -10)

    def test_seconds_ignored(self):
        self._day("08:00:40", "17:00")
        self.assertEqual(self._balance(), 0)

    def test_late_back_from_break(self):
        self._day("08:00", "17:00", afternoon_in="13:08")
        self.assertEqual(self._balance(), -10)

    def test_early_departure_rounded_down(self):
        self._day("08:00", "16:55")
        self.assertEqual(self._balance(), -10)

    # Overtime ---------------------------------------------------------------

    def test_early_arrival_whole_steps_only(self):
        self._day("07:40", "17:00")  # 20 minutes early: one step of 15
        self.assertEqual(self._balance(), 15)

    def test_early_arrival_below_one_step(self):
        self._day("07:52", "17:00")
        self.assertEqual(self._balance(), 0)

    def test_late_departure_whole_steps_only(self):
        self._day("08:00", "17:29")
        self.assertEqual(self._balance(), 15)

    def test_day_without_shift(self):
        self.env["hr.attendance"].create({
            "employee_id": self.employee.id,
            "check_in": datetime(2024, 2, 3, 9, 3),  # Saturday
            "check_out": datetime(2024, 2, 3, 11, 20),
        })
        # 09:03 -> 09:15, 11:20 -> 11:15
        self.assertEqual(self._balance(date(2024, 2, 3)), 120)

    def test_day_without_shift_below_one_step(self):
        self.env["hr.attendance"].create({
            "employee_id": self.employee.id,
            "check_in": datetime(2024, 2, 3, 9, 3),
            "check_out": datetime(2024, 2, 3, 9, 20),
        })
        self.assertEqual(self._balance(date(2024, 2, 3)), 0)

    def test_day_without_shift_on_dst_change(self):
        # 2026-03-29, Sunday in Rome: the local day lasts 23 hours (UTC+1 -> UTC+2).
        # Odoo starts it at 22:00 UTC (the offset of the badge): Saturday 23:10
        # local must not count on Sunday.
        self.env["hr.attendance"].create([
            {"employee_id": self.rome_employee.id,
             "check_in": datetime(2026, 3, 28, 22, 10),    # Saturday 23:10 local
             "check_out": datetime(2026, 3, 28, 22, 40)},  # Saturday 23:40 local
            {"employee_id": self.rome_employee.id,
             "check_in": datetime(2026, 3, 29, 8, 3),      # Sunday 10:03 local
             "check_out": datetime(2026, 3, 29, 9, 20)},   # Sunday 11:20 local
        ])
        # 10:15-11:15 on Sunday, 23:15-23:30 on Saturday
        self.assertEqual(self._balance(date(2026, 3, 29), employee=self.rome_employee), 60)
        self.assertEqual(self._balance(date(2026, 3, 28), employee=self.rome_employee), 15)

    # Settings ---------------------------------------------------------------

    def test_no_rounding_when_disabled(self):
        self.company.write({"attendance_overtime_step": 0, "attendance_lateness_step": 0})
        self._day("08:03", "17:29")
        self.assertEqual(self._balance(), 26)

    def test_tolerance_applies_before_rounding(self):
        self.company.overtime_employee_threshold = 5
        self._day("08:04", "17:00")
        self.assertEqual(self._balance(), 0)

    def test_tolerance_exceeded_then_rounded(self):
        self.company.overtime_employee_threshold = 5
        self._day("08:06", "17:00")
        self.assertEqual(self._balance(), -10)

    def test_step_must_divide_sixty(self):
        with self.assertRaises(ValidationError):
            self.company.attendance_lateness_step = 7
        with self.assertRaises(ValidationError):
            self.company.attendance_overtime_step = -15

    def test_step_change_recomputes(self):
        self.company.attendance_lateness_step = 0
        self._day("08:03", "17:00")
        self.assertEqual(self._balance(), -3)
        self.company.attendance_lateness_step = 15
        self.assertEqual(self._balance(), -15)

    def test_clock_grid_in_employee_timezone(self):
        # 08:03 in Rome = 07:03 UTC
        self._day("07:03", "16:00", morning_out="11:00", afternoon_in="12:00",
                  employee=self.rome_employee)
        self.assertEqual(self._balance(employee=self.rome_employee), -10)
