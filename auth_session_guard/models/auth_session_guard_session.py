import hashlib
import json
import logging
import secrets
from datetime import timedelta

from odoo import SUPERUSER_ID, _, api, fields, models

_logger = logging.getLogger(__name__)

TOKEN_KEY = "auth_session_guard_token"
# Set in the session once its record has been seen: a derived-token session whose record
# then disappears was deleted by an administrator and must be closed, not registered
# again.
SEEN_KEY = "auth_session_guard_seen"
PARAM = "auth_session_guard."
DEFAULTS = {
    "timeout": 15,  # idle minutes, 0 = no limit
    "warning": 60,  # warning seconds in the browser
    "terminal_timeout": 15,  # minutes for the terminal pages
    "max_per_ip": 2,  # sessions per user and IP, 0 = no limit
}
DEFAULT_TERMINAL_PATHS = "/magazzino"
ACTIVITY_THROTTLE = 60  # seconds between two updates of the last activity
PING_INTERVAL = 60  # seconds between two browser pings (PING_EVERY in idle_guard.js)
# Server-side tolerance in seconds: the recorded last activity can lag the browser by up
# to ACTIVITY_THROTTLE + PING_INTERVAL, so the server must not expire before the browser
# timer.
GRACE = ACTIVITY_THROTTLE + PING_INTERVAL + 30


def _paths(value):
    """
    Summary: Split a comma-separated list of paths, without blanks
    Parameters: value - text of the parameter, also empty or None
    Return: List of strings
    """
    return [p.strip() for p in (value or "").split(",") if p.strip()]


class AuthSessionGuardSession(models.Model):
    _name = "auth.session.guard.session"
    _description = "Guarded User Session"
    _order = "last_activity desc, id desc"
    _rec_name = "user_id"

    user_id = fields.Many2one(
        "res.users",
        "User",
        required=True,
        index=True,
        ondelete="cascade",
        readonly=True,
    )
    token = fields.Char(
        required=True, index=True, readonly=True, copy=False, groups="base.group_system"
    )
    ip = fields.Char("IP Address", readonly=True, index=True)
    user_agent = fields.Char("Browser", readonly=True)
    login_date = fields.Datetime("Login", readonly=True, default=fields.Datetime.now)
    last_activity = fields.Datetime(readonly=True, default=fields.Datetime.now)
    terminal = fields.Boolean(
        readonly=True, help="Login from the warehouse terminal pages."
    )
    state = fields.Selection(
        [
            ("active", "Active"),
            ("closed", "Logged out"),
            ("revoked", "Closed by limit"),
            ("expired", "Expired"),
        ],
        "Status",
        default="active",
        required=True,
        readonly=True,
        index=True,
    )
    end_date = fields.Datetime("End", readonly=True)
    end_reason = fields.Char("Reason", readonly=True)

    _sql_constraints = [("token_unique", "unique(token)", "Duplicate session token.")]

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------
    @api.model
    def _guard_config(self):
        """
        Summary: Module settings read from ir.config_parameter; invalid or negative
                 numbers fall back to the defaults (negatives become 0)
        Return: Dict with timeout, warning, terminal_timeout, max_per_ip (integers),
                terminal_paths and ignore_paths (lists)
        """
        ICP = self.env["ir.config_parameter"].sudo()
        cfg = {}
        for key, default in DEFAULTS.items():
            try:
                cfg[key] = max(int(ICP.get_param(PARAM + key, default)), 0)
            except (TypeError, ValueError):
                cfg[key] = default
        cfg["terminal_paths"] = _paths(
            ICP.get_param(PARAM + "terminal_paths", DEFAULT_TERMINAL_PATHS)
        )
        cfg["ignore_paths"] = _paths(ICP.get_param(PARAM + "ignore_paths", ""))
        return cfg

    @api.model
    def _guard_end_vals(self, state, reason, now=None):
        """
        Summary: Values that close a session
        Parameters: state  - final state: closed, revoked or expired
                    reason - text shown in the list
                    now    - closing time, default now
        Return: Dict for write
        """
        return {
            "state": state,
            "end_date": now or fields.Datetime.now(),
            "end_reason": reason,
        }

    @api.model
    def _guard_is_terminal(self, path, cfg):
        """
        Summary: Whether a path belongs to the terminal pages (the prefix itself or
                 below it)
        Parameters: path - path of the request
                    cfg  - settings from _guard_config
        Return: Boolean
        """
        return any(
            path == p or path.startswith(p.rstrip("/") + "/")
            for p in cfg["terminal_paths"]
        )

    @api.model
    def _guard_is_ignored(self, path, cfg):
        """
        Summary: Whether a path is an automatic request of the browser, not counted as
                 activity
        Parameters: path - path of the request
                    cfg  - settings from _guard_config
        Return: Boolean
        """
        return any(path.startswith(p) for p in cfg["ignore_paths"])

    @api.model
    def _guard_exempt(self, user, what):
        """
        Summary: Whether the user is excluded from the idle timeout or from the limit
                 per IP. Sessions are not tied to a company: the exemption set in any of
                 the user's companies applies (the settings edit the lists of the
                 admin's current company)
        Parameters: user - res.users
                    what - "timeout" or "limit"
        Return: Boolean
        """
        # Sessions are not tied to a company: the exemption set in any of the user's
        # companies applies (the settings edit the lists of the admin's current
        # company).
        companies = user.sudo().company_ids | user.sudo().company_id
        field = (
            "session_guard_no_timeout_user_ids"
            if what == "timeout"
            else "session_guard_no_limit_user_ids"
        )
        return user in companies.mapped(field)

    @api.model
    def _guard_timeout(self, user, terminal, cfg):
        """
        Summary: Allowed idle minutes for a session
        Parameters: user     - res.users of the session
                    terminal - True for the terminal pages
                    cfg      - settings from _guard_config
        Return: Integer, 0 = no limit
        """
        if self._guard_exempt(user, "timeout"):
            return 0
        return cfg["terminal_timeout"] if terminal else cfg["timeout"]

    @api.model
    def _guard_client_config(
        self, user, terminal=False, logout_url="/web/session/logout"
    ):
        """
        Summary: Parameters of the browser timer, with its texts in the user's language
        Parameters: user       - res.users of the session
                    terminal   - True for the terminal pages
                    logout_url - page opened when the time runs out
        Return: Dict for idle_guard.js, empty when there is no limit or the user is
                public
        """
        cfg = self._guard_config()
        timeout = self._guard_timeout(user, terminal, cfg)
        if not timeout or not user or user._is_public():
            return {}
        return {
            "timeout": timeout * 60,
            "warning": min(cfg["warning"], timeout * 60 - 5),
            "ping_url": "/auth_session_guard/ping",
            "logout_url": logout_url,
            "texts": {
                "continue": _("Continue"),
                # %s is replaced by the browser with the remaining seconds
                "warning": _("No activity: the session will close in %s seconds."),
            },
        }

    @api.model
    def _guard_client_config_json(
        self, user, terminal=False, logout_url="/web/session/logout"
    ):
        """
        Summary: Same as _guard_client_config, as JSON for the data-config attribute of
                 the terminal pages
        Parameters: user       - res.users of the session
                    terminal   - True for the terminal pages
                    logout_url - page opened when the time runs out
        Return: JSON string, empty when there is no limit
        """
        cfg = self._guard_client_config(user, terminal, logout_url)
        return json.dumps(cfg) if cfg else ""

    # ------------------------------------------------------------------
    # Opening and limit per IP
    # ------------------------------------------------------------------
    @api.model
    def _guard_open(self, user, token, ip, user_agent=None, terminal=False):
        """
        Summary: Record a new session; beyond the limit per user and IP, close the least
                 recently used ones of the same IP (state revoked)
        Parameters: user       - res.users that logged in
                    token      - token stored in the HTTP session
                    ip         - address of the request
                    user_agent - browser string, cut to 250 characters
                    terminal   - True for a login from the terminal pages
        Return: The auth.session.guard.session created
        """
        cfg = self._guard_config()
        Session = self.sudo()
        if cfg["max_per_ip"] and not self._guard_exempt(user, "limit"):
            others = Session.search(
                [
                    ("user_id", "=", user.id),
                    ("ip", "=", ip or False),
                    ("state", "=", "active"),
                ],
                order="last_activity asc, id asc",
            )
            excess = len(others) - (cfg["max_per_ip"] - 1)
            if excess > 0:
                others[:excess].write(
                    self._guard_end_vals(
                        "revoked",
                        _(
                            "New login from the same IP address (limit %s)",
                            cfg["max_per_ip"],
                        ),
                    )
                )
        return Session.create(
            {
                "user_id": user.id,
                "token": token,
                "ip": ip or False,
                "user_agent": (user_agent or "")[:250] or False,
                "terminal": terminal,
            }
        )

    @api.model
    def _guard_expired_vals(self, rec, cfg, now):
        """
        Summary: Closing values if the session has been idle for longer than the timeout
                 plus GRACE
        Parameters: rec - auth.session.guard.session
                    cfg - settings from _guard_config
                    now - current time
        Return: Dict for write, or None if the session is still valid
        """
        timeout = self._guard_timeout(rec.user_id, rec.terminal, cfg)
        if (
            timeout
            and rec.last_activity
            and now - rec.last_activity > timedelta(minutes=timeout, seconds=GRACE)
        ):
            return self._guard_end_vals(
                "expired", _("Idle for more than %s minutes", timeout), now
            )
        return None

    @api.model
    def _guard_evaluate(self, rec, path, cfg, now=None):
        """
        Summary: Outcome of a request for a session: still valid or not, and what to
                 write (expiry, last activity at most every ACTIVITY_THROTTLE seconds,
                 terminal flag)
        Parameters: rec  - auth.session.guard.session
                    path - path of the request
                    cfg  - settings from _guard_config
                    now  - current time, default now
        Return: Tuple (valid, dict to write or None)
        """
        now = now or fields.Datetime.now()
        if rec.state != "active":
            return False, None
        expired = self._guard_expired_vals(rec, cfg, now)
        if expired:
            return False, expired
        if self._guard_is_ignored(path, cfg):
            return True, None

        # Real activity: last activity at most every ACTIVITY_THROTTLE seconds
        vals = {}
        if not rec.last_activity or now - rec.last_activity > timedelta(
            seconds=ACTIVITY_THROTTLE
        ):
            vals["last_activity"] = now

        # Session opened elsewhere (e.g. /web/login) that reaches the terminal pages:
        # their browser timer uses the terminal timeout, so the server must apply it
        # too.
        if not rec.terminal and self._guard_is_terminal(path, cfg):
            vals["terminal"] = True
        return True, vals or None

    # ------------------------------------------------------------------
    # HTTP requests
    # ------------------------------------------------------------------
    @api.model
    def _guard_apart(self, func, what):
        """
        Summary: Run func(model) with a separate cursor, as superuser: the request may
                 have a read-only cursor. Errors (conflicts, parallel requests of the
                 same session) are only logged
        Parameters: func - function receiving the model in the new environment
                    what - label for the log
        """
        try:
            with self.env.registry.cursor() as cr:
                # keep env in a variable: the transaction holds environments through
                # weak references and on commit only flushes the writes of those still
                # alive
                env = api.Environment(cr, SUPERUSER_ID, {})
                func(env[self._name])
        except Exception as e:  # noqa: BLE001
            _logger.debug("auth_session_guard: %s skipped (%s)", what, e)

    @api.model
    def _guard_write_apart(self, rec_id, vals):
        """
        Summary: Write on a session with a separate cursor (see _guard_apart)
        Parameters: rec_id - id of the auth.session.guard.session
                    vals   - values to write
        """
        self._guard_apart(lambda model: model.browse(rec_id).write(vals), "write")

    @api.model
    def _guard_open_apart(self, user_id, token, ip, user_agent, terminal):
        """
        Summary: Register a session with a separate cursor (see _guard_apart). With
                 parallel requests of the same session the token may already exist: the
                 error is only logged
        Parameters: user_id    - id of the res.users
                    token      - token of the HTTP session
                    ip         - address of the request
                    user_agent - browser string
                    terminal   - True for the terminal pages
        """
        # Parallel requests of the same session: the token may already exist.
        self._guard_apart(
            lambda model: model._guard_open(
                model.env["res.users"].browse(user_id), token, ip, user_agent, terminal
            ),
            "registration",
        )

    @api.model
    def _guard_request_info(self, request, cfg):
        """
        Summary: Data of the request needed to register a session
        Parameters: request - current odoo.http request
                    cfg     - settings from _guard_config
        Return: Tuple (IP, browser string, terminal page)
        """
        httpreq = request.httprequest
        user_agent = httpreq.user_agent.string if httpreq.user_agent else ""
        return (
            httpreq.remote_addr,
            user_agent,
            self._guard_is_terminal(httpreq.path, cfg),
        )

    @api.model
    def _guard_find(self, token):
        """
        Summary: Session record of a token
        Parameters: token - token of the HTTP session, also empty
        Return: auth.session.guard.session (sudo), empty if the token is empty or
                unknown
        """
        if not token:
            return self.sudo().browse()
        return self.sudo().search([("token", "=", token)], limit=1)

    @api.model
    def _guard_check_request(self, request):
        """
        Summary: Check run on every authenticated request. A session without a token
                 (opened before the module) gets a token derived from its id and is
                 registered; a registered session whose record is gone, or that belongs
                 to another user, or that is closed or expired is not valid. Updates the
                 record when needed
        Parameters: request - current odoo.http request (its session may be modified)
        Return: Boolean, False = the session must be closed
        """
        session = request.session
        httpreq = request.httprequest
        cfg = self._guard_config()
        derived = hashlib.sha256(("asg:" + session.sid).encode()).hexdigest()
        token = session.get(TOKEN_KEY)
        if not token:
            # Session opened before the module or without going through the login:
            # stable token, so parallel requests do not create duplicates.
            token = derived
            session[TOKEN_KEY] = token

        # Registered session: unknown token, other user, or idle/closed state
        rec = self._guard_find(token)
        if not rec:
            if token != derived or session.get(SEEN_KEY):
                # The session was registered (by the login or by an earlier request) and
                # its record has been deleted by an administrator: close it instead of
                # registering it again.
                return False
            self._guard_open_apart(
                session.uid, token, *self._guard_request_info(request, cfg)
            )
            return True
        if not session.get(SEEN_KEY):
            session[SEEN_KEY] = True
        if rec.user_id.id != session.uid:
            return False

        # Outcome of the request, written with a separate cursor
        valid, vals = self._guard_evaluate(rec, httpreq.path, cfg)
        if vals:
            self._guard_write_apart(rec.id, vals)
        return valid

    @api.model
    def _guard_login(self, user, request):
        """
        Summary: Successful login: register a new session with a random token and store
                 the token in the HTTP session
        Parameters: user    - res.users that logged in
                    request - current odoo.http request
        """
        token = secrets.token_urlsafe(32)
        self._guard_open(
            user, token, *self._guard_request_info(request, self._guard_config())
        )
        request.session[TOKEN_KEY] = token
        request.session[SEEN_KEY] = True

    @api.model
    def _guard_session_terminal(self, request):
        """
        Summary: Whether the session of the request is recorded as a terminal session
        Parameters: request - current odoo.http request, also None
        Return: Boolean
        """
        token = request.session.get(TOKEN_KEY) if request else None
        return bool(self._guard_find(token).terminal)

    @api.model
    def _guard_logout(self, request):
        """
        Summary: Logout: mark the session of the request as closed
        Parameters: request - current odoo.http request
        """
        rec = self._guard_find(request.session.get(TOKEN_KEY))
        if rec.state == "active":
            self._guard_write_apart(
                rec.id, self._guard_end_vals("closed", _("Logged out"))
            )

    # ------------------------------------------------------------------
    # Actions and maintenance
    # ------------------------------------------------------------------
    def action_revoke(self):
        """
        Summary: "Close" button: revoke the selected active sessions; the user is logged
                 out at the next request
        """
        self.filtered(lambda s: s.state == "active").write(
            self._guard_end_vals("revoked", _("Closed by %s", self.env.user.name))
        )

    @api.model
    def _guard_cron_cleanup(self):
        """
        Summary: Hourly job: expire the idle sessions and delete the closed ones older
                 than 90 days
        """
        cfg = self._guard_config()
        now = fields.Datetime.now()
        for rec in self.search([("state", "=", "active")]):
            expired = self._guard_expired_vals(rec, cfg, now)
            if expired:
                rec.write(expired)

        # History: closed sessions older than 90 days
        self.search(
            [("state", "!=", "active"), ("end_date", "<", now - timedelta(days=90))]
        ).unlink()
