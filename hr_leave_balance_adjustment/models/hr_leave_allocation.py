from odoo import fields, models


class HrLeaveAllocation(models.Model):
    _inherit = "hr.leave.allocation"

    balance_managed = fields.Boolean(
        "From Adjustments",
        copy=False,
        readonly=True,
        help="Allocation managed from the employee's Time Off Balances tab "
        "(initial balance and adjustments).",
    )

    # Like the standard constraint, but allocations managed by adjustments can be
    # negative: that is the employee's "Negative balance" allocation.
    _sql_constraints = [
        (
            "duration_check",
            "CHECK((number_of_days > 0 AND allocation_type = 'regular') "
            "OR allocation_type != 'regular' OR balance_managed)",
            "The duration must be greater than 0.",
        ),
    ]

    def _validate_overtime_and_create_adjustment(self):
        """
        Summary: Overtime deduction of hr_holidays_attendance, skipped for the allocations
                 managed by adjustments: the overtime side of a transfer is already recorded by
                 its own adjustment
        Return: The result of the core method
        """
        # Allocations managed by adjustments do not consume the overtime bank: the
        # overtime side of a transfer is already recorded by its own adjustment.
        return super(
            HrLeaveAllocation, self.filtered(lambda a: not a.balance_managed)
        )._validate_overtime_and_create_adjustment()
