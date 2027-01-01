import json
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, tagged

from odoo.addons.attendance_kiosks.controllers.kiosk_app import KIOSK_SCRIPTS

from .test_attendance_kiosk import AttendanceKioskCase


@tagged("post_install", "-at_install")
class TestKioskRoutes(AttendanceKioskCase, HttpCase):
    def post(self, path, data, kiosk=None):
        """
        Summary: POST JSON to a route of a kiosk
        Parameters: path  - route after /kiosk/<token>
                    data  - value to send as JSON
                    kiosk - attendance.kiosk, the test kiosk Front Door by default
        Return: HTTP response
        """
        return self.url_open(
            f"/kiosk/{(kiosk or self.kiosk).access_token}{path}",
            data=json.dumps(data),
            headers={"Content-Type": "application/json"},
        )

    def get(self, path=""):
        """
        Summary: GET a route of the test kiosk
        Parameters: path - route after /kiosk/<token>, empty for the page
        Return: HTTP response
        """
        return self.url_open(f"/kiosk/{self.kiosk.access_token}{path}")

    def test_kiosk_page_runs_in_browser(self):
        """
        Summary: The kiosk scripts start in a real browser: the name grid lists the
                 workers of the kiosk and the console shows no error (browser_js fails
                 the test on any console error)
        """
        check = """
            const names = [...document.querySelectorAll("#k-grid > *")]
                .map((tile) => tile.textContent)
                .join(" | ");
            if (names.includes("Alice Able")) {
                console.log("test successful");
            } else {
                console.error("Alice Able is not in the name grid: " + names);
            }
        """
        self.browser_js(
            f"/kiosk/{self.kiosk.access_token}",
            check,
            ready="document.querySelectorAll('#k-grid > *').length > 0",
        )

    def test_app_manifest_and_service_worker(self):
        """
        Summary: Page, manifest and service worker answer for the token, 404 for an
                 unknown one
        """
        response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertIn("Front Door", response.text)
        positions = [
            response.text.index(f"/attendance_kiosks{path}?v=")
            for path in KIOSK_SCRIPTS
        ]
        self.assertEqual(
            positions, sorted(positions), "The page loads the kiosk scripts in order"
        )
        for path in KIOSK_SCRIPTS:
            self.assertEqual(
                self.url_open(f"/attendance_kiosks{path}").status_code, 200, path
            )
        manifest = self.get("/manifest.webmanifest").json()
        self.assertEqual(manifest["start_url"], f"/kiosk/{self.kiosk.access_token}")
        sw = self.get("/sw.js")
        self.assertEqual(
            sw.headers["Service-Worker-Allowed"], f"/kiosk/{self.kiosk.access_token}"
        )
        self.assertRegex(
            sw.text, rf"""const SCOPE = (["'])/kiosk/{self.kiosk.access_token}\1;"""
        )
        self.assertEqual(
            self.url_open("/kiosk/not-a-real-token-123456").status_code, 404
        )

    def test_config_and_roster(self):
        """
        Summary: config.json and roster.json, and the roster records the last contact
        """
        config = self.get("/config.json").json()
        self.assertEqual(config["location"], "Workshop")
        roster = self.get("/roster.json").json()
        self.assertIn(self.alice.id, [e["id"] for e in roster["employees"]])
        self.assertTrue(self.kiosk.last_contact)

    def test_badge_sign_in_and_out(self):
        """
        Summary: Badge identification and the ticket, then sign in and out; a ticket is
                 used once, so the sign out needs a new identification
        """
        identify = self.post(
            "/identify", {"method": "badge", "badge": "ALICE01"}
        ).json()
        self.assertEqual(identify["status"], "ok")
        self.assertNotIn("pin", identify["employee"])
        result = self.post(
            "/action",
            {
                "ticket": identify["ticket"],
                "employee_id": self.alice.id,
                "action": "sign_in",
                "answers": [],
            },
        ).json()
        self.assertEqual(result["status"], "signed_in")
        again = self.post(
            "/action",
            {
                "ticket": identify["ticket"],
                "employee_id": self.alice.id,
                "action": "sign_out",
            },
        )
        self.assertEqual(again.status_code, 401, "A used ticket is refused")
        identify = self.post(
            "/identify", {"method": "badge", "badge": "ALICE01"}
        ).json()
        result = self.post(
            "/action",
            {
                "ticket": identify["ticket"],
                "employee_id": self.alice.id,
                "action": "sign_out",
            },
        ).json()
        self.assertEqual(result["status"], "signed_out")

    def test_ticket_kept_while_questionnaire_is_answered(self):
        """
        Summary: A ticket stays valid when the server asks for the questionnaire first
        """
        self.env["attendance.kiosk.questionnaire.line"].create(
            {
                "kiosk_id": self.kiosk.id,
                "questionnaire_id": self.fit.id,
                "trigger": "always",
            }
        )
        ticket = self.post("/identify", {"method": "badge", "badge": "ALICE01"}).json()[
            "ticket"
        ]
        first = self.post(
            "/action",
            {"ticket": ticket, "employee_id": self.alice.id, "action": "sign_in"},
        ).json()
        self.assertEqual(first["status"], "questionnaire_required")
        second = self.post(
            "/action",
            {
                "ticket": ticket,
                "employee_id": self.alice.id,
                "action": "sign_in",
                "answers": self.safe_answers(),
            },
        ).json()
        self.assertEqual(second["status"], "signed_in")

    def test_wrong_pins_lock_in_database(self):
        """
        Summary: Five wrong PINs lock the employee at this kiosk, the right PIN
                 included; the count is in the database, shared by every worker process
        """
        for _attempt in range(5):
            self.post(
                "/identify",
                {"method": "name", "employee_id": self.alice.id, "pin": "0000"},
            )
        locked = self.post(
            "/identify", {"method": "name", "employee_id": self.alice.id, "pin": "1234"}
        )
        self.assertEqual(locked.status_code, 429)
        self.assertEqual(
            self.env["attendance.kiosk.attempt"].search_count(
                [
                    ("kiosk_id", "=", self.kiosk.id),
                    ("kind", "=", "pin"),
                    ("employee_id", "=", self.alice.id),
                ]
            ),
            5,
        )
        self.assertEqual(
            self.post(
                "/identify",
                {"method": "name", "employee_id": self.bob.id, "pin": "5678"},
            ).status_code,
            200,
            "Other employees are not locked",
        )

    def test_unknown_badges_lock_badge_reading(self):
        """
        Summary: Ten unknown badges in a few minutes lock badge reading at the kiosk
        """
        for number in range(10):
            self.post("/identify", {"method": "badge", "badge": "GUESS%02d" % number})
        locked = self.post("/identify", {"method": "badge", "badge": "ALICE01"})
        self.assertEqual(locked.status_code, 429)
        self.assertEqual(
            self.post(
                "/identify",
                {"method": "badge", "badge": "ALICE01"},
                kiosk=self.kiosk_yard,
            ).status_code,
            200,
            "Other kiosks are not locked",
        )

    def test_device_keeps_no_photos_without_offline(self):
        """
        Summary: Without offline use the service worker does not cache photos and the
                 photos are not kept in the browser cache
        """
        self.assertRegex(
            self.get("/sw.js").text, r"""const OFFLINE = (["'])false\1 === \1true\1;"""
        )
        photo = self.get("/avatar/%d" % self.alice.id)
        self.assertEqual(photo.headers["Cache-Control"], "no-store")
        self.kiosk.offline_enabled = True
        self.assertRegex(
            self.get("/sw.js").text, r"""const OFFLINE = (["'])true\1 === \1true\1;"""
        )

    def test_pin(self):
        """
        Summary: A wrong PIN is refused with code bad_pin, the right one identifies
        """
        bad = self.post(
            "/identify", {"method": "name", "employee_id": self.alice.id, "pin": "0000"}
        )
        self.assertEqual(bad.status_code, 403)
        self.assertEqual(bad.json()["code"], "bad_pin")
        good = self.post(
            "/identify", {"method": "name", "employee_id": self.alice.id, "pin": "1234"}
        ).json()
        self.assertEqual(good["status"], "ok")

    def test_ticket_required(self):
        """
        Summary: No action without a valid ticket for the same employee
        """
        result = self.post(
            "/action",
            {"ticket": "forged", "employee_id": self.alice.id, "action": "sign_in"},
        )
        self.assertEqual(result.status_code, 401)
        self.assertFalse(
            self.env["hr.attendance"].search_count(
                [("employee_id", "=", self.alice.id)]
            )
        )
        identify = self.post("/identify", {"method": "badge", "badge": "BOB01"}).json()
        result = self.post(
            "/action",
            {
                "ticket": identify["ticket"],
                "employee_id": self.alice.id,
                "action": "sign_in",
            },
        )
        self.assertEqual(result.status_code, 401, "Bob's ticket cannot sign Alice in")

    def test_refused_attendance_is_an_error_not_offline(self):
        """
        Summary: When Odoo refuses the attendance (here an earlier one closed in the
                 future), the kiosk gets an error with the reason, not a server error
                 that the script would take for a lost connection
        """
        now = fields.Datetime.now()
        self.env["hr.attendance"].create(
            {
                "employee_id": self.alice.id,
                "check_in": now - timedelta(hours=1),
                "check_out": now + timedelta(hours=1),
            }
        )
        identify = self.post(
            "/identify", {"method": "badge", "badge": "ALICE01"}
        ).json()
        response = self.post(
            "/action",
            {
                "ticket": identify["ticket"],
                "employee_id": self.alice.id,
                "action": "sign_in",
                "answers": [],
            },
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["status"], "error")
        self.assertTrue(response.json()["message"])

    def test_badge_only_for_kiosk_employees(self):
        """
        Summary: A badge is found only among the employees of the kiosk's company who
                 pass its "Who Can Sign In" filter, even when the kiosk accepts other
                 companies
        """
        other = self.env["res.company"].create({"name": "Other Co"})
        self.env["hr.employee"].create(
            {"name": "Out Sider", "barcode": "OUT01", "company_id": other.id}
        )
        self.kiosk.restrict_to_company = False
        self.assertEqual(
            self.post("/identify", {"method": "badge", "badge": "OUT01"}).status_code,
            404,
        )
        self.kiosk.employee_domain = "[('id', '=', %d)]" % self.alice.id
        self.assertEqual(
            self.post("/identify", {"method": "badge", "badge": "BOB01"}).status_code,
            404,
        )
        self.assertEqual(
            self.post("/identify", {"method": "badge", "badge": "ALICE01"}).status_code,
            200,
        )

    def test_sync_only_kiosk_employees(self):
        """
        Summary: Offline events of employees the kiosk does not list are refused
        """
        self.kiosk.offline_enabled = True
        self.kiosk.employee_domain = "[('id', '=', %d)]" % self.alice.id
        when = (fields.Datetime.now() - timedelta(hours=1)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        events = [
            {
                "id": "x",
                "employee_id": self.bob.id,
                "action": "sign_in",
                "time": when,
                "answers": [],
            }
        ]
        result = self.post("/sync", {"events": events}).json()
        self.assertEqual(result["results"][0]["status"], "error")
        self.assertFalse(
            self.env["hr.attendance"].search_count([("employee_id", "=", self.bob.id)])
        )

    def test_offline_off_by_default(self):
        """
        Summary: Without offline use the roster carries no badge or PIN hashes and sync
                 is refused
        """
        self.assertFalse(self.kiosk.offline_enabled)
        config = self.get("/config.json").json()
        self.assertFalse(config["offline"])
        self.assertIsNone(config["salt"])
        roster = self.get("/roster.json").json()
        alice = next(e for e in roster["employees"] if e["id"] == self.alice.id)
        self.assertIsNone(alice["badge"])
        self.assertIsNone(alice["pin"])
        self.assertEqual(self.post("/sync", {"events": []}).status_code, 403)

    def test_page_in_kiosk_language(self):
        """
        Summary: The page and the texts of its script follow the language of the kiosk
        """
        self.env["res.lang"]._activate_lang("it_IT")
        self.env["ir.module.module"].search(
            [("name", "=", "attendance_kiosks")]
        )._update_translations(["it_IT"])
        self.kiosk.lang = "it_IT"
        page = self.get().text
        self.assertIn('lang="it-IT"', page)
        self.assertIn("Annulla", page)
        self.assertIn("Seleziona il tuo nome", page)

    def test_questionnaire_in_kiosk_language(self):
        """
        Summary: Name, introduction and refusal message of a questionnaire follow the
                 language of the kiosk
        """
        self.env["res.lang"]._activate_lang("it_IT")
        self.env["ir.module.module"].search(
            [("name", "=", "attendance_kiosks")]
        )._update_translations(["it_IT"])
        self.env["attendance.kiosk.questionnaire.line"].create(
            {
                "kiosk_id": self.kiosk.id,
                "questionnaire_id": self.fit.id,
                "trigger": "always",
            }
        )
        self.kiosk.lang = "it_IT"
        questionnaire = self.get("/config.json").json()["questionnaires"][0]
        self.assertEqual(questionnaire["name"], "Dichiarazione di idoneità al lavoro")
        self.assertIn("Rispondi", questionnaire["introduction"])
        self.assertIn("responsabile", questionnaire["blocked_message"])

    def test_sync(self):
        """
        Summary: Offline events are applied with their times, and once only
        """
        self.kiosk.offline_enabled = True
        start = fields.Datetime.now() - timedelta(hours=3)
        events = [
            {
                "id": "a",
                "employee_id": self.alice.id,
                "action": "sign_in",
                "time": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "answers": [],
            },
            {
                "id": "b",
                "employee_id": self.alice.id,
                "action": "sign_out",
                "time": (start + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
        ]
        result = self.post("/sync", {"events": events}).json()
        self.assertEqual(
            [r["status"] for r in result["results"]], ["signed_in", "signed_out"]
        )
        attendance = self.env["hr.attendance"].search(
            [("employee_id", "=", self.alice.id)]
        )
        self.assertEqual(attendance.check_in, start)
        self.assertEqual(attendance.check_out, start + timedelta(hours=2))
        self.assertTrue(attendance.kiosk_offline_in)
        # Re-sending the same events changes nothing.
        self.post("/sync", {"events": events})
        self.assertEqual(
            self.env["hr.attendance"].search_count(
                [("employee_id", "=", self.alice.id)]
            ),
            1,
        )
