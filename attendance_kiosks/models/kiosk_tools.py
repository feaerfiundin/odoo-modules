"""Helpers used by several parts of the module: access checks, tokens, dates in UTC
and the OdooBot chat for messages to users."""

import uuid
from datetime import datetime, time, timedelta

import pytz

from odoo import Command
from odoo.exceptions import AccessError

# Group of the attendance administrators, who may do everything the officers may not
ATTENDANCE_ADMIN_GROUP = "hr_attendance.group_hr_attendance_manager"


def _check_attendance_admin(env, message):
    """
    Summary: Refuse a method to anyone but attendance administrators: buttons hidden in
             the views can still be called by RPC
    Parameters: env     - environment of the caller
                message - translated text of the AccessError
    """
    if not env.user.has_group(ATTENDANCE_ADMIN_GROUP):
        raise AccessError(message)


def _new_token(*args):
    """
    Summary: New random token for the kiosk URL or the offline salt
    Parameters: args - ignored, so that the function can be used as a field default
    Return: String of 32 hexadecimal characters
    """
    return uuid.uuid4().hex


def _iso_utc(dt):
    """
    Summary: Format a naive UTC datetime as ISO 8601, the form the kiosk script parses
    Parameters: dt - naive UTC datetime, or a false value
    Return: String like '2026-12-31T08:00:00Z', or None without a datetime
    """
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def _day_bounds_utc(when, tz):
    """
    Summary: Start and end, in naive UTC, of the local day that contains a moment
    Parameters: when - naive UTC datetime
                tz   - pytz timezone of the day
    Return: Tuple (start, end) of naive UTC datetimes; end is the start of the next day
    """
    local_day = pytz.utc.localize(when).astimezone(tz).date()
    start = (
        tz.localize(datetime.combine(local_day, time.min))
        .astimezone(pytz.utc)
        .replace(tzinfo=None)
    )
    end = (
        tz.localize(datetime.combine(local_day + timedelta(days=1), time.min))
        .astimezone(pytz.utc)
        .replace(tzinfo=None)
    )
    return start, end


def odoobot_chat(env, partner):
    """
    Summary: The direct chat between OdooBot and a partner, created if needed; used to
             send alerts and visitor messages to a user
    Parameters: env     - environment
                partner - res.partner of the user to message
    Return: discuss.channel (sudo)
    """
    Channel = env["discuss.channel"].sudo()
    members = partner | env.ref("base.partner_root")
    for chat in Channel.search(
        [
            ("channel_type", "=", "chat"),
            ("channel_member_ids.partner_id", "=", partner.id),
        ]
    ):
        if chat.channel_member_ids.partner_id == members:
            return chat
    return Channel.create(
        {
            "name": ", ".join(members.mapped("name")),
            "channel_type": "chat",
            "channel_member_ids": [
                Command.create({"partner_id": member.id}) for member in members
            ],
        }
    )
