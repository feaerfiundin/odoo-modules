from datetime import datetime

from freezegun import freeze_time

from odoo.tests.common import tagged

from .test_auto_checkout_shift_end import AttendanceShiftCase


@tagged("post_install", "-at_install")
class TestBreakCheckOut(AttendanceShiftCase):
    """Calendar Mon-Fri 08:00-12:00 / lunch / 13:00-17:00. 2024-02-01 is a
    Thursday."""

    def _badge(self, employee, when):
        """
        Summary: Badge at a frozen time
        Parameters: employee - hr.employee
                    when     - time of the badge, UTC text
        Return: hr.attendance
        """
        with freeze_time(when):
            return employee._attendance_action_change()

    def test_forgotten_break_check_out(self):
        """
        Summary: Check: forgotten break check out
        """
        morning = self._badge(self.employee, "2024-02-01 08:00:00")
        # Forgot to check out at 12:00; back at 13:10 the kiosk offers the
        # check-out, then the employee checks in again.
        self._badge(self.employee, "2024-02-01 13:10:00")
        afternoon = self._badge(self.employee, "2024-02-01 13:10:20")
        self.assertEqual(morning.check_out, datetime(2024, 2, 1, 12, 0))
        self.assertEqual(afternoon.check_in, datetime(2024, 2, 1, 13, 10, 20))
        self.assertFalse(afternoon.check_out)
        self.assertAlmostEqual(morning.worked_hours, 4.0, places=2)
        self.assertEqual(morning.anomaly_type, "break_fixed")
        self.assertFalse(morning.anomaly_to_check)
        self.assertFalse(morning.activity_ids)

    def test_back_early_during_break(self):
        """
        Summary: Check: back early during break
        """
        morning = self._badge(self.employee, "2024-02-01 08:00:00")
        self._badge(self.employee, "2024-02-01 12:50:00")
        self._badge(self.employee, "2024-02-01 12:51:00")
        self.assertEqual(morning.check_out, datetime(2024, 2, 1, 12, 0))

    def test_timezone(self):
        # Rome is UTC+1 in February: break starts at 11:00 UTC
        """
        Summary: Check: timezone
        """
        morning = self._badge(self.rome_employee, "2024-02-01 07:00:00")
        self._badge(self.rome_employee, "2024-02-01 12:05:00")
        self._badge(self.rome_employee, "2024-02-01 12:06:00")
        self.assertEqual(morning.check_out, datetime(2024, 2, 1, 11, 0))

    def test_real_break_untouched(self):
        """
        Summary: Check: real break untouched
        """
        morning = self._badge(self.employee, "2024-02-01 08:00:00")
        self._badge(self.employee, "2024-02-01 12:05:00")
        self._badge(self.employee, "2024-02-01 13:00:00")
        self.assertEqual(morning.check_out, datetime(2024, 2, 1, 12, 5))

    def test_check_in_too_late_after_check_out(self):
        """
        Summary: Check: check in too late after check out
        """
        morning = self._badge(self.employee, "2024-02-01 08:00:00")
        self._badge(self.employee, "2024-02-01 13:05:00")
        self._badge(self.employee, "2024-02-01 13:20:00")  # > 5 minutes
        self.assertEqual(morning.check_out, datetime(2024, 2, 1, 13, 5))

    def test_check_out_too_far_in_next_shift(self):
        """
        Summary: Check: check out too far in next shift
        """
        morning = self._badge(self.employee, "2024-02-01 08:00:00")
        self._badge(self.employee, "2024-02-01 15:00:00")  # > 13:00 + 60 min
        self._badge(self.employee, "2024-02-01 15:01:00")
        self.assertEqual(morning.check_out, datetime(2024, 2, 1, 15, 0))

    def test_check_in_during_break(self):
        # Attendance started after the break started: nothing to fix
        """
        Summary: Check: check in during break
        """
        att = self._badge(self.employee, "2024-02-01 12:30:00")
        self._badge(self.employee, "2024-02-01 13:05:00")
        self._badge(self.employee, "2024-02-01 13:06:00")
        self.assertEqual(att.check_out, datetime(2024, 2, 1, 13, 5))

    def test_disabled(self):
        """
        Summary: Check: disabled
        """
        self.company.attendance_break_fix = False
        morning = self._badge(self.employee, "2024-02-01 08:00:00")
        self._badge(self.employee, "2024-02-01 13:10:00")
        self._badge(self.employee, "2024-02-01 13:10:20")
        self.assertEqual(morning.check_out, datetime(2024, 2, 1, 13, 10))

    def test_no_overtime_from_forgotten_break(self):
        """
        Summary: Check: no overtime from forgotten break
        """
        self._badge(self.employee, "2024-02-01 08:00:00")
        self._badge(self.employee, "2024-02-01 13:45:00")
        self._badge(self.employee, "2024-02-01 13:45:30")
        self._badge(self.employee, "2024-02-01 17:00:00")
        attendances = self.env["hr.attendance"].search(
            [("employee_id", "=", self.employee.id)]
        )
        self.assertAlmostEqual(sum(attendances.mapped("worked_hours")), 7.24, places=2)
