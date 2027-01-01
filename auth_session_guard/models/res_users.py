import logging

from odoo import models
from odoo.http import request

_logger = logging.getLogger(__name__)


class ResUsers(models.Model):
    _inherit = "res.users"

    def _update_last_login(self):
        """
        Summary: After the core update of the last login, register the session of an
                 interactive login. XML-RPC / JSON-RPC authentications (session not
                 saved) are not browser sessions and must not revoke them through the
                 limit per IP; with a second factor (TOTP) the first request after the
                 second step registers it. A failure is logged and never blocks the
                 login
        Return: The result of the core method
        """
        res = super()._update_last_login()
        # Only interactive logins: XML-RPC / JSON-RPC authentications
        # (save_session=False) are not browser sessions and must not revoke them through
        # the limit per IP. With a second factor (TOTP) the password alone is not a
        # login yet: the first request after the second step registers the session (and
        # applies the limit per IP).
        session = getattr(request, "session", None) if request else None
        if (
            session is not None
            and getattr(session, "can_save", True)
            and not self._mfa_url()
        ):
            try:
                self.env["auth.session.guard.session"]._guard_login(self, request)
            except Exception:
                _logger.exception("auth_session_guard: login registration failed")
        return res
