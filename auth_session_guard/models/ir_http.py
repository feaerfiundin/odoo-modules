import logging

from odoo import api, models
from odoo.http import request

_logger = logging.getLogger(__name__)


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    @classmethod
    def _authenticate_explicit(cls, auth):
        if request.session.uid is not None and request.db:
            try:
                valid = request.env["auth.session.guard.session"]._guard_check_request(request)
            except Exception:  # il controllo non deve mai bloccare Odoo
                _logger.exception("auth_session_guard: controllo della sessione fallito")
                valid = True
            if not valid:
                request.session.logout(keep_db=True)
                request.env = api.Environment(request.env.cr, None, request.session.context)
        return super()._authenticate_explicit(auth)

    def session_info(self):
        info = super().session_info()
        if self.env.user and not self.env.user._is_public():
            info["session_guard"] = self.env["auth.session.guard.session"]._guard_client_config(
                self.env.user)
        return info
