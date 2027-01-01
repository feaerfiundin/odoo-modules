import re
from datetime import datetime, timedelta

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools import file_open

from odoo.addons.attendance_kiosks.controllers.kiosk_app import KIOSK_SCRIPTS
from odoo.addons.attendance_kiosks.controllers.kiosk_i18n import KIOSK_TERMS


@tagged("post_install", "-at_install")
class AttendanceKioskCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        """
        Summary: Company with two work locations (Workshop, Yard), employees Alice and
                 Bob with badge and PIN, kiosks Front Door and Yard Gate, the demo
                 questionnaire
        """
        super().setUpClass()
        cls.company = cls.env.company
        cls.address = cls.env["res.partner"].create({"name": "Workshop Address"})
        cls.location = cls.env["hr.work.location"].create(
            {
                "name": "Workshop",
                "address_id": cls.address.id,
                "company_id": cls.company.id,
            }
        )
        cls.yard = cls.env["hr.work.location"].create(
            {
                "name": "Yard",
                "address_id": cls.address.id,
                "company_id": cls.company.id,
            }
        )
        Employee = cls.env["hr.employee"]
        cls.alice = Employee.create(
            {
                "name": "Alice Able",
                "barcode": "ALICE01",
                "pin": "1234",
                "company_id": cls.company.id,
            }
        )
        cls.bob = Employee.create(
            {
                "name": "Bob Brown",
                "barcode": "BOB01",
                "pin": "5678",
                "company_id": cls.company.id,
            }
        )
        cls.kiosk = cls.env["attendance.kiosk"].create(
            {
                "name": "Front Door",
                "company_id": cls.company.id,
                "work_location_id": cls.location.id,
                "tz": "UTC",
            }
        )
        cls.kiosk_yard = cls.env["attendance.kiosk"].create(
            {
                "name": "Yard Gate",
                "company_id": cls.company.id,
                "work_location_id": cls.yard.id,
                "tz": "UTC",
            }
        )
        cls.fit = cls.env.ref("attendance_kiosks.questionnaire_fit_for_work")

    def evaluate(self, employee, kiosk=None):
        """
        Summary: Eligibility of one employee
        Parameters: employee - hr.employee
                    kiosk    - attendance.kiosk, Front Door by default
        Return: Dictionary of _kiosk_evaluate for the employee
        """
        return (kiosk or self.kiosk)._kiosk_evaluate(employee)[employee.id]

    def answers(self, questionnaire, value):
        """
        Summary: The same answer to every question of a questionnaire, as the kiosk
                 posts it
        Parameters: questionnaire - attendance.kiosk.questionnaire
                    value         - answer, e.g. 'yes'
        Return: List for the answers argument of _kiosk_sign_in
        """
        return [
            {
                "questionnaire_id": questionnaire.id,
                "answers": {
                    str(q.id): {"value": value} for q in questionnaire.question_ids
                },
            }
        ]

    def safe_answers(self):
        """
        Summary: Answers to the demo questionnaire that let the worker sign in
        Return: List for the answers argument of _kiosk_sign_in
        """
        # "No" to unwell / impaired, "Yes" to having PPE.
        unwell, impaired, ppe = self.fit.question_ids.sorted("sequence")
        return [
            {
                "questionnaire_id": self.fit.id,
                "answers": {
                    str(unwell.id): {"value": "no"},
                    str(impaired.id): {"value": "no"},
                    str(ppe.id): {"value": "yes"},
                },
            }
        ]


class TestEligibility(AttendanceKioskCase):
    def test_everyone_in_company_by_default(self):
        """
        Summary: The company's employees may sign in; other companies' only when the
                 kiosk is not restricted
        """
        self.assertTrue(self.evaluate(self.alice)["ok"])
        other = self.env["res.company"].create({"name": "Other Co"})
        outsider = self.env["hr.employee"].create(
            {"name": "Out Sider", "company_id": other.id}
        )
        result = self.evaluate(outsider)
        self.assertFalse(result["ok"])
        self.kiosk.restrict_to_company = False
        self.assertTrue(self.evaluate(outsider)["ok"])

    def test_employee_filter(self):
        """
        Summary: The "Who Can Sign In" filter limits the eligible employees
        """
        self.kiosk.employee_domain = "[('name', 'ilike', 'alice')]"
        self.assertTrue(self.evaluate(self.alice)["ok"])
        self.assertFalse(self.evaluate(self.bob)["ok"])
        self.assertEqual(self.kiosk._kiosk_eligible_employees(), self.alice)

    def test_requirement_domain_and_message(self):
        """
        Summary: A "require" rule refuses who does not meet it, with the rule's message
        """
        self.env["attendance.kiosk.rule"].create(
            {
                "kiosk_id": self.kiosk.id,
                "name": "Needs a badge",
                "requirement_domain": "[('barcode', '!=', False)]",
                "message": "You need a badge.",
            }
        )
        nobadge = self.env["hr.employee"].create(
            {"name": "No Badge", "company_id": self.company.id}
        )
        self.assertTrue(self.evaluate(self.alice)["ok"])
        self.assertEqual(self.evaluate(nobadge)["reasons"], ["You need a badge."])

    def test_deny_rule(self):
        """
        Summary: A "deny" rule refuses the employees it applies to
        """
        self.env["attendance.kiosk.rule"].create(
            {
                "kiosk_id": self.kiosk.id,
                "name": "Not Bob",
                "rule_type": "deny",
                "applies_domain": "[('id', '=', %d)]" % self.bob.id,
            }
        )
        self.assertTrue(self.evaluate(self.alice)["ok"])
        self.assertFalse(self.evaluate(self.bob)["ok"])


class TestSignInOut(AttendanceKioskCase):
    def test_sign_in_and_out(self):
        """
        Summary: Sign in and out record the kiosk and its work location on the
                 attendance
        """
        now = fields.Datetime.now()
        result = self.kiosk._kiosk_sign_in(self.alice, now, [])
        self.assertEqual(result["status"], "signed_in")
        attendance = self.env["hr.attendance"].search(
            [("employee_id", "=", self.alice.id)]
        )
        self.assertEqual(attendance.in_kiosk_id, self.kiosk)
        self.assertEqual(attendance.kiosk_work_location_id, self.location)
        self.assertEqual(attendance.in_mode, "kiosk")
        result = self.kiosk._kiosk_sign_out(self.alice, now + timedelta(hours=1))
        self.assertEqual(result["status"], "signed_out")
        self.assertEqual(attendance.out_kiosk_id, self.kiosk)

    def test_refused_when_not_eligible(self):
        """
        Summary: An employee outside the filter is refused and no attendance is created
        """
        self.kiosk.employee_domain = "[('id', '=', %d)]" % self.bob.id
        result = self.kiosk._kiosk_sign_in(self.alice, fields.Datetime.now(), [])
        self.assertEqual(result["status"], "refused")
        self.assertFalse(
            self.env["hr.attendance"].search_count(
                [("employee_id", "=", self.alice.id)]
            )
        )

    def test_sign_in_elsewhere_signs_out_here(self):
        """
        Summary: Signing in at another kiosk closes the attendance open here
        """
        now = fields.Datetime.now()
        self.kiosk._kiosk_sign_in(self.alice, now - timedelta(hours=2), [])
        result = self.kiosk_yard._kiosk_sign_in(self.alice, now, [])
        self.assertEqual(result["status"], "signed_in")
        self.assertEqual(result["transferred_from"], "Front Door")
        first, second = self.env["hr.attendance"].search(
            [("employee_id", "=", self.alice.id)], order="check_in"
        )
        self.assertEqual(first.check_out, now)
        self.assertTrue(first.kiosk_transferred)
        self.assertEqual(second.in_kiosk_id, self.kiosk_yard)

    def test_sign_in_elsewhere_blocked(self):
        """
        Summary: With "Refuse until they sign out here" the other kiosk refuses the sign
                 in
        """
        self.kiosk.other_sign_in_action = "block"
        now = fields.Datetime.now()
        self.kiosk._kiosk_sign_in(self.alice, now - timedelta(hours=2), [])
        result = self.kiosk_yard._kiosk_sign_in(self.alice, now, [])
        self.assertEqual(result["status"], "error")
        self.assertIn("Front Door", result["message"])

    def test_sign_out_elsewhere(self):
        """
        Summary: The sign out at another kiosk is refused or allowed as the kiosk of the
                 sign in says
        """
        now = fields.Datetime.now()
        self.kiosk._kiosk_sign_in(self.alice, now - timedelta(hours=2), [])
        self.kiosk.other_sign_out_action = "block"
        self.assertEqual(
            self.kiosk_yard._kiosk_sign_out(self.alice, now)["status"], "error"
        )
        self.kiosk.other_sign_out_action = "allow"
        self.assertEqual(
            self.kiosk_yard._kiosk_sign_out(self.alice, now)["status"], "signed_out"
        )

    def test_auto_sign_out_after_hours(self):
        """
        Summary: The cron signs out after the set hours, at check in plus those hours
        """
        self.kiosk.write(
            {
                "auto_sign_out": True,
                "auto_sign_out_type": "duration",
                "auto_sign_out_hours": 8,
            }
        )
        check_in = fields.Datetime.now() - timedelta(hours=9)
        self.kiosk._kiosk_sign_in(self.alice, check_in, [])
        self.env["attendance.kiosk"]._cron_auto_sign_out()
        attendance = self.env["hr.attendance"].search(
            [("employee_id", "=", self.alice.id)]
        )
        self.assertEqual(attendance.check_out, check_in + timedelta(hours=8))
        self.assertEqual(attendance.out_mode, "auto_check_out")

    def test_auto_sign_out_time_of_day(self):
        """
        Summary: Sign out at a time of day: same day, next day after that time, kiosk
                 timezone
        """
        self.kiosk.write(
            {
                "auto_sign_out": True,
                "auto_sign_out_type": "time",
                "auto_sign_out_time": 17.5,
            }
        )
        self.assertEqual(
            self.kiosk._kiosk_auto_sign_out_due(datetime(2026, 1, 5, 8, 0)),
            datetime(2026, 1, 5, 17, 30),
        )
        # Signed in after the time: signed out at that time the next day.
        self.assertEqual(
            self.kiosk._kiosk_auto_sign_out_due(datetime(2026, 1, 5, 19, 0)),
            datetime(2026, 1, 6, 17, 30),
        )
        self.kiosk.tz = "Australia/Sydney"  # UTC+11 in January
        self.assertEqual(
            self.kiosk._kiosk_auto_sign_out_due(datetime(2026, 1, 5, 0, 0)),
            datetime(2026, 1, 5, 6, 30),
        )

    def test_overdue_auto_sign_out_applied_on_next_sign_in(self):
        """
        Summary: An overdue automatic sign out is applied on the next sign in, without
                 waiting for the cron
        """
        self.kiosk.write(
            {
                "auto_sign_out": True,
                "auto_sign_out_type": "duration",
                "auto_sign_out_hours": 4,
            }
        )
        now = fields.Datetime.now()
        self.kiosk._kiosk_sign_in(self.alice, now - timedelta(hours=10), [])
        result = self.kiosk_yard._kiosk_sign_in(self.alice, now, [])
        self.assertEqual(result["status"], "signed_in")
        self.assertFalse(result["transferred_from"])
        first = self.env["hr.attendance"].search(
            [("employee_id", "=", self.alice.id)], order="check_in", limit=1
        )
        self.assertEqual(first.out_mode, "auto_check_out")


class TestQuestionnaires(AttendanceKioskCase):
    def add_line(self, trigger, kiosk=None, **vals):
        """
        Summary: Ask the demo questionnaire at a kiosk
        Parameters: trigger - value of the line's trigger
                    kiosk   - attendance.kiosk, Front Door by default
                    vals    - more values for the line
        Return: attendance.kiosk.questionnaire.line
        """
        return self.env["attendance.kiosk.questionnaire.line"].create(
            {
                "kiosk_id": (kiosk or self.kiosk).id,
                "questionnaire_id": self.fit.id,
                "trigger": trigger,
                **vals,
            }
        )

    def test_every_sign_in(self):
        """
        Summary: Without answers the sign in asks for the questionnaire; with them it
                 records the response
        """
        self.add_line("always")
        now = fields.Datetime.now()
        result = self.kiosk._kiosk_sign_in(self.alice, now, [])
        self.assertEqual(result["status"], "questionnaire_required")
        result = self.kiosk._kiosk_sign_in(self.alice, now, self.safe_answers())
        self.assertEqual(result["status"], "signed_in")
        response = self.env["attendance.kiosk.response"].search(
            [("employee_id", "=", self.alice.id)]
        )
        self.assertEqual(len(response.line_ids), 3)
        self.assertTrue(response.attendance_id)
        self.kiosk._kiosk_sign_out(self.alice, now)
        self.assertEqual(
            self.kiosk._kiosk_questionnaires_due(self.alice, now), self.fit
        )

    def test_blocking_answer(self):
        """
        Summary: A blocking answer refuses the sign in and the response is kept as
                 refused
        """
        self.add_line("always")
        result = self.kiosk._kiosk_sign_in(
            self.alice, fields.Datetime.now(), self.answers(self.fit, "yes")
        )
        self.assertEqual(result["status"], "blocked")
        self.assertFalse(
            self.env["hr.attendance"].search_count(
                [("employee_id", "=", self.alice.id)]
            )
        )
        response = self.env["attendance.kiosk.response"].search(
            [("employee_id", "=", self.alice.id)]
        )
        self.assertTrue(response.blocked)

    def test_first_of_day(self):
        """
        Summary: "First sign in of the day" counts sign ins at any kiosk
        """
        self.add_line("first_of_day")
        now = fields.Datetime.now()
        self.assertEqual(
            self.kiosk._kiosk_questionnaires_due(self.alice, now), self.fit
        )
        # Signed in at another kiosk earlier today: not the first sign in of the day.
        self.kiosk_yard._kiosk_sign_in(self.alice, now - timedelta(minutes=30), [])
        self.assertFalse(self.kiosk._kiosk_questionnaires_due(self.alice, now))

    def test_first_of_day_at_location(self):
        """
        Summary: "First sign in of the day at this location" counts only sign ins at the
                 location
        """
        self.add_line("first_of_day_location")
        now = fields.Datetime.now()
        self.kiosk_yard._kiosk_sign_in(self.alice, now - timedelta(minutes=30), [])
        self.assertEqual(
            self.kiosk._kiosk_questionnaires_due(self.alice, now), self.fit
        )
        self.kiosk._kiosk_sign_in(
            self.alice, now - timedelta(minutes=10), self.safe_answers()
        )
        self.assertFalse(self.kiosk._kiosk_questionnaires_due(self.alice, now))

    def test_first_at_location(self):
        """
        Summary: "First ever sign in at this location" is not asked after an earlier
                 sign in there
        """
        self.add_line("first_at_location")
        now = fields.Datetime.now()
        self.env["hr.attendance"].create(
            {
                "employee_id": self.alice.id,
                "check_in": now - timedelta(days=30),
                "check_out": now - timedelta(days=30) + timedelta(hours=8),
                "in_kiosk_id": self.kiosk.id,
            }
        )
        self.assertFalse(self.kiosk._kiosk_questionnaires_due(self.alice, now))
        self.assertEqual(self.kiosk._kiosk_questionnaires_due(self.bob, now), self.fit)

    def test_line_filter(self):
        """
        Summary: The "Ask" filter of the line limits who answers
        """
        self.add_line("always", employee_domain="[('id', '=', %d)]" % self.bob.id)
        now = fields.Datetime.now()
        self.assertFalse(self.kiosk._kiosk_questionnaires_due(self.alice, now))
        self.assertEqual(self.kiosk._kiosk_questionnaires_due(self.bob, now), self.fit)


class TestOffline(AttendanceKioskCase):
    def test_offline_event_applied_once(self):
        """
        Summary: An offline event synced twice creates one attendance
        """
        when = fields.Datetime.now() - timedelta(hours=1)
        first = self.kiosk._kiosk_sign_in(
            self.alice, when, [], offline=True, event="ev-1"
        )
        again = self.kiosk._kiosk_sign_in(
            self.alice, when, [], offline=True, event="ev-1"
        )
        self.assertEqual(first["status"], "signed_in")
        self.assertTrue(again.get("duplicate"))
        self.assertEqual(
            self.env["hr.attendance"].search_count(
                [("employee_id", "=", self.alice.id)]
            ),
            1,
        )

    def test_offline_sign_out_corrects_auto_sign_out(self):
        """
        Summary: An offline sign out after the automatic one replaces its time
        """
        self.kiosk.write(
            {
                "auto_sign_out": True,
                "auto_sign_out_type": "duration",
                "auto_sign_out_hours": 1,
            }
        )
        check_in = fields.Datetime.now() - timedelta(hours=3)
        self.kiosk._kiosk_sign_in(self.alice, check_in, [])
        self.env["attendance.kiosk"]._cron_auto_sign_out()
        left = check_in + timedelta(hours=2)
        result = self.kiosk._kiosk_sign_out(
            self.alice, left, offline=True, event="ev-2"
        )
        self.assertEqual(result["status"], "signed_out")
        attendance = self.env["hr.attendance"].search(
            [("employee_id", "=", self.alice.id)]
        )
        self.assertEqual(attendance.check_out, left)
        self.assertEqual(attendance.out_mode, "kiosk")
        self.assertTrue(attendance.kiosk_offline_out)

    def test_offline_answers_recorded(self):
        """
        Summary: Offline answers are recorded as offline, a blocking one as refused
        """
        when = fields.Datetime.now() - timedelta(hours=1)
        result = self.kiosk._kiosk_sign_in(
            self.alice, when, self.answers(self.fit, "yes"), offline=True, event="ev-3"
        )
        self.assertEqual(result["status"], "blocked")
        response = self.env["attendance.kiosk.response"].search(
            [("employee_id", "=", self.alice.id)]
        )
        self.assertTrue(response.blocked)
        self.assertTrue(response.offline)

    def test_roster_payload(self):
        """
        Summary: With offline use the roster carries the hashes, and the open attendance
                 names its kiosk
        """
        self.kiosk.offline_enabled = True
        payload = {
            p["id"]: p
            for p in self.kiosk._kiosk_employee_payloads(self.alice | self.bob)
        }
        self.assertEqual(
            payload[self.alice.id]["badge"], self.kiosk._kiosk_hash("ALICE01")
        )
        self.assertEqual(payload[self.alice.id]["pin"], self.kiosk._kiosk_hash("1234"))
        self.assertIsNone(payload[self.alice.id]["open"])
        self.kiosk._kiosk_sign_in(self.alice, fields.Datetime.now(), [])
        payload = self.kiosk_yard._kiosk_employee_payloads(self.alice)[0]
        self.assertEqual(payload["open"]["kiosk_name"], "Front Door")


@tagged("post_install", "-at_install")
class TestKioskScript(TransactionCase):
    def test_kiosk_i18n_terms(self):
        """
        Summary: Every T('...') text of the kiosk script is declared for translation,
                 and no more
        """
        used = set()
        for path in KIOSK_SCRIPTS:
            with file_open(f"attendance_kiosks{path}") as script:
                # Either quote style, and the text may start on the next line:
                # the formatter picks the quotes that avoid escapes and wraps long calls
                pattern = r"""\bT\(\s*(["'])(.*?)(?<!\\)\1"""
                used |= {text for _quote, text in re.findall(pattern, script.read())}
        declared = {term._source for term in KIOSK_TERMS}
        self.assertEqual(used, declared)


@tagged("post_install", "-at_install")
class TestKioskAccess(AttendanceKioskCase):
    @classmethod
    def setUpClass(cls):
        """
        Summary: An attendance officer and an attendance administrator, and a
                 questionnaire response at each test kiosk
        """
        super().setUpClass()
        cls.officer = new_test_user(
            cls.env, "kiosk.officer", groups="hr_attendance.group_hr_attendance_officer"
        )
        cls.admin = new_test_user(
            cls.env, "kiosk.admin", groups="hr_attendance.group_hr_attendance_manager"
        )
        line = {
            "kiosk_id": cls.kiosk.id,
            "questionnaire_id": cls.fit.id,
            "trigger": "always",
        }
        cls.env["attendance.kiosk.questionnaire.line"].create(
            [line, dict(line, kiosk_id=cls.kiosk_yard.id)]
        )
        now = fields.Datetime.now()
        cls.kiosk._kiosk_sign_in(
            cls.alice, now - timedelta(hours=1), cls.safe_answers(cls)
        )
        cls.kiosk_yard._kiosk_sign_in(
            cls.bob, now - timedelta(hours=1), cls.safe_answers(cls)
        )

    def test_regenerate_url_only_administrators(self):
        """
        Summary: Officers cannot regenerate the URL by RPC, administrators can
        """
        token = self.kiosk.access_token
        with self.assertRaises(AccessError):
            self.kiosk.with_user(self.officer).action_regenerate_url()
        self.assertEqual(self.kiosk.access_token, token)
        self.kiosk.with_user(self.admin).action_regenerate_url()
        self.assertNotEqual(self.kiosk.access_token, token)

    def test_answers_only_for_kiosk_managers(self):
        """
        Summary: Questionnaire answers are visible to administrators and to the officers
                 responsible for the kiosk where they were given
        """
        Response = self.env["attendance.kiosk.response"]
        Line = self.env["attendance.kiosk.response.line"]
        self.assertFalse(Response.with_user(self.officer).search([]))
        self.assertFalse(Line.with_user(self.officer).search([]))
        self.kiosk.manager_ids = self.officer
        mine = Response.with_user(self.officer).search([])
        self.assertEqual(mine.kiosk_id, self.kiosk)
        self.assertEqual(Line.with_user(self.officer).search([]).response_id, mine)
        self.assertEqual(len(Response.with_user(self.admin).search([])), 2)
