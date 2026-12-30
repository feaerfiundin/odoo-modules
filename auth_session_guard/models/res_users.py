import logging

from odoo import models
from odoo.http import request

_logger = logging.getLogger(__name__)


class ResUsers(models.Model):
    _inherit = "res.users"

    def _update_last_login(self):
        res = super()._update_last_login()
        if request and getattr(request, "session", None) is not None:
            try:
                self.env["auth.session.guard.session"]._guard_login(self, request)
            except Exception:
                _logger.exception("auth_session_guard: registrazione del login fallita")
        return res
