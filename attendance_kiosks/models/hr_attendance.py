"""Attendances: the kiosks where they started and ended, and the sign in / out
alerts they trigger."""

from datetime import timedelta

import pytz

from odoo import api, fields, models

from .kiosk_tools import _day_bounds_utc

# Alerts are for live arrivals and departures: back-dated edits (and offline
# events synced much later) do not send messages.
ALERT_MAX_AGE = timedelta(hours=12)


class HrAttendance(models.Model):
    _inherit = "hr.attendance"

    in_kiosk_id = fields.Many2one(
        "attendance.kiosk",
        string="Signed In At",
        readonly=True,
        index=True,
        ondelete="set null",
    )
    out_kiosk_id = fields.Many2one(
        "attendance.kiosk",
        string="Signed Out At",
        readonly=True,
        ondelete="set null",
    )
    kiosk_work_location_id = fields.Many2one(
        "hr.work.location",
        string="Kiosk Work Location",
        compute="_compute_kiosk_work_location_id",
        store=True,
        index=True,
    )
    kiosk_out_work_location_id = fields.Many2one(
        "hr.work.location",
        string="Kiosk Sign Out Location",
        compute="_compute_kiosk_out_work_location_id",
        store=True,
        index=True,
    )
    kiosk_transferred = fields.Boolean(
        string="Signed Out by Signing In Elsewhere",
        readonly=True,
        help="Signed out because the worker signed in at another kiosk.",
    )
    kiosk_offline_in = fields.Boolean(string="Signed In Offline", readonly=True)
    kiosk_offline_out = fields.Boolean(string="Signed Out Offline", readonly=True)
    # Ids of the offline kiosk events that created / closed this attendance, so
    # an event that is synced twice is only applied once.
    kiosk_event_in = fields.Char(readonly=True, copy=False, index="btree_not_null")
    kiosk_event_out = fields.Char(readonly=True, copy=False, index="btree_not_null")
    kiosk_response_ids = fields.One2many(
        "attendance.kiosk.response",
        "attendance_id",
        string="Questionnaire Responses",
    )

    @api.depends("in_kiosk_id")
    def _compute_kiosk_work_location_id(self):
        """
        Summary: Work location of the kiosk used to sign in, kept once set
        """
        # Keep the location the worker signed in at, even if the kiosk moves later.
        for attendance in self:
            attendance.kiosk_work_location_id = (
                attendance.kiosk_work_location_id
                or attendance.in_kiosk_id.work_location_id
            )

    @api.depends("out_kiosk_id", "kiosk_work_location_id")
    def _compute_kiosk_out_work_location_id(self):
        """
        Summary: Work location of the kiosk used to sign out, or of the sign in when the
                 sign out was not made at a kiosk
        """
        for attendance in self:
            attendance.kiosk_out_work_location_id = (
                attendance.out_kiosk_id.work_location_id
                or attendance.kiosk_work_location_id
            )

    # ── Sign in / out alerts ───────────────────────────────────────────────
    @api.model_create_multi
    def create(self, vals_list):
        """
        Summary: Create the attendances and run the sign in alerts, and the sign out
                 alerts for those created already closed
        Parameters: vals_list - list of value dictionaries
        Return: hr.attendance recordset created
        """
        attendances = super().create(vals_list)
        attendances._alert_notify("in")
        attendances.filtered("check_out")._alert_notify("out")
        return attendances

    def write(self, vals):
        """
        Summary: Write the values and run the sign out alerts for the attendances this
                 write closes
        Parameters: vals - value dictionary
        Return: Result of super().write
        """
        open_before = (
            self.filtered(lambda a: not a.check_out)
            if vals.get("check_out")
            else self.browse()
        )
        result = super().write(vals)
        open_before.filtered("check_out")._alert_notify("out")
        return result

    def _alert_notify(self, direction):
        """
        Summary: Run the alerts for the attendances of a recent sign in or sign out (no
                 older than ALERT_MAX_AGE): back-dated edits send no message
        Parameters: direction - 'in' or 'out'
        """
        now = fields.Datetime.now()
        recent = self.filtered(
            lambda a: now - ALERT_MAX_AGE
            <= (a.check_in if direction == "in" else a.check_out)
            <= now + timedelta(minutes=5)
        )
        if recent:
            self.env["attendance.alert"]._alert_dispatch(recent, direction)

    def _alert_site(self, direction):
        """
        Summary: Site of the sign in or sign out: the kiosk's work location, or the
                 employee's own work location when not made at a kiosk
        Parameters: direction - 'in' or 'out'
        Return: hr.work.location, possibly empty
        """
        self.ensure_one()
        site = (
            self.kiosk_work_location_id
            if direction == "in"
            else self.kiosk_out_work_location_id
        )
        return site or self.employee_id.work_location_id

    def _alert_site_domain(self, site, field):
        """
        Summary: Domain of the attendances at a site. Attendances not made at a kiosk
                 count as at the employee's own work location
        Parameters: site  - hr.work.location
                    field - name of the location field to filter on
        Return: Domain as a list
        """
        if self.employee_id.work_location_id == site:
            return ["|", (field, "=", site.id), (field, "=", False)]
        return [(field, "=", site.id)]

    def _alert_events(self, direction):
        """
        Summary: Which alert events this sign in or sign out is (every one, first today,
                 first at the site...), looking at the employee's other attendances
        Parameters: direction - 'in' or 'out'
        Return: Tuple (set of event codes, site, naive UTC time of the event)
        """
        self.ensure_one()
        Attendance = self.env["hr.attendance"].sudo()
        employee = self.employee_id
        tz = pytz.timezone(employee._get_tz())
        site = self._alert_site(direction)
        when = self.check_in if direction == "in" else self.check_out
        day_start, _day_end = _day_bounds_utc(when, tz)
        others = [("employee_id", "=", employee.id), ("id", "!=", self.id)]

        # A sign in is first today / at the site when no earlier sign in matches
        if direction == "in":
            events = {"in_every"}
            earlier = others + [("check_in", "<", when)]
            today = earlier + [("check_in", ">=", day_start)]
            if not Attendance.search_count(today, limit=1):
                events.add("in_first_today")
            if site:
                at_site = self._alert_site_domain(site, "kiosk_work_location_id")
                if not Attendance.search_count(earlier + at_site, limit=1):
                    events.add("in_first_site")
                if not Attendance.search_count(today + at_site, limit=1):
                    events.add("in_first_site_today")
        # A sign out is first today / from the site when no earlier sign out matches
        else:
            events = {"out_every"}
            today = others + [
                ("check_out", "!=", False),
                ("check_out", "<", when),
                ("check_out", ">=", day_start),
            ]
            if not Attendance.search_count(today, limit=1):
                events.add("out_first_today")
            if site:
                at_site = self._alert_site_domain(site, "kiosk_out_work_location_id")
                if not Attendance.search_count(today + at_site, limit=1):
                    events.add("out_first_site_today")
        return events, site, when
