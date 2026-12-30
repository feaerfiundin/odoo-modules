from odoo import fields, models

from .auth_session_guard_session import DEFAULT_TERMINAL_PATHS, DEFAULTS


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    session_guard_timeout = fields.Integer(
        "Inattività massima (minuti)", config_parameter="auth_session_guard.timeout",
        default=DEFAULTS["timeout"], help="0 = le sessioni non scadono per inattività.")
    session_guard_warning = fields.Integer(
        "Preavviso (secondi)", config_parameter="auth_session_guard.warning",
        default=DEFAULTS["warning"])
    session_guard_terminal_timeout = fields.Integer(
        "Inattività massima sul terminale (minuti)",
        config_parameter="auth_session_guard.terminal_timeout",
        default=DEFAULTS["terminal_timeout"])
    session_guard_terminal_paths = fields.Char(
        "Pagine del terminale", config_parameter="auth_session_guard.terminal_paths",
        default=DEFAULT_TERMINAL_PATHS, help="Indirizzi separati da virgola.")
    session_guard_max_per_ip = fields.Integer(
        "Sessioni per utente e IP", config_parameter="auth_session_guard.max_per_ip",
        default=DEFAULTS["max_per_ip"], help="0 = nessun limite. Oltre il limite si chiude la sessione più vecchia.")
    session_guard_ignore_paths = fields.Char(
        "Richieste da non considerare attività",
        config_parameter="auth_session_guard.ignore_paths",
        help="Prefissi separati da virgola delle richieste automatiche del browser.")
    session_guard_no_timeout_user_ids = fields.Many2many(
        related="company_id.session_guard_no_timeout_user_ids", readonly=False)
    session_guard_no_limit_user_ids = fields.Many2many(
        related="company_id.session_guard_no_limit_user_ids", readonly=False)
