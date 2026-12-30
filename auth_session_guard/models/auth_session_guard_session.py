import hashlib
import json
import logging
import secrets
from datetime import timedelta

from odoo import SUPERUSER_ID, _, api, fields, models

_logger = logging.getLogger(__name__)

TOKEN_KEY = "auth_session_guard_token"
PARAM = "auth_session_guard."
DEFAULTS = {
    "timeout": 15,            # minuti di inattività, 0 = nessun limite
    "warning": 60,            # secondi di preavviso nel browser
    "terminal_timeout": 15,   # minuti per le pagine del terminale
    "max_per_ip": 2,          # sessioni per utente e IP, 0 = nessun limite
}
DEFAULT_TERMINAL_PATHS = "/magazzino"
ACTIVITY_THROTTLE = 60        # secondi fra due aggiornamenti dell'ultima attività
GRACE = 60                    # secondi di tolleranza lato server


def _paths(value):
    return [p.strip() for p in (value or "").split(",") if p.strip()]


class AuthSessionGuardSession(models.Model):
    _name = "auth.session.guard.session"
    _description = "Sessione utente controllata"
    _order = "last_activity desc, id desc"
    _rec_name = "user_id"

    user_id = fields.Many2one("res.users", "Utente", required=True, index=True,
                              ondelete="cascade", readonly=True)
    token = fields.Char(required=True, index=True, readonly=True, copy=False,
                        groups="base.group_system")
    ip = fields.Char("Indirizzo IP", readonly=True, index=True)
    user_agent = fields.Char("Browser", readonly=True)
    login_date = fields.Datetime("Accesso", readonly=True, default=fields.Datetime.now)
    last_activity = fields.Datetime("Ultima attività", readonly=True,
                                    default=fields.Datetime.now)
    terminal = fields.Boolean("Terminale", readonly=True,
                              help="Accesso dalle pagine del terminale di magazzino.")
    state = fields.Selection(
        [("active", "Attiva"), ("closed", "Uscita"), ("revoked", "Chiusa per limite"),
         ("expired", "Scaduta")],
        "Stato", default="active", required=True, readonly=True, index=True)
    end_date = fields.Datetime("Fine", readonly=True)
    end_reason = fields.Char("Motivo", readonly=True)

    _sql_constraints = [("token_unique", "unique(token)", "Token di sessione duplicato.")]

    # ------------------------------------------------------------------
    # Configurazione
    # ------------------------------------------------------------------
    @api.model
    def _guard_config(self):
        ICP = self.env["ir.config_parameter"].sudo()
        cfg = {}
        for key, default in DEFAULTS.items():
            try:
                cfg[key] = max(int(ICP.get_param(PARAM + key, default)), 0)
            except (TypeError, ValueError):
                cfg[key] = default
        cfg["terminal_paths"] = _paths(ICP.get_param(PARAM + "terminal_paths", DEFAULT_TERMINAL_PATHS))
        cfg["ignore_paths"] = _paths(ICP.get_param(PARAM + "ignore_paths", ""))
        return cfg

    @api.model
    def _guard_end_vals(self, state, reason, now=None):
        """Valori per chiudere una sessione."""
        return {"state": state, "end_date": now or fields.Datetime.now(), "end_reason": reason}

    @api.model
    def _guard_is_terminal(self, path, cfg):
        return any(path == p or path.startswith(p.rstrip("/") + "/") for p in cfg["terminal_paths"])

    @api.model
    def _guard_is_ignored(self, path, cfg):
        return any(path.startswith(p) for p in cfg["ignore_paths"])

    @api.model
    def _guard_exempt(self, user, what):
        company = user.sudo().company_id
        if what == "timeout":
            return user in company.session_guard_no_timeout_user_ids
        return user in company.session_guard_no_limit_user_ids

    @api.model
    def _guard_timeout(self, user, terminal, cfg):
        """Minuti di inattività ammessi (0 = nessun limite)."""
        if self._guard_exempt(user, "timeout"):
            return 0
        return cfg["terminal_timeout"] if terminal else cfg["timeout"]

    @api.model
    def _guard_client_config(self, user, terminal=False, logout_url="/web/session/logout"):
        """Parametri per il timer del browser."""
        cfg = self._guard_config()
        timeout = self._guard_timeout(user, terminal, cfg)
        if not timeout or not user or user._is_public():
            return {}
        return {
            "timeout": timeout * 60,
            "warning": min(cfg["warning"], timeout * 60 - 5),
            "ping_url": "/auth_session_guard/ping",
            "logout_url": logout_url,
        }

    @api.model
    def _guard_client_config_json(self, user, terminal=False, logout_url="/web/session/logout"):
        cfg = self._guard_client_config(user, terminal, logout_url)
        return json.dumps(cfg) if cfg else ""

    # ------------------------------------------------------------------
    # Apertura e limite per IP
    # ------------------------------------------------------------------
    @api.model
    def _guard_open(self, user, token, ip, user_agent=None, terminal=False):
        """Registra una sessione; oltre il limite chiude le più vecchie dello stesso IP."""
        cfg = self._guard_config()
        Session = self.sudo()
        if cfg["max_per_ip"] and not self._guard_exempt(user, "limit"):
            others = Session.search([
                ("user_id", "=", user.id), ("ip", "=", ip or False), ("state", "=", "active"),
            ], order="last_activity asc, id asc")
            excess = len(others) - (cfg["max_per_ip"] - 1)
            if excess > 0:
                others[:excess].write(self._guard_end_vals(
                    "revoked", _("Nuovo accesso dallo stesso indirizzo IP (limite %s)",
                                 cfg["max_per_ip"])))
        return Session.create({
            "user_id": user.id, "token": token, "ip": ip or False,
            "user_agent": (user_agent or "")[:250] or False, "terminal": terminal,
        })

    @api.model
    def _guard_expired_vals(self, rec, cfg, now):
        """Valori di chiusura se la sessione è inattiva oltre il limite, altrimenti None."""
        timeout = self._guard_timeout(rec.user_id, rec.terminal, cfg)
        if timeout and rec.last_activity and \
                now - rec.last_activity > timedelta(minutes=timeout, seconds=GRACE):
            return self._guard_end_vals("expired", _("Inattività oltre %s minuti", timeout), now)
        return None

    @api.model
    def _guard_evaluate(self, rec, path, cfg, now=None):
        """Esito per una richiesta: (valida, valori da scrivere o None)."""
        now = now or fields.Datetime.now()
        if rec.state != "active":
            return False, None
        expired = self._guard_expired_vals(rec, cfg, now)
        if expired:
            return False, expired
        if self._guard_is_ignored(path, cfg):
            return True, None
        if not rec.last_activity or now - rec.last_activity > timedelta(seconds=ACTIVITY_THROTTLE):
            return True, {"last_activity": now}
        return True, None

    # ------------------------------------------------------------------
    # Richieste HTTP
    # ------------------------------------------------------------------
    @api.model
    def _guard_apart(self, func, what):
        """Esegue func(model) con un cursore separato, come superutente: la richiesta può
        avere un cursore in sola lettura. Gli errori (conflitti, richieste parallele della
        stessa sessione) vengono solo registrati."""
        try:
            with self.env.registry.cursor() as cr:
                # env in una variabile: la transazione tiene gli ambienti con riferimenti
                # deboli e alla commit salva solo le scritture di quelli ancora vivi
                env = api.Environment(cr, SUPERUSER_ID, {})
                func(env[self._name])
        except Exception as e:  # noqa: BLE001
            _logger.debug("auth_session_guard: %s saltata (%s)", what, e)

    @api.model
    def _guard_write_apart(self, rec_id, vals):
        self._guard_apart(lambda model: model.browse(rec_id).write(vals), "scrittura")

    @api.model
    def _guard_open_apart(self, user_id, token, ip, user_agent, terminal):
        # Richieste parallele della stessa sessione: il token può esistere già.
        self._guard_apart(lambda model: model._guard_open(
            model.env["res.users"].browse(user_id), token, ip, user_agent, terminal),
            "registrazione")

    @api.model
    def _guard_request_info(self, request, cfg):
        """(IP, browser, pagina del terminale) della richiesta."""
        httpreq = request.httprequest
        user_agent = httpreq.user_agent.string if httpreq.user_agent else ""
        return httpreq.remote_addr, user_agent, self._guard_is_terminal(httpreq.path, cfg)

    @api.model
    def _guard_check_request(self, request):
        """Chiamata a ogni richiesta autenticata. False = sessione da chiudere."""
        session = request.session
        httpreq = request.httprequest
        cfg = self._guard_config()
        token = session.get(TOKEN_KEY)
        if not token:
            # Sessione aperta prima del modulo o senza passare dal login:
            # token stabile, così le richieste parallele non creano doppioni.
            token = hashlib.sha256(("asg:" + session.sid).encode()).hexdigest()
            session[TOKEN_KEY] = token
        rec = self.sudo().search([("token", "=", token)], limit=1)
        if not rec:
            self._guard_open_apart(session.uid, token, *self._guard_request_info(request, cfg))
            return True
        if rec.user_id.id != session.uid:
            return False
        valid, vals = self._guard_evaluate(rec, httpreq.path, cfg)
        if vals:
            self._guard_write_apart(rec.id, vals)
        return valid

    @api.model
    def _guard_login(self, user, request):
        """Login riuscito: nuova sessione con token casuale."""
        token = secrets.token_urlsafe(32)
        self._guard_open(user, token, *self._guard_request_info(request, self._guard_config()))
        request.session[TOKEN_KEY] = token

    @api.model
    def _guard_logout(self, request):
        token = request.session.get(TOKEN_KEY)
        if not token:
            return
        rec = self.sudo().search([("token", "=", token), ("state", "=", "active")], limit=1)
        if rec:
            self._guard_write_apart(rec.id, self._guard_end_vals("closed", _("Uscita")))

    # ------------------------------------------------------------------
    # Azioni e manutenzione
    # ------------------------------------------------------------------
    def action_revoke(self):
        self.filtered(lambda s: s.state == "active").write(
            self._guard_end_vals("revoked", _("Chiusa da %s", self.env.user.name)))

    @api.model
    def _guard_cron_cleanup(self):
        cfg = self._guard_config()
        now = fields.Datetime.now()
        for rec in self.search([("state", "=", "active")]):
            expired = self._guard_expired_vals(rec, cfg, now)
            if expired:
                rec.write(expired)
        self.search([("state", "!=", "active"),
                     ("end_date", "<", now - timedelta(days=90))]).unlink()
