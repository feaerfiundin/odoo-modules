from odoo import http
from odoo.http import request

from odoo.addons.web.controllers.session import Session


class SessionGuard(http.Controller):
    @http.route("/auth_session_guard/ping", type="http", auth="user", methods=["GET"],
                sitemap=False, readonly=False)
    def ping(self, **kw):
        """Attività dell'utente segnalata dal browser (l'ultima attività la aggiorna ir.http)."""
        return request.make_json_response({"ok": True},
                                          headers=[("Cache-Control", "no-store")])


class SessionGuardLogout(Session):
    @http.route(readonly=False)
    def logout(self, redirect="/odoo"):
        if request.session.uid:
            request.env["auth.session.guard.session"]._guard_logout(request)
        return super().logout(redirect=redirect)
