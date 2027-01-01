import hashlib
from datetime import timedelta
from types import SimpleNamespace

from odoo import fields
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged


class _FakeSession(dict):
    def __init__(self, uid, sid):
        """
        Summary: HTTP session stand-in: a dict with uid and sid
        Parameters: uid - id of the logged-in user, or None
                    sid - session id
        """
        super().__init__()
        self.uid = uid
        self.sid = sid


class TestSessionGuardModel(TransactionCase):
    @classmethod
    def setUpClass(cls):
        """
        Summary: Shared data: a test user and the settings the tests rely on (2 sessions
                 per IP, 15 minutes, 60 minutes on the terminal pages under /magazzino)
        """
        super().setUpClass()
        cls.Session = cls.env["auth.session.guard.session"]
        cls.user = new_test_user(cls.env, login="asg_user", groups="base.group_user")
        cls.ICP = cls.env["ir.config_parameter"].sudo()
        cls.ICP.set_param("auth_session_guard.max_per_ip", 2)
        cls.ICP.set_param("auth_session_guard.timeout", 15)
        cls.ICP.set_param("auth_session_guard.terminal_timeout", 60)
        cls.ICP.set_param("auth_session_guard.terminal_paths", "/magazzino")

    def _open(self, token, ip="10.0.0.1", **kw):
        """
        Summary: Register a session of the test user
        Parameters: token - session token
                    ip    - address of the request
                    kw    - other arguments of _guard_open (terminal)
        Return: The auth.session.guard.session
        """
        return self.Session._guard_open(self.user, token, ip, "test", **kw)

    def test_limit_per_ip(self):
        """
        Summary: Beyond 2 sessions per IP the least recently used one of that IP is
                 revoked; other IPs have their own count
        """
        s1 = self._open("t1")
        s2 = self._open("t2")
        s3 = self._open("t3")
        self.assertEqual(s1.state, "revoked")
        self.assertEqual((s2 | s3).mapped("state"), ["active", "active"])
        # Another IP: 2 more sessions, those of the first IP remain.
        s4 = self._open("t4", ip="10.0.0.2")
        s5 = self._open("t5", ip="10.0.0.2")
        self.assertEqual((s2 | s3 | s4 | s5).mapped("state"), ["active"] * 4)
        # The least recently used one is closed, not the oldest login.
        s2.last_activity = fields.Datetime.now() + timedelta(minutes=1)
        self._open("t6")
        self.assertEqual(s3.state, "revoked")
        self.assertEqual(s2.state, "active")

    def test_limit_disabled_and_exempt(self):
        """
        Summary: No sessions are revoked with the limit at 0 or for an exempt user
        """
        self.ICP.set_param("auth_session_guard.max_per_ip", 0)
        sessions = [self._open(f"d{i}") for i in range(4)]
        self.assertTrue(all(s.state == "active" for s in sessions))
        self.ICP.set_param("auth_session_guard.max_per_ip", 1)
        self.user.company_id.session_guard_no_limit_user_ids = [(4, self.user.id)]
        self._open("d9")
        self.assertTrue(all(s.state == "active" for s in sessions))

    def test_evaluate_timeout(self):
        """
        Summary: Activity, ignored automatic requests, expiry with GRACE and the
                 terminal timeout
        """
        cfg = self.Session._guard_config()
        rec = self._open("e1")
        now = fields.Datetime.now()
        valid, vals = self.Session._guard_evaluate(
            rec, "/odoo", cfg, now + timedelta(minutes=10)
        )
        self.assertTrue(valid)
        self.assertEqual(vals, {"last_activity": now + timedelta(minutes=10)})
        valid, vals = self.Session._guard_evaluate(
            rec, "/websocket", cfg, now + timedelta(minutes=10)
        )
        self.assertTrue(valid)
        self.assertIsNone(vals, "Automatic requests are not activity")
        valid, vals = self.Session._guard_evaluate(
            rec, "/odoo", cfg, now + timedelta(minutes=18)
        )
        self.assertFalse(valid)
        self.assertEqual(vals["state"], "expired")
        # Terminal: its own timeout
        term = self._open("e2", terminal=True)
        valid, _vals = self.Session._guard_evaluate(
            term, "/magazzino", cfg, now + timedelta(minutes=30)
        )
        self.assertTrue(valid)
        # Exempt from the timeout
        self.user.company_id.session_guard_no_timeout_user_ids = [(4, self.user.id)]
        valid, _vals = self.Session._guard_evaluate(
            rec, "/odoo", cfg, now + timedelta(days=3)
        )
        self.assertTrue(valid)

    def test_client_config(self):
        """
        Summary: Parameters of the browser timer, none for exempt users
        """
        cfg = self.Session._guard_client_config(self.user)
        self.assertEqual(cfg["timeout"], 15 * 60)
        self.assertEqual(cfg["warning"], 60)
        self.assertEqual(cfg["texts"]["continue"], "Continue")
        self.assertIn("%s", cfg["texts"]["warning"])
        self.assertEqual(
            self.Session._guard_client_config(self.user, terminal=True)["timeout"], 3600
        )
        self.ICP.set_param("auth_session_guard.timeout", 0)
        self.assertEqual(self.Session._guard_client_config(self.user), {})
        self.assertFalse(
            self.Session._guard_is_terminal("/magazzinox", self.Session._guard_config())
        )
        self.assertTrue(
            self.Session._guard_is_terminal(
                "/magazzino/doc/3", self.Session._guard_config()
            )
        )

    def _fake_request(self, path="/web/login", uid=None, token=None):
        """
        Summary: Request stand-in with session and HTTP data
        Parameters: path  - path of the request
                    uid   - logged-in user id, or None
                    token - token already stored in the session, or None
        Return: SimpleNamespace with session and httprequest
        """
        session = _FakeSession(uid=uid, sid="sid-test")
        if token:
            session["auth_session_guard_token"] = token
        httpreq = SimpleNamespace(
            remote_addr="10.0.0.7",
            path=path,
            user_agent=SimpleNamespace(string="Browser/1.0"),
        )
        return SimpleNamespace(session=session, httprequest=httpreq)

    def test_login_opens_session(self):
        """
        Summary: A login registers a session with a random token, IP, browser and the
                 terminal flag for the terminal pages
        """
        request = self._fake_request()
        self.Session._guard_login(self.user, request)
        token = request.session["auth_session_guard_token"]
        rec = self.Session.sudo().search([("token", "=", token)])
        self.assertEqual(len(rec), 1)
        self.assertEqual(
            (rec.state, rec.ip, rec.user_agent, rec.terminal),
            ("active", "10.0.0.7", "Browser/1.0", False),
        )
        self.assertNotEqual(
            token,
            hashlib.sha256(b"asg:sid-test").hexdigest(),
            "The login uses a random token",
        )
        # login from the terminal pages
        term_request = self._fake_request(path="/magazzino/login")
        self.Session._guard_login(self.user, term_request)
        term = self.Session.sudo().search(
            [("token", "=", term_request.session["auth_session_guard_token"])]
        )
        self.assertTrue(term.terminal)

    def test_check_request_other_user(self):
        """
        Summary: A token of another user's session is not valid
        """
        self._open("u1")
        other = new_test_user(self.env, login="asg_other", groups="base.group_user")
        request = self._fake_request(path="/odoo", uid=other.id, token="u1")
        self.assertFalse(self.Session._guard_check_request(request))

    def test_deleted_session_closed(self):
        """
        Summary: A login session whose record was deleted is closed
        """
        request = self._fake_request(uid=self.user.id)
        self.Session._guard_login(self.user, request)
        token = request.session["auth_session_guard_token"]
        self.Session.sudo().search([("token", "=", token)]).unlink()
        request.httprequest.path = "/odoo"
        self.assertFalse(
            self.Session._guard_check_request(request),
            "A login session whose record was deleted is closed",
        )

    def test_deleted_derived_session_closed(self):
        """
        Summary: A registered session with a derived token whose record was deleted is
                 closed
        """
        request = self._fake_request(path="/odoo", uid=self.user.id)
        token = hashlib.sha256(b"asg:sid-test").hexdigest()
        self.Session._guard_open(self.user, token, "10.0.0.7")
        request.session["auth_session_guard_token"] = token
        self.assertTrue(self.Session._guard_check_request(request))
        self.Session.sudo().search([("token", "=", token)]).unlink()
        self.assertFalse(
            self.Session._guard_check_request(request),
            "A registered session whose record was deleted is closed",
        )

    def test_mfa_pending_not_registered(self):
        """
        Summary: The password step of a two-factor login registers no session; the
                 complete login does
        """
        from unittest.mock import patch

        from odoo.addons.base.models.res_users import Users

        request = self._fake_request()
        request.session.can_save = True
        guard = "odoo.addons.auth_session_guard.models.res_users.request"
        with (
            patch(guard, request),
            patch.object(Users, "_mfa_url", lambda self: "/web/login/totp"),
        ):
            self.user._update_last_login()
        self.assertNotIn(
            "auth_session_guard_token",
            request.session,
            "The password step of a two-factor login opens no session",
        )
        with patch(guard, request):
            self.user._update_last_login()
        self.assertIn("auth_session_guard_token", request.session)

    def test_terminal_reached_after_login(self):
        """
        Summary: A session that reaches the terminal pages is flagged as terminal
        """
        rec = self._open("tm1")
        cfg = self.Session._guard_config()
        valid, vals = self.Session._guard_evaluate(rec, "/magazzino/inventario", cfg)
        self.assertTrue(valid)
        self.assertTrue(vals["terminal"])

    def test_exempt_in_another_company(self):
        """
        Summary: The exemption set in another company of the user applies
        """
        other = self.env["res.company"].create({"name": "ASG Other Company"})
        self.user.company_ids |= other
        other.session_guard_no_timeout_user_ids = self.user
        self.assertTrue(self.Session._guard_exempt(self.user, "timeout"))
        self.assertFalse(self.Session._guard_exempt(self.user, "limit"))

    def test_cron_and_revoke(self):
        """
        Summary: The job expires idle sessions and the Close button revokes the active
                 ones
        """
        rec = self._open("c1")
        old = self._open("c2", ip="10.0.0.9")
        old.last_activity = fields.Datetime.now() - timedelta(hours=2)
        self.Session._guard_cron_cleanup()
        self.assertEqual(old.state, "expired")
        self.assertEqual(rec.state, "active")
        rec.action_revoke()
        self.assertEqual(rec.state, "revoked")


@tagged("post_install", "-at_install")
class TestSessionGuardHttp(HttpCase):
    def setUp(self):
        """
        Summary: A user with a password and the settings for the HTTP flow
        """
        super().setUp()
        self.user = new_test_user(
            self.env, login="asg_web", password="asg_web_pwd", groups="base.group_user"
        )
        ICP = self.env["ir.config_parameter"].sudo()
        ICP.set_param("auth_session_guard.max_per_ip", 2)
        ICP.set_param("auth_session_guard.timeout", 15)
        self.Session = self.env["auth.session.guard.session"].sudo()

    def _get(self, sid, url="/odoo"):
        """
        Summary: GET with only the given session cookie, without following redirects
        Parameters: sid - session id
                    url - page to open
        Return: The HTTP response
        """
        self.opener.cookies.clear()
        self.opener.cookies.set("session_id", sid)
        return self.url_open(url, allow_redirects=False)

    def _new_session(self):
        """
        Summary: Log in again keeping the previous session and open the backend
        Return: The new session id
        """
        self.session = None  # do not delete the previous session
        self.authenticate("asg_web", "asg_web_pwd")
        sid = self.session.sid
        res = self._get(sid)
        self.assertEqual(res.status_code, 200)
        return sid

    def test_flow(self):
        """
        Summary: Real HTTP flow: sessions over the limit and closed ones are logged out,
                 the others keep working
        """
        sid1 = self._new_session()
        sid2 = self._new_session()
        self.assertEqual(self.Session.search_count([("user_id", "=", self.user.id)]), 2)
        self.assertEqual(self._get(sid1).status_code, 200)
        sid3 = self._new_session()
        recs = self.Session.search([("user_id", "=", self.user.id)], order="id")
        self.assertEqual(recs.mapped("state"), ["revoked", "active", "active"])
        # session without a login token: stable token derived from the sid
        self.assertEqual(
            recs[0].token, hashlib.sha256(("asg:" + sid1).encode()).hexdigest()
        )
        res = self._get(sid1)
        self.assertEqual(res.status_code, 303)
        self.assertIn("/web/login", res.headers["Location"])
        # Idle timeout
        recs[1].last_activity = fields.Datetime.now() - timedelta(minutes=20)
        self.env.flush_all()
        res = self._get(sid2)
        self.assertIn("/web/login", res.headers.get("Location", ""))
        self.assertEqual(recs[1].state, "expired")
        # Browser configuration and ping
        info = self._get(sid3, "/auth_session_guard/ping")
        self.assertEqual(info.json(), {"ok": True})
        # Logout: the session is closed
        self._get(sid3, "/web/session/logout")
        self.assertEqual(recs[2].state, "closed")

    def test_web_client_loads_the_idle_timer(self):
        """
        Summary: The web client loads the idle timer (idle_guard.js) and registers the
                 service that starts it, without errors in the browser console
                 (browser_js fails the test on any console error)
        """
        check = """
            const {registry} = odoo.loader.modules.get("@web/core/registry");
            if (
                window.SessionGuard &&
                registry.category("services").contains("auth_session_guard")
            ) {
                console.log("test successful");
            } else {
                console.error("idle timer or service missing");
            }
        """
        self.browser_js("/odoo", check, ready="odoo.isReady", login="admin")
