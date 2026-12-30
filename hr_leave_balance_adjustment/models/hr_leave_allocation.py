from odoo import fields, models


class HrLeaveAllocation(models.Model):
    _inherit = "hr.leave.allocation"

    balance_managed = fields.Boolean(
        "Da rettifiche", copy=False, readonly=True,
        help="Allocazione gestita dalla scheda Ferie e permessi del dipendente "
        "(saldo iniziale e rettifiche).")
