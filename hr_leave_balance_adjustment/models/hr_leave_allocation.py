from odoo import fields, models


class HrLeaveAllocation(models.Model):
    _inherit = "hr.leave.allocation"

    balance_managed = fields.Boolean(
        "Da rettifiche", copy=False, readonly=True,
        help="Allocazione gestita dalla scheda Ferie e permessi del dipendente "
        "(saldo iniziale e rettifiche).")

    # Come il vincolo standard, ma le allocazioni gestite dalle rettifiche possono essere
    # negative: è la quota "Saldo negativo" del dipendente.
    _sql_constraints = [
        ("duration_check",
         "CHECK((number_of_days > 0 AND allocation_type = 'regular') "
         "OR allocation_type != 'regular' OR balance_managed)",
         "The duration must be greater than 0."),
    ]
