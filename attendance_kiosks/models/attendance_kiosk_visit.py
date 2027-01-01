import logging
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import email_normalize

from .kiosk_tools import ATTENDANCE_ADMIN_GROUP, odoobot_chat

_logger = logging.getLogger(__name__)

# Longest text accepted from the kiosk for each field of a visit
VISITOR_TEXT_LIMIT = 128

# Registrations accepted per kiosk in an hour, so a known badge cannot be used to fill
# the database and the hosts' chats with visits
VISITOR_REGISTRATIONS_PER_HOUR = 12


class AttendanceKioskVisit(models.Model):
    """Visit of a person from outside the company, registered at a kiosk.

    It holds personal data of the visitor: attendance administrators see every
    visit, attendance officers only those of the kiosks where they are among the
    Managers. Visits older than the kiosk's retention are deleted by the cron.
    """

    _name = "attendance.kiosk.visit"
    _description = "Attendance Kiosk Visit"
    _order = "check_in desc, id desc"
    _rec_name = "visitor_name"
    _check_company_auto = True

    visitor_name = fields.Char(string="Visitor", required=True)
    visitor_company = fields.Char(required=True)
    email = fields.Char(string="Contact Email", required=True)
    host_id = fields.Many2one(
        "hr.employee",
        string="Host",
        required=True,
        check_company=True,
        ondelete="restrict",
        help=(
            "Employee the visitor came for: they receive a Discuss message on arrival."
        ),
    )
    kiosk_id = fields.Many2one(
        "attendance.kiosk",
        required=True,
        ondelete="restrict",
        index=True,
        check_company=True,
    )
    company_id = fields.Many2one(related="kiosk_id.company_id", store=True, index=True)
    badge_id = fields.Many2one(
        "attendance.kiosk.visitor.badge",
        string="Badge",
        ondelete="set null",
        check_company=True,
    )
    check_in = fields.Datetime(required=True, default=fields.Datetime.now, index=True)
    check_out = fields.Datetime()
    exit_not_recorded = fields.Boolean(
        readonly=True,
        help=(
            "The visitor left without returning the badge at the kiosk: the visit was "
            "closed at the closing time of the kiosk."
        ),
    )
    privacy_accepted = fields.Datetime(
        string="Privacy Notice Accepted",
        readonly=True,
        help="When the visitor confirmed reading the privacy notice of the kiosk.",
    )
    on_site = fields.Boolean(compute="_compute_on_site", store=True)
    can_edit = fields.Boolean(
        compute="_compute_can_edit",
        help=(
            "Technical: the user can correct visits (attendance administrators); "
            "officers only read them and record exits."
        ),
    )

    @api.depends("check_out")
    def _compute_on_site(self):
        """
        Summary: A visitor is on site until the visit has a check out
        """
        for visit in self:
            visit.on_site = not visit.check_out

    @api.depends_context("uid")
    def _compute_can_edit(self):
        """
        Summary: Whether the user may edit visits: the form shows the fields read only
                 to the others, whose writes the access rights refuse anyway
        """
        can_edit = self.env.user.has_group(ATTENDANCE_ADMIN_GROUP)
        for visit in self:
            visit.can_edit = can_edit

    @api.constrains("email")
    def _check_email(self):
        """
        Summary: Refuse a contact email that is not an email address: raises
                 ValidationError
        """
        for visit in self:
            if not email_normalize(visit.email):
                raise ValidationError(
                    _("%s is not a valid email address.", visit.email)
                )

    @api.constrains("check_in", "check_out")
    def _check_dates(self):
        """
        Summary: Refuse a check out before the check in: raises ValidationError
        """
        for visit in self:
            if visit.check_out and visit.check_out < visit.check_in:
                raise ValidationError(_("The visit cannot end before it starts."))

    @api.constrains("badge_id", "check_out")
    def _check_badge_free(self):
        """
        Summary: Refuse two open visits with the same badge: raises ValidationError
        """
        for visit in self.filtered(lambda v: v.badge_id and not v.check_out):
            if self.sudo().search_count(
                [
                    ("badge_id", "=", visit.badge_id.id),
                    ("check_out", "=", False),
                    ("id", "!=", visit.id),
                ],
                limit=1,
            ):
                raise ValidationError(
                    _("Visitor badge %s is already in use.", visit.badge_id.name)
                )

    def action_check_out(self):
        """
        Summary: Close the open visits now, from the back end, e.g. when the badge was
                 returned without passing it at the kiosk. Attendance officers may not
                 edit visits, so the check out is written as superuser after checking
                 that the user can read the visits (their kiosks only): raises
                 AccessError otherwise
        """
        self.check_access("read")
        self.filtered("on_site").sudo().write({"check_out": fields.Datetime.now()})

    @api.model
    def _kiosk_registrations_full(self, kiosk):
        """
        Summary: Whether the kiosk has taken VISITOR_REGISTRATIONS_PER_HOUR
                 registrations in the last hour
        Parameters: kiosk - attendance.kiosk
        Return: Boolean
        """
        return (
            self.sudo().search_count(
                [
                    ("kiosk_id", "=", kiosk.id),
                    ("check_in", ">", fields.Datetime.now() - timedelta(hours=1)),
                ]
            )
            >= VISITOR_REGISTRATIONS_PER_HOUR
        )

    # ── Kiosk ──────────────────────────────────────────────────────────────
    @api.model
    def _kiosk_register(self, kiosk, data, badge):
        """
        Summary: Register a visitor arriving at a kiosk and message the host. The kiosk
                 script checks the same fields, but the request may not come from it, so
                 everything is checked again here: raises UserError with a message for
                 the visitor
        Parameters: kiosk - attendance.kiosk where the visitor registers
                    data  - dictionary sent by the kiosk: visitor_name, visitor_company,
                            email, host_id, privacy_accepted
                    badge - attendance.kiosk.visitor.badge passed by the visitor
        Return: attendance.kiosk.visit (sudo)
        """

        # The texts typed by the visitor, without spaces around and not too long
        values = {}
        for key in ("visitor_name", "visitor_company", "email"):
            text = str(data.get(key) or "").strip()
            if not text or len(text) > VISITOR_TEXT_LIMIT:
                raise UserError(
                    _("Please fill in your name, your company and a contact email.")
                )
            values[key] = text
        if not email_normalize(values["email"]):
            raise UserError(_("Please enter a valid email address."))

        # The host is one the kiosk offers, the privacy notice was accepted, the badge
        # is free
        try:
            host = kiosk.visitor_host_ids.filtered(
                lambda h: h.id == int(data.get("host_id"))
            )
        except (TypeError, ValueError):
            host = kiosk.visitor_host_ids.browse()
        if not host:
            raise UserError(_("Please choose who you are visiting."))
        if kiosk.visitor_privacy_notice and data.get("privacy_accepted") is not True:
            raise UserError(_("Please confirm that you have read the privacy notice."))
        if badge.visit_id:
            raise UserError(
                _("This visitor badge is already in use. Please take another one.")
            )

        # Record the visit and tell the host
        now = fields.Datetime.now()
        visit = self.sudo().create(
            dict(
                values,
                host_id=host.id,
                kiosk_id=kiosk.id,
                badge_id=badge.id,
                check_in=now,
                privacy_accepted=now if kiosk.visitor_privacy_notice else False,
            )
        )
        visit._visit_notify_host("arrived")
        return visit

    def _kiosk_check_out(self, when, exit_not_recorded=False):
        """
        Summary: Close the visit, and message the host when the exit was not recorded
        Parameters: when              - naive UTC datetime of the exit
                    exit_not_recorded - True when the kiosk closes the visit at its
                                        closing time
        """
        self.ensure_one()
        self.sudo().write({"check_out": when, "exit_not_recorded": exit_not_recorded})
        if exit_not_recorded:
            self._visit_notify_host("not_recorded")

    def _visit_notify_host(self, event):
        """
        Summary: Message the host in Discuss, as OdooBot and in the host's language; a
                 host without a user is skipped
        Parameters: event - 'arrived' or 'not_recorded'
        """
        self.ensure_one()
        user = self.host_id.user_id
        if not user or not user.active:
            return
        visit = self.with_context(lang=user.lang or self.kiosk_id.lang)
        odoobot_chat(self.env, user.partner_id).message_post(
            body=visit._visit_message(event),
            author_id=self.env.ref("base.partner_root").id,
            message_type="comment",
            subtype_xmlid="mail.mt_comment",
        )

    def _visit_message(self, event):
        """
        Summary: Text of the message to the host, in the language of the context
        Parameters: event - 'arrived' or 'not_recorded'
        Return: Markup
        """
        self.ensure_one()
        who = Markup("<b>%s</b> (%s)") % (self.visitor_name, self.visitor_company)
        if event == "arrived":
            text = escape(
                _(
                    "is waiting for you at kiosk %(kiosk)s, with visitor badge "
                    "%(badge)s.",
                    kiosk=self.kiosk_id.name,
                    badge=self.badge_id.name or "-",
                )
            )
        else:
            text = escape(
                _(
                    "did not return visitor badge %(badge)s at kiosk %(kiosk)s: the "
                    "visit was "
                    "closed at the closing time. Please check that they have left and "
                    "that the "
                    "badge is back.",
                    kiosk=self.kiosk_id.name,
                    badge=self.badge_id.name or "-",
                )
            )
        return who + Markup(" ") + text

    # ── Scheduled action ───────────────────────────────────────────────────
    @api.model
    def _cron_close_and_delete(self):
        """
        Summary: Scheduled action: close the open visits past the closing time of their
                 kiosk (exit not recorded), and delete the visits older than the
                 retention of their kiosk. Each visit has its own savepoint, so one
                 failure is logged and does not stop the others
        """
        now = fields.Datetime.now()
        Visit = self.sudo()

        # Visits still open after the closing time of the day they started
        for visit in Visit.search([("check_out", "=", False)]):
            due = visit.kiosk_id._kiosk_time_of_day_due(
                visit.check_in, visit.kiosk_id.visitor_close_time
            )
            if due <= now:
                try:
                    with self.env.cr.savepoint():
                        visit._kiosk_check_out(due, exit_not_recorded=True)
                except Exception:
                    _logger.exception("Closing visit %s failed", visit.id)

        # Personal data of the visitors kept only for the retention of the kiosk
        kiosks = (
            self.env["attendance.kiosk"]
            .sudo()
            .with_context(active_test=False)
            .search([])
        )
        for kiosk in kiosks.filtered(lambda k: k.visitor_retention_months > 0):
            limit = now - relativedelta(months=kiosk.visitor_retention_months)
            Visit.search(
                [
                    ("kiosk_id", "=", kiosk.id),
                    ("check_out", "!=", False),
                    ("check_in", "<", limit),
                ]
            ).unlink()
