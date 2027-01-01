"""Attendance at the kiosk: settings, workers, identification, sign in and sign out,
offline sync.

Routes (``<token>`` is the kiosk's access token, which makes each URL unique):
    GET  /kiosk/<token>/config.json          Kiosk settings and questionnaires
    GET  /kiosk/<token>/roster.json          Workers, eligibility and sign in state
    GET  /kiosk/<token>/avatar/<employee>    Worker photo
    POST /kiosk/<token>/identify             Badge or name (+ PIN) identification
    POST /kiosk/<token>/action               Sign in / sign out
    POST /kiosk/<token>/sync                 Replay events recorded offline
"""

import logging
from datetime import datetime, timedelta, timezone

from odoo import _, fields, http
from odoo.exceptions import UserError
from odoo.http import request
from odoo.tools import consteq

from ..models.attendance_kiosk_attempt import (
    BADGE_ATTEMPTS,
    PIN_ATTEMPTS,
)
from ..models.kiosk_tools import _iso_utc
from .kiosk_http import _body, _error, _get_kiosk, _json

_logger = logging.getLogger(__name__)

# Offline events are trusted, but never further back than this.
MAX_OFFLINE_AGE = timedelta(days=14)


def _parse_time(value):
    """
    Summary: Time of an event sent by the kiosk, never in the future
    Parameters: value - ISO 8601 string, UTC or with an offset
    Return: Naive UTC datetime without microseconds; now when missing, invalid or later
            than now
    """
    now = fields.Datetime.now()
    if not value:
        return now
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return now
    if parsed.tzinfo:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    parsed = parsed.replace(microsecond=0)
    return min(parsed, now)


def _employee_payload(kiosk, employee):
    """
    Summary: Data of one employee for an identification or an action response, without
             the badge and PIN hashes, which only the roster carries
    Parameters: kiosk    - attendance.kiosk
                employee - hr.employee
    Return: Dictionary
    """
    payload = kiosk._kiosk_employee_payloads(employee)[0]
    payload.pop("badge", None)
    payload.pop("pin", None)
    return payload


class AttendanceKioskController(http.Controller):
    # ── Data ───────────────────────────────────────────────────────────────
    @http.route(
        "/kiosk/<string:token>/config.json",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
        save_session=False,
    )
    def kiosk_config(self, token, **kw):
        """
        Summary: Settings and questionnaires of the kiosk (see
                 attendance.kiosk._kiosk_config)
        Parameters: token - access token of the kiosk
        Return: JSON, or a 404 error
        """
        kiosk = _get_kiosk(token)
        if not kiosk:
            return _error(_("Kiosk not found."), status=404)
        return _json(kiosk._kiosk_config())

    @http.route(
        "/kiosk/<string:token>/roster.json",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
        save_session=False,
    )
    def kiosk_roster(self, token, **kw):
        """
        Summary: Employees the kiosk lists, with their state; also records the device's
                 last contact
        Parameters: token - access token of the kiosk
        Return: JSON {'server_time', 'employees'}, or a 404 error
        """
        kiosk = _get_kiosk(token)
        if not kiosk:
            return _error(_("Kiosk not found."), status=404)
        kiosk.last_contact = fields.Datetime.now()
        employees = kiosk._kiosk_base_employees()
        return _json(
            {
                "server_time": _iso_utc(fields.Datetime.now()),
                "employees": kiosk._kiosk_employee_payloads(employees),
            }
        )

    @http.route(
        "/kiosk/<string:token>/avatar/<int:employee_id>",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
        save_session=False,
    )
    def kiosk_avatar(self, token, employee_id, **kw):
        """
        Summary: Photo of an employee who passes the kiosk's base filter
        Parameters: token       - access token of the kiosk
                    employee_id - id of the employee
        Return: Image, or 404 for other employees
        """
        kiosk = _get_kiosk(token)
        if not kiosk:
            return request.make_response("", status=404)
        employee = request.env["hr.employee"].sudo().browse(employee_id).exists()
        if not employee or not kiosk._kiosk_lists(employee):
            return request.make_response("", status=404)
        # Kept in the browser cache for a day only when the kiosk may work offline
        response = (
            request.env["ir.binary"]
            ._get_image_stream_from(
                employee,
                "avatar_128",
            )
            .get_response(max_age=86400 if kiosk.offline_enabled else 0)
        )
        if not kiosk.offline_enabled:
            response.headers["Cache-Control"] = "no-store"
        return response

    # ── Identification ─────────────────────────────────────────────────────
    @http.route(
        "/kiosk/<string:token>/identify",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def kiosk_identify(self, token, **kw):
        """
        Summary: Identify a worker by badge, or by name and PIN when the kiosk requires
                 it. Both look only among the employees the kiosk lists (the badge also
                 only in the kiosk's company). Wrong PINs (per employee) and unknown
                 badges (per kiosk) are counted in attendance.kiosk.attempt and lock
                 that way of identifying for a few minutes after too many
        Parameters: token - access token of the kiosk; the body is {'method': 'badge' or
                            'name', 'badge', 'employee_id', 'pin'}
        Return: JSON {'status': 'ok', 'employee', 'due' (questionnaire ids), 'ticket'},
                {'status': 'visitor_badge'} for a visitor badge of the kiosk, or an
                error (403 refused or wrong PIN, 404 unknown badge, 429 locked)
        """
        kiosk = _get_kiosk(token)
        if not kiosk:
            return _error(_("Kiosk not found."), status=404)
        data = _body()
        if data is None:
            return _error(_("Invalid request."))

        # Find the worker with the way of identifying that the kiosk allows
        Employee = request.env["hr.employee"].sudo()
        Attempt = request.env["attendance.kiosk.attempt"]
        method = data.get("method")
        if method == "badge" and kiosk.identify_badge:
            # Too many unknown badges at this kiosk lock badge reading for a few
            # minutes, so badge numbers cannot be tried one after the other
            if Attempt._kiosk_count(kiosk, "badge") >= BADGE_ATTEMPTS:
                return _error(
                    _(
                        "Too many unknown badges. Please wait a few minutes and try "
                        "again."
                    ),
                    status=429,
                )

            # Only among the employees the kiosk lists, and only of the kiosk's company
            # even when the kiosk accepts other companies: an unknown badge reveals
            # nobody's name
            badge = str(data.get("badge") or "").strip()
            employee = badge and Employee.search(
                kiosk._kiosk_base_domain()
                + [
                    ("company_id", "=", kiosk.company_id.id),
                    ("barcode", "=", badge),
                ],
                limit=1,
            )
            if not employee:
                # A visitor badge of this kiosk: the kiosk script records the visitor's
                # exit, also when visitors were turned off or the badge archived during
                # the visit
                visitor_badge = kiosk._kiosk_visitor_badge(badge, archived=True)
                if visitor_badge and (
                    kiosk.visitor_enabled
                    and visitor_badge.active
                    or visitor_badge.visit_id
                ):
                    return _json({"status": "visitor_badge"})
                Attempt._kiosk_record(kiosk, "badge")
                return _error(_("Badge not recognised."), status=404)
        elif method == "name" and kiosk.identify_name:
            try:
                employee = Employee.browse(int(data.get("employee_id"))).exists()
            except (TypeError, ValueError):
                employee = Employee
            if not employee or not kiosk._kiosk_lists(employee):
                return _error(
                    _("You are not permitted to sign in at this kiosk."), status=403
                )

            # PIN: missing, locked after too many failures, or wrong
            if kiosk.require_pin:
                if not employee.pin:
                    return _error(
                        _("You do not have a PIN yet. Please see your supervisor."),
                        status=403,
                    )
                if Attempt._kiosk_count(kiosk, "pin", employee) >= PIN_ATTEMPTS:
                    return _error(
                        _(
                            "Too many wrong PINs. Please wait a few minutes and try "
                            "again."
                        ),
                        status=429,
                    )
                if not consteq(str(data.get("pin") or ""), employee.pin):
                    Attempt._kiosk_record(kiosk, "pin", employee)
                    return _error(
                        _("Wrong PIN. Please try again."), status=403, code="bad_pin"
                    )
        else:
            return _error(
                _("This way of signing in is not available at this kiosk."), status=403
            )

        return _json(
            {
                "status": "ok",
                "employee": _employee_payload(kiosk, employee),
                "due": kiosk._kiosk_questionnaires_due(
                    employee, fields.Datetime.now()
                ).ids,
                "ticket": kiosk._kiosk_make_ticket(employee),
            }
        )

    # ── Sign in / sign out ─────────────────────────────────────────────────
    @http.route(
        "/kiosk/<string:token>/action",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def kiosk_action(self, token, **kw):
        """
        Summary: Sign in or sign out a worker identified by kiosk_identify
        Parameters: token - access token of the kiosk; the body is {'ticket',
                            'employee_id', 'action': 'sign_in' or 'sign_out', 'answers'}
        Return: JSON result of the action with the updated employee, or an error
                (401 when the ticket is missing or expired)
        """
        kiosk = _get_kiosk(token)
        if not kiosk:
            return _error(_("Kiosk not found."), status=404)
        data = _body()
        if data is None:
            return _error(_("Invalid request."))

        # Only the worker identified at this kiosk a few minutes ago
        try:
            employee_id = int(data.get("employee_id"))
        except (TypeError, ValueError):
            return _error(_("Invalid request."))
        if not kiosk._kiosk_check_ticket(data.get("ticket"), employee_id):
            return _error(
                _("Please identify yourself again."), status=401, code="ticket"
            )
        employee = request.env["hr.employee"].sudo().browse(employee_id).exists()
        if not employee:
            return _error(_("Employee not found."), status=404)

        # Sign in or out now, then send back the employee's new state
        now = fields.Datetime.now()
        action = data.get("action")
        if action not in ("sign_in", "sign_out"):
            return _error(_("Invalid request."))

        # A refusal from Odoo (e.g. overlapping attendances) is an answer for the
        # worker: as a server error the script would take it for a lost connection
        try:
            with request.env.cr.savepoint():
                if action == "sign_in":
                    result = kiosk._kiosk_sign_in(
                        employee, now, data.get("answers") or []
                    )
                else:
                    result = kiosk._kiosk_sign_out(employee, now)
        except UserError as error:
            return _error(error.args[0], status=409)

        # A ticket signs in or out once: questionnaires to answer or refusals keep it
        # valid
        if result.get("status") in ("signed_in", "signed_out"):
            kiosk._kiosk_use_ticket(data.get("ticket"))
        result["employee"] = _employee_payload(kiosk, employee)
        return _json(result)

    # ── Offline sync ───────────────────────────────────────────────────────
    @http.route(
        "/kiosk/<string:token>/sync",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def kiosk_sync(self, token, **kw):
        """
        Summary: Apply the events recorded offline, in time order, each in its own
                 savepoint; events already applied are skipped, events older than
                 MAX_OFFLINE_AGE and events of employees the kiosk does not list are
                 refused. The failures are posted in the kiosk chatter
        Parameters: token - access token of the kiosk; the body is {'events': [{'id',
                            'employee_id', 'action', 'time', 'answers'}]}
        Return: JSON {'status': 'ok', 'results': [{'id', 'status', 'message'}]}, or an
                error (403 when offline use is off)
        """
        kiosk = _get_kiosk(token)
        if not kiosk:
            return _error(_("Kiosk not found."), status=404)
        if not kiosk.offline_enabled:
            return _error(_("Offline use is turned off for this kiosk."), status=403)
        data = _body()
        if data is None or not isinstance(data.get("events"), list):
            return _error(_("Invalid request."))
        kiosk.last_contact = fields.Datetime.now()
        # Only the employees the kiosk lists, the same as the roster it downloaded
        Employee = request.env["hr.employee"].sudo()
        listed_ids = set(kiosk._kiosk_base_employees().ids)
        oldest = fields.Datetime.now() - MAX_OFFLINE_AGE
        results, failures = [], []
        for event in sorted(data["events"], key=lambda e: str(e.get("time") or "")):
            # Read and check the event
            event_id = str(event.get("id") or "")[:64]
            try:
                employee = Employee.browse(int(event.get("employee_id"))).exists()
            except (TypeError, ValueError):
                employee = Employee
            when = _parse_time(event.get("time"))
            if employee and employee.id not in listed_ids:
                employee = Employee
            if (
                not event_id
                or not employee
                or event.get("action") not in ("sign_in", "sign_out")
            ):
                results.append(
                    {"id": event_id, "status": "error", "message": "invalid event"}
                )
                continue

            # Apply it in its own savepoint, so a failing event does not undo the others
            if when < oldest:
                result = {"status": "error", "message": _("Too old to sync.")}
            else:
                try:
                    with request.env.cr.savepoint():
                        if event["action"] == "sign_in":
                            result = kiosk._kiosk_sign_in(
                                employee,
                                when,
                                event.get("answers") or [],
                                offline=True,
                                event=event_id,
                            )
                        else:
                            result = kiosk._kiosk_sign_out(
                                employee, when, offline=True, event=event_id
                            )
                except UserError as error:
                    result = {"status": "error", "message": error.args[0]}
                except Exception:  # noqa: BLE001 - report and keep syncing the rest
                    # The details stay in the log: the device and the chatter get a
                    # plain message
                    _logger.exception(
                        "Kiosk %s could not sync event %s", kiosk.id, event_id
                    )
                    result = {
                        "status": "error",
                        "message": _("Unexpected error, see the server log."),
                    }

            # Keep the failures for the kiosk chatter, where someone can check them
            if result.get("status") == "error":
                failures.append(
                    _(
                        "%(action)s for %(employee)s at %(time)s: %(error)s",
                        action=_("Sign in")
                        if event["action"] == "sign_in"
                        else _("Sign out"),
                        employee=employee.name,
                        time=kiosk._kiosk_format_datetime(when),
                        error=result.get("message"),
                    )
                )
            results.append(
                {
                    "id": event_id,
                    **{k: v for k, v in result.items() if k in ("status", "message")},
                }
            )
        if failures:
            kiosk.message_post(
                body=_(
                    "Some sign ins or sign outs recorded offline could not be synced "
                    "and need checking: %s",
                    "; ".join(failures),
                )
            )
        return _json({"status": "ok", "results": results})
