"""Dates and times in the kiosk's timezone, shared by sign in, sign out, automatic
sign out, questionnaires and visitors."""

from datetime import datetime, time, timedelta

import pytz

from odoo import models


class AttendanceKioskTimeMixin(models.AbstractModel):
    _name = "attendance.kiosk.time.mixin"
    _description = "Attendance Kiosk: Kiosk time and opening hours"

    # ── Time helpers ───────────────────────────────────────────────────────
    def _kiosk_tz(self):
        """
        Summary: Timezone of the kiosk, UTC if the stored name is unknown
        Return: pytz timezone
        """
        self.ensure_one()
        try:
            return pytz.timezone(self.tz or "UTC")
        except pytz.UnknownTimeZoneError:
            return pytz.utc

    def _kiosk_local(self, dt):
        """
        Summary: Convert a naive UTC datetime to the kiosk's timezone
        Parameters: dt - naive UTC datetime
        Return: Timezone-aware datetime at the kiosk
        """
        return pytz.utc.localize(dt).astimezone(self._kiosk_tz())

    def _kiosk_local_date(self, dt):
        """
        Summary: Date at the kiosk of a naive UTC datetime
        Parameters: dt - naive UTC datetime
        Return: date
        """
        return self._kiosk_local(dt).date()

    def _kiosk_format_datetime(self, dt):
        """
        Summary: Date and time at the kiosk, for messages
        Parameters: dt - naive UTC datetime
        Return: String 'dd/mm/yyyy hh:mm'
        """
        return self._kiosk_local(dt).strftime("%d/%m/%Y %H:%M")

    def _kiosk_auto_sign_out_due(self, check_in):
        """
        Summary: When an attendance started here is signed out automatically: after the
                 set number of hours, or at the set time of day (the next day if the
                 sign in is at or after that time)
        Parameters: check_in - naive UTC datetime of the sign in
        Return: Naive UTC datetime, or None when automatic sign out is off
        """
        self.ensure_one()
        if not self.auto_sign_out:
            return None
        if self.auto_sign_out_type == "duration":
            if self.auto_sign_out_hours <= 0:
                return None
            return check_in + timedelta(hours=self.auto_sign_out_hours)

        return self._kiosk_time_of_day_due(check_in, self.auto_sign_out_time)

    def _kiosk_time_of_day_due(self, start, hour):
        """
        Summary: Next moment at a time of day, in the kiosk's timezone, after a start:
                 that time on the day of the start, or the next day if it has passed
        Parameters: start - naive UTC datetime
                    hour  - time of day as hours, e.g. 17.5 for 17:30; 24.0 counts as
                            23:59
        Return: Naive UTC datetime
        """
        self.ensure_one()
        tz = self._kiosk_tz()
        local_start = self._kiosk_local(start)
        minutes = min(round(hour * 60), 24 * 60 - 1)
        at = time(minutes // 60, minutes % 60)
        due = tz.localize(datetime.combine(local_start.date(), at))
        if due <= local_start:
            due = tz.localize(
                datetime.combine(local_start.date() + timedelta(days=1), at)
            )
        return due.astimezone(pytz.utc).replace(tzinfo=None)
