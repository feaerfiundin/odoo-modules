"""Visitors at the kiosk: registration with a visitor badge, and exit.

Routes (``<token>`` is the kiosk's access token):
    POST /kiosk/<token>/visitor/sign_in      Register a visitor with a badge
    POST /kiosk/<token>/visitor/sign_out     Record the exit of a visitor
"""

from odoo import _, fields, http
from odoo.exceptions import UserError
from odoo.http import request

from ..models.attendance_kiosk_attempt import BADGE_ATTEMPTS
from .kiosk_http import _body, _error, _get_kiosk, _json


class AttendanceKioskVisitorController(http.Controller):
    @http.route(
        "/kiosk/<string:token>/visitor/sign_in",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def kiosk_visitor_sign_in(self, token, **kw):
        """
        Summary: Register a visitor who enters, with the visitor badge they took; the
                 host receives a Discuss message. Unknown badges count towards the badge
                 lock
        Parameters: token - access token of the kiosk; the body is {'visitor_name',
                            'visitor_company', 'email', 'host_id', 'privacy_accepted',
                            'badge'}
        Return: JSON {'status': 'visitor_in', 'visitor', 'host', 'badge'}, or an error
                (403 visitors off, 404 unknown badge, 409 refused, 429 locked or too
                many registrations in the last hour)
        """
        kiosk, data, badge, error = self._visitor_request(token, entering=True)
        if error:
            return error
        Visit = request.env["attendance.kiosk.visit"]
        if Visit._kiosk_registrations_full(kiosk):
            return _error(
                _(
                    "Too many visitors registered in the last hour. Please see your "
                    "host."
                ),
                status=429,
            )
        try:
            with request.env.cr.savepoint():
                visit = Visit._kiosk_register(kiosk, data, badge)
        except UserError as refused:
            return _error(refused.args[0], status=409)
        return _json(
            {
                "status": "visitor_in",
                "visitor": visit.visitor_name,
                "host": visit.host_id.name,
                "badge": badge.name,
            }
        )

    @http.route(
        "/kiosk/<string:token>/visitor/sign_out",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def kiosk_visitor_sign_out(self, token, **kw):
        """
        Summary: Record the exit of the visitor who has a visitor badge
        Parameters: token - access token of the kiosk; the body is {'badge'}
        Return: JSON {'status': 'visitor_out', 'visitor', 'badge'}, or an error (403
                visitors off, 404 unknown badge, 409 badge not in use, 429 locked)
        """
        kiosk, _data, badge, error = self._visitor_request(token, entering=False)
        if error:
            return error
        visit = badge.visit_id
        if not visit:
            return _error(
                _("This visitor badge is not in use. To enter, touch Visitors."),
                status=409,
            )
        visit._kiosk_check_out(fields.Datetime.now())
        return _json(
            {
                "status": "visitor_out",
                "visitor": visit.visitor_name,
                "badge": badge.name,
            }
        )

    def _visitor_request(self, token, entering):
        """
        Summary: Common checks of the visitor routes: the kiosk exists and takes
                 visitors (to enter; anyone still inside can always leave), the body is
                 JSON, badge reading is not locked and the badge is a visitor badge of
                 this kiosk (active to enter); an unknown badge is counted
        Parameters: token    - access token of the kiosk
                    entering - True for the registration, False for the exit
        Return: Tuple (kiosk, data, badge, None), or (None, None, None, error response)
        """

        def refuse(response):
            """
            Summary: Result of a refused request, in the shape of _visitor_request
            Parameters: response - error response for the kiosk
            Return: Tuple (None, None, None, response)
            """
            return None, None, None, response

        kiosk = _get_kiosk(token)
        if not kiosk:
            return refuse(_error(_("Kiosk not found."), status=404))
        if entering and not kiosk.visitor_enabled:
            return refuse(
                _error(_("This kiosk does not register visitors."), status=403)
            )
        data = _body()
        if data is None:
            return refuse(_error(_("Invalid request.")))

        # Badge reading locked after too many unknown badges, then the badge itself
        Attempt = request.env["attendance.kiosk.attempt"]
        if Attempt._kiosk_count(kiosk, "badge") >= BADGE_ATTEMPTS:
            return refuse(
                _error(
                    _(
                        "Too many unknown badges. Please wait a few minutes and try "
                        "again."
                    ),
                    status=429,
                )
            )
        badge = kiosk._kiosk_visitor_badge(
            str(data.get("badge") or "").strip(), archived=not entering
        )
        if not badge:
            Attempt._kiosk_record(kiosk, "badge")
            return refuse(
                _error(_("This is not a visitor badge of this kiosk."), status=404)
            )
        return kiosk, data, badge, None
