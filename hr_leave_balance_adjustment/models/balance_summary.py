from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.tools import float_compare, float_is_zero

# Decimals to display and compare balances (like Odoo, which rounds them to 2)
PREC = 2


def _fmt(value):
    """
    Summary: Number with a decimal comma and no trailing zeros: 2.50 -> '2,5'
    Parameters: value - number, None counts as 0
    Return: String
    """
    return ("%.2f" % (value or 0.0)).rstrip("0").rstrip(".").replace(".", ",") or "0"


# Decimals for quantity calculations: 1 hour on a balance in days is 0.125 days
QTY_PREC = 6


def _qty_zero(qty):
    """
    Summary: Whether a quantity is zero at QTY_PREC decimals
    Parameters: qty - quantity in days or hours
    Return: Boolean
    """
    return float_is_zero(qty, precision_digits=QTY_PREC)


class LeaveBalanceSummaryMixin(models.AbstractModel):
    """Balance table of the Time Off Balances tab.

    Used by hr.leave.balance.adjustment, which provides _leave_types, _leave_data
    and _balance_unit."""

    _name = "hr.leave.balance.summary.mixin"
    _description = "Time Off Balance Summary"

    @api.model
    def _unit_label(self, unit, qty=None):
        """
        Summary: Translatable unit label: singular when qty is 1 (or -1), otherwise
                 plural
        Parameters: unit - 'day' or 'hour'
                    qty  - quantity the label refers to, None for the plural
        Return: String, e.g. "day", "hours"
        """
        if qty is not None and abs(qty) == 1:
            return _("hour") if unit == "hour" else _("day")
        return _("hours") if unit == "hour" else _("days")

    @api.model
    def _summary_rows(self, employee):
        """
        Summary: Rows of the balance table: one per time off type with allocations, then
                 the overtime bank (adjustments only when overtime is paid)
        Parameters: employee - hr.employee
        Return: List of dicts with name, unit, allocated, taken, requested, remaining,
                expire and expire_qty (None where a column does not apply)
        """
        rows = []
        types = self._leave_types(employee)
        for lt, info in self._leave_data(employee, types).items():
            if not info:
                continue
            rows.append(
                {
                    "name": lt.name,
                    "unit": self._unit_label(self._balance_unit("leave", lt)),
                    "allocated": info.get("max_leaves", 0.0),
                    "taken": info.get("leaves_taken", 0.0),
                    "requested": info.get("leaves_requested", 0.0),
                    "remaining": info.get("remaining_leaves", 0.0),
                    "expire": info.get("closest_allocation_expire"),
                    "expire_qty": info.get("closest_allocation_remaining", 0.0),
                }
            )
        bank = employee.sudo().overtime_bank
        rows.append(
            {
                "name": _("Overtime Bank")
                if bank
                else _("Overtime Bank (paid overtime, adjustments only)"),
                "unit": self._unit_label("hour"),
                "allocated": None,
                "taken": None,
                "requested": None,
                "remaining": employee.sudo().total_overtime,
                "expire": False,
                "expire_qty": 0.0,
            }
        )
        return rows

    @api.model
    def _summary_html(self, employee):
        """
        Summary: HTML table of the balances for the Time Off Balances tab; negative
                 balances in red. Every value is escaped by Markup
        Parameters: employee - hr.employee
        Return: Markup
        """
        head = Markup(
            "<table class='table table-sm o_leave_balance_summary'><thead><tr>"
            "<th>%s</th><th class='text-end'>%s</th><th class='text-end'>%s</th>"
            "<th class='text-end'>%s</th><th class='text-end'>%s</th><th>%s</th>"
            "</tr></thead><tbody>"
        ) % (
            _("Type"),
            _("Allocated"),
            _("Taken"),
            _("Requested"),
            _("Remaining"),
            _("Next Expiration"),
        )
        body = Markup()
        for row in self._summary_rows(employee):
            expire = ""
            if row["expire"]:
                # get_allocation_data already returns the date formatted (format_date)
                exp_date = row["expire"]
                if not isinstance(exp_date, str):
                    exp_date = fields.Date.to_date(exp_date).strftime("%d/%m/%Y")
                expire = _(
                    "%(qty)s %(unit)s by %(date)s",
                    qty=_fmt(row["expire_qty"]),
                    unit=row["unit"],
                    date=exp_date,
                )
            cls = (
                "text-danger"
                if float_compare(row["remaining"], 0, precision_digits=PREC) < 0
                else ""
            )
            body += Markup(
                "<tr><td>%s <span class='text-muted small'>(%s)</span></td>"
                "<td class='text-end'>%s</td><td class='text-end'>%s</td><td "
                "class='text-end'>%s</td>"
                "<td class='text-end fw-bold %s'>%s</td><td class='small'>%s</td></tr>"
            ) % (
                row["name"],
                row["unit"],
                "" if row["allocated"] is None else _fmt(row["allocated"]),
                "" if row["taken"] is None else _fmt(row["taken"]),
                "" if row["requested"] is None else _fmt(row["requested"]),
                cls,
                _fmt(row["remaining"]),
                escape(expire),
            )
        return head + body + Markup("</tbody></table>")
