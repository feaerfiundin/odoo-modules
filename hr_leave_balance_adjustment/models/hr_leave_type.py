from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class HrLeaveType(models.Model):
    _inherit = "hr.leave.type"

    deduction_factor = fields.Float(
        default=1.0,
        digits=(16, 4),
        required=True,
        help=(
            "How much each working day (or hour) of time off deducts from the balance. "
            "E.g. 1.2: one day of time off deducts 1.2 days; 0.87: one hour of "
            "recovery deducts 0.87 hours from the overtime bank. Applies to new "
            "requests and to those whose dates are changed: time off already recorded "
            "does not change."
        ),
    )

    @api.constrains("deduction_factor")
    def _check_deduction_factor(self):
        """
        Summary: The deduction factor must be greater than zero; raise ValidationError
                 otherwise
        """
        for leave_type in self:
            if leave_type.deduction_factor <= 0:
                raise ValidationError(
                    _("The deduction factor must be greater than zero.")
                )
