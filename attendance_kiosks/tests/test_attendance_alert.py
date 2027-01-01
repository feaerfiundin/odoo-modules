from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tests.common import freeze_time

from .test_attendance_kiosk import AttendanceKioskCase


# Fixed noon: the tests sign in hours before 'now', which must stay on the same day
@freeze_time("2026-06-15 12:00:00")
@tagged("post_install", "-at_install")
class TestAttendanceAlerts(AttendanceKioskCase):
    @classmethod
    def setUpClass(cls):
        """
        Summary: An attendance officer who asks for the alerts, a channel, employees in
                 UTC
        """
        super().setUpClass()
        cls.manager = cls.env["res.users"].create(
            {
                "name": "Mia Manager",
                "login": "mia.alerts",
                "email": "mia@example.com",
                "groups_id": [
                    Command.link(
                        cls.env.ref("hr_attendance.group_hr_attendance_officer").id
                    )
                ],
                "tz": "UTC",
            }
        )
        cls.alice.tz = "UTC"
        cls.bob.tz = "UTC"
        cls.channel = cls.env["discuss.channel"].create(
            {"name": "Arrivals", "channel_type": "channel"}
        )
        cls.odoobot = cls.env.ref("base.partner_root")

    def make_alert(self, events, employees=None, **vals):
        """
        Summary: Recurring alert of the officer on some events
        Parameters: events    - event codes of the conditions
                    employees - hr.employee to watch, Alice by default
                    vals      - more values for the alert
        Return: attendance.alert
        """
        return self.env["attendance.alert"].create(
            {
                "name": "Test alert",
                "requester_id": self.manager.id,
                "employee_ids": [Command.set((employees or self.alice).ids)],
                "condition_ids": [Command.create({"event": event}) for event in events],
                "recurrence": "recurring",
                **vals,
            }
        )

    def sent(self, alert):
        """
        Summary: Events the alert has fired
        Parameters: alert - attendance.alert
        Return: List of event codes
        """
        return alert.log_ids.mapped("event")

    def chat_messages(self):
        """
        Summary: Messages OdooBot sent to the officer
        Return: mail.message recordset
        """
        chat = self.env["discuss.channel"].search(
            [
                ("channel_type", "=", "chat"),
                ("channel_member_ids.partner_id", "=", self.manager.partner_id.id),
            ]
        )
        return chat.message_ids.filtered(lambda m: m.author_id == self.odoobot)

    def test_first_sign_in_today_messages_requester(self):
        """
        Summary: The first sign in of the day messages the requester, the second does
                 not
        """
        alert = self.make_alert(["in_first_today"])
        now = fields.Datetime.now()
        self.kiosk._kiosk_sign_in(self.alice, now - timedelta(hours=2), [])
        self.assertEqual(self.sent(alert), ["in_first_today"])
        messages = self.chat_messages()
        self.assertEqual(len(messages), 1)
        self.assertIn("Alice Able", messages.body)
        self.assertIn("Front Door", messages.body)
        # A second sign in the same day is not the first.
        self.kiosk._kiosk_sign_out(self.alice, now - timedelta(hours=1))
        self.kiosk._kiosk_sign_in(self.alice, now - timedelta(minutes=30), [])
        self.assertEqual(len(alert.log_ids), 1)

    def test_message_in_kiosk_language(self):
        """
        Summary: The event in the message is translated like the rest of the text
        """
        self.env["res.lang"]._activate_lang("it_IT")
        self.env["ir.module.module"].search(
            [("name", "=", "attendance_kiosks")]
        )._update_translations(["it_IT"])
        self.make_alert(["in_first_today"])
        kiosk = self.kiosk.with_context(lang="it_IT")
        kiosk._kiosk_sign_in(
            self.alice.with_context(lang="it_IT"), fields.Datetime.now(), []
        )
        body = self.chat_messages().body
        self.assertIn("primo ingresso di oggi", body)
        self.assertNotIn("first sign in today", body)

    def test_every_sign_in_and_out(self):
        """
        Summary: "Every" conditions fire on each sign in and sign out
        """
        alert = self.make_alert(["in_every", "out_every"])
        now = fields.Datetime.now()
        self.kiosk._kiosk_sign_in(self.alice, now - timedelta(hours=3), [])
        self.kiosk._kiosk_sign_out(self.alice, now - timedelta(hours=2))
        self.kiosk._kiosk_sign_in(self.alice, now - timedelta(hours=1), [])
        self.assertEqual(
            sorted(self.sent(alert)), ["in_every", "in_every", "out_every"]
        )

    def test_first_sign_out_today(self):
        """
        Summary: "First sign out today" fires once a day
        """
        alert = self.make_alert(["out_first_today"])
        now = fields.Datetime.now()
        self.kiosk._kiosk_sign_in(self.alice, now - timedelta(hours=3), [])
        self.kiosk._kiosk_sign_out(self.alice, now - timedelta(hours=2))
        self.kiosk._kiosk_sign_in(self.alice, now - timedelta(hours=1), [])
        self.kiosk._kiosk_sign_out(self.alice, now - timedelta(minutes=30))
        self.assertEqual(self.sent(alert), ["out_first_today"])

    def test_site_conditions(self):
        """
        Summary: Site conditions follow the work location of the kiosk used
        """
        alert = self.make_alert(
            ["in_first_site", "in_first_site_today", "out_first_site_today"]
        )
        now = fields.Datetime.now()
        self.kiosk._kiosk_sign_in(self.alice, now - timedelta(hours=4), [])
        # First ever at the Workshop: matches the first condition only (one message per
        # sign in).
        self.assertEqual(self.sent(alert), ["in_first_site"])
        # Moving to the Yard: signs out of the Workshop and in at the Yard.
        self.kiosk_yard._kiosk_sign_in(self.alice, now - timedelta(hours=3), [])
        self.assertEqual(
            sorted(self.sent(alert)),
            ["in_first_site", "in_first_site", "out_first_site_today"],
        )
        # Back at the Workshop later today: not the first time there, not first today.
        self.kiosk._kiosk_sign_in(self.alice, now - timedelta(hours=2), [])
        self.assertEqual(len(alert.log_ids), 4)  # only the Yard sign out fires
        self.assertEqual(alert.log_ids.sorted("id")[-1].event, "out_first_site_today")

    def test_site_filter(self):
        """
        Summary: A condition limited to a site fires only there
        """
        alert = self.make_alert(["in_every"])
        alert.condition_ids.location_ids = self.yard
        now = fields.Datetime.now()
        self.kiosk._kiosk_sign_in(self.alice, now - timedelta(hours=2), [])
        self.assertFalse(alert.log_ids)
        self.kiosk_yard._kiosk_sign_in(self.alice, now - timedelta(hours=1), [])
        self.assertEqual(alert.log_ids.work_location_id, self.yard)

    def test_once_off_archives(self):
        """
        Summary: A once-only alert archives itself after firing
        """
        alert = self.make_alert(["in_every"], recurrence="once")
        now = fields.Datetime.now()
        self.kiosk._kiosk_sign_in(self.alice, now - timedelta(hours=2), [])
        self.assertFalse(alert.active)
        self.assertTrue(alert.last_triggered)
        self.kiosk._kiosk_sign_out(self.alice, now - timedelta(hours=1))
        self.kiosk._kiosk_sign_in(self.alice, now - timedelta(minutes=30), [])
        self.assertEqual(len(alert.log_ids), 1)

    def test_only_watched_employees(self):
        """
        Summary: Other employees do not fire the alert
        """
        alert = self.make_alert(["in_every"])
        self.kiosk._kiosk_sign_in(self.bob, fields.Datetime.now(), [])
        self.assertFalse(alert.log_ids)

    def test_post_to_channel_for_everyone(self):
        """
        Summary: An alert on everyone can post to a channel without messaging the
                 requester
        """
        alert = self.make_alert(
            ["in_every", "out_every"],
            employees=self.alice,
            all_employees=True,
            notify_requester=False,
            channel_ids=[Command.set(self.channel.ids)],
        )
        now = fields.Datetime.now()
        self.kiosk._kiosk_sign_in(self.bob, now - timedelta(hours=1), [])
        self.kiosk._kiosk_sign_out(self.bob, now)
        posts = self.channel.message_ids.filtered(lambda m: m.author_id == self.odoobot)
        self.assertEqual(len(posts), 2)
        self.assertTrue(any("signed out" in p.body for p in posts))
        self.assertFalse(self.chat_messages(), "The requester asked not to be messaged")
        self.assertEqual(len(alert.log_ids), 2)

    def test_schedule_window(self):
        """
        Summary: Days and start date of the schedule are respected
        """
        now = fields.Datetime.now()
        weekday = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][now.weekday()]
        alert = self.make_alert(["in_every"], **{weekday: False})
        self.kiosk._kiosk_sign_in(self.alice, now, [])
        self.assertFalse(alert.log_ids, "Not on this weekday")
        alert.write({weekday: True, "date_start": now.date() + timedelta(days=1)})
        self.kiosk._kiosk_sign_out(self.alice, now)
        self.kiosk._kiosk_sign_in(self.alice, now, [])
        self.assertFalse(alert.log_ids, "Not started yet")

    def test_backdated_entries_do_not_alert(self):
        """
        Summary: Attendances entered days later fire no alert
        """
        alert = self.make_alert(["in_every"])
        old = fields.Datetime.now() - timedelta(days=3)
        self.env["hr.attendance"].create(
            {
                "employee_id": self.alice.id,
                "check_in": old,
                "check_out": old + timedelta(hours=8),
            }
        )
        self.assertFalse(alert.log_ids)

    def test_systray_style_check_in_out(self):
        """
        Summary: Attendances not made at a kiosk fire alerts at the employee's own work
                 location
        """
        alert = self.make_alert(["in_every", "out_every"])
        attendance = self.env["hr.attendance"].create(
            {"employee_id": self.alice.id, "check_in": fields.Datetime.now()}
        )
        attendance.write({"check_out": fields.Datetime.now()})
        self.assertEqual(sorted(self.sent(alert)), ["in_every", "out_every"])
        self.assertEqual(
            alert.log_ids.work_location_id, attendance.employee_id.work_location_id
        )

    def test_company_aware(self):
        """
        Summary: Employees of another company do not fire this company's alerts
        """
        other = self.env["res.company"].create({"name": "Other Co"})
        outsider = self.env["hr.employee"].create(
            {"name": "Out Sider", "company_id": other.id, "tz": "UTC"}
        )
        alert = self.make_alert(["in_every"], all_employees=True)
        self.env["hr.attendance"].create(
            {"employee_id": outsider.id, "check_in": fields.Datetime.now()}
        )
        self.assertFalse(
            alert.log_ids,
            "Another company's employees do not trigger this company's alerts",
        )
        self.assertEqual(alert.company_id, self.env.company)

    def test_officer_sees_only_own_alerts(self):
        """
        Summary: An officer sees only their own alerts
        """
        mine = self.make_alert(["in_every"])
        theirs = self.make_alert(["in_every"], requester_id=self.env.user.id)
        visible = self.env["attendance.alert"].with_user(self.manager).search([])
        self.assertIn(mine, visible)
        self.assertNotIn(theirs, visible)

    def officer_alert(self, **vals):
        """
        Summary: Create an alert as the attendance officer, who is not a manager
        Parameters: vals - values for the alert, after the defaults of make_alert
        Return: attendance.alert
        """
        return (
            self.env["attendance.alert"]
            .with_user(self.manager)
            .create(
                {
                    "name": "Officer alert",
                    "requester_id": self.manager.id,
                    "employee_ids": [Command.set(self.alice.ids)],
                    "condition_ids": [
                        Command.create(
                            {
                                "event": "in_every",
                                "location_ids": [Command.set(self.location.ids)],
                            }
                        )
                    ],
                    **vals,
                }
            )
        )

    def test_officer_alerts_only_for_own_kiosks(self):
        """
        Summary: An officer watches only the sites of the kiosks they are responsible
                 for, always naming the site
        """
        with self.assertRaises(ValidationError):
            self.officer_alert()
        self.kiosk.manager_ids = self.manager
        self.assertTrue(self.officer_alert())
        with self.assertRaises(ValidationError):
            self.officer_alert(condition_ids=[Command.create({"event": "in_every"})])
        with self.assertRaises(ValidationError):
            self.officer_alert(
                condition_ids=[
                    Command.create(
                        {
                            "event": "in_every",
                            "location_ids": [Command.set(self.yard.ids)],
                        }
                    )
                ]
            )

    def test_officer_posts_only_to_own_channels(self):
        """
        Summary: An officer posts only to channels they are a member of; a manager to
                 any
        """
        self.kiosk.manager_ids = self.manager
        with self.assertRaises(ValidationError):
            self.officer_alert(channel_ids=[Command.set(self.channel.ids)])
        self.channel.add_members(partner_ids=self.manager.partner_id.ids)
        self.assertTrue(self.officer_alert(channel_ids=[Command.set(self.channel.ids)]))
        boss = self.env["res.users"].create(
            {
                "name": "Max Boss",
                "login": "max.alerts",
                "email": "max@example.com",
                "groups_id": [
                    Command.link(
                        self.env.ref("hr_attendance.group_hr_attendance_manager").id
                    )
                ],
            }
        )
        other = self.env["discuss.channel"].create(
            {"name": "Office", "channel_type": "channel"}
        )
        alert = (
            self.env["attendance.alert"]
            .with_user(boss)
            .create(
                {
                    "name": "Boss alert",
                    "requester_id": boss.id,
                    "all_employees": True,
                    "condition_ids": [Command.create({"event": "in_every"})],
                    "channel_ids": [Command.set(other.ids)],
                }
            )
        )
        self.assertTrue(alert)
