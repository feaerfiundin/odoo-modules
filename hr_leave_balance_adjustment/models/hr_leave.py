from odoo import _, api, fields, models
from odoo.tools import float_compare

from .balance_summary import _fmt


class HrLeave(models.Model):
    _inherit = "hr.leave"

    deduction_factor = fields.Float(related="holiday_status_id.deduction_factor")
    deduction_note = fields.Char("Deduction", compute="_compute_deduction_note")

    def _get_durations(self, check_leave_type=True, resource_calendar=None):
        """
        Summary: Apply the type's factor: the duration deducted from the balance (and from
                 the overtime bank) is the working duration times the factor
        Parameters: check_leave_type  - passed to the core method
                    resource_calendar - passed to the core method
        Return: Dict {leave id: (days, hours)}
        """
        result = super()._get_durations(
            check_leave_type=check_leave_type, resource_calendar=resource_calendar
        )
        for leave in self:
            factor = leave.holiday_status_id.deduction_factor or 1.0
            if leave.id in result and float_compare(factor, 1.0, precision_digits=4):
                days, hours = result[leave.id]
                result[leave.id] = (days * factor, hours * factor)
        return result

    @api.depends(
        "number_of_days",
        "number_of_hours",
        "deduction_factor",
        "leave_type_request_unit",
    )
    def _compute_deduction_note(self):
        """
        Summary: Note on a time off with a factor other than 1: working days or hours times
                 the factor (e.g. "2 working days × 1,2")
        """
        for leave in self:
            factor = leave.deduction_factor or 1.0
            if (
                not float_compare(factor, 1.0, precision_digits=4)
                or not leave.number_of_days
            ):
                leave.deduction_note = False
                continue
            hours = leave.leave_type_request_unit == "hour"
            real = (
                leave.number_of_hours / factor
                if hours
                else leave.number_of_days / factor
            )
            unit = self.env["hr.leave.balance.adjustment"]._unit_label(
                "hour" if hours else "day"
            )
            leave.deduction_note = _(
                "%(real)s working %(unit)s × %(factor)s",
                real=_fmt(real),
                unit=unit,
                factor=_fmt(factor),
            )
