from datetime import datetime

from freezegun import freeze_time

from odoo.tests.common import TransactionCase, tagged


class AttendanceShiftCase(TransactionCase):
    """Company with automatic check-out (tolerance 1 hour) and employees on a
    Mon-Fri 08:00-12:00 / lunch / 13:00-17:00 calendar."""

    @classmethod
    def setUpClass(cls):
        """
        Summary: Company with automatic check-out (tolerance 1 hour); one employee in
                 UTC and one in Europe/Rome
        """
        super().setUpClass()
        cls.company = cls.env["res.company"].create(
            {
                "name": "Shift End Inc.",
                "auto_check_out": True,
                "auto_check_out_tolerance": 1,
            }
        )

        def calendar(tz):
            # Mon-Fri 08:00-12:00 / 13:00-17:00
            """
            Summary: Mon-Fri 08:00-12:00 / lunch / 13:00-17:00 calendar
            Parameters: tz - timezone of the calendar
            Return: resource.calendar
            """
            lines = []
            for day in "01234":
                lines += [
                    (
                        0,
                        0,
                        {
                            "name": "AM",
                            "dayofweek": day,
                            "hour_from": 8,
                            "hour_to": 12,
                            "day_period": "morning",
                        },
                    ),
                    (
                        0,
                        0,
                        {
                            "name": "Lunch",
                            "dayofweek": day,
                            "hour_from": 12,
                            "hour_to": 13,
                            "day_period": "lunch",
                        },
                    ),
                    (
                        0,
                        0,
                        {
                            "name": "PM",
                            "dayofweek": day,
                            "hour_from": 13,
                            "hour_to": 17,
                            "day_period": "afternoon",
                        },
                    ),
                ]
            return cls.env["resource.calendar"].create(
                {
                    "name": f"40h {tz}",
                    "tz": tz,
                    "company_id": cls.company.id,
                    "attendance_ids": [(5, 0, 0)] + lines,
                }
            )

        cls.employee = cls.env["hr.employee"].create(
            {
                "name": "Utc",
                "company_id": cls.company.id,
                "tz": "UTC",
                "resource_calendar_id": calendar("UTC").id,
            }
        )
        cls.rome_employee = cls.env["hr.employee"].create(
            {
                "name": "Rome",
                "company_id": cls.company.id,
                "tz": "Europe/Rome",
                "resource_calendar_id": calendar("Europe/Rome").id,
            }
        )

    def _open(self, employee, check_in):
        """
        Summary: Open attendance
        Parameters: employee - hr.employee
                    check_in - naive UTC check-in
        Return: hr.attendance
        """
        return self.env["hr.attendance"].create(
            {"employee_id": employee.id, "check_in": check_in}
        )


@tagged("post_install", "-at_install")
class TestAutoCheckoutShiftEnd(AttendanceShiftCase):
    @freeze_time("2024-02-01 23:00:00")  # Thursday
    def test_check_out_at_shift_end(self):
        # Late check-in: the standard rule would close at 10:00 + hours + tolerance
        """
        Summary: Check: check out at shift end
        """
        att = self._open(self.employee, datetime(2024, 2, 1, 10, 0))
        self.env["hr.attendance"]._cron_auto_check_out()
        self.assertEqual(att.check_out, datetime(2024, 2, 1, 17, 0))
        self.assertEqual(att.out_mode, "auto_check_out")
        self.assertEqual(att.anomaly_type, "auto_shift_end")
        self.assertTrue(att.anomaly_to_check)

    @freeze_time("2024-02-01 23:00:00")
    def test_check_out_at_shift_end_after_lunch(self):
        """
        Summary: Check: check out at shift end after lunch
        """
        self.env["hr.attendance"].create(
            {
                "employee_id": self.employee.id,
                "check_in": datetime(2024, 2, 1, 8, 0),
                "check_out": datetime(2024, 2, 1, 12, 0),
            }
        )
        att = self._open(self.employee, datetime(2024, 2, 1, 13, 0))
        self.env["hr.attendance"]._cron_auto_check_out()
        self.assertEqual(att.check_out, datetime(2024, 2, 1, 17, 0))

    @freeze_time("2024-02-05 23:00:00")
    def test_check_out_at_shift_end_past_day(self):
        """
        Summary: Check: check out at shift end past day
        """
        att = self._open(self.employee, datetime(2024, 2, 1, 9, 30))
        self.env["hr.attendance"]._cron_auto_check_out()
        self.assertEqual(att.check_out, datetime(2024, 2, 1, 17, 0))

    @freeze_time("2024-02-01 23:00:00")
    def test_check_out_at_shift_end_timezone(self):
        # 08:00 in Rome (UTC+1 in winter) -> shift ends 17:00 Rome = 16:00 UTC
        """
        Summary: Check: check out at shift end timezone
        """
        att = self._open(self.rome_employee, datetime(2024, 2, 1, 7, 0))
        self.env["hr.attendance"]._cron_auto_check_out()
        self.assertEqual(att.check_out, datetime(2024, 2, 1, 16, 0))

    @freeze_time("2024-02-02 12:00:00")
    def test_check_in_after_shift_end_no_hours(self):
        """
        Summary: Check: check in after shift end no hours
        """
        att = self._open(self.employee, datetime(2024, 2, 1, 18, 0))
        self.env["hr.attendance"]._cron_auto_check_out()
        self.assertEqual(att.check_out, att.check_in)
        self.assertEqual(att.worked_hours, 0)
        self.assertEqual(att.anomaly_type, "missing_check_in")
        self.assertTrue(att.anomaly_to_check)

    @freeze_time("2024-02-01 23:00:00")
    def test_disabled_keeps_standard(self):
        """
        Summary: Check: disabled keeps standard
        """
        self.company.auto_check_out_at_shift_end = False
        att = self._open(self.employee, datetime(2024, 2, 1, 10, 0))
        self.env["hr.attendance"]._cron_auto_check_out()
        self.assertTrue(att.check_out)
        self.assertNotEqual(att.check_out, datetime(2024, 2, 1, 17, 0))
        self.assertEqual(att.anomaly_type, "auto_standard")
        self.assertTrue(att.anomaly_to_check)

    @freeze_time("2024-02-01 15:00:00")
    def test_not_closed_within_tolerance(self):
        """
        Summary: Check: not closed within tolerance
        """
        att = self._open(self.employee, datetime(2024, 2, 1, 8, 0))
        self.env["hr.attendance"]._cron_auto_check_out()
        self.assertFalse(att.check_out)
