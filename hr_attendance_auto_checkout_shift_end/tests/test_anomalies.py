from datetime import datetime

from freezegun import freeze_time

from odoo.tests import new_test_user
from odoo.tests.common import tagged

from .test_auto_checkout_shift_end import AttendanceShiftCase

KIOSK = {"mode": "kiosk"}


@tagged("post_install", "-at_install")
class TestAnomalies(AttendanceShiftCase):
    """Calendar Mon-Fri 08:00-12:00 / lunch / 13:00-17:00. 2024-02-01 is a
    Thursday, 2024-02-03 a Saturday."""

    @classmethod
    def setUpClass(cls):
        """
        Summary: An attendance officer as the attendance manager of the employee
        """
        super().setUpClass()
        cls.manager = new_test_user(
            cls.env,
            login="att_manager",
            groups="base.group_user,hr_attendance.group_hr_attendance_officer",
            company_id=cls.company.id,
            company_ids=[(6, 0, cls.company.ids)],
        )
        cls.employee.attendance_manager_id = cls.manager

    def _badge(self, when, employee=None, geo=None):
        """
        Summary: Badge at a frozen time
        Parameters: when     - time of the badge, UTC text
                    employee - hr.employee, the UTC one by default
                    geo      - badge data, e.g. {"mode": "kiosk"}
        Return: hr.attendance
        """
        with freeze_time(when):
            return (employee or self.employee)._attendance_action_change(geo)

    def _cron(self, when):
        """
        Summary: Automatic check-out at a frozen time
        Parameters: when - UTC text
        """
        with freeze_time(when):
            self.env["hr.attendance"]._cron_auto_check_out()

    def _attendances(self, employee=None):
        """
        Summary: Attendances of an employee, by check-in
        Parameters: employee - hr.employee, the UTC one by default
        Return: hr.attendance
        """
        return self.env["hr.attendance"].search(
            [("employee_id", "=", (employee or self.employee).id)], order="check_in"
        )

    # 1. ----------------------------------------------------------------------

    def test_activity_for_manager_and_check(self):
        """
        Summary: Check: activity for manager and check
        """
        att = self._badge("2024-02-01 08:00:00")
        self._cron("2024-02-01 23:00:00")
        self.assertEqual(att.anomaly_type, "auto_shift_end")
        activity = att.activity_ids
        self.assertEqual(len(activity), 1)
        self.assertEqual(activity.user_id, self.manager)
        activity.action_feedback(feedback="ok")
        self.assertFalse(att.anomaly_to_check)
        self.assertEqual(att.anomaly_type, "auto_shift_end")

    def test_mark_checked_button(self):
        """
        Summary: Check: mark checked button
        """
        att = self._badge("2024-02-01 08:00:00")
        self._cron("2024-02-01 23:00:00")
        att.action_mark_anomaly_checked()
        self.assertFalse(att.anomaly_to_check)
        self.assertFalse(att.activity_ids)

    def test_no_activity_when_disabled(self):
        """
        Summary: Check: no activity when disabled
        """
        self.company.attendance_anomaly_activity = False
        att = self._badge("2024-02-01 08:00:00")
        self._cron("2024-02-01 23:00:00")
        self.assertTrue(att.anomaly_to_check)
        self.assertFalse(att.activity_ids)

    def test_forgotten_afternoon_check_in_no_overtime(self):
        # 08:00 in, 12:00 out, forgot 13:00, badge at 17:00 becomes a check-in
        """
        Summary: Check: forgotten afternoon check in no overtime
        """
        self._badge("2024-02-01 08:00:00")
        self._badge("2024-02-01 12:00:00")
        evening = self._badge("2024-02-01 17:00:00")
        self._cron("2024-02-02 07:00:00")
        self.assertEqual(evening.check_out, evening.check_in)
        self.assertEqual(evening.anomaly_type, "missing_check_in")
        self.assertEqual(sum(self._attendances().mapped("worked_hours")), 4)
        self.assertLessEqual(sum(self._attendances().mapped("overtime_hours")), 0)

    def test_day_without_shift_no_hours(self):
        """
        Summary: Check: day without shift no hours
        """
        att = self._badge("2024-02-03 09:00:00")  # Saturday
        self._cron("2024-02-04 07:00:00")
        self.assertEqual(att.check_out, att.check_in)
        self.assertEqual(att.anomaly_type, "no_shift")
        self.assertTrue(att.anomaly_to_check)

    # 2. ----------------------------------------------------------------------

    def test_double_badge_at_kiosk_ignored(self):
        """
        Summary: Check: double badge at kiosk ignored
        """
        att = self._badge("2024-02-01 08:00:00", geo=KIOSK)
        same = self._badge("2024-02-01 08:00:05", geo=KIOSK)
        self.assertEqual(same, att)
        self.assertFalse(att.check_out)
        self.assertEqual(self.employee.attendance_state, "checked_in")
        self.assertEqual(att.anomaly_type, "double_badge")
        self.assertFalse(att.anomaly_to_check)
        self._badge("2024-02-01 12:00:00", geo=KIOSK)
        self.assertEqual(att.check_out, datetime(2024, 2, 1, 12, 0))

    def test_double_badge_after_delay_is_check_out(self):
        """
        Summary: Check: double badge after delay is check out
        """
        att = self._badge("2024-02-01 08:00:00", geo=KIOSK)
        self._badge("2024-02-01 08:01:30", geo=KIOSK)
        self.assertEqual(att.check_out, datetime(2024, 2, 1, 8, 1, 30))

    def test_double_badge_only_at_kiosk(self):
        """
        Summary: Check: double badge only at kiosk
        """
        att = self._badge("2024-02-01 08:00:00", geo={"mode": "systray"})
        self._badge("2024-02-01 08:00:05", geo={"mode": "systray"})
        self.assertEqual(att.check_out, datetime(2024, 2, 1, 8, 0, 5))

    def test_double_badge_disabled(self):
        """
        Summary: Check: double badge disabled
        """
        self.company.attendance_double_badge_delay = 0
        att = self._badge("2024-02-01 08:00:00", geo=KIOSK)
        self._badge("2024-02-01 08:00:05", geo=KIOSK)
        self.assertTrue(att.check_out)

    def test_break_fix_then_double_badge(self):
        # Forgot the break check-out; at 13:10 out + in, then a bounce badge
        """
        Summary: Check: break fix then double badge
        """
        morning = self._badge("2024-02-01 08:00:00", geo=KIOSK)
        self._badge("2024-02-01 13:10:00", geo=KIOSK)
        afternoon = self._badge("2024-02-01 13:10:20", geo=KIOSK)
        self._badge("2024-02-01 13:10:40", geo=KIOSK)
        self.assertEqual(morning.check_out, datetime(2024, 2, 1, 12, 0))
        self.assertFalse(afternoon.check_out)

    # 3. ----------------------------------------------------------------------

    def test_check_out_next_day(self):
        """
        Summary: Check: check out next day
        """
        self.company.auto_check_out = False
        self._badge("2024-02-01 08:00:00", geo=KIOSK)
        self._badge("2024-02-01 12:00:00", geo=KIOSK)
        afternoon = self._badge("2024-02-01 13:00:00", geo=KIOSK)
        new_day = self._badge("2024-02-02 08:00:00", geo=KIOSK)
        self.assertEqual(afternoon.check_out, datetime(2024, 2, 1, 17, 0))
        self.assertEqual(afternoon.anomaly_type, "next_day")
        self.assertTrue(afternoon.anomaly_to_check)
        self.assertNotEqual(new_day, afternoon)
        self.assertEqual(new_day.check_in, datetime(2024, 2, 2, 8, 0))
        self.assertFalse(new_day.check_out)
        self.assertEqual(self.employee.attendance_state, "checked_in")
        self.assertEqual(sum(self._attendances().mapped("worked_hours")), 8)

    def test_check_out_next_day_after_shift_end(self):
        """
        Summary: Check: check out next day after shift end
        """
        self.company.auto_check_out = False
        evening = self._badge("2024-02-01 18:00:00", geo=KIOSK)
        self._badge("2024-02-02 08:00:00", geo=KIOSK)
        self.assertEqual(evening.check_out, evening.check_in)
        self.assertEqual(evening.anomaly_type, "next_day")

    def test_check_out_next_day_disabled(self):
        """
        Summary: Check: check out next day disabled
        """
        self.company.auto_check_out = False
        self.company.attendance_next_day_fix = False
        att = self._badge("2024-02-01 13:00:00", geo=KIOSK)
        self._badge("2024-02-02 08:00:00", geo=KIOSK)
        self.assertEqual(att.check_out, datetime(2024, 2, 2, 8, 0))
        self.assertEqual(self.employee.attendance_state, "checked_out")

    def test_night_shift_not_split(self):
        """
        Summary: Check: night shift not split
        """
        self.company.auto_check_out = False
        lines = []
        for day in "0123456":
            lines += [
                (
                    0,
                    0,
                    {
                        "name": "N1",
                        "dayofweek": day,
                        "hour_from": 22,
                        "hour_to": 24,
                        "day_period": "afternoon",
                    },
                ),
                (
                    0,
                    0,
                    {
                        "name": "N2",
                        "dayofweek": day,
                        "hour_from": 0,
                        "hour_to": 6,
                        "day_period": "morning",
                    },
                ),
            ]
        night = self.env["resource.calendar"].create(
            {
                "name": "Night",
                "tz": "UTC",
                "company_id": self.company.id,
                "attendance_ids": [(5, 0, 0)] + lines,
            }
        )
        self.employee.resource_calendar_id = night
        att = self._badge("2024-02-01 22:00:00", geo=KIOSK)
        self._badge("2024-02-02 06:00:00", geo=KIOSK)
        self.assertEqual(att.check_out, datetime(2024, 2, 2, 6, 0))
        self.assertFalse(att.anomaly_type)

    # Badges belonging to the shift that ended ---------------------------------

    def test_late_check_out_after_auto_close(self):
        # Overtime beyond the tolerance: the cron closes at 17:00 at 20:30,
        # then the employee badges out at 21:00
        """
        Summary: Check: late check out after auto close
        """
        self._badge("2024-02-01 08:00:00", geo=KIOSK)
        self._badge("2024-02-01 12:00:00", geo=KIOSK)
        afternoon = self._badge("2024-02-01 13:00:00", geo=KIOSK)
        self._cron("2024-02-01 20:30:00")
        self.assertEqual(afternoon.check_out, datetime(2024, 2, 1, 17, 0))
        same = self._badge("2024-02-01 21:00:00", geo=KIOSK)
        self.assertEqual(same, afternoon)
        self.assertEqual(afternoon.check_out, datetime(2024, 2, 1, 21, 0))
        self.assertEqual(afternoon.anomaly_type, "late_check_out")
        self.assertTrue(afternoon.anomaly_to_check)
        self.assertEqual(len(afternoon.activity_ids), 1)
        self.assertEqual(self.employee.attendance_state, "checked_out")

    def test_next_morning_after_auto_close_is_check_in(self):
        """
        Summary: Check: next morning after auto close is check in
        """
        self._badge("2024-02-01 08:00:00", geo=KIOSK)
        self._badge("2024-02-01 12:00:00", geo=KIOSK)
        afternoon = self._badge("2024-02-01 13:00:00", geo=KIOSK)
        self._cron("2024-02-01 20:30:00")
        new_day = self._badge("2024-02-02 07:55:00", geo=KIOSK)
        self.assertNotEqual(new_day, afternoon)
        self.assertEqual(afternoon.check_out, datetime(2024, 2, 1, 17, 0))
        self.assertEqual(afternoon.anomaly_type, "auto_shift_end")
        self.assertFalse(new_day.check_out)

    def test_overtime_past_midnight_is_check_out(self):
        """
        Summary: Check: overtime past midnight is check out
        """
        self.company.auto_check_out = False
        afternoon = self._badge("2024-02-01 13:00:00", geo=KIOSK)
        self._badge("2024-02-02 00:20:00", geo=KIOSK)
        self.assertEqual(afternoon.check_out, datetime(2024, 2, 2, 0, 20))
        self.assertFalse(afternoon.anomaly_type)
        self.assertEqual(self.employee.attendance_state, "checked_out")

    def test_work_on_day_without_shift_beyond_tolerance(self):
        # Saturday 09:00-13:30: the cron closes at 0 hours at 12:30, the
        # check-out badge at 13:30 restores the real hours
        """
        Summary: Check: work on day without shift beyond tolerance
        """
        att = self._badge("2024-02-03 09:00:00", geo=KIOSK)
        self._cron("2024-02-03 12:30:00")
        self.assertEqual(att.anomaly_type, "no_shift")
        self.assertEqual(att.worked_hours, 0)
        same = self._badge("2024-02-03 13:30:00", geo=KIOSK)
        self.assertEqual(same, att)
        self.assertEqual(att.check_out, datetime(2024, 2, 3, 13, 30))
        self.assertEqual(att.anomaly_type, "late_check_out")
        self.assertEqual(att.worked_hours, 4.5)
        self.assertEqual(self.employee.attendance_state, "checked_out")
