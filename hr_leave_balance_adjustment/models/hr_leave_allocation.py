from odoo import fields, models


class HrLeaveAllocation(models.Model):
    _inherit = "hr.leave.allocation"

    balance_managed = fields.Boolean(
        "From Adjustments", copy=False, readonly=True,
        help="Allocation managed from the employee's Time Off Balances tab "
        "(initial balance and adjustments).")

    # Like the standard constraint, but allocations managed by adjustments can be
    # negative: that is the employee's "Negative balance" allocation.
    _sql_constraints = [
        ("duration_check",
         "CHECK((number_of_days > 0 AND allocation_type = 'regular') "
         "OR allocation_type != 'regular' OR balance_managed)",
         "The duration must be greater than 0."),
    ]
