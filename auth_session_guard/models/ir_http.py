import logging

from odoo import api, models
from odoo.http import request

_logger = logging.getLogger(__name__)


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    @classmethod
    def _authenticate_explicit(cls, auth):
        """
        Summary: Before the authentication of each request, check the guarded session;
                 an invalid one is logged out and the request goes on as public. A
                 failure of the check never blocks Odoo: it is logged and the session
                 stays valid
        Parameters: auth - auth type of the route
        Return: The result of the core method
        """
        if request.session.uid is not None and request.db:
            try:
                valid = request.env["auth.session.guard.session"]._guard_check_request(
                    request
                )
            except Exception:  # the check must never block Odoo
                _logger.exception("auth_session_guard: session check failed")
                valid = True
            if not valid:
                request.session.logout(keep_db=True)
                request.env = api.Environment(
                    request.env.cr, None, request.session.context
                )
        return super()._authenticate_explicit(auth)

    def session_info(self):
        """
        Summary: Add to the web client data the parameters of the idle timer (key
                 session_guard), with the terminal timeout for a session flagged as
                 terminal
        Return: Dict of the session data
        """
        info = super().session_info()
        if self.env.user and not self.env.user._is_public():
            # A session flagged as terminal is expired by the server with the terminal
            # timeout, so the browser timer of the backend must use it too.
            Guard = self.env["auth.session.guard.session"]
            info["session_guard"] = Guard._guard_client_config(
                self.env.user, terminal=Guard._guard_session_terminal(request)
            )
        return info
