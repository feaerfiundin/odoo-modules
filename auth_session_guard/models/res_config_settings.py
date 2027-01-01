from odoo import fields, models

from .auth_session_guard_session import DEFAULT_TERMINAL_PATHS, DEFAULTS


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    session_guard_timeout = fields.Integer(
        "Maximum Idle Time (minutes)",
        config_parameter="auth_session_guard.timeout",
        default=DEFAULTS["timeout"],
        help="0 = sessions never expire for inactivity.",
    )
    session_guard_warning = fields.Integer(
        "Warning (seconds)",
        config_parameter="auth_session_guard.warning",
        default=DEFAULTS["warning"],
    )
    session_guard_terminal_timeout = fields.Integer(
        "Maximum Idle Time on the Terminal (minutes)",
        config_parameter="auth_session_guard.terminal_timeout",
        default=DEFAULTS["terminal_timeout"],
    )
    session_guard_terminal_paths = fields.Char(
        "Terminal Pages",
        config_parameter="auth_session_guard.terminal_paths",
        default=DEFAULT_TERMINAL_PATHS,
        help="Comma-separated paths.",
    )
    session_guard_max_per_ip = fields.Integer(
        "Sessions per User and IP",
        config_parameter="auth_session_guard.max_per_ip",
        default=DEFAULTS["max_per_ip"],
        help="0 = no limit. Beyond the limit, the oldest session is closed.",
    )
    session_guard_ignore_paths = fields.Char(
        "Requests Not Counted as Activity",
        config_parameter="auth_session_guard.ignore_paths",
        help="Comma-separated prefixes of the browser's automatic requests.",
    )
    session_guard_no_timeout_user_ids = fields.Many2many(
        related="company_id.session_guard_no_timeout_user_ids", readonly=False
    )
    session_guard_no_limit_user_ids = fields.Many2many(
        related="company_id.session_guard_no_limit_user_ids", readonly=False
    )
