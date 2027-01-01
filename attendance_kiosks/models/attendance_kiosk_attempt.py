from datetime import timedelta

from odoo import api, fields, models

# Wrong PINs allowed per employee and kiosk, and unknown badges allowed per kiosk, in
# the window
PIN_ATTEMPTS = 5
BADGE_ATTEMPTS = 10
ATTEMPT_WINDOW = timedelta(minutes=5)

# Kept a little longer than the life of a ticket (TICKET_LIFETIME_SECONDS), then deleted
KEEP_FOR = timedelta(minutes=15)


class AttendanceKioskAttempt(models.Model):
    """Failed identifications and used tickets of the kiosks.

    They are in the database, not in the memory of a worker process, so that the
    limits hold with several workers and after a restart. Only the kiosk routes
    write them, as superuser; rows older than KEEP_FOR are deleted.
    """

    _name = "attendance.kiosk.attempt"
    _description = "Attendance Kiosk Failed Identification"
    _order = "id desc"
    _log_access = False

    kiosk_id = fields.Many2one(
        "attendance.kiosk", required=True, ondelete="cascade", index=True
    )
    employee_id = fields.Many2one("hr.employee", ondelete="cascade")
    kind = fields.Selection(
        [("pin", "Wrong PIN"), ("badge", "Unknown Badge"), ("ticket", "Used Ticket")],
        required=True,
    )
    value = fields.Char(index="btree_not_null", help="Signature of a used ticket.")
    date = fields.Datetime(required=True, default=fields.Datetime.now, index=True)

    @api.model
    def _kiosk_count(self, kiosk, kind, employee=None):
        """
        Summary: Count the failures of a kind at a kiosk in the last ATTEMPT_WINDOW
        Parameters: kiosk    - attendance.kiosk
                    kind     - 'pin' or 'badge'
                    employee - hr.employee for wrong PINs, None for unknown badges
        Return: Integer
        """
        domain = [
            ("kiosk_id", "=", kiosk.id),
            ("kind", "=", kind),
            ("date", ">", fields.Datetime.now() - ATTEMPT_WINDOW),
        ]
        if employee:
            domain.append(("employee_id", "=", employee.id))
        return self.sudo().search_count(domain)

    @api.model
    def _kiosk_record(self, kiosk, kind, employee=None, value=None):
        """
        Summary: Record a failure or a used ticket, and delete the rows of the kiosk
                 older than KEEP_FOR
        Parameters: kiosk    - attendance.kiosk
                    kind     - 'pin', 'badge' or 'ticket'
                    employee - hr.employee, or None
                    value    - signature of the ticket, for kind 'ticket'
        """
        Attempt = self.sudo()
        Attempt.search(
            [
                ("kiosk_id", "=", kiosk.id),
                ("date", "<", fields.Datetime.now() - KEEP_FOR),
            ]
        ).unlink()
        Attempt.create(
            {
                "kiosk_id": kiosk.id,
                "employee_id": employee.id if employee else False,
                "kind": kind,
                "value": value or False,
            }
        )
