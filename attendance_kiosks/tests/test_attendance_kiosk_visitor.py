import json
from datetime import datetime, timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.base.models.ir_qweb import QWebException

from .test_attendance_kiosk import AttendanceKioskCase


@tagged("post_install", "-at_install")
class TestKioskVisitors(AttendanceKioskCase, HttpCase):
    @classmethod
    def setUpClass(cls):
        """
        Summary: Visitors at the test kiosk Front Door, with a host who has a user and
                 two visitor badges
        """
        super().setUpClass()
        cls.host_user = new_test_user(
            cls.env, "visit.host", groups="base.group_user", name="Hannah Host"
        )
        cls.host = cls.env["hr.employee"].create(
            {
                "name": "Hannah Host",
                "user_id": cls.host_user.id,
                "company_id": cls.company.id,
            }
        )
        cls.kiosk.write(
            {
                "visitor_enabled": True,
                "visitor_host_ids": [(4, cls.host.id)],
                "visitor_privacy_notice": "Your data is kept for 12 months.",
                "visitor_close_time": 20.0,
            }
        )
        Badge = cls.env["attendance.kiosk.visitor.badge"]
        cls.badge1 = Badge.create(
            {"name": "Visitor 1", "code": "VIS0001", "kiosk_id": cls.kiosk.id}
        )
        cls.badge2 = Badge.create(
            {"name": "Visitor 2", "code": "VIS0002", "kiosk_id": cls.kiosk.id}
        )

    def post(self, path, data):
        """
        Summary: POST JSON to a route of the test kiosk
        Parameters: path - route after /kiosk/<token>
                    data - value to send as JSON
        Return: HTTP response
        """
        return self.url_open(
            f"/kiosk/{self.kiosk.access_token}{path}",
            data=json.dumps(data),
            headers={"Content-Type": "application/json"},
        )

    def visitor(self, **changes):
        """
        Summary: Registration data of a visitor, with changes
        Return: Dictionary for /visitor/sign_in
        """
        data = {
            "visitor_company": "Acme Service",
            "visitor_name": "Victor Visit",
            "email": "victor@example.com",
            "host_id": self.host.id,
            "privacy_accepted": True,
            "badge": "VIS0001",
        }
        data.update(changes)
        return data

    def host_messages(self):
        """
        Summary: Bodies of the messages OdooBot sent to the host
        Return: List of strings
        """
        chats = self.env["discuss.channel"].search(
            [
                ("channel_type", "=", "chat"),
                ("channel_member_ids.partner_id", "=", self.host_user.partner_id.id),
            ]
        )
        return chats.message_ids.filtered(
            lambda m: m.author_id == self.env.ref("base.partner_root")
        ).mapped("body")

    def test_visitor_enters_and_leaves(self):
        """
        Summary: A visitor registers with a badge, the host is told, the badge is in
                 use; passing the badge on the home screen records the exit and frees it
        """
        result = self.post("/visitor/sign_in", self.visitor()).json()
        self.assertEqual(result["status"], "visitor_in")
        visit = self.env["attendance.kiosk.visit"].search(
            [("kiosk_id", "=", self.kiosk.id)]
        )
        self.assertEqual(
            (visit.visitor_name, visit.host_id, visit.badge_id),
            ("Victor Visit", self.host, self.badge1),
        )
        self.assertTrue(visit.on_site and visit.privacy_accepted)
        self.assertTrue(
            any(
                "Victor Visit" in body and "Visitor 1" in body
                for body in self.host_messages()
            )
        )
        self.assertEqual(self.badge1.visit_id, visit)

        # The badge passed on the home screen is a visitor badge, then the exit is
        # recorded
        self.assertEqual(
            self.post("/identify", {"method": "badge", "badge": "VIS0001"}).json(),
            {"status": "visitor_badge"},
        )
        result = self.post("/visitor/sign_out", {"badge": "VIS0001"}).json()
        self.assertEqual(result["status"], "visitor_out")
        self.assertFalse(visit.on_site)
        self.assertFalse(self.badge1.visit_id)
        self.assertEqual(
            self.post("/visitor/sign_out", {"badge": "VIS0001"}).status_code, 409
        )

    def test_registration_refused(self):
        """
        Summary: Missing or wrong data, a host the kiosk does not offer, the privacy
                 notice not accepted, a badge in use or unknown, and a kiosk without
                 visitors are refused, and no visit is recorded for them
        """
        Visit = self.env["attendance.kiosk.visit"]
        for changes, status in (
            ({"visitor_name": " "}, 409),
            ({"email": "not an email"}, 409),
            ({"visitor_company": "x" * 200}, 409),
            ({"host_id": self.alice.id}, 409),
            ({"privacy_accepted": False}, 409),
            ({"badge": "ALICE01"}, 404),
            ({"badge": "NOPE"}, 404),
        ):
            with self.subTest(changes=changes):
                self.assertEqual(
                    self.post("/visitor/sign_in", self.visitor(**changes)).status_code,
                    status,
                )
        self.assertFalse(Visit.search_count([]))
        self.assertEqual(self.post("/visitor/sign_in", self.visitor()).status_code, 200)
        self.assertEqual(
            self.post(
                "/visitor/sign_in", self.visitor(visitor_name="Other")
            ).status_code,
            409,
            "A badge in use is refused",
        )
        self.kiosk.visitor_enabled = False
        self.assertEqual(
            self.post("/visitor/sign_in", self.visitor(badge="VIS0002")).status_code,
            403,
        )

    def test_visit_closed_at_closing_time_and_deleted(self):
        """
        Summary: The cron closes a visit still open after the closing time as exit not
                 recorded, frees the badge and tells the host; visits older than the
                 retention are deleted
        """
        Visit = self.env["attendance.kiosk.visit"]
        visit = Visit.create(
            {
                "visitor_name": "Late Larry",
                "visitor_company": "Acme",
                "email": "larry@example.com",
                "host_id": self.host.id,
                "kiosk_id": self.kiosk.id,
                "badge_id": self.badge2.id,
                "check_in": datetime(2026, 3, 2, 9, 0),
            }
        )
        old = Visit.create(
            {
                "visitor_name": "Old Olga",
                "visitor_company": "Acme",
                "email": "olga@example.com",
                "host_id": self.host.id,
                "kiosk_id": self.kiosk.id,
                "check_in": datetime(2025, 1, 10, 9, 0),
                "check_out": datetime(2025, 1, 10, 11, 0),
            }
        )
        with patch.object(
            fields.Datetime, "now", return_value=datetime(2026, 3, 2, 21, 0)
        ):
            Visit._cron_close_and_delete()
        self.assertEqual(visit.check_out, datetime(2026, 3, 2, 20, 0))
        self.assertTrue(visit.exit_not_recorded)
        self.assertFalse(self.badge2.visit_id)
        self.assertTrue(any("Late Larry" in body for body in self.host_messages()))
        self.assertFalse(old.exists())

    def test_visits_only_for_kiosk_managers(self):
        """
        Summary: Visits are visible to administrators and to the officers responsible
                 for the kiosk, not to the other officers
        """
        officer = new_test_user(
            self.env,
            "visit.officer",
            groups="hr_attendance.group_hr_attendance_officer",
        )
        self.post("/visitor/sign_in", self.visitor())
        Visit = self.env["attendance.kiosk.visit"]
        self.assertFalse(Visit.with_user(officer).search([]))
        self.kiosk.manager_ids = officer
        self.assertEqual(len(Visit.with_user(officer).search([])), 1)

    def test_badge_code_not_an_employee_badge(self):
        """
        Summary: A visitor badge cannot have the code of an employee badge, new badges
                 get a random code
        """
        Badge = self.env["attendance.kiosk.visitor.badge"]
        with self.assertRaises(ValidationError):
            Badge.create(
                {"name": "Visitor 3", "code": "ALICE01", "kiosk_id": self.kiosk.id}
            )
        first, second = Badge.create(
            [
                {"name": "Visitor 4", "kiosk_id": self.kiosk.id},
                {"name": "Visitor 5", "kiosk_id": self.kiosk.id},
            ]
        )
        self.assertEqual(len(first.code), 10)
        self.assertNotEqual(first.code, second.code)
        html = (
            self.env["ir.actions.report"]
            ._render_qweb_html(
                "attendance_kiosks.report_visitor_badges", self.badge1.ids
            )[0]
            .decode()
        )
        self.assertIn("Visitor 1", html)
        self.assertIn("value=VIS0001", html)

    def test_config_lists_hosts_only_with_visitors(self):
        """
        Summary: The kiosk settings carry the hosts and the notice only when the kiosk
                 takes visitors; visitors need at least one host
        """
        config = self.url_open(f"/kiosk/{self.kiosk.access_token}/config.json").json()
        self.assertEqual(
            config["visitors"]["hosts"], [{"id": self.host.id, "name": "Hannah Host"}]
        )
        self.kiosk.visitor_enabled = False
        self.assertIsNone(
            self.url_open(f"/kiosk/{self.kiosk.access_token}/config.json").json()[
                "visitors"
            ]
        )
        with self.assertRaises(ValidationError):
            self.kiosk_yard.write({"visitor_enabled": True})

    def test_unknown_visitor_badges_count_towards_lock(self):
        """
        Summary: Unknown codes passed as visitor badges count towards the badge lock
        """
        for number in range(10):
            self.post("/visitor/sign_out", {"badge": "GUESS%02d" % number})
        self.assertEqual(
            self.post("/visitor/sign_out", {"badge": "VIS0001"}).status_code, 429
        )

    def test_visit_exit_by_back_end(self):
        """
        Summary: Record Exit closes the visit now
        """
        self.post("/visitor/sign_in", self.visitor())
        visit = self.env["attendance.kiosk.visit"].search([])
        visit.action_check_out()
        self.assertFalse(visit.on_site)
        self.assertLessEqual(visit.check_out - visit.check_in, timedelta(minutes=1))

    def test_visitor_can_leave_after_visitors_off_or_badge_archived(self):
        """
        Summary: A visitor inside can leave when visitors are turned off or their badge
                 is archived during the visit; nobody can enter then
        """
        self.post("/visitor/sign_in", self.visitor())
        self.badge1.active = False
        self.kiosk.visitor_enabled = False
        self.assertEqual(
            self.post("/identify", {"method": "badge", "badge": "VIS0001"}).json(),
            {"status": "visitor_badge"},
        )
        self.assertEqual(
            self.post("/visitor/sign_out", {"badge": "VIS0001"}).json()["status"],
            "visitor_out",
        )
        self.assertEqual(
            self.post("/visitor/sign_in", self.visitor(badge="VIS0002")).status_code,
            403,
        )

    def test_employee_badge_not_a_visitor_badge(self):
        """
        Summary: An employee badge cannot take the code of a visitor badge
        """
        with self.assertRaises(ValidationError):
            self.bob.barcode = "VIS0002"

    def test_host_message_in_host_language(self):
        """
        Summary: The host reads the arrival message in their own language
        """
        self.env["res.lang"]._activate_lang("it_IT")
        self.env["ir.module.module"]._load_module_terms(
            ["attendance_kiosks"], ["it_IT"], overwrite=True
        )
        self.host_user.lang = "it_IT"
        self.post("/visitor/sign_in", self.visitor())
        self.assertTrue(
            any(
                "ti aspetta al chiosco Front Door" in body
                for body in self.host_messages()
            )
        )

    def test_registrations_per_hour(self):
        """
        Summary: A kiosk takes at most twelve registrations an hour, also with one badge
                 used again and again
        """
        for number in range(12):
            self.assertEqual(
                self.post(
                    "/visitor/sign_in", self.visitor(visitor_name="V%d" % number)
                ).status_code,
                200,
            )
            self.post("/visitor/sign_out", {"badge": "VIS0001"})
        self.assertEqual(self.post("/visitor/sign_in", self.visitor()).status_code, 429)
        self.assertEqual(self.env["attendance.kiosk.visit"].search_count([]), 12)

    def test_request_body_limit(self):
        """
        Summary: A request body over two megabytes is refused without being read
        """
        response = self.post(
            "/visitor/sign_in", self.visitor(visitor_name="x" * (3 * 1024 * 1024))
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.env["attendance.kiosk.visit"].search_count([]))

    def test_badge_codes_only_for_administrators(self):
        """
        Summary: Officers see the visitor badges but not their codes, and cannot print
                 them
        """
        officer = new_test_user(
            self.env,
            "badge.officer",
            groups="hr_attendance.group_hr_attendance_officer",
        )
        admin = new_test_user(
            self.env, "badge.admin", groups="hr_attendance.group_hr_attendance_manager"
        )
        self.assertEqual(self.badge1.with_user(officer).name, "Visitor 1")
        with self.assertRaises(AccessError):
            self.badge1.with_user(officer).read(["code"])
        with self.assertRaises(AccessError):
            self.kiosk.with_user(officer).action_print_visitor_badges()

        # Printed from the Print menu, QWeb wraps the refusal in a QWebException
        with self.assertRaises(QWebException) as refused:
            self.env["ir.actions.report"].with_user(officer)._render_qweb_html(
                "attendance_kiosks.report_visitor_badges", self.badge1.ids
            )
        self.assertIsInstance(refused.exception.__cause__, AccessError)
        self.assertEqual(self.badge1.with_user(admin).code, "VIS0001")
        self.assertEqual(
            self.kiosk.with_user(admin).action_print_visitor_badges()["type"],
            "ir.actions.report",
        )

    def test_officers_read_visits_and_record_exits(self):
        """
        Summary: The officers of the kiosk cannot edit visits but can record the exit;
                 other officers cannot record it
        """
        officer = new_test_user(
            self.env, "visit.reader", groups="hr_attendance.group_hr_attendance_officer"
        )
        other = new_test_user(
            self.env, "visit.other", groups="hr_attendance.group_hr_attendance_officer"
        )
        self.kiosk.manager_ids = officer
        self.post("/visitor/sign_in", self.visitor())
        visit = self.env["attendance.kiosk.visit"].search([])
        with self.assertRaises(AccessError):
            visit.with_user(officer).write({"visitor_name": "Changed"})
        with self.assertRaises(AccessError):
            visit.with_user(other).action_check_out()
        visit.with_user(officer).action_check_out()
        self.assertFalse(visit.on_site)

    def test_views_open_for_officers(self):
        """
        Summary: The kiosk form, with its visitor badges, and the visit views open for
                 an officer without the badge codes, and for an administrator with them
        """
        officer = new_test_user(
            self.env, "view.officer", groups="hr_attendance.group_hr_attendance_officer"
        )
        admin = new_test_user(
            self.env, "view.admin", groups="hr_attendance.group_hr_attendance_manager"
        )
        for user, sees_code in ((officer, False), (admin, True)):
            with self.subTest(user=user.login):
                kiosk_views = (
                    self.env["attendance.kiosk"]
                    .with_user(user)
                    .get_views([(False, "form")])
                )
                badge_fields = kiosk_views["models"]["attendance.kiosk.visitor.badge"][
                    "fields"
                ]
                self.assertEqual("code" in badge_fields, sees_code)
                self.env["attendance.kiosk.visit"].with_user(user).get_views(
                    [(False, "list"), (False, "form"), (False, "search")]
                )
