import logging

from odoo import models
from odoo.http import request

_logger = logging.getLogger(__name__)


class ResUsers(models.Model):
    _inherit = "res.users"

    def _update_last_login(self):
        res = super()._update_last_login()
        # Only interactive logins: XML-RPC / JSON-RPC authentications (save_session=False)
        # are not browser sessions and must not revoke them through the limit per IP.
        session = getattr(request, "session", None) if request else None
        if session is not None and getattr(session, "can_save", True):
            try:
                self.env["auth.session.guard.session"]._guard_login(self, request)
            except Exception:
                _logger.exception("auth_session_guard: login registration failed")
        return res
