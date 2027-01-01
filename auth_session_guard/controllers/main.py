from odoo import http
from odoo.http import request

from odoo.addons.web.controllers.session import Session


class SessionGuard(http.Controller):
    @http.route(
        "/auth_session_guard/ping",
        type="http",
        auth="user",
        methods=["GET"],
        sitemap=False,
        readonly=False,
    )
    def ping(self, **kw):
        """
        Summary: User activity reported by the browser; ir.http updates the last activity
                 before the route runs
        Parameters: kw - ignored
        Return: JSON response {"ok": true}, not cached
        """
        return request.make_json_response(
            {"ok": True}, headers=[("Cache-Control", "no-store")]
        )


class SessionGuardLogout(Session):
    @http.route(readonly=False)
    def logout(self, redirect="/odoo"):
        """
        Summary: Logout: close the guarded session, then the core logout
        Parameters: redirect - page opened after the logout
        Return: The core redirect response
        """
        if request.session.uid:
            request.env["auth.session.guard.session"]._guard_logout(request)
        return super().logout(redirect=redirect)
